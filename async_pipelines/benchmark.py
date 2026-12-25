"""1000-doc benchmark: serial vs async vs async+batched (issue #4).

A `Workload` defines the task: `n_docs` documents through a 2-LLM-call
pipeline, where each call takes `llm_call_seconds` to complete. The
benchmark times three implementations:

- `SerialPipeline` — naive sequential loop. The baseline.
- `AsyncPipeline` — bounded fan-out across items, using the existing
  `process(items, fn, concurrency)` primitive from #1.
- `BatchedAsyncPipeline` — same fan-out, plus batched LLM calls (one
  consolidated request per batch instead of one per doc). Mirrors the
  shape of Anthropic's Batch API for nightly evals etc.

`FakeLLM` is the synthetic in-process LLM used in CI: deterministic
latency via `asyncio.sleep`. The benchmark's *speedup ratios* are
load-bearing and meaningful with the fake; absolute wall-clock is per
the simulated latency. Real-Anthropic-API mode is a documented
swap: anything matching the `LLMClient` Protocol works for the serial and
async pipelines (D-007). The batched pipeline's callers are a separate seam:
`make_batch_caller` never calls the client it is given, so a real batched
row needs a real batch endpoint in its place (D-008, #181).
"""

from __future__ import annotations

import asyncio
import copy
import itertools
import json
import math
import time
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence, Set
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .core import _refuse_bare_string, process
from .io_utils import atomic_write_text


def _require_duration_seconds(value: object, field: str) -> float:
    """Return `value` as a duration in seconds, or raise `ValueError`.

    The rule the three integer fields of `Workload` already apply, extended to
    the two *latency* seams that were checked with `math.isfinite` alone (#96).

    `bool` is rejected for the reason `Workload.__post_init__`'s own comment
    gives for the integer fields -- "bool subclasses int and flattens operator
    intent" -- and the consequence here is larger than for an integer field.
    Measured: `asyncio.sleep(True)` sleeps **1.002 s** where the default
    `llm_call_seconds` is `0.020`, so `llm_call_seconds=True` silently rewrites
    every published throughput figure by a factor of 50. That is the exact harm
    the same comment names for `NaN`.

    It also corrupted the JSON contract. `Workload.to_dict` is documented as
    pinning the shape for "downstream JSON consumers (notebook, CI parser,
    dashboard)", and `True` emitted::

        {"n_docs": 4, "llm_call_seconds": true, "concurrency": 32, "batch_size": 8}

    a JSON *boolean* in a numeric field -- rejected by a typed consumer,
    silently propagated into arithmetic by a loose one.

    Non-numeric types raise `ValueError` here rather than reaching
    `math.isfinite` and coming back as a raw `TypeError`, so this class keeps
    one exception contract.

    Deliberately still accepted: a plain `int` (a whole number of seconds is a
    legitimate duration, and the annotation is `float`) and `0.0` (no simulated
    latency, which the existing `>= 0.0` allows on purpose). This is a guard on
    type and sign, not a requirement that the value be a `float` instance.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a finite number >= 0.0; got {value!r}")
    # `math.isfinite(10**400)` raises OverflowError rather than returning False
    # (#153), escaping the one-exception contract above; such an int is not a
    # finite duration, so it takes the same ValueError.
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite or value < 0.0:
        raise ValueError(f"{field} must be a finite number >= 0.0; got {value!r}")
    return float(value)


@dataclass(frozen=True)
class Workload:
    """The task definition.

    `n_docs` documents pass through `llm1` and then `llm2`. The total
    LLM work per doc is `2 * llm_call_seconds` in serial; the fan-out
    and batching pipelines compress that based on concurrency / batch
    structure.
    """

    n_docs: int
    llm_call_seconds: float = 0.020
    """Per-call simulated latency. 20 ms approximates a fast cheap-model
    completion against a warmed-up service."""
    concurrency: int = 32
    """Bounded fan-out width for async / batched pipelines."""
    batch_size: int = 8
    """Documents per batch in the batched pipeline; 1 means no
    batching (and the batched pipeline degenerates to AsyncPipeline)."""

    def __post_init__(self) -> None:
        # `n_docs=0` produces an empty docs list and a near-zero duration —
        # speedup math then divides by zero or yields `inf`. The other three
        # fields are also validated at pipeline-constructor time (#28), but
        # surfacing the failure at the Workload construction site points the
        # operator at the misconfigured input instead of an inner factory call.
        # Integer + finite guards (#32). Pre-#32 NaN/Infinity/fractional/bool
        # slipped past sign-only checks: NaN propagates into asyncio.Semaphore
        # / Queue at runtime as cryptic deep TypeErrors; fractional silently
        # truncates downstream; bool subclasses int and flattens operator
        # intent. NaN llm_call_seconds skews the published throughput numbers
        # because the simulated-latency sleep becomes platform-dependent.
        if not isinstance(self.n_docs, int) or isinstance(self.n_docs, bool):
            raise ValueError(f"n_docs must be an int; got {self.n_docs!r}")
        if self.n_docs < 1:
            raise ValueError(f"n_docs must be >= 1; got {self.n_docs}")
        # `bool` was the one hazard this field's own comment names and its own
        # guard missed, while the three integer fields around it all reject it
        # (#96). See `_require_duration_seconds`.
        _require_duration_seconds(self.llm_call_seconds, "llm_call_seconds")
        if not isinstance(self.concurrency, int) or isinstance(self.concurrency, bool):
            raise ValueError(f"concurrency must be an int; got {self.concurrency!r}")
        if self.concurrency < 1:
            raise ValueError(f"concurrency must be >= 1; got {self.concurrency}")
        if not isinstance(self.batch_size, int) or isinstance(self.batch_size, bool):
            raise ValueError(f"batch_size must be an int; got {self.batch_size!r}")
        if self.batch_size < 1:
            raise ValueError(f"batch_size must be >= 1; got {self.batch_size}")

    def to_dict(self) -> dict[str, Any]:
        """JSON-stable dict of the four fields. Pinning the surface here so
        downstream JSON consumers (notebook, CI parser, dashboard) aren't
        coupled to `dataclasses.asdict`'s greedy behavior — a future
        internal-only field on `Workload` shouldn't ship in the JSON
        contract. Mirrors the observability-parity pattern landed in
        rag-production-kit#51 / llm-cost-optimizer#51/#53 (2026-06-01).
        """
        return {
            "n_docs": self.n_docs,
            "llm_call_seconds": self.llm_call_seconds,
            "concurrency": self.concurrency,
            "batch_size": self.batch_size,
        }


@dataclass(frozen=True)
class RunResult:
    """Output of one pipeline's `run`."""

    pipeline_name: str
    n_docs: int
    duration_seconds: float
    #: Throughput, or ``None`` when ``duration_seconds`` is zero and the rate is
    #: therefore undefined. ``float | None`` for the same reason
    #: ``speedup_vs_serial`` is: a run that took no measurable time is
    #: *infinitely fast*, and ``0.0`` reads as the slowest-possible result on
    #: the one column a reader scans to see whether async helped (#94).
    docs_per_second: float | None
    speedup_vs_serial: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Ingress copy (#100). `frozen=True` says this object cannot change, and
        # `extra` is its one mutable field -- so a caller who keeps a reference
        # to the dict they passed in can change a "frozen" result afterwards.
        # Measured before this:
        #
        #     src = {"nested": {"k": "original"}}
        #     r = RunResult(..., extra=src)
        #     src["nested"]["k"] = "MUTATED"; src["added"] = "AFTER"
        #     -> r.extra == {'nested': {'k': 'MUTATED'}, 'added': 'AFTER'}
        #
        # A *new top-level key* appeared on a frozen result after construction.
        #
        # Deep, not shallow: `to_dict`'s copy was shallow and that is exactly
        # the half that failed. And placing it here rather than at each call
        # site is what fixes `attach_speedup`, which passes `extra=r.extra`
        # straight through -- its outputs shared one dict with its inputs while
        # its docstring said "Returns a new list".
        #
        # `object.__setattr__` because the dataclass is frozen; this is the
        # documented way to normalize a field in a frozen `__post_init__`.
        object.__setattr__(self, "extra", copy.deepcopy(self.extra))

    def to_dict(self) -> dict[str, Any]:
        """JSON-stable dict of the six fields; same rationale as
        `Workload.to_dict`. `extra` is **deep**-copied, on the way in
        (`__post_init__`) and on the way out, so neither the caller's original
        dict nor the returned one aliases this frozen `RunResult` (#100).

        It used to be shallow-copied here and not copied at all on the way in,
        and the docstring claimed that made callers unable to mutate the result.
        True at depth 1, false at depth 2::

            d = r.to_dict()
            d["extra"]["top"] = "X"          -> r.extra unchanged
            d["extra"]["nested"]["k"] = "X"  -> r.extra["nested"]["k"] == "X"
            d["extra"]["items"].append("X")  -> r.extra["items"] grew

        The end of that chain is the published artifact: a caller mutating a
        nested value in the dict this method hands back changed the number
        `dump_benchmark_json` wrote to `docs/benchmarks.json`.

        `speedup_vs_serial` is preserved as `None` when **unattached** —
        i.e. no serial baseline has been computed: the `run_pipeline`
        default before `attach_speedup` runs, or a result set with no
        `serial` row at all (in which case *every* row is `None`). It is
        NOT a marker for "this is the serial row": after `attach_speedup`
        the serial row carries its self-ratio `1.0` (see the shipped
        `docs/benchmarks.json` and the README's `1.00×` cell). A JSON
        consumer therefore skips the speedup column for `None` rows — the
        no-baseline case — not for the serial row.
        """
        return {
            "pipeline_name": self.pipeline_name,
            "n_docs": self.n_docs,
            "duration_seconds": self.duration_seconds,
            "docs_per_second": self.docs_per_second,
            "speedup_vs_serial": self.speedup_vs_serial,
            "extra": copy.deepcopy(self.extra),
        }


class LLMClient(Protocol):
    """Single-method seam for the LLM call.

    Real-API adapters (Anthropic SDK wrapper) conform by implementing
    `async __call__(prompt: str) -> str`. `FakeLLM` is the synthetic
    reference; everything else is BYO.
    """

    async def __call__(self, prompt: str) -> str: ...


@dataclass
class FakeLLM:
    """Synthetic LLM: returns a deterministic echo after a sleep.

    The sleep is the load-bearing detail — it simulates I/O wait so
    bounded fan-out exhibits the expected ~5–20× speedup. The output
    string is just `"<prompt>:<call_id>"` so a downstream consumer can
    distinguish calls.
    """

    latency_seconds: float = 0.020
    call_id: str = "fake"
    call_count: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        # The field that actually feeds the sleep (#151). #96 guarded
        # `Workload.llm_call_seconds` and `batch_seconds` and left this one, and
        # `make_batch_caller` reads it as its fallback: measured with 32 docs
        # through `BatchedAsyncPipeline`, `latency_seconds=True` ran 2.005 s
        # (16 docs/s) where 0.02 runs 0.044 s, and `-5.0` ran in 0 s and
        # published 263,737 docs/s. Same rule, same message shape.
        _require_duration_seconds(self.latency_seconds, "latency_seconds")

    async def __call__(self, prompt: str) -> str:
        self.call_count += 1
        await asyncio.sleep(self.latency_seconds)
        return f"{prompt}:{self.call_id}"


# ---------------------------------------------------------------------
# Pipelines
# ---------------------------------------------------------------------


class SerialPipeline:
    """Naive `for doc in docs: await llm1; await llm2`. Baseline."""

    name = "serial"

    def __init__(self, llm1: LLMClient, llm2: LLMClient) -> None:
        self.llm1 = llm1
        self.llm2 = llm2

    async def run(self, docs: Iterable[str]) -> list[str]:
        _refuse_bare_string("docs", docs)  # #126: before the first LLM call
        out: list[str] = []
        for doc in docs:
            mid = await self.llm1(doc)
            final = await self.llm2(mid)
            out.append(final)
        return out


class AsyncPipeline:
    """Bounded fan-out over items via `process(items, fn, concurrency)`.

    Each item runs both LLM calls in sequence inside `fn` — the
    parallelism is across items, not within a single item's two calls.
    Per-item ordering is preserved by `process`.
    """

    name = "async"

    def __init__(
        self,
        llm1: LLMClient,
        llm2: LLMClient,
        *,
        concurrency: int,
    ) -> None:
        # Eager validation: `process()` itself enforces `concurrency > 0`
        # at call-time, but a misconfigured workload spec should surface
        # at construction not at the first `run()` — parity with
        # BatchedAsyncPipeline's batch_size guard below. The isinstance
        # check (#34) matches `Workload.__post_init__` and `process()` so
        # `True` / `1.5` / `NaN` fail loud here, not deep in `process()`
        # which would point at the wrong site.
        if not isinstance(concurrency, int) or isinstance(concurrency, bool):
            raise ValueError(f"concurrency must be an int; got {concurrency!r}")
        if concurrency < 1:
            raise ValueError(f"concurrency must be >= 1; got {concurrency}")
        self.llm1 = llm1
        self.llm2 = llm2
        self.concurrency = concurrency

    async def run(self, docs: Iterable[str]) -> list[str]:
        _refuse_bare_string("docs", docs)  # #126: named `docs`, not `process`'s `items`

        async def process_one(doc: str) -> str:
            mid = await self.llm1(doc)
            return await self.llm2(mid)

        return await process(docs, process_one, concurrency=self.concurrency)


class BatchedAsyncPipeline:
    """Same fan-out, plus one consolidated LLM call per batch of docs.

    The Batch-API-style flow: collect `batch_size` docs into one call,
    pay one round trip per batch instead of one per doc. In the
    synthetic model that's `O(1)` latency per batch regardless of size;
    in production it's "one HTTP request per batch" with the model
    processing them on its side.

    Per-doc ordering inside a batch is preserved by index. That needs each
    batch caller to return exactly one output per input, in input order. A
    caller that returns more or fewer raises ``ValueError`` naming the batch
    (#226): real batch APIs drop errored or expired items, and a short batch
    used to shorten the output silently while `run_pipeline` still counted
    every doc, and shift every later doc onto the wrong output.
    A caller that returns a bare ``str``/``bytes`` instead of a collection
    raises too (#229), even when its length matches the batch, and so does an
    unordered ``set`` or ``dict`` (#231). A generator or other iterator is
    accepted and read once.

    The count is taken before the call (#258). It used to be read off the list
    after the caller returned, so a caller that dropped items from its argument
    in place shortened both sides and passed, and one that returned the right
    number and then appended to or cleared its argument was refused. The list
    a caller receives is the pipeline's own: a slice of its copy of `docs` for
    `llm1_batch`, its copy of `llm1_batch`'s output for `llm2_batch`. Writing
    to it changes neither the caller's `docs` nor anything the pipeline reads
    afterwards. Outputs are matched to the items as sent, by position, so a
    caller that reorders its argument and answers in the new order is not
    detected.
    """

    name = "async+batched"

    def __init__(
        self,
        llm1_batch: Callable[[list[str]], Awaitable[list[str]]],
        llm2_batch: Callable[[list[str]], Awaitable[list[str]]],
        *,
        concurrency: int,
        batch_size: int,
    ) -> None:
        # Eager validation parity with `AsyncPipeline.__init__` (#34) — fail
        # at construction with the misconfig'd field named, not deep in
        # `process()`.
        if not isinstance(concurrency, int) or isinstance(concurrency, bool):
            raise ValueError(f"concurrency must be an int; got {concurrency!r}")
        if concurrency < 1:
            raise ValueError(f"concurrency must be >= 1; got {concurrency}")
        if not isinstance(batch_size, int) or isinstance(batch_size, bool):
            raise ValueError(f"batch_size must be an int; got {batch_size!r}")
        if batch_size < 1:
            raise ValueError(f"batch_size must be >= 1; got {batch_size}")
        self.llm1_batch = llm1_batch
        self.llm2_batch = llm2_batch
        self.concurrency = concurrency
        self.batch_size = batch_size

    async def run(self, docs: Iterable[str]) -> list[str]:
        _refuse_bare_string("docs", docs)  # #126: `_chunk` would slice the string
        # Read once (#240). `_chunk` slices and takes `len()`, so a generator,
        # a `deque` or a dict-keys view raised a raw `TypeError` here while the
        # serial and async pipelines, which iterate `docs` once, accepted them.
        # #236 added this read to `run_pipeline` only, so `.run` still failed.
        batches = _chunk(list(docs), self.batch_size)

        async def process_batch(index: int) -> list[str]:
            batch = batches[index]
            # Counted before each call (#258): a caller may write to the list it
            # is handed, and `len()` after the call measures what it left there.
            n_sent = len(batch)
            # Before `llm2_batch` sees `mids`: a misaligned batch is never sent on.
            # Each check returns the list it read, so a generator is consumed once.
            mids = _check_batch_len("llm1_batch", index, n_sent, await self.llm1_batch(batch))
            # `mids` has `n_sent` items here, so the same number holds for llm2.
            outs = await self.llm2_batch(mids)
            return _check_batch_len("llm2_batch", index, n_sent, outs)

        outs = await process(range(len(batches)), process_batch, concurrency=self.concurrency)
        # Flatten preserving order; each batch result is already in the
        # batch's input order, so concatenation reconstructs the original
        # doc sequence.
        flat: list[str] = []
        for batch_out in outs:
            flat.extend(batch_out)
        return flat


def _check_batch_len(caller: str, index: int, n_sent: int, got: object) -> list[str]:
    """Return a batch caller's output as a list, one output per input (#226).

    A bare ``str`` is one output, not ``len(str)`` of them (#229): one whose
    length matched the batch passed the length check and `flat.extend` split
    it into a character per doc. Refused first, so a non-matching one is not
    reported as "N outputs" either.

    An unordered collection is refused whatever its length (#231): a ``set``
    of distinct outputs passed the length check and came back in hash order,
    pairing docs with the wrong outputs. ``collections.abc.Set`` covers
    ``frozenset`` and a dict's ``keys()``/``items()`` views, and a
    ``Mapping`` is refused too: a ``{doc: output}`` dict iterates its keys,
    which are the inputs. A dict's ``values()`` view is ordered and accepted.

    An iterator (a generator, ``map``, ``filter``) is read into a list rather
    than refused. #228's ``len()`` call made it a raw ``TypeError``; before
    that it worked, and ``process`` accepts any iterable for `docs` and reads
    it once the same way. At most one item past the batch size is read, so an
    endless generator raises instead of hanging. The list is what is returned
    and passed on, so `llm2_batch` gets a ``list`` whatever ``llm1_batch``
    returned, and a one-shot iterator is never read twice.

    `n_sent` is the number of items sent, counted by the caller of this
    function before the batch call (#258), not the list that was sent: a batch
    caller can shorten or lengthen that list in place.
    """
    name = f"{caller} output for batch {index}"
    _refuse_bare_string(name, got)
    if isinstance(got, (Set, Mapping)):
        raise ValueError(
            f"{name} must be an ordered collection, not a {type(got).__name__}: "
            "outputs are matched to inputs by position -- return a list"
        )
    if isinstance(got, Collection):
        outputs = list(got)
    elif isinstance(got, Iterable):
        outputs = list(itertools.islice(got, n_sent + 1))
        if len(outputs) > n_sent:
            raise ValueError(
                f"{caller} returned more than {n_sent} outputs for batch {index} of "
                f"{n_sent} items; expected {n_sent} (one per input, in input order)"
            )
    else:
        raise ValueError(
            f"{name} must be a collection of items, not {type(got).__name__}: "
            "return a list with one output per input"
        )
    if len(outputs) != n_sent:
        raise ValueError(
            f"{caller} returned {len(outputs)} outputs for batch {index} of {n_sent} items; "
            f"expected {n_sent} (one per input, in input order)"
        )
    return outputs


def _chunk(items: list[str], size: int) -> list[list[str]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


# ---------------------------------------------------------------------
# Adapters: make a single FakeLLM look like a batch endpoint too
# ---------------------------------------------------------------------


def make_batch_caller(
    llm: LLMClient, *, batch_seconds: float | None = None
) -> Callable[[list[str]], Awaitable[list[str]]]:
    """Simulate a batch endpoint with the latency of one call from `llm`.

    The returned caller **never calls `llm`**. Each batch is one
    `asyncio.sleep` (`batch_seconds`, or `llm.latency_seconds` when that is
    unset, or 0.0 for a client without that attribute), followed by one
    synthetic `"<item>:<llm.call_id>-batched"` string per item. That is the
    `O(1)`-per-batch assumption D-008 emulates.

    This docstring used to say the caller would "`asyncio.gather` the per-item
    calls with a single sleep upfront" (#181). There was no gather and no
    per-item call. So swapping `FakeLLM` for a real `LLMClient` in
    `scripts/bench_1000_doc.py` changed the serial and async rows and left the
    async+batched row fully synthetic. Measured with a counting client, 16
    docs: the serial and async pipelines called it 16 times each and the batched
    pipeline 0 times, and the batched row reported 37.64x against the real serial
    baseline. A real batched row needs a real batch endpoint *in place of* this
    caller. Wrapping a real client here does not give one.
    """
    # Finite + non-negative guard (#62) — `batch_seconds` is the one
    # latency/timing seam in this module that previously skipped the check
    # every sibling enforces (`Workload.llm_call_seconds`, the `timeout`
    # params in core.py / tool_dispatch.py, the int seams in #32/#34). It
    # flows straight into `asyncio.sleep(per_call)` below: a negative value
    # makes that sleep return immediately, collapsing the batched pipeline's
    # simulated round trip and inflating `speedup_vs_serial` with a
    # plausible-but-wrong number (the published-throughput corruption
    # `Workload.__post_init__` warns about); NaN / +Inf corrupt the timer
    # heap or hang. Fail eagerly here, naming the field, rather than deep
    # in `asyncio.sleep` at first `call_batch`. `>= 0.0` mirrors
    # `llm_call_seconds`: 0.0 (no simulated latency) is legitimate. `None`
    # falls through to the validated llm-latency fallback and is fine.
    #
    # #96: this guard said it "mirrors `llm_call_seconds`" and it did -- including
    # the gap. `batch_seconds=True` was accepted and made `asyncio.sleep(True)`
    # wait a full second per batch instead of one call's latency, inflating
    # `speedup_vs_serial` with exactly the "plausible-but-wrong number" this
    # comment warns about. Fixing one site and not the other would have repeated
    # how the gap got here.
    if batch_seconds is not None:
        _require_duration_seconds(batch_seconds, "batch_seconds")
    else:
        # The fallback this comment calls "validated" was not (#151): it is read
        # off whatever `llm` is, and only `FakeLLM` checks its own field. Check
        # the value actually used, here, for any LLM object.
        _require_duration_seconds(getattr(llm, "latency_seconds", 0.0), "llm.latency_seconds")

    async def call_batch(items: list[str]) -> list[str]:
        # One simulated "round trip" for the batch, regardless of size.
        per_call = (
            batch_seconds if batch_seconds is not None else getattr(llm, "latency_seconds", 0.0)
        )
        await asyncio.sleep(per_call)
        # Produce a deterministic output for each item; we don't sleep
        # per item — the batch latency above is the only sleep.
        return [f"{item}:{getattr(llm, 'call_id', 'fake')}-batched" for item in items]

    return call_batch


# ---------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------


async def run_pipeline(pipeline: Any, docs: Iterable[str]) -> RunResult:
    """Time a pipeline's `.run(docs)` call. Returns a `RunResult`.

    `pipeline` is any object with two attributes: an async `run(docs)` method,
    which is awaited with a list of the documents, and a `name`, which becomes
    `RunResult.pipeline_name`. Both are read before `docs` is, and before any
    call is made, so an object without one of them raises `AttributeError`
    naming it and has done no work. The name reported is the one read then: a
    `run` that rebinds or deletes its pipeline's `name` does not change it.
    """
    # Here as well as in each pipeline's `.run`: `pipeline` is `Any`, and
    # `n_docs=len(docs)` below would publish a character count for a third-party
    # pipeline that does not check (#126).
    _refuse_bare_string("docs", docs)
    # Read before the run, not when the `RunResult` is built (#265). `pipeline`
    # is `Any`: one with `run` and no `name` made every LLM call -- 50 of 50,
    # paid calls with a real client -- and then raised `AttributeError`. Before
    # `list(docs)` too, so a caller's generator is still unread when it fails.
    name = pipeline.name
    run = pipeline.run
    # Read once, before any work (#236). `len(docs)` below ran *after* the
    # pipeline, so a generator had every LLM call spent on the serial and async
    # pipelines -- paid calls with a real client -- and then raised `TypeError`,
    # while the batched one failed in `_chunk` with none. The timed workload is
    # this list for every pipeline, as `process` reads any iterable once (#231).
    docs = list(docs)
    # Counted before the run (#258). `pipeline` is `Any` and is handed this
    # list: one that drains it (`while docs: docs.pop()`) made every call and
    # was then reported as `n_docs: 0` at `0.0` docs/s.
    n_docs = len(docs)
    t0 = time.perf_counter()
    await run(docs)
    elapsed = time.perf_counter() - t0
    return RunResult(
        pipeline_name=name,
        n_docs=n_docs,
        duration_seconds=elapsed,
        # `None`, not `0.0`, when the run took no measurable time. This is the
        # rule `attach_speedup` already applies to the other field derived from
        # this same `elapsed` -- and its comment spells out why: 0.0 "reads as
        # the slowest-possible result and would mis-rank it on a dashboard/plot"
        # (#60). The two fields disagreed until #94; measured on one RunResult
        # with duration_seconds=0.0 and three documents processed,
        # `speedup_vs_serial` was `None` and `docs_per_second` was `0.0`.
        #
        # Not a theoretical clock-resolution worry: `time.perf_counter()`
        # returned identical consecutive values on 240 of 2000 back-to-back
        # reads here, so a delta of exactly 0.0 is simply what this clock does
        # when the bracketed work is short enough -- which a small doc count
        # against `FakeLLM` is.
        #
        # An empty `docs` list with a non-zero elapsed is deliberately NOT this
        # case: `0.0` docs/s is truthful there, because zero documents really
        # were processed.
        docs_per_second=(n_docs / elapsed) if elapsed > 0 else None,
    )


def dump_benchmark_json(
    path: str | Path,
    *,
    workload: Workload,
    results: Sequence[RunResult],
) -> None:
    """Write ``{"workload": ..., "results": [...]}`` atomically to ``path``.

    Centralizes the previously-inlined `asdict(workload)` / `[asdict(r)
    for r in results]` payload assembly that lived in `scripts/
    bench_1000_doc.py` (lines 142-155 before #44) and `scripts/
    bench_backpressure.py` (lines 162-170 before #44). The JSON shape
    is byte-identical to the pre-#44 `bench_1000_doc` output: same
    top-level keys, same `sort_keys=True`, same `indent=2`, same
    per-result field set.

    Uses ``async_pipelines.io_utils.atomic_write_text`` (D-011) so a
    crashed write doesn't leave a partial file at ``path``.

    Mirrors the observability surface landed in rag-production-kit#51
    (``TelemetryStore.dump_aggregate_json``) and llm-cost-optimizer
    #51/#53 (``PromptCacheWrapper.dump_aggregate_json`` /
    ``SemanticCache.dump_stats_json``). Module-level here because
    benchmark output isn't tied to a holding class — `Workload` and
    `list[RunResult]` are the natural carriers.
    """
    payload = {
        "workload": workload.to_dict(),
        "results": [r.to_dict() for r in results],
    }
    atomic_write_text(path, json.dumps(payload, indent=2, sort_keys=True))


def attach_speedup(results: Iterable[RunResult]) -> list[RunResult]:
    """Set each result's `speedup_vs_serial` field. Returns a new list,
    one entry per input, in input order.

    Output is mapped over the materialized input list — not a
    ``{name: result}`` dict — so repeated measurements of the same
    pipeline (a normal benchmarking practice: run each pipeline N times
    for stable timings) all survive and input order is preserved. The
    name lookup is used only to find the ``serial`` baseline; when more
    than one ``serial`` row is present the first is taken as the baseline.
    """
    # Materialize once: `results` may be a one-shot generator, and we both
    # scan it for the serial baseline and map over every entry. Routing the
    # output through a name-keyed dict (the prior shape) silently dropped
    # duplicate-named measurements and coupled output identity to the dict
    # instead of the input sequence.
    materialized = list(results)
    serial = next((r for r in materialized if r.pipeline_name == "serial"), None)
    serial_duration = serial.duration_seconds if serial else None
    out: list[RunResult] = []
    for r in materialized:
        if serial_duration and serial_duration > 0:
            # A candidate that ran in zero time is *infinitely fast* — the ratio
            # is undefined, so signal it with None (the same convention used when
            # the serial baseline itself is zero), not 0.0 (which reads as the
            # slowest-possible result and would mis-rank it on a dashboard/plot).
            speedup = serial_duration / r.duration_seconds if r.duration_seconds > 0 else None
        else:
            speedup = None
        out.append(
            RunResult(
                pipeline_name=r.pipeline_name,
                n_docs=r.n_docs,
                duration_seconds=r.duration_seconds,
                docs_per_second=r.docs_per_second,
                speedup_vs_serial=speedup,
                extra=r.extra,
            )
        )
    return out
