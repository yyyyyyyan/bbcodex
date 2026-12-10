# Presets

A preset defines how each role renders in one Markdown flavor. A role is a construct such as strikethrough, a spoiler or a callout. Profiles map their tags to roles, so the preset decides the Markdown for every tag that has a role, in every profile.

## Built-in presets

| Preset | Layers | Description |
|--------|--------|-------------|
| `commonmark` | (none) | Strict CommonMark. Constructs that CommonMark lacks render as HTML. |
| `gfm` | `commonmark` | GitHub Flavored Markdown (default) |
| `github` | `gfm` | GitHub Markdown with Alerts |
| `reddit` | `commonmark` | Reddit Markdown. Reddit doesn't show HTML, so no role in this preset writes any. A tag with a template of its own in the profile still writes that template as it is |
| `obsidian` | `commonmark` | Obsidian Markdown, with callouts and highlights |

bbcodex loads presets from these five files only. To render a flavor of your own, build a preset in Python, as [Presets in Python](#presets-in-python) describes. A preset for another flavor that others can use too is added to bbcodex itself, as [Adding a preset](../contributing.md#adding-a-preset) describes.

Pass a preset to the library:

```python
from bbcodex import BBCode

print(BBCode(preset="reddit").convert("[s]old[/s] [spoiler]twist[/spoiler]"))
```

```markdown
~~old~~ >!twist!<
```

`Preset` holds the names of the built-in presets, so an editor can complete them. Each member is a string equal to the preset's name, so `Preset.REDDIT` selects the same preset as `"reddit"`:

```python
from bbcodex import BBCode, Preset

print(BBCode(preset=Preset.REDDIT).convert("[s]old[/s]"))
```

```markdown
~~old~~
```

Or to the CLI:

```bash { .cli }
printf '[s]old[/s] [spoiler]twist[/spoiler]\n' | bbcodex convert --preset reddit
```

```markdown
~~old~~ >!twist!<
```

The same input gives different Markdown under each preset:

```python
from bbcodex import BBCode

for preset in ["commonmark", "gfm", "github", "reddit", "obsidian"]:
    print(preset, BBCode(preset=preset).convert("[s]old[/s] [u]new[/u]"))
```

```text
commonmark <del>old</del> <u>new</u>
gfm ~~old~~ <u>new</u>
github ~~old~~ <ins>new</ins>
reddit ~~old~~ new
obsidian ~~old~~ <u>new</u>
```

## Which preset applies

The library uses the first of these that is set:

1. The `preset` argument of `BBCode`.
2. The profile's `markdown_preset`.
3. `gfm`.

The CLI uses the first of these that is set:

1. The `--preset` option.
2. The profile's `markdown_preset`.
3. `default_preset` in the [configuration file](configuration.md).
4. `gfm`.

## Roles

Every built-in preset defines these 30 roles. The table shows the tags of the `common` profile that map to each role, and the role's `template` in the `commonmark` preset. Some roles also set `template_with_attr`, `template_no_attr`, `template_block`, `template_inline`, `template_item`, `variants`, `content_prefix`, `distribute`, `single_line` or `skip_blank`. The full definitions are in the preset files in `bbcodex/builtins/presets/`. `bbcodex profiles show` shows only the main template of each role.

| Role | Tags in `common` | `commonmark` template |
|---|---|---|
| `bold` | `[b]` | `**{content}**` |
| `italic` | `[i]` | `*{content}*` |
| `underline` | `[u]` | `<u>{content}</u>` |
| `strikethrough` | `[s]` | `<del>{content}</del>` |
| `superscript` | `[sup]` | `<sup>{content}</sup>` |
| `subscript` | `[sub]` | `<sub>{content}</sub>` |
| `highlight` | `[highlight]` | `<mark>{content}</mark>` |
| `link` | `[url]` | A Markdown link, in the block after this table |
| `email` | `[email]` | A `mailto:` link, in the block after this table |
| `image` | `[img]` | A Markdown image, in the block after this table |
| `quote` | `[quote]` | `{content}` |
| `code` | `[code]` | `` `{content}` ``, with a code block as `template_block` |
| `inline_code` | (none) | `` `{content}` `` |
| `kbd` | (none) | `<kbd>{content}</kbd>`, and `` `{content}` `` in `reddit`, which shows no HTML |
| `preformatted` | `[pre]` | `` ```\n{content}\n``` `` |
| `spoiler` | `[spoiler]` | `<details><summary>Spoiler</summary>\n\n{content}\n\n</details>` |
| `hr` | `[hr]` | `---` |
| `heading` | (none) | `**{content}**`, with a variant for each level from `# {content}` to `###### {content}` |
| `note` | `[note]` | `> **Note:**\n{content}` |
| `tip` | (none) | `> **Tip:**\n{content}` |
| `important` | `[important]` | `> **Important:**\n{content}` |
| `warning` | `[alert]`, `[warning]` | `> **Warning:**\n{content}` |
| `caution` | (none) | `> **Caution:**\n{content}` |
| `table` | `[table]` | `<table>\n{content}</table>` |
| `table_row` | `[tr]` | `<tr>\n{content}</tr>\n` |
| `table_header` | `[th]` | `<th>\n\n{content}\n\n</th>` |
| `table_cell` | `[td]` | `<td>\n\n{content}\n\n</td>` |
| `list` | `[list]` | `{content}`, with `template_item = "- {content}"` |
| `list_ordered` | (none) | `{content}`, with `template_item = "{n}. {content}"` |
| `list_item` | `[*]` | `- {content}` |

The `link`, `email` and `image` templates hold a `|`, which would end a cell of the table on some renderers, so here are their whole definitions in `commonmark`:

```toml
[roles.link]
template = "[{content}]({attr.0|url})"
template_no_attr = "<{text|url}>"
single_line = true

[roles.email]
template = "[{content}](mailto:{attr.0|url})"
template_no_attr = "[{content}](mailto:{text|url})"
single_line = true

[roles.image]
template = "![{attr.alt}]({text|image})"
```

A table cell and a table header have a blank line before and after their content. An HTML block ends at a blank line, so a renderer reads the Markdown inside a cell, such as `**bold**` or a link, only after one.

The `list` role renders `[list]` and the `[*]` items directly inside it. Its `template_item` renders each item, and `{n}` in it is the item's number. Its `variants` pick the style from the attribute: `[list]` is a bullet list, and `[list=1]` is a numbered list. A quoted value picks the same style, so `[list="1"]` is a numbered list too. Markdown has no lettered or roman lists, so `[list=a]`, `[list=A]`, `[list=i]` and `[list=I]` are HTML `<ol>` lists with a `type`, in every preset but `reddit`, which numbers them. Any other attribute gives a bullet list. The lines of an item after the first are indented to line up with its text, so a nested list, a quote or a code block stays in the item:

```python
from bbcodex import BBCode

source = (
    "[list=1][*]Install[list][*]with pip[*]with uv[/list]"
    "[*]Run [code]bbcodex[/code][/list]"
)
print(BBCode().convert(source))
```

```markdown
1. Install
   - with pip
   - with uv
2. Run `bbcodex`
```

The `list_ordered` role is a list that is always numbered, whatever its attribute, as `[ol]` is in the [bbcode.org reference][bbcode-org].

[bbcode-org]: https://www.bbcode.org/reference.php

The `list_item` role renders an item that is not directly inside a list, as a bullet of its own.

The `heading` role renders a heading, and its variants `1` to `6` are the levels: `1` is `# {content}`, and `6` is `###### {content}`. A tag picks the level with its attribute, as XenForo's `[heading=2]` does, or with `variant`, as UNIT3D's `[h2]` does in [role mode](profiles.md#role-mode). Each level from 1 to 6 is a heading, also one that the platform itself doesn't have, such as XenForo's `[heading=5]`. A heading with no level, or with any other level, such as `7` or `02`, is the bold line `**{content}**`. A heading's content stays on one line, and an empty heading renders nothing. A heading of level 1 to 6 next to text on its line gets a paragraph of its own, and the bold line stays in its line:

```python
from bbcodex import BBCode

bb = BBCode(profile="xenforo")
print(bb.convert("Intro [heading=2]Setup[/heading] then text."))
```

```markdown
Intro

## Setup

then text.
```

The roles that render a blockquote (`quote`, the callouts, and the `obsidian` spoiler) set `content_prefix = "> "`, so every line of the content stays inside the quote. Lines of text in the quote are joined by the preset's hard break, as they are outside a quote: see [Line breaks](#line-breaks). A callout's first line of content stays right under its type, such as `> [!NOTE]`, with no break after the type. In the middle of a line, a quote starts a paragraph of its own.

A role with a `template_inline` has an inline form for a tag in the middle of a line, and a role without one has none. Every built-in preset gives the five callouts `template_inline = "**{content}**"`, so a one-line callout in the middle of a line is bold. The `commonmark`, `gfm`, `github` and `obsidian` spoilers set one too: a one-line spoiler without a title is an inline `<details>` element, and a spoiler with a title keeps its block form. The `reddit` spoiler sets none, because its `>!{content}!<` already fits in a line.

The other presets change the roles in the next table. A role that a preset doesn't list keeps the definition from the preset's layer.

| Preset | Role | Template |
|---|---|---|
| `gfm` | `strikethrough` | `~~{content}~~` |
| `github` | `underline` | `<ins>{content}</ins>` |
| `github` | `note` | `> [!NOTE]\n{content}` |
| `github` | `tip` | `> [!TIP]\n{content}` |
| `github` | `important` | `> [!IMPORTANT]\n{content}` |
| `github` | `warning` | `> [!WARNING]\n{content}` |
| `github` | `caution` | `> [!CAUTION]\n{content}` |
| `reddit` | `underline` | `{content}` |
| `reddit` | `strikethrough` | `~~{content}~~` |
| `reddit` | `superscript` | `^({content})` |
| `reddit` | `subscript` | `{content}` |
| `reddit` | `highlight` | `{content}` |
| `reddit` | `email` | `{content}` |
| `reddit` | `image` | A link with the text `image`, in the block after this table |
| `reddit` | `spoiler` | `>!{content}!<` |
| `reddit` | `table` | `{content}` |
| `reddit` | `table_row` | `{content}\n` |
| `reddit` | `table_header` | `**{content}**` and a space |
| `reddit` | `table_cell` | `{content}` and a space |
| `reddit` | `list` | `{n}. {content}` items for `[list=a]`, `[list=A]`, `[list=i]` and `[list=I]` |
| `obsidian` | `strikethrough` | `~~{content}~~` |
| `obsidian` | `highlight` | `=={content}==` |
| `obsidian` | `spoiler` | `> [!info]- Spoiler\n{content}` |
| `obsidian` | `note` | `> [!note]\n{content}` |
| `obsidian` | `tip` | `> [!tip]\n{content}` |
| `obsidian` | `important` | `> [!important]\n{content}` |
| `obsidian` | `warning` | `> [!warning]\n{content}` |
| `obsidian` | `caution` | `> [!caution]\n{content}` |

The `reddit` preset has no inline image, so its `image` role writes a link:

```toml
[roles.image]
template = "[image]({text|url})"
```

A platform profile can map its own tags to these roles. The `gazelle` profile maps `[hide]` to `spoiler`, so it follows the preset as `[spoiler]` does:

```python
from bbcodex import BBCode

print(BBCode(profile="gazelle", preset="reddit").convert("[hide]twist[/hide]"))
```

```markdown
>!twist!<
```

## Pipe tables

The `gfm`, `github`, `obsidian` and `reddit` presets set `pipe_table` on the four table roles: `table` on `table`, `row` on `table_row`, and `cell` on `table_cell` and `table_header`. With these set, a table whose rows hold only cells, each with one line of inline content, renders as a pipe table:

```python
from bbcodex import BBCode

table = """[table]
[tr][th]File[/th][th]Size[/th][/tr]
[tr][td]a|b.zip[/td][td][b]12[/b] MB[/td][/tr]
[tr][td]c.zip[/td][/tr]
[/table]"""
print(BBCode().convert(table))
```

```markdown
| File | Size |
| --- | --- |
| a\|b.zip | **12** MB |
| c.zip |  |
```

The first row is the header, whether its cells are `[th]` or `[td]`. Each row gets empty cells until it is as wide as the widest row, because a flavor drops the cells past the header's last one. A `|` in a cell is escaped, even in a code span or a link, because it would end the cell.

A table renders with its role templates instead when:

- a cell holds a block or a line break
- the table or a row holds text, or a tag that is not a row or a cell
- the table has no row, or a row has no cell
- the table sits inside inline markup, such as bold

The `gfm`, `github` and `obsidian` templates write HTML. Reddit renders no HTML, so its templates write the text of each row on a line of its own.

## Preset files

The built-in presets are TOML files in `bbcodex/builtins/presets/`. bbcodex loads preset files only from there, so this section is for [adding a preset](../contributing.md#adding-a-preset) to bbcodex, for reading one, or for the fields of a [preset in Python](#presets-in-python).

A preset has a `description`, optional `layers`, `syntax` and `hard_break`, and one `[roles.<name>]` table per role. The `gfm` preset builds on `commonmark`, adds to `syntax`, and changes `strikethrough` and the four table roles. This is the start of `gfm.toml`, with the whole `strikethrough` role:

```toml
description = "GitHub Flavored Markdown"
layers = ["commonmark"]
syntax = ["autolinks", "strikethrough", "tables"]

[roles.strikethrough]
template = "~~{content}~~"
distribute = true
skip_blank = true
```

A role definition uses the template fields of a [tag definition](profiles.md#tag-definition-fields), plus `content_prefix`, `distribute`, `pipe_table`, `single_line`, `skip_blank` and `text_pattern`, and must set at least one `template*` field. It may set `self_closing` for a role that takes no content, such as `hr`. It may not set `raw`, `role` or the regex fields, because parsing belongs to the profile.

A `[roles.<name>]` table replaces the layer's whole definition of that role, so it repeats every field that it still needs. The `reddit` `spoiler` sets no `template_inline`, so it doesn't keep the inline `<details>` form of the `commonmark` `spoiler`. Without `skip_blank = true`, `[s][/s]` would render as `~~~~`.

## Presets in Python

`PresetDef` is a preset that you build in Python and pass to `BBCode` in place of a preset name. It has the fields of a [preset file](#preset-files), with the same rules: `roles`, `layers`, `syntax` and `hard_break`. Each role definition is a [`TagDef`](../api.md#bbcodex.TagDef). Each layer is the name of a built-in preset, such as `Preset.GFM`, or another `PresetDef`.

This preset builds on `gfm` and renders the `underline` and `spoiler` roles as a chat platform's Markdown does:

```python
from bbcodex import BBCode, Preset, PresetDef, TagDef

chat = PresetDef(
    layers=[Preset.GFM],
    roles={
        "underline": TagDef(template="__{content}__"),
        "spoiler": TagDef(template="||{content}||"),
    },
)
print(BBCode(preset=chat).convert("[u]new[/u] [s]old[/s] [spoiler]twist[/spoiler]"))
```

```markdown
__new__ ~~old~~ ||twist||
```

bbcodex checks a `PresetDef` when you build it, by the rules of a preset file. A field that breaks one of them raises `ValueError` there, a value of the wrong type raises `TypeError`, and a layer name that is not a [valid name](profiles.md#names) raises `InvalidNameError`. A role field that only a profile's tag may set counts as set when it differs from its default, so `TagDef(template="x", raw=False)` is a valid role definition. A layer name is looked up when you create `BBCode`, and one that names no built-in preset raises `PresetNotFoundError`.

The preset must define, itself or through its layers, every role that the profile's tags use. `BBCode` raises `ValueError` when it doesn't, even if the text has no tag with that role. A preset that builds on a built-in preset defines every role. A `syntax` value names a [flavor extension](#flavor-syntax) that bbcodex already escapes, so a preset can't add a new kind of syntax.

## Line breaks

A forum shows each line break of a post as a line break, but Markdown joins the lines of a paragraph. So when two lines belong to one paragraph, `convert` ends the first with the preset's `hard_break`, which is a Markdown hard break. A blank line stays a paragraph break.

| Preset | `hard_break` |
|---|---|
| `commonmark`, `gfm`, `github` | `"\\"`, a backslash |
| `reddit`, `obsidian` | `"  "`, two spaces |

Here a line break inside a list item and one after a bare URL each become a hard break, under `gfm`:

```python
from bbcodex import BBCode

source = "[list][*]one\nmore\n[*]two[/list]\nsee https://example.com\nend"
print(BBCode().convert(source))
```

```markdown
- one\
  more

- two

see <https://example.com>\
end
```

The break goes only between two lines of one paragraph. When either of two lines is a block, such as a heading, a quote, a list item, a code fence, a table, a rule or an HTML block, the two keep a blank line between them. A line that starts with `|` is text unless it belongs to a table.

In a list item, the next line joins the item's paragraph only when it starts at the column where the item's text starts, or to the right of it. Outside a list, a line with any indent joins the paragraph.

On `gfm` and `github`, a bare URL at the end of a line becomes `<https://…>` before the backslash, because GFM would otherwise make the backslash part of the link. This holds with escaping off too, for that URL only.

A preset that sets no `hard_break` takes it from the last of its layers that sets one. With `hard_break = ""`, each line becomes a paragraph of its own.

## Flavor syntax

`convert` escapes plain text, so that the Markdown shows it as the platform did. It adds a backslash, or an entity for `<` and `&`, only where the Markdown would read a character as syntax. The CommonMark rules apply to every preset. An indent that would turn a line of text into a code block becomes three spaces, except in code. A preset's `syntax` list names the flavor's extra syntax, which is escaped too. The lists add up through `layers`, so `github` has the `strikethrough` and `tables` of `gfm` and its own `math`.

| Extension | What it escapes | Built-in presets |
|---|---|---|
| `autolinks` | Nothing: it writes a bare URL as `<…>` when GFM would take an escape, an entity or `>` into its link | `gfm`, `github` |
| `strikethrough` | `~`, unless spaces surround it | `gfm`, `github`, `reddit`, `obsidian` |
| `tables` | Each pipe in a line shaped like a table's delimiter row | `gfm`, `github`, `reddit`, `obsidian` |
| `math` | `$` | `github`, `obsidian` |
| `superscript` | `^` | `reddit` |
| `reddit_spoiler` | `>` before `!` | `reddit` |
| `highlight` | `=` before `=` | `obsidian` |
| `obsidian_comments` | `%` before `%` | `obsidian` |
| `obsidian_tags` | `#` that starts a word before a letter, `_`, `-` or `/` | `obsidian` |
| `obsidian_block_ids` | `^` that starts a block ID at the end of a line | `obsidian` |

```python
from bbcodex import BBCode

for preset in ("gfm", "reddit", "obsidian"):
    print(BBCode(preset=preset).convert("~5 x^2 $5 ==hi=="))
```

```markdown
\~5 x^2 $5 ==hi==
\~5 x\^2 $5 ==hi==
\~5 x^2 \$5 \==hi\==
```

An unknown name in `syntax` raises `ValueError`. For text that is already Markdown, as on platforms that allow Markdown in posts, convert with `escape=False`, or with `--no-escape` on the command line:

```python
from bbcodex import BBCode

print(BBCode().convert("1. *step* [b]x[/b]"))
print(BBCode(escape=False).convert("1. *step* [b]x[/b]"))
```

```markdown
1\. \*step\* **x**
1. *step* **x**
```

Some flavor syntax can't be escaped. GitHub turns `@name` into a mention and `#123` into a reference whatever comes before them. On GFM flavors, a URL that starts with `www.`, `http://` or `https://` still becomes a link, and so does an email address. The URL's link goes to an `http:` or `https:` address and the email's to a `mailto:` one, so neither can run code. The platform adds these links after it renders the Markdown, so they are outside what bbcodex controls, as the [security policy](../security.md) says.

On `gfm` and `github`, a bare URL that an escape would break is written as an autolink:

```python
from bbcodex import BBCode

source = "see https://example.com[/url] and www.example.com/a_"
print(BBCode(preset="gfm").convert(source))
```

```markdown
see <https://example.com>\[/url\] and [www.example.com/a](http://www.example.com/a)\_
```

GFM links a bare URL as it stands in the Markdown, up to the next space or `<`, so a backslash that escapes the text after the URL would become part of the link. With `autolinks`, bbcodex looks at each bare URL after it has written the Markdown. When the text from the URL to the next space holds a backslash, an entity such as `&amp;`, or a `>`, bbcodex writes the URL as `<https://…>`, which holds no escapes. A `www.` URL becomes a link to `http://` followed by the URL, as GFM would make it.

In such a URL, an escaped character that a URL can hold, such as `\~`, loses its backslash. The URL ends before a bracket, a backtick, `|`, `<`, `>` or another backslash, which a URL never holds as written, and before an entity, which renderers read differently in an autolink. Its trailing punctuation is left out, as GFM leaves it out. A URL in code, in a link's text or in HTML stays as it is, because GFM links no URL there.

## Presets and profiles

A profile describes a platform:

- which tags exist;
- how each tag parses (`raw`, `self_closing`, regex passes);
- which role each tag renders as.

A preset describes a Markdown flavor: how each role renders. A preset adds no tags, so a profile recognizes the same tags under every preset.

Any profile works with any built-in preset. Here phpBB tags render as Reddit Markdown:

```python
from bbcodex import BBCode

bb = BBCode(profile="phpbb", preset="reddit")
print(bb.convert("[s]old[/s] [sup]2[/sup]"))
```

```markdown
~~old~~ ^(2)
```

A profile's tag that has a `template` renders as the template says under every preset. Use it for a tag that no role describes. The `common` profile gives `[color]` the template `{content}`:

```python
from bbcodex import BBCode

print(BBCode(preset="reddit").convert("[color=red]warm[/color]"))
```

```markdown
warm
```

## Inspecting presets

`bbcodex profiles show` lists a preset's roles, with each role's main template. It is a summary: a role's other templates, its variants and its pipe-table form don't show, and they can change the Markdown for a given tag.

```bash { .cli }
bbcodex profiles show gfm | head -n 12
```

```text
gfm
GitHub Flavored Markdown

Layers: commonmark → gfm

Role           Type      Mapping
bold           template  **{content}**
caution        template  > **Caution:**
                         {content}
code           template  `{content}`
email          template  [{content}](mailto:{attr.0|url})
heading        template  **{content}**
```

To see what a preset writes for a given post, convert the post with it. The `spoiler` template in the summary says `Spoiler`, but a spoiler with a title uses `template_with_attr`, which shows the title:

```bash { .cli }
printf '[spoiler=Ending]twist[/spoiler]\n' | bbcodex convert --preset gfm
```

```markdown
<details><summary>Ending</summary>

twist

</details>
```

List all available profiles and presets:

```bash
bbcodex profiles list
```
