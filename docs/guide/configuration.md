# Configuration

bbcodex can be configured through a TOML configuration file and environment
variables. Configuration sets defaults for the CLI --- the Python library
accepts all options directly via constructor parameters.

## Configuration file

Create a configuration file at:

```
~/.config/bbcodex/config.toml
```

If `XDG_CONFIG_HOME` is set, the config file is read from:

```
$XDG_CONFIG_HOME/bbcodex/config.toml
```

### Available settings

```toml
# Default profile (used when --profile is not specified)
default_profile = "common"

# Default Markdown preset (used when neither --preset nor the profile's
# markdown_preset names one)
default_preset = "gfm"

# How to handle unknown tags: "passthrough", "strip", or "error"
unknown_tags = "passthrough"

# Escape plain text in `convert` (false when the posts are Markdown already)
escape = true
```

All settings are optional. `escape` is a boolean, and the others are
strings. A setting of another type, such as `default_profile = 5`, stops
every command that reads the configuration with an error that names the key
and the expected type. Other keys are ignored without a warning. For `unknown_tags` and the Markdown preset the
effective value is, from highest to lowest priority:

1. the CLI flag (`--unknown-tags`, `--preset`)
2. the profile's own `unknown_tags` / `markdown_preset` setting
3. the configuration file
4. the built-in default (`passthrough`, `gfm`)

For every other setting, CLI flags take precedence over the configuration
file.

A profile's `markdown_preset` takes precedence over `default_preset`. See [Which preset applies](presets.md#which-preset-applies).

## Custom profile directory

Place custom profiles in:

```
~/.config/bbcodex/profiles/
```

Profiles in this directory are automatically discovered and can be used by
name, just like built-in profiles.

You can also specify an additional profile directory with `--profile-dir`:

```bash
bbcodex convert --profile myprofile --profile-dir ./my-profiles input.bbcode
```

### Profile search order

When resolving a profile name, bbcodex searches directories in this order:

1. `--profile-dir` (CLI flag, highest priority)
2. `~/.config/bbcodex/profiles/` (user config directory)
3. Built-in profiles (bundled with bbcodex)

The first match wins.

## Environment variables

| Variable | Description |
|----------|-------------|
| `XDG_CONFIG_HOME` | Override the default config directory (`~/.config`) |
| `NO_COLOR` | Disable colored CLI output (any non-empty value) |
