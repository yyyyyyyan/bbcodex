# CLI reference

The `bbcodex` command comes with the `cli` extra, `bbcodex[cli]`. [Install](index.md#install) shows how to install it.

Every command takes `-h` or `--help`, and `bbcodex --version` or `bbcodex -V` prints the installed version. [`bbcodex help`](#bbcodex-help) shows the same help. `python -m bbcodex` runs the same command.

`convert`, `validate` and `fix` read stdin when you leave out `file`, and when you give `-` as the file. To read a file named `-`, write it `./-`.

`convert` and `fix` write their result to stdout, or to the file that `-o` names. Everything else that `convert`, `validate` and `fix` print goes to stderr: the issues that `validate` finds, a status line such as `✓ Wrote post.md`, and errors. So a pipe or a redirect of their stdout carries only the result. `bbcodex --version`, `bbcodex help`, `profiles list` and `profiles show` print what they show to stdout.

The examples on this page use this file:

```bash
printf '[b]Hello[/b] [s]old[/s] *not bold*\n' > post.bbcode
```

## `bbcodex convert`

Convert BBCode to Markdown.

```text { .no-copy }
bbcodex convert [OPTIONS] [file]
```

| Option | Description |
|--------|-------------|
| `file` | Input file. Without one, or with `-`, `convert` reads stdin |
| `-o`, `--output FILE` | Output file. Without one, `convert` writes stdout |
| `--profile NAME` | BBCode profile name |
| `--preset NAME` | Markdown preset name |
| `--unknown-tags VALUE` | Unknown tag handling: `passthrough`, `strip` or `error` |
| `--profile-dir DIR` | Extra directory to search for profiles |
| `--escape`, `--no-escape` | Escape plain text that Markdown would read as syntax. The default is the configuration file's `escape`, else on |
| `--html-entities`, `--no-html-entities` | Decode HTML entities such as `&quot;`, for text that its platform stores HTML-escaped once. The default is the profile's `html_entities`, which is on in `gazelle`, `ggn` and `red`, and off in `ops` and the other profiles |
| `--encoding NAME` | Encoding of the input file. The default is `utf-8`. The output is always UTF-8 |

When you leave out `--preset` or `--unknown-tags`, bbcodex takes the profile's own setting, then the configuration file's, then the built-in default. See [Configuration](guide/configuration.md#which-setting-applies).

Tags nested more than 100 levels deep are kept as written, together with their closing tags. [Limits](limits.md#nesting-depth) says what `validate` and `fix` do with them.

### Examples

Convert a file to stdout:

```bash
bbcodex convert post.bbcode
```

```markdown
**Hello** ~~old~~ \*not bold\*
```

Convert from stdin:

```bash
echo "[b]Hello[/b]" | bbcodex convert
```

```markdown
**Hello**
```

Name stdin as the file with `-`:

```bash
echo "[b]Hello[/b]" | bbcodex convert - --profile phpbb
```

```markdown
**Hello**
```

Write a file, with a profile and a preset. The command prints `✓ Wrote post.md` to stderr:

```bash
bbcodex convert --profile phpbb --preset reddit post.bbcode -o post.md
cat post.md
```

```markdown
**Hello** ~~old~~ \*not bold\*
```

Leave text that is already Markdown as it is:

```bash
bbcodex convert --no-escape post.bbcode
```

```markdown
**Hello** ~~old~~ *not bold*
```

## `bbcodex validate`

Validate BBCode and report structural issues.

```text { .no-copy }
bbcodex validate [OPTIONS] [file]
```

| Option | Description |
|--------|-------------|
| `file` | Input file. Without one, or with `-`, `validate` reads stdin |
| `--profile NAME` | BBCode profile name |
| `--unknown-tags VALUE` | `error` reports each unknown tag as an issue. `strip` and `error` also report an unknown tag left open as unclosed. `passthrough` ignores unknown tags. See [Unknown tag handling](guide/profiles.md#unknown-tag-handling) |
| `--profile-dir DIR` | Extra directory to search for profiles |
| `-v`, `--verbose` | Show the source line for each issue |
| `--encoding NAME` | Encoding of the input file. The default is `utf-8` |

`validate` takes its unknown-tag handling from the same places as `convert`, in the same order: the flag, then the profile's own setting, then the configuration file, then `passthrough`. See [Configuration](guide/configuration.md#which-setting-applies).

`validate` exits with code 1 when it finds an issue, and with code 0 when it finds none. It doesn't check text that a regex tag matches, as [Limits](limits.md#regex-tags-in-validate-and-fix) says.

### Examples

This file has two unclosed tags, so the command exits with code 1. A script that runs with `set -e` stops here:

```bash
printf '[quote]See [b]this\n' > broken.bbcode
bbcodex validate -v broken.bbcode
```

```text
✗ broken.bbcode:1  Unclosed tag [quote]
  [quote]See [b]this
✗ broken.bbcode:1  Unclosed tag [b]
  [quote]See [b]this

2 issues found
```

## `bbcodex fix`

Fix structural issues in BBCode, such as unclosed and misnested tags.

```text { .no-copy }
bbcodex fix [OPTIONS] [file]
```

| Option | Description |
|--------|-------------|
| `file` | Input file. Without one, or with `-`, `fix` reads stdin |
| `-o`, `--output FILE` | Output file. Without one, `fix` writes stdout |
| `-i`, `--inplace` | Fix the file in place |
| `--profile NAME` | BBCode profile name |
| `--profile-dir DIR` | Extra directory to search for profiles |
| `--encoding NAME` | Encoding of the input file and of the file written. The default is `utf-8` |

`--inplace` and `--output` can't be used together, and `--inplace` needs a `file` argument.

`fix` writes the fixed text, then prints a summary to stderr. It exits with code 1 when issues remain that it can't fix, and with code 0 when none do. It writes the text in both cases, so with `-o` or `--inplace` the file holds what `fix` could fix even when the command exits with code 1.

`fix` has no `--unknown-tags` option. It takes the profile's `unknown_tags`, then the configuration file's, then `passthrough`. With `strip` or `error`, it closes an unknown tag that was left open, as [Unknown tag handling](guide/profiles.md#unknown-tag-handling) says.

### Examples

Write the fixed text to a new file, and keep the original:

```bash
bbcodex fix broken.bbcode -o fixed.bbcode
cat fixed.bbcode
```

```text
[quote]See [b]this[/b][/quote]
```

The command prints `✓ Fixed 2 issues` to stderr. Without `-o`, it writes the fixed text to stdout instead.

To replace the file with the fixed text, ask for it with `--inplace`:

```bash
bbcodex fix broken.bbcode --inplace
```

## `bbcodex help`

Show the help of bbcodex, or of one command.

```text { .no-copy }
bbcodex help [OPTIONS] [COMMAND]...
```

`bbcodex help` prints what `bbcodex --help` prints, and `bbcodex help COMMAND` prints what `bbcodex COMMAND --help` prints. A name that is not a command is a usage error: the command lists the names that exist and exits with code 2.

### Examples

```bash
bbcodex help profiles
```

```text
 Usage: bbcodex profiles [OPTIONS] COMMAND [ARGS]...

 List and show the BBCode profiles and the Markdown presets.

╭─ Options ────────────────────────────────────────────────────────────────────╮
│ --help  -h      <bool>  Show this message and exit.                          │
╰──────────────────────────────────────────────────────────────────────────────╯
╭─ Commands ───────────────────────────────────────────────────────────────────╮
│ list  List available profiles and presets.                                   │
│ show  Show details of a profile or preset.                                   │
╰──────────────────────────────────────────────────────────────────────────────╯
```

```bash
bbcodex help profiles nope
```

```text
Usage: bbcodex help [OPTIONS] [COMMAND]...
Try 'bbcodex help -h' for help.
╭─ Error ──────────────────────────────────────────────────────────────────────╮
│ No command named 'nope' (expected one of 'list', 'show')                     │
╰──────────────────────────────────────────────────────────────────────────────╯
```

## `bbcodex profiles list`

List the available profiles and presets, and show which are the defaults. `bbcodex profiles` with no subcommand runs `profiles list`.

```text { .no-copy }
bbcodex profiles list [OPTIONS]
```

| Option | Description |
|--------|-------------|
| `--profile-dir DIR` | Extra directory to search for profiles |

## `bbcodex profiles show`

Show a summary of a profile or a preset. For a profile, the command shows the metadata and each tag, with the tag's role and its main template. For a preset, it shows the metadata and each role. The summary leaves out the other templates, the variants and the pipe-table form, which can change the Markdown of a given tag. To see the Markdown for a post, convert it, as [Inspecting presets](guide/presets.md#inspecting-presets) shows.

```text { .no-copy }
bbcodex profiles show [OPTIONS] {name}
```

| Option | Description |
|--------|-------------|
| `name` | Profile or preset name |
| `--profile-dir DIR` | Extra directory to search for profiles |

### Examples

```bash
bbcodex profiles show phpbb
bbcodex profiles show commonmark
```
