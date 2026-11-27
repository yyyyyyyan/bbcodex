# Writing standard

This page sets the rules for every text in bbcodex: the documentation, `README.md`, docstrings, CLI help and error messages. The rules apply to all contributors.

## Readers

Decide which reader a page is for before you write it.

| Reader | Knows | Wants to |
|---|---|---|
| Library user | Python. Not the BBCode of any one platform. | Convert BBCode inside a program. |
| CLI user | A shell. Perhaps no Python. | Convert, validate or fix files. |
| Profile author | The BBCode of one platform. Some TOML, perhaps regular expressions. | Describe that platform's tags in a profile. |
| Contributor | Python and Git. Not this codebase. | Change bbcodex and get the change merged. |

Many readers use English as a second language.

## Rules

When this page is silent, follow the [Google developer documentation style guide](https://developers.google.com/style).

1. Give each page one job. A page under `docs/` is an entry point, this standard, or one of the four types in the next section, and it doesn't mix them.
2. Run it before you write it. Run every example exactly as the page gives it, and show what it prints.
3. Describe the released version. Leave out plans, and words that date the page, such as "currently" and "new".
4. Start with the fact. The first sentence of a page or a section says what the thing is or does. Don't announce what you are about to say, and don't summarize what you said.
5. State facts and leave out praise. Words such as "simple", "powerful" and "robust" tell the reader nothing. Give a number, an example or a link.
6. Write plain sentences. Aim for 20 words or fewer, and split a sentence that runs over 25. Use the present tense and the active voice.
7. Address the reader as "you". Write "bbcodex", never "we". Don't use exclamation marks, humor or idioms.
8. Don't set a clause off with a dash. Use a comma, a colon, parentheses or a second sentence.
9. Say what a thing is. Don't define it by what it isn't ("not only a parser, but"). Don't list three things where the facts give you two or four.
10. Use one term for one thing, from the terms table. Define a term where a page first uses it.
11. State each fact on one page. Link to that page from the others.
12. Add structure only where it helps the reader find something. A heading needs more than one paragraph or block under it. A list holds steps or parallel items. Anything with two attributes is a table.
13. Don't use bold for emphasis or as a label. A bullet that needs a label is a table row.
14. Format the same way everywhere. Use sentence case for headings and US English spelling. Put code, commands, tags and paths in backticks. Write one paragraph per line, with no hard wrap.

## Page types

| Type | The reader wants to | Rules |
|---|---|---|
| Tutorial | Learn by doing | One path, with no choices. Every step shows its output. It works on a clean machine after `pip install`. Link to explanations; don't include them. |
| How-to | Reach a goal | The title is an instruction: "Write a profile for your platform". Order: what you need, the steps, how to check the result. No background. |
| Reference | Look something up | It describes and does not instruct. Every entry has the same structure. Each table matches the code it describes. |
| Explanation | Understand why | Prose, with no steps. The title is a noun phrase. A decision record keeps its Context, Decision and Consequences sections. |

`README.md` and `CONTRIBUTING.md` are entry points, and so are their pages on the site, `docs/index.md` and `docs/contributing.md`. An entry point says what bbcodex is and where to go next. Write every link in `README.md` as a full URL, so that the page also works outside GitHub.

An entry point may hold one short list or table of parallel items that a reader looks up. The built-in profiles and the Markdown flavors that bbcodex writes are two such lists. An entry point gives the Markdown that bbcodex writes as much space as the BBCode that it reads.

## Terms

Use the word in the first column, and none of the words in the third.

| Use | Meaning | Not |
|---|---|---|
| bbcodex | The project. Lowercase, also at the start of a sentence. | BBCodex, Bbcodex |
| BBCode, Markdown | The two markup languages. | BBcode, bbcode, markdown |
| platform | A site, or the software it runs, whose BBCode a profile describes, such as phpBB or a Gazelle tracker. | forum, dialect |
| tag | One BBCode element, written with its brackets: `[b]`. | element, code |
| profile | A TOML file that lists the tags of one platform and what each becomes. | dialect file, config |
| role | A name for what a tag means, such as `bold` or `spoiler`. A profile maps a tag to a role, and a preset renders the role. | semantic, meaning |
| preset | A TOML file that sets how each role renders in one Markdown flavor, such as Reddit's. | flavor file, theme |
| layer | A profile or preset that another one builds on. | parent, base, mixin |
| tag definition | One `[tags.<name>]` table in a profile. | tag mapping, rule |
| role definition | One `[roles.<name>]` table in a preset. | role mapping |
| unknown tag | A tag that the active profile doesn't define. | unsupported tag, invalid tag |
| built-in | Shipped inside the package. | bundled, builtin, default |
| issue | One problem that `validate` reports. | error, warning |
| fix | What the `fix` command and `BBCode.fix()` do. | auto-fix, repair |
| configuration file | `config.toml`, which sets defaults for the CLI. | config file, settings |

## Phrases to leave out

Leave out these phrases, and others like them.

| Kind | Examples |
|---|---|
| Praise | easy, simple, powerful, seamless, robust, elegant, intuitive, comprehensive |
| Filler and hedges | it's worth noting, note that, in order to, and more, basically, actually, very, just |
| Stock verbs | leverage, utilize, delve, streamline, showcase, unlock, empower, allows you to |
| Signposts | in summary, in conclusion, let's dive in, here's the thing, under the hood |
| Latin | e.g., i.e., etc. |

## Text outside the docs

These rules apply to text that the code prints or publishes.

| Text | Rule |
|---|---|
| CLI help | One sentence that starts with a verb or names the value, and ends with a period. State the default. |
| Error message | Say what failed and quote the value. Add what the reader can do when one action fixes it. No "please", no apology. |
| Docstring | The first line is one sentence. For a function or method, it is in the imperative and says what the code does, not how. For a class or module, it may be a noun phrase: "Base exception for bbcodex errors." |

## Before you open a pull request

1. Run `make docs`. Run `make check` as well when you change code or docstrings.
2. Read the page as its reader. Confirm that the reader can act on it with nothing else.
3. Run every command on the page in a new virtual environment.
4. Delete each paragraph in turn. If the page loses no fact, leave the paragraph out.
5. Follow every link.
