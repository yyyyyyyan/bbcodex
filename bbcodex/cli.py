"""Provide the command-line interface for bbcodex.

Expose subcommands for converting, validating, and fixing BBCode text,
as well as listing and inspecting profiles and presets.
"""

from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, cast, NoReturn, TYPE_CHECKING

try:
    import typer
    from rich.console import Console
    from rich.table import Table
    from rich.text import Text
except ImportError:
    raise SystemExit(
        "CLI requires extra dependencies.\nInstall with: pip install bbcodex[cli]"
    ) from None

import bbcodex
from bbcodex import BBCode
from bbcodex.exceptions import BBCodexError, InvalidNameError, ProfileNotFoundError
from bbcodex.profiles import (
    _builtin_presets_path,
    _builtin_profiles_path,
    _find_profile_file,
    is_valid_name,
    load_preset,
    load_profile,
)

if TYPE_CHECKING:
    from bbcodex.transform import UnknownTagStrategy

app = typer.Typer(
    name="bbcodex",
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)

profiles_app = typer.Typer(
    name="profiles",
    help="List and inspect BBCode profiles.",
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)
app.add_typer(profiles_app, name="profiles")

out_console = Console()
err_console = Console(stderr=True)

_CONFIG_FILENAME = "config.toml"
_CONFIG_DIR_NAME = "bbcodex"
_PROFILES_SUBDIR = "profiles"

_KEY_DEFAULT_PROFILE = "default_profile"
_KEY_DEFAULT_PRESET = "default_preset"
_KEY_UNKNOWN_TAGS = "unknown_tags"
_KEY_ESCAPE = "escape"
_CONFIG_STRING_KEYS = (_KEY_DEFAULT_PROFILE, _KEY_DEFAULT_PRESET, _KEY_UNKNOWN_TAGS)
_TOML_TYPE_NAMES = {
    bool: "boolean",
    int: "integer",
    float: "float",
    list: "array",
    dict: "table",
}

_DEFAULT_PROFILE = "common"
_DEFAULT_PRESET = "gfm"
_DEFAULT_UNKNOWN_TAGS = "passthrough"

_SETUP_ERRORS = (BBCodexError, ValueError, TypeError, OSError)


def _print_version(*, value: bool) -> None:
    """Print the installed version and exit when ``--version`` is given."""
    if not value:
        return
    try:
        installed = bbcodex.__version__
    except ImportError:
        _handle_error(
            ImportError("bbcodex package metadata not found; reinstall bbcodex")
        )
    sys.stdout.write(f"bbcodex {installed}\n")
    raise typer.Exit


@app.callback()
def main(
    version_flag: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_print_version,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
) -> None:
    """BBCode to Markdown converter."""


def _complete_profile(
    ctx: Any,  # noqa: ARG001
    args: list[str],  # noqa: ARG001
    incomplete: str,  # noqa: ARG001
) -> list[str]:
    """Return profile names for shell completion.

    Discover profiles from built-in and user config directories.

    :param ctx: Click context (unused).
    :param args: Previously supplied arguments (unused).
    :param incomplete: Partial value being completed (filtered by Typer).
    :returns: List of available profile names.
    """
    try:
        dirs = _build_profile_dirs(None)
        search_dirs = [*dirs, _builtin_profiles_path()]
        return list(_discover_toml_files(search_dirs, "profile"))
    except OSError:
        return []


def _complete_preset(
    ctx: Any,  # noqa: ARG001
    args: list[str],  # noqa: ARG001
    incomplete: str,  # noqa: ARG001
) -> list[str]:
    """Return preset names for shell completion.

    Discover presets from the built-in presets directory.

    :param ctx: Click context (unused).
    :param args: Previously supplied arguments (unused).
    :param incomplete: Partial value being completed (filtered by Typer).
    :returns: List of available preset names.
    """
    try:
        return list(_discover_toml_files([_builtin_presets_path()], "preset"))
    except OSError:
        return []


def _read_user_config() -> tuple[Path, dict[str, object]] | None:
    """Read ``~/.config/bbcodex/config.toml``, respecting ``XDG_CONFIG_HOME``.

    :returns: The file's path and its parsed content, or ``None`` when the
        file does not exist.
    :raises ValueError: If the file is not valid TOML.
    """
    config_home = os.environ.get("XDG_CONFIG_HOME", "")
    if config_home:
        config_dir = Path(config_home) / _CONFIG_DIR_NAME
    else:
        config_dir = Path.home() / ".config" / _CONFIG_DIR_NAME

    config_path = config_dir / _CONFIG_FILENAME
    if not config_path.is_file():
        return None

    with config_path.open("rb") as f:
        try:
            return config_path, dict(tomllib.load(f))
        except tomllib.TOMLDecodeError as exc:
            msg = f"{config_path}: {exc}"
            raise ValueError(msg) from exc


@dataclass(frozen=True, slots=True)
class _UserConfig:
    """The recognised settings of the user configuration.

    :param strings: The string settings that the file sets.
    :param escape: The ``escape`` setting, or ``None`` when the file does
        not set it.
    """

    strings: dict[str, str]
    escape: bool | None = None


def _load_user_config() -> _UserConfig:
    """Load and check the settings of the user configuration, reading it once.

    :returns: The settings that the file sets, none when it does not exist.
    :raises TypeError: If a setting has the wrong type.
    """
    read = _read_user_config()
    if read is None:
        return _UserConfig({})
    config_path, config = read
    settings: dict[str, str] = {}
    for key in _CONFIG_STRING_KEYS:
        if key not in config:
            continue
        value = config[key]
        if not isinstance(value, str):
            msg = f"{config_path}: {key!r} must be a string, got {_shown_type(value)}"
            raise TypeError(msg)
        settings[key] = value
    escape = config.get(_KEY_ESCAPE)
    if escape is not None and not isinstance(escape, bool):
        msg = (
            f"{config_path}: {_KEY_ESCAPE!r} must be a boolean, "
            f"got {_shown_type(escape)}"
        )
        raise TypeError(msg)
    return _UserConfig(settings, escape)


def _shown_type(value: object) -> str:
    """Name a TOML value's type and show the value, for a type error."""
    kind = _TOML_TYPE_NAMES.get(type(value), type(value).__name__)
    shown = str(value).lower() if isinstance(value, bool) else repr(value)
    return f"{kind} {shown}"


def _build_profile_dirs(extra_dir: Path | None) -> list[Path]:
    """Build the profile search directory list.

    Priority: ``extra_dir`` (highest) > user config dir > builtins
    (handled internally by ``load_profile``).

    :param extra_dir: Optional extra directory from ``--profile-dir`` flag.
    :returns: Ordered list of directories to search.
    """
    dirs: list[Path] = []
    if extra_dir is not None:
        dirs.append(extra_dir)

    config_home = os.environ.get("XDG_CONFIG_HOME", "")
    if config_home:
        user_profiles = Path(config_home) / _CONFIG_DIR_NAME / _PROFILES_SUBDIR
    else:
        user_profiles = Path.home() / ".config" / _CONFIG_DIR_NAME / _PROFILES_SUBDIR

    if user_profiles.is_dir():
        dirs.append(user_profiles)

    return dirs


def _read_input(file: Path | None) -> tuple[str, str]:
    """Read input from a file or stdin.

    :param file: Path to read from, or ``None`` for stdin.
    :returns: Tuple of (content, display_name).
    :raises SystemExit: If the file cannot be read.
    """
    if file is not None:
        try:
            return file.read_text(encoding="utf-8"), str(file)
        except OSError as exc:
            err_console.print(
                Text.assemble(
                    ("\u2717 ", "red"),
                    ("Error: ", ""),
                    (str(exc), ""),
                )
            )
            raise SystemExit(1) from exc
    return str(sys.stdin.read()), "<stdin>"


def _write_output(text: str, output: Path | None) -> None:
    """Write output to a file or stdout.

    :param text: The text to write.
    :param output: Path to write to, or ``None`` for stdout.
    """
    if output is not None:
        output.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


def _profile_sets_unknown_tags(profile: str, profile_dirs: list[Path]) -> bool:
    """Report whether a profile's own TOML sets ``unknown_tags``.

    :param profile: Profile name.
    :param profile_dirs: Directories to search for the profile.
    :returns: ``True`` if the profile file declares ``unknown_tags``.
    """
    with _find_profile_file(profile, profile_dirs).open("rb") as f:
        return "unknown_tags" in tomllib.load(f)


def _resolve_settings(
    profile: str | None,
    unknown_tags: str | None,
    profile_dir: Path | None,
    config: dict[str, str],
) -> tuple[str, UnknownTagStrategy | None, list[Path]]:
    """Resolve effective settings from CLI flags, config file, and defaults.

    Priority for ``unknown_tags``: CLI flag > the profile's own setting >
    config.toml > hardcoded default. When the profile's own setting wins,
    ``None`` is returned so that the library applies it. The preset is
    chosen separately by ``_choose_preset``, because a profile's own
    default sits between the flag and config.toml.

    :param profile: Profile name from CLI flag.
    :param unknown_tags: Unknown tag strategy from CLI flag.
    :param profile_dir: Extra profile directory from CLI flag.
    :param config: The string settings of the user configuration.
    :returns: Tuple of (profile, unknown_tags, profile_dirs).
    :raises SystemExit: If the unknown_tags value is invalid.
    """
    effective_profile = (
        profile
        if profile is not None
        else config.get(_KEY_DEFAULT_PROFILE, _DEFAULT_PROFILE)
    )
    dirs = _build_profile_dirs(profile_dir)

    valid_strategies: set[str] = {"passthrough", "strip", "error"}
    config_unknown = config.get(_KEY_UNKNOWN_TAGS, _DEFAULT_UNKNOWN_TAGS)
    for candidate in (unknown_tags, config_unknown):
        if candidate is not None and candidate not in valid_strategies:
            err_console.print(
                Text.assemble(
                    ("\u2717 ", "red"),
                    ("Error: ", ""),
                    (f"Invalid unknown_tags value: {candidate!r}", ""),
                )
            )
            raise SystemExit(1)

    if unknown_tags is not None:
        effective_unknown = unknown_tags
    elif _profile_sets_unknown_tags(effective_profile, dirs):
        return effective_profile, None, dirs
    else:
        effective_unknown = config_unknown

    return (
        effective_profile,
        cast("UnknownTagStrategy", effective_unknown),
        dirs,
    )


def _build_converter(
    profile: str | None,
    preset: str | None,
    unknown_tags: str | None,
    profile_dir: Path | None,
    *,
    escape: bool | None = None,
) -> BBCode:
    """Build the converter from CLI flags, config file, and defaults.

    Report any failure to load the configuration or profile as a one-line
    error, including malformed profile files and unreadable files.

    :param profile: Profile name from CLI flag.
    :param preset: Preset name from CLI flag.
    :param unknown_tags: Unknown tag strategy from CLI flag.
    :param profile_dir: Extra profile directory from CLI flag.
    :param escape: Whether the converter escapes plain text, from the CLI
        flag; ``None`` takes the configuration file's ``escape``, else
        ``True``.
    :returns: The configured converter.
    """
    try:
        config = _load_user_config()
        effective_profile, effective_unknown, dirs = _resolve_settings(
            profile, unknown_tags, profile_dir, config.strings
        )
        return BBCode(
            profile=effective_profile,
            preset=_choose_preset(preset, effective_profile, dirs, config.strings),
            profile_dirs=dirs,
            unknown_tags=effective_unknown,
            escape=escape if escape is not None else config.escape is not False,
        )
    except _SETUP_ERRORS as exc:
        _handle_error(exc)


def _choose_preset(
    preset: str | None, profile: str, profile_dirs: list[Path], config: dict[str, str]
) -> str:
    """Choose the preset that renders role-mode tags.

    Priority: ``--preset`` flag > the profile's ``markdown_preset`` >
    ``default_preset`` in config.toml > ``gfm``.

    :param preset: Preset name from CLI flag.
    :param profile: Effective profile name.
    :param profile_dirs: Directories to search for the profile.
    :param config: The string settings of the user configuration.
    :returns: The preset name.
    """
    if preset is not None:
        return preset
    profile_default = load_profile(profile, profile_dirs).default_preset
    if profile_default is not None:
        return profile_default
    return config.get(_KEY_DEFAULT_PRESET, _DEFAULT_PRESET)


def _handle_error(err: Exception) -> NoReturn:
    """Print a formatted error message to stderr and exit.

    :param err: The exception to report.
    :raises SystemExit: Always exits with code 1.
    """
    err_console.print(
        Text.assemble(
            ("\u2717 ", "red"),
            ("Error: ", ""),
            (str(err), ""),
        )
    )
    raise SystemExit(1)


def _offset_to_line(text: str, offset: int) -> int:
    """Convert a character offset to a 1-based line number.

    :param text: The source text.
    :param offset: Character offset.
    :returns: The 1-based line number.
    """
    return text[:offset].count("\n") + 1


def _offset_to_source_line(text: str, offset: int) -> str:
    """Extract the full source line containing the given offset.

    :param text: The source text.
    :param offset: Character offset.
    :returns: The stripped line text.
    """
    line_start = text.rfind("\n", 0, offset) + 1
    line_end = text.find("\n", offset)
    if line_end == -1:
        line_end = len(text)
    return text[line_start:line_end].strip()


@app.command()
def convert(
    file: Annotated[
        Path | None,
        typer.Argument(help="Input file (reads stdin if omitted)."),
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Output file (writes stdout if omitted)."),
    ] = None,
    profile: Annotated[
        str | None,
        typer.Option(
            "--profile", help="BBCode profile name.", autocompletion=_complete_profile
        ),
    ] = None,
    preset: Annotated[
        str | None,
        typer.Option(
            "--preset", help="Markdown preset name.", autocompletion=_complete_preset
        ),
    ] = None,
    unknown_tags: Annotated[
        str | None,
        typer.Option(
            "--unknown-tags",
            help="Unknown tag handling: passthrough, strip, error.",
        ),
    ] = None,
    profile_dir: Annotated[
        Path | None,
        typer.Option(
            "--profile-dir",
            help="Extra directory to search for profiles.",
            file_okay=False,
            dir_okay=True,
        ),
    ] = None,
    escape: Annotated[
        bool | None,
        typer.Option(
            "--escape/--no-escape",
            help="Escape plain text that Markdown would read as syntax "
            "(default: config.toml's escape, else on).",
        ),
    ] = None,
) -> None:
    """Convert BBCode to Markdown."""
    converter = _build_converter(
        profile, preset, unknown_tags, profile_dir, escape=escape
    )
    text, _ = _read_input(file)
    try:
        result = converter.convert(text)
    except BBCodexError as exc:
        _handle_error(exc)
    else:
        _write_output(result, output)
        if output is not None:
            err_console.print(
                Text.assemble(
                    ("\u2713 ", "green"),
                    ("Wrote ", ""),
                    (str(output), ""),
                )
            )


@app.command()
def validate(
    file: Annotated[
        Path | None,
        typer.Argument(help="Input file (reads stdin if omitted)."),
    ] = None,
    profile: Annotated[
        str | None,
        typer.Option(
            "--profile", help="BBCode profile name.", autocompletion=_complete_profile
        ),
    ] = None,
    unknown_tags: Annotated[
        str | None,
        typer.Option(
            "--unknown-tags",
            help=(
                "Unknown tag handling: error reports them as issues; "
                "passthrough and strip ignore them."
            ),
        ),
    ] = None,
    profile_dir: Annotated[
        Path | None,
        typer.Option(
            "--profile-dir",
            help="Extra directory to search for profiles.",
            file_okay=False,
            dir_okay=True,
        ),
    ] = None,
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Show the source line for each issue."),
    ] = False,
) -> None:
    """Validate BBCode and report issues."""
    converter = _build_converter(profile, None, unknown_tags, profile_dir)
    text, display_name = _read_input(file)
    try:
        issues = converter.validate(text)
    except BBCodexError as exc:
        _handle_error(exc)
    else:
        if issues:
            for issue in issues:
                line = _offset_to_line(text, issue.position)
                location = f"{display_name}:{line}"
                err_console.print(
                    Text.assemble(
                        ("\u2717 ", "red"),
                        (location, "dim"),
                        ("  ", ""),
                        (issue.message, ""),
                    )
                )
                if verbose:
                    source_line = _offset_to_source_line(text, issue.position)
                    err_console.print(Text.assemble(("  ", ""), (source_line, "dim")))
            count = len(issues)
            noun = "issue" if count == 1 else "issues"
            err_console.print(
                Text.assemble(
                    (f"\n{count} {noun} found", "bold"),
                )
            )
            raise SystemExit(1)
        err_console.print(
            Text.assemble(
                ("\u2713 ", "green"),
                ("No issues found", ""),
            )
        )


@app.command()
def fix(
    file: Annotated[
        Path | None,
        typer.Argument(help="Input file (reads stdin if omitted)."),
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Output file (writes stdout if omitted)."),
    ] = None,
    inplace: Annotated[
        bool,
        typer.Option("--inplace", "-i", help="Fix file in place."),
    ] = False,
    profile: Annotated[
        str | None,
        typer.Option(
            "--profile", help="BBCode profile name.", autocompletion=_complete_profile
        ),
    ] = None,
    profile_dir: Annotated[
        Path | None,
        typer.Option(
            "--profile-dir",
            help="Extra directory to search for profiles.",
            file_okay=False,
            dir_okay=True,
        ),
    ] = None,
) -> None:
    """Fix structural issues in BBCode."""
    if inplace and output is not None:
        err_console.print(
            Text.assemble(
                ("\u2717 ", "red"),
                ("Error: ", ""),
                ("--inplace and --output are mutually exclusive", ""),
            )
        )
        raise SystemExit(1)

    if inplace and file is None:
        err_console.print(
            Text.assemble(
                ("\u2717 ", "red"),
                ("Error: ", ""),
                ("--inplace requires a FILE argument", ""),
            )
        )
        raise SystemExit(1)

    converter = _build_converter(profile, None, None, profile_dir)
    text, _ = _read_input(file)
    try:
        before_issues = converter.validate(text)
        result = converter.fix(text)
        after_issues = converter.validate(result)
    except BBCodexError as exc:
        _handle_error(exc)
    else:
        fixed_count = len(before_issues) - len(after_issues)
        remaining_count = len(after_issues)

        if inplace:
            _write_output(result, file)
        else:
            _write_output(result, output)

        if fixed_count > 0 and remaining_count > 0:
            fixed_noun = "issue" if fixed_count == 1 else "issues"
            remaining_noun = "issue" if remaining_count == 1 else "issues"
            err_console.print(
                Text.assemble(
                    (f"Fixed {fixed_count} {fixed_noun}", ""),
                    (f" ({remaining_count} {remaining_noun} remaining)", "dim"),
                )
            )
        elif fixed_count > 0:
            noun = "issue" if fixed_count == 1 else "issues"
            err_console.print(
                Text.assemble(
                    ("\u2713 ", "green"),
                    (f"Fixed {fixed_count} {noun}", ""),
                )
            )
        elif remaining_count > 0:
            noun = "issue" if remaining_count == 1 else "issues"
            err_console.print(
                Text.assemble(
                    (f"{remaining_count} {noun} found (not auto-fixable)", "dim"),
                )
            )
        else:
            err_console.print(
                Text.assemble(
                    ("\u2713 ", "green"),
                    ("No issues found", ""),
                )
            )


def _discover_toml_files(dirs: list[Path], kind: str) -> dict[str, Path]:
    """Discover TOML files across directories (first match wins).

    Print a warning for each file that is left out because its name is
    not a plain name.

    :param dirs: Directories to scan, in priority order.
    :param kind: ``profile`` or ``preset``, for the warning.
    :returns: Mapping of stem name to file path.
    """
    found: dict[str, Path] = {}
    for d in reversed(dirs):
        if not d.is_dir():
            continue
        for toml_file in sorted(d.glob("*.toml")):
            if is_valid_name(toml_file.stem):
                found[toml_file.stem] = toml_file
            else:
                err_console.print(
                    Text.assemble(
                        ("! ", "yellow"),
                        (f"Skipped {toml_file}: ", ""),
                        (str(InvalidNameError(toml_file.stem, kind)), ""),
                    )
                )
    return dict(sorted(found.items()))


def _read_description(path: Path) -> str:
    """Read the ``description`` field from a TOML file.

    :param path: Path to the TOML file.
    :returns: The description string, or empty string if absent.
    """
    with path.open("rb") as f:
        data = tomllib.load(f)
    return str(data.get("description", ""))


@profiles_app.command("list")
def profiles_list(
    profile_dir: Annotated[
        Path | None,
        typer.Option(
            "--profile-dir",
            help="Extra directory to search for profiles.",
            file_okay=False,
            dir_okay=True,
        ),
    ] = None,
) -> None:
    """List available profiles and presets."""
    dirs = _build_profile_dirs(profile_dir)
    try:
        config = _load_user_config().strings
    except _SETUP_ERRORS as exc:
        _handle_error(exc)
    default_profile = config.get(_KEY_DEFAULT_PROFILE, _DEFAULT_PROFILE)
    default_preset = config.get(_KEY_DEFAULT_PRESET, _DEFAULT_PRESET)

    # Discover profiles
    profile_search_dirs = [*dirs, _builtin_profiles_path()]
    profiles = _discover_toml_files(profile_search_dirs, "profile")

    out_console.print(Text("PROFILES", style="bold"))
    for name, path in profiles.items():
        desc = _read_description(path)
        suffix = " (default)" if name == default_profile else ""
        out_console.print(
            Text.assemble(
                ("  ", ""),
                (name, "cyan"),
                (suffix, "dim"),
                ("  ", ""),
                (desc, "dim"),
            )
        )

    out_console.print()

    # Discover presets
    presets = _discover_toml_files([_builtin_presets_path()], "preset")

    out_console.print(Text("PRESETS", style="bold"))
    for name, path in presets.items():
        desc = _read_description(path)
        suffix = " (default)" if name == default_preset else ""
        out_console.print(
            Text.assemble(
                ("  ", ""),
                (name, "cyan"),
                (suffix, "dim"),
                ("  ", ""),
                (desc, "dim"),
            )
        )


def _find_profile_or_preset(name: str, dirs: list[Path]) -> tuple[Path, bool]:
    """Find a profile or preset TOML file by name.

    Search profile directories first, then fall back to built-in presets.

    :param name: Profile or preset name (without ``.toml`` extension).
    :param dirs: Profile directories to search.
    :returns: Tuple of (path, is_preset).
    """
    try:
        return _find_profile_file(name, dirs), False
    except InvalidNameError as exc:
        _handle_error(exc)
    except BBCodexError:
        preset_path = _builtin_presets_path() / f"{name}.toml"
        if preset_path.is_file():
            return preset_path, True
        _handle_error(ProfileNotFoundError(name))


def _print_profile_metadata(
    name: str,
    raw: dict[str, Any],
    *,
    is_preset: bool,
    unknown_tags: str,
) -> None:
    """Print profile or preset metadata to stdout.

    :param name: Profile or preset name.
    :param raw: Parsed TOML data.
    :param is_preset: Whether the item is a preset.
    :param unknown_tags: Effective unknown tag strategy, shown for profiles.
    """
    description = raw.get("description", "")
    layers = cast("list[str]", raw.get("layers", []))
    markdown_preset = raw.get("markdown_preset", "")

    out_console.print(Text(name, style="bold cyan"))
    if description:
        out_console.print(Text(description, style="dim"))
    out_console.print()

    if layers:
        chain = [*layers, name]
        out_console.print(
            Text.assemble(
                ("Layers: ", "bold"),
                (" \u2192 ".join(chain), ""),
            )
        )
    if markdown_preset:
        out_console.print(
            Text.assemble(
                ("Default preset: ", "bold"),
                (markdown_preset, ""),
            )
        )
    if not is_preset:
        out_console.print(
            Text.assemble(
                ("Unknown tags: ", "bold"),
                (unknown_tags, ""),
            )
        )
    out_console.print()


@profiles_app.command("show")
def profiles_show(
    name: Annotated[str, typer.Argument(help="Profile or preset name.")],
    profile_dir: Annotated[
        Path | None,
        typer.Option(
            "--profile-dir",
            help="Extra directory to search for profiles.",
            file_okay=False,
            dir_okay=True,
        ),
    ] = None,
) -> None:
    """Show details of a profile or preset."""
    dirs = _build_profile_dirs(profile_dir)
    path, is_preset = _find_profile_or_preset(name, dirs)

    roles: dict[str, str] = {}
    preset_name = ""
    unknown_tags = ""
    try:
        config = _load_user_config().strings
        with path.open("rb") as f:
            raw = tomllib.load(f)
        if is_preset:
            tags = load_preset(name)
        else:
            resolved = load_profile(name, dirs)
            roles = {n: d.role for n, d in resolved.tags.items() if d.role is not None}
            preset_name = _choose_preset(None, name, dirs, config)
            converter = BBCode(profile=name, preset=preset_name, profile_dirs=dirs)
            tags = dict(converter.tags)
            _, chosen_unknown, _ = _resolve_settings(name, None, profile_dir, config)
            unknown_tags = chosen_unknown or resolved.unknown_tags
    except _SETUP_ERRORS as exc:
        _handle_error(exc)

    _print_profile_metadata(name, raw, is_preset=is_preset, unknown_tags=unknown_tags)
    if not is_preset:
        out_console.print(
            Text.assemble(("Role mappings rendered with preset: ", "bold"), preset_name)
        )
        out_console.print()

    table = Table(box=None, show_header=True, pad_edge=False)
    table.add_column("Role" if is_preset else "Name", style="cyan")
    table.add_column("Type", style="dim")
    if roles:
        table.add_column("Role", style="magenta")
    table.add_column("Mapping")

    for tag_name, tag_def in sorted(tags.items()):
        if tag_def.pattern not in (None, ""):
            tag_type = "regex"
            preview = f"/{tag_def.pattern}/ \u2192 {tag_def.replace}"
        elif tag_def.self_closing and tag_def.template in (None, ""):
            tag_type = "self-closing"
            preview = ""
        else:
            tag_type = "role" if tag_name in roles else "template"
            preview = tag_def.template or tag_def.template_with_attr or ""
        if roles:
            table.add_row(tag_name, tag_type, roles.get(tag_name, ""), preview)
        else:
            table.add_row(tag_name, tag_type, preview)

    out_console.print(table)
