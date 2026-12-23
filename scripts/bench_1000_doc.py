"""Single-script benchmark: serial vs async vs async+batched on N docs.

By default runs against `FakeLLM` (deterministic, dep-free,
CI-reproducible). The *speedup ratios* are load-bearing and meaningful
under the synthetic LLM; the *absolute latency* is per the simulated
per-call cost. Real-Anthropic numbers are an operator-side swap — see
the bottom of `docs/benchmarks.md`.

Usage (`--out` defaults to the COMMITTED `docs/benchmarks.md`, so a run that
omits it overwrites the snapshot the tests pin -- #120, #128):
    python scripts/bench_1000_doc.py --out /tmp/bench.md
    python scripts/bench_1000_doc.py --n 200 --concurrency 16 --batch-size 8 --out /tmp/bench.md
    python scripts/bench_1000_doc.py --out docs/benchmarks.md   # regenerates the committed snapshot
"""

from __future__ import annotations

import argparse
import asyncio
import platform
import sys
import time
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from async_pipelines.benchmark import (  # noqa: E402
    AsyncPipeline,
    BatchedAsyncPipeline,
    FakeLLM,
    RunResult,
    SerialPipeline,
    Workload,
    attach_speedup,
    dump_benchmark_json,
    make_batch_caller,
    run_pipeline,
)
from async_pipelines.io_utils import (  # noqa: E402
    atomic_write_text,
    check_writable,
    display_path,
    same_file,
    sibling_path,
    standing_in_for_a_missing_stderr,
    tolerate_unencodable,
)

#: The workload the README's numbers and the "5-20x" spec range describe. The
#: argparse defaults read from it, so the report can say which flags a run
#: changed (#135) without a second copy of the defaults to drift.
DEFAULT_WORKLOAD = Workload(n_docs=1000, llm_call_seconds=0.020, concurrency=32, batch_size=8)


def _changed_flags(workload: Workload) -> list[str]:
    """The flags whose values differ from `DEFAULT_WORKLOAD`, as a reader types them."""
    fields = [
        ("--n", workload.n_docs, DEFAULT_WORKLOAD.n_docs),
        ("--latency", workload.llm_call_seconds, DEFAULT_WORKLOAD.llm_call_seconds),
        ("--concurrency", workload.concurrency, DEFAULT_WORKLOAD.concurrency),
        ("--batch-size", workload.batch_size, DEFAULT_WORKLOAD.batch_size),
    ]
    return [f"`{flag} {value!r}`" for flag, value, default in fields if value != default]


async def _run_all(workload: Workload) -> list[RunResult]:
    docs = [f"doc-{i:04d}" for i in range(workload.n_docs)]

    serial = SerialPipeline(
        FakeLLM(latency_seconds=workload.llm_call_seconds, call_id="llm1-serial"),
        FakeLLM(latency_seconds=workload.llm_call_seconds, call_id="llm2-serial"),
    )
    async_pipe = AsyncPipeline(
        FakeLLM(latency_seconds=workload.llm_call_seconds, call_id="llm1-async"),
        FakeLLM(latency_seconds=workload.llm_call_seconds, call_id="llm2-async"),
        concurrency=workload.concurrency,
    )
    batched_pipe = BatchedAsyncPipeline(
        make_batch_caller(
            FakeLLM(latency_seconds=workload.llm_call_seconds, call_id="llm1-batched"),
            batch_seconds=workload.llm_call_seconds,
        ),
        make_batch_caller(
            FakeLLM(latency_seconds=workload.llm_call_seconds, call_id="llm2-batched"),
            batch_seconds=workload.llm_call_seconds,
        ),
        concurrency=workload.concurrency,
        batch_size=workload.batch_size,
    )

    results: list[RunResult] = []
    for pipeline in (serial, async_pipe, batched_pipe):
        result = await run_pipeline(pipeline, docs)
        results.append(result)
    return attach_speedup(results)


def render_markdown(workload: Workload, results: list[RunResult]) -> str:
    lines: list[str] = []
    lines.append("# Async-pipeline benchmarks (issue #4)")
    lines.append("")
    lines.append(
        f"- **Workload.** {workload.n_docs} docs · 2 LLM calls per doc · "
        # `:g`, not `.0f` (#129): `--latency 0.0004` rendered `0 ms` directly
        # above `asyncio.sleep(0.0004)`; the default 0.020 is still `20 ms`.
        f"{workload.llm_call_seconds * 1000:g} ms simulated per call · "
        f"concurrency {workload.concurrency} · batch size {workload.batch_size}"
    )
    lines.append(
        f"- **Synthetic LLM disclosure.** Each call is a deterministic "
        f"`await asyncio.sleep({workload.llm_call_seconds})`. The speedup "
        "ratios are load-bearing under this model; the absolute latency "
        "is per the simulated cost. Real-API numbers for the serial and async "
        "rows are a `FakeLLM` → `AnthropicLLM` swap; the `LLMClient` Protocol "
        "is the seam."
    )
    lines.append(
        f"- **Host.** {platform.python_implementation()} {platform.python_version()} "
        f"on {platform.system()} {platform.machine()}, "
        f"run on {time.strftime('%Y-%m-%d')}."
    )
    lines.append("")
    lines.append("| pipeline | duration (s) | docs/s | speedup vs serial |")
    lines.append("| -------- | -----------: | -----: | ----------------: |")
    for r in results:
        speedup = "—" if r.speedup_vs_serial is None else f"{r.speedup_vs_serial:.2f}×"
        # `pipeline_name` is the one free-form cell here — every other is a
        # formatted number. It arrives via `run_pipeline(pipeline: Any, docs)`
        # → `pipeline.name`, so any caller-supplied object with `.name` and
        # `.run` reaches it. GFM splits table cells on unescaped pipes, so a
        # `|` in the name added a column the header and separator lacked (data
        # row 5 vs header 4) and GitHub drew a mangled grid — in
        # `docs/benchmarks.md`, which is committed (#92). Escape `|` -> `\|`,
        # which GitHub renders as a literal pipe contributing zero delimiters,
        # so a genuinely pipe-bearing name still displays. Same fix as
        # `load._escape_cell` (vector-search-at-scale #125),
        # `aggregate_markdown` (embedding-model-shootout #79) and
        # `comment._row_to_md` (rag-production-kit #130).
        #
        # Backticks are deliberately not neutralized: this cell is not an
        # inline-code span, so a backtick is inert (verified — the table stays
        # aligned). That variant is real only where the cell *is* a code span,
        # which is what rag-production-kit #130 handles.
        # Same em-dash convention as `speedup` above: a zero-duration run has an
        # undefined rate, and printing `0.0` would rank the fastest row last in
        # the column a reader scans first (#94).
        dps = "—" if r.docs_per_second is None else f"{r.docs_per_second:.1f}"
        pipeline_name = r.pipeline_name.replace("|", "\\|")
        lines.append(f"| {pipeline_name} | {r.duration_seconds:.3f} | {dps} | {speedup} |")
    lines.append("")
    lines.append("## Reproduce")
    lines.append("")
    lines.append("```bash")
    # Every workload flag, `--latency` included, and an `--out` outside `docs/`
    # (#122). The block dropped both: following it re-measured at the default
    # 20 ms whatever latency the report was run at, and -- the default `--out`
    # being `docs/benchmarks.md` -- overwrote the committed artifacts, the #120
    # harm on the one spelling #121 did not reach. `repr` of a float round-trips,
    # so the latency reads back as exactly the value measured.
    lines.append(
        f"python scripts/bench_1000_doc.py --n {workload.n_docs} "
        f"--latency {workload.llm_call_seconds!r} "
        f"--concurrency {workload.concurrency} --batch-size {workload.batch_size} "
        "--out /tmp/bench.md"
    )
    lines.append("```")
    lines.append("")
    lines.append("## Real-API mode (operator action)")
    lines.append("")
    # The direction of this claim is load-bearing and it used to be backwards
    # (#108). It said the ratios "will widen because real API I/O has more
    # headroom for fan-out than the synthetic 20 ms sleep does", which inverts
    # the README's own honest-framing paragraph: a pure `await
    # asyncio.sleep(0.02)` has zero per-request CPU, socket, TLS and JSON cost,
    # which is exactly why it fans out perfectly, so the synthetic ratio is the
    # CEILING. Real I/O adds all of that plus rate limits and connection-pool
    # limits, and fans out worse. `scripts/capture_demo.sh` carried the same
    # inverted sentence and is corrected with it;
    # `tests/test_real_api_claim_direction.py` locks the direction of both,
    # rather than either phrasing.
    # The "5-20x" range is a claim about real APIs at the DEFAULT workload, and
    # it sits below a ceiling this very run measured (#129). At `--concurrency
    # 2` the table shows ~2x, and "real-API speedups land in the 5-20x range"
    # would put the real floor above the measured ceiling. Keep the sentence
    # verbatim when the ceiling clears the range; otherwise state it relative
    # to the number above it.
    #
    # The ceiling is the async fan-out's, not the batched row's (#140). The
    # paragraph calls batched workloads "the documented exception" that "can
    # exceed" the range, and a `max()` over every row picked that exception
    # almost every time: `--concurrency 2 --batch-size 16` measured async at
    # 2.00x and batched at 28.92x, and the report said real APIs land in 5-20x.
    #
    # Nor the serial row's (#165): the baseline is 1.00x by definition, so with
    # it in the `max()` an async row below 1x reported `--latency 0` at 0.42x
    # and the paragraph said real APIs "land below the 1.00x measured above" --
    # a ceiling no parallel pipeline measured.
    excluded = {SerialPipeline.name, BatchedAsyncPipeline.name}
    ceiling = max(
        (
            r.speedup_vs_serial
            for r in results
            if r.speedup_vs_serial is not None and r.pipeline_name not in excluded
        ),
        default=None,
    )
    # On the value as published (#198): the table and the sentence print the
    # speedup `:.2f`, and 19.996 printed `20.00×` and then "land below the
    # 20.00× measured above". Rounding first makes the cell and the sentence
    # agree.
    if ceiling is None or round(ceiling, 2) >= 20:
        landing = "so real-API speedups land in the 5-20x spec range. "
    else:
        # Name the whole default workload, and what this run changed. It said
        # only "the default `--concurrency 32` workload", which blamed a flag a
        # `--n 10` run had left at 32 -- ten docs cap fan-out at 10x just as
        # well (#135).
        d = DEFAULT_WORKLOAD
        assumes = (
            f"the 5-20x spec range assumes the default workload of {d.n_docs} docs, "
            f"{d.llm_call_seconds * 1000:g} ms per call, `--concurrency {d.concurrency}`, "
            f"`--batch-size {d.batch_size}`"
        )
        changed = _changed_flags(workload)
        if changed:
            assumes += f"; this run used {', '.join(changed)}"
        landing = f"so real-API speedups land below the {ceiling:.2f}× measured above ({assumes}). "
    # The swap reaches two of the three rows (#181). This said "The same script
    # writes the same table", but the async+batched row is built from
    # `make_batch_caller`, which never calls the client it wraps: after the
    # swap, a counting client saw 16 + 16 calls from the serial and async
    # pipelines and 0 from the batched one, and that row printed 37.64x over a
    # real serial baseline. A real batched row needs a real batch endpoint
    # (D-008).
    lines.append(
        "Swap `FakeLLM` for an Anthropic adapter that conforms to the "
        "`LLMClient` Protocol (`async __call__(prompt: str) -> str`) and "
        "re-run. That swap reaches the serial and async rows only: the "
        "async+batched row's callers come from `make_batch_caller`, which never "
        "calls the client it wraps, so that row stays one simulated sleep per "
        "batch until its callers are replaced with a real batch endpoint "
        "(D-008). Expect the speedup "
        "ratios to be **lower** than the synthetic ones above, not higher: "
        "`FakeLLM`'s pure-wait `asyncio.sleep` has no per-request CPU, socket, "
        "TLS or JSON cost, so it fans out perfectly and the ratios here are "
        "the theoretical upper bound. Real API I/O adds that overhead and is "
        "additionally bounded by rate limits and connection-pool limits, "
        + landing
        + "Batch API workloads are the documented exception and can exceed it."
    )
    lines.append("")
    return "\n".join(lines)


def workload_from_args(args: argparse.Namespace) -> Workload:
    """The flag-to-workload mapping, in one place.

    Named and separated so the provenance lock (#113) resolves a documented
    command through *this* mapping rather than re-deriving it. A lock that
    re-implements the mapping can agree with a stale copy of it; this one
    cannot drift from the script by construction.
    """
    return Workload(
        n_docs=args.n,
        llm_call_seconds=args.latency,
        concurrency=args.concurrency,
        batch_size=args.batch_size,
    )


async def amain(args: argparse.Namespace) -> int:
    # Translate a bad operator input (n_docs/concurrency/batch_size < 1,
    # non-finite/negative latency) to a clean stderr line + exit 2 instead of
    # letting `Workload.__post_init__`'s ValueError escape as a raw traceback
    # at exit 1. This mirrors the exit-2 input-validation contract the sibling
    # `bench_backpressure.py:main_async` already honors (#76); the field-named
    # message from `__post_init__` is preserved so the operator still learns
    # which flag was wrong.
    try:
        workload = workload_from_args(args)
    except ValueError as e:
        print(f"invalid workload: {e}", file=sys.stderr)
        return 2
    out_path = Path(args.out)
    # A path with no final component (`''` -> `.`, `.`, `/`) is a directory, and
    # `_json_path_for` cannot derive a sibling from it: `with_name` raised
    # ValueError past the OSError-only guard below, exit 1 with a traceback,
    # where `..` or a named directory got the clean exit 2 (#183).
    if not out_path.name:
        print(f"could not write report: --out {args.out!r} names no file", file=sys.stderr)
        return 2
    # Both artifacts, before the run (#167): an unwritable path used to cost the
    # whole benchmark, and a bad JSON path left a freshly written .md beside no
    # raw results.
    try:
        json_path = _json_path_for(out_path)
        for path in (out_path, json_path):
            check_writable(path)
        # The derived pair can still name one file (#220). `_json_path_for`
        # keeps the two *names* apart (#118), but `atomic_write_text` follows a
        # symlink (#157), so a `bench.json -> bench.md` link let the JSON
        # replace the report, both "wrote" lines printed, exit 0. The same
        # resolved-identity check `bench_backpressure.py` runs on its two flags
        # (#188), through `same_file`, which also asks the filesystem about two
        # names that do not exist yet (#234).
        if same_file(out_path, json_path):
            print(
                f"could not write report: --out {args.out!r} and its raw-results "
                f"path {str(json_path)!r} name the same file",
                file=sys.stderr,
            )
            return 2
    except OSError as e:
        print(f"could not write report: {e}", file=sys.stderr)
        return 2
    results = await _run_all(workload)
    md = render_markdown(workload, results)
    # The output path is operator input too: an unwritable `--out` (a read-only
    # filesystem, a permission-denied dir, or a path component that is a file)
    # makes `atomic_write_text` raise OSError. Without this guard it escaped
    # `amain` as a raw traceback at exit 1 — the "success" range — *after* the
    # benchmark already ran, breaking the same exit-2 operator-input contract the
    # `Workload(...)` guard above honors. Translate it to a clean stderr line +
    # exit 2 (write-seam sibling of llm-eval-harness #158/#159).
    try:
        atomic_write_text(out_path, md)
        # Stash raw results next to the markdown for further analysis.
        dump_benchmark_json(json_path, workload=workload, results=results)
        # Nothing is printed between the two writes (#259): the report body
        # holds characters an ASCII or Latin-1 stdout cannot encode, and that
        # print used to end the run with the markdown written and no JSON.
        print(md)
        print(f"\nbenchmarks wrote {display_path(out_path)}")
        print(f"raw results wrote {display_path(json_path)}")
    except OSError as e:
        print(f"could not write report: {e}", file=sys.stderr)
        return 2
    return 0


def _json_path_for(out_path: Path) -> Path:
    """The raw-results path that belongs to the report at `out_path` (#118).

    Replace a `.md` suffix, append `.json` to anything else. This used to be
    `with_suffix(".json")` plus one guard for `--out foo.json`, whose comment
    gave the remedy -- "Append instead of replace so both artifacts survive" --
    for the one collision it considered, the JSON landing on its own report.
    `with_suffix` replaces whatever follows the last dot, so `--out run.a` and
    `--out run.b` both wrote `run.json`, and the second run silently overwrote
    the first run's raw results. Applying the guard's remedy to every non-`.md`
    suffix covers both: `foo.json` still gets `foo.json.json`,
    `docs/benchmarks.md` still gets `docs/benchmarks.json`. The rule lives in
    `sibling_path`, shared with `bench_backpressure`, which swaps `.MD` only
    where the filesystem makes it the `.md` (#244, #248).
    """
    return sibling_path(out_path, ".md", ".json")


def build_arg_parser() -> argparse.ArgumentParser:
    """The CLI surface, separated from running it.

    Factored out of `main` so the provenance lock can resolve a *documented*
    command against this parser without executing a ~45s benchmark (#113).
    Comparing the resolved namespace rather than the command string is what
    catches a flag nobody writes: no documented spelling passes `--latency`, so
    the committed `llm_call_seconds` comes from the default below, and a
    string-matching lock would stay green if this default moved.
    """
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--n", type=int, default=DEFAULT_WORKLOAD.n_docs, help="Number of docs in the workload."
    )
    p.add_argument(
        "--latency",
        type=float,
        default=DEFAULT_WORKLOAD.llm_call_seconds,
        help="Simulated per-call LLM latency in seconds.",
    )
    p.add_argument(
        "--concurrency", type=int, default=DEFAULT_WORKLOAD.concurrency, help="Fan-out width."
    )
    p.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_WORKLOAD.batch_size,
        help="Batch size for the batched pipeline.",
    )
    p.add_argument(
        "--out",
        default="docs/benchmarks.md",
        help="Where to write the markdown report (and `.json` raw beside it).",
    )
    return p


# Around all of `main`, argparse included: with no stderr (`2>&-`) the error
# lines and the usage block were printed to stdout (#262).
@standing_in_for_a_missing_stderr()
def main(argv: list[str] | None = None) -> int:
    # Before argparse: `--help` prints an em dash too (#259).
    tolerate_unencodable(sys.stdout)
    args = build_arg_parser().parse_args(argv)
    return asyncio.run(amain(args))


if __name__ == "__main__":
    sys.exit(main())
