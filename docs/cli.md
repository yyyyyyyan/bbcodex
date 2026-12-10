# CLI reference

The `bbcodex` command comes with the `cli` extra, `bbcodex[cli]`. [Install](index.md#install) shows how to install it.

Every command takes `-h` or `--help`, and `bbcodex --version` or `bbcodex -V` prints the installed version. [`bbcodex help`](#bbcodex-help) shows the same help. `python -m bbcodex` runs the same command.

`convert`, `validate` and `fix` read stdin when you leave out `file`, and when you give `-` as the file. To read a file named `-`, write it `./-`.

`convert` and `fix` write their result to stdout, or to the file that `-o` names. Everything else that `convert`, `validate` and `fix` print goes to stderr: the issues that `validate` finds, a status line such as `✓ Wrote post.md`, and errors. So a pipe or a redirect of their stdout carries only the result. `bbcodex --version`, `bbcodex help`, `profiles list` and `profiles show` print what they show to stdout.

The examples on this page use this file:

```bash { .cli }
printf '[b]Hello[/b] [s]old[/s] *not bold*\n' > post.bbcode
```

## `bbcodex convert`

Convert BBCode to Markdown.

```text { .no-copy }
bbcodex convert [OPTIONS] [file]
```

| Option | Description |
|--------|-------------|
| `file` | Input file. Without one, or with `-`, `convert` reads stdin |
| `-o`, `--output FILE` | Output file. Without one, `convert` writes stdout |
| `--profile NAME` | BBCode profile name |
| `--preset NAME` | Markdown preset name |
| `--unknown-tags VALUE` | Unknown tag handling: `passthrough`, `strip` or `error` |
| `--profile-dir DIR` | Extra directory to search for profiles |
| `--escape`, `--no-escape` | Escape plain text that Markdown would read as syntax. The default is the configuration file's `escape`, else on |
| `--html-entities`, `--no-html-entities` | Decode HTML entities such as `&quot;`, for text that its platform stores HTML-escaped once. The default is the profile's `html_entities`, which is on in `gazelle` and off in the other profiles |
| `--stored`, `--no-stored` | Read the input in the form in which its platform stores posts, which the profile's `stored_form` names, such as a post from a phpBB database. Off by default. It can't be used with `--html-entities` |
| `--encoding NAME` | Encoding of the input file. The default is `utf-8`. The output is always UTF-8 |

When you leave out `--preset` or `--unknown-tags`, bbcodex takes the profile's own setting, then the configuration file's, then the built-in default. See [Configuration](guide/configuration.md#which-setting-applies).

Tags nested more than 100 levels deep are kept as written, together with their closing tags. [Limits](limits.md#nesting-depth) says what `validate` and `fix` do with them.

### Examples

Convert a file to stdout:

```bash { .cli }
bbcodex convert post.bbcode
```

```markdown
**Hello** ~~old~~ \*not bold\*
```

Convert from stdin:

```bash { .cli }
echo "[b]Hello[/b]" | bbcodex convert
```

```markdown
**Hello**
```

Name stdin as the file with `-`:

```bash { .cli }
echo "[b]Hello[/b]" | bbcodex convert - --profile phpbb
```

```markdown
**Hello**
```

Write a file, with a profile and a preset. The command prints `✓ Wrote post.md` to stderr, and `cat` prints the file:

```bash { .cli }
bbcodex convert --profile phpbb --preset reddit post.bbcode -o post.md
cat post.md
```

```ansi
[32m✓ [0mWrote post.md
**Hello** ~~old~~ \*not bold\*
```

Leave text that is already Markdown as it is:

```bash { .cli }
bbcodex convert --no-escape post.bbcode
```

```markdown
**Hello** ~~old~~ *not bold*
```

## `bbcodex validate`

Validate BBCode and report structural issues.

```text { .no-copy }
bbcodex validate [OPTIONS] [file]
```

| Option | Description |
|--------|-------------|
| `file` | Input file. Without one, or with `-`, `validate` reads stdin |
| `--profile NAME` | BBCode profile name |
| `--unknown-tags VALUE` | `error` reports each unknown tag as an issue. `strip` and `error` also report an unknown tag left open as unclosed. `passthrough` ignores unknown tags. See [Unknown tag handling](guide/profiles.md#unknown-tag-handling) |
| `--profile-dir DIR` | Extra directory to search for profiles |
| `-v`, `--verbose` | Show the source line for each issue |
| `--stored`, `--no-stored` | Read the input in the form in which its platform stores posts, which the profile's `stored_form` names. Off by default. The line numbers and source lines are those of the text as typed |
| `--encoding NAME` | Encoding of the input file. The default is `utf-8` |

`validate` takes its unknown-tag handling from the same places as `convert`, in the same order: the flag, then the profile's own setting, then the configuration file, then `passthrough`. See [Configuration](guide/configuration.md#which-setting-applies).

`validate` exits with code 1 when it finds an issue, and with code 0 when it finds none. It doesn't check text that a regex tag matches, as [Limits](limits.md#regex-tags-in-validate-and-fix) says.

### Examples

This file has two unclosed tags, so the command exits with code 1. A script that runs with `set -e` stops here:

```bash { .cli }
printf '[quote]See [b]this\n' > broken.bbcode
bbcodex validate -v broken.bbcode
```

```ansi
[31m✗ [0m[2mbroken.bbcode:1[0m  Unclosed tag [quote]
  [2m[quote]See [b]this[0m
[31m✗ [0m[2mbroken.bbcode:1[0m  Unclosed tag [b]
  [2m[quote]See [b]this[0m

[1m2 issues found[0m
```

## `bbcodex fix`

Fix structural issues in BBCode, such as unclosed and misnested tags.

```text { .no-copy }
bbcodex fix [OPTIONS] [file]
```

| Option | Description |
|--------|-------------|
| `file` | Input file. Without one, or with `-`, `fix` reads stdin |
| `-o`, `--output FILE` | Output file. Without one, `fix` writes stdout |
| `-i`, `--inplace` | Fix the file in place |
| `--profile NAME` | BBCode profile name |
| `--profile-dir DIR` | Extra directory to search for profiles |
| `--stored`, `--no-stored` | Read the input in the form in which its platform stores posts, which the profile's `stored_form` names. Off by default. `fix` writes the BBCode as typed, not in the stored form |
| `--encoding NAME` | Encoding of the input file and of the file written. The default is `utf-8` |

`--inplace` and `--output` can't be used together, and `--inplace` needs a `file` argument.

`fix` writes the fixed text, then prints a summary to stderr. It exits with code 1 when issues remain that it can't fix, and with code 0 when none do. It writes the text in both cases, so with `-o` or `--inplace` the file holds what `fix` could fix even when the command exits with code 1.

`fix` has no `--unknown-tags` option. It takes the profile's `unknown_tags`, then the configuration file's, then `passthrough`. With `strip` or `error`, it closes an unknown tag that was left open, as [Unknown tag handling](guide/profiles.md#unknown-tag-handling) says.

### Examples

Write the fixed text to a new file, and keep the original:

```bash { .cli }
bbcodex fix broken.bbcode -o fixed.bbcode
cat fixed.bbcode
```

```ansi
[32m✓ [0mFixed 2 issues
[quote]See [b]this[/b][/quote]
```

The summary goes to stderr, and the fixed text to the file. Without `-o`, `fix` writes the fixed text to stdout instead.

To replace the file with the fixed text, ask for it with `--inplace`:

```bash { .cli }
bbcodex fix broken.bbcode --inplace
```

## `bbcodex help`

Show the help of bbcodex, or of one command.

```text { .no-copy }
bbcodex help [OPTIONS] [COMMAND]...
```

`bbcodex help` prints what `bbcodex --help` prints, and `bbcodex help COMMAND` prints what `bbcodex COMMAND --help` prints. A name that is not a command is a usage error: the command lists the names that exist and exits with code 2.

### Examples

```bash { .cli }
bbcodex help profiles
```

```ansi
[1m [0m[1;33mUsage: [0m[1mbbcodex profiles [OPTIONS] COMMAND [ARGS]...[0m

 List and show the BBCode profiles and the Markdown presets.

[2m╭─[0m[2m Options [0m[2m───────────────────────────────────────────────────────────────────[0m[2m─╮[0m
[2m│[0m [1;36m-[0m[1;36m-help[0m  [1;32m-h[0m      [1;2;33m<[0m[1;33mbool[0m[1;2;33m>[0m  Show this message and exit.                          [2m│[0m
[2m╰──────────────────────────────────────────────────────────────────────────────╯[0m
[2m╭─[0m[2m Commands [0m[2m──────────────────────────────────────────────────────────────────[0m[2m─╮[0m
[2m│[0m [1;36mlist[0m[1;36m [0m List available profiles and presets.                                   [2m│[0m
[2m│[0m [1;36mshow[0m[1;36m [0m Show details of a profile or preset.                                   [2m│[0m
[2m╰──────────────────────────────────────────────────────────────────────────────╯[0m
```

```bash { .cli }
bbcodex help profiles nope
```

```ansi
[1;33mUsage: [0m[1mbbcodex help [OPTIONS] [COMMAND]...[0m
[2mTry [0m[2;34m'bbcodex help [0m[1;2;34m-h[0m[2;34m'[0m[2m for help.[0m
[31m╭─[0m[31m Error [0m[31m─────────────────────────────────────────────────────────────────────[0m[31m─╮[0m
[31m│[0m No command named 'nope' (expected one of 'list', 'show')                     [31m│[0m
[31m╰──────────────────────────────────────────────────────────────────────────────╯[0m
```

## `bbcodex profiles list`

List the available profiles and presets, and show which are the defaults and which profiles are custom: those that load from a file in `--profile-dir` or in `bbcodex/profiles/` of the [configuration directory](guide/configuration.md#profile-directory). `bbcodex profiles` with no subcommand runs `profiles list`.

```text { .no-copy }
bbcodex profiles list [OPTIONS]
```

| Option | Description |
|--------|-------------|
| `--profile-dir DIR` | Extra directory to search for profiles |

A custom profile that has the name of a built-in profile replaces it, because bbcodex searches your directories first. The list shows the name once, as custom, with the description of your file.

### Examples

List the profiles with one of your own in `profiles/myforum.toml`:

```toml { .cli data-path="profiles/myforum.toml" }
description = "My forum"
layers = ["common"]
```

```bash { .cli }
bbcodex profiles list --profile-dir profiles
```

```ansi
[1mPROFILES[0m
  [36mbbcode_org[0m        [2mTags defined by the bbcode.org specification[0m
  [36mcommon[0m[2m (default)[0m  [2mThe BBCode tags that most platforms share[0m
  [36mgazelle[0m           [2mGazelle-based music trackers[0m
  [36mgodot[0m             [2mGodot's RichTextLabel[0m
  [36mgodot_classref[0m    [2mGodot's class reference[0m
  [36mmyforum[0m[2m (custom)[0m  [2mMy forum[0m
  [36mphpbb[0m             [2mphpBB forum software[0m
  [36msteam[0m             [2mSteam store pages, Workshop, news and forums[0m
  [36munit3d[0m            [2mUNIT3D-based torrent trackers[0m
  [36mvbulletin[0m         [2mvBulletin forum software[0m
  [36mxenforo[0m           [2mXenForo forum software[0m

[1mPRESETS[0m
  [36mcommonmark[0m        [2mStrict CommonMark[0m
  [36mgfm[0m[2m (default)[0m     [2mGitHub Flavored Markdown[0m
  [36mgithub[0m            [2mGitHub Markdown with Alerts[0m
  [36mobsidian[0m          [2mObsidian Markdown[0m
  [36mreddit[0m            [2mReddit Markdown[0m
```

## `bbcodex profiles show`

Show a summary of a profile or a preset. For a profile, the command shows the metadata, where the profile comes from (`built in`, or the path of its file) and each tag, with the tag's role and its main template. For a preset, it shows the metadata and each role. The summary leaves out the other templates, the variants and the pipe-table form, which can change the Markdown of a given tag. To see the Markdown for a post, convert it, as [Inspecting presets](guide/presets.md#inspecting-presets) shows.

```text { .no-copy }
bbcodex profiles show [OPTIONS] {name}
```

| Option | Description |
|--------|-------------|
| `name` | Profile or preset name |
| `--profile-dir DIR` | Extra directory to search for profiles |

### Examples

Show a profile of your own. This one has two tags:

```toml { .cli data-path="profiles/myforum.toml" }
description = "My forum"

[tags.b]
role = "bold"

[tags.rainbow]
template = "{content}"
```

```bash { .cli }
bbcodex profiles show myforum --profile-dir profiles
```

```ansi
[1;36mmyforum[0m
[2mMy forum[0m

[1mSource: [0mprofiles/myforum.toml
[1mUnknown tags: [0mpassthrough

[1mRole mappings rendered with preset: [0mgfm

[1mName   [0m[1m [0m[1m [0m[1mType    [0m[1m [0m[1m [0m[1mRole[0m[1m [0m[1m [0m[1mMapping[0m
[36mb      [0m[36m [0m[2m [0m[2mrole    [0m[2m [0m[35m [0m[35mbold[0m[35m [0m **{content}**
[36mrainbow[0m[36m [0m[2m [0m[2mtemplate[0m[2m [0m[35m [0m[35m    [0m[35m [0m {content}
```

To show a built-in profile or preset, give its name, as in `bbcodex profiles show phpbb` or `bbcodex profiles show commonmark`. Their output is long, because it lists every tag or role that they define, so you may want to pipe it to `less`.
