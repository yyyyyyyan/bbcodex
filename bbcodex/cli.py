"""Provide the command-line interface for bbcodex.

Expose subcommands for converting, validating, and fixing BBCode text,
as well as listing and inspecting profiles and presets.
"""

from __future__ import annotations

import codecs
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, cast, get_args, NoReturn

try:
    import typer
    from rich.console import Console
    from rich.table import Table
    from rich.text import Text
except ImportError:
    raise SystemExit(
        'CLI requires extra dependencies.\nInstall with: pip install "bbcodex[cli]"'
    ) from None

import bbcodex
from bbcodex import BBCode
from bbcodex.exceptions import BBCodexError, InvalidNameError, ProfileNotFoundError
from bbcodex.profiles import (
    builtin_presets_path,
    builtin_profiles_path,
    find_profile_file,
    is_valid_name,
    load_preset,
    load_profile,
    read_toml,
)
from bbcodex.transform import quoted_names, UnknownTagStrategy

app = typer.Typer(
    name="bbcodex",
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)

profiles_app = typer.Typer(
    name="profiles",
    help="List and show the BBCode profiles and the Markdown presets.",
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
_DEFAULT_ENCODING = "utf-8"
_STDIN_NAME = "-"
_PIPE_TABLE_LABELS = {
    "table": "pipe table",
    "row": "pipe table row",
    "cell": "pipe table cell",
}
_DEFAULT_MARK = " (default)"
_CUSTOM_MARK = " (custom)"

_SETUP_ERRORS = (BBCodexError, ValueError, TypeError, OSError)


def _print_version(*, value: bool) -> None:
    """Print the installed version and exit when ``--version`` is given."""
    if not value:
        return
    try:
        installed = bbcodex.__version__
    except ImportError:
        _fail("bbcodex package metadata not found; reinstall bbcodex")
    sys.stdout.write(f"bbcodex {installed}\n")
    raise typer.Exit


@app.callback()
def main(
    version_flag: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            callback=_print_version,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
) -> None:
    """BBCode to Markdown converter."""


def _complete_profile() -> list[str]:
    """Return the profile names for shell completion, which Typer filters."""
    try:
        search_dirs = [*_build_profile_dirs(None), builtin_profiles_path()]
        return list(_discover_toml_files(search_dirs, "profile"))
    except OSError:
        return []


def _complete_preset() -> list[str]:
    """Return the preset names for shell completion, which Typer filters."""
    try:
        return list(_discover_toml_files([builtin_presets_path()], "preset"))
    except OSError:
        return []


def _config_dir() -> Path:
    """Return the user's bbcodex directory, under ``XDG_CONFIG_HOME`` when it is set."""
    config_home = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(config_home) if config_home else Path.home() / ".config"
    return base / _CONFIG_DIR_NAME


def _read_user_config() -> tuple[Path, dict[str, object]] | None:
    """Read the user's ``config.toml``.

    A file that is not valid TOML raises a ``ValueError`` that names it.

    :returns: The file's path and its content, or ``None`` when there is no file.
    """
    config_path = _config_dir() / _CONFIG_FILENAME
    if not config_path.is_file():
        return None

    return config_path, dict(read_toml(config_path))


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
    """Load the settings of the user configuration.

    :returns: The settings that the file sets, none when there is no file.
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
    """Return the profile directories to search, ``--profile-dir`` first."""
    dirs = [] if extra_dir is None else [extra_dir]
    user_profiles = _config_dir() / _PROFILES_SUBDIR
    if user_profiles.is_dir():
        dirs.append(user_profiles)
    return dirs


def _parse_input(value: str) -> Path | None:
    """Turn the input argument into a path, or into ``None`` for stdin.

    The check is on the argument as typed, because ``Path("./-")`` equals
    ``Path("-")``, and ``./-`` has to name a file called ``-``.
    """
    return None if value == _STDIN_NAME else Path(value)


def _read_input(file: Path | None, encoding: str) -> tuple[str, str]:
    """Read the file, or stdin, and return the text and its name.

    Stdin is read when there is no file, and when the file is ``-``. The
    encoding is checked first, so that an unknown name fails for stdin too.
    """
    try:
        codecs.lookup(encoding)
    except LookupError:
        _fail(f"Unknown encoding: {encoding!r}")
    if file is not None:
        try:
            return file.read_text(encoding=encoding), str(file)
        except UnicodeDecodeError as exc:
            byte = f"0x{exc.object[exc.start]:02x}"
            _fail(
                f"{file} is not valid {encoding} (byte {byte} at position "
                f"{exc.start}); pass --encoding"
            )
        except OSError as exc:
            _fail(str(exc))
    return str(sys.stdin.read()), "<stdin>"


def _write_output(
    text: str, output: Path | None, encoding: str = _DEFAULT_ENCODING
) -> None:
    """Write the text to the file, or to stdout when there is none.

    The text is encoded before the file is opened, so a character that the
    encoding can't hold leaves an existing file as it was.
    """
    if output is None:
        sys.stdout.write(text)
        return
    try:
        text.encode(encoding)
    except UnicodeEncodeError as exc:
        _fail(
            f"cannot write {text[exc.start]!r} at position {exc.start} as "
            f"{encoding}; {output} is unchanged"
        )
    output.write_text(text, encoding=encoding)


def _resolve_settings(
    profile: str | None,
    unknown_tags: UnknownTagStrategy | None,
    profile_dir: Path | None,
    config: dict[str, str],
) -> tuple[str, UnknownTagStrategy | None, list[Path]]:
    """Resolve the profile, ``unknown_tags`` and directories from flags and config.

    Priority for ``unknown_tags``: CLI flag > the profile's own setting >
    config.toml > hardcoded default. When the profile's own setting wins,
    ``None`` is returned so that the library applies it. The preset is
    chosen separately by ``_choose_preset``, because a profile's own
    default sits between the flag and config.toml.
    """
    effective_profile = (
        profile
        if profile is not None
        else config.get(_KEY_DEFAULT_PROFILE, _DEFAULT_PROFILE)
    )
    dirs = _build_profile_dirs(profile_dir)

    config_unknown = config.get(_KEY_UNKNOWN_TAGS, _DEFAULT_UNKNOWN_TAGS)
    valid = get_args(UnknownTagStrategy)
    if config_unknown not in valid:
        _fail(
            f"Invalid unknown_tags value: {config_unknown!r} "
            f"(expected one of {quoted_names(sorted(valid))})"
        )

    if unknown_tags is None:
        if _KEY_UNKNOWN_TAGS in read_toml(find_profile_file(effective_profile, dirs)):
            return effective_profile, None, dirs
        unknown_tags = cast("UnknownTagStrategy", config_unknown)

    return effective_profile, unknown_tags, dirs


def _build_converter(
    profile: str | None,
    preset: str | None,
    unknown_tags: UnknownTagStrategy | None,
    profile_dir: Path | None,
    *,
    escape: bool | None = None,
    html_entities: bool | None = None,
    stored: bool = False,
) -> BBCode:
    """Build the converter from flags, config file and defaults, or fail with one line.

    ``escape`` is the flag's value; ``None`` takes the configuration file's
    ``escape``, else ``True``. ``html_entities`` is the flag's value;
    ``None`` takes the profile's ``html_entities``. ``stored`` is the
    flag's value.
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
            html_entities=html_entities,
            stored=stored,
        )
    except _SETUP_ERRORS as exc:
        _fail(str(exc))


def _choose_preset(
    preset: str | None, profile: str, profile_dirs: list[Path], config: dict[str, str]
) -> str:
    """Choose the preset that renders role-mode tags.

    Priority: ``--preset`` flag > the profile's ``markdown_preset`` >
    ``default_preset`` in config.toml > ``gfm``.
    """
    if preset is not None:
        return preset
    profile_default = load_profile(profile, profile_dirs).default_preset
    if isinstance(profile_default, str):
        return profile_default
    return config.get(_KEY_DEFAULT_PRESET, _DEFAULT_PRESET)


def _fail(message: str) -> NoReturn:
    """Print ``message`` as an error to stderr and exit with code 1."""
    err_console.print(Text.assemble(("\u2717 ", "red"), ("Error: ", ""), (message, "")))
    raise SystemExit(1)


def _succeed(message: str) -> None:
    """Print ``message`` as a success to stderr."""
    err_console.print(Text.assemble(("\u2713 ", "green"), (message, "")))


def _issue_count(count: int) -> str:
    """Return ``count`` and the noun for it: ``1 issue``, ``2 issues``."""
    return f"{count} {'issue' if count == 1 else 'issues'}"


def _offset_to_line(text: str, offset: int) -> int:
    """Convert a character offset to a 1-based line number."""
    return text[:offset].count("\n") + 1


def _offset_to_source_line(text: str, offset: int) -> str:
    """Return the stripped source line that holds the offset."""
    line_start = text.rfind("\n", 0, offset) + 1
    line_end = text.find("\n", offset)
    if line_end == -1:
        line_end = len(text)
    return text[line_start:line_end].strip()


_FileArgument = Annotated[
    Path | None,
    typer.Argument(
        parser=_parse_input,
        help="Input file (reads stdin if omitted or -).",
    ),
]
_OutputOption = Annotated[
    Path | None,
    typer.Option("--output", "-o", help="Output file (writes stdout if omitted)."),
]
_ProfileOption = Annotated[
    str | None,
    typer.Option(
        "--profile", help="BBCode profile name.", autocompletion=_complete_profile
    ),
]
_EncodingOption = Annotated[
    str,
    typer.Option("--encoding", help="Encoding of the input file."),
]
_StoredOption = Annotated[
    bool,
    typer.Option(
        "--stored/--no-stored",
        help="Read the input in the form in which the platform stores its "
        "posts, such as a post from a phpBB database (default: off).",
    ),
]
_ProfileDirOption = Annotated[
    Path | None,
    typer.Option(
        "--profile-dir",
        help="Extra directory to search for profiles.",
        file_okay=False,
        dir_okay=True,
    ),
]


@app.command()
def convert(
    file: _FileArgument = None,
    output: _OutputOption = None,
    profile: _ProfileOption = None,
    preset: Annotated[
        str | None,
        typer.Option(
            "--preset", help="Markdown preset name.", autocompletion=_complete_preset
        ),
    ] = None,
    unknown_tags: Annotated[
        UnknownTagStrategy | None,
        typer.Option(
            "--unknown-tags",
            help="How to treat a tag that the profile does not define.",
        ),
    ] = None,
    profile_dir: _ProfileDirOption = None,
    escape: Annotated[
        bool | None,
        typer.Option(
            "--escape/--no-escape",
            help="Escape plain text that Markdown would read as syntax "
            "(default: config.toml's escape, else on).",
        ),
    ] = None,
    html_entities: Annotated[
        bool | None,
        typer.Option(
            "--html-entities/--no-html-entities",
            help="Decode HTML entities such as &quot;, for text stored "
            "HTML-escaped (default: the profile's html_entities).",
        ),
    ] = None,
    stored: _StoredOption = False,
    encoding: _EncodingOption = _DEFAULT_ENCODING,
) -> None:
    """Convert BBCode to Markdown."""
    converter = _build_converter(
        profile,
        preset,
        unknown_tags,
        profile_dir,
        escape=escape,
        html_entities=html_entities,
        stored=stored,
    )
    text, _ = _read_input(file, encoding)
    try:
        result = converter.convert(text)
    except BBCodexError as exc:
        _fail(str(exc))
    else:
        _write_output(result, output)
        if output is not None:
            _succeed(f"Wrote {output}")


@app.command()
def validate(
    file: _FileArgument = None,
    profile: _ProfileOption = None,
    unknown_tags: Annotated[
        UnknownTagStrategy | None,
        typer.Option(
            "--unknown-tags",
            help=(
                "How to treat a tag that the profile does not define: "
                "error reports it as an issue; passthrough and strip ignore it."
            ),
        ),
    ] = None,
    profile_dir: _ProfileDirOption = None,
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Show the source line for each issue."),
    ] = False,
    stored: _StoredOption = False,
    encoding: _EncodingOption = _DEFAULT_ENCODING,
) -> None:
    """Validate BBCode and report issues."""
    converter = _build_converter(
        profile, None, unknown_tags, profile_dir, html_entities=False, stored=stored
    )
    text, display_name = _read_input(file, encoding)
    try:
        issues = converter.validate(text)
        text = converter.decode_stored(text)
    except BBCodexError as exc:
        _fail(str(exc))
    else:
        if issues:
            for issue in issues:
                line = _offset_to_line(text, issue.position)
                location = f"{display_name}:{line}"
                kind, separator, detail = issue.message.partition(": ")
                err_console.print(
                    Text.assemble(
                        ("\u2717 ", "red"),
                        (location, "dim"),
                        ("  ", ""),
                        (f"{kind} [{issue.tag}]{separator}{detail}", ""),
                    )
                )
                if verbose:
                    source_line = _offset_to_source_line(text, issue.position)
                    err_console.print(Text.assemble(("  ", ""), (source_line, "dim")))
            err_console.print(
                Text.assemble((f"\n{_issue_count(len(issues))} found", "bold"))
            )
            raise SystemExit(1)
        _succeed("No issues found")


@app.command()
def fix(
    file: _FileArgument = None,
    output: _OutputOption = None,
    inplace: Annotated[
        bool,
        typer.Option("--inplace", "-i", help="Fix file in place."),
    ] = False,
    profile: _ProfileOption = None,
    profile_dir: _ProfileDirOption = None,
    stored: _StoredOption = False,
    encoding: Annotated[
        str,
        typer.Option(
            "--encoding", help="Encoding of the input file and of the file written."
        ),
    ] = _DEFAULT_ENCODING,
) -> None:
    """Fix structural issues in BBCode."""
    if inplace and output is not None:
        _fail("--inplace and --output are mutually exclusive")
    if inplace and file is None:
        _fail("--inplace requires a FILE argument")

    converter = _build_converter(
        profile, None, None, profile_dir, html_entities=False, stored=stored
    )
    text, _ = _read_input(file, encoding)
    try:
        before_issues = converter.validate(text)
        result = converter.fix(text)
        if stored:
            converter = _build_converter(profile, None, None, profile_dir)
        after_issues = converter.validate(result)
    except BBCodexError as exc:
        _fail(str(exc))
    else:
        fixed_count = len(before_issues) - len(after_issues)
        remaining_count = len(after_issues)

        _write_output(result, file if inplace else output, encoding)

        if fixed_count > 0 and remaining_count > 0:
            err_console.print(
                Text.assemble(
                    (f"Fixed {_issue_count(fixed_count)}", ""),
                    (f" ({_issue_count(remaining_count)} remaining)", "dim"),
                )
            )
        elif fixed_count > 0:
            _succeed(f"Fixed {_issue_count(fixed_count)}")
        elif remaining_count > 0:
            err_console.print(
                Text(f"{_issue_count(remaining_count)} found (not auto-fixable)", "dim")
            )
        else:
            _succeed("No issues found")
        if remaining_count > 0:
            raise SystemExit(1)


@app.command("help")
def help_command(
    ctx: typer.Context,
    names: Annotated[
        list[str] | None,
        typer.Argument(
            metavar="COMMAND",
            help="A command, then its subcommand if it has one. Without one, "
            "show the help of bbcodex.",
        ),
    ] = None,
) -> None:
    """Show the help of bbcodex or of one command."""
    root_ctx = ctx.find_root()
    root = root_ctx.command
    command = root
    path: list[str] = []
    for name in names or []:
        subcommands = getattr(command, "commands", None)
        if subcommands is None:
            usage = " ".join([root_ctx.command_path, *path])
            ctx.fail(f"'{usage}' has no subcommands, so there is no help for {name!r}")
        if name not in subcommands:
            ctx.fail(
                f"No command named {name!r} "
                f"(expected one of {quoted_names(sorted(subcommands))})"
            )
        command = subcommands[name]
        path.append(name)
    root.main(args=[*path, "--help"], prog_name=root_ctx.command_path)


def _marks(name: str, default: str, custom: frozenset[str]) -> str:
    """Return the markers that follow a name in a listing: default, then custom."""
    return (_DEFAULT_MARK if name == default else "") + (
        _CUSTOM_MARK if name in custom else ""
    )


def _print_listing(
    title: str,
    descriptions: dict[str, str],
    default: str,
    custom: frozenset[str],
    width: int,
) -> None:
    """Print a titled list of names, marking the default and the custom ones.

    ``width`` is the width of the longest name with its markers in every list
    that is printed, so the descriptions line up.
    """
    out_console.print(Text(title, style="bold"))
    for name, description in descriptions.items():
        marks = _marks(name, default, custom)
        padding = " " * (width - len(name) - len(marks))
        out_console.print(
            Text.assemble(
                ("  ", ""),
                (name, "cyan"),
                (marks, "dim"),
                (f"{padding}  ", ""),
                (description, "dim"),
            )
        )


def _discover_toml_files(dirs: list[Path], kind: str) -> dict[str, Path]:
    """Map each TOML file stem to its path, the first directory winning.

    A file whose name is not a plain name is left out, with a warning that
    names it as a ``kind`` (``profile`` or ``preset``).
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


def _read_descriptions(files: dict[str, Path]) -> dict[str, str]:
    """Map each name to the ``description`` of its file, empty when it has none.

    A file that is not valid TOML is left out, with a warning.
    """
    descriptions: dict[str, str] = {}
    for name, path in files.items():
        try:
            descriptions[name] = str(read_toml(path).get("description", ""))
        except ValueError as exc:
            err_console.print(Text.assemble(("! ", "yellow"), (f"Skipped {exc}", "")))
    return descriptions


@profiles_app.callback(invoke_without_command=True)
def profiles_main(ctx: typer.Context) -> None:
    """List and show the BBCode profiles and the Markdown presets.

    Without a subcommand, run ``profiles list``.
    """
    if ctx.invoked_subcommand is None:
        profiles_list()


@profiles_app.command("list")
def profiles_list(
    profile_dir: _ProfileDirOption = None,
) -> None:
    """List available profiles and presets."""
    dirs = _build_profile_dirs(profile_dir)
    try:
        config = _load_user_config().strings
    except _SETUP_ERRORS as exc:
        _fail(str(exc))
    default_profile = config.get(_KEY_DEFAULT_PROFILE, _DEFAULT_PROFILE)
    default_preset = config.get(_KEY_DEFAULT_PRESET, _DEFAULT_PRESET)

    builtin_dir = builtin_profiles_path()
    profile_files = _discover_toml_files([*dirs, builtin_dir], "profile")
    custom = frozenset(
        name for name, path in profile_files.items() if path.parent != builtin_dir
    )
    profiles = _read_descriptions(profile_files)
    presets = _read_descriptions(
        _discover_toml_files([builtin_presets_path()], "preset")
    )
    width = max(
        len(name) + len(_marks(name, default, marked))
        for names, default, marked in (
            (profiles, default_profile, custom),
            (presets, default_preset, frozenset[str]()),
        )
        for name in names
    )
    _print_listing("PROFILES", profiles, default_profile, custom, width)
    out_console.print()
    _print_listing("PRESETS", presets, default_preset, frozenset(), width)


def _find_profile_or_preset(name: str, dirs: list[Path]) -> tuple[Path, bool]:
    """Find a profile, else a built-in preset, and say which it was."""
    try:
        return find_profile_file(name, dirs), False
    except InvalidNameError as exc:
        _fail(str(exc))
    except BBCodexError:
        preset_path = builtin_presets_path() / f"{name}.toml"
        if preset_path.is_file():
            return preset_path, True
        _fail(str(ProfileNotFoundError(name)))


def _print_profile_metadata(
    name: str,
    raw: dict[str, Any],
    *,
    is_preset: bool,
    unknown_tags: str,
    source: str,
) -> None:
    """Print the description, source, layers, default preset and ``unknown_tags``.

    ``source`` is where a profile comes from, and is not printed for a preset.
    """
    description = raw.get("description", "")
    layers = cast("list[str]", raw.get("layers", []))
    markdown_preset = raw.get("markdown_preset", "")

    out_console.print(Text(name, style="bold cyan"))
    if description:
        out_console.print(Text(description, style="dim"))
    out_console.print()

    if not is_preset:
        out_console.print(Text.assemble(("Source: ", "bold"), (source, "")))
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
    profile_dir: _ProfileDirOption = None,
) -> None:
    """Show details of a profile or preset."""
    dirs = _build_profile_dirs(profile_dir)
    path, is_preset = _find_profile_or_preset(name, dirs)

    roles: dict[str, str] = {}
    preset_name = ""
    unknown_tags = ""
    try:
        config = _load_user_config().strings
        raw = read_toml(path)
        if is_preset:
            tags = load_preset(name)
        else:
            resolved = load_profile(name, dirs)
            roles = {n: d.role for n, d in resolved.tags.items() if d.role is not None}
            preset_name = _choose_preset(None, name, dirs, config)
            converter = BBCode(profile=name, preset=preset_name, profile_dirs=dirs)
            tags = {
                **{n: d for n, d in resolved.tags.items() if d.pattern is not None},
                **converter.tags,
            }
            _, chosen_unknown, _ = _resolve_settings(name, None, profile_dir, config)
            unknown_tags = chosen_unknown or resolved.unknown_tags
    except _SETUP_ERRORS as exc:
        _fail(str(exc))

    source = "built in" if path.parent == builtin_profiles_path() else str(path)
    _print_profile_metadata(
        name, raw, is_preset=is_preset, unknown_tags=unknown_tags, source=source
    )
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
            if tag_def.pipe_table is not None:
                preview = f"{_PIPE_TABLE_LABELS[tag_def.pipe_table]}, else\n{preview}"
        cells = [tag_name, tag_type, preview]
        if roles:
            cells.insert(2, roles.get(tag_name, ""))
        table.add_row(*(Text(cell) for cell in cells))

    out_console.print(table)
