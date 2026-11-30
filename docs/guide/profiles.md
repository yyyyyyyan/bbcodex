# Profiles

A profile describes one platform: which BBCode tags it recognizes, how each tag parses, and which [role](presets.md#roles) each tag renders as. Each profile is a TOML file that maps tag names to tag definitions. The active [preset](presets.md) renders the roles.

## Built-in profiles

| Profile | Engine | Layers |
|---------|--------|--------|
| `common` | Any: the tags that most platforms share | none |
| `bbcode_org` | Any: the tags of the bbcode.org reference | `common` |
| `phpbb` | phpBB | `common` |
| `xenforo` | XenForo | `common` |
| `vbulletin` | vBulletin | `common` |
| `gazelle` | Gazelle | `common` |
| `ggn` | Gazelle | `gazelle` |
| `ops` | Gazelle | `gazelle` |
| `red` | Gazelle | `gazelle` |
| `unit3d` | UNIT3D | `common` |

Name a profile when you create the converter:

```python
from bbcodex import BBCode

converter = BBCode(profile="phpbb")
```

From the CLI, pass `--profile`:

```bash
bbcodex convert --profile phpbb input.bbcode
```

## Layers

A profile can build on other profiles, its layers, and take their tag definitions. The `vbulletin` profile builds on `common`, takes all its tags, and adds vBulletin's own, such as `[php]`:

```toml
# vbulletin.toml, in part
description = "vBulletin forum software"
layers = ["common"]

[tags.php]
template = "`{content}`"
template_block = "```php\n{content}\n```"
raw = true
```

A layer can have layers of its own, and bbcodex resolves them all. When two layers define the same tag, the last layer in the list wins.

The layers of a built-in profile are always built-in profiles, also when your own profile builds on it. A `common.toml` in your profile directory does not change `xenforo`. To change what a built-in profile does, write a profile of your own that layers on it and overrides the tags.

A layer file may contain only `description`, `layers` and `tags`. The profile-level keys `exclude_tags`, `markdown_preset` and `unknown_tags` belong in the profile that uses the layer, and a layer that sets one of them raises `ValueError`.

## Excluding tags

`exclude_tags` removes tags from the profile after its layers and its own `[tags.*]` tables are merged. A preset supplies no tags, so there is nothing to remove from it:

```toml
layers = ["common"]
exclude_tags = ["color", "size"]
```

## Custom profiles

The CLI also looks for profiles in your configuration directory:

```text
~/.config/bbcodex/profiles/myprofile.toml
```

Or pass a directory:

```bash
bbcodex convert --profile myprofile --profile-dir ./profiles input.bbcode
```

The library reads only the directories that you pass:

```python
converter = BBCode(profile="myprofile", profile_dirs=["./profiles"])
```

### Names

bbcodex looks up a profile, a layer and a preset by name, and the name is the file name without `.toml`. It accepts a name that:

- is not empty, and does not start with `.`
- contains no `/`, no `\`, no `:` and no control character
- is not a Windows device name such as `nul`, `con` or `com1`, with or without an extension

Letters in any script, digits, `.`, `_`, `-` and spaces are fine, so `phpbb.v3` and `fórum` work. Any other name raises `InvalidNameError`. So a name from user input, from `layers`, from `markdown_preset` or from `config.toml` can't reach a file outside the profile directories. An empty name is rejected too: only `None` selects the default.

```python
from bbcodex import BBCode, InvalidNameError

try:
    BBCode(profile="../secrets")
except InvalidNameError as error:
    print(error)
```

```text
Invalid profile name '../secrets': a name must not be empty, start with '.', contain '/', '\' or ':' or a control character, or be a Windows device name such as 'nul'
```

`profiles list` and shell completion skip a file whose name is not accepted, and print one warning for each:

```text
! Skipped ~/.config/bbcodex/profiles/.old.toml: Invalid profile name '.old': a name must not be empty, ...
```

The directories in `profile_dirs` and `--profile-dir` are trusted. bbcodex checks the name, not what the file is. It follows a symbolic link inside one of these directories, so a link can lead to a file outside it.

### Profile format

A profile is a TOML file with these top-level keys and one `[tags.<name>]` table per tag:

```toml
# profiles/myforum.toml
description = "My forum"
layers = ["common"]
markdown_preset = "reddit"
unknown_tags = "passthrough"

[tags.strike]
role = "strikethrough"

[tags.rainbow]
template = "{content}"
```

| Key | Meaning |
|-----|---------|
| `description` | Text shown by `bbcodex profiles list`. |
| `layers` | Profiles this one builds on. See [Layers](#layers). |
| `markdown_preset` | Default preset for this profile, used when the caller names none. It adds no tags. See [Which preset applies](presets.md#which-preset-applies). |
| `unknown_tags` | `passthrough` (default), `strip` or `error`. See [Unknown tag handling](#unknown-tag-handling). |
| `exclude_tags` | Tags to remove from the layers and the profile's own definitions. See [Excluding tags](#excluding-tags). |
| `[tags.<name>]` | One tag definition. See [Tag definition fields](#tag-definition-fields). |

With this profile, `[strike]` follows the preset and `[rainbow]` keeps its template:

```bash
printf '[strike]old[/strike] [sup]2[/sup] [rainbow]hi[/rainbow]\n' > post.bbcode
bbcodex convert --profile myforum --profile-dir profiles post.bbcode
bbcodex convert --profile myforum --profile-dir profiles --preset commonmark post.bbcode
```

```text
~~old~~ ^(2) hi
<del>old</del> <sup>2</sup> hi
```

### Tag definition fields

A tag definition uses exactly one of three modes: role, template or regex. A tag may instead set only `self_closing = true`, as `[*]` and `[#]` do in `common`. Such a tag parses without a closing tag, but it has no rendering of its own, so bbcodex handles it like an [unknown tag](#unknown-tag-handling).

#### Role mode

A role-mode tag names a [role](presets.md#roles), and the active preset renders it. Use it for every tag that has a role, so that the tag follows the preset.

```toml
[tags.hide]
role = "spoiler"

[tags.code]
role = "code"
raw = true
```

Only `raw` and `self_closing` may be set alongside `role`. Any other field raises an error that names the field to remove:

```text
ValueError: Tag 's' sets role 'strikethrough' and also ['template']; the preset renders the role, so remove ['template'] or remove 'role'
```

A role that the preset does not define also raises an error, when `BBCode` is created or `with_tags()` is called:

```text
ValueError: Tag 'blink' uses role 'blink', which preset 'gfm' does not define
```

From Python, pass a role-mode `TagDef` to `with_tags()` or `extra_tags`. It is bound to the instance's preset:

```python
from bbcodex import BBCode, TagDef

bb = BBCode(preset="obsidian").with_tags(mark=TagDef(role="highlight"))
print(bb.convert("[mark]key point[/mark]"))
```

```text
==key point==
```

#### Template mode

A template-mode tag renders as its template says, under every preset. Use it for a tag that no role describes. A template holds placeholders:

| Placeholder | Value |
|---|---|
| `{content}` | The tag's inner content, rendered as Markdown |
| `{text}` | The tag's inner content as text on one line, without Markdown |
| `{attr}` | The tag's attribute value, as in `[url=https://...]`. One pair of `"` or `'` that wraps the whole value, as in `[url="https://..."]`, is removed |
| `{attr.0}` | A positional attribute |
| `{attr.KEY}` | A named attribute |

A template may use `{content}` only once. A template that repeats it would double the output at every level of nesting, so bbcodex raises `ValueError` for it. Use `{text}` for the other places, and wherever Markdown can't go, such as a link target:

```python
from bbcodex import BBCode, TagDef

bb = BBCode(extra_tags={"mail": TagDef(template="[{content}](mailto:{text|url})")})
print(bb.convert("[mail][b]me@example.com[/b][/mail]"))
```

```text
[**me@example.com**](mailto:me@example.com)
```

A `{text}` or `{attr}` value is escaped for Markdown, so `[quote=[x](http://evil)]` shows its author as text, not as a link. A filter after the name, as in `{attr|url}`, names another place for the value:

| Filter | Use it for | What it does |
|---|---|---|
| `url` | a link target or autolink | Percent-encodes spaces, control characters, `<`, `>`, `(`, `)`, `\`, `"` and `'` |
| `image` | an image source | The same as `url`, and allows PNG, JPEG, GIF and WebP `data:image/` URLs |
| `html` | text inside an HTML block, such as `<summary>` | Escapes `&`, `<`, `>`, `"` and `'` |
| `raw` | a value that must stay as written | Inserts the value unchanged |

When a link target starts with a `url` or `image` value that uses `javascript:`, `vbscript:` or `data:`, the tag renders without the link. A target starts at the start of the template, or after `(`, `<`, `"`, `'`, `=` or whitespace, so `<a href="{attr|url}">` is checked too. Without the link, a template that shows `{content}` gives the content, and one that shows `{text}` gives the text, escaped. One that shows neither gives nothing.

An autolink, `<{text|url}>`, also renders without the link when its value has no scheme and is not an email address. CommonMark would read such a value as an HTML tag or as text. This applies only where Markdown reads the brackets: not in a code block, a code span, or after a backslash. A target with a fixed scheme before the value, such as `mailto:{text|url}`, is not checked:

```python
from bbcodex import BBCode

print(BBCode().convert("[url=javascript:alert(1)]click me[/url]"))
```

```text
click me
```

Inside a fenced code block in the template, an unfiltered value is inserted as written. Only `html` makes a value safe inside HTML text or an HTML attribute that is not a URL. An unfiltered value in an HTML attribute, as in `<a title="{attr}">`, is escaped for Markdown, not for HTML. No check reads the scheme of an `html` value, so write a URL in an HTML attribute with `url`, as in `<a href="{attr|url}">`, or use a Markdown link. `{content}` takes no filter, because it is Markdown already. An unknown filter raises `ValueError`, and so does a filter on a fence line, where the value becomes the info string.

The text in `{content}` is escaped by where the template puts it:

- In a code span or a fenced code block, it is inserted as written.
- In an HTML block, it is escaped for HTML. A template paragraph that starts with a tag that opens a CommonMark HTML block, such as `<table>` or `<td>`, is an HTML block. This holds only for a tag at the start of a line whose content has no line break. Elsewhere the content is Markdown, and it is escaped as Markdown.
- In a `$$` block on a preset with `math`, it stays TeX. Spaces break up `$$`, `<` and `](`, and line breaks become spaces, which TeX ignores. A `\` at the end gets a space, so it can't escape the closing `$$`.
- Anywhere else, it is escaped for Markdown, with the preset's [flavor syntax](presets.md#flavor-syntax).

A tag with `distribute` can't use `{text}`, because each line would repeat the text of every line. A `distribute` template and a `content_prefix` can't contain a line break, because each level of nesting would multiply the lines. bbcodex raises `ValueError` for each of these.

A tag picks one of these template fields:

| Field | Used when |
|-------|-----------|
| `template` | No other field applies |
| `template_no_attr` | The tag has no attribute |
| `template_with_attr` | The tag has an attribute |
| `template_block` | The content holds a line break |
| `template_inline` | The tag follows text on its line and its content holds no line break. A tag with an attribute and a `template_with_attr` uses that template instead |

A tag with a `content_prefix` that follows text on its line, and has no usable `template_inline`, starts a paragraph of its own. A blank line goes before it and after it, so `text [quote]q[/quote] more` renders `text`, a quote, and `more`. After only a list or quote marker it stays on that line, inside the item. Inside a list item, the quote and the text after it are indented to the item. The spaces and line breaks that start the text after the quote are dropped.

A tag whose template has no line break, such as bold, a link or a heading, cannot hold a block. A quote inside it stays on the line: `**text > q more**`. A tag whose template starts with a code fence, a rule (`---`), or a `<table>` or `<details>` tag works the other way. That covers `[hr]`, `[pre]`, a multi-line `[code]`, `[table]` and a spoiler with a title. After text on its line, such a tag starts a paragraph of its own, and the text that follows it starts another. So `[hr]text` is `---`, a blank line and `text`, not `---text`.

Some template lines hold only a code fence: three or more backticks or tildes, with an optional info string. Indentation, `>` or a list marker may come before the fence. bbcodex lengthens such a fence when the content holds a run of the same character that is as long. It does the same for an attribute that holds one, when the attribute sits on another line. The fence gets one more character than the longest run, so the content can't close the block early. An attribute on a fence line becomes the info string of that fence, with backticks removed for a backtick fence.

A code span around `{content}` gets a delimiter one backtick longer than any backtick run in the content. It is padded with a space on each side when the content starts or ends with a backtick, or has a space at both ends. An attribute is joined onto one line wherever a template uses it. A line that holds a fence and `{content}` is left as written.

#### Regex mode

A regex-mode tag rewrites the raw text before parsing, as the built-in profiles do for lists:

```toml
[tags.list_unordered]
pattern = '\[list\]\s*+((?:(?!\[list\]).)*?)\[/list\]'
replace = '{1}'
sub_pattern = '\[\*\]\s*+((?:(?!\[\*\])\S|\s++(?!$))*)(?=\[\*\]|\s*$)'
sub_replace = "- {1}\n"
```

| Field | Meaning |
|---|---|
| `pattern` | A Python regular expression, matched against the whole input |
| `replace` | The text that replaces each match. `{1}`, `{2}` and so on insert the groups of the match, and `{1|url}` percent-encodes one |
| `sub_pattern` | Optional. A second regular expression, applied to each group of a match before the group fills `replace`. Set it together with `sub_replace`: a profile that sets only one of the two raises `ValueError` when it loads |
| `sub_replace` | The text that replaces each match of `sub_pattern`, with its own `{1}`, `{2}` groups. Set it together with `sub_pattern` |

In the example, `pattern` finds each list and `sub_pattern` turns each `[*]` item in it into a Markdown list item.

`{1|url}` percent-encodes a group, and adjacent groups, as in `{1|url}{2|url}`, make one URL. Regex output has no tag to drop, so an unsafe URL also gets its `:` and `&` percent-encoded. A browser then reads it as a relative path. The Markdown that a replacement writes, such as `## `, is not escaped. Neither is a `{1|url}` group in a link target: a Markdown link's destination, an autolink or an HTML attribute. The text of a plain `{1}` group is escaped like any other text, and so is a `{1|url}` group anywhere else.

`validate()` and `fix()` don't check the text that a regex tag matches, because `convert()` rewrites it into Markdown. They hide that text, so a `[b]` that opens in a list and closes after it is not paired. `fix()` returns the text as written, so `fix("[[Page]]")` is `[[Page]]`. A position in a validation issue is still an offset into the source.

This tag definition takes time linear in the length of the input. [Running time of regex tags](#running-time-of-regex-tags) says what keeps a pattern linear.

Both patterns match without regard to case, as the parser does for tag names, so `[LIST]` and `[List]` match `\[list\]`. Text that a group captures keeps its case. Literal text in the pattern, such as the `pound` in `\[char\]pound\[/char\]`, ignores case too. To make part of a pattern case-sensitive, wrap it in `(?-i:...)`. To make the whole pattern case-sensitive, wrap all of it, as in `(?-i:\[list\]...\[/list\])`, because Python rejects `(?-i)` at the start of a pattern.

### Additional tag options

| Field | Type | Description |
|-------|------|-------------|
| `self_closing` | bool | The tag has no closing tag, as `[hr]` has none |
| `raw` | bool | The content is not parsed as BBCode, and regex tags leave it as written, as for `[code]`. A fence puts `{content}` on its own lines. When a template does that, the line break after the opening tag is dropped, and so is the one before the closing tag. A raw tag that is never closed holds the text up to the closing tag of a tag around it, or else to the end. An unclosed Markdown code fence does the same inside a block quote. So `[quote][code]x[/quote]` ends the code at `[/quote]`. `fix()` adds the missing closing tag there. There are two limits. A raw tag with a closing tag anywhere later is closed by it, even past the closing tag of the tag around it. And an unclosed raw tag inside a `[list]` runs to the end of the text, since regex tags rewrite lists first |
| `content_prefix` | string | A prefix for each line of the content, such as `"> "` for a block quote |
| `distribute` | bool | Apply the template to each line of the content separately, since every line becomes its own paragraph in the output. Whitespace at the start or end of the content, or of a line, moves outside the template as one space. `**` does not open or close next to whitespace. This holds for every `distribute` template, with or without delimiters, and not for a `raw` tag or one with `content_prefix`. A code fence and what it holds, a callout title, a block HTML tag and a rule are left as they are. A quote or list marker stays at the start of its line, so `[b]` around a quote or a code block marks up only the text |
| `skip_blank` | bool | Render the content alone, without the template, when it is empty or only whitespace. Bold, italic, underline, strikethrough, subscript, superscript and highlight set it in every built-in preset, so `[b][/b]` renders nothing, not `****`, which is a thematic break |
| `single_line` | bool | Join the lines of the content with single spaces, for markup such as a link's text that can't span paragraphs. Content that holds a code fence, a quote or a list item keeps its lines. The lines are joined before `template_block` and `distribute` look for a line break, so those two don't apply to a `single_line` tag. A `single_line` tag left unclosed ends at the first blank line in its content, and `fix()` closes it there |

In role mode, only `self_closing` and `raw` apply. The preset sets the other options for the role.

### Running time of regex tags

A regex tag runs on the whole input with Python's `re` module, before parsing, and bbcodex sets no time limit on it. So write each `pattern` and `sub_pattern` to take time linear in the length of the input. The output limit of `convert` bounds the size of the output, not the time spent, as [`SECURITY.md`](https://github.com/yyyyyyyan/bbcodex/blob/main/SECURITY.md) says.

A body that runs lazily to a closing tag, as in `\[list\]\s*([\s\S]*?)\[/list\]`, is quadratic when the closing tag is missing. From every opening tag, `re` scans to the end of the text before it gives up, so doubling the input quadruples the time. Two changes make such a pattern linear:

1. Stop the body at the next opening tag of the same pattern: `((?:(?!\[list\]).)*?)`. A list of another kind inside it is still converted. A list inside a list of the same kind is converted whole by neither form. The old pattern ends the outer list at the inner closing tag. The new one converts the inner list and leaves the outer `[list]` and its items as text. A regular expression can't match nested tags of one kind.
2. Make each whitespace run possessive, with `\s*+` or `\s++`. A possessive run gives back no characters, so `re` doesn't scan again after each one. For the same reason, an item pattern that checks `\s*$` at every position consumes each run with `\s++` instead.

The `[list]` tag definition above, before and after these changes:

```toml
# Before: quadratic on unclosed tags and on long whitespace runs
[tags.list_unordered]
pattern = '\[list\]\s*([\s\S]*?)\[/list\]'
replace = '{1}'
sub_pattern = '\[\*\]\s*(.*?)(?=\[\*\]|\s*$)'
sub_replace = "- {1}\n"

# After: linear
[tags.list_unordered]
pattern = '\[list\]\s*+((?:(?!\[list\]).)*?)\[/list\]'
replace = '{1}'
sub_pattern = '\[\*\]\s*+((?:(?!\[\*\])\S|\s++(?!$))*)(?=\[\*\]|\s*$)'
sub_replace = "- {1}\n"
```

To check a pattern, time it on its opening tag repeated with no closing tag. Time it also on one opening tag followed by a long run of spaces or line breaks. bbcodex compiles every pattern with `re.DOTALL` and `re.IGNORECASE`:

```python
import re
import time

FLAGS = re.DOTALL | re.IGNORECASE
CASES = [
    (r"\[list\]\s*([\s\S]*?)\[/list\]", "[list]" * 8000),
    (r"\[list\]\s*+((?:(?!\[list\]).)*?)\[/list\]", "[list]" * 8000),
    (r"\[list\]\s*([\s\S]*?)\[/list\]", "[list]" + " " * 8000),
    (r"\[list\]\s*+((?:(?!\[list\]).)*?)\[/list\]", "[list]" + " " * 8000),
    (r"\[\*\]\s*(.*?)(?=\[\*\]|\s*$)", "[*]a" + "\n" * 8000 + "x"),
    (r"\[\*\]\s*+((?:(?!\[\*\])\S|\s++(?!$))*)(?=\[\*\]|\s*$)", "[*]a" + "\n" * 8000 + "x"),
]
for pattern, text in CASES:
    start = time.process_time()
    re.sub(pattern, "", text, flags=FLAGS)
    print(f"{time.process_time() - start:.3f} s  {text[:8]!r}")
```

On one machine it prints the following, each pattern before and then after the changes:

```text
3.774 s  '[list][l'
0.001 s  '[list][l'
0.535 s  '[list]  '
0.000 s  '[list]  '
0.397 s  '[*]a\n\n\n\n'
0.000 s  '[*]a\n\n\n\n'
```

## Unknown tag handling

The `unknown_tags` setting sets what bbcodex does with a tag that the active profile doesn't define:

| Strategy | Behavior |
|----------|----------|
| `passthrough` | Keep the tag in the output as written (default). Its case and attributes stay, and no closing tag is added to one that was never closed, so `use [brackets] carefully` is unchanged |
| `strip` | Remove the tags but keep the content |
| `error` | Raise an `UnknownTagError` with the tag name and position |
