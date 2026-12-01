# Security policy

bbcodex converts text that its caller may not trust. This policy lists what bbcodex defends against, what it leaves to the caller, and how to report a problem.

- A link or image that a template writes loses a `javascript:`, `vbscript:` or `data:` target, and its URL is percent-encoded.
- With escaping on, HTML and Markdown syntax in the input show as text. bbcodex does not sanitize the HTML that a preset writes.
- `convert` caps nesting at 100 levels and its output at the `max_output_ratio` limit. It sets no limit on its running time.
- Profiles are trusted configuration. Their regular expressions run with no time limit, and bbcodex follows links in their directories.
- Render the output with a sanitizing renderer, cap the input size and the conversion time, and report a vulnerability privately.

## What counts as a security issue

Five areas are where input or a profile can do harm. Each section says what bbcodex does today, then what to report.

### Link and image targets

A template percent-encodes the URL that it writes into a link target or an image source. A space, a control character, `<`, `>`, `(`, `)`, `\`, `"` or `'` can't end it: `[url=a)b]t[/url]` becomes `[t](a%29b)`.

When such a target starts with a `javascript:`, `vbscript:` or `data:` URL, the tag renders without the link, so `[url=javascript:alert(1)]x[/url]` becomes `x`. The check covers a Markdown link and an HTML attribute such as `href="{attr|url}"`. It decodes HTML entities, ignores case, and ignores every whitespace, control and format character, Unicode ones included. An image source may use a PNG, JPEG, GIF or WebP `data:image/` URL.

A bare URL with no scheme renders as text, because `<…>` without one is an HTML tag: `[url]script[/url]` becomes `script`. Other schemes, such as `file:`, pass unchanged.

A regex tag's `{1|url}` group, or a run of adjacent groups, with an unsafe URL is percent-encoded into a relative path.

`convert` escapes link syntax in the text of the input, so `[y](javascript:alert(1))` typed as text shows as text. With `escape=False`, the caller states that the text is Markdown, and its links pass unchanged.

Report it when a link target or image source that a template writes uses a `javascript:`, `vbscript:` or `data:` URL, other than a raster `data:image/` in an image. Report it too when a value ends a link target early and changes the text around it, or when, with escaping on, the text of the input forms a link or an image, other than a GFM autolink of a `www.`, `http(s)://` or email address.

### Raw HTML

`convert` escapes HTML in the text of the input, so `<script>` shows as text. Text in an HTML block that a template writes, such as a table cell, is escaped for HTML. With `escape=False`, HTML in the text passes through unchanged.

The content of a `$$` block on a flavor that renders math stays TeX, with a space after each `<` so that it opens no tag.

An attribute value is escaped for Markdown by default, so `[quote=<b>x</b>]` shows the tags as text. A template escapes it for HTML with `{attr|html}`, as in a spoiler's `<summary>`. Only `{attr|html}` is safe inside HTML text or an HTML attribute that is not a URL. An unfiltered value inside an HTML tag in a template, as in `<a title="{attr}">`, is not escaped for HTML.

No check reads the scheme of an `{attr|html}` value, so a custom template that writes `<a href="{attr|html}">` can give a `javascript:` link. Use `{attr|url}` there.

Some presets write HTML tags, such as `<details>`, for roles that Markdown has no syntax for. bbcodex does not sanitize HTML.

Report it when HTML appears in the output that the preset did not write, from an attribute value or, with escaping on, from the text of the input.

### Nesting and output size

The parser builds at most 100 levels of nested tags, and a deeper opening tag stays as text.

`BBCode.convert` limits its output to `max_output_ratio` characters for each input character, 250 by default, and never to fewer than 1,000,000 characters. Each tag checks an upper bound of its output against the limit before it builds it, and `convert` raises `OutputTooLargeError` rather than return more than the limit. While it renders, `convert` holds less than four times the limit in Markdown, plus text no longer than the input.

A profile's regular-expression passes run before rendering, and their result is checked when they finish, so a `replace` string can make them build up to its own length times the input first.

Templates can't multiply the output at each level. A template may use `{content}` only once, `{text}` and the attribute of a `distribute` template are put on one line, and a line break in a `content_prefix` or a `distribute` template raises `ValueError`. So the built-in profiles and presets add at most 11 characters per nesting level to each line, plus one copy of the text per level for `[email]`.

Measured at the 100-level cap around 20,000 short lines, the output is about 100 times the input for quotes, 200 for `[b]`, and 540 for `[s]` in `commonmark` or `[u]` in `github`, which the default limit refuses. The golden files stay below 3 times.

One built-in shape is a product of two parts of the input. A `distribute` template with `{attr}` repeats the attribute on every line, as in the `reddit` preset's `[spoiler=…]`, so a long attribute over many lines reaches the limit, and `convert` raises `OutputTooLargeError`.

The limit bounds the size of the output, not the time that `convert` takes. Each nesting level copies its content again, so input whose output stays under the limit can still take seconds.

Measured with `phpbb`, in CPU time: 600 lines that each open `[b]` and never close it (3,000 characters) take about 1 second and give 224,499 characters, below the limit of 1,000,000. 100 nested `[quote]` tags around 32,768 short lines (67 KB) take about 3 seconds and give 6.6 million characters. Cap the conversion time, as the section on the caller says.

Report it when `convert` returns more than the limit, holds more than four times the limit in Markdown while it renders, or runs without a limit. Report it too when a built-in profile and preset add more than 11 characters per nesting level to a line, in a shape other than the product above.

### Regular expressions in profiles

A profile can define a tag by a regular expression. bbcodex runs it with Python's `re` module on the whole input and sets no time limit.

The [profile guide](https://github.com/yyyyyyyan/bbcodex/blob/main/docs/guide/profiles.md#running-time-of-regex-tags) says how to write a pattern whose time is linear in the input.

The built-in patterns take time linear in the input. With the `gazelle` profile, 5,000 unclosed `[headline=1]` tags take about 0.06 seconds of CPU time and 20,000 take about 0.26 seconds. A pattern in a profile that you write can backtrack as badly as you make it, which is one reason to treat profiles as trusted.

Report it when a built-in pattern takes more than linear time in the length of the input.

### Profile loading

A profile name, a preset name and a layer name must be plain names. A name that is empty, starts with `.`, contains `/`, `\` or `:` or a control character, or is a Windows device name such as `nul`, raises `InvalidNameError`. bbcodex rejects each invalid name before it looks up that name's file. So `../common` and `/etc/hostname` can't reach a file outside the profile directories.

bbcodex reads the built-in profiles and presets and the directories that you pass. A symbolic link inside one of those directories is followed, so a link can lead to a file outside it, and the target of a link can have another suffix than `.toml`. Trust the directories that you pass.

Report it when a name that the check accepts reaches a file outside those directories other than through a link inside one, or when bbcodex looks up a path that does not end in `.toml`. The suffix is checked on the lookup path, not on the target of a link.

## What the caller handles

Treat profile files as trusted configuration, as you would treat code. Treat the BBCode input and the Markdown output as untrusted. Render the Markdown with a sanitizing renderer. Where users supply the input, cap its size and the conversion time.

## How to report

Report a vulnerability privately with the "Report a vulnerability" button on the [Security tab](https://github.com/yyyyyyyan/bbcodex/security/advisories/new) of the repository. Don't open a public issue for it. Send these details:

- The bbcodex version, from `bbcodex --version`, or from `python -c "import bbcodex; print(bbcodex.__version__)"` when only the library is installed.
- The profile and the preset.
- The input that shows the problem, and the output or the failure that it causes.

Only the latest release receives fixes.
