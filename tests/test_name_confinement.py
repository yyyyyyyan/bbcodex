"""Test that profile, preset, and layer names stay inside their directories."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from typer.testing import CliRunner

from bbcodex import BBCode, InvalidNameError, ProfileNotFoundError
from bbcodex.cli import _complete_preset, _complete_profile, app
from bbcodex.profiles import is_valid_name, load_preset, load_profile

if TYPE_CHECKING:
    from pathlib import Path

    from typer.testing import Result

runner = CliRunner()

_LEAK = 'description = "outside"\n\n[tags.leak]\ntemplate = "LEAKED {content}"\n'
_PRESET_LEAK = (
    'description = "outside"\n\n[roles.bold]\ntemplate = "LEAKED {content}"\n'
)

ATTACK_NAMES = [
    "../secret",
    "../../secret",
    "..",
    ".",
    ".hidden",
    "sub/secret",
    "sub\\secret",
    "..\\secret",
    "./secret",
    "secret/",
    "..%2fsecret",
    "%2e%2e/secret",
    "..%5csecret",
    "C:secret",
    "C:\\secret",
    "C:/secret",
    "name:stream",
    "se\x00cret",
    "secret\n",
    "a\u200bb",
    "a\x1fb",
    chr(0xFF0E) * 2 + "/secret",
    chr(0x2025) + "/secret",
    chr(0x2024) * 2 + "/secret",
    "nul",
    "NUL",
    "con.v3",
    "COM1",
    "lpt9",
    "",
]
_ATTACK_IDS = [ascii(name) for name in ATTACK_NAMES]
VALID_NAMES = [
    "phpbb.v3",
    "f" + chr(0xF3) + "rum",
    "My-profile_2",
    "v1.2.3",
    chr(0x5E16) + chr(0x5B50),
]
_REJECTION = (
    "Invalid {kind} name {name!r}: a name must not be empty, start with '.', "
    "contain '/', '\\' or ':' or a control character, or be a Windows device "
    "name such as 'nul'"
)


@pytest.fixture(autouse=True)
def _isolated_user_config(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Point the CLI at an empty config directory instead of the real one."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path_factory.mktemp("xdg")))


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    """Lay out a profile directory and, beside it, files that must stay unreachable.

    :param tmp_path: The temporary directory.
    :returns: The profile directory.
    """
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    (tmp_path / "secret.toml").write_text(_LEAK, encoding="utf-8")
    (tmp_path / "secret_preset.toml").write_text(_PRESET_LEAK, encoding="utf-8")
    return profiles


class TestIsValidName:
    """Test the rule that decides which names are plain names."""

    @pytest.mark.parametrize("name", ATTACK_NAMES, ids=_ATTACK_IDS)
    def test_attack_is_not_a_plain_name(self, name: str) -> None:
        """Reject every name that could escape or stand for a special file."""
        assert not is_valid_name(name)

    @pytest.mark.parametrize("name", VALID_NAMES, ids=[ascii(n) for n in VALID_NAMES])
    def test_plain_name_is_accepted(self, name: str) -> None:
        """Accept letters in any script, digits, dots, underscores and hyphens."""
        assert is_valid_name(name)


class TestProfileNames:
    """Test the name given to ``BBCode(profile=...)`` and ``load_profile``."""

    @pytest.mark.parametrize("name", ATTACK_NAMES, ids=_ATTACK_IDS)
    def test_load_profile_rejects_name(self, outside: Path, name: str) -> None:
        """Reject a name that is not a plain name."""
        with pytest.raises(InvalidNameError) as caught:
            load_profile(name, [outside])
        assert caught.value.name == name
        assert caught.value.kind == "profile"

    @pytest.mark.parametrize("name", ATTACK_NAMES, ids=_ATTACK_IDS)
    def test_constructor_rejects_name(self, outside: Path, name: str) -> None:
        """Reject the name through the public constructor, even an empty one."""
        with pytest.raises(InvalidNameError) as caught:
            BBCode(profile=name, profile_dirs=[outside])
        assert caught.value.name == name

    def test_absolute_path_is_rejected(self, outside: Path) -> None:
        """Reject an absolute path that would load a file outside the directories."""
        absolute = str(outside.parent / "secret")
        with pytest.raises(InvalidNameError) as caught:
            BBCode(profile=absolute, profile_dirs=[outside])
        assert caught.value.name == absolute

    def test_escape_would_have_loaded_the_file(self, outside: Path) -> None:
        """Confirm the outside file is a valid profile, so a rejection is the guard."""
        profile = load_profile("secret", [outside.parent])
        assert "leak" in profile.tags

    def test_message_names_the_kind_value_and_rule(self, outside: Path) -> None:
        """Quote the rejected name and say which names are allowed."""
        with pytest.raises(InvalidNameError) as caught:
            load_profile("../secret", [outside])
        assert str(caught.value) == _REJECTION.format(kind="profile", name="../secret")

    @pytest.mark.parametrize("name", VALID_NAMES, ids=[ascii(n) for n in VALID_NAMES])
    def test_plain_names_load(self, outside: Path, name: str) -> None:
        """Load a profile whose name uses dots, accents or other scripts."""
        (outside / f"{name}.toml").write_text('layers = ["common"]\n', encoding="utf-8")
        bb = BBCode(profile=name, profile_dirs=[outside])
        assert bb.convert("[b]x[/b]") == "**x**"

    def test_missing_plain_name_is_still_not_found(self, outside: Path) -> None:
        """Keep reporting a well-formed but absent profile as not found."""
        with pytest.raises(ProfileNotFoundError, match="Profile not found: nope"):
            load_profile("nope", [outside])

    def test_symlink_in_a_profile_directory_is_followed(self, outside: Path) -> None:
        """Trust the profile directories: a link inside one is followed."""
        (outside / "link.toml").symlink_to(outside.parent / "secret.toml")
        assert "leak" in load_profile("link", [outside]).tags


class TestLayerNames:
    """Test the names in a profile's ``layers`` list."""

    @pytest.mark.parametrize("name", ATTACK_NAMES, ids=_ATTACK_IDS)
    def test_profile_layer_is_rejected(self, outside: Path, name: str) -> None:
        """Reject a layer name that is not a plain name."""
        (outside / "child.toml").write_text(
            f"layers = [{json.dumps(name)}]\n", encoding="utf-8"
        )
        with pytest.raises(InvalidNameError) as caught:
            load_profile("child", [outside])
        assert caught.value.name == name
        assert caught.value.kind == "layer"

    def test_absolute_layer_is_rejected(self, outside: Path) -> None:
        """Reject an absolute layer path."""
        absolute = str(outside.parent / "secret")
        (outside / "child.toml").write_text(
            f"layers = [{json.dumps(absolute)}]\n", encoding="utf-8"
        )
        with pytest.raises(InvalidNameError) as caught:
            load_profile("child", [outside])
        assert caught.value.name == absolute

    def test_nested_layer_is_rejected(self, outside: Path) -> None:
        """Reject a bad name in a layer that an earlier layer pulls in."""
        (outside / "middle.toml").write_text(
            'layers = ["../secret"]\n', encoding="utf-8"
        )
        (outside / "child.toml").write_text('layers = ["middle"]\n', encoding="utf-8")
        with pytest.raises(InvalidNameError) as caught:
            load_profile("child", [outside])
        assert caught.value.name == "../secret"

    @pytest.mark.parametrize("name", VALID_NAMES, ids=[ascii(n) for n in VALID_NAMES])
    def test_plain_layer_names_load(self, outside: Path, name: str) -> None:
        """Load a layer whose name uses dots, accents or other scripts."""
        (outside / f"{name}.toml").write_text(_LEAK, encoding="utf-8")
        (outside / "child.toml").write_text(
            f"layers = [{json.dumps(name)}]\n", encoding="utf-8"
        )
        assert "leak" in load_profile("child", [outside]).tags


class TestPresetNames:
    """Test the preset name from ``preset=`` and from ``markdown_preset``."""

    @pytest.mark.parametrize("name", ATTACK_NAMES, ids=_ATTACK_IDS)
    def test_load_preset_rejects_name(self, name: str) -> None:
        """Reject a preset name that is not a plain name."""
        with pytest.raises(InvalidNameError) as caught:
            load_preset(name)
        assert caught.value.name == name
        assert caught.value.kind == "preset"

    @pytest.mark.parametrize("name", ATTACK_NAMES, ids=_ATTACK_IDS)
    def test_constructor_rejects_preset(self, name: str) -> None:
        """Reject the preset through the public constructor, even an empty one."""
        with pytest.raises(InvalidNameError) as caught:
            BBCode(preset=name)
        assert caught.value.name == name

    def test_absolute_preset_is_rejected(self, outside: Path) -> None:
        """Reject an absolute path that would load a preset outside the package."""
        absolute = str(outside.parent / "secret_preset")
        with pytest.raises(InvalidNameError) as caught:
            BBCode(preset=absolute)
        assert caught.value.name == absolute

    @pytest.mark.parametrize(
        "name", ["../../../../../../etc/passwd", "", "sub/x", "x:y"]
    )
    def test_markdown_preset_is_rejected(self, outside: Path, name: str) -> None:
        """Reject a profile whose ``markdown_preset`` is not a plain name."""
        (outside / "sneaky.toml").write_text(
            f'layers = ["common"]\nmarkdown_preset = {json.dumps(name)}\n',
            encoding="utf-8",
        )
        with pytest.raises(InvalidNameError) as caught:
            BBCode(profile="sneaky", profile_dirs=[outside])
        assert caught.value.name == name
        assert caught.value.kind == "preset"

    def test_absolute_markdown_preset_is_rejected(self, outside: Path) -> None:
        """Reject a ``markdown_preset`` that is an absolute path."""
        absolute = str(outside.parent / "secret_preset")
        (outside / "sneaky.toml").write_text(
            f'layers = ["common"]\nmarkdown_preset = {json.dumps(absolute)}\n',
            encoding="utf-8",
        )
        with pytest.raises(InvalidNameError) as caught:
            BBCode(profile="sneaky", profile_dirs=[outside])
        assert caught.value.name == absolute


class TestCommandLine:
    """Test the names that reach the CLI from flags and ``config.toml``."""

    @staticmethod
    def _assert_rejected(result: Result, kind: str) -> None:
        """Check for a one-line invalid-name error and no leaked content.

        :param result: The ``CliRunner`` result.
        :param kind: The kind of name the error must mention.
        """
        assert result.exit_code == 1
        assert isinstance(result.exception, SystemExit)
        output = " ".join(result.output.split())
        assert f"Invalid {kind} name" in output
        assert "LEAKED" not in output

    @pytest.mark.parametrize("command", ["convert", "validate", "fix"])
    @pytest.mark.parametrize("name", ["../secret", "sub/secret", "..%2fsecret", ""])
    def test_profile_flag_is_rejected(
        self, outside: Path, command: str, name: str
    ) -> None:
        """Reject a ``--profile`` that escapes the profile directory."""
        result = runner.invoke(
            app,
            [command, "--profile", name, "--profile-dir", str(outside)],
            input="[leak]x[/leak]",
        )
        self._assert_rejected(result, "profile")

    def test_absolute_profile_flag_is_rejected(self, outside: Path) -> None:
        """Reject an absolute ``--profile`` path."""
        result = runner.invoke(
            app,
            [
                "convert",
                "--profile",
                str(outside.parent / "secret"),
                "--profile-dir",
                str(outside),
            ],
            input="[leak]x[/leak]",
        )
        self._assert_rejected(result, "profile")

    @pytest.mark.parametrize("name", ["../secret_preset", "/etc/passwd", "a/b", ""])
    def test_preset_flag_is_rejected(self, name: str) -> None:
        """Reject a ``--preset`` that is not a plain name."""
        result = runner.invoke(app, ["convert", "--preset", name], input="[b]x[/b]")
        self._assert_rejected(result, "preset")

    @pytest.mark.parametrize("name", ["../secret", "sub/secret", "/etc/passwd"])
    def test_profiles_show_is_rejected(self, outside: Path, name: str) -> None:
        """Reject a ``profiles show`` argument that is not a plain name."""
        result = runner.invoke(
            app, ["profiles", "show", name, "--profile-dir", str(outside)]
        )
        self._assert_rejected(result, "profile")

    @pytest.mark.parametrize(
        ("setting", "args", "kind"),
        [
            ('default_profile = "../secret"', ["convert"], "profile"),
            ('default_profile = "../secret"', ["validate"], "profile"),
            ('default_profile = ""', ["convert"], "profile"),
            ('default_preset = "../secret_preset"', ["convert"], "preset"),
            ('default_preset = ""', ["convert"], "preset"),
            (
                'default_preset = "../secret_preset"',
                ["profiles", "show", "common"],
                "preset",
            ),
        ],
    )
    def test_config_file_is_rejected(
        self,
        outside: Path,
        monkeypatch: pytest.MonkeyPatch,
        setting: str,
        args: list[str],
        kind: str,
    ) -> None:
        """Reject a ``config.toml`` default that is not a plain name."""
        config_dir = outside.parent / "config" / "bbcodex"
        config_dir.mkdir(parents=True)
        (config_dir / "config.toml").write_text(f"{setting}\n", encoding="utf-8")
        monkeypatch.setenv("XDG_CONFIG_HOME", str(outside.parent / "config"))
        result = runner.invoke(
            app, [*args, "--profile-dir", str(outside)], input="[b]x[/b]"
        )
        self._assert_rejected(result, kind)

    def test_profile_with_bad_markdown_preset_is_rejected(self, outside: Path) -> None:
        """Reject a profile file whose ``markdown_preset`` escapes."""
        absolute = str(outside.parent / "secret_preset")
        (outside / "sneaky.toml").write_text(
            f'layers = ["common"]\nmarkdown_preset = {json.dumps(absolute)}\n',
            encoding="utf-8",
        )
        result = runner.invoke(
            app,
            ["convert", "--profile", "sneaky", "--profile-dir", str(outside)],
            input="[b]x[/b]",
        )
        self._assert_rejected(result, "preset")

    def test_profile_with_bad_layer_is_rejected(self, outside: Path) -> None:
        """Name the layer kind when a profile file has a bad layer name."""
        (outside / "sneaky.toml").write_text(
            'layers = ["../secret"]\n', encoding="utf-8"
        )
        result = runner.invoke(
            app,
            ["convert", "--profile", "sneaky", "--profile-dir", str(outside)],
            input="[b]x[/b]",
        )
        self._assert_rejected(result, "layer")

    def test_dotted_and_accented_profile_names_work(self, outside: Path) -> None:
        """Use a profile named with a dot and one named with an accent."""
        for name in ("phpbb.v3", "f" + chr(0xF3) + "rum"):
            (outside / f"{name}.toml").write_text(
                'layers = ["common"]\n', encoding="utf-8"
            )
            result = runner.invoke(
                app,
                ["convert", "--profile", name, "--profile-dir", str(outside)],
                input="[b]x[/b]",
            )
            assert result.exit_code == 0, name
            assert result.output == "**x**"


class TestSkippedFiles:
    """Test that a profile file with an unusable name is reported, not hidden."""

    @staticmethod
    def _write_files(directory: Path) -> None:
        """Create two usable profile files and three unusable ones.

        :param directory: The profile directory.
        """
        for name in ("phpbb.v3", "f" + chr(0xF3) + "rum", ".hidden", "nul", "a:b"):
            (directory / f"{name}.toml").write_text(
                'layers = ["common"]\n', encoding="utf-8"
            )

    def test_profiles_list_warns_once_per_skipped_file(self, outside: Path) -> None:
        """Print one warning line for each file left out of the listing."""
        self._write_files(outside)
        result = runner.invoke(app, ["profiles", "list", "--profile-dir", str(outside)])
        assert result.exit_code == 0
        compact = "".join(result.output.split())
        assert compact.count("Skipped") == 3
        assert compact.count("Invalidprofilename") == 3
        for name in (".hidden", "nul", "a:b"):
            assert compact.count(f"profiles/{name}.toml:") == 1
        assert "phpbb.v3" in result.output
        assert "f" + chr(0xF3) + "rum" in result.output

    def test_completion_warns_and_leaves_the_files_out(
        self,
        outside: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Report each skipped file on stderr and offer only usable names."""
        user_profiles = outside.parent / "config" / "bbcodex" / "profiles"
        user_profiles.mkdir(parents=True)
        self._write_files(user_profiles)
        monkeypatch.setenv("XDG_CONFIG_HOME", str(outside.parent / "config"))
        names = _complete_profile(None, [], "")
        compact = "".join(capsys.readouterr().err.split())
        assert compact.count("Skipped") == 3
        for name in (".hidden", "nul", "a:b"):
            assert compact.count(f"profiles/{name}.toml:") == 1
        assert "phpbb.v3" in names
        assert not {".hidden", "nul", "a:b"} & set(names)

    def test_preset_completion_is_quiet_for_the_built_in_presets(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Print no warning when every built-in preset has a plain name."""
        assert "gfm" in _complete_preset(None, [], "")
        assert capsys.readouterr().err == ""
