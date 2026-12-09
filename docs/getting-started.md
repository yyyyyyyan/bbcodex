# Getting started

This tutorial takes one forum post from BBCode to Markdown. Each step shows the Python and the command line, so follow the one that you use. To convert posts from a database, read [What bbcodex reads](#what-bbcodex-reads) first. A platform such as phpBB stores a post in another form than its author typed.

## Install

bbcodex needs Python 3.12 or later. The Python steps of this tutorial need the library, and the command-line steps need the `bbcodex` command:

=== "Python"

    Add the library to your project, in its virtual environment:

    ```bash
    pip install bbcodex
    ```

=== "Command line"

    Install the command as a tool, with [uv](https://docs.astral.sh/uv/):

    ```bash
    uv tool install "bbcodex[cli]"
    ```

[Install](index.md#install) on the home page gives the other ways: `uv add` for the library, and pipx or pip for the command.

## Convert a post

The post quotes another member, links to a guide and hides a sentence in a spoiler.

=== "Python"

    `convert()` takes BBCode and returns Markdown:

    ```python
    from bbcodex import BBCode

    post = """[quote=alice]Has anyone tried version 2?[/quote]
    Yes. [b]Back up[/b], then read the [url=https://example.com]guide[/url].
    [spoiler]It took me ten minutes.[/spoiler]"""

    print(BBCode().convert(post))
    ```

=== "Command line"

    Save the post in a file, then give the file to `bbcodex convert`, which prints Markdown:

    ```bash { .cli }
    printf '%s\n' \
      '[quote=alice]Has anyone tried version 2?[/quote]' \
      'Yes. [b]Back up[/b], then read the [url=https://example.com]guide[/url].' \
      '[spoiler]It took me ten minutes.[/spoiler]' \
      > post.bbcode
    bbcodex convert post.bbcode
    ```

Both print the same Markdown:

```markdown
**alice:**

> Has anyone tried version 2?

Yes. **Back up**, then read the [guide](https://example.com).

<details><summary>Spoiler</summary>

It took me ten minutes.

</details>
```

When you name no platform and no flavor, bbcodex uses the `common` profile and the `gfm` preset. `gfm` is GitHub Flavored Markdown, which has no syntax for a spoiler, so the preset writes an HTML `<details>` element instead.

## Choose the platform and the flavor

A profile lists the tags of one platform, and a preset sets the Markdown flavor that bbcodex writes. Suppose that the post comes from a phpBB forum and is going to Reddit:

=== "Python"

    ```python
    bb = BBCode(profile="phpbb", preset="reddit")
    print(bb.convert(post))
    ```

=== "Command line"

    ```bash { .cli }
    bbcodex convert --profile phpbb --preset reddit post.bbcode
    ```

```markdown
**alice:**

> Has anyone tried version 2?

Yes. **Back up**, then read the [guide](https://example.com).

>!It took me ten minutes.!<
```

The spoiler is now in Reddit's own syntax. Every flavor lacks some syntax, and each preset fills the gap in its own way. For underlined text, `gfm` writes `<u>`, and `reddit` writes plain text because Reddit shows no HTML. The [presets guide](guide/presets.md) shows what each preset writes, and the [profiles guide](guide/profiles.md) lists the built-in profiles. To compare them on a post of your own, choose each profile and preset in the [playground](https://play.bbcodex.md/), which shows the Markdown as you change them.

## Check a post

`convert` accepts a post with broken tags: it closes a tag that the author left open, for example. To find out what is wrong with a post, use `validate`, which lists the structural issues:

=== "Python"

    ```python
    broken = "[quote]See [b]this[/b]"
    for issue in bb.validate(broken):
        print(issue.position, issue.tag, issue.message)
    ```

    ```text
    0 quote Unclosed tag
    ```

    `position` is the offset of the tag in the text.

=== "Command line"

    ```bash { .cli }
    printf '[quote]See [b]this[/b]\n' > broken.bbcode
    bbcodex validate broken.bbcode
    ```

    ```ansi
    [31m✗ [0m[2mbroken.bbcode:1[0m  Unclosed tag [quote]

    [1m1 issue found[0m
    ```

    The command exits with status 1 when it finds an issue.

`validate` doesn't check the text that a profile matches with a regular expression. [Regex tags in `validate` and `fix`](limits.md#regex-tags-in-validate-and-fix) says what that leaves out.

## Fix a post

`fix` returns the post with its structural issues fixed. The result is still BBCode, so use `fix` when you want to keep the post as BBCode. You don't need it before `convert`.

=== "Python"

    ```python
    print(bb.fix(broken))
    ```

    ```text
    [quote]See [b]this[/b][/quote]
    ```

=== "Command line"

    ```bash { .cli }
    bbcodex fix broken.bbcode
    ```

    ```ansi
    [quote]See [b]this[/b][/quote]
    [32m✓ [0mFixed 1 issue
    ```

    The command prints the fixed BBCode and leaves the file as it was. `-o` writes the result to another file, and `--inplace` rewrites the file itself.

## Add a tag

The `phpbb` profile has no `[kbd]` tag. bbcodex leaves an unknown tag in the text and escapes its brackets, so that a reader of the Markdown sees `[kbd]C[/kbd]`. `with_tags()` returns a new converter that knows the tag, and leaves `bb` as it was:

```python
from bbcodex import TagDef

with_kbd = bb.with_tags(kbd=TagDef(template="<kbd>{content}</kbd>"))
print(bb.convert("Press [kbd]C[/kbd]."))
print(with_kbd.convert("Press [kbd]C[/kbd]."))
```

```markdown
Press \[kbd\]C\[/kbd\].
Press <kbd>C</kbd>.
```

`BBCode(extra_tags=...)` takes the same mapping of names to tag definitions, and the [API reference](api.md#bbcodex.TagDef) lists the fields of `TagDef`. The `bbcodex` command takes its tags from a profile: [Custom profiles](guide/profiles.md#custom-profiles) shows how to write one.

## Handle errors

A broken post is not an error: `convert` recovers from it, and `validate` reports it. The calls differ in what they raise:

| When you | bbcodex | Read more |
|---|---|---|
| Create the converter with `BBCode(...)` | Raises a subclass of `BBCodexError` for a profile, preset or layer name that it can't find or doesn't accept. `ProfileNotFoundError` is one. | [API reference](api.md#bbcodex.BBCode) |
| Add tags with `extra_tags` or `with_tags()` | Raises `ValueError` for a tag definition that a profile file would reject, such as `TagDef()`, which renders nothing. Raises `TypeError` for a `role` that is not a string and for a value that is not a `TagDef`. | [Tag definition fields](guide/profiles.md#tag-definition-fields) |
| Create it with a profile of your own | Raises `ValueError` or `TypeError` when the profile file is not valid, and `OSError` when the file can't be read. None of the three is a `BBCodexError`. | [Custom profiles](guide/profiles.md#custom-profiles) |
| Convert with `convert()` | Recovers from an unclosed or misnested tag. Raises `UnknownTagError` for an unknown tag when `unknown_tags` is `"error"`, and `OutputTooLargeError` when the output passes its size limit. | [Unknown tag handling](guide/profiles.md#unknown-tag-handling), [Output size](limits.md#output-size) |
| Check with `validate()` | Returns the structural issues. It never raises for them. | [`validate`](api.md#bbcodex.BBCode.validate) |

Each subclass of `BBCodexError` carries the value that caused it:

=== "Python"

    ```python
    from bbcodex import ProfileNotFoundError, UnknownTagError

    try:
        BBCode(profile="phbb")
    except ProfileNotFoundError as e:
        print(e.name)

    strict = BBCode(profile="phpbb", unknown_tags="error")
    try:
        strict.convert("Press [kbd]C[/kbd].")
    except UnknownTagError as e:
        print(e.tag, e.position)
    ```

    ```text
    phbb
    kbd 6
    ```

=== "Command line"

    The command prints the message and exits with status 1:

    ```bash { .cli }
    bbcodex convert --profile phbb post.bbcode
    ```

    ```ansi
    [31m✗ [0mError: Profile not found: phbb
    ```

## What bbcodex reads

bbcodex reads BBCode as the platform's editor shows it. A post that you take from a database or an export may be stored in another form, with its HTML entities encoded. bbcodex treats an entity as text, so `Tom &amp; Jerry` converts to `Tom &amp;amp; Jerry`, which a Markdown viewer shows as `Tom &amp; Jerry`. Before you convert stored posts, find what you have in this table:

| What you have | What to do |
|---|---|
| Text with no encoding, as its author typed it | Convert it as it is. With the `gazelle` profile, also pass `html_entities=False`, because that profile expects encoded text. |
| A post as a Gazelle site stores it, HTML-escaped once | Convert it with the `gazelle` profile. The profile decodes the entities itself, after bbcodex has read the tags. Don't unescape the post first. |
| A post from a Gazelle site that shows each entity as written | Convert it with the `gazelle` profile and `html_entities=False`, so that the entities stay text. |
| An export that escaped the whole post to carry it, as an XML or HTML file does | Undo that one encoding, with the parser for the format or with `html.unescape`. Then find the result in this table. |
| A post as phpBB stores it in its database | Convert it with the `phpbb` profile and `stored=True`, or `--stored`. bbcodex decodes the post itself, in either form that phpBB stores, so don't unescape it first. [The `phpbb` profile](guide/profiles.md#built-in-profiles) says what the decoding does. |

When the decoding happens matters, because an entity can spell a tag. A Gazelle site shows `&#91;b&#93;` as the text `[b]`, not as bold:

```python
from html import unescape

from bbcodex import BBCode

stored = "Type &#91;b&#93;bold&#91;/b&#93; to get [b]bold[/b]."
gazelle = BBCode(profile="gazelle")

print(gazelle.convert(stored))
print(gazelle.convert(unescape(stored)))
```

```markdown
Type \[b\]bold\[/b\] to get **bold**.
Type **bold** to get **bold**.
```

The first line is what the site shows. In the second, `html.unescape` ran before bbcodex read the tags, so the brackets that the author meant as text became a tag.

`gazelle` decodes entities, and no other built-in profile does. To override the profile, pass `html_entities=True` or `html_entities=False` to `BBCode`, or `--html-entities` or `--no-html-entities` to `bbcodex convert`. The option follows Gazelle's rule, which decodes fewer entities than `html.unescape` does. Use it only for a platform that stores its text as Gazelle does. The `html_entities` key in [Profile format](guide/profiles.md#profile-format) gives the rule.

Don't unescape text that was never encoded, because that also decodes an entity that its author typed on purpose.
