# Changelog

All notable changes to bbcodex are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.3.0] - 2026-12-10

### Added

- Add a `steam` profile ([#21](https://github.com/yyyyyyyan/bbcodex/pull/21))
- Add a `godot` profile for RichTextLabel ([#30](https://github.com/yyyyyyyan/bbcodex/pull/30))
- Add a `godot_classref` profile for the Godot class reference ([#33](https://github.com/yyyyyyyan/bbcodex/pull/33))
- Breaking: Add a heading role, and a `variant` field that picks a role's variant ([#19](https://github.com/yyyyyyyan/bbcodex/pull/19)). `gazelle`'s `headline_1` to `headline_4` and `xenforo`'s `heading_1` to `heading_3` regex tags are gone: `[headline]` and `[heading]` are each one tag. A profile that excludes one of the old names now excludes nothing, with no error; exclude `headline` or `heading` instead.
- Breaking: Let a tag take its attribute as its text, with `attr_as_text` ([#23](https://github.com/yyyyyyyan/bbcodex/pull/23)). `gazelle`'s `img_attr` regex tag is gone, and its `[img]` sets `attr_as_text`. A profile built on `gazelle` that excludes `img_attr` now keeps `[img=URL]` as an image. One that defines its own `[tags.img]` needs `attr_as_text`, or `[img=URL]` opens a tag that takes the rest of the post.
- Breaking: Read delimited tags in the parser ([#26](https://github.com/yyyyyyyan/bbcodex/pull/26))
- Breaking: Read the text of a tag with `text_pattern` ([#27](https://github.com/yyyyyyyan/bbcodex/pull/27))
- Read a tag's text from a value after a space, with `attr_after_space` ([#31](https://github.com/yyyyyyyan/bbcodex/pull/31))
- Read a tag written as a name alone in brackets, with `name_as_text` ([#32](https://github.com/yyyyyyyan/bbcodex/pull/32))
- Read the lines of a list as its items, with `line_items` ([#34](https://github.com/yyyyyyyan/bbcodex/pull/34))
- Read words that a tag ignores after its name, with `attr_words` ([#35](https://github.com/yyyyyyyan/bbcodex/pull/35))

### Fixed

- Escape a `#` that ends a heading's text, which Markdown drops ([#20](https://github.com/yyyyyyyan/bbcodex/pull/20))
- Match a variant whatever the quotes and the case of the attribute ([#25](https://github.com/yyyyyyyan/bbcodex/pull/25)). `[list="1"]` is now a numbered list under every profile.
- Breaking: Read a tag whose name holds an underscore, and reject a tag name that can't be written in brackets ([#29](https://github.com/yyyyyyyan/bbcodex/pull/29)). A profile, `extra_tags` or `with_tags` with a tag key such as `B` or `font-size` now raises `ValueError`. Before, it loaded and never matched.
- Read content as code in a template that is one code span ([#36](https://github.com/yyyyyyyan/bbcodex/pull/36))
- Read backticks closed on their own line as a code span, not a fence ([#37](https://github.com/yyyyyyyan/bbcodex/pull/37))
- End a raw tag left open in a heading at the heading's closing string ([#39](https://github.com/yyyyyyyan/bbcodex/pull/39))

### Documentation

- Give the site the brackets look ([#22](https://github.com/yyyyyyyan/bbcodex/pull/22))
- Link the playground from the intro and getting started ([#18](https://github.com/yyyyyyyan/bbcodex/pull/18))
- Say that no built-in profile but `steam` runs a pattern ([#28](https://github.com/yyyyyyyan/bbcodex/pull/28))

## [0.2.0] - 2026-12-09

### Added

- Read posts as phpBB 3.0 and 3.1 store them ([#10](https://github.com/yyyyyyyan/bbcodex/pull/10))
- Read posts as phpBB 3.2 and later store them ([#14](https://github.com/yyyyyyyan/bbcodex/pull/14))
- Add `Profile` and `Preset` enums for the built-in names ([#11](https://github.com/yyyyyyyan/bbcodex/pull/11))
- Build presets in Python with `PresetDef` ([#13](https://github.com/yyyyyyyan/bbcodex/pull/13))
- Build profiles in Python with `ProfileDef` ([#15](https://github.com/yyyyyyyan/bbcodex/pull/15))

### Fixed

- Keep named attributes when `fix` rewrites a tag ([#12](https://github.com/yyyyyyyan/bbcodex/pull/12))
- Breaking: Reject a tag definition that a profile file rejects, in `extra_tags` and `with_tags` ([#16](https://github.com/yyyyyyyan/bbcodex/pull/16))

## [0.1.0] - 2026-12-08

First release.

- Convert BBCode to Markdown with a parser that recovers from unclosed and misnested tags.
- Seven built-in profiles: `common`, `bbcode_org`, `phpbb`, `vbulletin`, `xenforo`, `unit3d` and `gazelle`. Custom profiles load from TOML.
- Five Markdown presets: `commonmark`, `gfm`, `github`, `obsidian` and `reddit`.
- `validate` and `fix` report and repair structural BBCode issues.
- A `bbcodex` command-line tool with `convert`, `validate`, `fix` and `profiles`, installed with the `cli` extra.
- Inline types, with a `py.typed` marker.
