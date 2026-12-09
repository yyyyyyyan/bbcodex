# Changelog

All notable changes to bbcodex are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
