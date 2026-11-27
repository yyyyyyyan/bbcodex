# bbcodex

[![PyPI](https://img.shields.io/pypi/v/bbcodex?style=flat-square)](https://pypi.org/project/bbcodex/)
[![Python](https://img.shields.io/pypi/pyversions/bbcodex?style=flat-square)](https://pypi.org/project/bbcodex/)
[![License](https://img.shields.io/github/license/yyyyyyyan/bbcodex?style=flat-square)](https://github.com/yyyyyyyan/bbcodex/blob/main/COPYING)
[![CI](https://img.shields.io/github/actions/workflow/status/yyyyyyyan/bbcodex/ci.yml?style=flat-square&label=CI)](https://github.com/yyyyyyyan/bbcodex/actions/workflows/ci.yml)

BBCode to Markdown converter for Python.

Convert BBCode markup to Markdown with support for multiple BBCode dialects
and Markdown flavors. Use as a Python library or a command-line tool.

## Features

- **Profile system** --- built-in profiles for common BBCode platforms, plus
  custom profiles via TOML
- **Markdown presets** --- target GFM, CommonMark, Reddit, Obsidian, and more
- **Validation and fixing** --- detect and auto-fix structural BBCode issues
- **Library and CLI** --- zero runtime deps for the library; Typer + Rich for
  the CLI
- **Extensible** --- add custom tags via `with_tags()` or TOML profiles

## Quick start

```bash
pip install bbcodex        # library only
pip install bbcodex[cli]   # library + CLI
```

### Python

```python
from bbcodex import BBCode

converter = BBCode(profile="phpbb")
print(converter.convert("[b]Hello[/b] [url=https://example.com]world[/url]"))
# **Hello** [world](https://example.com)
```

### CLI

```bash
# Convert a file
bbcodex convert input.bbcode -o output.md

# Convert from stdin
echo "[b]Hello[/b]" | bbcodex convert

# Validate
bbcodex validate input.bbcode

# Fix in place
bbcodex fix input.bbcode --inplace
```

## Built-in profiles

| Profile | Description |
|---------|-------------|
| `common` | Universal BBCode tags shared by all platforms |
| `bbcode_org` | Tags defined by the bbcode.org specification |
| `phpbb` | phpBB forum software |
| `xenforo` | XenForo forum software |
| `vbulletin` | vBulletin forum software |
| `gazelle` | Gazelle-based music trackers |
| `ops` | OPS music tracker |
| `red` | RED music tracker |
| `ggn` | GGn gaming tracker |
| `unit3d` | UNIT3D-based torrent trackers |

## Built-in presets

| Preset | Description |
|--------|-------------|
| `commonmark` | Strict CommonMark |
| `gfm` | GitHub Flavored Markdown (default) |
| `github` | GitHub Markdown with Alerts |
| `reddit` | Reddit Markdown |
| `obsidian` | Obsidian Markdown |

## Configuration

Set defaults in `~/.config/bbcodex/config.toml`:

```toml
default_profile = "common"
default_preset = "gfm"
unknown_tags = "passthrough"
```

See the [documentation](https://yyyyyyyan.github.io/bbcodex) for the full
configuration reference.

## Documentation

Full documentation is available at
[yyyyyyyan.github.io/bbcodex](https://yyyyyyyan.github.io/bbcodex).

## Contributing

See [CONTRIBUTING.md](https://github.com/yyyyyyyan/bbcodex/blob/main/CONTRIBUTING.md) for development setup, code style, and
PR workflow.

## License

GPL-3.0 --- see [COPYING](https://github.com/yyyyyyyan/bbcodex/blob/main/COPYING) for details.
