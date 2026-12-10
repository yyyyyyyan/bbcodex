# Profiles

A profile describes one platform: which BBCode tags it recognizes, how each tag parses, and which [role](presets.md#roles) each tag renders as. Each profile is a TOML file that maps tag names to tag definitions. The active [preset](presets.md) renders the roles.

## Built-in profiles

The built-in profiles describe the BBCode that most platforms share, the BBCode of forum and tracker engines, and the BBCode of large public platforms that many people convert, such as Steam. They don't describe single communities. For the tags of one site, write a [custom profile](#custom-profiles) that layers on the profile of its engine.

| Profile | Platform | Layers | What sets it apart |
|---------|----------|--------|--------------------|
| `common` | Any | none | The general-purpose profile, and the default: bold, links, quotes, code, lists, tables and the other tags that most platforms share |
| `bbcode_org` | Any | `common` | The `[ul]`, `[ol]` and `[li]` lists and the `[youtube]` tag of the [bbcode.org reference][bbcode-org] |
| `phpbb` | phpBB | `common` | `[attachment]` |
| `xenforo` | XenForo | `common` | `[media]` embeds, `[ispoiler]`, `[icode]`, `[plain]` and the `[heading=1]` to `[heading=3]` headings |
| `vbulletin` | vBulletin | `common` | `[php]`, `[noparse]`, `[indent]` and `[attach]` |
| `gazelle` | Gazelle | `common` | `[hide]` spoilers and `[*]` lines without a `[list]`. It decodes HTML entities in the text, ends a `[code]` at the closing tag of the tag around it, and never opens a tag again after a misnest |
| `unit3d` | UNIT3D | `common` | `[h1]` to `[h6]`, `[small]`, `[youtube]`, `[video]` and `[comparison]` |
| `steam` | Steam | `common` | The tags of [Steam's formatting help][steam-help]: `[h1]` to `[h3]`, `[strike]`, `[olist]`, `[noparse]`, `[quote=Name;id]`, and `[hr][/hr]` as one rule |
| `godot` | Godot | none | The tags of [`RichTextLabel`][godot-rtl]: the effects, fonts and colors, `[ul]` and `[ol]` lists, `[table]`, `[lb]` and `[rb]`, and `[char]`. It takes no layer, because `RichTextLabel` shows `[quote]`, `[list]` and the other tags of `common` as text |
| `godot_classref` | Godot | `godot` | The tags of Godot's [class reference][godot-classref]: links to classes and members, such as `[Sprite2D]` and `[method Node3D.hide]`, `[param]`, `[kbd]`, and `[codeblock]` and `[codeblocks]` |

[bbcode-org]: https://www.bbcode.org/reference.php
[steam-help]: https://steamcommunity.com/comment/Recommendation/formattinghelp
[godot-rtl]: https://docs.godotengine.org/en/stable/tutorials/ui/bbcode_in_richtextlabel.html
[godot-classref]: https://docs.godotengine.org/en/latest/engine_details/class_reference/index.html

The `phpbb` profile reads BBCode as its author typed it, which is what phpBB's edit box shows. phpBB stores a post in another form:

| phpBB version | How it stores `[b]bold[/b]` |
|---|---|
| 3.0 and 3.1 | `[b:1abcd2ef]bold[/b:1abcd2ef]`, with the post's `bbcode_uid` in every tag and its text HTML-escaped |
| 3.2 and later | XML, such as `<r><B><s>[b]</s>bold<e>[/b]</e></B></r>` |

To convert a post as phpBB stores it, in either form, pass `stored=True`, or `--stored` on the command line. bbcodex then turns the post back into the text that its author typed, as phpBB's edit box does, before it converts it. It tells the two forms apart as phpBB does: a post that starts with an `<r>` or `<t>` tag is XML. From the XML, it removes the tags and decodes the entities once. From the older form, it takes the `bbcode_uid` off each tag, turns each smiley back into its code and each link that phpBB made into its address, and decodes the HTML entities once. `decode_stored()` returns that text:

```python
from bbcodex import BBCode

stored = (
    "[quote=&quot;Ann&quot;:1abcd2ef]Use [b:1abcd2ef]this[/b:1abcd2ef] "
    '<!-- s:) --><img src="{SMILIES_PATH}/icon_e_smile.gif" alt=":)" '
    'title="Smile" /><!-- s:) -->[/quote:1abcd2ef]'
)
xml = (
    '<r><QUOTE author="Ann"><s>[quote="Ann"]</s>Use <B><s>[b]</s>this<e>[/b]</e>'
    "</B> <E>:)</E><e>[/quote]</e></QUOTE></r>"
)
converter = BBCode(profile="phpbb", stored=True)

print(converter.decode_stored(stored))
print(converter.decode_stored(xml))
print(converter.convert(xml))
```

```markdown
[quote="Ann"]Use [b]this[/b] :)[/quote]
[quote="Ann"]Use [b]this[/b] :)[/quote]
**Ann:**

> Use **this** :)
```

`validate` and `fix` decode the post first too. The position of each issue that `validate` returns is an offset into the text that `decode_stored()` returns, and `fix` returns BBCode as its author would type it, not in the stored form. To check or fix that result again, use a converter without `stored`. `stored=True` with `html_entities` raises `ValueError`, because the decoding already decodes the entities. The decoding comes from the profile's `stored_form` key, so a profile that layers on `phpbb` reads the stored form too.

The `steam` profile also reads the `[previewyoutube=ID;full][/previewyoutube]` tag of Steam's news announcements, as a link to the video. An announcement writes its images as `[img]{STEAM_CLAN_IMAGE}/...[/img]`, and `{STEAM_CLAN_IMAGE}` stands for the address of Steam's image server, which the post doesn't hold. Replace it with that address before you convert, or the images point nowhere.

The `godot` profile reads the BBCode that Godot's `RichTextLabel` shows. Markdown has no fonts, colors, alignment or text effects, so `[color]`, `[font_size]`, `[wave]` and the other tags of that kind keep only their content. `[p]`, `[center]`, `[left]`, `[right]`, `[fill]`, `[indent]` and `[table]` start a paragraph, as they do in `RichTextLabel`. `[bgcolor]` is a highlight. `[br]` is a line break, and `[lb]` and `[rb]` write `[` and `]`, escaped so that they never form a link. `[char=2665]` writes the numeric character reference `&#x2665;`, which Markdown shows as the character, through the [`codepoint` filter](#template-mode). The joiners and the soft hyphen, `[zwj]`, `[zwnj]`, `[wj]` and `[shy]`, are written the same way. The direction controls, such as `[lrm]`, `[rlo]` and `[lri]`, are dropped, and so is a `[char]` that names one, such as `[char=202E]`: they are invisible, and text that hides them can look different from what it holds. Dropping them loses no visible text. A `[char]` whose value is not a hexadecimal code point writes the value as text. The tags of Godot's class reference, such as `[kbd]`, `[codeblock]` and `[method]`, are text in `godot`, because `RichTextLabel` doesn't read them. The `godot_classref` profile reads them.

```python
from bbcodex import BBCode

source = """[center][font_size=24][wave]Patch notes[/wave][/font_size][/center]
Press [lb]E[rb] to [bgcolor=yellow]interact[/bgcolor] [char=2665]
[ul]
Faster loading
New [b]maps[/b]
[/ul]"""
print(BBCode(profile="godot").convert(source))
```

```markdown
Patch notes

Press \[E\] to <mark>interact</mark> &#x2665;

- Faster loading
- New **maps**
```

Some of `RichTextLabel`'s BBCode has no form in Markdown that bbcodex can write:

| Tag | What `RichTextLabel` shows | What bbcodex writes |
|---|---|---|
| `[ul]`, `[ol]` | A list with one item for each line | A list with one item for each line, which starts a paragraph of its own. A list on a line of its own is nested in the item before it, and a code block stays in its item. An item that holds a `[br]` makes the list loose: Markdown puts a blank line between its items |
| `[ol type=a]`, `[ol type=I]` | Items numbered with letters or Roman numerals | Items numbered 1, 2, 3, because Markdown numbers with digits only |
| `[table=N]` with `[cell]` | A table with a new row after every N cells | Each cell on a line of its own, with no table |
| `[code]` | The text of the tags inside it, in a monospaced font | The tags inside it as written, `[lb]` and `[rb]` included, so that a code block keeps its lines |
| `[url={"a": 1}]` | A link whose value goes to the program, not to a browser | A link to that value |
| `[img]res://icon.svg[/img]` | An image from the game's files | An image with the `res://` path as written, which a Markdown viewer can't load |

The `godot_classref` profile reads the BBCode of Godot's class reference: the text of a `<description>` or `<brief_description>` in Godot's class XML, as an XML parser returns it. It takes every tag of `godot`. A link to a class, such as `[Sprite2D]` or `[@GlobalScope]`, and a link to a member, such as `[method Node3D.hide]`, `[member Node2D.scale]` or `[signal Node.renamed]`, writes its name as code, with `()` after a method or a constructor. `[param size]` writes `size` as code. `[code]`, `[kbd]` and `[codeblock]` show their content as written, as the class reference reads them, and a code block with no language is GDScript.

```python
from bbcodex import BBCode

source = """Moves the [Sprite2D] by [param offset], as [method Node2D.translate] does.
[b]Note:[/b] [Color] is a class, and [color=red]red[/color] is a color.
Press [kbd]Ctrl + C[/kbd]."""
print(BBCode(profile="godot_classref").convert(source))
```

```markdown
Moves the `Sprite2D` by `offset`, as `Node2D.translate()` does.\
**Note:** `Color` is a class, and red is a color.\
Press <kbd>Ctrl + C</kbd>.
```

A link has no address, because the address of a class depends on the version of Godot, and the classes of a GDExtension are not on Godot's site. To link the names, give the tags a template with a link in a profile of your own that layers on `godot_classref`. A class name is a word in brackets that starts with a capital letter, as Godot's own tags are lowercase, or one of the three classes with a lowercase name, `[int]`, `[float]` and `[bool]`. So `[Note]` is a link to a class named `Note`. Godot's class XML links to its manual as `[url=$DOCS_URL/tutorials/...]`, and Godot's doc tool puts the manual's address in place of `$DOCS_URL`. bbcodex writes the link as it is, so replace `$DOCS_URL` with the address of the manual for your Godot version, such as `https://docs.godotengine.org/en/stable`, before you convert. `[kbd]` is a key to press, which the `reddit` preset writes as code, as it shows no HTML. A reference with no name, such as `[signal]` alone, is an unclosed tag, as any tag that opens and isn't closed: it takes the text after it as its name, and `validate()` reports it. Godot's class XML always names the reference. Some of the class reference has no form in Markdown that bbcodex can write:

| What the class XML holds | What Godot shows | What bbcodex writes |
|---|---|---|
| A line break | A new paragraph | A line break, as for any text. Join the lines with a blank line before you convert, to get paragraphs |
| The tabs that indent each line | Nothing | Up to three spaces, which Markdown doesn't show |
| The indentation of a `[codeblock]` | A code block without it | A code block with it, and a last line that holds the tabs before `[/codeblock]`. Remove the indentation before you convert |
| `[operator Array.operator []]` | A link to the operator | Text, because the name holds brackets |
| `[codeblock=python]`, a language with no `lang=` | Godot reads only `lang=` | A code block with no language, as only `lang=` is read |

Name a profile when you create the converter:

```python
from bbcodex import BBCode

converter = BBCode(profile="phpbb")
```

`Profile` holds the names of the built-in profiles, so an editor can complete them. Each member is a string equal to the profile's name, so `Profile.PHPBB` selects the same profile as `"phpbb"`:

```python
from bbcodex import BBCode, Profile

print(BBCode(profile=Profile.PHPBB).convert("[b]bold[/b]"))
```

```markdown
**bold**
```

From the CLI, pass `--profile`:

```bash
bbcodex convert --profile phpbb input.bbcode
```

## Layers

A profile can build on other profiles, which are its layers, and take their tag definitions. The `vbulletin` profile builds on `common`, takes all its tags, and adds vBulletin's own, such as `[php]`:

```toml
# vbulletin.toml, in part
description = "vBulletin forum software"
layers = ["common"]

[tags.php]
template = "`{content}`"
template_block = "```php\n{content}\n```"
raw = true
```

A layer can have layers of its own, and bbcodex resolves them all. When two layers define the same tag, the last layer in the list wins.

The layers of a built-in profile are always built-in profiles, even when your own profile builds on it. A `common.toml` in your profile directory does not change `xenforo`. To change what a built-in profile does, write a profile of your own that layers on it and overrides the tags.

A layer file may contain only `description`, `layers`, `tags`, `exclude_tags`, `reopen`, `html_entities`, `raw_ends_at_parent` and `stored_form`. The tags of the layers merge as described above, and `exclude_tags` removes tags as [Excluding tags](#excluding-tags) describes. The three flags, `reopen`, `html_entities` and `raw_ends_at_parent`, and `stored_form` work differently: a profile that doesn't set one takes it from the last of its layers that does. `markdown_preset` and `unknown_tags` set the defaults of the profile that you select, so they belong in that profile: a layer that sets one of them raises `ValueError`.

## Excluding tags

`exclude_tags` removes tags from the profile after its layers and its own `[tags.*]` tables are merged. A preset supplies no tags, so there is nothing to remove from it:

```toml
layers = ["common"]
exclude_tags = ["color", "size"]
```

A layer can set `exclude_tags` too. It removes tags from what that layer and the layers before it define, so a later layer, or the profile itself, can define the tag again. When a profile layers on one that excludes `mp3`, it reads `[mp3]` as plain text unless it defines the tag itself.

## Custom profiles

You can write a profile for your own platform in TOML and load it by name. The Markdown still comes from a preset. A profile file's `markdown_preset` names one of the five built-in presets. A preset that you build in Python, as [Presets in Python](presets.md#presets-in-python) describes, goes to `BBCode`, or to the `markdown_preset` of a [profile built in Python](#profiles-in-python).

Save this profile as `profiles/myforum.toml`. It takes every tag of `common`, maps `[strike]` to the `strikethrough` role, and gives `[rainbow]` a template that keeps only its content:

```toml { .cli data-path="profiles/myforum.toml" }
description = "My forum"
layers = ["common"]

[tags.strike]
role = "strikethrough"

[tags.rainbow]
template = "{content}"
```

Name the profile, and the directory that holds it, when you convert:

```bash { .cli }
printf '[strike]old[/strike] [sup]2[/sup] [rainbow]hi[/rainbow]\n' > post.bbcode
bbcodex convert --profile myforum --profile-dir profiles post.bbcode
```

```markdown
~~old~~ <sup>2</sup> hi
```

`[strike]` and `[sup]` map to roles, so their Markdown follows the preset. `[rainbow]` has a template, so it renders the same under every preset. With `--preset reddit`, the same command prints `~~old~~ ^(2) hi`.

From Python, pass the directory in `profile_dirs`:

```python
from bbcodex import BBCode

converter = BBCode(profile="myforum", profile_dirs=["profiles"])
print(converter.convert("[strike]old[/strike] [rainbow]hi[/rainbow]"))
```

```markdown
~~old~~ hi
```

The CLI also finds a profile in `bbcodex/profiles/` in your configuration directory, such as `~/.config/bbcodex/profiles/myforum.toml`, so there you can leave out `--profile-dir`. The library reads only the directories that you pass.

To see which profiles are yours, and which file a profile loads from, run [`bbcodex profiles list`](../cli.md#bbcodex-profiles-list) and [`bbcodex profiles show`](../cli.md#bbcodex-profiles-show).

To give the profile a default preset or a policy for unknown tags, set `markdown_preset` or `unknown_tags` at the top of the file, with `description` and `layers`. A TOML key belongs to the last table above it, so a key written after `[tags.rainbow]` would be a field of that tag, and bbcodex would reject it as an unknown key of `rainbow`. This is the whole file with both keys:

```toml
description = "My forum"
layers = ["common"]
markdown_preset = "reddit"
unknown_tags = "strip"

[tags.strike]
role = "strikethrough"

[tags.rainbow]
template = "{content}"
```

With this file, the first command prints `~~old~~ ^(2) hi`, in Reddit's Markdown. These two keys belong only in a profile that you select, because a profile that is used as a layer can't set them. To share tags among several profiles, put the tags in a layer without these keys, and set the keys in each profile that builds on it.

### Profiles in Python

`ProfileDef` is a profile that you build in Python and pass to `BBCode` in place of a profile name. It has the keys of a [profile file](#profile-format) as its fields, with the same rules. Each tag definition is a [`TagDef`](../api.md#bbcodex.TagDef). Each layer is the name of a profile, such as `Profile.COMMON`, or another `ProfileDef`. A `markdown_preset` can be a preset name or a [`PresetDef`](presets.md#presets-in-python).

This is the `myforum` profile from above, built in Python:

```python
from bbcodex import BBCode, Profile, ProfileDef, TagDef

myforum = ProfileDef(
    layers=[Profile.COMMON],
    tags={
        "strike": TagDef(role="strikethrough"),
        "rainbow": TagDef(template="{content}"),
    },
)
print(BBCode(myforum).convert("[strike]old[/strike] [rainbow]hi[/rainbow]"))
```

```markdown
~~old~~ hi
```

bbcodex checks a `ProfileDef` when you build it, by the rules of a profile file. A field that breaks one of them raises `ValueError` there, a value of the wrong type raises `TypeError`, and a layer name that is not a [valid name](#names) raises `InvalidNameError`. A layer that is a `ProfileDef` can't set `markdown_preset` or `unknown_tags`, as a layer file can't. A tag field counts as set when it differs from its default. `TagDef(reopen=True)` is the default, so it can't say that a tag keeps reopening under a profile's `reopen=False`, as `reopen = true` in a tag table does. Name such tags in `keep_reopen` instead. A tag that a layer file defines keeps the `reopen` its table sets.

A layer name is looked up when you create `BBCode`: in its `profile_dirs` first, then among the built-in profiles, as for a profile file in `profile_dirs`. A name that matches no profile raises `ProfileNotFoundError`. A `markdown_preset` name is looked up and checked then too, as a profile file's is.

### Names

bbcodex looks up a profile, a layer and a preset by name, and the name is the file name without `.toml`. It accepts a name that:

- is not empty, and does not start with `.`
- contains no `/`, no `\`, no `:` and no control character
- is not a Windows device name such as `nul`, `con` or `com1`, with or without an extension

Letters in any script, digits, `.`, `_`, `-` and spaces are fine, so `phpbb.v3` and `fórum` work. Any other name raises `InvalidNameError`, and so does an empty one: only `None` selects the default.

So a name from user input, from `layers`, from `markdown_preset` or from `config.toml` can't reach a file outside the profile directories by itself. A symbolic link inside one of those directories can: bbcodex trusts the directories in `profile_dirs` and `--profile-dir`, checks the name and not the file, and follows the link wherever it leads.

```python
from bbcodex import BBCode, InvalidNameError

try:
    BBCode(profile="../secrets")
except InvalidNameError as error:
    print(error)
```

```text
Invalid profile name '../secrets': a name must not be empty, start with '.', contain '/', '\' or ':' or a control character, or be a Windows device name such as 'nul'
```

`profiles list` and shell completion skip a file whose name is not accepted, and print one warning for each:

```text
! Skipped ~/.config/bbcodex/profiles/.old.toml: Invalid profile name '.old': a name must not be empty, ...
```

### Profile format

A profile is a TOML file with these top-level keys and one `[tags.<name>]` table per tag. Every key is optional.

| Key | Meaning |
|-----|---------|
| `description` | Text shown by `bbcodex profiles list`. |
| `layers` | Profiles this one builds on. See [Layers](#layers). |
| `markdown_preset` | Default preset for this profile, used when the caller names none. It adds no tags. Only in a profile that you select: a layer that sets it raises `ValueError`. See [Which preset applies](presets.md#which-preset-applies). |
| `unknown_tags` | `passthrough` (default), `strip` or `error`. Only in a profile that you select: a layer that sets it raises `ValueError`. See [Unknown tag handling](#unknown-tag-handling). |
| `html_entities` | `true` if the platform stores its text HTML-escaped once and shows each entity as its character, as Gazelle does. `convert` then decodes the entities in text and in attribute values by Gazelle's rule: a named entity of 2 to 7 characters and a decimal one of 2 to 5 digits, each with its semicolon. A decoded character is never read as BBCode syntax. `false` by default. It is on in `gazelle`. A layer can set it too, and a profile takes it from its layers unless it sets it itself. `BBCode(html_entities=...)` and `--html-entities` override it. |
| `exclude_tags` | Tags to remove from the layers and the profile's own definitions. See [Excluding tags](#excluding-tags). |
| `reopen` | `true` (default) or `false`. With `false`, each tag whose own definition doesn't set `reopen` gets `reopen = false`. Raw tags, self-closing tags, items and containers are never opened again anyway, so the key changes only the other tags, such as inline styles: in `[b][i]x[/b]y[/i]`, the italic ends at `[/b]`, `y` is plain text, and the late `[/i]` is dropped. A tag whose own definition sets `reopen` keeps its value. `gazelle` sets `reopen = false`, because Gazelle never opens a tag again, and the profiles that build on it inherit it. A layer may set it too. See the `reopen` field in [Tag definition fields](#tag-definition-fields). |
| `raw_ends_at_parent` | `false` (default) or `true`. With `true`, a raw tag such as `[code]` that is left open inside another tag ends at that tag's closing tag, even when its own closing tag comes later: in `[quote][code]a[/quote] b [code]c[/code]`, the first `[code]` ends at `[/quote]`, so `b` is text and `c` is code, and `validate` reports the first `[code]` as unclosed. With `false`, the first `[code]` holds everything up to `[/code]`. [Raw tags](#raw-tags) shows both. `gazelle` sets it, because Gazelle parses the content of each tag on its own, and so do the profiles that build on it. A layer may set it too. It is a profile key, not a tag field, because it describes how the platform parses every tag. |
| `stored_form` | The form in which the platform stores its posts. `BBCode(stored=True)` and `--stored` decode the text from that form before they read it. The only value is `phpbb`, both forms in which phpBB stores a post, which the `phpbb` profile sets. Any other value raises `ValueError`. A layer can set it too, and a profile takes it from its layers unless it sets it itself. [Built-in profiles](#built-in-profiles) shows what the decoding does. |
| `[tags.<name>]` | One tag definition. See [Tag definition fields](#tag-definition-fields). The name of a tag that is written in brackets, as `[name]`, holds only lowercase ASCII letters, digits, `_`, `*` and `#`, and doesn't start with `_`, so `[font_size=24]` is a tag and `[_x]` is text. The parser lowercases each name that it reads, so `[FONT_SIZE]` is the same tag. Any other name raises `ValueError`, because the parser would never read the tag. A [regex tag](#regex-mode) and a [tag between two strings](#tags-between-two-strings) are not written in brackets, so their names may hold any character, and the same name in brackets is text. |

### Tag definition fields

A tag definition has one of three modes, which says where the tag's Markdown comes from:

| The tag | Mode | Fields |
|---|---|---|
| Means what a role describes, such as bold or a spoiler | [Role](#role-mode) | `role` |
| Renders the same Markdown under every preset | [Template](#template-mode) | `template` and the other template fields |
| Is text that a regular expression matches before parsing | [Regex](#regex-mode) | `pattern`, with `replace` or with `role` |

A tag that sets only `self_closing = true` has no mode. It parses without a closing tag, but has no rendering of its own, so bbcodex handles it like an [unknown tag](#unknown-tag-handling).

A tag with no mode that is not self-closing renders nothing, so bbcodex rejects it with `ValueError`, and so it rejects a regex tag that sets only half of a pair, such as `pattern` without `replace`. A profile file, a [`ProfileDef`](#profiles-in-python), `BBCode(extra_tags=...)` and `with_tags()` all check a tag definition this way:

```python
from bbcodex import BBCode, TagDef

for tag_def in [TagDef(), TagDef(pattern="a")]:
    try:
        BBCode(extra_tags={"z": tag_def})
    except ValueError as error:
        print(error)
```

```text
Tag 'z' has no template or regex fields
Tag 'z' has regex mode but is missing 'replace'
```

#### Role mode

A role-mode tag names a [role](presets.md#roles), and the active preset renders it. Use it for every tag that has a role, so that the tag follows the preset.

```toml
[tags.hide]
role = "spoiler"

[tags.code]
role = "code"
raw = true
```

Only `variant`, `raw`, `self_closing`, `item_of`, `line_item`, `reopen`, `attr_pattern`, `attr_as_text`, `attr_after_space`, `name_as_text`, `attr_words`, `line_items`, `open`, `close` and `pattern` may be set alongside `role`. Any other field raises an error that names the field to remove:

```text
ValueError: Tag 's' sets role 'strikethrough' and also ['template']; the preset renders the role, so remove ['template'] or remove 'role'
```

A `pattern` next to `role` makes a [regex tag](#regex-mode) that writes what the role writes. The first group of the match is the role's `{text}`, so the tag follows each preset, as a tag in role mode does. The role must have a plain `template` that uses only `{text}` and the attributes, which are empty. A platform that writes an image as `{{img:URL}}` can be read this way:

```toml
[tags.img_braces]
role = "image"
pattern = '\{\{img:(https?://[^\s{}]++)\}\}'
```

With the `gfm` preset it gives `![](https://example.com/a.png)`, and with `reddit`, which has no inline image, `[image](https://example.com/a.png)`.

`variant` picks one of the role's variants, whatever the tag's attribute. The `unit3d` profile writes each heading level in the tag's name this way, and the [`heading` role](presets.md#roles) has a variant for each level:

```toml
[tags.h2]
role = "heading"
variant = "2"
```

So `[h2]Changes[/h2]` gives `## Changes` with every built-in preset. A preset that has no variant of that name renders the role's own definition. `variant` may be set only alongside `role`.

A role that the preset does not define also raises an error, when `BBCode` is created or `with_tags()` is called:

```text
ValueError: Tag 'blink' uses role 'blink', which preset 'gfm' does not define
```

From Python, pass a role-mode `TagDef` to `with_tags()` or `extra_tags`. It is bound to the instance's preset:

```python
from bbcodex import BBCode, TagDef

bb = BBCode(preset="obsidian").with_tags(mark=TagDef(role="highlight"))
print(bb.convert("[mark]key point[/mark]"))
```

```markdown
==key point==
```

#### Template mode

A template-mode tag renders as its template says, under every preset. Use it for a tag that no role describes. A template holds placeholders:

| Placeholder | Value |
|---|---|
| `{content}` | The tag's inner content, rendered as Markdown |
| `{text}` | The tag's inner content as text on one line, without Markdown |
| `{text.1}`, `{text.2}` | A group of the tag's `text_pattern`. [Read the text of a tag](#read-the-text-of-a-tag) shows it |
| `{attr}` | The tag's attribute value, as in `[url=https://...]`. One pair of `"` or `'` that wraps the whole value, as in `[url="https://..."]`, is removed |
| `{attr.0}` | The first value of the attribute: the part that is not a `key=value` pair. In `[url=https://a.com title=t]`, it is `https://a.com` |
| `{attr.KEY}` | A named attribute |

A tag's attribute follows `=`, as in `[url=https://...]`, or a space, as in `[img alt=Cover]`. After a space it must hold at least one `key=value` pair outside quotes, so a bracketed label such as `[MP3 / 320]` or `[MP3 "V0 y=z"]` stays text.

A template may use `{content}` only once. A template that repeats it would double the output at every level of nesting, so bbcodex raises `ValueError` for it. Use `{text}` for the other places, and wherever Markdown can't go, such as a link target:

```python
from bbcodex import BBCode, TagDef

mail = TagDef(template="[{content}](mailto:{text|url})")
bb = BBCode(extra_tags={"mail": mail})
print(bb.convert("[mail][b]me@example.com[/b][/mail]"))
```

```markdown
[**me@example.com**](mailto:me@example.com)
```

A `{text}` or `{attr}` value is escaped for Markdown, so `[quote=[x](http://evil)]` shows its author as text, not as a link. A filter after the name, as in `{attr|url}`, names another place for the value:

| Filter | Use it for | What it does |
|---|---|---|
| `url` | a link target or autolink | Percent-encodes spaces, control characters, `<`, `>`, `(`, `)`, `\`, `"` and `'` |
| `image` | an image source | The same as `url`, and allows PNG, JPEG, GIF and WebP `data:image/` URLs |
| `query` | one component of a query string, such as a name to search for | Percent-encodes every character but letters, digits, `-`, `.`, `_` and `~`, as UTF-8, so a `&`, `#` or `+` stays in the value. The value is not a link target by itself: write the fixed start of the URL in the template |
| `html` | HTML text, such as the text of `<summary>`, and a quoted text attribute, such as `title` | Escapes `&`, `<`, `>`, `"` and `'`. It doesn't make a value safe in an event-handler attribute or in CSS |
| `raw` | a value that must stay as written | Inserts the value unchanged |
| `codepoint` | a hexadecimal code point, such as `2665`, that names a character | Writes the numeric character reference `&#x2665;`, which Markdown shows as the character. A value that names a control of the text's direction, such as `202E`, writes nothing. Any other value, such as `zz`, `0` or `110000`, is written as text |

`{content}` takes no filter, because it is Markdown already. An unknown filter raises `ValueError`, and so does a filter on a fence line, where the value becomes the info string. No check reads the scheme of an `html` value, so write a URL in an HTML attribute with `url`, as in `<a href="{attr|url}">`, or use a Markdown link.

[How a template renders](template-rendering.md) says how bbcodex escapes each value and `{content}`, drops an unsafe link, and places a block or a code fence.

A tag with `distribute` can't use `{text}`, because each line would repeat the text of every line. A `distribute` template and a `content_prefix` can't contain a line break, because each level of nesting would multiply the lines. bbcodex raises `ValueError` for each of these.

A tag picks one of these template fields:

| Field | Used when |
|-------|-----------|
| `template` | No other field applies |
| `template_no_attr` | The tag has no attribute, or its attribute holds no value for a template that reads only `{attr.0}`, as `[quote=""]` and `[URL unfurl="true"]` do |
| `template_with_attr` | The tag has an attribute |
| `template_block` | The content holds a line break; or the tag stands on a line of its own, outside markup that holds no block, such as bold; or the tag has an attribute that `template_block` shows and the other template doesn't, such as the language of a code block |
| `template_inline` | The tag follows text on its line and its content holds no line break. A tag with an attribute and a `template_with_attr` uses that template instead |

#### Regex mode

A regex-mode tag rewrites the raw text before parsing. No built-in profile uses it but `steam`, for `[hr][/hr]` and `[previewyoutube=ID][/previewyoutube]`, because the other modes read every other tag: [an attribute that is the text](#an-attribute-that-is-the-text), [the text of a tag](#read-the-text-of-a-tag) and [tags between two strings](#tags-between-two-strings) cover what the built-in profiles once matched with a pattern. Use regex mode for markup that no tag mode reads. This one turns a `[title]` tag into a heading:

```toml
[tags.title]
pattern = '\[title\]\s*+((?:(?!\[title\]).)*?)\[/title\]'
replace = '## {1}'
```

```python
from bbcodex import BBCode, TagDef

title = TagDef(
    pattern=r"\[title\]\s*+((?:(?!\[title\]).)*?)\[/title\]",
    replace="## {1}",
)
bb = BBCode(extra_tags={"title": title})
print(bb.convert("[title] Release [b]notes[/b][/title]"))
```

```markdown
## Release **notes**
```

| Field | Meaning |
|---|---|
| `pattern` | A Python regular expression, matched against the whole input |
| `replace` | The text that replaces each match. `{1}`, `{2}` and so on insert the groups of the match. A filter after the number encodes a group, as the next paragraph describes |
| `sub_pattern` | Optional. A second regular expression, applied to each group of a match before the group fills `replace`. Set it together with `sub_replace`: a profile that sets only one of the two raises `ValueError` when it loads |
| `sub_replace` | The text that replaces each match of `sub_pattern`, with its own `{1}`, `{2}` groups. Set it together with `sub_pattern` |

`{1|url}` percent-encodes a group, and adjacent groups, as in `{1|url}{2|url}`, make one URL. `{1|query}` encodes a group as one component of a query string, as the `query` [filter](#template-mode) does, and each `{N|query}` stands alone. A regex tag has no tag to drop when a URL is unsafe, so bbcodex percent-encodes the `:` and `&` of an unsafe URL too. A browser then reads it as a relative path. The Markdown that a replacement writes, such as `## `, is not escaped. Neither is a `{1|url}` group in a link target: a Markdown link's destination, an autolink or an HTML attribute. The text of a plain `{1}` group is escaped like any other text, and so is a `{1|url}` group anywhere else.

`validate()` and `fix()` don't check the text that a regex tag matches, because `convert()` rewrites it into Markdown. They hide that text, so a `[b]` that opens in a `[title]` and closes after it is not paired. `fix()` returns the text as written, so with the `steam` profile, `fix("[previewyoutube=abc;full][/previewyoutube]")` is the same text. A position in a validation issue is still an offset into the source.

This tag definition takes time linear in the length of the input. [Running time of regex tags](#running-time-of-regex-tags) says what keeps a pattern linear. A regular expression can't follow nesting, so a tag that can hold itself, such as `[list]`, is better as a [role-mode](#role-mode) or [template-mode](#template-mode) tag.

Both patterns match without regard to case, as the parser does for tag names, so `[TITLE]` and `[Title]` match `\[title\]`. Text that a group captures keeps its case. Literal text in the pattern, such as the `pound` in `\[char\]pound\[/char\]`, ignores case too. To make part of a pattern case-sensitive, wrap it in `(?-i:...)`. To make the whole pattern case-sensitive, wrap all of it, as in `(?-i:\[title\]...\[/title\])`, because Python rejects `(?-i)` at the start of a pattern.

### Additional tag options

| Field | Type | Description |
|-------|------|-------------|
| `self_closing` | bool | The tag has no closing tag, as `[hr]` has none |
| `raw` | bool | The content is not parsed as BBCode, as for `[code]`. [Raw tags](#raw-tags) says how an unclosed one ends |
| `content_prefix` | string | A prefix for each line of the content, such as `"> "` for a block quote |
| `distribute` | bool | Apply the template to each line of the content separately, since a line of the content can end at a block or a paragraph break in the output. [Distributed tags](#distributed-tags) says what happens to whitespace |
| `skip_blank` | bool | Render the content alone, without the template, when it is empty or only whitespace. Bold, italic, underline, strikethrough, subscript, superscript and highlight set it in every built-in preset, so `[b][/b]` renders nothing, not `****`, which is a thematic break |
| `pipe_table` | string | The part of a pipe table that the tag is: `table`, `row` or `cell`. The [presets guide](presets.md#pipe-tables) says when a table renders as one |
| `attr_pattern` | string | A regular expression, matched at the start of the attribute's first value, whose group 1 replaces the attribute. [Pick a part of the attribute](#pick-a-part-of-the-attribute) shows it |
| `attr_as_text` | string | A regular expression that the whole attribute matches when it is the tag's text, as the URL is in Gazelle's `[img=URL]`. Such a tag has no content and no closing tag. [An attribute that is the text](#an-attribute-that-is-the-text) shows it |
| `attr_after_space` | bool | Read the text after a space too, as Godot writes `[method Node3D.hide]`. Set it with `attr_as_text`. [An attribute that is the text](#an-attribute-that-is-the-text) says when such a value is read |
| `attr_words` | array of strings | Words that may stand alone after a space in the tag's attribute, which the tag reads and ignores, as Godot writes `[code skip-lint]`. [Words the tag ignores](#words-the-tag-ignores) shows it |
| `open`, `close` | string | The strings that write the tag in place of `[name]` and `[/name]`, as `==` writes a Gazelle heading. Set both. [Tags between two strings](#tags-between-two-strings) says how they are read |
| `name_as_text` | string | A regular expression that the whole text between `[` and `]` matches when the tag is written as that text alone, as Godot writes a class as `[Sprite2D]`. [A name alone in brackets](#a-name-alone-in-brackets) shows it |
| `single_line` | bool | Join the lines of the content with single spaces, for markup such as a link's text that can't span paragraphs. Content that holds a code fence, a quote or a list item keeps its lines. The lines are joined before `template_block` and `distribute` look for a line break, so those two don't apply to a `single_line` tag. A `single_line` tag left unclosed ends at the first blank line in its content, and `fix()` closes it there |
| `line_items` | bool | Make each line of the content an item, which renders through the tag's `template_item`, or its role's, as Godot's `[ul]` writes one item on each line. [Lines as items](#lines-as-items) shows it |
| `item_of` | string, or array of strings | The tag that holds this one as an item, as `list` holds `*`. An array names several tags that count as one container, as [Lists](#lists) shows. An item needs no closing tag. It ends where the next item of the same tag opens, where a tag around it closes, or at its own closing tag. An item outside its `item_of` tag also ends at a line break. An item in a nested list doesn't end an item of the outer list. `validate()` reports an item with no content, an item outside its `item_of` tag, content of the `item_of` tag outside its items, and a tag left open when the next item starts. `fix()` writes an item's closing tag only where the item would not end without it. An item can't be `raw`, `self_closing` or a regex-mode tag. `item_of` matches the container's name without regard to case, as tag names do |
| `line_item` | bool | The item is complete without its `item_of` tag, as Gazelle's `[*]` lines are, so `validate()` doesn't report it outside one. Outside it, the item ends at its line break, as every item does there. Set it together with `item_of` |
| `reopen` | bool | Set it to `false` for a tag that is not opened again after a misnest, such as a link: in `[b][url=u]x[/b]y[/url]`, the link ends at `[/b]`, and its late `[/url]` is dropped. With `true`, the default, the tag is opened again after the misnest, as `[i]` is in `[b][i]x[/b]y[/i]`. The `common` profile sets it on `[url]`, `[email]` and the table tags. A profile's top-level `reopen` sets it for each tag that doesn't set it itself. A tag that an `item_of` names is never opened again. A link that opened again would put its target on text that was never in the link |
| `template_item` | string | The template of each item directly inside this tag, as `"- {content}"` renders the `[*]` items of a list. [Item templates](#item-templates) says how items are numbered and indented |
| `text_pattern` | string | A regular expression that the tag's whole text matches, whose groups are `{text.1}`, `{text.2}` and so on. On a variant, it says whether the variant applies. [Read the text of a tag](#read-the-text-of-a-tag) shows it |
| `variants` | table | Definitions that replace this one for an attribute value, one table each, as `[tags.box.variants.wide]` for `[box=wide]`. A variant sets only template fields, `content_prefix`, `distribute`, `skip_blank`, `single_line` and `text_pattern`. The key is the attribute's first value, without its quotes and edge whitespace, so `[box=wide]` and `[box="wide"]` pick the same variant. An attribute that holds only named pairs is its own key, without the quotes that wrap it. A key that matches exactly wins, so `a` and `A` can be two variants. Otherwise the one key that differs only in case matches, so `[box=WIDE]` picks `wide` too; when two keys do, such as `Wide` and `WIDE` for `[box=wide]`, neither does. A tag's `variant` field picks a variant of its role the same way. The `list` role uses them for `[list=1]`, `[list=a]` and the other styles. A variant can also be an array of tables that the tag's text picks from, as [Read the text of a tag](#read-the-text-of-a-tag) shows |
| `own_template` | bool | The item renders with its own template inside its `item_of` tag too, instead of that tag's `template_item`. The `gazelle` profile sets it on `[#]`, so a `[#]` item stays numbered in a `[list]` |

In role mode, only `self_closing`, `raw`, `item_of`, `line_item`, `reopen`, `attr_pattern`, `attr_as_text`, `attr_after_space`, `name_as_text`, `attr_words`, `line_items`, `open`, `close` and `pattern` apply, together with `variant`, which [Role mode](#role-mode) describes. The preset sets the other options for the role, and a preset's own roles may not set `attr_pattern` or `attr_as_text`.

#### Raw tags

bbcodex doesn't read BBCode inside a `raw` tag, such as `[code]`, so `[code][b]x[/b][/code]` keeps `[b]x[/b]` as text. Regex tags don't rewrite that content either. When the template puts `{content}` on lines of its own, as a code fence does, bbcodex drops one line break after the opening tag and one before the closing tag, so that `[code]`, a line break, `x`, a line break and `[/code]` give a fence that holds only `x`.

A `raw` tag that is never closed holds the text up to the closing tag of a tag around it. When no such closing tag follows, it holds the text to the end. An unclosed Markdown code fence does the same inside a block quote. So `[quote][code]x[/quote]` ends the code at `[/quote]`. `fix()` adds the missing closing tag there.

When a raw tag's own closing tag comes later than that, the profile's [`raw_ends_at_parent`](#profile-format) decides which closing tag ends it. Take this input:

```text
[quote][code]a[/quote] b [code]c[/code]
```

With `raw_ends_at_parent = false`, as in `common`, the first `[code]` runs on to `[/code]`, past the `[/quote]`. Its code is `a[/quote] b [code]c`, and `validate()` reports the `[quote]` as unclosed. With `raw_ends_at_parent = true`, as in `gazelle`, the first `[code]` ends at `[/quote]`. Its code is `a`, `b` is text, `c` is a second code span, and `validate()` reports the first `[code]` as unclosed.

#### Distributed tags

Whitespace at the start or end of the content, or of a line, moves outside the template as one space, because a delimiter such as `**` does not open or close next to whitespace. This holds for every `distribute` template, whether it has delimiters or not, but not for a `raw` tag or a tag with `content_prefix`.

A code fence and what it holds, a callout title, a block HTML tag and a rule are left as they are. A quote or list marker stays at the start of its line, so `[b]` around a quote or a code block marks up only the text.

#### Item templates

`{n}` is the item's number among the items directly inside the tag, counted from 1. The lines of an item after the first are indented to the column where `{content}` starts, so a nested list or a code block stays in the item. The tag starts on a line of its own, the whitespace between its items is dropped, and each item starts a line.

An item anywhere else uses its own template, indented the same way. The item's template takes every placeholder, and `{attr}` and `{text}` there are the item's own. An item with no content renders nothing.

#### Pick a part of the attribute

Some platforms pack several values into one attribute, as in `[quote=bob|123]`, where `123` is the post. `attr_pattern` keeps the part that the template needs. Here the quote shows only `bob`:

```python
from bbcodex import BBCode, TagDef

quote = TagDef(role="quote", attr_pattern=r"""["']?([^"'|]++)""")
bb = BBCode(extra_tags={"quote": quote})
print(bb.convert("[quote=bob|123]hi[/quote]"))
```

```markdown
**bob:**

> hi
```

`attr_pattern` is a regular expression that is matched at the start of the attribute's first value, the one that `{attr.0}` writes. Group 1 replaces the attribute, so a template, or the role of a preset, sees only that part. Like a regex tag's pattern, it ignores case, and `.` matches a line break.

The pattern never sees the quotes around the first value, or a named pair after it: for `[quote="bob|123" title=t]` it sees `bob|123`. An attribute with only named pairs, such as `[quote=a=b]`, is matched as written, without quotes that wrap it whole.

A tag whose attribute does not match, or matches with an empty group 1, keeps its whole attribute. So does a tag that no template renders, so an unknown `[q=bob|123]` keeps `bob|123` in its output. `validate()` and `fix()` don't read the attribute, so they report and keep it as written.

A regex tag may not set `attr_pattern`, and neither may a template tag that never uses `{attr}`: bbcodex raises `ValueError` for both. Write the pattern so that it takes time linear in the length of the attribute, because bbcodex matches it once for each tag.

#### An attribute that is the text

Some platforms let a tag hold its text in its attribute, with no closing tag. Gazelle writes an image as `[img=URL]`, and as `[img]URL[/img]` too. `attr_as_text` says which attributes are the text. Here an attribute that is a URL makes a whole image, and any other attribute, such as a size, opens a tag that `[/img]` closes:

```python
from bbcodex import BBCode, TagDef

img = TagDef(role="image", attr_as_text=r"https?://[^\s\[\]]+")
bb = BBCode(preset="gfm", extra_tags={"img": img})
print(bb.convert("Cover: [img=https://example.com/a.png] and [img=300]https://example.com/b.png[/img]"))
```

```markdown
Cover: ![](https://example.com/a.png) and ![](https://example.com/b.png)
```

`attr_as_text` is a regular expression that the whole attribute after `=` must match, as written, quotes included, so `[img="https://example.com/a.png"]` opens a tag here. Like a regex tag's pattern, it ignores case, and `.` matches a line break. A tag whose attribute matches ends at its opening tag, as a `self_closing` tag does. It renders as the same tag with the attribute as its content and no attribute, so `[img=URL]` writes what `[img]URL[/img]` writes, under every preset.

`validate()` reports no unclosed tag for such a tag, and `fix()` writes it back as it is. The tags around it are read as for any other tag, so `fix()` turns `[b][img=https://example.com/a.png] bold` into `[b][img=https://example.com/a.png] bold[/b]`.

An `attr_pattern` on the same tag applies only when the tag is not whole, because a whole tag renders with no attribute. A raw, `self_closing` or regex tag, or an item, may not set `attr_as_text`, and neither may a tag whose role the preset makes self-closing: bbcodex raises `ValueError`. The pattern runs on one attribute at a time, so write it to take time linear in the length of the attribute.

Godot's class reference writes the text after a space, with no `=`, as in `[method Node3D.hide]`. Set `attr_after_space` to read such a tag:

```python
from bbcodex import BBCode, TagDef

method = TagDef(
    template="`{content}()`", attr_as_text=r"[\w@.]++", attr_after_space=True
)
bb = BBCode(extra_tags={"method": method})
print(bb.convert("Call [method Node3D.hide] or [method hide]. [method a b] is text."))
```

```markdown
Call `Node3D.hide()` or `hide()`. \[method a b\] is text.
```

The value after the space runs to the `]`, and must hold no `[`, `]` or line break. When `attr_as_text` matches all of it, the tag is whole, as for `=`, and `fix()` writes it back after a space. Any other value after a space is read as for any tag: a value with a named pair, as in `[method a=b]`, opens the tag with that attribute, whatever the pattern, and a value without one is text. The pattern reads the value as a string of its own, as it reads a value after `=`, so `^` and `$` mark the ends of the value. A value can hold a space, as `[operator Color.operator *]` does, when the pattern allows it. `attr_after_space` must be set together with `attr_as_text`, or bbcodex raises `ValueError`. The value can't hold a bracket, so the text that bbcodex reads for these tags never overlaps, and the time stays linear in the length of the input.

#### Words the tag ignores

Godot's class reference marks a code example that its checker should skip with a word after the tag's name, as in `[code skip-lint]`. A word alone after a space is not an attribute that bbcodex reads, so such a tag would be text. `attr_words` lists the words that the tag reads there and ignores:

```python
from bbcodex import BBCode, TagDef

code = TagDef(role="code", raw=True, attr_words=("skip-lint",))
bb = BBCode(extra_tags={"code": code})
print(bb.convert("Call [code skip-lint]draw_*[/code], not [code other]x[/code]."))
```

```markdown
Call `draw_*`, not \[code other\]x\[/code\].
```

The value after the space runs to the `]`, holds no `[`, `]` or line break, and is read when every word in it is one of the tag's words, compared without regard to case. The tag then renders as it does with no attribute, so `[code skip-lint]` writes what `[code]` writes, and a code block keeps its default language. `fix()` writes the words back as typed. Only a value after a space is read as words: `[code=skip-lint]` keeps its attribute. A value that holds a named pair is read as before, so a template's `{attr.lang}` still gets `text` from `lang=text skip-lint`, and the word is one of the attribute's values. Words are split at spaces and tabs. A tag can't set both `attr_words` and `attr_after_space`, which reads the value after a space as the tag's text. A word holds no whitespace, bracket, `=` or quote, and a regex tag can't set `attr_words`.

#### Read the text of a tag

Some tags hold a value in their text that the output needs in another form. vBulletin writes a mention as `[mention=12]@bob[/mention]`, with or without the `@`. `text_pattern` is a regular expression that the tag's whole text must match, and its groups are `{text.1}`, `{text.2}` and so on in the templates:

```python
from bbcodex import BBCode, TagDef

mention = TagDef(template="@{text.1}", text_pattern=r"@?+(.*+)")
bb = BBCode(extra_tags={"mention": mention})
print(bb.convert("[mention=12]@bob[/mention] thanks [mention=13]alice[/mention]"))
```

```markdown
@bob thanks @alice
```

The text is what `{text}` writes, before its lines are joined: the content without its tags or Markdown. So `[mention=12][b]bob[/b][/mention]` matches as `bob`. Like a regex tag's pattern, `text_pattern` ignores case, and `.` matches a line break. A group takes the filters that `{text}` takes, as in `{text.1|url}`, and a group that matched nothing is empty. When the pattern doesn't match, each `{text.N}` is the whole text, as a tag whose attribute doesn't match its `attr_pattern` keeps the whole attribute.

On a [variant](#additional-tag-options), the pattern says whether the variant applies. A variant can be an array of tables, tried in order, and the first whose pattern matches renders the tag. When none matches, the tag's own definition renders it. The `xenforo` profile writes a video as a link only when the text is an id:

```toml
[tags.media]
template_with_attr = "Media ({attr}): {content}"
template_no_attr = "{content}"

[[tags.media.variants.youtube]]
text_pattern = '\s*+([A-Za-z0-9_-]++)[:?&](?:(?:t|start)=)?(\d++)\s*+'
template = "<https://www.youtube.com/watch?v={text.1|url}&t={text.2|url}>"

[[tags.media.variants.youtube]]
text_pattern = '\s*+([A-Za-z0-9_-]++)\s*+'
template = "<https://www.youtube.com/watch?v={text.1|url}>"
```

```python
from bbcodex import BBCode

bb = BBCode(profile="xenforo")
print(bb.convert("[media=youtube]dQw4w9WgXcQ:83[/media]\n\n[media=youtube]dQw4w9WgXcQ[/media]\n\n[media=youtube]not an id[/media]"))
```

```markdown
<https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=83>

<https://www.youtube.com/watch?v=dQw4w9WgXcQ>

Media (youtube): not an id
```

Each table of such an array must set `text_pattern`, because a table without one would hide the tables after it. A tag's `variant` field can't name such an array, or a variant that sets `text_pattern`, because the tag's text, not the profile, decides whether it applies. bbcodex lays out the tag's children before it knows the text, by the tag's own definition. So a variant that sets `text_pattern` must render as a block, or hold blocks, exactly when the tag's own definition does, and an item or a tag with `template_item` can't have one. A template that uses `{text.N}` needs a `text_pattern` with at least N groups. An item, a tag with `template_item` and a regex tag may not set `text_pattern`. bbcodex raises `ValueError` for each of these.

A template that shows only groups, and no `{content}` or `{text}`, gives the tags around it the value it writes as their text. So `[url][mention=12]bob[/mention][/url]` reads `@bob`, and a link around an embedded video reads the video's URL. `validate()` and `fix()` check and close such a tag as any other, but they don't read its text: a text that the pattern doesn't match is no issue, and `fix()` keeps it as written. bbcodex matches the pattern once for each tag, against that tag's text, so write it to take time linear in the length of the text. Possessive quantifiers, such as `++` and `*+`, keep a pattern from backtracking.

#### Tags between two strings

Some platforms write a tag between two strings instead of in brackets. Gazelle writes a heading as `==Heading==`, and a link to its wiki as `[[Page]]`. `open` and `close` give the two strings, and the tag holds what is between them:

```python
from bbcodex import BBCode, TagDef

heading = TagDef(role="heading", variant="2", open="==", close="==")
bb = BBCode(preset="gfm", extra_tags={"heading_2": heading})
print(bb.convert("==Track [i]list[/i]==\nThe rest."))
```

```markdown
## Track *list*

The rest.
```

bbcodex reads such a tag by these rules:

- The content is on one line and holds a character that is not whitespace, so `== ==` is text.
- The content holds no character of either string, so `==` can't close at an `=` inside `[url=...]`. The content of a raw tag that closes on the same line doesn't count, so `==[code]a == b[/code]==` is a heading, and `a == b [code]x == y[/code]` is not.
- When both strings are the same run of one character, as `==` is, only a whole run counts. `===x===` is not a `==` tag, and a profile can define `===` as a tag of its own.
- Where an opening string and a tag start at the same place, as `[[` and `[b]` can, the opening string is read first.
- The tag has no `[name]` form: `[heading_2]` is an unknown tag.

The closing string ends the tag and the tags left open in it, as a closing tag does, and `validate()` reports them as `Misnested tag: closed by ==`. A closing tag of a tag around it ends the tag too, and then its own closing string is dropped, as for a tag that sets `reopen = false`. `fix()` writes the tag back between its strings, so `==Track [i]list==` becomes `==Track [i]list[/i]==`, and leaves out one that a misnest left empty. A heading in bold, italics, underline or strikethrough keeps its marker at the start of the line, so `[b]==x==[/b]` is `## **x**`.

A raw tag between two strings holds text only, as Gazelle's wiki link does: `[[==x==]]` links to the page `==x==`. Its content may hold the characters of its opening string, but not the whole string, so `[[a[b]]` links to `a[b`, and `[[a [[b]]` links only to `b`. Two tags may not open with the same string, and neither string may hold a letter, a digit or whitespace. A tag between two strings can't be self-closing, an item or a regex tag, nor set `attr_as_text`, and its role may not be one that the preset makes self-closing. `open` may not start as a `[name]` tag does, so `[[` is a valid opening string and `[` or `[*` is not.

#### A name alone in brackets

Godot's class reference writes a link to a class as the class name alone in brackets, as in `[Sprite2D]`. `name_as_text` is a regular expression that the text between `[` and `]` must match in full. Text that matches is this tag, with the text as its content:

```python
from bbcodex import BBCode, TagDef

cls = TagDef(template="`{content}`", name_as_text=r"(?-i:@?[A-Z][A-Za-z0-9_]*+)")
bb = BBCode(extra_tags={"class": cls})
print(bb.convert("Move the [Sprite2D] with a [Color]. [color=red]This[/color] is a tag."))
```

```markdown
Move the `Sprite2D` with a `Color`. This is a tag.
```

bbcodex reads such a tag by these rules:

- The text runs from the `[` to the next `[`, `]` or line break, which must be a `]`, and it can't be empty.
- At a `[`, the pattern is tried before a tag, and after the opening string of a [tag between two strings](#tags-between-two-strings).
- Like every pattern in a profile, it ignores case. A pattern that must see the case, as this one does, wraps itself in `(?-i:...)`. Then `[Color]` is a class, and `[color=red]` and `[b]` are still tags. The pattern wins over a tag whose name it matches, so `[B]` and `[URL]` are classes too, as in Godot, whose own tags are lowercase. Their closing tags, `[/B]` and `[/URL]`, are still read as closing tags.
- The pattern reads the text as a string of its own, so `^` and `$` mark its ends.
- The tag has no `[name]` form, so `[class]` is text.
- The content of a raw tag is not read, so `[code][Color][/code]` keeps `[Color]` as code.

`fix()` writes the tag back between `[` and `]`, as it was typed, and `validate()` has nothing to report in it. A profile can have one tag that sets `name_as_text`, or bbcodex raises `ValueError`. Such a tag can't be raw, self-closing, an item or a regex tag, and can't set `attr_as_text`, `attr_pattern` or `open` and `close`. It has no attribute, so its templates can't use `{attr}`. The text that bbcodex reads from each `[` stops at the next bracket, so no two of them overlap, and the time stays linear in the length of the input.

### Lists

A list is a `[list]` tag that holds `[*]` items. The `common` profile maps them to the `list` and `list_item` roles, and makes `[*]` an item of `[list]`:

```toml
[tags.list]
role = "list"

[tags."*"]
role = "list_item"
item_of = "list"
```

The preset renders the list's style from its attribute, as [Roles](presets.md#roles) describes. A list can hold another list, and an item can hold paragraphs, quotes and code blocks:

```python
from bbcodex import BBCode

source = """[list]
[*]First line

second paragraph
[*]Nested:[list=1][*]one[*]two[/list]
[*][quote]A quote[/quote]
[/list]"""
print(BBCode(profile="phpbb").convert(source))
```

```markdown
- First line

  second paragraph

- Nested:
  1. one
  2. two
- > A quote
```

An item can belong to more than one tag. Give `item_of` a list, and the tags count as one container: an item ends at the next item, whichever of the tags it is in, and a nested list with the other name doesn't end it. The `bbcode_org` profile does this for `[li]`, which is an item of `[ul]`, a bullet list, and of `[ol]`, a numbered one:

```toml
[tags.ul]
role = "list"

[tags.ol]
role = "list_ordered"

[tags.li]
role = "list_item"
item_of = ["ul", "ol"]
```

`validate()` reports the mistakes that change how a list renders:

```python
from bbcodex import BBCode

for issue in BBCode().validate("[list]Intro[*]one[*][/list] [*]stray"):
    print(issue.position, issue.tag, issue.message)
```

```text
6 list Content outside an item
17 * Empty item
28 * Item outside [list]
```

Gazelle writes each item on a line of its own, with no `[list]`. The `gazelle` profile makes its `[*]` and `[#]` line items, so outside a `[list]` each one ends at its line break and is not reported. Inside a `[list]` an item can span lines, and `own_template` keeps `[#]` numbered there. The `item_of` of `[#]` names `olist` first, so `[#]` has a scope of its own and does not end an open `[*]`: in a `[*]` line, a `[#]` is a numbered item nested in it, as Gazelle shows it. No `[olist]` tag exists; the name only separates the scopes, and `[list]` still holds `[#]` items.

```toml
[tags."*"]
role = "list_item"
item_of = "list"
line_item = true

[tags."#"]
template = "1. {content}"
item_of = ["olist", "list"]
line_item = true
own_template = true
```

#### Lines as items

Some platforms write a list with no tag for its items: each line of the list is an item. Godot's `[ul]` is such a list. `line_items` makes each line of a tag's content an item, which renders through the tag's `template_item`, as an item tag such as `[*]` does:

```python
from bbcodex import BBCode, TagDef

ul = TagDef(role="list", line_items=True)
ol = TagDef(role="list_ordered", line_items=True)
bb = BBCode(extra_tags={"ul": ul, "ol": ol})
print(bb.convert("Steps:[ol]\nOpen the scene\n[ul]\nPress [b]Play[/b]\n[/ul]\nSave\n[/ol]Done."))
```

```markdown
Steps:

1. Open the scene
   - Press **Play**
2. Save

Done.
```

A line with nothing but whitespace holds no item. A tag that sets `line_items` too, alone on its line, as the `[ul]` above is, joins the item before it, so it renders nested in that item. An inline tag that spans lines, such as `[b]` around two lines, is split at its line breaks, so each line keeps its bold and stays one item. A tag nested more than eight inline tags deep stays whole, which bounds the copies that splitting makes. A tag that holds blocks, such as a code block, stays whole in the item of the line where it starts. A line that starts with an item tag of the list, such as `[*]`, is left as it is, so the item gets one marker. The tag's variants, such as the `list` role's `[ul=1]`, render the lines too. The tag needs a `template_item`, of its own or of its role, and can't be raw, self-closing, an item, distributed or a regex tag. `validate()` and `fix()` read the tag as any other, as the lines change only the Markdown.

### Running time of regex tags

A regex tag runs on the whole input with Python's `re` module, before parsing, and bbcodex sets no time limit on it. So write each `pattern` and `sub_pattern` so that it takes time linear in the length of the input. The output limit of `convert` caps the size of the output, not the time spent, as the [security policy](../security.md) says.

A body that runs lazily to a closing tag, as in `\[title\]\s*([\s\S]*?)\[/title\]`, is quadratic when the closing tag is missing. From every opening tag, `re` scans to the end of the text before it gives up, so doubling the input quadruples the time. Two changes make such a pattern linear:

1. Stop the body at the next opening tag of the same pattern: `((?:(?!\[title\]).)*?)`. A tag of the same name inside it is then left as text.
2. Make each whitespace run possessive, with `\s*+` or `\s++`. A possessive run gives back no characters, so `re` doesn't scan again after each one. For the same reason, in a pattern that checks `\s*$` at every position, consume each run with `\s++` instead.

The `[title]` tag definition above has both changes, so it is linear:

```toml
[tags.title]
pattern = '\[title\]\s*+((?:(?!\[title\]).)*?)\[/title\]'
replace = '## {1}'
```

This one has neither, so it is quadratic on unclosed tags and on long runs of whitespace:

```toml
[tags.title]
pattern = '\[title\]\s*([\s\S]*?)\[/title\]'
replace = '## {1}'
```

To check a pattern, time it on input that repeats its opening tag and never closes it. Time it also on one opening tag followed by a long run of spaces or line breaks. bbcodex compiles every pattern with `re.DOTALL` and `re.IGNORECASE`:

```python
import re
import time

FLAGS = re.DOTALL | re.IGNORECASE
CASES = [
    (r"\[title\]\s*([\s\S]*?)\[/title\]", "[title]" * 8000),
    (r"\[title\]\s*+((?:(?!\[title\]).)*?)\[/title\]", "[title]" * 8000),
    (r"\[title\]\s*([\s\S]*?)\[/title\]", "[title]" + " " * 8000),
    (r"\[title\]\s*+((?:(?!\[title\]).)*?)\[/title\]", "[title]" + " " * 8000),
]
for pattern, text in CASES:
    start = time.process_time()
    re.sub(pattern, "", text, flags=FLAGS)
    print(f"{time.process_time() - start:.3f} s  {text[:9]!r}")
```

On one machine it prints the following, for each quadratic pattern and then its linear form:

```text
3.571 s  '[title][t'
0.001 s  '[title][t'
0.489 s  '[title]  '
0.000 s  '[title]  '
```

## Unknown tag handling

The `unknown_tags` setting says what bbcodex does with a tag that the active profile doesn't define. Each operation reads it in its own way:

| Strategy | `convert()` | `validate()` | `fix()` |
|---|---|---|---|
| `passthrough` (default) | Keeps the tag as text that the reader sees, with its brackets, case and attributes. The brackets are escaped, so the Markdown source differs from the input | Ignores the tag | Keeps the tag as written, and adds no closing tag to it |
| `strip` | Removes the tag and keeps its content | Pairs the tag like a known one, so an unknown tag left open is reported as unclosed | Pairs the tag like a known one, and closes it where it was left open |
| `error` | Raises `UnknownTagError`, with the tag name and position | Reports each unknown tag as `Unknown tag`, and pairs it like a known one | The same as `strip` |

With `passthrough`, the reader of the Markdown sees the tags as they are in the input:

```python
from bbcodex import BBCode

print(BBCode().convert("use [brackets] carefully, [Foo=Bar]x"))
```

```markdown
use \[brackets\] carefully, \[Foo=Bar\]x
```
