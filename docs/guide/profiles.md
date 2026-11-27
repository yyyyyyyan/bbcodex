# Profiles

Profiles define which BBCode tags are recognized and how they behave for a
specific platform. Each profile is a TOML file that maps tag names to their
definitions.

## Built-in profiles

| Profile | Layers | Description |
|---------|--------|-------------|
| `common` | --- | Universal BBCode tags shared by all platforms |
| `bbcode_org` | `common` | Tags from the bbcode.org reference |
| `phpbb` | `common` | phpBB forum software |
| `xenforo` | `common` | XenForo forum software |
| `vbulletin` | `common` | vBulletin forum software |
| `gazelle` | `common` | Gazelle tracker platform |
| `ggn` | `gazelle` | GGn (Gazelle-based) |
| `ops` | `gazelle` | OPS (Gazelle-based) |
| `red` | `gazelle` | RED (Gazelle-based) |
| `unit3d` | `common` | UNIT3D tracker platform |

Use a profile with the library:

```python
from bbcodex import BBCode

converter = BBCode(profile="phpbb")
```

Or from the CLI:

```bash
bbcodex convert --profile phpbb input.bbcode
```

## Layers

Profiles support **layers** --- a way to inherit tag definitions from other
profiles. For example, the `phpbb` profile layers on top of `common`, inheriting
all common tags and adding phpBB-specific ones.

```toml
# phpbb.toml
layers = ["common"]

# (simplified example)
[tags.php]
template = "```php\n{content}\n```"
raw = true
```

Layers are resolved recursively. When multiple layers define the same tag,
the last one wins (last-writer-wins semantics).

## Excluding tags

A profile can exclude tags inherited from its layers using `exclude_tags`:

```toml
layers = ["common"]
exclude_tags = ["color", "size"]
```

## Custom profiles

Create a TOML file in your config directory:

```
~/.config/bbcodex/profiles/myprofile.toml
```

Or specify a custom directory:

```bash
bbcodex convert --profile myprofile --profile-dir ./profiles input.bbcode
```

From the library:

```python
converter = BBCode(profile="myprofile", profile_dirs=["./profiles"])
```

### Profile format

```toml
description = "My custom profile"
layers = ["common"]
markdown_preset = "gfm"  # optional: default Markdown preset
unknown_tags = "passthrough"  # or "strip" or "error"

[tags.custom]
template = "**{content}**"
```

### Tag definition fields

Tags can use **template mode** or **regex mode**:

!!! warning
    Template mode and regex mode are mutually exclusive --- a tag definition
    must use one or the other, never both.

**Template mode** uses placeholders:

- `{content}` --- the tag's inner content
- `{attr}` --- the tag's attribute value (e.g., `[url=https://...]`)
- `{attr.0}` --- positional attribute
- `{attr.KEY}` --- named attribute

Available template fields:

| Field | Used when |
|-------|-----------|
| `template` | Default template |
| `template_no_attr` | No attribute present |
| `template_with_attr` | Attribute present |
| `template_block` | Content contains one or more newlines |
| `template_inline` | Content contains no newlines (single-line) |

**Regex mode** uses `pattern` and `replace` for structural transforms (e.g., lists):

```toml
[tags.list_unordered]
pattern = '\[list\]\s*([\s\S]*?)\[/list\]'
replace = '{1}'
sub_pattern = '\[\*\]\s*(.*?)(?=\[\*\]|\s*$)'
sub_replace = "- {1}\n"
```

### Additional tag options

| Field | Type | Description |
|-------|------|-------------|
| `self_closing` | bool | Tag has no closing tag (e.g., `[hr]`) |
| `raw` | bool | Content is not parsed as BBCode (e.g., `[code]`) |
| `content_prefix` | string | Prefix for each content line (e.g., `"> "` for blockquotes) |
| `distribute` | bool | Split content on paragraph boundaries and apply the template to each segment independently |

## Unknown tag handling

The `unknown_tags` setting controls what happens when bbcodex encounters a tag
that isn't defined in the active profile:

| Strategy | Behavior |
|----------|----------|
| `passthrough` | Keep the raw BBCode tags in the output (default) |
| `strip` | Remove the tags but keep the content |
| `error` | Raise an `UnknownTagError` with the tag name and position |
