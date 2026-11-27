# CLI Reference

The bbcodex CLI requires the `cli` extra:

```bash
pip install bbcodex[cli]
```

All commands support `-h` / `--help` for usage information. Run
`bbcodex --version` to print the installed version.

## `bbcodex convert`

Convert BBCode to Markdown.

Tags nested more than 100 levels deep are kept as written, together with their closing tags. `validate` reports the first such tag, and `fix` closes any of them left open.

```bash
bbcodex convert [FILE] [OPTIONS]
```

| Option | Description |
|--------|-------------|
| `FILE` | Input file (reads stdin if omitted) |
| `-o`, `--output FILE` | Output file (writes stdout if omitted) |
| `--profile NAME` | BBCode profile name |
| `--preset NAME` | Markdown preset name |
| `--unknown-tags VALUE` | Unknown tag handling: `passthrough`, `strip`, `error` |
| `--profile-dir DIR` | Extra directory to search for profiles |

When `--preset` or `--unknown-tags` is omitted, the profile's own setting
applies, then the configuration file, then the built-in default. See
[Configuration](guide/configuration.md#available-settings).

### Examples

Convert a file:

```bash
bbcodex convert input.bbcode -o output.md
```

Convert from stdin:

```bash
echo "[b]Hello[/b]" | bbcodex convert
```

Use a specific profile and preset:

```bash
bbcodex convert --profile phpbb --preset reddit input.bbcode
```

## `bbcodex validate`

Validate BBCode and report structural issues.

```bash
bbcodex validate [FILE] [OPTIONS]
```

| Option | Description |
|--------|-------------|
| `FILE` | Input file (reads stdin if omitted) |
| `--profile NAME` | BBCode profile name |
| `--unknown-tags VALUE` | `error` reports unknown tags as issues; `passthrough` and `strip` ignore them |
| `--profile-dir DIR` | Extra directory to search for profiles |
| `-v`, `--verbose` | Show the source line for each issue |

Unknown tags are resolved the same way as for `convert`: the flag, then the
profile's own setting, then the configuration file, then `passthrough` (see
[Configuration](guide/configuration.md#available-settings)).

Exits with code 1 if issues are found.

### Examples

Validate a file:

```bash
bbcodex validate input.bbcode
```

Validate with verbose output:

```bash
bbcodex validate -v input.bbcode
```

## `bbcodex fix`

Fix structural issues in BBCode (unclosed tags, misnested tags).

```bash
bbcodex fix [FILE] [OPTIONS]
```

| Option | Description |
|--------|-------------|
| `FILE` | Input file (reads stdin if omitted) |
| `-o`, `--output FILE` | Output file (writes stdout if omitted) |
| `-i`, `--inplace` | Fix file in place |
| `--profile NAME` | BBCode profile name |
| `--profile-dir DIR` | Extra directory to search for profiles |

!!! note
    `--inplace` and `--output` are mutually exclusive. `--inplace` requires
    a `FILE` argument.

### Examples

Fix and write to stdout:

```bash
bbcodex fix input.bbcode
```

Fix a file in place:

```bash
bbcodex fix input.bbcode --inplace
```

Fix and write to a new file:

```bash
bbcodex fix input.bbcode -o fixed.bbcode
```

## `bbcodex profiles list`

List all available profiles and presets, showing which are set as defaults.

```bash
bbcodex profiles list [OPTIONS]
```

| Option | Description |
|--------|-------------|
| `--profile-dir DIR` | Extra directory to search for profiles |

## `bbcodex profiles show`

Show details of a profile or preset: its metadata, then each tag of a profile (with its role and the template it renders with) or each role of a preset.

```bash
bbcodex profiles show NAME [OPTIONS]
```

| Option | Description |
|--------|-------------|
| `NAME` | Profile or preset name |
| `--profile-dir DIR` | Extra directory to search for profiles |

### Examples

Show a profile:

```bash
bbcodex profiles show phpbb
```

Show a preset:

```bash
bbcodex profiles show commonmark
```
