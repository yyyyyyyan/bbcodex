# Changelog

All notable changes to bbcodex are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

First release.

- Convert BBCode to Markdown with a parser that recovers from unclosed and misnested tags.
- Ten built-in profiles: `common`, `bbcode_org`, `phpbb`, `vbulletin`, `xenforo`, `unit3d`, `gazelle`, `ops`, `red` and `ggn`. Custom profiles load from TOML.
- Five Markdown presets: `commonmark`, `gfm`, `github`, `obsidian` and `reddit`.
- `validate` and `fix` report and repair structural BBCode issues.
- A `bbcodex` command-line tool with `convert`, `validate`, `fix` and `profiles`, installed with the `cli` extra.
- Inline types, with a `py.typed` marker.
