# Profiles

A profile describes one platform: which BBCode tags it recognizes, how each tag parses, and which [role](presets.md#roles) each tag renders as. Each profile is a TOML file that maps tag names to tag definitions. The active [preset](presets.md) renders the roles.

## Built-in profiles

| Profile | Layers | Description |
|---------|--------|-------------|
| `common` | --- | Universal BBCode tags shared by all platforms |
| `bbcode_org` | `common` | Tags from the bbcode.org reference |
| `phpbb` | `common` | phpBB forum software |
| `xenforo` | `common` | XenForo forum software |
| `vbulletin` | `common` | vBulletin forum software |
| `gazelle` | `common` | Gazelle tracker platform |
| `ggn` | `gazelle` | GGn (Gazelle-based) |
| `ops` | `gazelle` | OPS (Gazelle-based) |
| `red` | `gazelle` | RED (Gazelle-based) |
| `unit3d` | `common` | UNIT3D tracker platform |

Use a profile with the library:

```python
from bbcodex import BBCode

converter = BBCode(profile="phpbb")
```

Or from the CLI:

```bash
bbcodex convert --profile phpbb input.bbcode
```

## Layers

Profiles support **layers** --- a way to inherit tag definitions from other
profiles. For example, the `phpbb` profile layers on top of `common`, inheriting
all common tags and adding phpBB-specific ones.

```toml
# phpbb.toml
layers = ["common"]

# (simplified example)
[tags.php]
template = "```php\n{content}\n```"
raw = true
```

Layers are resolved recursively. When multiple layers define the same tag,
the last one wins (last-writer-wins semantics).

A layer file may only contain `description`, `layers`, and `tags`. Profile-level
settings such as `exclude_tags`, `markdown_preset`, and `unknown_tags` belong in
the profile that uses the layer; a layer that sets them is rejected.

## Excluding tags

A profile can exclude tags inherited from its layers using `exclude_tags`:

```toml
layers = ["common"]
exclude_tags = ["color", "size"]
```

## Custom profiles

Create a TOML file in your config directory:

```
~/.config/bbcodex/profiles/myprofile.toml
```

Or specify a custom directory:

```bash
bbcodex convert --profile myprofile --profile-dir ./profiles input.bbcode
```

From the library:

```python
converter = BBCode(profile="myprofile", profile_dirs=["./profiles"])
```

### Names

A profile, a layer and a preset are looked up by name, and the name is the file name without `.toml`. A name is accepted when it:

- is not empty, and does not start with `.`
- contains no `/`, no `\`, no `:` and no control character
- is not a Windows device name such as `nul`, `con` or `com1`, with or without an extension

Letters in any script, digits, `.`, `_`, `-` and spaces are fine, so `phpbb.v3` and `fórum` work. Any other name raises `InvalidNameError`, which keeps a name taken from user input, from `layers`, from `markdown_preset` or from `config.toml` from reaching a file outside the profile directories. An empty name is rejected too: only `None` selects the default.

```python
from bbcodex import BBCode, InvalidNameError

try:
    BBCode(profile="../secrets")
except InvalidNameError as error:
    print(error)
```

```
Invalid profile name '../secrets': a name must not be empty, start with '.', contain '/', '\' or ':' or a control character, or be a Windows device name such as 'nul'
```

`profiles list` and shell completion skip a file whose name is not accepted, and print one warning for each:

```
! Skipped ~/.config/bbcodex/profiles/.old.toml: Invalid profile name '.old': a name must not be empty, ...
```

The directories in `profile_dirs` and `--profile-dir` are trusted. bbcodex checks the name, not what the file is: a symbolic link inside one of these directories is followed, so a link can lead to a file outside it.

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
| `exclude_tags` | Tags to remove from the layers. See [Excluding tags](#excluding-tags). |
| `[tags.<name>]` | One tag definition. See [Tag definition fields](#tag-definition-fields). |

With this profile, `[strike]` follows the preset and `[rainbow]` keeps its template:

```console
$ printf '[strike]old[/strike] [sup]2[/sup] [rainbow]hi[/rainbow]\n' > post.bbcode
$ bbcodex convert --profile myforum --profile-dir profiles post.bbcode
~~old~~ ^(2) hi
$ bbcodex convert --profile myforum --profile-dir profiles --preset commonmark post.bbcode
<del>old</del> <sup>2</sup> hi
```

### Tag definition fields

A tag definition uses exactly one of three modes: role, template or regex. A tag may instead set only `self_closing = true`, as `[*]` and `[#]` do in `common`. Such a tag parses without a closing tag, but it has no rendering of its own, so it is handled like an [unknown tag](#unknown-tag-handling).

**Role mode** names a [role](presets.md#roles), and the active preset renders it. Use it for every tag that has a role: the tag then follows the preset.

```toml
[tags.hide]
role = "spoiler"

[tags.code]
role = "code"
raw = true
```

Only `raw` and `self_closing` may be set alongside `role`. Any other field is an error that names the field to remove:

```text
ValueError: Tag 's' sets role 'strikethrough' and also ['template']; the preset renders the role, so remove ['template'] or remove 'role'
```

A role that the preset does not define is also an error, raised when `BBCode` is created or `with_tags()` is called:

```text
ValueError: Tag 'blink' uses role 'blink', which preset 'gfm' does not define
```

From Python, pass a role-mode `TagDef` to `with_tags()` or `extra_tags`. It is bound to the instance's preset:

```python
from bbcodex import BBCode, TagDef

bb = BBCode(preset="obsidian").with_tags(mark=TagDef(role="highlight"))
bb.convert("[mark]key point[/mark]")
# '==key point=='
```

**Template mode** renders the tag as written, under every preset. Use it for a tag that no role describes. Templates use placeholders:

- `{content}` --- the tag's inner content, rendered as Markdown
- `{text}` --- the tag's inner content as text on one line, without Markdown
- `{attr}` --- the tag's attribute value (e.g., `[url=https://...]`)
- `{attr.0}` --- positional attribute
- `{attr.KEY}` --- named attribute

A template may use `{content}` only once. A template that repeats it would double the output at every level of nesting, so bbcodex raises `ValueError` for it. Use `{text}` for the other places, and wherever Markdown can't go, such as a link target:

```python
from bbcodex import BBCode, TagDef

bb = BBCode(extra_tags={"mail": TagDef(template="[{content}](mailto:{text|url})")})
bb.convert("[mail][b]me@example.com[/b][/mail]")
# '[**me@example.com**](mailto:me@example.com)'
```

A `{text}` or `{attr}` value is escaped for Markdown, so `[quote=[x](http://evil)]` shows its author as text, not as a link. A filter after the name, as in `{attr|url}`, names another place for the value:

| Filter | Use it for | What it does |
|---|---|---|
| `url` | a link target or autolink | Percent-encodes spaces, control characters, `<`, `>`, `(`, `)`, `\`, `"` and `'` |
| `image` | an image source | The same as `url`, and allows PNG, JPEG, GIF and WebP `data:image/` URLs |
| `html` | text inside an HTML block, such as `<summary>` | Escapes `&`, `<`, `>`, `"` and `'` |
| `raw` | a value that must stay as written | Inserts the value unchanged |

When a link target starts with a `url` or `image` value that uses `javascript:`, `vbscript:` or `data:`, the tag renders without the link. A target starts at the start of the template, or after `(`, `<`, `"`, `'`, `=` or whitespace, so `<a href="{attr|url}">` is checked too. A template that shows `{content}` gives the content, one that shows `{text}` gives the text, escaped, and one that shows neither gives nothing. An autolink, `<{text|url}>`, also renders without the link when its value has no scheme and is not an email address, because CommonMark would read it as an HTML tag or as text. This applies only where Markdown reads the brackets: not in a code block, a code span, or after a backslash. A target with a fixed scheme before the value, such as `mailto:{text|url}`, is not checked:

```python
from bbcodex import BBCode

BBCode().convert("[url=javascript:alert(1)]click me[/url]")
# 'click me'
```

Inside a fenced code block in the template, an unfiltered value is inserted as written. Only `html` makes a value safe inside HTML text or an HTML attribute that is not a URL: an unfiltered value in an HTML attribute, as in `<a title="{attr}">`, is escaped for Markdown, not for HTML. No check reads the scheme of an `html` value, so write a URL in an HTML attribute with `url`, as in `<a href="{attr|url}">`, or use a Markdown link. `{content}` takes no filter, because it is Markdown already. An unknown filter, and a filter on a fence line, where the value becomes the info string, raise `ValueError`.

The text in `{content}` is escaped by where the template puts it:

- In a code span or a fenced code block, it is inserted as written.
- In an HTML block, it is escaped for HTML. A template paragraph that starts with a tag that opens a CommonMark HTML block, such as `<table>` or `<td>`, is an HTML block. This holds only for a tag at the start of a line whose content has no line break. Elsewhere the content is Markdown, and it is escaped as Markdown.
- In a `$$` block on a preset with `math`, it stays TeX. Spaces break up `$$`, `<` and `](`, and line breaks become spaces, which TeX ignores. A `\` at the end gets a space, so it can't escape the closing `$$`.
- Anywhere else, it is escaped for Markdown, with the preset's [flavor syntax](presets.md#flavor-syntax).

In regex mode, `{1|url}` percent-encodes a group. Adjacent groups, as in `{1|url}{2|url}`, make one URL. Regex output has no tag to drop, so an unsafe URL also gets its `:` and `&` percent-encoded. A browser then reads it as a relative path. The Markdown that a replacement writes, such as `## `, is not escaped, and neither is a `{1|url}` group in a link target: a Markdown link's destination, an autolink or an HTML attribute. The text of a plain `{1}` group is escaped like any other text, and so is a `{1|url}` group anywhere else.

A tag with `distribute` can't use `{text}`, because each line would repeat the text of every line. A `distribute` template and a `content_prefix` can't contain a line break, because each level of nesting would multiply the lines. bbcodex raises `ValueError` for each of these.

Available template fields:

| Field | Used when |
|-------|-----------|
| `template` | Default template |
| `template_no_attr` | No attribute present |
| `template_with_attr` | Attribute present |
| `template_block` | Content contains one or more newlines |
| `template_inline` | The tag follows text on its line and the content contains no newlines (single-line). A tag with an attribute and a `template_with_attr` uses that template instead |

A tag with a `content_prefix` that follows text on its line, and has no usable `template_inline`, starts a paragraph of its own: a blank line goes before it and after it, so `text [quote]q[/quote] more` renders `text`, a quote, and `more`. After only a list or quote marker it stays on that line, inside the item. Inside a list item, the quote and the text after it are indented to the item. The spaces and line breaks that start the text after the quote are dropped. A tag whose template has no line break, such as bold, a link or a heading, cannot hold a block, so a quote inside it stays on the line (`**text > q more**`). The same holds for a tag whose template starts with a code fence, a rule (`---`) or a `<table>` or `<details>` tag, such as `[hr]`, `[pre]`, a multi-line `[code]`, `[table]` and a spoiler with a title: after text on its line it starts a paragraph of its own, and the text that follows it starts another, so `[hr]text` is `---`, a blank line and `text`, not `---text`.

A template line that holds only a code fence (three or more backticks or tildes, with an optional info string, indentation, `>` or a list marker before it) is lengthened when the content holds a run of the same character that is as long, and when the attribute does and sits on another line. The fence gets one more character than the longest run, so the content cannot close the block early. An attribute on a fence line becomes the info string of that fence, with backticks removed for a backtick fence. A code span around `{content}` gets a delimiter one backtick longer than any backtick run in the content, and is padded with a space on each side when the content starts or ends with a backtick or has a space at both ends. An attribute is joined onto one line wherever a template uses it. A line that holds a fence and `{content}` is left as written.

**Regex mode** uses `pattern` and `replace` for structural transforms (e.g., lists):

```toml
[tags.list_unordered]
pattern = '\[list\]\s*+((?:(?!\[list\]).)*?)\[/list\]'
replace = '{1}'
sub_pattern = '\[\*\]\s*+((?:(?!\[\*\])\S|\s++(?!$))*)(?=\[\*\]|\s*$)'
sub_replace = "- {1}\n"
```

`validate()` and `fix()` do not check the text that a regex tag matches, because `convert()` rewrites it into Markdown. They hide it, so a `[b]` that opens in a list and closes after it is not paired, and `fix()` returns that text as written, so `fix("[[Page]]")` is `[[Page]]`. A position in a validation issue is still an offset into the source.

This tag definition takes time linear in the length of the input. [Running time of regex tags](#running-time-of-regex-tags) says what keeps a pattern linear.

Both patterns match without regard to case, as the parser does for tag names, so `[LIST]` and `[List]` match `\[list\]`. Text that a group captures keeps its case. Literal text in the pattern, such as the `pound` in `\[char\]pound\[/char\]`, is case-insensitive too. To make part of a pattern case-sensitive, wrap it in `(?-i:...)`. To make the whole pattern case-sensitive, wrap all of it, as in `(?-i:\[list\]...\[/list\])`: Python rejects `(?-i)` at the start of a pattern.

### Additional tag options

| Field | Type | Description |
|-------|------|-------------|
| `self_closing` | bool | Tag has no closing tag (e.g., `[hr]`) |
| `raw` | bool | Content is not parsed as BBCode, and regex passes leave it untouched (e.g., `[code]`). When the template puts `{content}` on its own lines, as a fence does, one newline after the opening tag and one before the closing tag are dropped. A raw tag that is never closed holds the text up to the closing tag of a tag that is open around it, or else the rest of the text, as an unclosed Markdown code fence does inside a block quote; so `[quote][code]x[/quote]` ends the code at `[/quote]`. `fix()` adds the missing closing tag there. Two limits: a raw tag that has a closing tag anywhere later in the text is closed by it, even past the closing tag of the tag around it; and inside a `[list]` an unclosed raw tag still runs to the end of the text, because the regex tags that rewrite `[list]` and `[*]` run first |
| `content_prefix` | string | Prefix for each content line (e.g., `"> "` for blockquotes) |
| `distribute` | bool | Apply the template to each line of multi-line content separately, since every line becomes its own paragraph in the output. Whitespace at the start or end of the content (or of a line) moves outside the template as one space, because `**` does not open or close next to whitespace. This holds for every `distribute` template, with or without delimiters, and does not apply to a `raw` tag or one with `content_prefix`. A code fence and what it holds, a callout title, a block HTML tag and a rule are left as they are, and a quote or list marker stays at the start of its line, so `[b]` around a quote or a code block marks up only the text |
| `skip_blank` | bool | Render the content alone, without the template, when it is empty or only whitespace. Bold, italic, underline, strikethrough, subscript, superscript and highlight set it in every built-in preset, so `[b][/b]` renders nothing, not `****`, which is a thematic break |
| `single_line` | bool | Join the lines of the content with single spaces, for markup such as a link's text that can't span paragraphs. Content that holds a code fence, a quote or a list item keeps its lines. The lines are joined before `template_block` and `distribute` look for a line break, so those two don't apply to a `single_line` tag |

In role mode, only `self_closing` and `raw` apply. The preset sets the other options for the role.

### Running time of regex tags

A regex tag runs on the whole input with Python's `re` module, before parsing, and bbcodex sets no time limit on it. So write each `pattern` and `sub_pattern` to take time linear in the length of the input. The output limit of `convert` bounds the size of the output, not the time spent, as [`SECURITY.md`](https://github.com/yyyyyyyan/bbcodex/blob/main/SECURITY.md) says.

A body that runs lazily to a closing tag, as in `\[list\]\s*([\s\S]*?)\[/list\]`, is quadratic when the closing tag is missing. From every opening tag, `re` scans to the end of the text before it gives up, so doubling the input quadruples the time. Two changes make such a pattern linear:

1. Stop the body at the next opening tag of the same pattern: `((?:(?!\[list\]).)*?)`. A list of another kind inside it is still converted. A list inside a list of the same kind is converted whole by neither form. The old pattern ends the outer list at the inner closing tag, and the new one converts the inner list and leaves the outer `[list]` and its items as text. A regular expression can't match nested tags of one kind.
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

To check a pattern, time it on its opening tag repeated with no closing tag, and on one opening tag followed by a long run of spaces or line breaks. bbcodex compiles every pattern with `re.DOTALL` and `re.IGNORECASE`:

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

The `unknown_tags` setting controls what happens when bbcodex encounters a tag
that isn't defined in the active profile:

| Strategy | Behavior |
|----------|----------|
| `passthrough` | Keep the tags in the output exactly as written (default): case, attributes and all, and no closing tag is added to one that was never closed, so `use [brackets] carefully` is unchanged |
| `strip` | Remove the tags but keep the content |
| `error` | Raise an `UnknownTagError` with the tag name and position |
