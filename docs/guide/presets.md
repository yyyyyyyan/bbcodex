# Presets

Presets control how BBCode tags render into Markdown. Different Markdown
flavors support different features --- presets adapt the output accordingly.

## Built-in presets

| Preset | Description |
|--------|-------------|
| `commonmark` | Strict CommonMark (base preset) |
| `gfm` | GitHub Flavored Markdown (default) |
| `github` | GitHub Markdown with Alerts |
| `reddit` | Reddit Markdown |
| `obsidian` | Obsidian Markdown |

Use a preset with the library:

```python
from bbcodex import BBCode

converter = BBCode(preset="reddit")
```

Or from the CLI:

```bash
bbcodex convert --preset reddit input.bbcode
```

## How presets work

Presets are TOML files that define tag-to-Markdown mappings. They use the same
tag definition format as profiles.

The `commonmark` preset is the base --- it defines mappings for all common tags
using strict CommonMark syntax. Other presets layer on top of `commonmark` and
override tags that have flavor-specific syntax.

For example, `gfm` layers on `commonmark` and overrides `[s]` to use native
`~~strikethrough~~` instead of `<del>`:

```toml
# gfm.toml
description = "GitHub Flavored Markdown"
layers = ["commonmark"]

[tags.s]
template = "~~{content}~~"
distribute = true
```

## Presets vs profiles

- **Profiles** define *which* BBCode tags exist and their behavior
  (platform-specific)
- **Presets** define *how* those tags render in Markdown (Markdown
  flavor-specific)

When both are used together, presets provide the base Markdown mappings and
profiles add or override specific tags. The merge order is:

1. Preset tags (base Markdown mappings)
2. Profile tags (override preset tags with the same name)
3. `extra_tags` (override both, if provided via the library API)

Later layers always win --- if a profile defines `[tags.s]`, it replaces
the preset's `[tags.s]` entirely.

```python
# phpBB tags rendered as Reddit Markdown
converter = BBCode(profile="phpbb", preset="reddit")
```

## Inspecting presets

View the tags defined by a preset:

```bash
bbcodex profiles show commonmark
```

List all available profiles and presets:

```bash
bbcodex profiles list
```
