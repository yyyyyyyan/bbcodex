# bbcodex

<!-- --8<-- [start:intro] -->

[![PyPI](https://img.shields.io/pypi/v/bbcodex?style=flat-square)](https://pypi.org/project/bbcodex/)
[![Python](https://img.shields.io/pypi/pyversions/bbcodex?style=flat-square)](https://pypi.org/project/bbcodex/)
[![CI](https://img.shields.io/github/actions/workflow/status/yyyyyyyan/bbcodex/ci.yml?style=flat-square&label=CI)](https://github.com/yyyyyyyan/bbcodex/actions/workflows/ci.yml)

bbcodex converts BBCode, the markup of many forums and trackers, to Markdown. It is a Python library with no runtime dependencies, and it comes with an optional command-line tool.

Choose a BBCode profile for the forum your post came from and a Markdown preset for where it's going. The same spoiler can become `>!hidden text!<` on Reddit or a collapsible section on GitHub.

To try bbcodex without installing it, paste a post into the [bbcodex playground](https://play.bbcodex.md/), which runs bbcodex in your browser.

<!-- --8<-- [end:intro] -->

<!-- docs/index.md has its own Install section, with tabs. Change both. -->

## Install

bbcodex needs Python 3.12 or later.

To use the library, add it to your project:

```bash
pip install bbcodex
```

In a uv project, run `uv add bbcodex` instead.

To use the `bbcodex` command, install it as a tool with the `cli` extra, which adds Typer and Rich:

```bash
uv tool install "bbcodex[cli]"
```

That command needs [uv](https://docs.astral.sh/uv/). `pipx install "bbcodex[cli]"` does the same with [pipx](https://pipx.pypa.io/), and so does `pip install "bbcodex[cli]"` in a virtual environment. To run the command once without installing it, use `uvx --from "bbcodex[cli]" bbcodex`.

<!-- --8<-- [start:body] -->

## Convert BBCode

You give the converter two names: one for the platform that the BBCode comes from, and one for the Markdown flavor that you want.

```python
from bbcodex import BBCode

bb = BBCode(profile="gazelle", preset="reddit")
print(bb.convert("[hide]twist[/hide]"))
```

```markdown
>!twist!<
```

The `gazelle` profile says that `[hide]` is a spoiler: it gives the tag the `spoiler` role. The `reddit` preset then writes that role in Reddit's spoiler syntax. The `bbcodex` command takes the same two names:

```bash { .cli }
echo '[hide]twist[/hide]' | bbcodex convert --profile gazelle --preset reddit
```

```markdown
>!twist!<
```

[Getting started][getting-started] converts a whole post step by step, in Python and from the command line. The [API reference][api] describes `BBCode` and everything else that the library exports.

## Markdown output

A preset sets the Markdown flavor that bbcodex writes. Pass its name as `preset`. The default is `gfm`.

| Preset | Flavor | What it writes |
|---|---|---|
| `commonmark` | CommonMark | HTML where CommonMark has no syntax, such as `<del>`, `<u>`, and `<details>` for a spoiler |
| `gfm` | GitHub Flavored Markdown | `~~strikethrough~~`, pipe tables, and HTML elsewhere as `commonmark` does |
| `github` | GitHub | What `gfm` writes, with `<ins>` for underline, and alerts: `[note]` becomes `> [!NOTE]` |
| `reddit` | Reddit | `>!spoiler!<`, `^(superscript)`, pipe tables, and plain text where Reddit has no syntax, such as underline. The preset writes no HTML itself, but a tag that a profile defines with an HTML template still comes out as HTML |
| `obsidian` | Obsidian | Callouts such as `> [!note]`, `==highlight==`, pipe tables, and a folded callout for a spoiler on its own line |

The same note under three presets:

```python
for preset in ("gfm", "github", "obsidian"):
    markdown = BBCode(preset=preset).convert("[note]Back up first.[/note]")
    print(f"{preset}:\n{markdown}\n")
```

```markdown
gfm:
> **Note:**\
> Back up first.

github:
> [!NOTE]
> Back up first.

obsidian:
> [!note]
> Back up first.
```

The [presets guide][presets] lists every role and shows what each preset writes for it.

## BBCode input

A profile lists the tags of one platform and what each becomes. Pass its name as `profile`. The default is `common`.

| Profile | Platform |
|---|---|
| `common` | Any: the general-purpose profile |
| `bbcode_org` | Any: the tags of the [bbcode.org reference](https://www.bbcode.org/reference.php) |
| `phpbb` | phpBB |
| `xenforo` | XenForo |
| `vbulletin` | vBulletin |
| `gazelle` | Gazelle |
| `unit3d` | UNIT3D |
| `steam` | Steam: store pages, Workshop, news and forums |
| `godot` | Godot: the BBCode of `RichTextLabel` |
| `godot_classref` | Godot: the class reference in Godot's class XML |

Most profiles expect BBCode as it appears in the post editor. The `gazelle` profile expects HTML-escaped text from storage. If you copied the BBCode from the editor instead, pass `html_entities=False` in Python or `--no-html-entities` on the command line. To convert posts as phpBB stores them in its database, pass `stored=True` with the `phpbb` profile, or `--stored`. [The `phpbb` profile][phpbb] says what the decoding does.

When a post uses a tag that the profile lacks, add it with `with_tags()`, which returns a new converter:

```python
from bbcodex import BBCode, TagDef

bb = BBCode().with_tags(kbd=TagDef(template="<kbd>{content}</kbd>"))
print(bb.convert("Press [kbd]Ctrl[/kbd]+[kbd]C[/kbd]."))
```

```markdown
Press <kbd>Ctrl</kbd>+<kbd>C</kbd>.
```

To describe a whole platform, write a profile of your own in TOML and load it from a directory, or build one in Python. The [profiles guide][profiles] shows how. A preset can't come from a file of your own, but you can build one in Python on top of the five above, as the [presets guide][presets-in-python] shows.

## Plain text and line breaks

bbcodex escapes the text that Markdown would read as syntax, so that a reader sees what the author typed:

```python
bb = BBCode()
print(bb.convert("Use 2*3*4, not <b>, and [b]bold[/b]."))
```

```markdown
Use 2\*3\*4, not &lt;b>, and **bold**.
```

A forum shows each line of a post under the one before it, where Markdown would join them into one paragraph. So bbcodex ends each of those lines with a hard break, which is a backslash at the end of the line. A blank line stays a paragraph break:

```python
print(bb.convert("Alice Smith\n12 High Street\nLondon\n\nHello"))
```

```markdown
Alice Smith\
12 High Street\
London

Hello
```

The `reddit` and `obsidian` presets end the line with two spaces instead of a backslash. [Line breaks][line-breaks] in the presets guide covers quotes, lists and code.

## Command line

`bbcodex convert` reads a file or stdin and prints the Markdown:

```bash { .cli }
printf '[quote]See [b]this[/b]\n' > post.bbcode
bbcodex convert post.bbcode
```

```markdown
> See **this**
```

That post never closes its `[quote]`, and `convert` closes it at the end of the post. `bbcodex validate` reports structural issues such as this one, and it exits with status 1 when it finds any:

```bash { .cli }
bbcodex validate post.bbcode
```

```text { data-ansi="docs/readme/validate.ansi" }
✗ post.bbcode:1  Unclosed tag [quote]

1 issue found
```

`bbcodex fix` writes the BBCode with those issues fixed. With `-o`, it writes a new file and leaves yours as it was:

```bash { .cli }
bbcodex fix post.bbcode -o fixed.bbcode
cat fixed.bbcode
```

```text { data-ansi="docs/readme/fix.ansi" }
✓ Fixed 1 issue
[quote]See [b]this[/b][/quote]
```

`bbcodex fix --inplace` rewrites the file itself.

The [CLI reference][cli] lists every command and option. A [configuration file][configuration] sets the defaults that the CLI uses.

## Documentation

[Getting started][getting-started] is a tutorial that takes one post from BBCode to Markdown. The guides explain [profiles][profiles], [presets][presets] and the [configuration file][configuration]. The [CLI reference][cli] and the [API reference][api] list every command, option, class and method. [Limits][limits] gives the limits that bbcodex puts on a conversion, such as the nesting depth and the size of the output.

[CONTRIBUTING.md][contributing] says how to set up a development copy and open a pull request. [SECURITY.md][security] says what bbcodex defends against when its input is untrusted, and how to report a problem.

## License

bbcodex is licensed under the GNU General Public License, version 3 or (at your option) any later version (GPL-3.0-or-later). The full text is in [COPYING](https://github.com/yyyyyyyan/bbcodex/blob/main/COPYING).

<!-- --8<-- [end:body] -->

[getting-started]: https://bbcodex.md/getting-started/
[profiles]: https://bbcodex.md/guide/profiles/
[presets]: https://bbcodex.md/guide/presets/
[line-breaks]: https://bbcodex.md/guide/presets/#line-breaks
[presets-in-python]: https://bbcodex.md/guide/presets/#presets-in-python
[configuration]: https://bbcodex.md/guide/configuration/
[cli]: https://bbcodex.md/cli/
[api]: https://bbcodex.md/api/
[limits]: https://bbcodex.md/limits/
[contributing]: https://github.com/yyyyyyyan/bbcodex/blob/main/CONTRIBUTING.md
[security]: https://github.com/yyyyyyyan/bbcodex/blob/main/SECURITY.md
[phpbb]: https://bbcodex.md/guide/profiles/#built-in-profiles
