"""Test the exceptions of bbcodex."""

from __future__ import annotations

import copy
import inspect
from concurrent.futures import ProcessPoolExecutor
from typing import TYPE_CHECKING

import pytest

from bbcodex import exceptions
from bbcodex.exceptions import (
    BBCodexError,
    CircularLayerError,
    InvalidNameError,
    OutputTooLargeError,
    PresetNotFoundError,
    ProfileNotFoundError,
    UnknownTagError,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

SAMPLES: list[BBCodexError] = [
    BBCodexError("something failed"),
    UnknownTagError("kbd", 3),
    OutputTooLargeError(1_000_000),
    ProfileNotFoundError("nope"),
    PresetNotFoundError("nope"),
    InvalidNameError("../x", "preset"),
    CircularLayerError("a", ("a", "b")),
]


def _all_exception_classes() -> set[type[BBCodexError]]:
    """Find every exception class that ``bbcodex.exceptions`` defines."""
    return {
        cls
        for _, cls in inspect.getmembers(exceptions, inspect.isclass)
        if issubclass(cls, BBCodexError)
    }


@pytest.fixture(scope="module")
def worker() -> Iterator[ProcessPoolExecutor]:
    """Run one worker process, which is where the Limits page converts."""
    with ProcessPoolExecutor(max_workers=1) as pool:
        yield pool


def test_every_exception_has_a_sample() -> None:
    """Fail when an exception is added without a sample to round-trip."""
    assert {type(sample) for sample in SAMPLES} == _all_exception_classes()


@pytest.mark.parametrize(
    "error", SAMPLES, ids=[type(sample).__name__ for sample in SAMPLES]
)
def test_exception_survives_a_worker_process(
    worker: ProcessPoolExecutor, error: BBCodexError
) -> None:
    """Send an exception to a worker process and back, and get it as it was.

    A worker pickles the exception that it raises, and the parent unpickles
    it. Here the exception is pickled on its way to the worker, copied there
    and pickled on its way back, which uses the same method as a raise does.
    """
    restored = worker.submit(copy.copy, error).result()
    assert type(restored) is type(error)
    assert restored.args == error.args
    assert str(restored) == str(error)
    assert vars(restored) == vars(error)


def _refers_to_itself() -> UnknownTagError:
    """Make an exception with an attribute that is the exception."""
    error = UnknownTagError("kbd", 3)
    vars(error)["cause"] = error
    return error


def test_attribute_that_refers_to_the_exception_survives_a_worker_process(
    worker: ProcessPoolExecutor,
) -> None:
    """Rebuild an exception whose attribute is the exception, across processes."""
    restored = worker.submit(copy.deepcopy, _refers_to_itself()).result()
    assert str(restored) == "Unknown tag: [kbd] at position 3"
    assert vars(restored)["cause"] is restored


def test_attribute_that_refers_to_the_exception_survives_deepcopy() -> None:
    """Rebuild an exception whose attribute is the exception, in this process."""
    error = _refers_to_itself()
    restored = copy.deepcopy(error)
    assert restored is not error
    assert (restored.tag, restored.position) == ("kbd", 3)
    assert vars(restored)["cause"] is restored
