# bbcodex

[![PyPI](https://img.shields.io/pypi/v/bbcodex?style=flat-square)](https://pypi.org/project/bbcodex/)
[![Python](https://img.shields.io/pypi/pyversions/bbcodex?style=flat-square)](https://pypi.org/project/bbcodex/)
[![License](https://img.shields.io/github/license/yyyyyyyan/bbcodex?style=flat-square)](https://github.com/yyyyyyyan/bbcodex/blob/main/COPYING)
[![CI](https://img.shields.io/github/actions/workflow/status/yyyyyyyan/bbcodex/ci.yml?style=flat-square&label=CI)](https://github.com/yyyyyyyan/bbcodex/actions/workflows/ci.yml)

bbcodex converts BBCode, the markup of many forums and trackers, to Markdown. It is a Python library with no runtime dependencies, and a command-line tool.

bbcodex is for moving posts from a forum or tracker to a place that reads Markdown, such as GitHub, Reddit or Obsidian. To show BBCode as HTML on a web page, use the [`bbcode`](https://pypi.org/project/bbcode/) package.

## Install

```bash
pip install bbcodex
pip install "bbcodex[cli]"
```

The first command installs the library. The second also installs the `bbcodex` command, which uses Typer and Rich.

## Convert BBCode

```python
from bbcodex import BBCode

bb = BBCode(profile="phpbb")
print(bb.convert("[b]Hello[/b] [url=https://example.com]world[/url]"))
```

```text
**Hello** [world](https://example.com)
```

Text that Markdown would read as syntax is escaped, so it shows as written:

```python
print(bb.convert("Use 2*3*4, not <b>, and [b]bold[/b]."))
```

```text
Use 2\*3\*4, not &lt;b>, and **bold**.
```

Each line break between lines of text becomes a hard break, a backslash at the end of the line, because Markdown would join the lines that a forum shows one under another. A blank line stays a paragraph break. Inside a quote or a list item, the same holds. A line next to a block, such as a heading, a list or a code block, keeps a blank line instead. Code keeps its lines:

```python
print(bb.convert("Alice Smith\n12 High Street\nLondon\n\nHello"))
```

```text
Alice Smith\
12 High Street\
London

Hello
```

The `reddit` and `obsidian` presets end the line with two spaces instead.

## Markdown output

A preset sets the Markdown flavor that bbcodex writes. Pass its name as `preset`. The default is `gfm`.

| Preset | Flavor | What it writes |
|---|---|---|
| `commonmark` | CommonMark | HTML where CommonMark has no syntax, such as `<del>`, `<u>`, and `<details>` for a spoiler |
| `gfm` | GitHub Flavored Markdown | `~~strikethrough~~`, pipe tables, and HTML elsewhere as `commonmark` does |
| `github` | GitHub | What `gfm` writes, with `<ins>` for underline, and alerts: `[note]` becomes `> [!NOTE]` |
| `reddit` | Reddit | `>!spoiler!<`, `^(superscript)`, pipe tables, and plain text where Reddit has no syntax, such as underline. Its roles write no HTML, though a profile's own template can |
| `obsidian` | Obsidian | Callouts such as `> [!note]`, `==highlight==`, pipe tables, and a folded callout for a spoiler on its own line |

The same note under three presets:

```python
notes = [BBCode(preset=p).convert("[note]Back up first.[/note]") for p in ("gfm", "github", "obsidian")]
print("\n\n".join(notes))
```

```text
> **Note:**
> Back up first.

> [!NOTE]
> Back up first.

> [!note]
> Back up first.
```

The [presets guide](https://yyyyyyyan.github.io/bbcodex/guide/presets/) shows how each preset renders every tag.

## BBCode input

A profile lists the tags of one platform and what each becomes. Pass its name as `profile`. The default is `common`.

| Profile | Engine |
|---|---|
| `common` | Any: the tags that most platforms share |
| `bbcode_org` | Any: the tags of the bbcode.org reference |
| `phpbb` | phpBB |
| `xenforo` | XenForo |
| `vbulletin` | vBulletin |
| `gazelle` | Gazelle |
| `ops` | Gazelle |
| `red` | Gazelle |
| `ggn` | Gazelle |
| `unit3d` | UNIT3D |

`with_tags()` returns a converter with tags added or replaced:

```python
from bbcodex import BBCode, TagDef

bb = BBCode().with_tags(kbd=TagDef(template="<kbd>{content}</kbd>"))
print(bb.convert("Press [kbd]Ctrl[/kbd]+[kbd]C[/kbd]."))
```

```text
Press <kbd>Ctrl</kbd>+<kbd>C</kbd>.
```

The [profiles guide](https://yyyyyyyan.github.io/bbcodex/guide/profiles/) shows how to write a profile for a platform in TOML.

## Command line

```bash
echo '[b]Hello[/b] [i]world' | bbcodex convert
```

```text
**Hello** *world*
```

`bbcodex validate` reports structural issues, such as a tag that is never closed, and `bbcodex fix` fixes them:

```bash
printf '[quote]See [b]this[/b]\n' > post.bbcode
bbcodex validate post.bbcode
bbcodex fix post.bbcode --inplace
cat post.bbcode
```

```text
✗ post.bbcode:1  Unclosed tag [quote]

1 issue found
✓ Fixed 1 issue
[quote]See [b]this[/b][/quote]
```

The [CLI reference](https://yyyyyyyan.github.io/bbcodex/cli/) lists every option. A [configuration file](https://yyyyyyyan.github.io/bbcodex/guide/configuration/) sets the defaults that the CLI uses.

## Documentation

The documentation is at [yyyyyyyan.github.io/bbcodex](https://yyyyyyyan.github.io/bbcodex/). [CONTRIBUTING.md](https://github.com/yyyyyyyan/bbcodex/blob/main/CONTRIBUTING.md) says how to set up a development copy and open a pull request. [SECURITY.md](https://github.com/yyyyyyyan/bbcodex/blob/main/SECURITY.md) says what bbcodex defends against when its input is untrusted, and how to report a problem.

## License

bbcodex is licensed under the GNU General Public License, version 3 or (at your option) any later version (GPL-3.0-or-later). The full text is in [COPYING](https://github.com/yyyyyyyan/bbcodex/blob/main/COPYING).
