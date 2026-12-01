# CLI reference

The `bbcodex` command needs the `cli` extra:

```bash
pip install "bbcodex[cli]"
```

Every command takes `-h` or `--help`, and `bbcodex --version` or `bbcodex -V` prints the installed version. [`bbcodex help`](#bbcodex-help) shows the same help. `python -m bbcodex` runs the same command.

`convert`, `validate` and `fix` read stdin when you leave out `FILE`, and when you give `-` as the file. To read a file named `-`, write it `./-`.

The examples on this page use this file:

```bash
printf '[b]Hello[/b] [s]old[/s] *not bold*\n' > post.bbcode
```

## `bbcodex convert`

Convert BBCode to Markdown.

```bash
bbcodex convert [FILE] [OPTIONS]
```

| Option | Description |
|--------|-------------|
| `FILE` | Input file. Without one, or with `-`, `convert` reads stdin |
| `-o`, `--output FILE` | Output file. Without one, `convert` writes stdout |
| `--profile NAME` | BBCode profile name |
| `--preset NAME` | Markdown preset name |
| `--unknown-tags VALUE` | Unknown tag handling: `passthrough`, `strip` or `error` |
| `--profile-dir DIR` | Extra directory to search for profiles |
| `--escape`, `--no-escape` | Escape plain text that Markdown would read as syntax. The default is the configuration file's `escape`, else on |
| `--html-entities`, `--no-html-entities` | Decode HTML entities such as `&quot;`, for text that its platform stores HTML-escaped once. The default is the profile's `html_entities`, which is on in `gazelle` and `red` |
| `--encoding NAME` | Encoding of the input file. The default is `utf-8`. The output is always UTF-8 |

When `--preset` or `--unknown-tags` is omitted, the profile's own setting applies, then the configuration file, then the built-in default. See [Configuration](guide/configuration.md#which-setting-applies).

Tags nested more than 100 levels deep are kept as written, together with their closing tags. [Limits](limits.md#nesting-depth) says what `validate` and `fix` do with them.

### Examples

Convert a file to stdout:

```bash
bbcodex convert post.bbcode
```

```text
**Hello** ~~old~~ \*not bold\*
```

Convert from stdin:

```bash
echo "[b]Hello[/b]" | bbcodex convert
```

```text
**Hello**
```

Name stdin as the file with `-`:

```bash
echo "[b]Hello[/b]" | bbcodex convert - --profile phpbb
```

```text
**Hello**
```

Write a file, with a profile and a preset:

```bash
bbcodex convert --profile phpbb --preset reddit post.bbcode -o post.md
cat post.md
```

```text
✓ Wrote post.md
**Hello** ~~old~~ \*not bold\*
```

Copy text that is Markdown already as it is:

```bash
bbcodex convert --no-escape post.bbcode
```

```text
**Hello** ~~old~~ *not bold*
```

## `bbcodex validate`

Validate BBCode and report structural issues.

```bash
bbcodex validate [FILE] [OPTIONS]
```

| Option | Description |
|--------|-------------|
| `FILE` | Input file. Without one, or with `-`, `validate` reads stdin |
| `--profile NAME` | BBCode profile name |
| `--unknown-tags VALUE` | `error` reports unknown tags as issues. `passthrough` and `strip` ignore them |
| `--profile-dir DIR` | Extra directory to search for profiles |
| `-v`, `--verbose` | Show the source line for each issue |
| `--encoding NAME` | Encoding of the input file. The default is `utf-8` |

`validate` settles unknown tags as `convert` does: the flag, then the profile's own setting, then the configuration file, then `passthrough`. See [Configuration](guide/configuration.md#which-setting-applies).

`validate` exits with code 1 when it finds an issue.

### Examples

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

```bash
bbcodex fix [FILE] [OPTIONS]
```

| Option | Description |
|--------|-------------|
| `FILE` | Input file. Without one, or with `-`, `fix` reads stdin |
| `-o`, `--output FILE` | Output file. Without one, `fix` writes stdout |
| `-i`, `--inplace` | Fix the file in place |
| `--profile NAME` | BBCode profile name |
| `--profile-dir DIR` | Extra directory to search for profiles |
| `--encoding NAME` | Encoding of the input file and of the file written. The default is `utf-8` |

`--inplace` and `--output` can't be used together, and `--inplace` needs a `FILE` argument.

`fix` writes the fixed text and prints a summary. It exits with code 1 when issues remain that it can't fix, and with code 0 when none do.

### Examples

Fix a file and write the result to stdout:

```bash
bbcodex fix broken.bbcode
```

```text
✓ Fixed 2 issues
[quote]See [b]this[/b][/quote]
```

Fix it in place, or write the result to a new file:

```bash
bbcodex fix broken.bbcode -o fixed.bbcode
bbcodex fix broken.bbcode --inplace
```

## `bbcodex help`

Show the help of bbcodex, or of one command.

```bash
bbcodex help [COMMAND [SUBCOMMAND]]
```

`bbcodex help` prints what `bbcodex --help` prints, and `bbcodex help COMMAND` prints what `bbcodex COMMAND --help` prints. A name that is not a command is a usage error, which lists the names that exist and exits with code 2.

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

```bash
bbcodex profiles list [OPTIONS]
```

| Option | Description |
|--------|-------------|
| `--profile-dir DIR` | Extra directory to search for profiles |

## `bbcodex profiles show`

Show a profile or a preset. A profile shows its metadata and each of its tags, with the tag's role and the template it renders with. A preset shows its metadata and each of its roles.

```bash
bbcodex profiles show NAME [OPTIONS]
```

| Option | Description |
|--------|-------------|
| `NAME` | Profile or preset name |
| `--profile-dir DIR` | Extra directory to search for profiles |

### Examples

```bash
bbcodex profiles show phpbb
bbcodex profiles show commonmark
```
