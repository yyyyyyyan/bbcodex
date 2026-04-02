# bbcodex

**BBCode to Markdown converter for Python.**

bbcodex converts BBCode markup to Markdown with support for multiple BBCode
dialects (phpBB, XenForo, vBulletin, and more) and Markdown flavors (GFM,
CommonMark, GitHub Alerts, Reddit, Obsidian).

## Features

- **Profile system** --- built-in profiles for common BBCode platforms, plus
  custom profiles via TOML configuration
- **Markdown presets** --- target different Markdown flavors (GFM, CommonMark,
  Reddit, Obsidian)
- **Validation and fixing** --- detect and auto-fix structural BBCode issues
- **Library and CLI** --- use as a Python library or a command-line tool
- **Zero runtime dependencies** --- the core library has no dependencies;
  the CLI uses [Typer](https://typer.tiangolo.com/) and
  [Rich](https://rich.readthedocs.io/) as optional extras

## Quick install

```bash
pip install bbcodex        # library only
pip install bbcodex[cli]   # library + CLI
```

## Quick example

```python
from bbcodex import BBCode

converter = BBCode(profile="phpbb")
print(converter.convert("[b]Hello[/b] [url=https://example.com]world[/url]"))
# **Hello** [world](https://example.com)
```

## Next steps

- [Getting Started](getting-started.md) --- installation and first steps
- [Profiles Guide](guide/profiles.md) --- learn about BBCode profiles
- [Presets Guide](guide/presets.md) --- target different Markdown flavors
- [CLI Reference](cli.md) --- command-line usage
- [API Reference](api.md) --- full API documentation
