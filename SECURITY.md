# Security policy

bbcodex converts text that its caller may not trust. This policy lists what bbcodex defends against, what it leaves to the caller, and how to report a problem.

## What counts as a security issue

The table covers the five areas where input or a profile can do harm. The second column states what bbcodex does today, and the third what to report.

| Area | What bbcodex does | Report it when |
|---|---|---|
| Link and image targets | A template percent-encodes the URL that it writes into a link target or an image source. A space, a control character, `<`, `>`, `(`, `)`, `\`, `"` or `'` can't end it: `[url=a)b]t[/url]` becomes `[t](a%29b)`. When such a target starts with a `javascript:`, `vbscript:` or `data:` URL, the tag renders without the link, so `[url=javascript:alert(1)]x[/url]` becomes `x`. The check covers a Markdown link and an HTML attribute such as `href="{attr\|url}"`. The check decodes HTML entities, ignores case, and ignores every whitespace, control and format character, Unicode ones included. An image source may use a PNG, JPEG, GIF or WebP `data:image/` URL. A regex tag's `{1\|url}` group, or a run of adjacent groups, with an unsafe URL is percent-encoded into a relative path. Other schemes, such as `file:`, pass unchanged. Link syntax in the text of the input is not escaped yet, so `[y](javascript:alert(1))` typed as text still gives a `javascript:` link. This is a known issue that the maintainer is fixing. | A link target or image source that a template writes uses a `javascript:`, `vbscript:` or `data:` URL, other than a raster `data:image/` in an image. Or a value ends a link target early and changes the text around it. |
| Raw HTML | HTML in the text of the input passes through to the output unchanged, so `<script>` stays `<script>`. This is a known issue that the maintainer is fixing. An attribute value is escaped for Markdown by default, so `[quote=<b>x</b>]` shows the tags as text. A template escapes it for HTML with `{attr\|html}`, as in a spoiler's `<summary>`. Only `{attr\|html}` is safe inside HTML text or an HTML attribute that is not a URL. An unfiltered value inside an HTML tag in a template, as in `<a title="{attr}">`, is not escaped for HTML. No check reads the scheme of an `{attr\|html}` value, so a custom template that writes `<a href="{attr\|html}">` can give a `javascript:` link: use `{attr\|url}` there. Some presets write HTML tags, such as `<details>`, for roles that Markdown has no syntax for. bbcodex does not sanitize HTML. | HTML appears in the output that neither the input's text nor the preset wrote, for example from an attribute value. |
| Nesting and output size | The parser builds at most 100 levels of nested tags, and a deeper opening tag stays as text. `BBCode.convert` limits its output to `max_output_ratio` characters for each input character, 250 by default, and never to fewer than 1,000,000 characters. Each tag checks an upper bound of its output against the limit before it builds it, and `convert` raises `OutputTooLargeError` rather than return more than the limit. While it renders, `convert` holds less than four times the limit in Markdown, plus text no longer than the input. A profile's regular-expression passes run before rendering, and their result is checked when they finish, so a `replace` string can make them build up to its own length times the input first. Templates can't multiply the output at each level: a template may use `{content}` only once, `{text}` and the attribute of a `distribute` template are put on one line, and a line break in a `content_prefix` or a `distribute` template raises `ValueError`. So the built-in profiles and presets add at most 11 characters per nesting level to each line, plus one copy of the text per level for `[email]`. Measured at the 100-level cap around 20,000 short lines: about 100 times the input for quotes, 200 for `[b]`, and 540 for `[s]` in `commonmark` or `[u]` in `github`, which the default limit refuses. The golden files stay below 3 times. One built-in shape is a product of two parts of the input: a `distribute` template with `{attr}` repeats the attribute on every line, as in the `reddit` preset's `[spoiler=…]`, so a long attribute over many lines reaches the limit. This is a known issue. | `convert` returns more than the limit, holds more than four times the limit in Markdown while it renders, or runs without a limit. Or a built-in profile and preset add more than 11 characters per nesting level to a line, in a shape other than the known issue above. |
| Regular expressions in profiles | A profile can define a tag by a regular expression. bbcodex runs it with Python's `re` module on the whole input and sets no time limit. This is a known issue that the maintainer is fixing: some built-in list and headline patterns take quadratic time. With the `unit3d` profile, 5,000 unclosed `[list]` tags take about 1.5 seconds and 20,000 take about 26 seconds. | A built-in pattern backtracks exponentially, or a built-in pattern takes more than quadratic time on input of a size that a site accepts. |
| Profile loading | The library reads built-in profiles and presets and the directories that you pass. This is a known issue that the maintainer is fixing. bbcodex does not confine a profile name, a preset name or a layer name to those places. A name that contains `../` or an absolute path loads that `.toml` file from anywhere the process can read. | A file that does not end in `.toml` is read, or a name that the caller has checked still reaches a file outside those places. |

Treat profile files as trusted configuration, as you would treat code. Treat the BBCode input and the Markdown output as untrusted. Render the Markdown with a sanitizing renderer. Where users supply the input, cap its size and the conversion time.

## How to report

Private reporting opens before the first public release. The contact for it is:

```text
<security contact: to be added before the repository goes public>
```

Until the contact is there, tell the maintainer directly. Send these details:

- The bbcodex version, from `bbcodex --version`.
- The profile and the preset.
- The input that shows the problem, and the output or the failure that it causes.

Only the latest release receives fixes.
