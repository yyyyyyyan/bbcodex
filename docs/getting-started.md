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
    A[BBCode text] --> R[Regex tags]
    R --> B[Tokenizer]
    B --> C[Parser]
    C --> D[AST]
    D --> E[Transformer]
    E --> P[Block spacing]
    P --> F[Markdown text]
```

Regex tags rewrite the raw text before it is parsed, and the block-spacing pass puts the blank lines that Markdown needs between blocks.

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

### Limit the output size

`convert` refuses to produce more than `max_output_ratio` characters of Markdown for each character of input. The default ratio is 250, and the limit is never below 1,000,000 characters. Real posts stay far below it. Past the limit, `convert` raises `OutputTooLargeError` before it builds the output. Raise the ratio if your input legitimately needs more:

```python
from bbcodex import BBCode, OutputTooLargeError

post = "[spoiler=" + "a" * 1000 + "]" + "x\n" * 10_000 + "[/spoiler]"
try:
    BBCode(preset="reddit").convert(post)
except OutputTooLargeError as e:
    print(f"Refused: more than {e.limit:,} characters")
# Refused: more than 5,255,000 characters

markdown = BBCode(preset="reddit", max_output_ratio=1_000).convert(post)
print(len(markdown))
# 10089998
```

The ratio must be a positive, finite number, so the limit can be raised but not switched off.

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
