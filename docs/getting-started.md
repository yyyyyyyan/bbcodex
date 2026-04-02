# Getting Started

## Installation

bbcodex requires Python 3.11 or later.

=== "Library only"

    ```bash
    pip install bbcodex
    ```

=== "Library + CLI"

    ```bash
    pip install bbcodex[cli]
    ```

=== "With uv"

    ```bash
    uv add bbcodex        # library only
    uv add bbcodex[cli]   # library + CLI
    ```

## Python library

The `BBCode` class is the single entry point for all operations:

```python
from bbcodex import BBCode

# Create a converter with the default profile ("common") and preset ("gfm")
converter = BBCode()

# Convert BBCode to Markdown
text = "[b]Bold[/b] and [i]italic[/i]"
print(converter.convert(text))
# **Bold** and *italic*
```

### Choose a profile

Profiles define which BBCode tags are recognized and how they behave.
Use the `profile` parameter to target a specific platform:

```python
converter = BBCode(profile="phpbb")
```

See [Profiles](guide/profiles.md) for the full list of built-in profiles.

### Choose a preset

Presets control how tags are rendered in Markdown. The default is `gfm`
(GitHub Flavored Markdown):

```python
converter = BBCode(preset="reddit")
```

See [Presets](guide/presets.md) for the full list of built-in presets.

### Validate BBCode

Check for structural issues like unclosed or misnested tags:

```python
issues = converter.validate("[b]unclosed")
for issue in issues:
    print(f"Position {issue.position}: {issue.message} (tag: {issue.tag})")
# Position 0: Unclosed tag (tag: b)
```

### Fix BBCode

Automatically fix structural issues:

```python
fixed = converter.fix("[b][i]crossed[/b][/i]")
print(fixed)
# [b][i]crossed[/i][/b]
```

### How it works

```mermaid
graph LR
    A[BBCode text] --> B[Tokenizer]
    B --> C[Parser]
    C --> D[AST]
    D --> E[Transformer]
    E --> F[Markdown text]
```

## Advanced usage

### Add custom tags

Add or override tags without creating a profile file:

```python
from bbcodex import BBCode, TagDef

converter = BBCode(extra_tags={
    "spoiler": TagDef(template="<details><summary>Spoiler</summary>{content}</details>"),
})
```

See [TagDef](api.md#bbcodex.TagDef) for all available fields.

### Derive a converter variant

Create a new converter with additional tags without mutating the original:

```python
base = BBCode(profile="phpbb")
custom = base.with_tags(highlight=TagDef(template="=={content}=="))

# base is unchanged; custom has the extra tag
```

### Inspect resolved tags

```python
converter = BBCode(profile="phpbb")
print(list(converter.tags.keys()))  # all recognized tag names
```

### Handling errors

bbcodex raises specific exceptions for common failure modes:

```python
from bbcodex import BBCode, ProfileNotFoundError, UnknownTagError

try:
    converter = BBCode(profile="nonexistent")
except ProfileNotFoundError as e:
    print(f"Profile not found: {e.name}")

try:
    converter = BBCode(unknown_tags="error")
    converter.convert("[custom]text[/custom]")
except UnknownTagError as e:
    print(f"Unknown tag [{e.tag}] at position {e.position}")
```

See [API Reference](api.md) for all exception types.

## Command-line interface

The CLI requires the `cli` extra (`pip install bbcodex[cli]`).

### Convert a file

```bash
bbcodex convert input.bbcode -o output.md
```

### Convert from stdin

```bash
echo "[b]Hello[/b]" | bbcodex convert
# **Hello**
```

### Validate a file

```bash
bbcodex validate input.bbcode
```

### Fix a file in place

```bash
bbcodex fix input.bbcode --inplace
```

### List available profiles and presets

```bash
bbcodex profiles list
```

See [CLI Reference](cli.md) for the full command reference.
