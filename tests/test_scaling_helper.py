"""Test the helpers that check how running time grows with input size."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.conftest import assert_cost_independent_of_depth, assert_scales_linearly

if TYPE_CHECKING:
    from collections.abc import Callable


class _Clock:
    """A fake timer, at zero to start, that advances only as the timed call says."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        """Return the current time."""
        return self.now

    def costing(self, seconds: Callable[[int], float]) -> Callable[[int], None]:
        """Return a call that advances the clock by ``seconds(size)``."""

        def run(size: int) -> None:
            self.now += seconds(size)

        return run


def _identity(size: int) -> int:
    """Build an input that is just its size."""
    return size


class TestAssertScalesLinearly:
    """Accept work that grows with the input and reject work that grows faster."""

    def test_accepts_linear_work(self) -> None:
        """Pass for a call whose time is proportional to the input size."""
        clock = _Clock()
        assert_scales_linearly(
            _identity,
            clock.costing(lambda n: n * 1e-3),
            small=100,
            large=800,
            timer=clock,
        )

    def test_rejects_quadratic_work(self) -> None:
        """Fail for a call whose time grows with the square of the input size."""
        clock = _Clock()
        with pytest.raises(AssertionError, match="grew"):
            assert_scales_linearly(
                _identity,
                clock.costing(lambda n: n * n * 1e-5),
                small=100,
                large=800,
                timer=clock,
            )

    def test_builds_the_input_outside_the_timed_call(self) -> None:
        """Leave the time spent building an input out of the measure."""
        clock = _Clock()

        def slow_build(size: int) -> int:
            clock.now += size * size
            return size

        assert_scales_linearly(
            slow_build,
            clock.costing(lambda n: n * 1e-3),
            small=100,
            large=800,
            timer=clock,
        )

    def test_keeps_the_fastest_run(self) -> None:
        """Ignore a run that a stall made slow."""
        clock = _Clock()
        runs = iter([50.0, 0.8, 0.1, 0.8, 0.1, 0.8])

        def run(_size: int) -> None:
            clock.now += next(runs)

        assert_scales_linearly(
            _identity, run, small=100, large=800, timer=clock, repeats=3
        )

    def test_alternates_between_the_sizes(self) -> None:
        """Time the two sizes in turn, so a spike of load hits both."""
        clock = _Clock()
        sizes: list[int] = []

        def run(size: int) -> None:
            sizes.append(size)
            clock.now += size * 1e-3

        assert_scales_linearly(
            _identity, run, small=100, large=800, timer=clock, repeats=2
        )
        assert sizes == [100, 800, 100, 800]

    def test_measures_again_after_a_spike_in_every_first_round(self) -> None:
        """Pass when the large size is slow only in the first ``repeats`` rounds."""
        clock = _Clock()
        large_runs = 0

        def run(size: int) -> None:
            nonlocal large_runs
            if size == 100:
                clock.now += 0.1
                return
            large_runs += 1
            clock.now += 8.0 if large_runs <= 3 else 0.8

        assert_scales_linearly(
            _identity, run, small=100, large=800, timer=clock, repeats=3
        )
        assert large_runs == 9

    def test_gives_up_after_measuring_again(self) -> None:
        """Fail, after the extra rounds, when the large size is slow in all of them."""
        clock = _Clock()
        sizes: list[int] = []

        def run(size: int) -> None:
            sizes.append(size)
            clock.now += size * size * 1e-5

        with pytest.raises(AssertionError, match="grew"):
            assert_scales_linearly(
                _identity, run, small=100, large=800, timer=clock, repeats=3
            )
        assert sizes == [100, 800] * 9

    @pytest.mark.parametrize(
        ("small", "large", "repeats"),
        [
            pytest.param(10, 10, 3, id="same-size"),
            pytest.param(10, 5, 3, id="smaller-large"),
            pytest.param(0, 10, 3, id="zero-small"),
            pytest.param(10, 20, 0, id="no-repeats"),
        ],
    )
    def test_rejects_unusable_arguments(
        self, small: int, large: int, repeats: int
    ) -> None:
        """Fail early, with a clear error, for sizes and repeat counts it cannot use."""
        with pytest.raises(ValueError, match="must be"):
            assert_scales_linearly(
                _identity,
                lambda _n: None,
                small=small,
                large=large,
                repeats=repeats,
            )


class TestAssertCostIndependentOfDepth:
    """Accept work whose cost ignores the depth and reject work that scans it."""

    def test_accepts_cost_that_ignores_depth(self) -> None:
        """Pass for a call that takes as long at every depth."""
        clock = _Clock()
        assert_cost_independent_of_depth(
            _identity,
            clock.costing(lambda _depth: 1.0),
            shallow=10,
            deep=100,
            timer=clock,
        )

    def test_measures_again_after_a_spike_in_every_first_round(self) -> None:
        """Pass when the deep input is slow only in the first rounds."""
        clock = _Clock()
        deep_runs = 0

        def run(depth: int) -> None:
            nonlocal deep_runs
            if depth == 10:
                clock.now += 1.0
                return
            deep_runs += 1
            clock.now += 9.0 if deep_runs <= 3 else 1.0

        assert_cost_independent_of_depth(
            _identity, run, shallow=10, deep=100, timer=clock
        )
        assert deep_runs == 9

    def test_rejects_cost_that_scans_the_depth(self) -> None:
        """Fail for a call whose time grows with the depth."""
        clock = _Clock()
        with pytest.raises(AssertionError, match="depth"):
            assert_cost_independent_of_depth(
                _identity,
                clock.costing(lambda depth: 1.0 + depth * 0.05),
                shallow=10,
                deep=100,
                timer=clock,
            )

    def test_allows_the_given_ratio(self) -> None:
        """Pass a call that grows with the depth by less than ``max_ratio``."""
        clock = _Clock()
        assert_cost_independent_of_depth(
            _identity,
            clock.costing(lambda depth: 1.0 + depth * 0.05),
            shallow=10,
            deep=100,
            max_ratio=5.0,
            timer=clock,
        )

    def test_rejects_a_deep_input_that_is_not_deeper(self) -> None:
        """Fail early when the two depths do not differ."""
        with pytest.raises(ValueError, match="must be"):
            assert_cost_independent_of_depth(
                _identity, lambda _n: None, shallow=10, deep=10
            )
