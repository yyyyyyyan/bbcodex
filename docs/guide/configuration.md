# Configuration

The configuration file sets the defaults of the `bbcodex` command. The library reads no configuration file: `BBCode` takes each setting as a parameter.

## Configuration file

The configuration file is `bbcodex/config.toml` under the directory that `XDG_CONFIG_HOME` names, or under `~/.config` when the variable is not set. Without the file, each setting has its built-in default.

```toml { .cli data-path="~/.config/bbcodex/config.toml" }
default_profile = "phpbb"
default_preset = "reddit"
unknown_tags = "strip"
```

With this file, `convert` reads phpBB tags, writes Reddit Markdown and drops the unknown `[kbd]` tag:

```bash { .cli }
printf '[spoiler]It took me ten minutes.[/spoiler]\nPress [kbd]C[/kbd].\n' \
  > post.bbcode
bbcodex convert post.bbcode
```

```markdown
>!It took me ten minutes.!<

Press C.
```

## Settings

Every setting is optional.

| Key | Type | Default | What it sets |
|---|---|---|---|
| `default_profile` | string | `"common"` | The profile of `convert`, `validate` and `fix` |
| `default_preset` | string | `"gfm"` | The preset of `convert`, when the profile has no `markdown_preset`. `validate` and `fix` load it too, so a preset that doesn't exist stops them |
| `unknown_tags` | `"passthrough"`, `"strip"` or `"error"` | `"passthrough"` | How `convert`, `validate` and `fix` treat an unknown tag, when the profile has no `unknown_tags` |
| `escape` | boolean | `true` | Whether `convert` escapes plain text that Markdown would read as syntax |

Every command reads the file. A command stops with exit code 1 when the file is not valid TOML or a value has the wrong type. The error names the file. With this file, `convert` stops with an error:

```toml { .cli data-path="~/.config/bbcodex/config.toml" data-temporary="true" }
default_profile = 5
```

```bash { .cli data-columns="300" }
bbcodex convert post.bbcode
```

```ansi
[31m✗ [0mError: /home/alice/.config/bbcodex/config.toml: 'default_profile' must be a string, got integer 5
```

An `unknown_tags` value that is not one of the three stops `convert`, `validate` and `fix`, with the message `Invalid unknown_tags value: 'drop'`. bbcodex ignores every other key.

## Which setting applies

A command-line option overrides the configuration file. The profile's own `markdown_preset`, `unknown_tags` and `html_entities` sit between the two. The table gives the order for every command:

| Setting | Commands | From highest to lowest priority |
|---|---|---|
| Profile | `convert`, `validate`, `fix` | `--profile`, `default_profile`, `common` |
| Preset | `convert`, `validate`, `fix` | `--preset`, the profile's `markdown_preset`, `default_preset`, `gfm`. Only `convert` has `--preset`. `validate` and `fix` start at the profile's `markdown_preset`. They stop when the preset doesn't exist, although their result doesn't depend on it |
| Unknown tags | `convert`, `validate`, `fix` | `--unknown-tags`, the profile's `unknown_tags`, the configuration file's `unknown_tags`, `passthrough`. `fix` has no `--unknown-tags`, so it starts at the profile's |
| Escaping | `convert` | `--escape` or `--no-escape`, `escape`, on |
| HTML entities | `convert` | `--html-entities` or `--no-html-entities`, the profile's `html_entities`, off |

[Unknown tag handling](profiles.md#unknown-tag-handling) says what each unknown-tag strategy does in each command.

With the file above, `--preset` overrides `default_preset`:

```bash { .cli }
bbcodex convert --preset gfm post.bbcode
```

```markdown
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

[`bbcodex profiles list`](../cli.md#bbcodex-profiles-list) marks a profile from the first two as custom.

The [profiles guide](profiles.md#custom-profiles) shows how to write a profile.

## Environment variables

| Variable | Effect |
|---|---|
| `XDG_CONFIG_HOME` | The directory that holds `bbcodex/config.toml` and `bbcodex/profiles/`. The default is `~/.config`. |
| `NO_COLOR` | Any value other than empty turns off color in the CLI's output. |
