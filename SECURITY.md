# Security policy

bbcodex converts text that its caller may not trust. This policy says what bbcodex defends against, what it leaves to you, what counts as a security issue and how to report one. [Limits](https://github.com/yyyyyyyan/bbcodex/blob/main/docs/limits.md) has the details and the measurements.

## What bbcodex defends against

- A link or image that a template writes loses a `javascript:`, `vbscript:` or `data:` target, and its URL is percent-encoded.
- With escaping on, HTML and Markdown syntax in the input show as text. bbcodex does not sanitize the HTML that a preset writes.
- `convert` caps nesting at 100 levels and its output at the `max_output_ratio` limit.
- A profile, preset or layer name can't reach a file outside the profile directories, except through a symbolic link inside one.

## What you handle

- Treat profile files as trusted configuration, as you would treat code. Their regular expressions run with no time limit, and bbcodex follows symbolic links in their directories.
- Treat the BBCode input and the Markdown output as untrusted. Render the Markdown with a sanitizing renderer.
- Where users supply the input, cap its size and the conversion time. bbcodex sets no limit on its running time.

## What counts as a security issue

Report it when:

- a template writes a link target or image source that uses a `javascript:`, `vbscript:` or `data:` URL, other than a raster `data:image/` in an image, or a value ends a link target early and changes the text around it;
- with escaping on, the text of the input forms a link or an image other than a GFM autolink, or HTML that the preset did not write;
- an attribute value, with escaping on or off, becomes HTML in the output that the preset did not write;
- `convert` returns more than its output limit or holds more than four times it in Markdown while it renders;
- a built-in profile and preset add more than 11 characters per nesting level to a line, other than the copy of the text per level that `[email]` writes, or multiply the output other than by repeating an attribute on each line, as the `reddit` preset's `[spoiler=…]` does;
- a built-in pattern takes more than linear time in the length of the input;
- a name that the check accepts reaches a file outside the profile directories, other than through a link inside one, or bbcodex looks up a path that does not end in `.toml`.

## How to report

Report a vulnerability privately with the "Report a vulnerability" button on the [Security tab](https://github.com/yyyyyyyan/bbcodex/security/advisories/new) of the repository. Don't open a public issue for it. Send these details:

- The bbcodex version, from `bbcodex --version`, or from `python -c "import bbcodex; print(bbcodex.__version__)"` when only the library is installed.
- The profile and the preset.
- The input that shows the problem, and the output or the failure that it causes.

Only the latest release receives fixes.
