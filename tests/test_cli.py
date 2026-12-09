"""Test the bbcodex command-line interface."""

from __future__ import annotations

import importlib.metadata
import os
import re
import runpy
import sys
from typing import TYPE_CHECKING

import pytest
from typer.testing import CliRunner

import bbcodex.cli
from bbcodex.cli import _complete_preset, _complete_profile, app
from tests.conftest import ALL_PRESETS, ALL_PROFILES

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

runner = CliRunner()

_CONFIG_COMMANDS = [
    ["convert"],
    ["validate"],
    ["fix"],
    ["profiles", "list"],
    ["profiles", "show", "common"],
    ["profiles", "show", "gfm"],
]
_NO_ISSUES = "\u2713 No issues found\n"


def _layer_error(key: str) -> str:
    """Return the error for a layer that sets the profile-only ``key``."""
    return (
        f"\u2717 Error: Layer 'bad_layer' contains unsupported top-level keys: "
        f"'{key}'. Layers only support 'description', 'exclude_tags', "
        "'html_entities', 'layers', 'raw_ends_at_parent', 'reopen', "
        "'stored_form', 'tags'."
    )


@pytest.fixture(autouse=True)
def _isolated_user_config(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Point the CLI at an empty config directory instead of the real one."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path_factory.mktemp("xdg")))


def _write_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: str
) -> Path:
    """Write ``config.toml`` under a fresh config home and return its path."""
    config_dir = tmp_path / "config" / "bbcodex"
    config_dir.mkdir(parents=True)
    config = config_dir / "config.toml"
    config.write_text(content, encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    return config


_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _plain(output: str) -> str:
    """Drop the colour codes that Typer's Rich output has when CI forces a terminal."""
    return _ANSI_RE.sub("", output)


def _one_line(output: str) -> str:
    """Join the lines that Rich wrapped at the terminal width."""
    return " ".join(output.split())


def _row(output: str, name: str) -> list[str]:
    """Return the cells of the ``profiles show`` table row for ``name``."""
    return next(
        line.split() for line in output.splitlines() if line.startswith(f"{name} ")
    )


class TestVersion:
    """Test the ``--version`` option."""

    @pytest.mark.parametrize(
        "args",
        [["--version"], ["-V"], ["--version", "convert"]],
        ids=["alone", "short", "before-a-command"],
    )
    def test_prints_installed_version(self, args: list[str]) -> None:
        """Print ``bbcodex`` and the installed version, and run no subcommand."""
        result = runner.invoke(app, args, input="[b]x[/b]")
        assert (result.exit_code, result.output) == (
            0,
            f"bbcodex {importlib.metadata.version('bbcodex')}\n",
        )

    def test_missing_metadata_exits_1(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Report a one-line error when the package metadata is unavailable."""

        def missing(name: str) -> str:
            raise importlib.metadata.PackageNotFoundError(name)

        monkeypatch.setattr(importlib.metadata, "version", missing)
        result = runner.invoke(app, ["--version"])
        assert result.exit_code == 1
        assert isinstance(result.exception, SystemExit)
        assert result.output == (
            "\u2717 Error: bbcodex package metadata not found; reinstall bbcodex\n"
        )

    def test_library_version_matches_metadata(self) -> None:
        """Expose the installed version as ``bbcodex.__version__``."""
        assert bbcodex.__version__ == importlib.metadata.version("bbcodex")

    def test_library_unknown_attribute_raises(self) -> None:
        """Raise ``AttributeError`` for any other missing module attribute."""
        with pytest.raises(AttributeError, match="no attribute 'nope'"):
            bbcodex.__getattr__("nope")


class TestConvert:
    """Test the ``convert`` command."""

    @pytest.mark.parametrize(
        ("args", "text", "expected"),
        [
            pytest.param([], "[b]hello[/b]", "**hello**", id="defaults"),
            pytest.param(["--no-escape"], "*a*", "*a*", id="no-escape"),
            pytest.param(["--profile", "phpbb"], "[b]hi[/b]", "**hi**", id="profile"),
            pytest.param(["--preset", "reddit"], "[b]hi[/b]", "**hi**", id="preset"),
            pytest.param(
                ["--unknown-tags", "strip"],
                "[custom]text[/custom]",
                "text",
                id="unknown-tags",
            ),
            pytest.param(["--html-entities"], "It&#39;s", "It's", id="html-entities"),
            pytest.param(
                ["--profile", "gazelle", "--no-html-entities"],
                "It&#39;s",
                "It&amp;#39;s",
                id="no-html-entities",
            ),
            pytest.param(
                ["--profile", "phpbb", "--stored"],
                "[b:1abcd2ef]&quot;x&quot;[/b:1abcd2ef]",
                '**"x"**',
                id="stored",
            ),
            pytest.param(
                ["--profile", "phpbb", "--no-stored"],
                "[b:1abcd2ef]x[/b:1abcd2ef]",
                "\\[b:1abcd2ef\\]x\\[/b:1abcd2ef\\]",
                id="no-stored",
            ),
        ],
    )
    def test_stdin_to_stdout(self, args: list[str], text: str, expected: str) -> None:
        """Write only the Markdown to stdout, with no status line."""
        result = runner.invoke(app, ["convert", *args], input=text)
        assert (result.exit_code, result.output) == (0, expected)

    @pytest.mark.parametrize(
        ("config", "flags", "expected"),
        [
            pytest.param("escape = false\n", [], "*a*", id="config-off"),
            pytest.param("escape = false\n", ["--escape"], "\\*a\\*", id="flag-wins"),
            pytest.param("", [], "\\*a\\*", id="default-on"),
        ],
    )
    def test_escape_follows_flag_then_config(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        config: str,
        flags: list[str],
        expected: str,
    ) -> None:
        """Take ``escape`` from the flag, then ``config.toml``, then on."""
        _write_config(tmp_path, monkeypatch, config)
        result = runner.invoke(app, ["convert", *flags], input="*a*")
        assert (result.exit_code, result.output) == (0, expected)

    def test_escape_config_must_be_a_boolean(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Reject an ``escape`` setting that is not a boolean, naming the key."""
        _write_config(tmp_path, monkeypatch, 'escape = "no"\n')
        result = runner.invoke(app, ["convert"], input="*a*")
        assert result.exit_code == 1
        assert "'escape' must be a boolean, got str 'no'" in _one_line(result.output)

    def test_file_to_stdout(self, tmp_path: Path) -> None:
        """Convert BBCode from a file to stdout."""
        src = tmp_path / "input.txt"
        src.write_text("[i]world[/i]", encoding="utf-8")
        result = runner.invoke(app, ["convert", str(src)])
        assert (result.exit_code, result.output) == (0, "*world*")

    def test_output_flag(self, tmp_path: Path) -> None:
        """Write converted output to a file with ``--output``, and say where."""
        src = tmp_path / "input.txt"
        dst = tmp_path / "output.md"
        src.write_text("[b]test[/b]", encoding="utf-8")
        result = runner.invoke(app, ["convert", str(src), "-o", str(dst)])
        assert result.exit_code == 0
        assert dst.read_text(encoding="utf-8") == "**test**"
        assert result.output.replace("\n", "") == f"\u2713 Wrote {dst}"

    def test_missing_file_exits_1(self, tmp_path: Path) -> None:
        """Exit 1 with a one-line error when the input file does not exist."""
        missing = tmp_path / "nope.txt"
        result = runner.invoke(app, ["convert", str(missing)])
        assert (result.exit_code, result.output.replace("\n", "")) == (
            1,
            f"\u2717 Error: [Errno 2] No such file or directory: '{missing}'",
        )


class TestCommandErrors:
    """Test the one-line errors that every command reports."""

    @pytest.mark.parametrize(
        "args",
        [
            ["convert", "--profile", "nonexistent"],
            ["validate", "--profile", "nonexistent"],
            ["fix", "--profile", "nonexistent"],
            ["profiles", "show", "nonexistent"],
        ],
        ids=" ".join,
    )
    def test_unknown_profile_exits_1(self, args: list[str]) -> None:
        """Exit 1 and name the profile that was not found."""
        result = runner.invoke(app, args, input="[b]x[/b]")
        assert (result.exit_code, result.output) == (
            1,
            "\u2717 Error: Profile not found: nonexistent\n",
        )

    @pytest.mark.parametrize("value", ["bogus", ""])
    @pytest.mark.parametrize("command", ["convert", "validate"])
    def test_invalid_unknown_tags_is_a_usage_error(
        self, command: str, value: str
    ) -> None:
        """Exit 2, name the flag and list the values, whatever else Typer words."""
        result = runner.invoke(
            app, [command, "--unknown-tags", value], input="[zzz]q[/zzz]"
        )
        message = _one_line(
            re.sub("[\u2502\u256d\u256e\u2570\u256f\u2500]", " ", _plain(result.output))
        )
        assert (
            result.exit_code,
            "Invalid value for '--unknown-tags'" in message,
            f"'{value}' is not one of 'passthrough', 'strip', 'error'" in message,
        ) == (2, True, True)

    @pytest.mark.parametrize("command", ["convert", "validate"])
    def test_help_lists_the_unknown_tags_values(self, command: str) -> None:
        """Show the values of ``--unknown-tags`` in the help, not a type name."""
        result = runner.invoke(app, [command, "--help"], env={"COLUMNS": "200"})
        assert (
            result.exit_code,
            "passthrough|strip|error" in _plain(result.output),
        ) == (
            0,
            True,
        )

    @pytest.mark.parametrize("command", ["convert", "validate", "fix"])
    def test_layer_with_unsupported_keys_exits_1(
        self, tmp_path: Path, command: str
    ) -> None:
        """Exit 1 with a one-line error when a layer sets profile-only keys."""
        (tmp_path / "bad_layer.toml").write_text(
            'markdown_preset = "gfm"\n', encoding="utf-8"
        )
        (tmp_path / "child.toml").write_text(
            'layers = ["bad_layer"]\n', encoding="utf-8"
        )
        result = runner.invoke(
            app,
            [command, "--profile", "child", "--profile-dir", str(tmp_path)],
            input="[b]x[/b]",
        )
        assert (result.exit_code, _one_line(result.output)) == (
            1,
            _layer_error("markdown_preset"),
        )

    @pytest.mark.parametrize(
        ("files", "expected"),
        [
            pytest.param(
                {
                    "bad_layer": 'unknown_tags = "strip"\n',
                    "child": 'layers = ["bad_layer"]\n',
                },
                _layer_error("unknown_tags"),
                id="layer-with-unsupported-keys",
            ),
            pytest.param(
                {"child": "unknown_tags = \n"},
                "\u2717 Error: child.toml: Invalid value (at line 1, column 16)",
                id="malformed",
            ),
            pytest.param(
                {"child": "layers = [1]\n"},
                "\u2717 Error: 'layers' must be a list of strings, got list: [1]",
                id="non-string-layer",
            ),
        ],
    )
    def test_show_bad_profile_exits_1(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        files: dict[str, str],
        expected: str,
    ) -> None:
        """Exit 1 with a one-line error when ``profiles show`` reads a bad profile."""
        monkeypatch.chdir(tmp_path)
        for name, content in files.items():
            (tmp_path / f"{name}.toml").write_text(content, encoding="utf-8")
        result = runner.invoke(app, ["profiles", "show", "child", "--profile-dir", "."])
        assert isinstance(result.exception, SystemExit)
        assert (result.exit_code, _one_line(result.output)) == (1, expected)

    def test_internal_errors_are_not_reported_as_user_errors(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Let a bug inside the conversion surface with its traceback."""

        def broken(self: bbcodex.BBCode, text: str) -> str:
            msg = "boom"
            raise TypeError(msg)

        monkeypatch.setattr(bbcodex.BBCode, "convert", broken)
        result = runner.invoke(app, ["convert"], input="[b]x[/b]")
        assert isinstance(result.exception, TypeError)

    def test_unreadable_profile_exits_1(self, tmp_path: Path) -> None:
        """Exit 1 with a one-line error when a profile file cannot be read."""
        profile = tmp_path / "locked.toml"
        profile.write_text("", encoding="utf-8")
        profile.chmod(0)
        try:
            if os.access(profile, os.R_OK):
                pytest.skip("file permissions are not enforced for this user")
            result = runner.invoke(
                app,
                ["convert", "--profile", "locked", "--profile-dir", str(tmp_path)],
                input="[b]x[/b]",
            )
        finally:
            profile.chmod(0o644)
        assert (result.exit_code, result.output.replace("\n", "")) == (
            1,
            f"\u2717 Error: [Errno 13] Permission denied: '{profile}'",
        )
        assert isinstance(result.exception, SystemExit)


class TestValidate:
    """Test the ``validate`` command."""

    @pytest.mark.parametrize(
        ("args", "text", "expected"),
        [
            pytest.param(
                [],
                "[b]hello[/b]",
                (0, _NO_ISSUES),
                id="valid",
            ),
            pytest.param(
                ["--profile", "phpbb"],
                "[b]ok[/b]",
                (0, _NO_ISSUES),
                id="profile",
            ),
            pytest.param(
                [],
                "[b]unclosed",
                (1, "\u2717 <stdin>:1  Unclosed tag [b]\n\n1 issue found\n"),
                id="unclosed",
            ),
            pytest.param(
                ["--verbose"],
                "[b]unclosed",
                (
                    1,
                    "\u2717 <stdin>:1  Unclosed tag [b]\n  [b]unclosed\n"
                    "\n1 issue found\n",
                ),
                id="verbose-shows-source-line",
            ),
            pytest.param(
                ["-v"],
                "[b]first\n[i]second",
                (
                    1,
                    "\u2717 <stdin>:1  Unclosed tag [b]\n  [b]first\n"
                    "\u2717 <stdin>:2  Unclosed tag [i]\n  [i]second\n"
                    "\n2 issues found\n",
                ),
                id="verbose-shows-each-line",
            ),
            pytest.param(
                ["--unknown-tags", "error"],
                "[zzz]q[/zzz]",
                (1, "\u2717 <stdin>:1  Unknown tag [zzz]\n\n1 issue found\n"),
                id="unknown-tags-error",
            ),
            pytest.param(
                [], "[zzz]q[/zzz]", (0, _NO_ISSUES), id="unknown-tags-default"
            ),
            pytest.param(
                ["--unknown-tags", "passthrough"],
                "[zzz]q[/zzz]",
                (0, _NO_ISSUES),
                id="unknown-tags-passthrough",
            ),
            pytest.param(
                ["--unknown-tags", "strip"],
                "[zzz]q[/zzz]",
                (0, _NO_ISSUES),
                id="unknown-tags-strip",
            ),
        ],
    )
    def test_reports(
        self, args: list[str], text: str, expected: tuple[int, str]
    ) -> None:
        """Print each issue with its line, then the count, and exit 1 on any issue."""
        result = runner.invoke(app, ["validate", *args], input=text)
        assert (result.exit_code, result.output) == expected

    @pytest.mark.parametrize(
        ("source", "lines"),
        [
            ("[quote]See [b]this[/b]", ["✗ <stdin>:1  Unclosed tag [quote]"]),
            ("a [/i] b", ["✗ <stdin>:1  Orphan closing tag [i]"]),
            (
                "[quote]See [b]this",
                [
                    "✗ <stdin>:1  Unclosed tag [quote]",
                    "✗ <stdin>:1  Unclosed tag [b]",
                ],
            ),
            (
                "[b][i]x[/b]y[/i]",
                ["✗ <stdin>:1  Misnested tag [i]: closed by [/b]"],
            ),
        ],
        ids=["unclosed", "orphan", "two-unclosed", "misnested"],
    )
    def test_issue_names_its_tag(self, source: str, lines: list[str]) -> None:
        """Name the tag after the message of each issue."""
        result = runner.invoke(app, ["validate"], input=source)
        assert result.output.splitlines()[: len(lines)] == lines

    def test_help_lists_unknown_tags(self) -> None:
        """List ``--unknown-tags`` in the ``validate`` help."""
        result = runner.invoke(app, ["validate", "--help"])
        assert result.exit_code == 0
        plain = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
        assert "--unknown-tags" in plain

    def test_unknown_tags_flag_overrides_profile_and_config(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Let the flag win over the profile's and the config's setting."""
        _write_config(tmp_path, monkeypatch, 'unknown_tags = "error"\n')
        (tmp_path / "strict.toml").write_text(
            'unknown_tags = "error"\n', encoding="utf-8"
        )
        result = runner.invoke(
            app,
            [
                "validate",
                "--profile",
                "strict",
                "--profile-dir",
                str(tmp_path),
                "--unknown-tags",
                "passthrough",
            ],
            input="[zzz]q[/zzz]",
        )
        assert (result.exit_code, result.output) == (0, _NO_ISSUES)

    def test_file_input(self, tmp_path: Path) -> None:
        """Validate a file argument."""
        src = tmp_path / "test.bbcode"
        src.write_text("[b]hello[/b]", encoding="utf-8")
        result = runner.invoke(app, ["validate", str(src)])
        assert (result.exit_code, result.output) == (0, _NO_ISSUES)

    def test_diagnostics_show_filename(self, tmp_path: Path) -> None:
        """Show the file name in place of ``<stdin>`` when validating a file."""
        src = tmp_path / "broken.bbcode"
        src.write_text("[b]unclosed", encoding="utf-8")
        result = runner.invoke(app, ["validate", str(src)])
        assert result.exit_code == 1
        assert f"{src}:1" in result.output.replace("\n", "")


class TestFix:
    """Test the ``fix`` command."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("[b]unclosed", "\u2713 Fixed 1 issue\n[b]unclosed[/b]"),
            ("[b]ok[/b]", f"{_NO_ISSUES}[b]ok[/b]"),
            (
                '[img width="100"]u[/img]',
                f'{_NO_ISSUES}[img width="100"]u[/img]',
            ),
        ],
        ids=["fixed", "no-issues", "named-attribute-kept"],
    )
    def test_stdin_to_stdout(self, text: str, expected: str) -> None:
        """Print the status line, then the fixed BBCode."""
        result = runner.invoke(app, ["fix"], input=text)
        assert (result.exit_code, result.output) == (0, expected)

    def test_fix_output_flag(self, tmp_path: Path) -> None:
        """Write fixed output to a file with ``--output``."""
        dst = tmp_path / "fixed.txt"
        result = runner.invoke(app, ["fix", "-o", str(dst)], input="[b]unclosed")
        assert (result.exit_code, result.output) == (0, "\u2713 Fixed 1 issue\n")
        assert dst.read_text(encoding="utf-8") == "[b]unclosed[/b]"

    @pytest.mark.parametrize(
        ("text", "exit_code", "status", "fixed"),
        [
            pytest.param(
                "[b]unclosed",
                0,
                "\u2713 Fixed 1 issue\n",
                "[b]unclosed[/b]",
                id="unclosed",
            ),
            pytest.param(
                "[list]\n[*]a\n[/list]\n[b]x",
                0,
                "\u2713 Fixed 1 issue\n",
                "[list]\n[*]a\n[/list]\n[b]x[/b]",
                id="list-kept",
            ),
            pytest.param(
                "a[/b]",
                1,
                "1 issue found (not auto-fixable)\n",
                "a[/b]",
                id="only-an-orphan",
            ),
            pytest.param(
                "[b]a[/i]",
                1,
                "Fixed 1 issue (1 issue remaining)\n",
                "[b]a[/i][/b]",
                id="partly-fixed",
            ),
        ],
    )
    def test_inplace(
        self, tmp_path: Path, text: str, exit_code: int, status: str, fixed: str
    ) -> None:
        """Fix a file in place, and exit 1 when an issue is left unfixed."""
        src = tmp_path / "input.txt"
        src.write_text(text, encoding="utf-8")
        result = runner.invoke(app, ["fix", str(src), "--inplace"])
        assert (result.exit_code, result.output) == (exit_code, status)
        assert src.read_text(encoding="utf-8") == fixed

    def test_inplace_without_file_errors(self) -> None:
        """Exit 1 when ``--inplace`` is used without a FILE argument."""
        result = runner.invoke(app, ["fix", "--inplace"], input="[b]x")
        assert (result.exit_code, result.output) == (
            1,
            "\u2717 Error: --inplace requires a FILE argument\n",
        )

    def test_inplace_with_output_errors(self, tmp_path: Path) -> None:
        """Exit 1 when both ``--inplace`` and ``--output`` are given."""
        src = tmp_path / "input.txt"
        src.write_text("[b]x", encoding="utf-8")
        dst = tmp_path / "output.txt"
        result = runner.invoke(app, ["fix", str(src), "--inplace", "-o", str(dst)])
        assert (result.exit_code, result.output) == (
            1,
            "\u2717 Error: --inplace and --output are mutually exclusive\n",
        )


class TestEncoding:
    """Test the ``--encoding`` option and the error for a file that is not UTF-8."""

    @pytest.mark.parametrize("command", ["convert", "validate", "fix"])
    def test_invalid_utf8_is_one_line(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str
    ) -> None:
        """Name the file, the byte and its position, and point at ``--encoding``."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "a.txt").write_bytes(b"\xff\xfe bad [b]x[/b]\n")
        result = runner.invoke(app, [command, "a.txt"])
        assert (result.exit_code, _one_line(result.output)) == (
            1,
            "✗ Error: a.txt is not valid utf-8 (byte 0xff at position 0); "
            "pass --encoding",
        )

    def test_convert_reads_the_given_encoding(self, tmp_path: Path) -> None:
        """Decode the input file with ``--encoding``."""
        src = tmp_path / "a.txt"
        src.write_bytes(b"\xe9 [b]x[/b]")
        result = runner.invoke(app, ["convert", str(src), "--encoding", "cp1252"])
        assert (result.exit_code, result.output) == (0, "é **x**")

    def test_validate_reads_the_given_encoding(self, tmp_path: Path) -> None:
        """Validate a file in another encoding."""
        src = tmp_path / "a.txt"
        src.write_bytes(b"\xe9 [b]x[/b]")
        result = runner.invoke(app, ["validate", str(src), "--encoding", "cp1252"])
        assert result.exit_code == 0

    def test_fix_writes_the_given_encoding(self, tmp_path: Path) -> None:
        """Write the fixed file back in the encoding that it was read with."""
        src = tmp_path / "a.txt"
        src.write_bytes(b"\xe9 [b]x")
        result = runner.invoke(
            app, ["fix", str(src), "--inplace", "--encoding", "cp1252"]
        )
        assert result.exit_code == 0
        assert src.read_bytes() == b"\xe9 [b]x[/b]"

    @pytest.mark.parametrize("command", ["convert", "validate", "fix"])
    @pytest.mark.parametrize("source", [[], ["a.txt"]], ids=["stdin", "file"])
    def test_unknown_encoding(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        command: str,
        source: list[str],
    ) -> None:
        """Report an encoding name that Python doesn't know, for stdin too."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "a.txt").write_text("x", encoding="utf-8")
        result = runner.invoke(app, [command, "--encoding", "nope", *source], input="x")
        assert (result.exit_code, result.output) == (
            1,
            "✗ Error: Unknown encoding: 'nope'\n",
        )

    def test_unencodable_result_keeps_the_existing_file(self, tmp_path: Path) -> None:
        """Report a character the encoding can't hold, and keep the old output file."""
        dst = tmp_path / "existing.bbcode"
        dst.write_text("kept", encoding="utf-8")
        result = runner.invoke(
            app,
            ["fix", "--encoding", "ascii", "-o", str(dst)],
            input="é [b]x",
            env={"COLUMNS": "1000"},
        )
        assert (result.exit_code, _one_line(result.output)) == (
            1,
            f"✗ Error: cannot write 'é' at position 0 as ascii; {dst} is unchanged",
        )
        assert dst.read_text(encoding="utf-8") == "kept"


class TestStdinDash:
    """Test ``-`` as the input file."""

    @pytest.mark.parametrize(
        ("command", "text", "expected"),
        [
            pytest.param("convert", "[b]x[/b]", (0, "**x**"), id="convert"),
            pytest.param(
                "validate",
                "[b]x",
                (1, "\u2717 <stdin>:1  Unclosed tag [b]\n\n1 issue found\n"),
                id="validate",
            ),
            pytest.param(
                "fix", "[b]x", (0, "\u2713 Fixed 1 issue\n[b]x[/b]"), id="fix"
            ),
        ],
    )
    def test_reads_stdin_as_without_a_file(
        self, command: str, text: str, expected: tuple[int, str]
    ) -> None:
        """Read stdin for ``-``, with the output that no file gives."""
        without = runner.invoke(app, [command], input=text)
        dash = runner.invoke(app, [command, "-"], input=text)
        assert (dash.exit_code, dash.output) == expected
        assert (without.exit_code, without.output) == expected

    def test_inplace_needs_a_file(self) -> None:
        """Exit 1 when ``--inplace`` is used with ``-``, which is no file."""
        result = runner.invoke(app, ["fix", "-", "--inplace"], input="[b]x")
        assert (result.exit_code, result.output) == (
            1,
            "\u2717 Error: --inplace requires a FILE argument\n",
        )

    @pytest.mark.parametrize(
        "spelling", ["./-", "full"], ids=["dot-slash", "full-path"]
    )
    def test_reads_a_file_named_dash(
        self, spelling: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Read a file named ``-``, written ``./-`` or as a full path."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "-").write_text("[b]file[/b]", encoding="utf-8")
        name = str(tmp_path / "-") if spelling == "full" else spelling
        result = runner.invoke(app, ["convert", name], input="[b]stdin[/b]")
        assert (result.exit_code, result.output) == (0, "**file**")


class TestHelp:
    """Test the ``help`` command."""

    @pytest.mark.parametrize(
        "names",
        [[], ["convert"], ["validate"], ["fix"], ["profiles"], ["profiles", "show"]],
        ids=["bbcodex", "convert", "validate", "fix", "profiles", "profiles-show"],
    )
    def test_prints_what_help_flag_prints(self, names: list[str]) -> None:
        """Print the help that ``--help`` prints for the same command."""
        shown = runner.invoke(app, ["help", *names])
        flagged = runner.invoke(app, [*names, "--help"])
        assert (shown.exit_code, shown.output) == (0, flagged.output)
        assert flagged.exit_code == 0
        assert "Usage: bbcodex" in _plain(shown.output)

    @pytest.mark.parametrize("names", [["convert"], ["profiles", "show"]])
    def test_keeps_the_name_the_command_was_run_as(self, names: list[str]) -> None:
        """Show the name the command was run as, as ``--help`` does."""
        shown = runner.invoke(app, ["help", *names], prog_name="python -m bbcodex")
        flagged = runner.invoke(app, [*names, "--help"], prog_name="python -m bbcodex")
        assert (shown.exit_code, shown.output) == (0, flagged.output)
        assert "Usage: python -m bbcodex" in _plain(shown.output)

    def test_error_names_the_command_it_was_run_as(self) -> None:
        """Quote the name the command was run as, in the no-subcommands error."""
        result = runner.invoke(
            app, ["help", "convert", "x"], prog_name="python -m bbcodex"
        )
        text = _one_line(
            re.sub("[\u2502\u256d\u256e\u2570\u256f\u2500]", " ", _plain(result.output))
        )
        assert result.exit_code == 2
        assert "'python -m bbcodex convert' has no subcommands" in text

    def test_lists_itself_among_the_commands(self) -> None:
        """Show ``help`` in the list of commands."""
        result = runner.invoke(app, ["--help"])
        assert re.search(r"\bhelp\s+Show the help", _plain(result.output))

    @pytest.mark.parametrize(
        ("names", "message"),
        [
            pytest.param(
                ["nope"],
                "No command named 'nope' "
                "(expected one of 'convert', 'fix', 'help', 'profiles', 'validate')",
                id="command",
            ),
            pytest.param(
                ["profiles", "nope"],
                "No command named 'nope' (expected one of 'list', 'show')",
                id="subcommand",
            ),
            pytest.param(
                ["convert", "x"],
                "'bbcodex convert' has no subcommands, so there is no help for 'x'",
                id="no-subcommands",
            ),
        ],
    )
    def test_unknown_name_is_a_usage_error(
        self, names: list[str], message: str
    ) -> None:
        """Exit 2 and list the names that exist."""
        result = runner.invoke(app, ["help", *names])
        text = _one_line(
            re.sub("[\u2502\u256d\u256e\u2570\u256f\u2500]", " ", _plain(result.output))
        )
        assert result.exit_code == 2
        assert message in text


class TestProfilesList:
    """Test the ``profiles list`` command."""

    def test_no_subcommand_lists(self) -> None:
        """Run ``profiles list`` when ``profiles`` has no subcommand."""
        bare = runner.invoke(app, ["profiles"])
        listed = runner.invoke(app, ["profiles", "list"])
        assert (bare.exit_code, bare.output) == (0, listed.output)
        assert "PROFILES" in bare.output

    def test_help_flag_still_shows_help(self) -> None:
        """Show the help, not the list, for ``profiles --help``."""
        result = runner.invoke(app, ["profiles", "--help"])
        assert result.exit_code == 0
        assert "PROFILES" not in result.output
        assert "Usage: bbcodex profiles" in _plain(result.output)

    def test_lists_builtin_profiles_and_presets(self) -> None:
        """List every built-in profile and preset under its section header."""
        result = runner.invoke(app, ["profiles", "list"])
        expected = ["PROFILES", "PRESETS", "common (default)", "gfm (default)"]
        missing = [
            text
            for text in [*expected, *ALL_PROFILES, *ALL_PRESETS]
            if text not in result.output
        ]
        assert (result.exit_code, missing) == (0, [])

    def test_profile_dir_adds_custom(self, tmp_path: Path) -> None:
        """Show custom profiles from ``--profile-dir``."""
        custom = tmp_path / "myprofile.toml"
        custom.write_text(
            'description = "My custom profile"\n\n'
            '[tags.b]\ntemplate = "**{content}**"\n',
            encoding="utf-8",
        )
        result = runner.invoke(
            app, ["profiles", "list", "--profile-dir", str(tmp_path)]
        )
        assert result.exit_code == 0
        assert any(
            re.fullmatch(r"  myprofile \(custom\) +My custom profile", line)
            for line in result.output.splitlines()
        )

    def test_config_dir_profile_is_custom(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Mark a profile from the config directory as custom."""
        profiles = tmp_path / "config" / "bbcodex" / "profiles"
        profiles.mkdir(parents=True)
        (profiles / "mine.toml").write_text('description = "Mine"\n', encoding="utf-8")
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
        result = runner.invoke(app, ["profiles", "list"])
        assert result.exit_code == 0
        assert any(
            re.fullmatch(r"  mine \(custom\) +Mine", line)
            for line in result.output.splitlines()
        )

    def test_builtins_and_presets_are_not_marked_custom(self) -> None:
        """Print no custom marker when there are no custom profiles."""
        result = runner.invoke(app, ["profiles", "list"])
        assert (result.exit_code, "(custom)" in result.output) == (0, False)

    def test_custom_profile_shadowing_a_builtin_is_listed_once_as_custom(
        self, tmp_path: Path
    ) -> None:
        """List a custom profile named like a built-in once, with its description."""
        (tmp_path / "xenforo.toml").write_text(
            'description = "My xenforo"\n', encoding="utf-8"
        )
        result = runner.invoke(
            app, ["profiles", "list", "--profile-dir", str(tmp_path)]
        )
        rows = [line for line in result.output.splitlines() if "xenforo" in line]
        assert result.exit_code == 0
        assert len(rows) == 1
        assert re.fullmatch(r"  xenforo \(custom\) +My xenforo", rows[0])

    def test_custom_default_profile_has_both_markers(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Show the default marker, then the custom one, on a custom default."""
        _write_config(tmp_path, monkeypatch, 'default_profile = "mine"\n')
        (tmp_path / "mine.toml").write_text('description = "Mine"\n', encoding="utf-8")
        result = runner.invoke(
            app, ["profiles", "list", "--profile-dir", str(tmp_path)]
        )
        assert result.exit_code == 0
        assert any(
            re.fullmatch(r"  mine \(default\) \(custom\) +Mine", line)
            for line in result.output.splitlines()
        )

    def test_skips_a_malformed_profile_with_a_warning(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Warn about a profile that is not valid TOML and list the others."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "broken.toml").write_text("unknown_tags = \n", encoding="utf-8")
        (tmp_path / "fine.toml").write_text('description = "Ok"\n', encoding="utf-8")
        result = runner.invoke(app, ["profiles", "list", "--profile-dir", "."])
        lines = result.output.splitlines()
        assert result.exit_code == 0
        assert any(re.fullmatch(r"  fine \(custom\) +Ok", line) for line in lines)
        assert not any(line.startswith("  broken") for line in lines)
        assert (
            "! Skipped broken.toml: Invalid value (at line 1, column 16)"
            in _one_line(result.output)
        )

    def test_aligns_descriptions(self, tmp_path: Path) -> None:
        """Start every description in one column, whatever the length of the name."""
        (tmp_path / "ab.toml").write_text('description = "Short"\n', encoding="utf-8")
        result = runner.invoke(
            app, ["profiles", "list", "--profile-dir", str(tmp_path)]
        )
        rows = [
            match
            for line in result.output.splitlines()
            if (match := re.match(r"  (\S+(?: \((?:default|custom)\))*) +(\S.*)", line))
        ]
        assert result.exit_code == 0
        assert len(rows) > len(ALL_PROFILES)
        assert len({row.start(2) for row in rows}) == 1


class TestProfilesShow:
    """Test the ``profiles show`` command."""

    def test_builtin_profile_says_it_is_built_in(self) -> None:
        """Print ``Source: built in`` for a built-in profile."""
        result = runner.invoke(app, ["profiles", "show", "common"])
        assert result.exit_code == 0
        assert "Source: built in" in result.output.splitlines()

    @pytest.mark.parametrize(
        "name",
        [
            pytest.param("mine", id="custom"),
            pytest.param("xenforo", id="shadows-a-built-in"),
        ],
    )
    def test_custom_profile_shows_its_file(
        self, name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Print a custom profile's file, also when it shadows a built-in one."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / f"{name}.toml").write_text(
            'description = "Mine"\n', encoding="utf-8"
        )
        result = runner.invoke(app, ["profiles", "show", name, "--profile-dir", "."])
        assert result.exit_code == 0
        assert f"Source: {name}.toml" in result.output.splitlines()

    def test_preset_has_no_source(self) -> None:
        """Print no source line for a preset, which is always built in."""
        result = runner.invoke(app, ["profiles", "show", "gfm"])
        assert (result.exit_code, "Source:" in result.output) == (0, False)

    @pytest.mark.parametrize(
        ("name", "header"),
        [
            pytest.param(
                "common",
                [
                    "common",
                    "The BBCode tags that most platforms share",
                    "Unknown tags: passthrough",
                    "Role mappings rendered with preset: gfm",
                ],
                id="profile",
            ),
            pytest.param(
                "phpbb", ["phpbb", "Layers: common \u2192 phpbb"], id="layers"
            ),
            pytest.param("gfm", ["gfm", "Layers: commonmark \u2192 gfm"], id="preset"),
        ],
    )
    def test_shows_header(self, name: str, header: list[str]) -> None:
        """Show the name, description, layer chain and settings as header lines."""
        result = runner.invoke(app, ["profiles", "show", name])
        lines = result.output.splitlines()
        assert (result.exit_code, [line for line in header if line not in lines]) == (
            0,
            [],
        )

    @pytest.mark.parametrize(
        ("name", "tag", "row"),
        [
            pytest.param(
                "common",
                "sup",
                ["sup", "role", "superscript", "<sup>{content}</sup>"],
                id="profile-role-bound-to-gfm",
            ),
            pytest.param(
                "reddit",
                "spoiler",
                ["spoiler", "template", ">!{content}!<"],
                id="preset-role",
            ),
        ],
    )
    def test_shows_mapping(self, name: str, tag: str, row: list[str]) -> None:
        """Show a tag's role and the preset's template for it in one row."""
        result = runner.invoke(app, ["profiles", "show", name])
        assert (result.exit_code, _row(result.output, tag)) == (0, row)

    @pytest.mark.parametrize(
        ("name", "tag", "row"),
        [
            pytest.param(
                "xenforo",
                "table",
                ["table", "role", "table", "pipe", "table,", "else"],
                id="table",
            ),
            pytest.param(
                "xenforo",
                "tr",
                ["tr", "role", "table_row", "pipe", "table", "row,", "else"],
                id="row",
            ),
            pytest.param(
                "xenforo",
                "td",
                ["td", "role", "table_cell", "pipe", "table", "cell,", "else"],
                id="cell",
            ),
            pytest.param(
                "gfm",
                "table_row",
                ["table_row", "template", "pipe", "table", "row,", "else"],
                id="preset",
            ),
            pytest.param(
                "commonmark",
                "table_row",
                ["table_row", "template", "<tr>"],
                id="preset-without-pipe-tables",
            ),
        ],
    )
    def test_marks_a_role_written_as_a_pipe_table(
        self, name: str, tag: str, row: list[str]
    ) -> None:
        """Say that a table role is a pipe table before its HTML fallback."""
        result = runner.invoke(app, ["profiles", "show", name])
        assert (result.exit_code, _row(result.output, tag)) == (0, row)

    def test_shows_regex_pass(self, tmp_path: Path) -> None:
        """Show a profile's regex pass as a row with its pattern and replacement."""
        (tmp_path / "mine.toml").write_text(
            '[tags.shout]\npattern = "!!(\\\\w+)!!"\nreplace = "{1}"\n',
            encoding="utf-8",
        )
        result = runner.invoke(
            app, ["profiles", "show", "mine", "--profile-dir", str(tmp_path)]
        )
        assert (result.exit_code, _row(result.output, "shout")) == (
            0,
            ["shout", "regex", "/!!(\\w+)!!/", "\u2192", "{1}"],
        )

    @pytest.mark.parametrize(
        ("name", "expected"),
        [("plain", "Unknown tags: strip"), ("strict", "Unknown tags: error")],
    )
    def test_shows_effective_unknown_tags(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        name: str,
        expected: str,
    ) -> None:
        """Show the value that applies: the profile's own, else config.toml."""
        _write_config(tmp_path, monkeypatch, 'unknown_tags = "strip"\n')
        (tmp_path / "plain.toml").write_text("", encoding="utf-8")
        (tmp_path / "strict.toml").write_text(
            'unknown_tags = "error"\n', encoding="utf-8"
        )
        result = runner.invoke(
            app, ["profiles", "show", name, "--profile-dir", str(tmp_path)]
        )
        assert result.exit_code == 0
        assert expected in result.output.splitlines()

    def test_shows_profile_default_preset(self, tmp_path: Path) -> None:
        """Render role mappings with the profile's own default preset."""
        (tmp_path / "mine.toml").write_text(
            'markdown_preset = "reddit"\n\n[tags.sup]\nrole = "superscript"\n',
            encoding="utf-8",
        )
        result = runner.invoke(
            app, ["profiles", "show", "mine", "--profile-dir", str(tmp_path)]
        )
        assert result.exit_code == 0
        assert "Default preset: reddit" in result.output.splitlines()
        assert _row(result.output, "sup") == [
            "sup",
            "role",
            "superscript",
            "^({content})",
        ]

    def test_prints_templates_and_patterns_literally(self, tmp_path: Path) -> None:
        """Print brackets in a template and a pattern as written, not as markup."""
        (tmp_path / "mine.toml").write_text(
            '[tags.pic]\ntemplate = "![image]({content})"\n\n'
            "[tags.item]\n"
            "pattern = '\\[i\\](.*)'\n"
            'replace = "- \\\\1"\n',
            encoding="utf-8",
        )
        result = runner.invoke(
            app, ["profiles", "show", "mine", "--profile-dir", str(tmp_path)]
        )
        assert result.exit_code == 0, result.output
        assert _row(result.output, "pic") == ["pic", "template", "![image]({content})"]
        assert _row(result.output, "item") == [
            "item",
            "regex",
            "/\\[i\\](.*)/",
            "→",
            "-",
            "\\1",
        ]


class TestConfig:
    """Test user configuration handling."""

    @pytest.mark.parametrize(
        "args", [[], ["--profile", "common"]], ids=["config", "flag-over-config"]
    )
    def test_default_profile_from_config(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str]
    ) -> None:
        """Use ``default_profile`` from config.toml unless a flag names one."""
        _write_config(tmp_path, monkeypatch, 'default_profile = "phpbb"\n')
        result = runner.invoke(app, ["convert", *args], input="[b]hi[/b]")
        assert (result.exit_code, result.output) == (0, "**hi**")

    @pytest.mark.parametrize(
        ("setting", "message"),
        [
            (
                "default_profile = 5",
                "'default_profile' must be a string, got integer 5",
            ),
            (
                'default_preset = ["gfm"]',
                "'default_preset' must be a string, got array ['gfm']",
            ),
            (
                "unknown_tags = true",
                "'unknown_tags' must be a string, got boolean true",
            ),
        ],
    )
    @pytest.mark.parametrize("args", _CONFIG_COMMANDS, ids=" ".join)
    def test_non_string_setting_exits_1(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        args: list[str],
        setting: str,
        message: str,
    ) -> None:
        """Report a non-string setting as a one-line error naming the key."""
        config = _write_config(tmp_path, monkeypatch, f"{setting}\n")
        result = runner.invoke(app, args, input="[b]hi[/b]")
        assert result.exit_code == 1
        assert isinstance(result.exception, SystemExit)
        assert message in _one_line(result.output)
        assert str(config) in result.output.replace("\n", "")

    @pytest.mark.parametrize("args", _CONFIG_COMMANDS, ids=" ".join)
    def test_malformed_config_exits_1(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str]
    ) -> None:
        """Report a config file that is not valid TOML, naming the file."""
        config = _write_config(tmp_path, monkeypatch, "default_profile = \n")
        result = runner.invoke(app, args, input="[b]hi[/b]")
        assert result.exit_code == 1
        assert isinstance(result.exception, SystemExit)
        assert str(config) in result.output.replace("\n", "")
        assert "line 1" in _one_line(result.output)

    @pytest.mark.parametrize(
        ("config", "args", "expected"),
        [
            pytest.param("", ["--profile", "plain"], "<sup>2</sup>", id="default-gfm"),
            pytest.param(
                'default_preset = "reddit"\n',
                ["--profile", "plain"],
                "^(2)",
                id="config",
            ),
            pytest.param(
                'default_preset = "gfm"\n',
                ["--profile", "redditish"],
                "^(2)",
                id="profile-over-config",
            ),
            pytest.param(
                'default_preset = "gfm"\n',
                ["--profile", "redditish", "--preset", "gfm"],
                "<sup>2</sup>",
                id="flag-over-profile",
            ),
        ],
    )
    def test_preset_precedence(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        config: str,
        args: list[str],
        expected: str,
    ) -> None:
        """Choose ``--preset``, then profile default, then config, then gfm."""
        _write_config(tmp_path, monkeypatch, config)
        profiles = tmp_path / "profiles"
        profiles.mkdir()
        role_tag = '[tags.sup]\nrole = "superscript"\n'
        (profiles / "plain.toml").write_text(role_tag, encoding="utf-8")
        (profiles / "redditish.toml").write_text(
            f'markdown_preset = "reddit"\n\n{role_tag}', encoding="utf-8"
        )
        result = runner.invoke(
            app,
            ["convert", "--profile-dir", str(profiles), *args],
            input="[sup]2[/sup]",
        )
        assert (result.exit_code, result.output) == (0, expected)

    @pytest.mark.parametrize(
        ("config", "args", "expected"),
        [
            pytest.param(
                "",
                ["--profile", "plain"],
                r"\[zzz\]q\[/zzz\]",
                id="default-passthrough",
            ),
            pytest.param(
                'unknown_tags = "strip"\n', ["--profile", "plain"], "q", id="config"
            ),
            pytest.param(
                'unknown_tags = "passthrough"\n',
                ["--profile", "stripper"],
                "q",
                id="profile-over-config",
            ),
            pytest.param(
                'unknown_tags = "passthrough"\n',
                ["--profile", "stripper", "--unknown-tags", "passthrough"],
                r"\[zzz\]q\[/zzz\]",
                id="flag-over-profile",
            ),
        ],
    )
    def test_unknown_tags_precedence(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        config: str,
        args: list[str],
        expected: str,
    ) -> None:
        """Choose flag, then profile setting, then config, then default."""
        _write_config(tmp_path, monkeypatch, config)
        profiles = tmp_path / "profiles"
        profiles.mkdir()
        (profiles / "plain.toml").write_text("", encoding="utf-8")
        (profiles / "stripper.toml").write_text(
            'unknown_tags = "strip"\n', encoding="utf-8"
        )
        result = runner.invoke(
            app,
            ["convert", "--profile-dir", str(profiles), *args],
            input="[zzz]q[/zzz]",
        )
        assert (result.exit_code, result.output) == (0, expected)

    @pytest.mark.parametrize(
        ("command", "profile", "expected"),
        [
            pytest.param(
                "validate",
                "strict",
                (1, "\u2717 <stdin>:1  Unknown tag [zzz]\n\n1 issue found\n"),
                id="validate",
            ),
            pytest.param(
                "fix",
                "strict",
                (1, "1 issue found (not auto-fixable)\n[zzz]q[/zzz]"),
                id="fix",
            ),
            pytest.param(
                "fix", "lax", (0, f"{_NO_ISSUES}[zzz]q[/zzz]"), id="fix-without-setting"
            ),
        ],
    )
    def test_profile_unknown_tags_honoured(
        self, tmp_path: Path, command: str, profile: str, expected: tuple[int, str]
    ) -> None:
        """Apply a profile's ``unknown_tags = "error"`` when validating and fixing."""
        (tmp_path / "strict.toml").write_text(
            'unknown_tags = "error"\n', encoding="utf-8"
        )
        (tmp_path / "lax.toml").write_text("", encoding="utf-8")
        result = runner.invoke(
            app,
            [command, "--profile", profile, "--profile-dir", str(tmp_path)],
            input="[zzz]q[/zzz]",
        )
        assert (result.exit_code, result.output) == expected

    def test_invalid_config_unknown_tags_rejected_despite_profile_setting(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Reject an invalid config value even when the profile sets its own."""
        _write_config(tmp_path, monkeypatch, 'unknown_tags = "bogus"\n')
        (tmp_path / "stripper.toml").write_text(
            'unknown_tags = "strip"\n', encoding="utf-8"
        )
        result = runner.invoke(
            app,
            ["convert", "--profile", "stripper", "--profile-dir", str(tmp_path)],
            input="[zzz]q[/zzz]",
        )
        assert (result.exit_code, _one_line(result.output)) == (
            1,
            "\u2717 Error: Invalid unknown_tags value: 'bogus' "
            "(expected one of 'error', 'passthrough', 'strip')",
        )

    @pytest.mark.parametrize("profile", ["broken", "child"])
    def test_malformed_profile_names_its_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, profile: str
    ) -> None:
        """Start the TOML error with the file's path, for a layer too."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "broken.toml").write_text("unknown_tags = \n", encoding="utf-8")
        (tmp_path / "child.toml").write_text('layers = ["broken"]\n', encoding="utf-8")
        result = runner.invoke(
            app,
            ["convert", "--profile", profile, "--profile-dir", "."],
            input="[b]x[/b]",
        )
        assert result.exit_code == 1
        assert _one_line(result.output).startswith("\u2717 Error: broken.toml: ")


class TestCompletion:
    """Test shell completion callbacks."""

    @pytest.mark.parametrize(
        ("complete", "expected"),
        [(_complete_profile, ALL_PROFILES), (_complete_preset, ALL_PRESETS)],
        ids=["profile", "preset"],
    )
    def test_returns_builtin_names(
        self, complete: Callable[[], list[str]], expected: list[str]
    ) -> None:
        """Return every built-in name, sorted."""
        assert complete() == expected

    def test_complete_profile_includes_user_profiles(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Include user config profiles in completion."""
        profiles_dir = tmp_path / "bbcodex" / "profiles"
        profiles_dir.mkdir(parents=True)
        (profiles_dir / "myprofile.toml").write_text(
            '[tags.b]\ntemplate = "**{content}**"\n', encoding="utf-8"
        )
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        assert _complete_profile() == sorted([*ALL_PROFILES, "myprofile"])

    def test_complete_profile_with_nonexistent_config_dir(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Return builtins when user config directory does not exist."""
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "nonexistent"))
        assert _complete_profile() == ALL_PROFILES

    @pytest.mark.parametrize(
        "complete", [_complete_profile, _complete_preset], ids=["profile", "preset"]
    )
    def test_returns_empty_on_oserror(
        self, monkeypatch: pytest.MonkeyPatch, complete: Callable[[], list[str]]
    ) -> None:
        """Return an empty list when discovery raises OSError."""

        def raise_oserror(dirs: list[Path], kind: str) -> dict[str, Path]:
            raise OSError("simulated filesystem error")

        monkeypatch.setattr(bbcodex.cli, "_discover_toml_files", raise_oserror)
        assert complete() == []


class TestNoColor:
    """Test NO_COLOR behavior."""

    def test_no_ansi_codes_with_no_color(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Suppress ANSI escape codes when NO_COLOR is set."""
        monkeypatch.setenv("NO_COLOR", "1")
        result = runner.invoke(app, ["profiles", "list"])
        assert result.exit_code == 0
        assert "\x1b[" not in result.output


class TestModuleEntryPoint:
    """Test ``python -m bbcodex``."""

    def test_runs_the_cli(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Run the same command as ``bbcodex``."""
        monkeypatch.setattr(sys, "argv", ["bbcodex", "--version"])
        with pytest.raises(SystemExit) as exit_info:
            runpy.run_module("bbcodex", run_name="__main__")
        assert exit_info.value.code == 0
        assert capsys.readouterr().out == (
            f"bbcodex {importlib.metadata.version('bbcodex')}\n"
        )


class TestStored:
    """Test ``--stored``, which reads the form in which phpBB stores a post."""

    def test_validate_shows_the_decoded_line(self) -> None:
        """Count lines and show the source line in the text as typed."""
        stored = "[quote=&quot;a&quot;:1abcd2ef]x<br />[b:1abcd2ef]y[/b:1abcd2ef]"
        result = runner.invoke(
            app, ["validate", "--profile", "phpbb", "--stored", "-v"], input=stored
        )
        assert (result.exit_code, result.output) == (
            1,
            '✗ <stdin>:1  Unclosed tag [quote]\n  [quote="a"]x\n\n1 issue found\n',
        )

    def test_fix_writes_typed_bbcode(self) -> None:
        """Write the fixed BBCode as typed, and count the issues left in it."""
        stored = "[quote=&quot;a&quot;:1abcd2ef][b:1abcd2ef]x[/b:1abcd2ef]"
        result = runner.invoke(
            app, ["fix", "--profile", "phpbb", "--stored"], input=stored
        )
        assert (result.exit_code, result.output) == (
            0,
            '✓ Fixed 1 issue\n[quote="a"][b]x[/b][/quote]',
        )

    @pytest.mark.parametrize("command", ["convert", "validate", "fix"])
    def test_profile_without_stored_form_fails(self, command: str) -> None:
        """Fail with one line when the profile names no stored form."""
        result = runner.invoke(app, [command, "--stored"], input="x")
        assert (result.exit_code, result.output) == (
            1,
            "✗ Error: Profile 'common' has no stored_form to decode\n",
        )

    @pytest.mark.parametrize(
        ("command", "expected"),
        [
            pytest.param("validate", _NO_ISSUES, id="validate"),
            pytest.param("fix", f"{_NO_ISSUES}[b]x[/b]", id="fix"),
        ],
    )
    def test_profile_with_html_entities_validates_and_fixes(
        self, tmp_path: Path, command: str, expected: str
    ) -> None:
        """Ignore ``html_entities``, which only ``convert`` uses."""
        (tmp_path / "site.toml").write_text(
            'layers = ["phpbb"]\nhtml_entities = true\n', encoding="utf-8"
        )
        args = [command, "--profile", "site", "--profile-dir", str(tmp_path)]
        result = runner.invoke(
            app, [*args, "--stored"], input="[b:1abcd2ef]x[/b:1abcd2ef]"
        )
        assert (result.exit_code, result.output) == (0, expected)

    def test_stored_with_html_entities_fails(self) -> None:
        """Fail with one line rather than decode the entities twice."""
        result = runner.invoke(
            app, ["convert", "--profile", "phpbb", "--stored", "--html-entities"]
        )
        assert (result.exit_code, result.output) == (
            1,
            "✗ Error: Stored form 'phpbb' decodes HTML entities; "
            "turn html_entities off\n",
        )
