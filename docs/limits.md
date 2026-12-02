# Limits

bbcodex sets a limit on how deep tags nest and on how long the output of `convert` can grow, in the library and in the CLI. It sets no limit on time. This page describes both limits, the budgets that your application sets for itself, and what bbcodex rewrites in input that you can't trust. The [security policy](https://github.com/yyyyyyyan/bbcodex/blob/main/SECURITY.md) says what to report.

| Limit | Applies to | What the caller sees | Setting |
|---|---|---|---|
| [Nesting depth](#nesting-depth): 100 levels | `convert`, `validate`, `fix` | Tags past the cap are kept as text. `validate` reports the first one | None |
| [Output size](#output-size): `max_output_ratio` times the input, and at least 1,000,000 characters | `convert` | `OutputTooLargeError` | `max_output_ratio` of `BBCode`, 250 by default |
| [Running time](#running-time): none | `convert`, and the regex tags of a profile | A slow call | Your application caps the input's size and the time |

## Nesting depth

bbcodex parses tags nested up to 100 levels deep. The cap keeps deeply nested input from making bbcodex do unbounded work or write unbounded output.

- `convert` writes an opening tag that is nested deeper than that as text, and its closing tag too. `unknown_tags` does not apply to them.
- `validate` reports the first tag past the cap. It reports another one only after the nesting has dropped back below the cap.
- `fix` keeps the tags past the cap as written, and closes any of them that are left open.

## Output size

The output of `convert` may be as long as `max_output_ratio` times the input, or 1,000,000 characters, whichever is larger. Past that, `convert` raises `OutputTooLargeError`. With the default ratio of 250, a 10,000-character input may give up to 2,500,000 characters, and a 100-character input up to 1,000,000. So a low ratio still lets a short input give a million characters.

`convert` checks the limit while the tags render, before each tag builds its output, so input that would pass the limit fails early. While it renders, `convert` holds less than four times the limit in Markdown, plus text no longer than the input. The limit caps the size of the output, not the time that `convert` takes, so a service also needs the budgets in [Running time](#running-time).

The regular-expression passes of a profile run before rendering, and bbcodex checks the size of their result only when they finish. Before that, a `replace` string can make them build text up to its own length times the length of the input.

A template can't multiply the output at each level of nesting. It may use `{content}` only once, and `{text}` and every attribute value go on one line. A `distribute` template can't use `{text}`, and a line break in a `content_prefix` or a `distribute` template raises `ValueError`. So the built-in profiles and presets add at most 11 characters per nesting level to each line, plus one copy of the text per level for `[email]`.

Nested to the 100-level cap, around 20,000 short lines give output about 98 times the size of the input for quotes, 200 times for `[b]`, and 540 times for `[s]` in `commonmark` or `[u]` in `github`. The default limit refuses the 540 cases. The golden files stay below 3 times.

One built-in combination multiplies two parts of the input by each other. A `distribute` template with `{attr}` repeats the attribute on every line, as the `reddit` preset's `[spoiler=…]` does. A long attribute over many lines reaches the limit, and `convert` raises `OutputTooLargeError`.

## Running time

bbcodex sets no limit on the time that `convert` takes. Each nesting level copies its content again, so input whose output stays under the limit can still take seconds.

Measured with `phpbb`, in CPU time:

- 600 lines that each open `[b]` and never close it (3,000 characters) take about 1 second and give 224,499 characters.
- 100 nested `[quote]` tags around 32,768 short lines (67 KB) take about 3 seconds and give 6.6 million characters.

Where users supply the input, your application sets these budgets itself: it rejects input over a size that it chooses, and stops a conversion that runs too long, for example by running it in a worker process.

A profile can define a tag by a regular expression. bbcodex runs it with Python's `re` module on the whole input, with no time limit. The built-in patterns take time linear in the input: with the `gazelle` profile, 5,000 unclosed `[headline=1]` tags take about 0.06 seconds of CPU time and 20,000 take about 0.26 seconds. A pattern in a profile that you write can backtrack without limit. [Running time of regex tags](guide/profiles.md#running-time-of-regex-tags) says how to write one that stays linear.

## Link and image targets

A template percent-encodes the URL that it writes into a link target or an image source. So a space, a control character, `<`, `>`, `(`, `)`, `\`, `"` or `'` in the URL can't end the target: `[url=a)b]t[/url]` becomes `[t](a%29b)`.

When such a target starts with a `javascript:`, `vbscript:` or `data:` URL, the tag renders without the link, so `[url=javascript:alert(1)]x[/url]` becomes `x`. The check covers a Markdown link and an HTML attribute such as `href="{attr|url}"`. It decodes HTML entities, and it ignores case and every whitespace, control and format character, including the Unicode ones. An image source may use a PNG, JPEG, GIF or WebP `data:image/` URL.

A bare URL with no scheme renders as text, because `<…>` without one is an HTML tag: `[url]script[/url]` becomes `script`. Other schemes, such as `file:`, pass unchanged.

When a regex tag's `{1|url}` group, or a run of adjacent groups, holds an unsafe URL, bbcodex percent-encodes it into a relative path.

`convert` escapes link syntax in the text of the input, so `[y](javascript:alert(1))` typed as text shows as text. With `escape=False`, you state that the text is Markdown, and its links pass unchanged.

## HTML in the output

With escaping on, `convert` escapes HTML in the text of the input, so `<script>` shows as text. Text in an HTML block that a template writes, such as a table cell, is escaped for HTML. With `escape=False`, HTML in the text passes through unchanged.

On a flavor that renders math, the content of a `$$` block stays TeX. bbcodex puts a space after each `<` there, so that it opens no tag.

An attribute value is escaped for Markdown by default, so `[quote=<b>x</b>]` shows the tags as text. A template escapes it for HTML with `{attr|html}`, as in a spoiler's `<summary>`. That makes the value safe in HTML text and in a quoted text attribute such as `title`, but not in an event-handler attribute such as `onclick`, or in CSS. An unfiltered value inside an HTML tag in a template, as in `<a title="{attr}">`, is not escaped for HTML.

No check reads the scheme of an `{attr|html}` value, so a custom template that writes `<a href="{attr|html}">` can give a `javascript:` link. Use `{attr|url}` there. [How a template renders](guide/template-rendering.md#values) says which filter goes where.

Some presets write HTML tags, such as `<details>`, for roles that Markdown has no syntax for. bbcodex does not sanitize HTML, so render the output with a sanitizing renderer.

## Profile files

A profile name, a preset name and a layer name must be plain names. A name that is empty, starts with `.`, contains `/`, `\` or `:` or a control character, or is a Windows device name such as `nul`, raises `InvalidNameError`. bbcodex rejects each invalid name before it looks up that name's file, so `../common` and `/etc/hostname` can't reach a file outside the profile directories.

bbcodex reads the built-in profiles and presets and the directories that you pass. It follows a symbolic link inside one of those directories, so a link can lead to a file outside it, and the target of a link can have a suffix other than `.toml`. The suffix is checked on the lookup path, not on the target of a link. Trust the directories that you pass, and treat profile files as you treat code.

## Regex tags in `validate` and `fix`

`convert` rewrites the text that a regex-mode tag matches, such as Gazelle's `[headline=1]...[/headline]` or `[[Page]]`, into Markdown. So `validate` and `fix` hide that text:

- `validate` doesn't check it. A tag that opens inside such a stretch and closes outside it, or the reverse, is not paired. So `[headline=1][b]x[/headline][/b]` has an orphan closing tag, although `convert` renders `x` as bold.
- `fix` keeps it as written, and doesn't close or reopen its tags.

For a profile without regex tags, and below the nesting cap, `convert(text) == convert(fix(text))`. With regex tags, `fix` can leave a newline that `convert` would not keep. With `unknown_tags="strip"`, `fix` closes a tag that exists only as a regex pattern, which completes the pattern.

## Reserved characters

bbcodex uses two ranges of characters to mark text while it works:

- With `escape`, `convert` removes the Unicode noncharacters U+FDD0 to U+FDD5 from the input.
- `validate` and `fix` hide the text of each regex tag behind two characters from U+E000 up that the input doesn't use. Only a text with over a million distinct characters leaves fewer than two of them unused, and such a text raises `BBCodexError`.

## Final newline

`convert` keeps the final newline of the text, unless the newline is inside a raw tag that is never closed. There it is part of the tag's content.
