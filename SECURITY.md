# Security policy

<!-- --8<-- [start:body] -->
bbcodex converts text that its caller may not trust. This policy says what bbcodex defends against, what it leaves to you, what counts as a security issue and how to report one. [Limits][limits] has the details and the measurements.

## What bbcodex defends against

- A link or image target that a template fills through the `url` or `image` filter loses a `javascript:`, `vbscript:` or `data:` URL, other than a PNG, JPEG, GIF or WebP `data:image/` URL in an image. Its URL is percent-encoded. Every built-in template fills its link and image targets this way. A built-in regex tag percent-encodes an unsafe URL into a relative path instead.
- With escaping on, HTML and Markdown syntax in the input show as text. bbcodex does not sanitize the HTML that a preset writes.
- A value that a template fills through the `html` filter is escaped for HTML text and for a quoted text attribute, such as `title`.
- `convert` caps nesting at 100 levels and its output at the `max_output_ratio` limit.
- A profile, preset or layer name can't reach a file outside the profile directories, except through a symbolic link inside one.

## What you handle

- Treat profile files as trusted configuration, as you would treat code. Their regular expressions run with no time limit, and bbcodex follows symbolic links in their directories.
- In a template that you write, choose the filter for each value, as [How a template renders][template-values] says. No filter makes a value safe in an event-handler attribute such as `onclick`, in CSS, or in HTML that the template builds from the value. A template that puts a value there, or uses the `raw` filter, inserts it on purpose, and that is not a vulnerability in bbcodex.
- Treat the BBCode input and the Markdown output as untrusted. Render the Markdown with a sanitizing renderer.
- Where users supply the input, cap its size and the conversion time. bbcodex sets no limit on its running time.

## What counts as a security issue

Report it when:

- a template writes a link target or image source through the `url` or `image` filter that uses a `javascript:`, `vbscript:` or `data:` URL, other than a raster `data:image/` in an image, or such a value ends a link target early and changes the text around it;
- with escaping on, the text of the input forms a link, an image, or HTML that the preset did not write. Links that the platform adds after it renders the Markdown don't count: GFM autolinks for URLs and email addresses, and GitHub's mentions and issue references;
- an attribute value, with escaping on or off, becomes HTML in the output that the preset did not write, through a built-in template or through the `html` filter;
- `convert` returns more than its output limit or holds more than four times it in Markdown while it renders;
- a built-in profile and preset add more than 11 characters per nesting level to a line, other than the copy of the text per level that `[email]` writes, or multiply the output other than by repeating an attribute on each line, as the `reddit` preset's `[spoiler=…]` does;
- a built-in pattern takes more than linear time: a regex tag in the length of the input, or an `attr_pattern`, `attr_as_text` or `text_pattern` in the length of the attribute or text that it reads;
- a name that the check accepts reaches a file outside the profile directories, other than through a link inside one, or bbcodex looks up a path that does not end in `.toml`.

## How to report

Report a vulnerability privately with the "Report a vulnerability" button on the [Security tab](https://github.com/yyyyyyyan/bbcodex/security/advisories/new) of the repository. Don't open a public issue for it. Send these details:

- The bbcodex version, from `bbcodex --version`, or from `python -c "import bbcodex; print(bbcodex.__version__)"` when only the library is installed.
- The profile and the preset.
- The input that shows the problem, and the output or the failure that it causes.

Only the latest release receives fixes.

<!-- --8<-- [end:body] -->

[limits]: https://bbcodex.md/limits/
[template-values]: https://bbcodex.md/guide/template-rendering/#values
