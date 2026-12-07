"""Run the command-line examples of the documentation and compare their output.

A ``bash`` block marked ``{ .cli }`` holds commands that the site and the
README show. The block right after it, in ``text``, ``markdown`` or ``ansi``,
holds what the commands print, and the script overwrites it. To show a sample
that is not that output, put a paragraph or a block of another kind between
the two. Another block can hold a file that the commands
need: ``{ .cli data-path="profiles/myforum.toml" }`` writes the block to that
path, and a path that starts with ``~/`` is under the home directory of the
run. Add ``data-temporary="true"`` to keep the file for the next command only.
A page runs top to bottom in one directory, so a later command sees the
files of an earlier one. A command block may also carry ``data-columns="N"``
to run in a terminal of ``N`` columns instead of 80. A wide terminal keeps a
long path of the run, such as a temporary directory, from changing where
a line wraps.

The commands run in a pseudo-terminal, as a reader's terminal would run
them, so ``bbcodex`` writes its colors and prints standard output and
standard error in the order that a terminal shows. A ``text`` or ``markdown``
block holds the output without color, and an ``ansi`` block holds it with
the escape codes. A ``text`` block can also name a file for a colored copy,
with a path from the repository root: ``{ data-ansi="docs/readme/fix.ansi" }``.
The script writes the output with its escape codes to that file, and the site
shows the file in place of the block. ``README.md`` uses this, because GitHub
and PyPI would show the escape codes as text.

Without arguments, the script rewrites the output blocks that no longer match.
With ``--check``, it changes nothing and exits with 1 when a block differs.
"""

from __future__ import annotations

import argparse
import difflib
import fcntl
import os
import pty
import re
import select
import struct
import subprocess
import sys
import tempfile
import termios
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from scripts.ansi_hook import COPY_ATTRIBUTE, strip_ansi

if TYPE_CHECKING:
    from collections.abc import Sequence

ROOT = Path(__file__).resolve().parent.parent
CLI_CLASS = "cli"
OUTPUT_LANGUAGES = frozenset({"text", "markdown", "ansi"})
SHELL_LANGUAGES = frozenset({"bash", "sh"})
DEFAULT_COLUMNS = 80
TERMINAL_ROWS = 24
TIMEOUT_SECONDS = 60
HOME_NAME = "home"
WORK_NAME = "work"
READ_SIZE = 65536
DOCUMENTED_HOME = "/home/alice"
ESCAPE = "\x1b"
ESCAPE_SYMBOL = "\N{SYMBOL FOR ESCAPE}"
OPENING_FENCE = re.compile(r"^(?P<indent>[ ]*)(?P<fence>`{3,}|~{3,})(?P<info>.*)$")
CLASS_ATTRIBUTE = re.compile(r"\.([\w-]+)")
VALUE_ATTRIBUTE = re.compile(r'([\w-]+)="([^"]*)"')
TRAILING_SPACES = re.compile(r"[ ]+((?:\x1b\[[0-9;]*m)*)$")
EMPTY_STYLE = re.compile(r"\x1b\[[1-9][0-9;]*m\x1b\[0m")


@dataclass(frozen=True, slots=True)
class Block:
    """A fenced code block of a Markdown page.

    :param start: Index of the opening fence line.
    :param end: Index of the closing fence line.
    :param indent: The spaces that start every fence and body line.
    :param language: The word after the fence, such as ``bash``.
    :param classes: The ``.class`` names of the attribute list.
    :param attributes: The ``key="value"`` pairs of the attribute list.
    :param body: The lines between the fences, without the indent.
    """

    start: int
    end: int
    indent: str
    language: str
    classes: frozenset[str]
    attributes: dict[str, str]
    body: list[str]


@dataclass(frozen=True, slots=True)
class Mismatch:
    """An output block that differs from what its commands print.

    :param page: The path of the page, or of the colored copy, relative to
        the repository.
    :param line: The line number of the opening fence of the output block, or
        1 for a colored copy.
    :param command: The text of the command block.
    :param diff: A unified diff from the documented output to the actual one.
    """

    page: str
    line: int
    command: str
    diff: str


@dataclass(frozen=True, slots=True)
class Result:
    """The output of one documented command.

    :param command: The command block.
    :param output: The block that holds its output, when the page has one.
    :param text: What the commands printed, as a terminal shows it.
    """

    command: Block
    output: Block | None
    text: str


def parse_blocks(lines: Sequence[str]) -> list[Block]:
    """Find the fenced code blocks of a page.

    :param lines: The lines of the page.
    :returns: The blocks in page order. A fence that never closes is ignored.
    """
    blocks: list[Block] = []
    index = 0
    while index < len(lines):
        opening = OPENING_FENCE.match(lines[index])
        end = _closing_index(lines, index, opening) if opening else None
        if opening is None or end is None:
            index += 1
            continue
        indent = opening.group("indent")
        language, _, attributes = opening.group("info").partition("{")
        blocks.append(
            Block(
                start=index,
                end=end,
                indent=indent,
                language=language.strip().lower(),
                classes=frozenset(
                    CLASS_ATTRIBUTE.findall(VALUE_ATTRIBUTE.sub("", attributes))
                ),
                attributes=dict(VALUE_ATTRIBUTE.findall(attributes)),
                body=[line.removeprefix(indent) for line in lines[index + 1 : end]],
            )
        )
        index = end + 1
    return blocks


def _closing_index(
    lines: Sequence[str], start: int, opening: re.Match[str]
) -> int | None:
    """Return the index of the line that closes a fence, or ``None``."""
    fence = opening.group("fence")
    for index in range(start + 1, len(lines)):
        if lines[index].strip() == fence:
            return index
    return None


def output_after(
    blocks: Sequence[Block], index: int, lines: Sequence[str]
) -> Block | None:
    """Return the output block that follows a command block.

    :param blocks: Every block of the page.
    :param index: The position of the command block in ``blocks``.
    :param lines: The lines of the page.
    :returns: The next block when it holds output and only blank lines come
        between, else ``None``.
    """
    if index + 1 >= len(blocks):
        return None
    following = blocks[index + 1]
    between = lines[blocks[index].end + 1 : following.start]
    if (
        following.language in OUTPUT_LANGUAGES
        and CLI_CLASS not in following.classes
        and not any(line.strip() for line in between)
    ):
        return following
    return None


def clean(text: str) -> str:
    """Make terminal output fit a Markdown file.

    :param text: Output as a pseudo-terminal returns it.
    :returns: The text with Unix line ends, no space at the end of a line and no
        blank line at either end.
    """
    lines = text.replace("\r\n", "\n").split("\n")
    return "\n".join(_trim(line) for line in lines).strip("\n")


def _trim(line: str) -> str:
    """Remove the spaces at the end of a line, and the styles they leave empty."""
    trimmed = EMPTY_STYLE.sub("", TRAILING_SPACES.sub(r"\1", line))
    return trimmed if trimmed == line else _trim(trimmed)


def run_script(script: str, sandbox: Path, columns: int) -> str:
    """Run a shell script in a pseudo-terminal and return what it printed.

    :param script: The text of a ``bash`` block.
    :param sandbox: The directory of the run. The script runs in its ``work``
        directory, with its ``home`` directory as ``HOME``.
    :param columns: The width of the terminal.
    :returns: Standard output and standard error, in the order printed.
    :raises FileNotFoundError: When the Python that runs this script has no
        ``bbcodex`` command next to it, so that a copy elsewhere can't run.
    :raises subprocess.TimeoutExpired: When the script prints nothing for too
        long.
    """
    bin_directory = Path(sys.executable).parent
    if not (bin_directory / "bbcodex").is_file():
        msg = f"{bin_directory} has no bbcodex command; install the cli extra"
        raise FileNotFoundError(msg)
    environment = {
        "PATH": os.pathsep.join([str(bin_directory), "/usr/bin", "/bin"]),
        "HOME": str(sandbox / HOME_NAME),
        "TERM": "xterm-256color",
        "COLUMNS": str(columns),
        "LANG": "C.UTF-8",
    }
    primary, secondary = pty.openpty()
    fcntl.ioctl(
        secondary, termios.TIOCSWINSZ, struct.pack("HHHH", TERMINAL_ROWS, columns, 0, 0)
    )
    (sandbox / "example.sh").write_text(script + "\n", encoding="utf-8")
    chunks: list[bytes] = []
    try:
        with subprocess.Popen(
            ["/bin/bash", "../example.sh"],
            cwd=sandbox / WORK_NAME,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=secondary,
            stderr=secondary,
        ) as process:
            os.close(secondary)
            while True:
                if not select.select([primary], [], [], TIMEOUT_SECONDS)[0]:
                    process.kill()
                    raise subprocess.TimeoutExpired(script, TIMEOUT_SECONDS)
                try:
                    chunk = os.read(primary, READ_SIZE)
                except OSError:
                    chunk = b""
                if not chunk:
                    break
                chunks.append(chunk)
    finally:
        os.close(primary)
    return b"".join(chunks).decode("utf-8")


def run_page(lines: Sequence[str]) -> list[Result]:
    """Run the documented commands of a page, top to bottom.

    :param lines: The lines of the page.
    :returns: One result for each command block.
    """
    blocks = parse_blocks(lines)
    results: list[Result] = []
    temporary_files: list[tuple[Path, str | None]] = []
    with tempfile.TemporaryDirectory() as temporary:
        sandbox = Path(temporary)
        home = sandbox / HOME_NAME
        home.mkdir()
        (sandbox / WORK_NAME).mkdir()
        for index, block in enumerate(blocks):
            if CLI_CLASS not in block.classes:
                continue
            if "data-path" in block.attributes:
                target = _target(block, sandbox)
                if "data-temporary" in block.attributes:
                    temporary_files.append((target, _read_if_exists(target)))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("\n".join(block.body) + "\n", encoding="utf-8")
            elif block.language in SHELL_LANGUAGES:
                columns = int(block.attributes.get("data-columns", DEFAULT_COLUMNS))
                printed = run_script("\n".join(block.body), sandbox, columns)
                text = clean(printed).replace(str(home), DOCUMENTED_HOME)
                results.append(Result(block, output_after(blocks, index, lines), text))
                for target, previous in temporary_files:
                    _restore(target, previous)
                temporary_files.clear()
    return results


def _target(block: Block, sandbox: Path) -> Path:
    """Return where a file block goes: under the home directory for ``~/``."""
    path = block.attributes["data-path"]
    if path.startswith("~/"):
        return sandbox / HOME_NAME / path.removeprefix("~/")
    return sandbox / WORK_NAME / path


def _read_if_exists(target: Path) -> str | None:
    """Return the text of a file, or ``None`` when it doesn't exist."""
    return target.read_text(encoding="utf-8") if target.exists() else None


def _restore(target: Path, previous: str | None) -> None:
    """Put a file back as it was before a temporary block wrote it."""
    if previous is None:
        target.unlink()
    else:
        target.write_text(previous, encoding="utf-8")


def expected_body(result: Result) -> list[str]:
    """Return the lines that a result's output block should hold.

    :param result: A command with an output block.
    :returns: The printed text with its color codes kept for an ``ansi``
        block and removed for any other block.
    :raises ValueError: When the command has no output block.
    """
    if result.output is None:
        msg = "The command has no output block"
        raise ValueError(msg)
    text = result.text if result.output.language == "ansi" else strip_ansi(result.text)
    return text.split("\n")


def _diff(documented: list[str], printed: list[str]) -> str:
    """Return a unified diff of two outputs, with the escape character visible."""
    return "\n".join(
        difflib.unified_diff(documented, printed, "documented", "printed", lineterm="")
    ).replace(ESCAPE, ESCAPE_SYMBOL)


def _read_lines(path: Path) -> list[str]:
    """Return the lines of a file, or no lines when it doesn't exist."""
    if not path.exists():
        return []
    return path.read_text(encoding="utf-8").removesuffix("\n").split("\n")


def examine(page: str, text: str) -> tuple[list[Mismatch], str, dict[Path, list[str]]]:
    """Run the commands of a page once and compare their output with its blocks.

    :param page: The path of the page, for the report.
    :param text: The Markdown source of the page.
    :returns: One mismatch for each output block or colored copy that differs,
        the source with every output block up to date, and the lines of each
        colored copy by its path.
    """
    lines = text.split("\n")
    mismatches: list[Mismatch] = []
    copies: dict[Path, list[str]] = {}
    for result in reversed(run_page(lines)):
        if result.output is None:
            continue
        command = "\n".join(result.command.body)
        if COPY_ATTRIBUTE in result.output.attributes:
            name = result.output.attributes[COPY_ATTRIBUTE]
            colored = result.text.split("\n")
            stored = _read_lines(ROOT / name)
            if stored != colored:
                mismatches.append(Mismatch(name, 1, command, _diff(stored, colored)))
                copies[ROOT / name] = colored
        actual = expected_body(result)
        if result.output.body != actual:
            diff = _diff(result.output.body, actual)
            mismatches.append(Mismatch(page, result.output.start + 1, command, diff))
        indent = result.output.indent
        body = [indent + line if line else "" for line in actual]
        lines[result.output.start + 1 : result.output.end] = body
    return mismatches[::-1], "\n".join(lines), copies


def find_mismatches(page: str, text: str) -> list[Mismatch]:
    """Compare the output blocks of a page with what its commands print.

    :param page: The path of the page, for the report.
    :param text: The Markdown source of the page.
    :returns: One mismatch for each output block or colored copy that differs.
    """
    return examine(page, text)[0]


def rewrite(text: str) -> str:
    """Replace each output block of a page with what its commands print.

    :param text: The Markdown source of the page.
    :returns: The source with every output block up to date.
    """
    return examine("", text)[1]


def pages(root: Path) -> list[Path]:
    """List the Markdown files that can hold command-line examples.

    :param root: The repository root.
    :returns: The pages that have at least one ``.cli`` block, sorted.
    """
    candidates = [root / "README.md", *sorted((root / "docs").rglob("*.md"))]
    marker = "{ ." + CLI_CLASS
    return [page for page in candidates if marker in page.read_text(encoding="utf-8")]


def main(argv: Sequence[str] | None = None) -> int:
    """Refresh the output blocks of the documentation, or check them.

    :param argv: The command-line arguments. ``None`` reads ``sys.argv``.
    :returns: ``1`` when ``--check`` finds a difference, else ``0``.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--check", action="store_true", help="report differences and change nothing"
    )
    arguments = parser.parse_args(argv)
    status = 0
    for page in pages(ROOT):
        name = str(page.relative_to(ROOT))
        text = page.read_text(encoding="utf-8")
        mismatches, updated, copies = examine(name, text)
        if not mismatches:
            continue
        if arguments.check:
            status = 1
            for mismatch in mismatches:
                print(
                    f"{mismatch.page}:{mismatch.line}\n{mismatch.command}\n{mismatch.diff}\n"
                )
            continue
        if updated != text:
            page.write_text(updated, encoding="utf-8")
            print(f"Updated {name}")
        for path, colored in reversed(copies.items()):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(colored) + "\n", encoding="utf-8")
            print(f"Updated {path.relative_to(ROOT).as_posix()}")
    return status


if __name__ == "__main__":
    sys.exit(main())
