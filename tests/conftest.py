"""Provide shared fixture helpers for end-to-end tests."""

from __future__ import annotations

import math
import os
import time
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

import bbcodex
from bbcodex import TagDef

if TYPE_CHECKING:
    from collections.abc import Callable

FIXTURES_DIR = Path(__file__).parent / "fixtures"
PRESET_FIXTURES = "presets"
MATRIX_NAME = "matrix"

_BUILTINS_DIR = Path(bbcodex.__file__).parent / "builtins"
ALL_PROFILES = sorted(p.stem for p in (_BUILTINS_DIR / "profiles").glob("*.toml"))
ALL_PRESETS = sorted(p.stem for p in (_BUILTINS_DIR / "presets").glob("*.toml"))


def _layers_on_common(name: str) -> bool:
    """Tell whether a built-in profile is ``common`` or builds on it."""
    if name == "common":
        return True
    path = _BUILTINS_DIR / "profiles" / f"{name}.toml"
    layers = tomllib.loads(path.read_text(encoding="utf-8")).get("layers", [])
    return any(_layers_on_common(layer) for layer in layers)


COMMON_PROFILES = [name for name in ALL_PROFILES if _layers_on_common(name)]
"""The built-in profiles that take the tags of ``common``, such as ``[list]``.

``godot`` takes no layer, because Godot shows those tags as text.
"""


REGEX_HEADINGS = {
    f"regex_{name}_{level}": TagDef(
        pattern=rf"\[{name}={level}\]((?:(?!\[{name}={level}\]).)*?)\[/{name}\]",
        replace="#" * level + " {1}",
    )
    for name in ("heading", "headline")
    for level in (1, 2)
}
"""Regex tags for ``[heading=1]`` and ``[headline=1]``, levels 1 and 2.

A regex tag whose match holds other tags, for ``extra_tags``. The built-in
profiles parse their headings, so none of their regex tags holds a tag.
"""

SITE_PROFILE = "site"
"""A profile for a made-up site on Gazelle, written by the ``site_profiles`` fixture."""

SITE_TOML = r"""
description = "A made-up site that runs Gazelle"
layers = ["gazelle"]

exclude_tags = ["aud", "audio", "mp3", "rule"]

[tags.heading_5]
role = "heading"
variant = "5"
open = "====="
close = "====="

[tags.important]
role = "bold"

[tags.php]
template = "`{content}`"
template_block = "```\n{content}\n```"
raw = true

[tags.codeblock]
template = "```\n{content}\n```"
template_with_attr = "```{attr}\n{content}\n```"
raw = true

[tags.wiki_link]
pattern = '\[\[((?:(?!\[\[)[^\]\n])+)\]\]'
replace = '[{1}](https://example.org/wiki.php?action=article&name={1|query})'

[tags.artist]
template = "[{content}](https://example.org/artist.php?artistname={text|query})"
single_line = true

[tags.user]
template = "[{content}](https://example.org/user.php?action=search&search={text|query})"
single_line = true

[tags.torrent_group]
template = "[{content}](https://example.org/torrents.php?searchstr={text|query})"
single_line = true

[tags.torrent_group]
template = "[{content}](https://example.org/torrents.php?searchstr={text|query})"
single_line = true

[tags.rule_prefixed]
pattern = '\[rule\]\s*+((?-i:[rh]))(\d++(?:\.\d++)*+)\s*+\[/rule\]'
replace = '[{2}](https://example.org/rules.php?p=upload#{1|query}{2|query})'

[tags.rule_bare]
pattern = '\[rule\]\s*+(\d++(?:\.\d++)*+)\s*+\[/rule\]'
replace = '[{1}](https://example.org/rules.php?p=upload#r{1|query})'

[tags.youtube_attr]
pattern = '\[youtube=([^\[\]]+)\](?!(?:(?!\[youtube[=\]]).)*?\[/youtube\])'
replace = "<https://www.youtube.com/watch?v={1|url}>"

[tags.youtube_url]
pattern = '\[youtube\]\s*(https?://[^\s\[]+)\s*\[/youtube\]'
replace = "<{1|url}>"

[tags.youtube]
template = "<https://www.youtube.com/watch?v={text|url}>"
template_with_attr = "<https://www.youtube.com/watch?v={attr|url}>"

[tags.vimeo_attr]
pattern = '\[vimeo=([^\[\]]+)\](?!(?:(?!\[vimeo[=\]]).)*?\[/vimeo\])'
replace = "https://vimeo.com/{1|url}"

[tags.vimeo_url]
pattern = '\[vimeo\]\s*(https?://[^\s\[]+)\s*\[/vimeo\]'
replace = "{1|url}"

[tags.vimeo]
template = "https://vimeo.com/{text|url}"
template_with_attr = "https://vimeo.com/{attr|url}"

[tags.twitch_attr]
pattern = '\[twitch=([^\[\]]+)\](?!(?:(?!\[twitch[=\]]).)*?\[/twitch\])'
replace = "https://www.twitch.tv/{1|url}"

[tags.twitch_url]
pattern = '\[twitch\]\s*(https?://[^\s\[]+)\s*\[/twitch\]'
replace = "{1|url}"

[tags.twitch]
template = "https://www.twitch.tv/{text|url}"
template_with_attr = "https://www.twitch.tv/{attr|url}"

[tags.vid_attr]
pattern = '\[vid=([^\[\]]+)\](?!(?:(?!\[vid[=\]]).)*?\[/vid\])'
replace = "{1|url}"

[tags.vid]
template = "{content}"
template_with_attr = "{attr|url}"

[tags.char_heart]
pattern = '\[char\]heart\[/char\]'
replace = "❤"

[tags.char_pound]
pattern = '\[char\]pound\[/char\]'
replace = "£"

[tags.char_yen]
pattern = '\[char\]yen\[/char\]'
replace = "¥"

[tags.char_question]
pattern = '\[char\]\?\[/char\]'
replace = "❔"
"""
"""The TOML of the ``site`` profile."""


@pytest.fixture(scope="session")
def site_profiles(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Write the ``site`` profile to a directory, to pass as a profile directory.

    The profile builds on ``gazelle`` the way a site's own profile does:
    it leaves out tags, adds a fifth heading level, links names to the
    site's pages, maps a tag to a role and embeds videos.

    :param tmp_path_factory: Pytest's factory for temporary directories.
    :returns: The directory that holds ``site.toml``.
    """
    directory = tmp_path_factory.mktemp("profiles")
    (directory / f"{SITE_PROFILE}.toml").write_text(SITE_TOML, encoding="utf-8")
    return directory


_MAX_GROWTH_EXPONENT = 1.6
_MAX_DEPTH_COST_RATIO = 2.0
_TIMER_FLOOR = 0.01
_REPEATS = 3
_REMEASURE_FACTOR = 2
_TIMER_TICKS_IN_FLOOR = 3


def _seconds[T](
    run: Callable[[T], object], value: T, timer: Callable[[], float]
) -> float:
    """Return the time of one run."""
    start = timer()
    run(value)
    return timer() - start


def _fastest_seconds[T](
    run: Callable[[T], object],
    low_value: T,
    high_value: T,
    repeats: int,
    timer: Callable[[], float],
    bound_of: Callable[[float], float],
) -> tuple[float, float]:
    """Return the least time of each input, with more rounds if ``bound_of`` fails."""
    low = high = float("inf")
    for rounds in (repeats, _REMEASURE_FACTOR * repeats):
        for _ in range(rounds):
            low = min(low, _seconds(run, low_value, timer))
            high = min(high, _seconds(run, high_value, timer))
        if high < bound_of(low):
            break
    return low, high


def _timer_floor() -> float:
    """Return the shortest time worth comparing: a few ticks of the process timer."""
    resolution = time.get_clock_info("process_time").resolution
    return max(_TIMER_FLOOR, _TIMER_TICKS_IN_FLOOR * resolution)


def _check_arguments(low: int, high: int, repeats: int) -> None:
    """Reject sizes and repeat counts the timing checks cannot use."""
    if low < 1 or repeats < 1:
        msg = f"size ({low}) and repeats ({repeats}) must be at least 1"
        raise ValueError(msg)
    if high <= low:
        msg = f"the second size ({high}) must be larger than the first ({low})"
        raise ValueError(msg)


def assert_scales_linearly[T](
    build: Callable[[int], T],
    run: Callable[[T], object],
    *,
    small: int,
    large: int,
    repeats: int = _REPEATS,
    timer: Callable[[], float] = time.process_time,
) -> None:
    """Assert that the time of ``run`` grows no faster than roughly linearly.

    Time the same call on inputs of two sizes. Linear work takes
    ``large / small`` times as long, quadratic work takes its square, and
    the check fails between the two (``_MAX_GROWTH_EXPONENT``). Comparing
    two sizes needs no baseline of a different workload, and a constant
    factor per unit of input cancels out. A fixed cost does not cancel: it
    loosens the check, so keep it small. Inputs are built before timing, so
    building them is not part of the measure. The time is CPU time. The two
    sizes run in turn, ``repeats`` times each, and each keeps its fastest
    run, so a burst of load tends to hit both. When the large size is over
    its bound, the check measures ``2 * repeats`` more rounds and judges the
    fastest run of all of them, so a spike of load that covered every first
    round does not fail it. This makes the check less sensitive to load, not
    immune to it: work that grows faster than linearly fails unless load
    slows every small run, which taking the least of ``repeats`` to
    ``3 * repeats`` runs makes unlikely. A size or ``repeats`` below 1, or a
    ``large`` that is not larger than ``small``, raises ``ValueError``.

    :param build: Build the input for a size.
    :param run: The call to time, given the input.
    :param small: The smaller input size.
    :param large: The larger input size.
    :param repeats: How many times to run each size.
    :param timer: The clock, in seconds. Tests of this helper pass a fake.
    """
    _check_arguments(small, large, repeats)
    growth = math.pow(large / small, _MAX_GROWTH_EXPONENT)
    floor = _timer_floor()

    def bound_of(small_seconds: float) -> float:
        return small_seconds * growth + floor

    small_time, large_time = _fastest_seconds(
        run, build(small), build(large), repeats, timer, bound_of
    )
    bound = bound_of(small_time)
    assert large_time < bound, (
        f"time grew from {small_time:.4f}s at {small} to {large_time:.4f}s at "
        f"{large}, more than the bound of {bound:.4f}s for linear growth"
    )


def assert_cost_independent_of_depth[T](
    build: Callable[[int], T],
    run: Callable[[T], object],
    *,
    shallow: int,
    deep: int,
    max_ratio: float = _MAX_DEPTH_COST_RATIO,
    timer: Callable[[], float] = time.process_time,
) -> None:
    """Assert that ``run`` costs about the same on shallow and deep inputs.

    ``build(depth)`` must make inputs with the same number of tags at every
    depth. Growth in the input size cannot show work that scales with the
    nesting cap, because the depth stops growing there. This check does:
    work per tag that scans a stack ``deep`` levels high costs about
    ``deep / shallow`` times as much as one that scans ``shallow`` levels.
    The bound leaves room for ordinary differences in constant factors. A
    depth below 1, or a ``deep`` that is not larger than ``shallow``, raises
    ``ValueError``.

    :param build: Build the input for a depth.
    :param run: The call to time, given the input.
    :param shallow: The smaller depth.
    :param deep: The larger depth.
    :param max_ratio: How many times as long the deep input may take.
    :param timer: The clock, in seconds. Tests of this helper pass a fake.
    """
    _check_arguments(shallow, deep, _REPEATS)
    floor = _timer_floor()

    def bound_of(shallow_seconds: float) -> float:
        return shallow_seconds * max_ratio + floor

    shallow_time, deep_time = _fastest_seconds(
        run, build(shallow), build(deep), _REPEATS, timer, bound_of
    )
    bound = bound_of(shallow_time)
    assert deep_time < bound, (
        f"time grew from {shallow_time:.4f}s at depth {shallow} to "
        f"{deep_time:.4f}s at depth {deep}, more than the bound of {bound:.4f}s"
    )


def read_fixture(profile: str, name: str, ext: str) -> str:
    """Read a fixture file from ``tests/fixtures/<profile>/<name>.<ext>``.

    :param profile: Subdirectory name under fixtures.
    :param name: Base filename without extension.
    :param ext: File extension without the leading dot.
    :returns: File contents as a string.
    """
    return (FIXTURES_DIR / profile / f"{name}.{ext}").read_text(encoding="utf-8")


def golden_cases() -> list[tuple[str, str]]:
    """Find every profile fixture that needs a ``<name>.md`` golden file.

    Walk each subdirectory of ``tests/fixtures`` except the preset
    fixtures, so a new profile's fixtures run without touching the tests.
    The matrix input ``matrix.bbcode`` is left to the matrix test.

    :returns: Sorted ``(profile, name)`` pairs, one per ``.bbcode`` file.
    """
    return [
        (directory.name, source.stem)
        for directory in sorted(FIXTURES_DIR.iterdir())
        if directory.is_dir() and directory.name != PRESET_FIXTURES
        for source in sorted(directory.glob("*.bbcode"))
        if source.stem != MATRIX_NAME
    ]


def assert_golden(path: Path, actual: str) -> None:
    """Compare ``actual`` with a golden file, or rewrite the file to match.

    Set ``UPDATE_GOLDENS=1`` to write ``actual`` to ``path`` instead of
    comparing. A rewrite fails the test, so a run that changed a golden
    file can never pass: review the diff, then run again without the flag.

    :param path: The golden file.
    :param actual: The text the code produced.
    """
    if os.environ.get("UPDATE_GOLDENS") == "1":
        if path.is_file() and path.read_text(encoding="utf-8") == actual:
            return
        path.write_text(actual, encoding="utf-8")
        pytest.fail(
            f"rewrote {path.relative_to(FIXTURES_DIR)}; review it and run again"
        )
    assert path.is_file(), f"{path} is missing; create it with UPDATE_GOLDENS=1"
    assert actual == path.read_text(encoding="utf-8")
