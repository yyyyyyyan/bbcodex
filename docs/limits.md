# Limits

`convert`, `validate` and `fix` stop at the bounds on this page. Each bound applies to the library and to the CLI.

## Nesting depth

bbcodex parses tags nested up to 100 levels deep, `MAX_NESTING_DEPTH` in `bbcodex.parser`. The cap bounds the work and the output that deep nesting can cause.

- `convert` writes an opening tag nested deeper, and the closing tag that matches it, as text. `unknown_tags` does not apply to them.
- `validate` reports the first tag past the cap, and again only after the nesting has dropped below it.
- `fix` keeps tags past the cap as written, and closes any of them left open.

## Output size

The limit on the output of `convert` is the larger of two numbers: `max_output_ratio` times the input's length, and `MIN_OUTPUT_LIMIT`, 1,000,000 characters. With the default ratio of 250, a 10,000-character input may give up to 2,500,000 characters. A 100-character input may give up to 1,000,000. It checks the limit while the tags render, before each tag builds its output, so input that would pass the limit fails early with `OutputTooLargeError`. [`SECURITY.md`](https://github.com/yyyyyyyan/bbcodex/blob/main/SECURITY.md) says what the limit does and doesn't bound.

## Regex tags in `validate` and `fix`

`convert` rewrites the text that a regex-mode tag matches, such as Gazelle's `[headline=1]...[/headline]` or `[[Page]]`, into Markdown. So `validate` and `fix` hide that text:

- `validate` doesn't check it. A tag that opens inside such a stretch and closes outside it, or the reverse, is not paired. So `[headline=1][b]x[/headline][/b]` has an orphan closing tag, although `convert` renders `x` as bold.
- `fix` keeps it as written, and doesn't close or reopen its tags.

For a profile without regex tags, and below the nesting cap, `convert(text) == convert(fix(text))`. With regex tags, `fix` can leave a newline that `convert` would not keep. With `unknown_tags="strip"`, `fix` closes a tag that exists only as a regex pattern, which completes the pattern.

## Reserved characters

bbcodex uses two ranges of characters to mark text while it works:

- With `escape`, `convert` removes the Unicode noncharacters U+FDD0 to U+FDD5 from the input.
- `validate` and `fix` hide the text of each regex tag behind two characters from U+E000 up that the input doesn't use. A text that leaves fewer than two of them unused holds over a million distinct characters, and raises `BBCodexError`.

## Final newline

`convert` keeps the final newline of the text, unless it is the content of a raw tag that is never closed. There it is part of the content.
