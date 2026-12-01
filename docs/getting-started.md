# Getting started

bbcodex needs Python 3.12 or later. This tutorial uses the library and the `bbcodex` command, so install bbcodex with the `cli` extra:

```bash
pip install "bbcodex[cli]"
```

## Convert a post

`BBCode().convert()` takes BBCode and returns Markdown:

```python
from bbcodex import BBCode

post = """[quote=alice]Has anyone tried version 2?[/quote]
Yes. [b]Back up first[/b], then follow the [url=https://example.com/upgrade]upgrade guide[/url].
[spoiler]It took me ten minutes.[/spoiler]"""

print(BBCode().convert(post))
```

```text
**alice:**

> Has anyone tried version 2?

Yes. **Back up first**, then follow the [upgrade guide](https://example.com/upgrade).

<details><summary>Spoiler</summary>

It took me ten minutes.

</details>
```

`BBCode()` reads the tags of the `common` profile and writes the Markdown of the `gfm` preset, GitHub Flavored Markdown. GFM has no syntax for a spoiler, so the `gfm` preset writes an HTML `<details>` element.

## What bbcodex reads

bbcodex reads BBCode as an editor shows it. Many forum databases store a post with its HTML entities encoded, and bbcodex writes them out as text, so `[b]Tom &amp; Jerry[/b]` converts to `**Tom &amp;amp; Jerry**`. If your storage encodes the post, pass it through `html.unescape` before you convert it:

```python
from html import unescape

from bbcodex import BBCode

stored = "[b]Tom &amp; Jerry[/b]"

print(BBCode().convert(unescape(stored)))
```

```text
**Tom & Jerry**
```

A Gazelle site such as RED stores its posts HTML-escaped once and shows each entity as its character. Don't unescape those posts yourself: the `gazelle` profile, and `red` and `ggn`, which build on it, decode their entities as text, never as BBCode, so `&#91;b&#93;` stays the text `[b]`, as the site shows it. For a profile that leaves it off, pass `html_entities=True` to `BBCode`, or `--html-entities` to the CLI. [ADR 0014](adr/0014-a-profile-can-say-its-text-holds-html-entities.md) gives the rule.

Don't unescape text that was never encoded, because that also decodes an entity that its author typed on purpose. A post that phpBB stores with a suffix on each tag, or as XML, needs more: see [the `phpbb` profile](guide/profiles.md#built-in-profiles).

## Choose the platform and the flavor

A profile lists the tags of one platform, and a preset sets the Markdown flavor that bbcodex writes. Convert the same post from a phpBB forum for Reddit:

```python
bb = BBCode(profile="phpbb", preset="reddit")
print(bb.convert(post))
```

```text
**alice:**

> Has anyone tried version 2?

Yes. **Back up first**, then follow the [upgrade guide](https://example.com/upgrade).

>!It took me ten minutes.!<
```

The spoiler is now in Reddit's syntax. The [profiles guide](guide/profiles.md) lists the built-in profiles, and the [presets guide](guide/presets.md) lists the presets.

## Check a post

`validate()` returns the structural issues in a post, such as a tag that is never closed:

```python
for issue in bb.validate("[quote]See [b]this[/b]"):
    print(issue.position, issue.tag, issue.message)
```

```text
0 quote Unclosed tag
```

`position` is the offset of the tag in the text.

## Fix a post

`fix()` returns the post with its structural issues fixed, still as BBCode:

```python
print(bb.fix("[quote]See [b]this[/b]"))
```

```text
[quote]See [b]this[/b][/quote]
```

## Add a tag

The `phpbb` profile has no `[kbd]` tag, so bbcodex escapes it and the brackets show as written. `with_tags()` returns a new converter with the tag added, and leaves `bb` as it was:

```python
from bbcodex import TagDef

with_kbd = bb.with_tags(kbd=TagDef(template="<kbd>{content}</kbd>"))
print(bb.convert("Press [kbd]C[/kbd]."))
print(with_kbd.convert("Press [kbd]C[/kbd]."))
```

```text
Press \[kbd\]C\[/kbd\].
Press <kbd>C</kbd>.
```

`BBCode(extra_tags=...)` takes the same mapping of names to tag definitions. The [API reference](api.md#bbcodex.TagDef) lists the fields of `TagDef`.

## Handle errors

`convert()` recovers from an unclosed or misnested tag, and `validate()` reports it, so neither raises for one. A name that bbcodex can't find, or an unknown tag with `unknown_tags="error"`, raises a subclass of `BBCodexError` that carries the value:

```python
from bbcodex import ProfileNotFoundError, UnknownTagError

try:
    BBCode(profile="phbb")
except ProfileNotFoundError as e:
    print(e.name)

try:
    BBCode(profile="phpbb", unknown_tags="error").convert("Press [kbd]C[/kbd].")
except UnknownTagError as e:
    print(e.tag, e.position)
```

```text
phbb
kbd 6
```

## Convert from the command line

The `bbcodex` command reads a file or stdin and takes the same profile and preset names:

```bash
printf '[b]Back up first[/b]\n[spoiler]It took me ten minutes.[/spoiler]\n' > post.bbcode
bbcodex convert --profile phpbb --preset reddit post.bbcode
```

```text
**Back up first**

>!It took me ten minutes.!<
```

The [CLI reference](cli.md) lists every command and option.
