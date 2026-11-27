# Presets

A preset defines how each role renders in one Markdown flavor. A role is a construct such as strikethrough, a spoiler or a callout. Profiles map their tags to roles, so the preset decides the Markdown for every role-mapped tag on every profile.

## Built-in presets

| Preset | Layers | Description |
|--------|--------|-------------|
| `commonmark` | (none) | Strict CommonMark. Constructs that CommonMark lacks render as HTML. |
| `gfm` | `commonmark` | GitHub Flavored Markdown (default) |
| `github` | `gfm` | GitHub Markdown with Alerts |
| `reddit` | `commonmark` | Reddit Markdown, with no HTML |
| `obsidian` | `commonmark` | Obsidian Markdown, with callouts and highlights |

Pass a preset to the library:

```python
from bbcodex import BBCode

BBCode(preset="reddit").convert("[s]old[/s] [spoiler]twist[/spoiler]")
# '~~old~~ >!twist!<'
```

Or to the CLI:

```console
$ printf '[s]old[/s] [spoiler]twist[/spoiler]\n' | bbcodex convert --preset reddit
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

Every built-in preset defines these 24 roles. The table shows the tags of the `common` profile that map to each role, and the role's `template` in the `commonmark` preset. Some roles also set `template_with_attr`, `template_no_attr`, `template_block`, `template_inline`, `content_prefix`, `distribute` or `single_line`. The full definitions are in the preset files in `bbcodex/builtins/presets/`; `bbcodex profiles show` previews only each role's main template.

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
| `image` | `[img]` | `![image]({text|image})` |
| `quote` | `[quote]` | `{content}` |
| `code` | `[code]` | `` `{content}` `` |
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
| `table_header` | `[th]` | `<th>{content}</th>` |
| `table_cell` | `[td]` | `<td>{content}</td>` |

The roles that render a blockquote (`quote`, the callouts, and the `obsidian` spoiler) set `content_prefix = "> "`, so every line of the content stays inside the quote. In the middle of a line, a quote starts a paragraph of its own. The callouts and the spoiler set `template_inline` as well, so a one-line callout in the middle of a line is bold (`**{content}**`) and a one-line spoiler without a title is an inline `<details>` element (a spoiler with a title keeps its block form); the `reddit` spoiler is `>!{content}!<` in both places.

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
| `reddit` | `table_header` | `**{content}** ` |
| `reddit` | `table_cell` | `{content} ` |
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

BBCode(profile="gazelle", preset="reddit").convert("[hide]twist[/hide]")
# '>!twist!<'
```

## Preset files

A preset is a TOML file with a `description`, optional `layers`, and one `[roles.<name>]` table per role. The `gfm` preset builds on `commonmark` and changes one role:

```toml
# gfm.toml
description = "GitHub Flavored Markdown"
layers = ["commonmark"]

[roles.strikethrough]
template = "~~{content}~~"
distribute = true
```

A role definition uses the template fields of a [tag definition](profiles.md#tag-definition-fields), plus `content_prefix`, `distribute` and `single_line`, and must set at least one `template*` field. It may set `self_closing` for a role that takes no content, such as `hr`. A `[roles.<name>]` table replaces the layer's whole definition of that role, so it repeats every field it still needs. The `github` `note` role sets no `template_inline`, so it doesn't keep the inline form of the `commonmark` `note`. It may not set `raw`, `role` or the regex fields, because parsing belongs to the profile. Presets are built-in only.

## Presets and profiles

A profile describes a platform:

- which tags exist;
- how each tag parses (`raw`, `self_closing`, regex passes);
- which role each tag renders as.

A preset describes a Markdown flavor: how each role renders. A preset adds no tags, so a profile recognizes the same tags under every preset.

Any profile works with any preset. Here phpBB tags render as Reddit Markdown:

```python
from bbcodex import BBCode

BBCode(profile="phpbb", preset="reddit").convert("[s]old[/s] [sup]2[/sup]")
# '~~old~~ ^(2)'
```

A profile tag with a `template` renders as written under every preset. Use it for a tag that no role describes. The `common` profile gives `[color]` the template `{content}`:

```python
from bbcodex import BBCode

BBCode(preset="reddit").convert("[color=red]warm[/color]")
# 'warm'
```

## Inspecting presets

`bbcodex profiles show` lists a preset's roles:

```console
$ bbcodex profiles show gfm | head -n 12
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
