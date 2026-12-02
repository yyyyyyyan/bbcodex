# Presets

A preset defines how each role renders in one Markdown flavor. A role is a construct such as strikethrough, a spoiler or a callout. Profiles map their tags to roles, so the preset decides the Markdown for every role-mapped tag on every profile.

## Built-in presets

| Preset | Layers | Description |
|--------|--------|-------------|
| `commonmark` | (none) | Strict CommonMark. Constructs that CommonMark lacks render as HTML. |
| `gfm` | `commonmark` | GitHub Flavored Markdown (default) |
| `github` | `gfm` | GitHub Markdown with Alerts |
| `reddit` | `commonmark` | Reddit Markdown. Its roles write no HTML, though a profile's own template can |
| `obsidian` | `commonmark` | Obsidian Markdown, with callouts and highlights |

Pass a preset to the library:

```python
from bbcodex import BBCode

print(BBCode(preset="reddit").convert("[s]old[/s] [spoiler]twist[/spoiler]"))
```

```text
~~old~~ >!twist!<
```

Or to the CLI:

```bash
printf '[s]old[/s] [spoiler]twist[/spoiler]\n' | bbcodex convert --preset reddit
```

```text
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

Every built-in preset defines these 28 roles. The table shows the tags of the `common` profile that map to each role, and the role's `template` in the `commonmark` preset. Some roles also set `template_with_attr`, `template_no_attr`, `template_block`, `template_inline`, `template_item`, `variants`, `content_prefix`, `distribute`, `single_line` or `skip_blank`. The full definitions are in the preset files in `bbcodex/builtins/presets/`. `bbcodex profiles show` previews only each role's main template.

| Role | Tags in `common` | `commonmark` template |
|---|---|---|
| `bold` | `[b]` | `**{content}**` |
| `italic` | `[i]` | `*{content}*` |
| `underline` | `[u]` | `<u>{content}</u>` |
| `strikethrough` | `[s]` | `<del>{content}</del>` |
| `superscript` | `[sup]` | `<sup>{content}</sup>` |
| `subscript` | `[sub]` | `<sub>{content}</sub>` |
| `highlight` | `[highlight]` | `<mark>{content}</mark>` |
| `link` | `[url]` | `[{content}]({attr|url})` |
| `email` | `[email]` | `[{content}](mailto:{attr|url})` |
| `image` | `[img]` | `![{attr.alt}]({text|image})` |
| `quote` | `[quote]` | `{content}` |
| `code` | `[code]` | `` `{content}` ``, with a code block as `template_block` |
| `inline_code` | (none) | `` `{content}` `` |
| `preformatted` | `[pre]` | `` ```\n{content}\n``` `` |
| `spoiler` | `[spoiler]` | `<details><summary>Spoiler</summary>\n\n{content}\n\n</details>` |
| `hr` | `[hr]` | `---` |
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

A table cell and a table header have a blank line before and after their content. An HTML block ends at a blank line, and Markdown inside a cell, such as `**bold**` or a link, is read only after one.

The `list` role renders `[list]` and the `[*]` items directly inside it. Its `template_item` renders each item, and `{n}` in it is the item's number. Its `variants` pick the style from the attribute: `[list]` is a bullet list, and `[list=1]` is a numbered list. Markdown has no lettered or roman lists, so `[list=a]`, `[list=A]`, `[list=i]` and `[list=I]` are HTML `<ol>` lists with a `type`, in every preset but `reddit`, which numbers them. Any other attribute gives a bullet list. The lines of an item after its first are indented to its text, so a nested list, a quote or a code block stays in the item:

```python
from bbcodex import BBCode

source = "[list=1][*]Install[list][*]with pip[*]with uv[/list][*]Run [code]bbcodex[/code][/list]"
print(BBCode().convert(source))
```

```text
1. Install
   - with pip
   - with uv
2. Run `bbcodex`
```

The `list_ordered` role is a list that is numbered whatever its attribute, as bbcode.org's `[ol]` is.

The `list_item` role renders an item that is not directly inside a list, as a bullet of its own.

The roles that render a blockquote (`quote`, the callouts, and the `obsidian` spoiler) set `content_prefix = "> "`, so every line of the content stays inside the quote. Lines of text in the quote are joined by the preset's hard break, as outside a quote ([Line breaks](#line-breaks)). A callout's first line of content stays right under its type, such as `> [!NOTE]`, with no break after the type. In the middle of a line, a quote starts a paragraph of its own. The callouts and the spoiler set `template_inline` as well. So a one-line callout in the middle of a line is bold (`**{content}**`), and a one-line spoiler without a title is an inline `<details>` element. A spoiler with a title keeps its block form. The `reddit` spoiler is `>!{content}!<` in both places.

The other presets change these roles. A role that a preset doesn't list keeps the definition from the preset's layer.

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
| `reddit` | `image` | `[image]({text|url})` |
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

A platform profile can map its own tags to these roles. The `gazelle` profile maps `[hide]` to `spoiler`, so it follows the preset like `[spoiler]` does:

```python
from bbcodex import BBCode

print(BBCode(profile="gazelle", preset="reddit").convert("[hide]twist[/hide]"))
```

```text
>!twist!<
```

## Pipe tables

The `gfm`, `github`, `obsidian` and `reddit` presets set `pipe_table` on the four table roles: `table` on `table`, `row` on `table_row`, and `cell` on `table_cell` and `table_header`. Then a table whose rows hold only cells, each with one line of inline content, is a pipe table:

```python
from bbcodex import BBCode

table = """[table]
[tr][th]File[/th][th]Size[/th][/tr]
[tr][td]a|b.zip[/td][td][b]12[/b] MB[/td][/tr]
[tr][td]c.zip[/td][/tr]
[/table]"""
print(BBCode().convert(table))
```

```text
| File | Size |
| --- | --- |
| a\|b.zip | **12** MB |
| c.zip |  |
```

The first row is the header, whether its cells are `[th]` or `[td]`. Each row gets empty cells up to the widest row, since a flavor drops the cells past the header's. A `|` in a cell is escaped, in a code span and a link too, because it would end the cell.

A table renders with its role templates instead when:

- a cell holds a block or a line break
- the table or a row holds text, or a tag that is not a row or a cell
- the table has no row, or a row has no cell
- the table sits inside inline markup, such as bold

The `gfm`, `github` and `obsidian` templates write HTML. Reddit renders no HTML, so its templates write the text of each row on a line of its own.

## Preset files

A preset is a TOML file with a `description`, optional `layers`, `syntax` and `hard_break`, and one `[roles.<name>]` table per role. The `gfm` preset builds on `commonmark`, adds to `syntax`, and changes `strikethrough` and the four table roles. Its `strikethrough`:

```toml
# gfm.toml
description = "GitHub Flavored Markdown"
layers = ["commonmark"]
syntax = ["tables"]

[roles.strikethrough]
template = "~~{content}~~"
distribute = true
```

A role definition uses the template fields of a [tag definition](profiles.md#tag-definition-fields), plus `content_prefix`, `distribute`, `pipe_table`, `single_line` and `skip_blank`, and must set at least one `template*` field. It may set `self_closing` for a role that takes no content, such as `hr`. A `[roles.<name>]` table replaces the layer's whole definition of that role, so it repeats every field it still needs. The `github` `note` role sets no `template_inline`, so it doesn't keep the inline form of the `commonmark` `note`. It may not set `raw`, `role` or the regex fields, because parsing belongs to the profile. Presets are built-in only.

## Line breaks

A forum shows each line break of a post as a line break, and Markdown joins two lines of a paragraph. So `convert` ends the first of two lines of one paragraph with the preset's `hard_break`, a Markdown hard break. A blank line stays a paragraph break.

| Preset | `hard_break` |
|---|---|
| `commonmark`, `gfm`, `github` | `"\\"`, a backslash |
| `reddit`, `obsidian` | `"  "`, two spaces |

A preset that sets no `hard_break` takes the one of its last layer that has one. `""` puts each line in a paragraph of its own. The break goes only between two lines of one paragraph. Two lines of which either is a block, such as a heading, a quote, a list item, a code fence, a table, a rule or an HTML block, keep a blank line between them. A line that starts with `|` is text unless it belongs to a table. In a list item, the next line goes on the item's paragraph only when it starts at or right of the column where the item's text starts. Outside a list, any indent goes on the paragraph. On `gfm` and `github`, a bare URL at the end of a line becomes `<https://…>` before the backslash, or GFM would make the backslash part of the link. That holds with escaping off too, though only for that URL:

```python
from bbcodex import BBCode

print(BBCode().convert("[list][*]one\nmore\n[*]two[/list]\nsee https://example.com\nend"))
```

```text
- one\
  more

- two

see <https://example.com>\
end
```

## Flavor syntax

`convert` escapes plain text, so that the Markdown shows it as the platform did. It adds a backslash, or an entity for `<` and `&`, only where the Markdown would read a character as syntax. The CommonMark rules apply to every preset. An indent at the start of a line of text that would make a code block becomes three spaces, except in code. A preset's `syntax` list names the flavor's extra syntax, which is escaped too. The lists add up through `layers`, so `github` has the `strikethrough` and `tables` of `gfm` and its own `math`.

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

```text
\~5 x^2 $5 ==hi==
\~5 x\^2 $5 ==hi==
\~5 x^2 \$5 \==hi\==
```

An unknown name in `syntax` raises `ValueError`. Text that is Markdown already, as on boards that allow Markdown in posts, converts with `escape=False`, or `--no-escape` on the command line:

```python
from bbcodex import BBCode

print(BBCode().convert("1. *step* [b]x[/b]"))
print(BBCode(escape=False).convert("1. *step* [b]x[/b]"))
```

```text
1\. \*step\* **x**
1. *step* **x**
```

Some flavor syntax can't be escaped. GitHub turns `@name` into a mention and `#123` into a reference whatever comes before them. On GFM flavors, a URL that starts with `www.`, `http://` or `https://` still becomes a link, and so does an email address. Its scheme is one of those, so it can't run code.

GFM links such a URL as the Markdown writes it, up to the next space or `<`, so a backslash that escapes the text after it would become part of the link. With `autolinks`, once the Markdown is written, a bare URL whose run up to the next space holds a backslash, an entity such as `&amp;` or a `>` is written as an autolink, `<https://…>`, which holds no escapes. A `www.` URL becomes a link to `http://` and the URL, as GFM would make it. In the URL, an escaped character that URLs hold, such as `\~`, loses its backslash. The URL ends before a bracket, a backtick, `|`, `<`, `>` or another backslash, which a URL never holds as written, and before an entity, which renderers read differently in an autolink. Its trailing punctuation is left out, as GFM leaves it out. A URL in code, in a link's text or in HTML stays as it is, since GFM links none there:

```python
from bbcodex import BBCode

print(BBCode(preset="gfm").convert("see https://example.com[/url] and www.example.com/a_"))
```

```text
see <https://example.com>\[/url\] and [www.example.com/a](http://www.example.com/a)\_
```

## Presets and profiles

A profile describes a platform:

- which tags exist;
- how each tag parses (`raw`, `self_closing`, regex passes);
- which role each tag renders as.

A preset describes a Markdown flavor: how each role renders. A preset adds no tags, so a profile recognizes the same tags under every preset.

Any profile works with any preset. Here phpBB tags render as Reddit Markdown:

```python
from bbcodex import BBCode

print(BBCode(profile="phpbb", preset="reddit").convert("[s]old[/s] [sup]2[/sup]"))
```

```text
~~old~~ ^(2)
```

A profile tag with a `template` renders as written under every preset. Use it for a tag that no role describes. The `common` profile gives `[color]` the template `{content}`:

```python
from bbcodex import BBCode

print(BBCode(preset="reddit").convert("[color=red]warm[/color]"))
```

```text
warm
```

## Inspecting presets

`bbcodex profiles show` lists a preset's roles:

```bash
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
email          template  [{content}](mailto:{attr|url})
highlight      template  <mark>{content}</mark>
```

List all available profiles and presets:

```bash
bbcodex profiles list
```
