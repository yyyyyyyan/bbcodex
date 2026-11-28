# Configuration

The configuration file sets the defaults of the `bbcodex` command. The library reads no configuration file: `BBCode` takes each setting as a parameter.

## Configuration file

The configuration file is `bbcodex/config.toml` under the directory that `XDG_CONFIG_HOME` names, or under `~/.config` when the variable is not set. Without the file, each setting has its built-in default.

```toml
default_profile = "phpbb"
default_preset = "reddit"
unknown_tags = "strip"
```

With this file, `convert` reads phpBB tags, writes Reddit Markdown and drops the unknown `[kbd]` tag:

```bash
printf '[spoiler]It took me ten minutes.[/spoiler]\nPress [kbd]C[/kbd].\n' > post.bbcode
bbcodex convert post.bbcode
```

```text
>!It took me ten minutes.!<

Press C.
```

## Settings

Every setting is optional.

| Key | Type | Default | What it sets |
|---|---|---|---|
| `default_profile` | string | `"common"` | The profile of `convert`, `validate` and `fix` |
| `default_preset` | string | `"gfm"` | The preset of `convert`, when the profile has no `markdown_preset` |
| `unknown_tags` | `"passthrough"`, `"strip"` or `"error"` | `"passthrough"` | How `convert`, `validate` and `fix` treat an unknown tag, when the profile has no `unknown_tags` |
| `escape` | boolean | `true` | Whether `convert` escapes plain text that Markdown would read as syntax |

Every command reads the file. A command stops with exit code 1 when the file is not valid TOML or a value has the wrong type. The error names the file:

```text
✗ Error: /home/alice/.config/bbcodex/config.toml: 'default_profile' must be a string, got integer 5
```

An `unknown_tags` value outside the three stops `convert`, `validate` and `fix`, with `Invalid unknown_tags value: 'drop'`. bbcodex ignores every other key.

## Which setting applies

A command-line option overrides the configuration file. The profile's own `markdown_preset` and `unknown_tags` sit between the two:

| Setting | From highest to lowest priority |
|---|---|
| Profile | `--profile`, `default_profile`, `common` |
| Preset | `--preset`, the profile's `markdown_preset`, `default_preset`, `gfm` |
| Unknown tags | `--unknown-tags`, the profile's `unknown_tags`, `unknown_tags`, `passthrough` |
| Escaping | `--escape` or `--no-escape`, `escape`, on |

With the file above, `--preset` overrides `default_preset`:

```bash
bbcodex convert --preset gfm post.bbcode
```

```text
<details><summary>Spoiler</summary>

It took me ten minutes.

</details>

Press C.
```

## Profile directory

The CLI also finds profiles in `bbcodex/profiles/` next to the configuration file. It searches for a profile name in this order, and the first match wins:

1. The directory that `--profile-dir` names.
2. `bbcodex/profiles/` in the configuration directory.
3. The built-in profiles.

The [profiles guide](profiles.md#custom-profiles) shows how to write one.

## Environment variables

| Variable | Effect |
|---|---|
| `XDG_CONFIG_HOME` | The directory that holds `bbcodex/config.toml` and `bbcodex/profiles/`. The default is `~/.config`. |
| `NO_COLOR` | Any value other than empty turns off color in the CLI's output. |
