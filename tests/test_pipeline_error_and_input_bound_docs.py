"""Two things the package says about itself, checked against what it does (#264).

**`PipelineError`.** Its docstring said "Currently reserved for future use"
from the first commit, while all three primitives produced one. Measured on
`main` (3.11.14 and 3.12.12):

    dispatch_tool_calls (default fail-fast) -> raises PipelineError("ValueError('bad input')")
    process(return_exceptions=True)         -> [PipelineError("item at index 0: fn raised
                                                CancelledError, ...")]
    stream(return_exceptions=True)          -> the same

**The `stream` input bound.** The README said the producer "never runs more
than `queue_size` items ahead of the consumers" and that the items waiting are
"bounded by `queue_size` (plus at most `concurrency` in flight)". The producer
has already taken an item from the source when its `put` blocks, so both are
one short. Measured with every consumer parked on an event:

    queue_size  concurrency   left the source, not started   not finished
         1           1                   2                        3
         8           2                   9                       11
        50          10                  51                       61

`tests/test_stream_result_retention.py` (`_INPUT_BOUND = _QUEUE + _CONC + 1`)
and a comment in `tests/test_stream.py` already said so.

Nothing here changes behaviour. The behaviour arms below pass against the
code before #264 and are the controls; the arms that read the docstring or
the README are the ones that fail if either statement regresses. The bound is
measured with an `asyncio.Event` and counters, in loop steps: no sleeps and
no wall-clock thresholds.
"""

from __future__ import annotations

import ast
import asyncio
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from async_pipelines import (
    PipelineError,
    PipelineTimeoutError,
    StreamMetrics,
    ToolCall,
    ToolNotFoundError,
    ToolRegistry,
    dispatch_tool_calls,
    process,
    stream,
)

_ROOT = Path(__file__).resolve().parent.parent


def _one_line(text: str) -> str:
    return " ".join(text.split())


_DOC = _one_line(PipelineError.__doc__ or "")
_README = _one_line((_ROOT / "README.md").read_text(encoding="utf-8"))


# ----------------------------------------------------------------------
# PipelineError
# ----------------------------------------------------------------------


async def _stray_cancel(_: object) -> None:
    """Raise `CancelledError` in a task nobody cancelled (#163's shape)."""
    fut = asyncio.get_running_loop().create_future()
    fut.cancel()
    await fut


async def _one_item() -> AsyncIterator[int]:
    yield 1


def _registry() -> ToolRegistry:
    reg = ToolRegistry()

    @reg.tool("boom")
    async def boom(args: dict) -> None:
        raise ValueError("bad input")

    @reg.tool("stray")
    async def stray(args: dict) -> None:
        await _stray_cancel(args)

    @reg.tool("hang")
    async def hang(args: dict) -> None:
        await asyncio.Event().wait()

    return reg


async def _dispatch_case() -> PipelineError:
    with pytest.raises(PipelineError) as info:
        await dispatch_tool_calls([ToolCall(id="t1", name="boom")], registry=_registry())
    assert str(info.value) == "ValueError('bad input')"
    assert isinstance(info.value.__cause__, ValueError)
    return info.value


async def _process_case() -> PipelineError:
    out = await process([1], _stray_cancel, concurrency=1, return_exceptions=True)
    assert len(out) == 1
    assert isinstance(out[0].__cause__, asyncio.CancelledError)
    return out[0]  # type: ignore[return-value]


async def _stream_case() -> PipelineError:
    out = await stream(
        _one_item(), _stray_cancel, concurrency=1, queue_size=1, return_exceptions=True
    )
    assert len(out) == 1
    assert isinstance(out[0].__cause__, asyncio.CancelledError)
    return out[0]  # type: ignore[return-value]


_CASES = {
    "dispatch_tool_calls": _dispatch_case,
    "process": _process_case,
    "stream": _stream_case,
}


@pytest.mark.parametrize("primitive", sorted(_CASES))
async def test_primitive_produces_a_pipeline_error(primitive: str) -> None:
    """Control: the issue's three cases. Green before and after #264."""
    err = await _CASES[primitive]()
    assert type(err) is PipelineError


@pytest.mark.parametrize("primitive", sorted(_CASES))
async def test_docstring_names_each_primitive_that_raises_it(primitive: str) -> None:
    err = await _CASES[primitive]()
    assert type(err) is PipelineError
    # The primitive just produced one, so the docstring may not call the class
    # unused, and has to say this primitive raises it.
    assert "reserved for future use" not in _DOC.lower(), _DOC
    assert f"``{primitive}``" in _DOC, _DOC


def test_docstring_does_not_call_the_class_unused() -> None:
    lowered = _DOC.lower()
    assert "currently reserved" not in lowered
    assert "for future use;" not in lowered
    # The sentence that was wrong about the default path, too: the originating
    # exception does not simply propagate from `dispatch_tool_calls`.
    assert "lets the originating exception propagate" not in lowered


@pytest.mark.parametrize(
    "symbol", ["PipelineTimeoutError", "ToolNotFoundError", "ExceptionGroup", "__cause__"]
)
def test_docstring_names_the_shapes_it_describes(symbol: str) -> None:
    assert f"``{symbol}``" in _DOC, _DOC


# The remaining PipelineError tests run the other sentences of the docstring.
# They pin current behaviour only (controls); #90 may change these shapes, and
# then both the docstring and these arms change with it.


async def test_process_does_not_wrap_what_fn_raises() -> None:
    async def fn(x: int) -> int:
        raise ValueError("bad input")

    with pytest.raises(ExceptionGroup) as info:
        await process([1], fn, concurrency=1)
    assert [type(e) for e in info.value.exceptions] == [ValueError]


async def test_stream_does_not_wrap_what_fn_raises() -> None:
    async def fn(x: int) -> int:
        raise ValueError("bad input")

    with pytest.raises(ExceptionGroup) as info:
        await stream(_one_item(), fn, concurrency=1, queue_size=1)
    assert [type(e) for e in info.value.exceptions] == [ValueError]


async def test_process_fail_fast_stray_cancel_travels_in_the_group() -> None:
    with pytest.raises(ExceptionGroup) as info:
        await process([1], _stray_cancel, concurrency=1)
    assert [type(e) for e in info.value.exceptions] == [PipelineError]
    assert isinstance(info.value.exceptions[0].__cause__, asyncio.CancelledError)


async def test_stream_source_stray_cancel_is_a_pipeline_error() -> None:
    async def source() -> AsyncIterator[int]:
        yield 1
        await _stray_cancel(None)

    async def fn(x: int) -> int:
        return x

    with pytest.raises(ExceptionGroup) as info:
        await stream(source(), fn, concurrency=1, queue_size=1, return_exceptions=True)
    assert [type(e) for e in info.value.exceptions] == [PipelineError]
    assert str(info.value.exceptions[0]).startswith("the producer raised CancelledError")


async def test_dispatch_stray_cancel_is_wrapped_like_any_tool_failure() -> None:
    with pytest.raises(PipelineError) as info:
        await dispatch_tool_calls([ToolCall(id="t1", name="stray")], registry=_registry())
    inner = info.value.__cause__
    assert type(inner) is PipelineError
    assert isinstance(inner.__cause__, asyncio.CancelledError)


async def test_dispatch_unregistered_name_is_not_a_pipeline_error() -> None:
    with pytest.raises(ToolNotFoundError) as info:
        await dispatch_tool_calls([ToolCall(id="t1", name="absent")], registry=_registry())
    assert not isinstance(info.value, PipelineError)


async def test_all_three_raise_the_subclass_when_a_deadline_fires() -> None:
    async def hang(_: object) -> None:
        await asyncio.Event().wait()  # never set: only the deadline ends it

    with pytest.raises(PipelineTimeoutError):
        await dispatch_tool_calls(
            [ToolCall(id="t1", name="hang")], registry=_registry(), timeout=0.01
        )
    with pytest.raises(ExceptionGroup) as info:
        await process([1], hang, concurrency=1, timeout=0.01)
    assert [type(e) for e in info.value.exceptions] == [PipelineTimeoutError]
    with pytest.raises(ExceptionGroup) as info:
        await stream(_one_item(), hang, concurrency=1, queue_size=1, timeout=0.01)
    assert [type(e) for e in info.value.exceptions] == [PipelineTimeoutError]


# ----------------------------------------------------------------------
# The stream input bound
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class _Ahead:
    """How far the source got ahead of `fn`, for one `stream` run."""

    # With every consumer parked and the producer blocked:
    stalled_not_started: int
    stalled_not_finished: int
    stalled_in_flight: int
    # Highest value at any pull over the whole run, parked or flowing:
    max_not_started: int
    max_not_finished: int
    max_queue_depth: int
    n_results: int


# Loop steps with no further pull before the run counts as stalled. One step
# runs every ready task, so a pipeline that can still move pulls within two.
_QUIET_STEPS = 10
_STEP_CAP = 100_000


async def _measure(queue_size: int, concurrency: int) -> _Ahead:
    n = 4 * (queue_size + concurrency + 1)
    pulled = started = finished = 0
    max_not_started = max_not_finished = 0
    gate = asyncio.Event()

    async def source() -> AsyncIterator[int]:
        nonlocal pulled, max_not_started, max_not_finished
        for i in range(n):
            pulled += 1  # the item has left the source
            max_not_started = max(max_not_started, pulled - started)
            max_not_finished = max(max_not_finished, pulled - finished)
            yield i

    async def fn(x: int) -> int:
        nonlocal started, finished
        started += 1
        await gate.wait()
        await asyncio.sleep(0)  # one loop step in flight once the gate is open
        finished += 1
        return x

    metrics = StreamMetrics()
    run = asyncio.ensure_future(
        stream(source(), fn, concurrency=concurrency, queue_size=queue_size, metrics=metrics)
    )
    try:
        quiet = steps = 0
        seen = -1
        while quiet < _QUIET_STEPS:
            await asyncio.sleep(0)
            steps += 1
            assert steps < _STEP_CAP, "stream never stalled behind the closed gate"
            assert not run.done(), "stream finished with the gate closed"
            quiet = quiet + 1 if pulled == seen else 0
            seen = pulled
        stalled = (pulled - started, pulled - finished, started - finished)
        gate.set()
        results = await run
    finally:
        run.cancel()
    assert pulled == n
    return _Ahead(
        stalled_not_started=stalled[0],
        stalled_not_finished=stalled[1],
        stalled_in_flight=stalled[2],
        max_not_started=max_not_started,
        max_not_finished=max_not_finished,
        max_queue_depth=metrics.max_queue_depth,
        n_results=len(results),
    )


_SETTINGS = [(1, 1), (8, 2), (50, 10), (3, 7), (1, 5)]


@pytest.mark.parametrize(("queue_size", "concurrency"), _SETTINGS)
async def test_source_runs_one_item_past_the_queue(queue_size: int, concurrency: int) -> None:
    """Control: the measurement itself. Green before and after #264."""
    got = await _measure(queue_size, concurrency)
    assert got.n_results == 4 * (queue_size + concurrency + 1)
    assert got.stalled_in_flight == concurrency
    assert got.stalled_not_started == got.max_not_started == queue_size + 1
    assert got.stalled_not_finished == got.max_not_finished == queue_size + 1 + concurrency
    # The metric reads the queue and cannot see the item in the producer's hand.
    assert got.max_queue_depth == queue_size


async def test_measurement_agrees_with_the_retention_tests_own_bound() -> None:
    """Control: the number `test_stream_result_retention.py` already used."""
    from tests import test_stream_result_retention as retention

    got = await _measure(retention._QUEUE, retention._CONC)
    assert got.max_not_finished == retention._INPUT_BOUND


def _evaluate(expression: str, *, queue_size: int, concurrency: int) -> int:
    """Evaluate a README bound such as ``queue_size + 1 + concurrency``."""
    names = {"queue_size": queue_size, "concurrency": concurrency}

    def walk(node: ast.AST) -> int:
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return walk(node.left) + walk(node.right)
        if isinstance(node, ast.Name) and node.id in names:
            return names[node.id]
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return node.value
        raise AssertionError(f"README bound {expression!r} is not a sum of names and ints")

    return walk(ast.parse(expression, mode="eval"))


# Each README sentence that states the bound: a pattern capturing the
# backticked expression, and which measurement it is a bound on.
_README_BOUNDS = {
    "primitives list": (
        r"the producer never runs more than `([^`]+)` items ahead of the consumers",
        "max_not_started",
    ),
    "kafka snippet comment": (
        r"# `([^`]+)` messages can be out of Kafka and not yet started",
        "max_not_started",
    ),
    "backpressure section, waiting": (
        r"\*\*input items waiting to be processed\*\* is bounded by `([^`]+)`",
        "max_not_started",
    ),
    "backpressure section, unfinished": (
        r"no more than `([^`]+)` items have left the source without being finished",
        "max_not_finished",
    ),
}


@pytest.mark.parametrize("place", sorted(_README_BOUNDS))
async def test_readme_bound_is_the_measured_maximum(place: str) -> None:
    pattern, field = _README_BOUNDS[place]
    found = re.findall(pattern, _README)
    assert len(found) == 1, f"README {place}: expected one bound sentence, found {found}"
    for queue_size, concurrency in _SETTINGS:
        stated = _evaluate(found[0], queue_size=queue_size, concurrency=concurrency)
        measured = getattr(await _measure(queue_size, concurrency), field)
        assert stated == measured, (place, found[0], queue_size, concurrency, stated, measured)


_WORKED_EXAMPLE = re.compile(
    r"\(`queue_size=(\d+)`, `concurrency=(\d+)`\) that is at most (\d+) items: "
    r"(\d+) in the queue, (\d+) held by the producer, (\d+) in flight"
)


async def test_readme_worked_example_is_the_measured_maximum() -> None:
    found = _WORKED_EXAMPLE.findall(_README)
    assert len(found) == 1, f"README worked example: found {found}"
    queue_size, concurrency, total, queued, held, in_flight = map(int, found[0])
    # "For the call above": the snippet has to make that call.
    assert f"call_llm, concurrency={concurrency}, queue_size={queue_size})" in _README
    got = await _measure(queue_size, concurrency)
    assert total == got.max_not_finished
    assert queued == got.max_queue_depth
    assert held == got.max_not_started - got.max_queue_depth
    assert in_flight == got.stalled_in_flight
    assert total == queued + held + in_flight


@pytest.mark.parametrize(
    "old",
    [
        "never runs more than `queue_size` items ahead",
        "while `queue_size` items are waiting to be processed",
        "is bounded by `queue_size` (plus at most `concurrency` in flight)",
    ],
)
def test_readme_no_longer_states_the_bound_one_short(old: str) -> None:
    assert old not in _README


async def test_readme_says_the_metric_does_not_count_the_held_item() -> None:
    sentence = (
        "`max_queue_depth` is read from the queue, so it tops out at `queue_size` "
        "and does not count the one item the producer holds while it waits."
    )
    assert sentence in _README
    got = await _measure(8, 2)
    assert got.max_queue_depth == 8 < got.max_not_started
    assert "does not count the one item the producer holds" in _one_line(
        StreamMetrics.__doc__ or ""
    )
