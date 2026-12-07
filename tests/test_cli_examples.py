"""Test the command-line examples of the documentation against the CLI."""

from __future__ import annotations

import subprocess
import sys
import tempfile
from typing import TYPE_CHECKING

import pytest

from scripts import cli_examples
from scripts.ansi_hook import strip_ansi
from scripts.cli_examples import (
    Block,
    clean,
    expected_body,
    find_mismatches,
    main,
    output_after,
    pages,
    parse_blocks,
    Result,
    rewrite,
    ROOT,
    run_page,
    run_script,
)

if TYPE_CHECKING:
    from pathlib import Path

ESC = "\x1b"
GREEN_TICK = f"{ESC}[32m✓ {ESC}[0m"


def page(*blocks: str) -> list[str]:
    """Join blocks of Markdown into the lines of a page, with a blank line between."""
    return "\n\n".join(blocks).split("\n")


def command(script: str, info: str = "bash { .cli }") -> str:
    """Return a command block."""
    return f"```{info}\n{script}\n```"


def output(text: str, language: str = "text") -> str:
    """Return an output block."""
    return f"```{language}\n{text}\n```"


class TestParseBlocks:
    """Find the fenced blocks of a page."""

    def test_reads_the_language_classes_and_attributes(self) -> None:
        """The info string gives the language, the classes and the key-value pairs."""
        lines = ['```toml { .cli .wide data-path="a/b.toml" }', "x = 1", "```"]
        (block,) = parse_blocks(lines)
        assert block == Block(
            start=0,
            end=2,
            indent="",
            language="toml",
            classes=frozenset({"cli", "wide"}),
            attributes={"data-path": "a/b.toml"},
            body=["x = 1"],
        )

    def test_removes_the_indent_of_a_block_in_a_tab(self) -> None:
        """A block in a content tab keeps its lines without the indent."""
        lines = ['=== "A"', "", "    ```bash", "    echo hi", "", "    ```"]
        (block,) = parse_blocks(lines)
        assert (block.indent, block.language, block.body) == (
            "    ",
            "bash",
            ["echo hi", ""],
        )

    def test_a_longer_fence_holds_a_shorter_one(self) -> None:
        """Only a fence of the same length closes a block."""
        lines = [
            "````markdown",
            "```bash",
            "echo hi",
            "```",
            "````",
            "",
            "~~~text",
            "x",
            "~~~",
        ]
        blocks = parse_blocks(lines)
        assert [(b.language, b.body) for b in blocks] == [
            ("markdown", ["```bash", "echo hi", "```"]),
            ("text", ["x"]),
        ]

    def test_ignores_a_fence_that_never_closes(self) -> None:
        """An opening fence with no closing fence starts no block."""
        assert parse_blocks(["```bash", "echo hi"]) == []


class TestOutputAfter:
    """Pair a command block with the block that holds its output."""

    @pytest.mark.parametrize("language", ["text", "markdown", "ansi"])
    def test_takes_the_next_output_block(self, language: str) -> None:
        """A text, markdown or ansi block right after the command is its output."""
        lines = page(command("echo hi"), output("hi", language))
        blocks = parse_blocks(lines)
        assert output_after(blocks, 0, lines) == blocks[1]

    @pytest.mark.parametrize(
        "lines",
        [
            pytest.param(page(command("echo hi")), id="last-block"),
            pytest.param(
                page(command("echo hi"), "Prose between.", output("hi")),
                id="prose-between",
            ),
            pytest.param(
                page(command("echo hi"), command("echo again")), id="another-command"
            ),
            pytest.param(
                page(command("echo hi"), output("x = 1", "toml")), id="not-an-output"
            ),
        ],
    )
    def test_takes_no_block_otherwise(self, lines: list[str]) -> None:
        """A command with nothing after it that qualifies has no output block."""
        assert output_after(parse_blocks(lines), 0, lines) is None


class TestClean:
    """Make the output of a terminal fit a Markdown file."""

    @pytest.mark.parametrize(
        ("printed", "expected"),
        [
            pytest.param("a\r\nb\r\n", "a\nb", id="line-ends"),
            pytest.param("a  \nb \t\n", "a\nb \t", id="spaces-only"),
            pytest.param("\n\n a\n\n", " a", id="blank-lines-at-the-ends"),
            pytest.param(
                f"{ESC}[1mA{ESC}[0m{ESC}[1m   {ESC}[0m",
                f"{ESC}[1mA{ESC}[0m",
                id="styled-spaces",
            ),
            pytest.param("a\n\nb", "a\n\nb", id="blank-line-inside"),
        ],
    )
    def test_cleans(self, printed: str, expected: str) -> None:
        """The text has Unix line ends and nothing at the end of a line."""
        assert clean(printed) == expected


class TestRunScript:
    """Run a script as a terminal would."""

    @staticmethod
    def sandbox(tmp_path: Path) -> Path:
        """Create the directories of a run."""
        (tmp_path / "home").mkdir()
        (tmp_path / "work").mkdir()
        return tmp_path

    def test_runs_in_the_work_directory_with_its_own_home(self, tmp_path: Path) -> None:
        """The script sees an empty work directory and a home of its own."""
        sandbox = self.sandbox(tmp_path)
        printed = run_script("pwd; echo $HOME; ls", sandbox, 80)
        assert printed.split("\r\n")[:2] == [
            str(sandbox / "work"),
            str(sandbox / "home"),
        ]
        assert "example" not in printed

    def test_keeps_the_order_of_the_two_streams(self, tmp_path: Path) -> None:
        """Standard output and standard error come out in the order printed."""
        printed = run_script(
            "echo one; echo two >&2; echo three", self.sandbox(tmp_path), 80
        )
        assert printed == "one\r\ntwo\r\nthree\r\n"

    def test_the_terminal_has_the_width_asked_for(self, tmp_path: Path) -> None:
        """The pseudo-terminal reports its size."""
        printed = run_script(
            "stty size <&2; echo $COLUMNS", self.sandbox(tmp_path), 100
        )
        assert printed == "24 100\r\n100\r\n"

    def test_the_cli_writes_color_to_a_terminal(self, tmp_path: Path) -> None:
        """The command that the examples run writes its colors to the terminal."""
        sandbox = self.sandbox(tmp_path)
        printed = run_script(
            "printf '[b]x\\n' > p.bbcode; bbcodex validate p.bbcode", sandbox, 80
        )
        assert f"{ESC}[31m" in printed

    def test_stops_a_script_that_prints_nothing_for_too_long(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A script that stays silent past the limit raises a timeout."""
        monkeypatch.setattr(cli_examples, "TIMEOUT_SECONDS", 0.2)
        with pytest.raises(subprocess.TimeoutExpired):
            run_script("sleep 3", self.sandbox(tmp_path), 80)

    def test_needs_the_bbcodex_command_of_its_own_python(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A Python with no ``bbcodex`` next to it can't run the examples."""
        (tmp_path / "bin").mkdir()
        monkeypatch.setattr(sys, "executable", str(tmp_path / "bin" / "python"))
        with pytest.raises(FileNotFoundError, match="no bbcodex command"):
            run_script("bbcodex --version", self.sandbox(tmp_path), 80)


class TestRunPage:
    """Run the commands of a page in order."""

    def test_a_later_block_sees_the_files_of_an_earlier_one(self) -> None:
        """Blocks of a page share one directory."""
        lines = page(
            command("echo hello > note.txt"),
            command("cat note.txt"),
            output("hello"),
        )
        results = run_page(lines)
        assert [r.text for r in results] == ["", "hello"]
        assert results[0].output is None
        assert results[1].output is not None

    def test_a_file_block_writes_a_file_before_the_commands(self) -> None:
        """A block with a path becomes a file, under the work directory."""
        lines = page(
            command("a = 1\n\nb = 2", 'toml { .cli data-path="sub/x.toml" }'),
            command("cat sub/x.toml"),
        )
        assert [r.text for r in run_page(lines)] == ["a = 1\n\nb = 2"]

    def test_a_path_under_home_goes_to_the_home_directory(self) -> None:
        """``~/`` in the path of a file block means the home of the run."""
        lines = page(
            command("x", 'toml { .cli data-path="~/.config/c.toml" }'),
            command("cat ~/.config/c.toml; cat $HOME/.config/c.toml"),
        )
        assert [r.text for r in run_page(lines)] == ["x\nx"]

    def test_the_home_directory_prints_as_the_documented_one(self) -> None:
        """The path of the home of the run reads ``/home/alice`` in the output."""
        (result,) = run_page(page(command("echo $HOME/.config")))
        assert result.text == "/home/alice/.config"

    def test_a_temporary_file_lasts_for_one_command(self) -> None:
        """The next command sees the file, and the one after sees what was there."""
        lines = page(
            command("kept", 'toml { .cli data-path="f.toml" }'),
            command("cat f.toml"),
            command("loaned", 'toml { .cli data-path="f.toml" data-temporary="true" }'),
            command("cat f.toml"),
            command("cat f.toml"),
            command("new", 'toml { .cli data-path="g.toml" data-temporary="true" }'),
            command("cat g.toml; ls -1"),
            command("ls -1"),
        )
        assert [r.text for r in run_page(lines)] == [
            "kept",
            "loaned",
            "kept",
            "new\nf.toml\ng.toml",
            "f.toml",
        ]

    def test_the_width_comes_from_the_block(self) -> None:
        """A command block can ask for a wider terminal."""
        lines = page(
            command("stty size <&2", 'bash { .cli data-columns="120" }'),
            command("stty size <&2"),
        )
        assert [r.text for r in run_page(lines)] == ["24 120", "24 80"]

    def test_skips_blocks_that_are_not_marked_or_not_shell(self) -> None:
        """Only a marked shell block runs, not an unmarked or non-shell one."""
        lines = page(
            command("echo no", "bash"),
            command("print(1)", "python { .cli }"),
            command("echo yes"),
        )
        assert [r.text for r in run_page(lines)] == ["yes"]


class TestRewrite:
    """Update the output blocks of a page."""

    def test_plain_blocks_drop_the_color_and_ansi_blocks_keep_it(self) -> None:
        """A text block holds the words, and an ansi block holds the codes."""
        text = "\n".join(
            page(
                command("printf '[b]x\\n' > p.bbcode; bbcodex validate p.bbcode"),
                output("old"),
                command("bbcodex validate p.bbcode"),
                output("old", "ansi"),
            )
        )
        lines = rewrite(text).split("\n")
        blocks = parse_blocks(lines)
        assert blocks[1].body == [
            "✗ p.bbcode:1  Unclosed tag [b]",
            "",
            "1 issue found",
        ]
        assert blocks[3].body[0].startswith(f"{ESC}[31m✗ ")

    def test_keeps_the_indent_of_a_block_in_a_tab(self) -> None:
        """Lines of a block in a tab keep the indent, and blank lines stay empty."""
        lines = [
            '=== "CLI"',
            "",
            "    ```bash { .cli }",
            "    printf 'a\\n\\nb\\n'",
            "    ```",
            "",
            "    ```text",
            "    old",
            "    ```",
        ]
        assert rewrite("\n".join(lines)).split("\n")[6:] == [
            "    ```text",
            "    a",
            "",
            "    b",
            "    ```",
        ]

    def test_leaves_a_command_without_output_alone(self) -> None:
        """A command that has no output block is run, and nothing is added."""
        text = "\n".join(page(command("echo hi")))
        assert rewrite(text) == text

    def test_expected_body_needs_an_output_block(self) -> None:
        """A result without an output block has no expected text."""
        block = Block(0, 2, "", "bash", frozenset({"cli"}), {}, ["echo hi"])
        with pytest.raises(ValueError, match="no output block"):
            expected_body(Result(block, None, "hi"))


class TestFindMismatches:
    """Report the output blocks that differ from the CLI."""

    def test_gives_the_page_the_line_the_command_and_a_diff(self) -> None:
        """A stale block is named with enough to find and fix it."""
        lines = [
            "# Title",
            "",
            "```bash { .cli }",
            "echo new",
            "```",
            "",
            "```text",
            "old",
            "```",
        ]
        (mismatch,) = find_mismatches("docs/x.md", "\n".join(lines))
        assert (mismatch.page, mismatch.line, mismatch.command) == (
            "docs/x.md",
            7,
            "echo new",
        )
        assert mismatch.diff == "--- documented\n+++ printed\n@@ -1 +1 @@\n-old\n+new"

    def test_shows_the_escape_character_in_the_diff(self) -> None:
        """A color code can be read in the diff of an ansi block."""
        text = "\n".join(
            page(command("printf '\\033[1mx\\033[0m\\n'"), output("x", "ansi"))
        )
        (mismatch,) = find_mismatches("p.md", text)
        assert "+\N{SYMBOL FOR ESCAPE}[1mx\N{SYMBOL FOR ESCAPE}[0m" in mismatch.diff

    def test_an_up_to_date_page_has_none(self) -> None:
        """A page whose blocks match reports nothing."""
        text = "\n".join(page(command("echo hi"), output("hi")))
        assert find_mismatches("p.md", text) == []


class TestPagesAndMain:
    """Find the pages, and refresh or check them from the command line."""

    @staticmethod
    def write_tree(root: Path, output_text: str) -> Path:
        """Write a README with an example and a docs page without one."""
        (root / "docs" / "sub").mkdir(parents=True)
        readme = root / "README.md"
        readme.write_text(
            "\n".join(page(command("echo hi"), output(output_text))) + "\n",
            encoding="utf-8",
        )
        (root / "docs" / "sub" / "plain.md").write_text(
            "No examples.\n", encoding="utf-8"
        )
        (root / "docs" / "run.md").write_text(
            "\n".join(page(command("echo yes"), output("yes"))) + "\n", encoding="utf-8"
        )
        return readme

    def test_pages_lists_only_the_pages_with_examples(self, tmp_path: Path) -> None:
        """A page without a marked block isn't run."""
        self.write_tree(tmp_path, "hi")
        assert pages(tmp_path) == [tmp_path / "README.md", tmp_path / "docs" / "run.md"]

    def test_check_reports_a_stale_block_and_changes_nothing(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """``--check`` exits with 1, names the block and leaves the file as it was."""
        readme = self.write_tree(tmp_path, "stale")
        before = readme.read_text(encoding="utf-8")
        monkeypatch.setattr(cli_examples, "ROOT", tmp_path)
        assert main(["--check"]) == 1
        assert readme.read_text(encoding="utf-8") == before
        printed = capsys.readouterr().out
        assert "README.md:5\necho hi\n--- documented" in printed
        assert "-stale\n+hi" in printed

    def test_without_arguments_it_rewrites_the_stale_pages(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A refresh updates the block, says which page, and a check then passes."""
        readme = self.write_tree(tmp_path, "stale")
        monkeypatch.setattr(cli_examples, "ROOT", tmp_path)
        assert main([]) == 0
        assert capsys.readouterr().out == "Updated README.md\n"
        assert "stale" not in readme.read_text(encoding="utf-8")
        assert main(["--check"]) == 0
        assert capsys.readouterr().out == ""

    @pytest.mark.parametrize("arguments", [["--check"], []])
    def test_runs_each_page_once(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        arguments: list[str],
    ) -> None:
        """Checking or refreshing a stale page runs its commands one time."""
        self.write_tree(tmp_path, "stale")
        monkeypatch.setattr(cli_examples, "ROOT", tmp_path)
        runs: list[int] = []
        original = cli_examples.run_page

        def counting(lines: list[str]) -> list[Result]:
            """Count the runs of a page."""
            runs.append(len(lines))
            return original(lines)

        monkeypatch.setattr(cli_examples, "run_page", counting)
        main(arguments)
        assert len(runs) == 2


class TestColoredCopy:
    """Keep the colored copy that a text block names next to its plain text."""

    COLORED = "printf '\\033[32mok\\033[0m\\n'"
    BLOCK = 'text { data-ansi="docs/readme/out.ansi" }'

    def write_readme(self, root: Path, plain: str) -> Path:
        """Write a README whose output block names a colored copy."""
        readme = root / "README.md"
        readme.write_text(
            "\n".join(page(command(self.COLORED), output(plain, self.BLOCK))) + "\n",
            encoding="utf-8",
        )
        return readme

    def test_a_refresh_writes_the_copy_with_color_and_the_block_without(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The copy gets the color, the page gets the plain text, and a check passes."""
        readme = self.write_readme(tmp_path, "stale")
        monkeypatch.setattr(cli_examples, "ROOT", tmp_path)
        assert main([]) == 0
        assert capsys.readouterr().out == (
            "Updated README.md\nUpdated docs/readme/out.ansi\n"
        )
        copy = tmp_path / "docs" / "readme" / "out.ansi"
        assert copy.read_text(encoding="utf-8") == f"{ESC}[32mok{ESC}[0m\n"
        assert parse_blocks(readme.read_text(encoding="utf-8").split("\n"))[1].body == [
            "ok"
        ]
        assert main(["--check"]) == 0

    def test_a_refresh_of_a_stale_copy_leaves_the_page_alone(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Only the copy is written when only the copy differs."""
        self.write_readme(tmp_path, "ok")
        monkeypatch.setattr(cli_examples, "ROOT", tmp_path)
        assert main([]) == 0
        assert capsys.readouterr().out == "Updated docs/readme/out.ansi\n"

    def test_check_names_a_stale_copy(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """``--check`` reports the copy's path and a diff, and writes nothing."""
        self.write_readme(tmp_path, "ok")
        (tmp_path / "docs" / "readme").mkdir(parents=True)
        copy = tmp_path / "docs" / "readme" / "out.ansi"
        copy.write_text("ok\n", encoding="utf-8")
        monkeypatch.setattr(cli_examples, "ROOT", tmp_path)
        assert main(["--check"]) == 1
        assert capsys.readouterr().out == (
            f"docs/readme/out.ansi:1\n{self.COLORED}\n"
            "--- documented\n+++ printed\n@@ -1 +1 @@\n"
            "-ok\n+\N{SYMBOL FOR ESCAPE}[32mok\N{SYMBOL FOR ESCAPE}[0m\n\n"
        )
        assert copy.read_text(encoding="utf-8") == "ok\n"


@pytest.mark.parametrize(
    "path", pages(ROOT), ids=lambda path: path.relative_to(ROOT).as_posix()
)
def test_output_with_color_shows_it_on_the_site(path: Path) -> None:
    """A block of output that the CLI colors is an ansi block or names a copy."""
    plain = [
        f"{path.relative_to(ROOT).as_posix()}:{result.output.start + 1}"
        for result in run_page(path.read_text(encoding="utf-8").split("\n"))
        if result.output is not None
        and result.output.language != "ansi"
        and "data-ansi" not in result.output.attributes
        and strip_ansi(result.text) != result.text
    ]
    assert plain == []


def test_the_path_of_the_run_does_not_change_the_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A long temporary directory leaves the wrapping of the output as it was."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / ("long-name-" * 6)))
    (tmp_path / ("long-name-" * 6)).mkdir()
    page = ROOT / "docs" / "guide" / "configuration.md"
    assert find_mismatches("configuration.md", page.read_text(encoding="utf-8")) == []


def test_the_root_is_the_repository() -> None:
    """The script finds the documentation from its own location."""
    assert (ROOT / "mkdocs.yml").is_file()


@pytest.mark.parametrize(
    "path", pages(ROOT), ids=lambda path: path.relative_to(ROOT).as_posix()
)
def test_documented_output_matches_the_cli(path: Path) -> None:
    """Every output block of a page holds what its command prints now.

    ``make docs-examples`` rewrites the blocks that this test reports.
    """
    name = path.relative_to(ROOT).as_posix()
    mismatches = find_mismatches(name, path.read_text(encoding="utf-8"))
    report = "\n\n".join(
        f"{m.page}:{m.line}\n$ {m.command}\n{m.diff}" for m in mismatches
    )
    assert not mismatches, f"\n{report}"
