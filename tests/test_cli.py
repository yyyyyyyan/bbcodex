"""Test the bbcodex command-line interface."""

from __future__ import annotations

import importlib.metadata
import os
import re
from typing import TYPE_CHECKING

import pytest
from typer.testing import CliRunner

import bbcodex.cli
from bbcodex.cli import _complete_preset, _complete_profile, app

if TYPE_CHECKING:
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


@pytest.fixture(autouse=True)
def _isolated_user_config(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Point the CLI at an empty config directory instead of the real one."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path_factory.mktemp("xdg")))


class TestVersion:
    """Test the ``--version`` option."""

    def test_prints_installed_version(self) -> None:
        """Print ``bbcodex`` followed by the installed package version."""
        result = runner.invoke(app, ["--version"])
        assert result.exit_code == 0
        assert result.output == f"bbcodex {importlib.metadata.version('bbcodex')}\n"

    def test_does_not_run_a_subcommand(self) -> None:
        """Exit before any subcommand runs, even when one is given."""
        result = runner.invoke(app, ["--version", "convert"], input="[b]x[/b]")
        assert result.exit_code == 0
        assert result.output == f"bbcodex {importlib.metadata.version('bbcodex')}\n"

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

    def test_stdin_to_stdout(self) -> None:
        """Convert BBCode from stdin to stdout."""
        result = runner.invoke(app, ["convert"], input="[b]hello[/b]")
        assert result.exit_code == 0
        assert "**hello**" in result.output

    def test_no_escape_copies_text(self) -> None:
        """Leave plain text unescaped with ``--no-escape``."""
        result = runner.invoke(app, ["convert", "--no-escape"], input="*a*")
        assert (result.exit_code, result.output) == (0, "*a*")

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
        config_dir = tmp_path / "bbcodex"
        config_dir.mkdir()
        (config_dir / "config.toml").write_text(config, encoding="utf-8")
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        result = runner.invoke(app, ["convert", *flags], input="*a*")
        assert (result.exit_code, result.output) == (0, expected)

    def test_escape_config_must_be_a_boolean(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Reject an ``escape`` setting that is not a boolean, naming the key."""
        config_dir = tmp_path / "bbcodex"
        config_dir.mkdir()
        (config_dir / "config.toml").write_text('escape = "no"\n', encoding="utf-8")
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        result = runner.invoke(app, ["convert"], input="*a*")
        assert result.exit_code == 1
        assert "'escape' must be a boolean, got str 'no'" in result.output

    def test_file_to_stdout(self, tmp_path: Path) -> None:
        """Convert BBCode from a file to stdout."""
        src = tmp_path / "input.txt"
        src.write_text("[i]world[/i]", encoding="utf-8")
        result = runner.invoke(app, ["convert", str(src)])
        assert result.exit_code == 0
        assert "*world*" in result.output

    def test_output_flag(self, tmp_path: Path) -> None:
        """Write converted output to a file with ``--output``."""
        src = tmp_path / "input.txt"
        dst = tmp_path / "output.md"
        src.write_text("[b]test[/b]", encoding="utf-8")
        result = runner.invoke(app, ["convert", str(src), "-o", str(dst)])
        assert result.exit_code == 0
        assert dst.read_text(encoding="utf-8") == "**test**"
        assert "\u2713" in result.output
        assert f"Wrote {dst}" in result.output

    def test_stdout_no_success_message(self) -> None:
        """No success message when writing to stdout (no ``-o``)."""
        result = runner.invoke(app, ["convert"], input="[b]hello[/b]")
        assert result.exit_code == 0
        assert "\u2713" not in result.output
        assert "Wrote" not in result.output

    def test_profile_flag(self) -> None:
        """Convert with an explicit ``--profile``."""
        result = runner.invoke(
            app, ["convert", "--profile", "phpbb"], input="[b]hi[/b]"
        )
        assert result.exit_code == 0
        assert "**hi**" in result.output

    def test_preset_flag(self) -> None:
        """Convert with an explicit ``--preset``."""
        result = runner.invoke(
            app, ["convert", "--preset", "reddit"], input="[b]hi[/b]"
        )
        assert result.exit_code == 0
        assert "**hi**" in result.output

    def test_unknown_tags_flag(self) -> None:
        """Convert with ``--unknown-tags strip``."""
        result = runner.invoke(
            app,
            ["convert", "--unknown-tags", "strip"],
            input="[custom]text[/custom]",
        )
        assert result.exit_code == 0
        assert "text" in result.output

    def test_missing_file_exits_1(self, tmp_path: Path) -> None:
        """Exit 1 with clean error when input file does not exist."""
        missing = tmp_path / "nope.txt"
        result = runner.invoke(app, ["convert", str(missing)])
        assert result.exit_code == 1
        assert "Error" in result.output
        assert "Traceback" not in result.output

    def test_bad_profile_exits_1(self) -> None:
        """Exit 1 when profile is not found."""
        result = runner.invoke(
            app, ["convert", "--profile", "nonexistent"], input="[b]x[/b]"
        )
        assert result.exit_code == 1


class TestValidate:
    """Test the ``validate`` command."""

    def test_unknown_tags_error_reports_issue(self) -> None:
        """Report an unknown tag as an issue with ``--unknown-tags error``."""
        result = runner.invoke(
            app, ["validate", "--unknown-tags", "error"], input="[zzz]q[/zzz]"
        )
        assert result.exit_code == 1
        assert "Unknown tag" in result.output
        assert "1 issue found" in result.output

    def test_unknown_tags_ignored_by_default(self) -> None:
        """Ignore unknown tags when no strategy is chosen."""
        result = runner.invoke(app, ["validate"], input="[zzz]q[/zzz]")
        assert result.exit_code == 0
        assert "No issues found" in result.output

    @pytest.mark.parametrize("value", ["passthrough", "strip"])
    def test_unknown_tags_non_error_values_ignore_them(self, value: str) -> None:
        """Ignore unknown tags with ``passthrough`` and ``strip``."""
        result = runner.invoke(
            app, ["validate", "--unknown-tags", value], input="[zzz]q[/zzz]"
        )
        assert result.exit_code == 0
        assert "No issues found" in result.output

    @pytest.mark.parametrize("command", ["convert", "validate"])
    def test_unknown_tags_empty_value_exits_1(self, command: str) -> None:
        """Reject an explicitly empty ``--unknown-tags`` value."""
        result = runner.invoke(
            app, [command, "--unknown-tags", ""], input="[zzz]q[/zzz]"
        )
        assert result.exit_code == 1
        assert "Invalid unknown_tags value: ''" in result.output

    def test_help_lists_unknown_tags(self) -> None:
        """List ``--unknown-tags`` in the ``validate`` help."""
        result = runner.invoke(app, ["validate", "--help"])
        assert result.exit_code == 0
        plain = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
        assert "--unknown-tags" in plain

    def test_unknown_tags_invalid_value_exits_1(self) -> None:
        """Exit 1 when ``--unknown-tags`` receives an invalid value."""
        result = runner.invoke(
            app, ["validate", "--unknown-tags", "bogus"], input="[zzz]q[/zzz]"
        )
        assert result.exit_code == 1
        assert "Invalid unknown_tags value: 'bogus'" in result.output

    def test_unknown_tags_flag_overrides_profile_and_config(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Let the flag win over the profile's and the config's setting."""
        config_dir = tmp_path / "config" / "bbcodex"
        config_dir.mkdir(parents=True)
        (config_dir / "config.toml").write_text(
            'unknown_tags = "error"\n', encoding="utf-8"
        )
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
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
        assert result.exit_code == 0, result.output
        assert "No issues found" in result.output

    def test_valid_input_exits_0(self) -> None:
        """Exit 0 for valid BBCode."""
        result = runner.invoke(app, ["validate"], input="[b]hello[/b]")
        assert result.exit_code == 0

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
        ],
        ids=["unclosed", "orphan", "two-unclosed"],
    )
    def test_issue_names_its_tag(self, source: str, lines: list[str]) -> None:
        """Name the tag after the message of each issue."""
        result = runner.invoke(app, ["validate"], input=source)
        assert result.output.splitlines()[: len(lines)] == lines

    def test_valid_input_shows_success(self) -> None:
        """Show success message for valid BBCode."""
        result = runner.invoke(app, ["validate"], input="[b]hello[/b]")
        assert "\u2713" in result.output
        assert "No issues found" in result.output

    def test_invalid_input_exits_1(self) -> None:
        """Exit 1 for BBCode with structural issues."""
        result = runner.invoke(app, ["validate"], input="[b]unclosed")
        assert result.exit_code == 1

    def test_invalid_input_shows_diagnostics(self) -> None:
        """Show diagnostic lines and issue count for invalid BBCode."""
        result = runner.invoke(app, ["validate"], input="[b]unclosed")
        assert "\u2717" in result.output
        assert "Unclosed tag" in result.output
        assert "issue found" in result.output or "issues found" in result.output

    def test_profile_flag(self) -> None:
        """Accept ``--profile`` flag."""
        result = runner.invoke(
            app, ["validate", "--profile", "phpbb"], input="[b]ok[/b]"
        )
        assert result.exit_code == 0

    def test_file_input(self, tmp_path: Path) -> None:
        """Validate a file argument."""
        src = tmp_path / "test.bbcode"
        src.write_text("[b]hello[/b]", encoding="utf-8")
        result = runner.invoke(app, ["validate", str(src)])
        assert result.exit_code == 0

    def test_diagnostics_show_filename(self, tmp_path: Path) -> None:
        """Show filename in diagnostics when validating a file."""
        src = tmp_path / "broken.bbcode"
        src.write_text("[b]unclosed", encoding="utf-8")
        result = runner.invoke(app, ["validate", str(src)])
        assert result.exit_code == 1
        assert "broken.bbcode" in result.output

    def test_verbose_shows_source_line(self) -> None:
        """Show source line text when ``--verbose`` is passed."""
        result = runner.invoke(app, ["validate", "--verbose"], input="[b]unclosed")
        assert result.exit_code == 1
        assert "[b]unclosed" in result.output

    def test_verbose_multiline_shows_correct_line(self) -> None:
        """Show correct source line for each issue in multi-line input."""
        result = runner.invoke(app, ["validate", "-v"], input="[b]first\n[i]second")
        assert result.exit_code == 1
        assert "[b]first" in result.output
        assert "[i]second" in result.output

    def test_no_verbose_hides_source_line(self) -> None:
        """Omit source line text without ``--verbose``."""
        result = runner.invoke(app, ["validate"], input="[b]unclosed")
        assert result.exit_code == 1
        assert "[b]unclosed" not in result.output


class TestFix:
    """Test the ``fix`` command."""

    def test_fix_stdin_to_stdout(self) -> None:
        """Fix BBCode from stdin and write to stdout."""
        result = runner.invoke(app, ["fix"], input="[b]unclosed")
        assert result.exit_code == 0
        assert "[b]unclosed[/b]" in result.output

    def test_fix_output_flag(self, tmp_path: Path) -> None:
        """Write fixed output to a file with ``--output``."""
        dst = tmp_path / "fixed.txt"
        result = runner.invoke(app, ["fix", "-o", str(dst)], input="[b]unclosed")
        assert result.exit_code == 0
        assert "[b]unclosed[/b]" in dst.read_text(encoding="utf-8")

    def test_fix_inplace(self, tmp_path: Path) -> None:
        """Fix a file in place with ``--inplace``."""
        src = tmp_path / "input.txt"
        src.write_text("[b]unclosed", encoding="utf-8")
        result = runner.invoke(app, ["fix", str(src), "--inplace"])
        assert result.exit_code == 0
        assert "[b]unclosed[/b]" in src.read_text(encoding="utf-8")

    def test_inplace_without_file_errors(self) -> None:
        """Exit 1 when ``--inplace`` is used without a FILE argument."""
        result = runner.invoke(app, ["fix", "--inplace"], input="[b]x")
        assert result.exit_code == 1
        assert "requires a FILE" in result.output

    def test_inplace_with_output_errors(self, tmp_path: Path) -> None:
        """Exit 1 when both ``--inplace`` and ``--output`` are given."""
        src = tmp_path / "input.txt"
        src.write_text("[b]x", encoding="utf-8")
        dst = tmp_path / "output.txt"
        result = runner.invoke(app, ["fix", str(src), "--inplace", "-o", str(dst)])
        assert result.exit_code == 1
        assert "mutually exclusive" in result.output

    def test_valid_input_no_changes(self) -> None:
        """Show no-issues message for valid BBCode."""
        result = runner.invoke(app, ["fix"], input="[b]ok[/b]")
        assert result.exit_code == 0
        assert "No issues found" in result.output

    def test_fix_shows_count(self) -> None:
        """Show number of fixed issues."""
        result = runner.invoke(app, ["fix"], input="[b]unclosed")
        assert result.exit_code == 0
        assert "Fixed" in result.output

    def test_inplace_keeps_the_regex_markup_of_the_file(self, tmp_path: Path) -> None:
        """Fix a file with a list in place and leave the list as BBCode."""
        src = tmp_path / "input.txt"
        src.write_text("[list]\n[*]a\n[/list]\n[b]x", encoding="utf-8")
        result = runner.invoke(app, ["fix", str(src), "--inplace"])
        assert result.exit_code == 0
        assert "Fixed 1 issue" in result.output
        assert src.read_text(encoding="utf-8") == "[list]\n[*]a\n[/list]\n[b]x[/b]"

    def test_inplace_leaves_a_file_with_only_an_orphan_as_it_is(
        self, tmp_path: Path
    ) -> None:
        """Report an orphan after a list as not fixable, and keep the file."""
        src = tmp_path / "input.txt"
        text = "[list][b][/list][/b]"
        src.write_text(text, encoding="utf-8")
        result = runner.invoke(app, ["fix", str(src), "--inplace"])
        assert result.exit_code == 0
        assert "1 issue found (not auto-fixable)" in result.output
        assert src.read_text(encoding="utf-8") == text


class TestProfilesList:
    """Test the ``profiles list`` command."""

    def test_lists_builtin_profiles(self) -> None:
        """List all built-in profiles."""
        result = runner.invoke(app, ["profiles", "list"])
        assert result.exit_code == 0
        assert "common" in result.output
        assert "phpbb" in result.output
        assert "xenforo" in result.output

    def test_lists_builtin_presets(self) -> None:
        """List all built-in presets."""
        result = runner.invoke(app, ["profiles", "list"])
        assert result.exit_code == 0
        assert "gfm" in result.output
        assert "commonmark" in result.output
        assert "reddit" in result.output

    def test_shows_section_headers(self) -> None:
        """Show PROFILES and PRESETS section headers."""
        result = runner.invoke(app, ["profiles", "list"])
        assert "PROFILES" in result.output
        assert "PRESETS" in result.output

    def test_shows_default_marker(self) -> None:
        """Mark default profile and preset with ``(default)``."""
        result = runner.invoke(app, ["profiles", "list"])
        assert "(default)" in result.output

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
        assert "myprofile" in result.output
        assert "My custom profile" in result.output


class TestProfilesShow:
    """Test the ``profiles show`` command."""

    def test_shows_profile_name(self) -> None:
        """Show the profile name in output."""
        result = runner.invoke(app, ["profiles", "show", "common"])
        assert result.exit_code == 0
        assert "common" in result.output

    def test_shows_tags(self) -> None:
        """Show resolved tags for a profile."""
        result = runner.invoke(app, ["profiles", "show", "common"])
        assert result.exit_code == 0
        assert "template" in result.output

    def test_shows_layers_chain(self) -> None:
        """Show layers chain for a profile with layers."""
        result = runner.invoke(app, ["profiles", "show", "phpbb"])
        assert result.exit_code == 0
        assert "common" in result.output

    def test_unknown_profile_errors(self) -> None:
        """Exit 1 for an unknown profile name."""
        result = runner.invoke(app, ["profiles", "show", "nonexistent"])
        assert result.exit_code == 1
        assert "Error" in result.output

    def test_shows_unknown_tags_setting(self) -> None:
        """Show the unknown_tags setting."""
        result = runner.invoke(app, ["profiles", "show", "common"])
        assert "Unknown tags" in result.output

    def test_shows_effective_unknown_tags(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Show the value that applies: the profile's own, else config.toml."""
        config_dir = tmp_path / "config" / "bbcodex"
        config_dir.mkdir(parents=True)
        (config_dir / "config.toml").write_text(
            'unknown_tags = "strip"\n', encoding="utf-8"
        )
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
        (tmp_path / "plain.toml").write_text("", encoding="utf-8")
        (tmp_path / "strict.toml").write_text(
            'unknown_tags = "error"\n', encoding="utf-8"
        )

        def shown(name: str) -> str:
            result = runner.invoke(
                app, ["profiles", "show", name, "--profile-dir", str(tmp_path)]
            )
            assert result.exit_code == 0, result.output
            return result.output

        assert "Unknown tags: strip" in shown("plain")
        assert "Unknown tags: error" in shown("strict")

    def test_shows_preset(self) -> None:
        """Show a preset by name."""
        result = runner.invoke(app, ["profiles", "show", "gfm"])
        assert result.exit_code == 0
        assert "gfm" in result.output

    def test_shows_preset_specific_tags(self) -> None:
        """Show preset-specific role mappings without profile overrides."""
        result = runner.invoke(app, ["profiles", "show", "reddit"])
        assert result.exit_code == 0
        assert ">!" in result.output
        assert "spoiler" in result.output

    def test_shows_role_column_with_bound_template(self) -> None:
        """Show each role tag's role and the preset's rendering of it."""
        result = runner.invoke(app, ["profiles", "show", "common"])
        assert result.exit_code == 0
        assert "Role" in result.output
        sup_line = next(
            line for line in result.output.splitlines() if line.startswith("sup ")
        )
        assert "superscript" in sup_line
        assert "<sup>{content}</sup>" in sup_line
        assert "rendered with preset: gfm" in result.output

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
        assert "Default preset: reddit" in result.output
        assert "^({content})" in result.output


class TestConfig:
    """Test user configuration handling."""

    def test_default_profile_from_config(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Use ``default_profile`` from config.toml."""
        config_dir = tmp_path / "bbcodex"
        config_dir.mkdir()
        config_file = config_dir / "config.toml"
        config_file.write_text('default_profile = "phpbb"\n', encoding="utf-8")
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        result = runner.invoke(app, ["convert"], input="[b]hi[/b]")
        assert result.exit_code == 0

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
        config_dir = tmp_path / "bbcodex"
        config_dir.mkdir()
        (config_dir / "config.toml").write_text(f"{setting}\n", encoding="utf-8")
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        result = runner.invoke(app, args, input="[b]hi[/b]")
        assert result.exit_code == 1
        assert isinstance(result.exception, SystemExit)
        assert message in " ".join(result.output.split())
        assert str(config_dir / "config.toml") in result.output.replace("\n", "")

    @pytest.mark.parametrize("args", _CONFIG_COMMANDS, ids=" ".join)
    def test_malformed_config_exits_1(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str]
    ) -> None:
        """Report a config file that is not valid TOML, naming the file."""
        config_dir = tmp_path / "bbcodex"
        config_dir.mkdir()
        (config_dir / "config.toml").write_text(
            "default_profile = \n", encoding="utf-8"
        )
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        result = runner.invoke(app, args, input="[b]hi[/b]")
        assert result.exit_code == 1
        assert isinstance(result.exception, SystemExit)
        assert str(config_dir / "config.toml") in result.output.replace("\n", "")
        assert "line 1" in " ".join(result.output.split())

    def test_cli_flag_overrides_config(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """CLI flag takes precedence over config.toml setting."""
        config_dir = tmp_path / "bbcodex"
        config_dir.mkdir()
        config_file = config_dir / "config.toml"
        config_file.write_text('default_profile = "phpbb"\n', encoding="utf-8")
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        result = runner.invoke(
            app, ["convert", "--profile", "common"], input="[b]hi[/b]"
        )
        assert result.exit_code == 0

    def test_preset_precedence(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Choose ``--preset``, then profile default, then config, then gfm."""
        config_dir = tmp_path / "config" / "bbcodex"
        config_dir.mkdir(parents=True)
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
        profiles = tmp_path / "profiles"
        profiles.mkdir()
        role_tag = '[tags.sup]\nrole = "superscript"\n'
        (profiles / "plain.toml").write_text(role_tag, encoding="utf-8")
        (profiles / "redditish.toml").write_text(
            f'markdown_preset = "reddit"\n\n{role_tag}', encoding="utf-8"
        )

        def convert(*args: str) -> str:
            result = runner.invoke(
                app,
                ["convert", "--profile-dir", str(profiles), *args],
                input="[sup]2[/sup]",
            )
            assert result.exit_code == 0, result.output
            return result.output

        assert convert("--profile", "plain") == "<sup>2</sup>"
        (config_dir / "config.toml").write_text(
            'default_preset = "reddit"\n', encoding="utf-8"
        )
        assert convert("--profile", "plain") == "^(2)"
        (config_dir / "config.toml").write_text(
            'default_preset = "gfm"\n', encoding="utf-8"
        )
        assert convert("--profile", "redditish") == "^(2)"
        assert convert("--profile", "redditish", "--preset", "gfm") == "<sup>2</sup>"

    def test_unknown_tags_precedence(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Choose flag, then profile setting, then config, then default."""
        config_dir = tmp_path / "config" / "bbcodex"
        config_dir.mkdir(parents=True)
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
        profiles = tmp_path / "profiles"
        profiles.mkdir()
        (profiles / "plain.toml").write_text("", encoding="utf-8")
        (profiles / "stripper.toml").write_text(
            'unknown_tags = "strip"\n', encoding="utf-8"
        )

        def convert(*args: str) -> str:
            result = runner.invoke(
                app,
                ["convert", "--profile-dir", str(profiles), *args],
                input="[zzz]q[/zzz]",
            )
            assert result.exit_code == 0, result.output
            return result.output

        assert convert("--profile", "plain") == r"\[zzz\]q\[/zzz\]"
        (config_dir / "config.toml").write_text(
            'unknown_tags = "strip"\n', encoding="utf-8"
        )
        assert convert("--profile", "plain") == "q"
        (config_dir / "config.toml").write_text(
            'unknown_tags = "passthrough"\n', encoding="utf-8"
        )
        assert convert("--profile", "stripper") == "q"
        assert (
            convert("--profile", "stripper", "--unknown-tags", "passthrough")
            == r"\[zzz\]q\[/zzz\]"
        )

    def test_profile_unknown_tags_honoured_by_validate(self, tmp_path: Path) -> None:
        """Apply a profile's ``unknown_tags = "error"`` when validating."""
        (tmp_path / "strict.toml").write_text(
            'unknown_tags = "error"\n', encoding="utf-8"
        )
        result = runner.invoke(
            app,
            ["validate", "--profile", "strict", "--profile-dir", str(tmp_path)],
            input="[zzz]q[/zzz]",
        )
        assert result.exit_code == 1
        assert "Unknown tag" in result.output

    def test_profile_unknown_tags_honoured_by_fix(self, tmp_path: Path) -> None:
        """Apply a profile's ``unknown_tags = "error"`` when fixing."""
        (tmp_path / "strict.toml").write_text(
            'unknown_tags = "error"\n', encoding="utf-8"
        )
        (tmp_path / "lax.toml").write_text("", encoding="utf-8")

        def fix(profile: str) -> str:
            result = runner.invoke(
                app,
                ["fix", "--profile", profile, "--profile-dir", str(tmp_path)],
                input="[zzz]q[/zzz]",
            )
            assert result.exit_code == 0, result.output
            return result.output

        assert "1 issue found (not auto-fixable)" in fix("strict")
        assert "No issues found" in fix("lax")

    def test_invalid_config_unknown_tags_rejected_despite_profile_setting(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Reject an invalid config value even when the profile sets its own."""
        config_dir = tmp_path / "config" / "bbcodex"
        config_dir.mkdir(parents=True)
        (config_dir / "config.toml").write_text(
            'unknown_tags = "bogus"\n', encoding="utf-8"
        )
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
        (tmp_path / "stripper.toml").write_text(
            'unknown_tags = "strip"\n', encoding="utf-8"
        )
        result = runner.invoke(
            app,
            ["convert", "--profile", "stripper", "--profile-dir", str(tmp_path)],
            input="[zzz]q[/zzz]",
        )
        assert result.exit_code == 1
        assert "Invalid unknown_tags value: 'bogus'" in result.output

    def test_missing_config_uses_defaults(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Use hardcoded defaults when config.toml is absent."""
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        result = runner.invoke(app, ["convert"], input="[b]hi[/b]")
        assert result.exit_code == 0
        assert "**hi**" in result.output


class TestErrorPaths:
    """Test error paths for uncovered CLI branches."""

    def test_invalid_unknown_tags_value(self) -> None:
        """Exit 1 when ``--unknown-tags`` receives an invalid value."""
        result = runner.invoke(
            app, ["convert", "--unknown-tags", "bogus"], input="[b]x[/b]"
        )
        assert result.exit_code == 1
        assert "Invalid unknown_tags value" in result.output

    def test_layer_with_unsupported_keys_exits_1(self, tmp_path: Path) -> None:
        """Exit 1 with a one-line error when a layer sets profile-only keys."""
        (tmp_path / "bad_layer.toml").write_text(
            'exclude_tags = ["b"]\n', encoding="utf-8"
        )
        (tmp_path / "child.toml").write_text(
            'layers = ["bad_layer"]\n', encoding="utf-8"
        )
        for command in ("convert", "validate", "fix"):
            result = runner.invoke(
                app,
                [command, "--profile", "child", "--profile-dir", str(tmp_path)],
                input="[b]x[/b]",
            )
            assert result.exit_code == 1, command
            assert "Error" in result.output
            assert "unsupported top-level keys" in result.output
            assert "Traceback" not in result.output

    def test_show_layer_with_unsupported_keys_exits_1(self, tmp_path: Path) -> None:
        """Exit 1 with a one-line error when ``profiles show`` hits a bad layer."""
        (tmp_path / "bad_layer.toml").write_text(
            'unknown_tags = "strip"\n', encoding="utf-8"
        )
        (tmp_path / "child.toml").write_text(
            'layers = ["bad_layer"]\n', encoding="utf-8"
        )
        result = runner.invoke(
            app, ["profiles", "show", "child", "--profile-dir", str(tmp_path)]
        )
        assert result.exit_code == 1
        assert isinstance(result.exception, SystemExit)
        assert "unsupported top-level keys" in result.output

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
        assert result.exit_code == 1
        assert isinstance(result.exception, SystemExit)
        assert "Error" in result.output

    def test_show_malformed_profile_exits_1(self, tmp_path: Path) -> None:
        """Exit 1 with a one-line error when a profile is not valid TOML."""
        (tmp_path / "broken.toml").write_text("unknown_tags = \n", encoding="utf-8")
        result = runner.invoke(
            app, ["profiles", "show", "broken", "--profile-dir", str(tmp_path)]
        )
        assert result.exit_code == 1
        assert isinstance(result.exception, SystemExit)
        assert "Error" in result.output

    def test_show_non_string_layer_exits_1(self, tmp_path: Path) -> None:
        """Exit 1 with a one-line error when a layer name is not a string."""
        (tmp_path / "odd.toml").write_text("layers = [1]\n", encoding="utf-8")
        result = runner.invoke(
            app, ["profiles", "show", "odd", "--profile-dir", str(tmp_path)]
        )
        assert result.exit_code == 1
        assert isinstance(result.exception, SystemExit)
        assert "Error" in result.output

    def test_validate_bad_profile(self) -> None:
        """Exit 1 when ``validate`` receives a nonexistent profile."""
        result = runner.invoke(
            app, ["validate", "--profile", "nonexistent"], input="[b]x[/b]"
        )
        assert result.exit_code == 1
        assert "Error" in result.output

    def test_fix_bad_profile(self) -> None:
        """Exit 1 when ``fix`` receives a nonexistent profile."""
        result = runner.invoke(
            app, ["fix", "--profile", "nonexistent"], input="[b]x[/b]"
        )
        assert result.exit_code == 1
        assert "Error" in result.output


class TestCompletion:
    """Test shell completion callbacks."""

    def test_complete_profile_returns_builtin_names(self) -> None:
        """Return built-in profile names."""
        results = _complete_profile()
        assert "common" in results
        assert "phpbb" in results
        assert "xenforo" in results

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

        results = _complete_profile()
        assert "myprofile" in results
        assert "common" in results

    def test_complete_preset_returns_builtin_names(self) -> None:
        """Return built-in preset names."""
        results = _complete_preset()
        assert "gfm" in results
        assert "commonmark" in results
        assert "reddit" in results

    def test_complete_profile_with_nonexistent_config_dir(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Return builtins when user config directory does not exist."""
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "nonexistent"))

        results = _complete_profile()
        assert isinstance(results, list)
        assert "common" in results

    def test_complete_profile_returns_empty_on_oserror(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Return empty list when profile discovery raises OSError."""

        def raise_oserror(dirs: list[Path], kind: str) -> dict[str, Path]:
            raise OSError("simulated filesystem error")

        monkeypatch.setattr(bbcodex.cli, "_discover_toml_files", raise_oserror)

        results = _complete_profile()
        assert results == []

    def test_complete_preset_returns_empty_on_oserror(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Return empty list when preset discovery raises OSError."""

        def raise_oserror(dirs: list[Path], kind: str) -> dict[str, Path]:
            raise OSError("simulated filesystem error")

        monkeypatch.setattr(bbcodex.cli, "_discover_toml_files", raise_oserror)

        results = _complete_preset()
        assert results == []


class TestNoColor:
    """Test NO_COLOR behavior."""

    def test_no_ansi_codes_with_no_color(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Suppress ANSI escape codes when NO_COLOR is set."""
        monkeypatch.setenv("NO_COLOR", "1")
        result = runner.invoke(app, ["profiles", "list"])
        assert result.exit_code == 0
        assert "\x1b[" not in result.output
