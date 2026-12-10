# How a template renders

bbcodex fills the placeholders of a template-mode tag in two ways. `{content}` is Markdown already, and bbcodex escapes it according to where the template puts it. A `{text}` or attribute value is escaped for Markdown, unless the template names a filter that says where the value goes. The [profiles guide](profiles.md#template-mode) lists the placeholders, the filters and the template fields.

## Values

bbcodex doesn't work out where a value goes from the template around it. An unfiltered value in an HTML attribute, as in `<a title="{attr}">`, is escaped for Markdown, not for HTML. So choose the filter for the place:

- Use `{attr|html}` for HTML text and for a quoted text attribute, such as `title` or `alt`.
- Use `{attr|url}` for a URL destination, in a Markdown link or in an attribute such as `href`. bbcodex reads the scheme of a `url` value, and never of an `html` value.
- Keep untrusted values out of event-handler attributes such as `onclick`, out of CSS, and out of HTML that the template builds from them. No filter makes a value safe there: `html` escapes the quotes, but the browser runs the value of an `onclick` as code.

Inside a fenced code block in the template, an unfiltered value is inserted as written. An attribute is joined onto one line wherever a template uses it.

bbcodex does not sanitize HTML. When the input is untrusted, render the output with a sanitizing Markdown renderer.

## Content

The text in `{content}` is escaped according to where the template puts it:

- In a code span or a fenced code block, it is inserted as written.
- In an HTML block, it is escaped for HTML. A template paragraph that starts with a tag that opens a CommonMark HTML block, such as `<table>` or `<td>`, is an HTML block. This holds only for a tag at the start of a line whose content has no line break. Elsewhere the content is Markdown, and it is escaped as Markdown.
- In a `$$` block on a preset with `math`, it stays TeX. Spaces break up `$$`, `<` and `](`, and line breaks become spaces, which TeX ignores. A `\` at the end gets a space after it, so that it can't escape the closing `$$`.
- Anywhere else, it is escaped for Markdown, with the preset's [flavor syntax](presets.md#flavor-syntax).

## Unsafe links

When a link target starts with a `url` or `image` value that uses `javascript:`, `vbscript:` or `data:`, the tag renders without the link:

```python
from bbcodex import BBCode

print(BBCode().convert("[url=javascript:alert(1)]click me[/url]"))
```

```markdown
click me
```

An `image` value may be a PNG, JPEG, GIF or WebP `data:image/` URL, as the [filter table](profiles.md#template-mode) says. A target starts at the start of the template, or after `(`, `<`, `"`, `'`, `=` or whitespace, so `<a href="{attr|url}">` is checked too. Without the link, a template that shows `{content}` gives the content, and one that shows `{text}` gives the text, escaped. One that shows neither gives nothing.

An autolink, `<{text|url}>`, also renders without the link when its value has no scheme and is not an email address, because CommonMark would read such a value as an HTML tag or as text. This applies only where Markdown reads the brackets: not in a code block, a code span, or after a backslash.

A target with a fixed scheme before the value, such as `mailto:{text|url}`, is not checked, because the value can't change the scheme. The value is still percent-encoded:

```python
from bbcodex import BBCode, TagDef

mail = TagDef(template="[{content}](mailto:{text|url})")
bb = BBCode(extra_tags={"mail": mail})
print(bb.convert("[mail]javascript:alert(1)[/mail]"))
```

```markdown
[javascript:alert(1)](mailto:javascript:alert%281%29)
```

## Blocks

When a tag with a `content_prefix` follows text on its line and has no usable `template_inline`, it starts a paragraph of its own. A blank line goes before it and after it, so `text [quote]q[/quote] more` renders `text`, a quote, and `more`. When only a list or quote marker comes before it, the tag stays on that line, inside the item. Inside a list item, the quote and the text after it are indented to the item. The spaces and line breaks that start the text after the quote are dropped.

A tag whose template has no line break, such as bold, a link or a heading, cannot hold a block. A quote inside it stays on the line: `**text > q more**`. A tag whose template starts with a code fence, a rule (`---`), a heading marker (`#` to `######` and a space), or a `<table>` or `<details>` tag works the other way. That covers `[hr]`, `[pre]`, a `[code]` block, a heading, `[table]` and a spoiler with a title. After text on its line, such a tag starts a paragraph of its own, and the text that follows it starts another. So `[hr]text` is `---`, a blank line and `text`, not `---text`.

## Code fences and code spans

Some template lines hold only a code fence: three or more backticks or tildes, with an optional info string. Indentation, `>` or a list marker may come before the fence. bbcodex lengthens such a fence when the content holds a run of the same character that is as long as the fence, or longer. It does the same for an attribute that holds one, when the attribute sits on another line. The fence gets one more character than the longest run, so the content can't close the block early. An attribute on a fence line becomes the info string of that fence, with backticks removed for a backtick fence.

A code span around `{content}` gets a delimiter one backtick longer than any backtick run in the content. It is padded with a space on each side when the content starts or ends with a backtick, or has a space at both ends. A template that is one code span and nothing else may hold fixed text beside `{content}`, as `` `{content}()` `` does, and the content is code there too. The fixed text holds no backtick, brace or line break, so it holds no other placeholder either. One space just inside each delimiter, as in `` ` {content} ` ``, is padding, which Markdown drops unless the span holds nothing but spaces, so it stays one space. In any other template, `{content}` is code only in a span that holds it alone. A line that holds a fence and `{content}` is left as written.
