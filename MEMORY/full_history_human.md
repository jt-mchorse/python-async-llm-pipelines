# Session History (human-readable)

Chronological log of work sessions. Most recent first below the divider.

---

## 2026-05-19 — Issue #16: snapshot test for README + docs/benchmarks.md bench tables
**Duration:** ~25 min · **Branch:** `session/2026-05-19-1531-issue-16` · **PR:** #17

- Added `tests/test_bench_table_snapshot.py` (7 tests). The repo had three sources of truth for the 1000-doc benchmark numbers — `docs/benchmarks.json` (committed raw values), the README's table, and `docs/benchmarks.md`'s rendered table — with nothing asserting they agree. The test renders the JSON's three pipeline runs into the expected row cells and asserts each cell appears in both the README and `benchmarks.md` rows for that pipeline.
- Captured the renderer rules in the test: the README uses `:.3f` for duration, `:.1f` for docs/s, and a **conditional** speedup format (`:.2f×` for ratios <100, `:.0f×` for ratios ≥100 — only the batched 251.21× triggers the integer form today). `docs/benchmarks.md` uses uniform `:.2f` for speedup. Both formats are documented in the test docstring so a future PR that re-renders the table sees the contract before changing it.
- A pipeline-name set guard catches silent additions / drops in the committed JSON. Parametrized over the three pipelines for both renderings → 7 tests total.
- The wall-clock values themselves aren't deterministic across machines, so the test deliberately does **not** re-run the bench; that would be a CI flake. Locking JSON→README and JSON→MD is the right level of strictness — re-running the bench is the documented regen path.
- Tamper-verified by editing the README's `serial 43.311 → 43.999`; the `test_readme_row_matches_bench_json[serial]` parametrized case fired with the regen hint pointing at `scripts/bench_1000_doc.py`. Reverted to green.

**Why this work, this session:** Continuation of the portfolio-wide drift-lock pattern. The existing `test_readme_snapshot.py` here covers structural invariants but not the numeric cells of the benchmark table. With three renderings of the same JSON living in three places, the highest-leverage missing test was the JSON-to-renderer drift-lock — this one closes that gap.

**Open questions / blockers:** None — PR ready for review.

**Next session:** Drift-locks now cover both the README structural invariants (#13) and the benchmark table cells (#16). Remaining gap is `docs/backpressure.{json,md}` — same pattern would apply but it's a separate file pair; viable follow-up if anyone files it.

## 2026-05-19 — Issue #13: drop "This PR ships" framing + snapshot test
**Duration:** ~25 min · **Branch:** `session/2026-05-19-issue-13`

- Rewrote `What this is` third+fourth paragraphs from "This PR ships the first primitive" / "Everything beyond #1 is staged in follow-up issues" (both true on 2026-05-15) to a five-bullet present-tense layer picture (#1 process+stream, #2 tool_dispatch, #3 backpressure metrics, #4 1000-doc bench, #5 per-item timeouts).
- Replaced Demo section's "*60-second demo pending — depends on issue [#4].*" with today's two-command hermetic demo path (`pytest` + `scripts/bench_1000_doc.py`) and named the captured-asset follow-up as #14.
- `tests/test_readme_snapshot.py` (4 tests) locks: every (#N) ref appears in "What this is", `This PR ships` does not appear in the README, every relative file path resolves, Demo section names a follow-up + mentions the bench script + doesn't carry the gating phrase.

**Why this work, this session:** Same drift pattern the autonomous loop has been fixing across the portfolio this week; python-async-llm-pipelines was the last priority:med candidate after the 2026-05-18 cycle.

**Open questions / blockers:** None.

**Next session:** Continues with Phase A; #14 is priority:low demo capture.

## 2026-05-14 — Issue #1: async batching with bounded concurrency
**Duration:** ~45 min · **Branch:** `session/2026-05-14-1445-issue-01`

- Shipped `async_pipelines.process(items, fn, *, concurrency, return_exceptions=False)` — `asyncio.TaskGroup` + `asyncio.Semaphore`-bounded fan-out, results returned in input order (D-003).
- Shipped `async_pipelines.stream(producer, fn, *, concurrency, queue_size, return_exceptions=False)` — bounded `asyncio.Queue` for backpressure on unbounded async sources.
- Wrapper is runtime-dep-free (D-002): only stdlib `asyncio`. Anthropic/OpenAI/httpx are not required deps.
- 16 tests, 97% coverage. Covers ordering, concurrency-ceiling enforcement via semaphore measurement, fail-fast cancellation propagation through TaskGroup, partial-failure mode, backpressure on the bounded queue.
- README backfilled with real Quickstart (10-line runnable `process()` snippet + a streaming snippet).
- D-002 (runtime-dep-free) and D-003 (input-order results) recorded in MEMORY (separate `memory:` commit).

**Why this work, this session:** Issue #1 is the foundation for #2 (concurrent tool dispatch) and #4 (1000-doc benchmark). The wrapper has to exist before there's anything to benchmark.

**Open questions / blockers:** The 5–20× win benchmark (#4) needs a real LLM-call workload — deferred until either the Anthropic SDK adapter or a swappable provider interface is in place.

**Next session:** Issue #2 (concurrent tool-call dispatch) — sits cleanly on top of the `process()` shape shipped here.

## 2026-05-15 — Issue #2: Concurrent tool-call dispatch
**Duration:** ~60 min · **Branch:** `session/2026-05-15-1923-issue-02`

- Shipped `async_pipelines/tool_dispatch.py`: `ToolCall`/`ToolResult` dataclasses, `ToolRegistry` (thin dict wrapper, D-004), `dispatch_tool_calls()` with `asyncio.TaskGroup` + optional `Semaphore`, partial-failure tolerance via `return_exceptions`, fail-fast wrapped in `PipelineError` (parity with `process()`, D-006), per-tool telemetry on `elapsed_ms`.
- `ToolResult` carries `tool_call_id` (D-005) so callers round-trip Anthropic `tool_use_id`s without maintaining a side correlation map.
- Missing-tool error surface: pre-resolved up-front in fail-fast mode (clean error early), recorded on the result in `return_exceptions=True` mode.
- 17 new hermetic tests + 16 from #1 = 33/33 passing. Acceptance criteria from #2 all met (handles 1..K calls, partial failures don't poison batch, 5-tool serial-vs-concurrent bench in suite).
- README "Tool dispatch (#2 · this PR)" section with snippets.

**Why this work, this session:** Tool dispatch is the natural sibling to `process()` — both are bounded-concurrency fan-outs over independent units of work. Sharing `PipelineError` and the `return_exceptions` semantic keeps the package's mental model consistent. The `ToolCall`/`ToolResult` shape is what `agent-orchestration-platform`'s tool registry (#2 there) will consume.

**Open questions / blockers:** None. Real production-workload speedup (5–20×) still pending #4's 1000-doc benchmark with a real LLM-call workload; the test-suite bench shows the speedup mechanism is real on a deterministic fake.

**Next session:** Issue #4 (1000-doc benchmark) is the natural sibling — uses both `process` and `dispatch_tool_calls` against a real-shape (mock-LLM) workload to publish numbers for `docs/benchmarks.md`.

## 2026-05-16 — Issue #4: 1000-doc benchmark
**Duration:** ~35 min · **Branch:** `session/2026-05-16-0437-issue-4`

- Shipped `async_pipelines/benchmark.py`: `Workload` config + `RunResult` shape + three `Pipeline` implementations (`SerialPipeline`, `AsyncPipeline`, `BatchedAsyncPipeline`) sharing the same `async run(docs)` signature. `FakeLLM` simulates per-call latency via `asyncio.sleep` (D-007 — the speedup ratio is the load-bearing claim, real-API swap is two-line operator action). `BatchedAsyncPipeline` uses `make_batch_caller` for one-round-trip-per-batch semantics (D-008 — the Anthropic Batch API shape, not just chunked async).
- `scripts/bench_1000_doc.py` is the single command: runs all three pipelines, attaches speedup ratios vs serial, writes `docs/benchmarks.md` + `docs/benchmarks.json`. Configurable via `--n`, `--latency`, `--concurrency`, `--batch-size`. Smoke-tested at n=200 and the full n=1000.
- **Real measured numbers** committed to `docs/benchmarks.md` from a local n=1000 run on Apple Silicon, CPython 3.14, concurrency 32, batch size 8: serial 43.3 s, async 1.4 s (**30.34×**), batched 0.17 s (**251×**). Honest framing: the 30× exceeds the spec's "5–20×" because the synthetic `asyncio.sleep` is pure-wait, no per-request overhead; real-API speedups land in the spec's range because TCP/TLS/JSON parsing bounds the fan-out ceiling.
- 10 new tests in `tests/test_benchmark.py` covering each pipeline's input-order preservation, call counting per FakeLLM, the async-beats-serial assertion under synthetic latency, batch-size validation, `attach_speedup` math (including zero-serial-duration edge case), and the script's markdown + JSON output schema. Suite total: 43/43 pass; ruff lint+format clean.
- README updated with the 1000-doc section + table + honest disclosure.

**Why this work, this session:** With `process` (#1) and `dispatch_tool_calls` (#2) shipped, the benchmark validates the v0.1 claim that this library actually delivers the 5–20× win the spec promises. The synthetic-LLM design lets CI prove the speedup ratio is real without burning real-API budget.

**Open questions / blockers:** Real-Anthropic-API numbers come from an operator running the script with an `AnthropicLLM` adapter; the seam is the `LLMClient` Protocol (`async __call__(prompt) -> str`). No engineering blocker.

**Next session:** python-async-llm-pipelines hits v0.1 with this PR. Move to a different repo.

## 2026-05-17 — Issue #3: Backpressure metrics and OOM-safety demo
**Duration:** ~40 min · **Branch:** `session/2026-05-17-1908-issue-03`

- Added `StreamMetrics` dataclass to `async_pipelines.core` and an optional `metrics=` keyword-only argument to `stream` (D-009). The dataclass captures `produced`, `consumed`, `producer_pauses` (count of `queue.put`s that had to wait for space), `max_queue_depth` (high-water mark sampled after each successful put), and `producer_pause_seconds` (cumulative wall-time blocked, via `time.perf_counter`). All stdlib — keeps D-002 (runtime-dep-free) intact.
- Shipped `scripts/bench_backpressure.py`: fast producer (zero per-item latency) × slow consumer × bounded queue, instrumented with `tracemalloc` for peak heap measurement. Writes `docs/backpressure.md` + `docs/backpressure.json`. Optional `--compare` flag runs the same `n` at 4× queue size to make the bound visible side-by-side. Real run on Apple Silicon (CPython 3.14, n=5000, 1 ms consumer, concurrency=2): `qs=8` peaks at exactly 8 items in queue with 2,707 pauses; `qs=32` peaks at exactly 32 items in queue with 2,672 pauses. Duration is essentially identical (~3.05 s) because the consumer is the bottleneck — only the in-memory backlog changes, which is the entire point of the demo.
- 5 new tests in `tests/test_stream.py` covering: (a) metrics populate counts under no-pressure, (b) `producer_pauses ≥ 1` and `max_queue_depth == queue_size` under slow-consumer pressure, (c) `producer_pauses == 0` when consumer keeps up, (d) **the OOM-safety invariant** — `max_queue_depth ≤ queue_size` across a 1000-item run, (e) the default `metrics=None` path returns identical behavior to the v0 signature. Suite total: 48/48 pass; ruff lint+format clean.
- README "Backpressure (#3)" subsection added between the streaming code example and the existing "Tool dispatch (#2)" section. Includes the `StreamMetrics` snippet, the real measured table, and the reproduce command.

**Why this work, this session:** Issue #3 is one of two open `priority:med` issues and the lower-numbered one. The bounded-queue *mechanism* was already shipped with `stream()` in #1; what was missing for the acceptance criteria was (a) operator-visible proof that backpressure is engaging (the metrics surface) and (b) a demo script that measures peak heap and proves it stays bounded by `queue_size`. The in-place dataclass keeps the v0 `stream()` signature backward-compatible — the only change to existing callers is they can now optionally pass `metrics=StreamMetrics()` and inspect it after the call returns.

**Open questions / blockers:** None on this issue. Issue #5 (cancellation/timeout patterns) is the remaining `priority:med` for this repo and a natural follow-on if a future session picks it.

**Next session:** Continue the day-session multi-issue loop — pick the next repo (probably `agent-orchestration-platform` or `nextjs-streaming-ai-patterns`, both 36h+ untouched and earlier in build sequence than this one once it ships).

## 2026-05-18 — Issue #5: Cancellation and timeout patterns
**Duration:** ~30 min · **Branch:** `session/2026-05-18-issue-05` · **PR:** #10

- Added a `timeout: float | None = None` kwarg to both `process()` and `stream()`. Each `fn(item)` call is wrapped in `asyncio.wait_for` when the kwarg is set; on expiry the wrapper raises the new typed `PipelineTimeoutError` (subclass of `PipelineError`) with `.index` and `.timeout_s`. Default `timeout=None` is byte-identical with the pre-#5 path.
- 12 new tests in `tests/test_timeouts.py`. The load-bearing two pin the "no orphaned tasks" invariant from both directions: `finally`-block counters under an internal deadline expiry, and under external `task.cancel()`. Both assert `finished == started`. Plus exception-shape (subclass + attributes), fail-fast vs `return_exceptions` paths on `process` and `stream`, invalid-timeout validation, and a parametrize that keeps `timeout=None` on the original code path.
- README: new `Timeouts & cancellation` section with two snippets (one per failure-handling policy) and the structured-cancel invariant in plain English.

**Why this work, this session:** Issue #5 was the next med-priority item earliest in build sequence with a contained scope and clear acceptance criteria — exactly the right shape to lead a multi-issue night session.

**Open questions / blockers:** None.

**Next session:** Move on to mcp-server-cookbook #4 (internal-tools bridge MCP server).

## 2026-05-18 — Issue #11: Architecture doc covers all 5 shipped primitives
**Duration:** ~20 min · **Branch:** `session/2026-05-18-1544-issue-11` · **PR:** [#12](https://github.com/jt-mchorse/python-async-llm-pipelines/pull/12) (ready)

- Rewrote `docs/architecture.md`: integrated all-green pipeline lifecycle mermaid + one section per shipped primitive (#1 process/stream, #2 concurrent tool dispatch, #3 backpressure metrics, #4 1000-doc benchmark, #5 per-item timeouts). Each section has a prose statement of what it does, a mermaid of its own slice, the relevant D-NNN references back to MEMORY (D-002 through D-010), and a "composes with" line.
- README Architecture block: code-shape signatures refreshed to include the current `per_item_timeout` and `metrics` kwargs; "shipped vs pending" stub replaced with a one-line pointer at the doc.
- Mermaid hygiene consistent with the rest of the portfolio's architecture-doc PRs this session — labels with parens are fully double-quoted.

**Why this work, this session:** Every original priority:high issue is closed; the last `priority:med` items (#3 backpressure, #5 cancellation/timeouts) shipped on 2026-05-17/18. The architecture doc still labelled #2 and #4 as pending and had no mention of #3 or #5. Filling that gap is the cleanest move toward v0.1.

**Open questions / blockers:** None — PR ready for review.

**Next session:** Pick up the next zero-open-issue repo in §8 build sequence (agent-orchestration-platform), or wait for in-flight PRs to merge first.

## 2026-05-20 — Issue #18: lock async_pipelines public surface
**Duration:** ~20 min · **Branch:** `session/2026-05-20-0326-issue-18`

- Added `tests/test_public_surface.py` (5 standalone + 3 parametrized = 8 test items) and `__version__ = "0.0.1"` on the package. First variant in the portfolio-wide pattern to combine the README-quickstart-imports axis (locking 7 names quoted across five `from async_pipelines import …` snippets at lines 88, 107, 129, 188, 231) with the README-dotted-path axis (locking the line-29 quoted `async_pipelines.tool_dispatch.dispatch_tool_calls`). Six orthogonal axes total.
- Tamper-verified four of six: bad version, drop `"StreamMetrics"` from `__all__`, in-process delete of `dispatch_tool_calls` from `tool_dispatch`, alias-rename `process as process2` (which fires three axes simultaneously: bound-and-non-none, readme-quickstart, anchor[core]).
- Full suite 79/79 (was 71; +8 new), `__init__.py` at 100%.

**Why this work, this session:** Seventh strike of the portfolio-wide public-surface hygiene pattern. The README's import + dotted-path footprint here is the largest in the portfolio (5 + 1 quoted references); fitting them into one suite proves the pattern's two axis variants compose without redundancy.

**Open questions / blockers:** None — PR ready for review.

**Next session:** Only `mcp-server-cookbook` (Python example) remains as a portable target in this pattern.

## 2026-05-21 — Issue #14: 60-second demo capture script
**Duration:** ~28 min · **Branch:** `session/2026-05-21-1929-issue-14` · **PR:** #20

- Added `scripts/capture_demo.sh` driving the two surfaces from the README's Demo section: `pytest --ignore=tests/test_capture_demo_smoke.py` (then `python scripts/bench_1000_doc.py --n 200 --concurrency 32 --batch-size 8 --out <tmp>.md`) followed by `cat` so the speedup table is on camera. `--n 200` (not 1000) keeps the bench under ~10s so the full demo fits 60s; the bench output's own "Synthetic LLM disclosure" already says the *ratios* are load-bearing under FakeLLM, not absolute durations. Per-run tempdir trapped on EXIT/INT/TERM. `CAPTURE_PACE_SECONDS` honored, `CAPTURE_DEMO_N` for take variation.
- Added `tests/test_capture_demo_smoke.py` (3 tests) that runs the script with `PACE=0` and asserts the pytest "N passed" summary appears + no " failed" substring; the bench markdown header signature matches what `test_bench_table_snapshot.py` locks separately; every pipeline (`serial` / `async` / `async+batched`) has a data row in the rendered table; script exists and is executable.
- Two non-obvious gotchas discovered and documented inline in the script header:
  1. The inner `pytest` invocation must `--ignore` the smoke test file, otherwise the outer pytest run that invokes the capture script recursively re-enters it.
  2. `pyproject.toml`'s `addopts="-ra -q"` plus an explicit `-q` on the command line becomes `-qq`, which silences the "N passed in Xs" summary line. The script omits the second `-q` accordingly.
- Fixed the README Demo block's `bench_1000_doc.py` invocation to include `--out /tmp/bench.md`. Without it, the default `--out` is `docs/benchmarks.md` — a casual reader running the README example will mutate the committed snapshot the snapshot test locks. Found teeth-first this session when an accidental default-flags run broke `test_bench_table_snapshot.py` mid-debug. Added a paragraph pointing at the capture script and the smoke test. 82/82 tests pass, ruff clean.

**Why this work, this session:** Eighth repo to land the `scripts/capture_demo.sh` pattern this week. Issue #14 was the explicit owner of the README's "pending 60s demo" claim and was sitting at `priority:low` — closing it cleanly closes the last quality-bar gap in this repo's v0.1 story.

**Open questions / blockers:** None. The real-API third surface (`AnthropicLLM`) is deliberately out of scope; needs an API key and can't be hermetic. The capture script's epilogue points operators at the swap.

**Next session:** Continue the multi-issue loop on the remaining stale repos. agent-orchestration-platform #16 is the next in §8 build order.

## 2026-05-22 — README claimed `per_item_timeout=`, real kwarg is `timeout=` (#21)

**Duration:** ~20 min. **Issue:** [#21](https://github.com/jt-mchorse/python-async-llm-pipelines/issues/21). **PR:** TBD.

Two README locations claimed the per-item-timeout kwarg was named `per_item_timeout`: the bullet at L45 in the "Today five primitives ship" list, and the architecture-block function-signature lines at L67-68. The actual signature in `async_pipelines/core.py` has been `timeout: float | None = None` since #5 landed. The prose section's code examples lower in the README (`process(..., timeout=5.0)`) were correct all along; only the upper two locations drifted. A reader who hit either of those first and copy-pasted `per_item_timeout=5.0` got `TypeError: process() got an unexpected keyword argument 'per_item_timeout'`.

Pure prose fix; no code change. The architecture block also got reordered to match the actual signature parameter order (`concurrency`, `return_exceptions`, then `timeout`; `metrics` last on `stream`). A new snapshot test (`tests/test_readme_kwarg_consistency.py`, 4 tests) does two things: parses the architecture-block one-line signature lines via regex and asserts every named kwarg there is a real `inspect.signature(process).parameters` / `inspect.signature(stream).parameters` entry; and scans every ` ```python ` code-fenced block for `process(...)` / `stream(...)` call sites, balance-parses the argument list at depth zero (so a nested call doesn't false-positive a kwarg from the outer one), and asserts every keyword used is a real parameter. So both drift surfaces — function signature claim *and* call-site claim — are locked in CI.

Why prioritized: this was the fourth post-v0.1 silent-surface-drift fix today, matching the pattern across `embedding-model-shootout` #17 (word-bigrams vs character-bigrams), `chunking-strategies-lab` #19 (unenforced late-chunking embedder constraint), and `vector-search-at-scale` #19 (silently-ignored concurrency on `run_benchmark`). Different shapes but the same family: documented contracts that drift from code or that don't fail loud. Closing them as a batch braces the portfolio against handoff §10's longest rule. Open questions: none. The kwarg-consistency test pattern is portable; the same shape would be useful in any portfolio repo that has both an architecture-block sig fence and prose code examples.

## 2026-05-23 — Architecture-doc drift lock (#24)

**Duration:** ~15 min. **Issue:** [#24](https://github.com/jt-mchorse/python-async-llm-pipelines/issues/24). **PR:** [#25](https://github.com/jt-mchorse/python-async-llm-pipelines/pull/25).

Test-only lock; doc was already in steady state. Dual-axis (`#NN` + `D-NNN`) like `rag-production-kit` PR #30 from earlier this same session. Four invariants pinned, tamper-verified each. **Why this work, this session:** Fourth of five sister issues in this night sweep. **Next session:** Final repo — `agent-orchestration-platform`, which has real drift (`this PR` / `Pending downstream` framing left over from pre-shipping state).

## 2026-05-24 — Issue #26: `dispatch_tool_calls` per-tool timeout (parity with `process`/`stream`)

**Duration:** ~20 min. **Issue:** [#26](https://github.com/jt-mchorse/python-async-llm-pipelines/issues/26). **Branch:** `session/2026-05-24-0356-issue-26`.

`async_pipelines.process()` and `stream()` both accepted a `timeout: float | None` parameter that bounded per-item wall clock. `dispatch_tool_calls()` did not — a misbehaving tool that never returned could stall the whole batch indefinitely with no recourse beyond cancelling the `TaskGroup` from outside. For real agent loops calling unreliable backends (HTTP, subprocess, downstream LLMs), per-tool timeout is a basic safety knob; the parity gap was unprincipled.

Added `timeout: float | None = None` to `dispatch_tool_calls`. None preserves current behavior. Positive float wraps each tool invocation in `asyncio.wait_for`; expiry raises `PipelineTimeoutError(index=idx, timeout_s=timeout)` (already a public class) and follows the existing `return_exceptions` policy — propagates when False (wrapped by the TaskGroup error funnel into PipelineError), attaches to the matching `ToolResult.error_repr` when True. Validation at dispatch entry: `timeout <= 0` raises `ValueError`, matching `process()`.

The plumbing required passing the tool's index through `_invoke_tool` and `_run_with_telemetry` so `PipelineTimeoutError` carries the correct identifier — five new tests pin the shape: slow tool propagates the error class through the chain; `return_exceptions=True` attaches `PipelineTimeoutError` to the matching ToolResult while fast tools' values still populate; `timeout=0` and `timeout=-0.1` raise ValueError; `timeout=None` is a no-op regression guard.

README signature line for `dispatch_tool_calls` now shows the new kwarg; added one paragraph under the dispatch example referencing the parity with `process`/`stream` and the `PipelineTimeoutError` shape.

**Why this work, this session:** Eighth issue in the night-session multi-issue loop, and the first non-CLI-parity fix tonight — this is a real safety surface gap, not a doc/UX improvement. Same shape of work (read for asymmetry, fix, test, lock) at the library layer instead of the CLI layer.

**Open questions / blockers:** none — PR ready for review.

**Next session:** Continue to build-sequence #9 (`agent-orchestration-platform`).

## 2026-05-24 — Issue #28: constructor-time concurrency validation + stale `__init__` docstring

**Duration:** ~12 min. **Issue:** [#28](https://github.com/jt-mchorse/python-async-llm-pipelines/issues/28). **Branch:** `session/2026-05-24-1537-issue-28`.

Two related polish gaps surfaced from reading the benchmark module after #26's tool-dispatch timeout fix:

1. **Constructor-time validation parity.** `BatchedAsyncPipeline.__init__` already validated `batch_size >= 1` at construction time, but neither async pipeline validated `concurrency >= 1`. `process()` itself enforces `concurrency > 0` at call-time, so a pipeline constructed with `concurrency=0` only blew up when the operator finally called `run()` — making the failure point inconsistent with the existing `batch_size` validation behavior. Both async pipelines now raise `ValueError("concurrency must be >= 1; got {n}")` at construction, matching the existing guard's shape.

2. **Stale public-API docstring.** `async_pipelines/__init__.py` line 17 listed the pre-#26 `dispatch_tool_calls(..., concurrency)` signature; `timeout` was added by #26 but the module docstring wasn't updated. Backfilled now.

Five new tests in `tests/test_benchmark.py`: AsyncPipeline rejects zero and negative concurrency; BatchedAsyncPipeline rejects zero concurrency; both construct cleanly at minimum valid values (concurrency=1, batch_size=1). The existing `test_batched_pipeline_rejects_zero_batch_size` is preserved as the regression-pin for the pre-existing guard.

**Why this work, this session:** Fifth Phase B+C target of a 180-minute day session, after `llm-eval-harness` #37, `prompt-regression-suite` #32, `mcp-server-cookbook` #31, and `embedding-model-shootout` #26. First constructor-validation polish rather than CLI/naming parity — same shape of fix (close a half-implemented capability or restore symmetry), different surface.

**Open questions / blockers:** none — PR ready for review.

**Next session:** Continue the day-session loop. Remaining candidates: `chunking-strategies-lab` (run_matrix already polished), `vector-search-at-scale` (recent dry/no-dry parity fix), `rag-production-kit` (today's #33 already filled the `--suite` filter), `agent-orchestration-platform` (retry-cap landed; might have a docs / public-surface gap), `nextjs-streaming-ai-patterns` / `ai-app-integration-tests` (TS frontends, less touched).

## 2026-05-25 — Issue #30: Workload validates fields at construction
**Duration:** ~15 min · **Branch:** `session/2026-05-24-issue-30`

- `Workload` at `async_pipelines/benchmark.py:32` is a frozen dataclass with `n_docs`, `llm_call_seconds`, `concurrency`, `batch_size`. Three of the four were guarded only downstream (concurrency / batch_size at pipeline `__init__` per #28/#29; latency by `asyncio.sleep`). `n_docs` was completely unguarded — `Workload(n_docs=0)` produced an empty `docs` list at `bench_1000_doc.py:43`, near-zero `duration_seconds`, and the speedup math then divided by zero or yielded `inf`. A silently bogus benchmark could have landed in the published markdown.
- Added `__post_init__` raising `ValueError(f"{field} must be ...; got {value}")` for `n_docs < 1`, `llm_call_seconds < 0`, `concurrency < 1`, `batch_size < 1`. Defense-in-depth on the last three is intentional: surfaces the failure at the Workload site where the operator misconfigured, not inside an inner pipeline factory call — same "proximate failure" rationale as today's `rag-production-kit` PR #34 (Retriever construct-time `k_rrf`).
- Eleven new test cases in `tests/test_benchmark.py` under a `#30` block: parametrized over each field × bad-values (3 + 2 + 2 + 2 = 9 cases), plus zero-latency acceptance (instant-LLM smoke test is meaningful), plus all-ones minimum-valid pin (future contract-tightening regression guard). Full suite 119/119 (was 108 after #28).

**Why this work, this session:** Sister to today's portfolio-wide constructor-validation parity sweep. Seventh Phase B+C target of the 180-min day session after `llm-eval-harness` #40, `llm-cost-optimizer` #34, `rag-production-kit` #36, `embedding-model-shootout` #29, `chunking-strategies-lab` #27, `vector-search-at-scale` #27. The pattern is now portfolio-wide: every operator-supplied dataclass / constructor with numeric or load-bearing string fields validates them at construction.

**Open questions / blockers:** none — PR ready for review.

**Next session:** Within the 15-min cleanup buffer of the 180-min cap. Wrap with the final report after this PR.

## 2026-05-25 — Issue #32: isinstance(int) + math.isfinite guards across core, benchmark, tool_dispatch
**Duration:** ~25 min · **Branch:** `session/2026-05-24-issue-32`

- Three public entry points (`process`, `stream`, `dispatch_tool_calls`) and `Workload` had sign-only checks on integer (concurrency, queue_size, n_docs, batch_size) and finite (timeout, llm_call_seconds) parameters. NaN, +/-Infinity, fractional, and bool slipped through. The worst cases: `concurrency = NaN` propagates into `asyncio.Semaphore(NaN)` raising a cryptic deep TypeError at acquire; `timeout = +Infinity` makes `asyncio.wait_for` never fire — silent disable; `NaN llm_call_seconds` skews published benchmark throughput numbers because the simulated-latency sleep becomes platform-dependent.
- Tightened each entry point to `isinstance(int)` (bool excluded explicitly) for count fields and `math.isfinite` for timeout/llm_call_seconds. Error messages updated from "must be positive" to "must be a positive int" or "must be a finite positive number" so callers can grep the new contract. Six pre-existing tests pinning the old strings updated via bulk sed.
- New parametrized tests in `tests/test_process.py` (process concurrency + timeout) and `tests/test_benchmark.py` (Workload four fields). Test count 146.

**Why this work, this session:** Twelfth (and final) Phase B+C target in the 360-min night session. Second PR in python-async-llm-pipelines tonight; the first was via the Phase A fixup-merge of #31 (Workload sign-only `__post_init__`). The two together cover both the construction surface and the runtime-entry surface, completing the portfolio's contract-tightening arc.

**Open questions / blockers:** none — PR ready for review.

**Next session:** The portfolio finiteness/integer-extension sweep is now at full coverage across all 12 repos (12 Phase B+C PRs + 7 Phase A fixup-merges tonight = 19 substantive items). Next sessions can pivot to a different harm class or pick up the demo-capture operator-required follow-ups.

## 2026-05-26 — Issue #34: AsyncPipeline + BatchedAsyncPipeline constructors complete the #32 sweep
**Duration:** ~20 min · **Branch:** `session/2026-05-25-2330-issue-34`

- `AsyncPipeline.__init__` and `BatchedAsyncPipeline.__init__` were the two remaining sign-only `< 1` construction sites in `async_pipelines/benchmark.py` after #32 (`Workload.__post_init__` + `process()` + `stream()` + `dispatch_tool_calls()`). Tightened both with `isinstance(int) + reject bool` above the existing `< 1` check, mirroring `Workload.__post_init__` from #32 (same file). `SerialPipeline.__init__` reviewed and skipped — it takes no numeric parameters.
- Closed the broken-eager-validation-contract failure mode: `AsyncPipeline(..., concurrency=True/1.5/NaN)` previously slipped past the construction-time check (`True < 1` is False, etc.), surfaced from `process()`'s #32-tightened validator with the error pointing at the wrong site. The documented eager-validation guarantee ("a misconfigured workload spec should surface at construction not at the first run()") was effectively false for non-int types. PR makes the comment true.
- Five new parametrize blocks in `tests/test_benchmark.py` following `_BAD_INT`: three type-reject (AsyncPipeline.concurrency, BatchedAsyncPipeline.concurrency, BatchedAsyncPipeline.batch_size), two acceptance pins over `[1, 2, 4, 8, 32]`. Existing `rejects_zero` / `rejects_negative` tests continue to pass unchanged (preservation pin). 25 new collected cases; full suite 146 → 171. Ruff clean.

**Why this work, this session:** Fifth Phase B+C target in the 360-min night session. Direct continuation of #32 — the same sweep but at the public pipeline class constructors, which is where users actually see the error. Picked via build-sequence #8 after `vector-search-at-scale#32` (#4).

**Open questions / blockers:** none — PR ready for review.

**Next session:** Continue the loop. `agent-orchestration-platform` (build #9, TypeScript) and `mcp-server-cookbook` (build #10, TypeScript) are next. The TypeScript validation pattern is different (numeric coercion is more permissive at the type system level, but `typeof === 'number'` + `Number.isInteger` + `!Number.isFinite` is the established shape there).

## 2026-05-26 — Issue #36: Add `async_pipelines/io_utils.atomic_write_text`, route bench scripts through it
**Duration:** ~22 min · **Branch:** `session/2026-05-26-1938-issue-36`

- Four production write sites in this repo's bench scripts used `Path.write_text` without atomicity: `bench_1000_doc.py` writes the markdown rendered into the README's "Benchmark Results" section plus a companion JSON for downstream tooling, and `bench_backpressure.py` does the same shape. A signal between the implicit `open(..., "w")` truncate and `close()` flush leaves the destination zero-length or partial — README front-page failure on GitHub, `JSONDecodeError` for the tooling.
- New `async_pipelines/io_utils.py:atomic_write_text(path, text, encoding="utf-8")` matches the portfolio standard. Both bench scripts updated to import and use it.
- Tests: 6 unit + 2 integration. Integration tests use `importlib.util` to load each script as a module — required pattern detail: the module must be registered in `sys.modules` *before* `exec_module` runs so dataclasses inside the script can find their own `__module__` during class creation (otherwise dataclasses raises AttributeError walking sys.modules). D-011 codifies the helper's placement.

**Why this work, this session:** Fourth Phase B issue of today's DAY session. Closes the python-side atomic-write gap in the four-of-twelve cohort not in the morning arc. Portfolio atomic-write coverage now at 9 of 12 repos.

**Open questions / blockers:** none — PR ready for review.

**Next session:** Two more candidates remain — `chunking-strategies-lab` (2 sites in run_matrix.py) and `vector-search-at-scale` (5 sites across load.py, harness.py, hnsw_grid.py, cost_table.py). `nextjs-streaming-ai-patterns` has no on-disk write paths to harden. Today's budget has room for both remaining sweeps to reach 12-of-12 saturation.

## 2026-05-26 — Issue #38: README decision-range upper-bound lock
**Duration:** ~6 min · **Branch:** `session/2026-05-26-2332-issue-38`

- Bumped README range citation D-010 → D-011 (catching the drift from #36).
- Added `tests/test_readme_decision_range.py` so future drift fires loud.

**Why this work, this session:** Smoking gun — D-011 had landed in #36 (the `async_pipelines.io_utils` package-level helper) but the README's `D-002…D-010` bound was stale. The architecture-doc-lock already caught the doc-side omission in Phase A; the new readme-lock now traps the sister drift class.

**Open questions / blockers:** none.
**Next session:** Continue to agent-orchestration-platform (TypeScript repo — translate the test).

## 2026-05-27 — Issue #40: drop stale "· this PR" from two README section headers + banned-phrase lock
**Duration:** ~12 min · **Branch:** `session/2026-05-27-0330-issue-40`

- Two section headers in `README.md` carried PR-time framing for shipped surface: `Tool dispatch (#2 · this PR)` (line 223), `1000-doc benchmark (#4 · this PR)` (line 268). The benchmark even has a real numbers table in `docs/benchmarks.md` — these are not PRs in flight.
- Rewrote both to steady-state form.
- New lock: `tests/test_readme_banned_phrases.py`. **Tightened pattern**: `BANNED_PHRASES = ("· this pr",)` (middle dot + space + "this pr"), not the bare `"this pr"` used in the prior three repos. Reason: this README contains the legitimate prose "Bounded queue applies backpressure to this producer." — substring match on "this pr" would false-positive there. The middle-dot pattern matches the exact section-header drift shape (`## Foo (#N · this PR)`) and doesn't collide with any prose.
- Lock test 3/3 pass. Full suite 183/183 pass. Verified loud-fail on synthetic reintroduction.

**Why this work, this session:** Iteration 6 of an autonomous NIGHT session, fourth (and final known) repo in the README banned-phrase lock propagation arc.

**Open questions / blockers:** Pattern divergence — three prior repos (`prompt-regression-suite`, `llm-cost-optimizer`, `embedding-model-shootout`) shipped with `BANNED_PHRASES = ("this pr",)`. They don't currently have the false-positive collision, but could acquire one in the future. Worth a follow-up to tighten them for portfolio uniformity.

**Next session:** Touch-up iteration to align the three prior locks to the tightened pattern.

## 2026-05-27 — Issue #42: CONTRIBUTING.md cadence-wording propagation
**Duration:** ~3 min · **PR:** #43

- Replaced pre-D-008 `~60-minute session cap` line with D-008 (180/360 min, multi-issue loop) and D-004 (Phase A PR auto-merge) wording, matching the bootstrap template post-portfolio-ops#3.

**Why this work, this session:** Iteration in the autonomous NIGHT session propagation arc for portfolio-ops#3.

**Open questions / blockers:** none.

**Next session:** continue portfolio propagation.

## 2026-06-01 — Issue #44: Workload/RunResult to_dict + dump_benchmark_json observability parity
**Duration:** ~18 min · **Branch:** `session/2026-06-01-2327-issue-44`

- Shipped `Workload.to_dict()` and `RunResult.to_dict()` on the two benchmark dataclasses, pinning the JSON contract so future internal-only fields don't leak into the JSON surface that downstream consumers parse. `RunResult.to_dict` preserves `speedup_vs_serial=None` for the serial baseline (consumers route on `None`) and shallow-copies `extra` so the frozen dataclass can't be mutated through the returned dict.
- Shipped `async_pipelines.benchmark.dump_benchmark_json(path, *, workload, results)` — package-level helper that writes the combined `{"workload": ..., "results": [...]}` payload atomically via `atomic_write_text` (D-011). JSON shape is byte-identical to the pre-#44 inline output that `scripts/bench_1000_doc.py` produced.
- Refactored `scripts/bench_1000_doc.py` to use the new helper and dropped its `dataclasses.asdict` import. `scripts/bench_backpressure.py` is intentionally untouched: its `BackpressureResult` and `StreamMetrics` shapes are different dataclasses outside this issue's `Workload`/`RunResult` scope.
- `tests/test_benchmark_dump.py` is 11 cases — including a load-bearing byte-identical-to-pre-#44 shape lock that constructs the old `asdict` payload in the test and byte-compares against the new helper's output. The atomic-write contract test monkey-patches `os.replace` to raise mid-write, then asserts no partial file remains at the destination path.
- README "1000-doc benchmark (#4)" gains one sentence about the pinned JSON surface; `docs/architecture.md` §4 gains a "JSON observability surface (#44)" paragraph cross-referencing the three sister-repo PRs that established the pattern earlier in this session.
- Live-tested with `scripts/bench_1000_doc.py --n 50 --latency 0.001 --concurrency 4 --batch-size 2`: real speedup numbers (serial 1×, async 3.8×, async+batched 7×) with byte-identical JSON shape. Full suite 194 / 194 pass, ruff clean.

**Why this work, this session:** Third iteration of the day-session loop. After the validate-pattern propagation in iterations 1-2 (emb-shootout #46, chunking-lab #38), the OTHER pattern that landed today in Phase A — the observability-parity to_dict + dump_aggregate_json shape from rag-kit #51 / cost-optimizer #51/#53 — generalizes cleanly to async-pipelines' benchmark JSON output. The fail-fast-read class of repos was already saturated; this was the next-highest-leverage gap.

**Open questions / blockers:** None — ready for review.

**Next session:** Continue the day-session loop. Remaining untouched-since-2026-05-27 candidates: `vector-search-at-scale` (no JSONL inputs, no obvious analog), `agent-orchestration-platform`, `mcp-server-cookbook`, `nextjs-streaming-ai-patterns`, `ai-app-integration-tests`. Check `agent-orchestration-platform` next per build sequence.

## 2026-06-02 — Issue #46: StreamMetrics.to_dict + BackpressureResult.to_dict (close last asdict gaps)
**Duration:** ~18 min · **Branch:** `session/2026-06-02-0403-issue-46`

- Follow-on to #45's package-level `Workload.to_dict` / `RunResult.to_dict` / `dump_benchmark_json`. Closed the two remaining `asdict` surfaces:
  - `async_pipelines/core.py`: `StreamMetrics.to_dict` pins the 5-field **public** contract and explicitly excludes the private `_started_monotonic` field. Pre-#46 `asdict(m)` silently leaked that internal timing checkpoint into the `scripts/bench_backpressure.py` JSON, which downstream operators reading the bench output would see as a confusing field with no documented meaning.
  - `scripts/bench_backpressure.py`: `BackpressureResult.to_dict` (7-field contract, `metrics` shallow-copied) replaces both `metrics=asdict(m)` (L96) and `[asdict(r) for r in results]` (L166). `asdict` import dropped.
- `scripts/bench_1000_doc.py` was already wired through `dump_benchmark_json` by #45 — no work needed there. (My initial grep showed stale asdict references but that was pre-rebase against the latest main.)
- 7 new tests: 3 in `test_stream.py` (StreamMetrics sorted-keys pin, `_started_monotonic` exclusion regression net, value round-trip) + 4 in new `test_bench_backpressure.py` (BackpressureResult sorted-keys pin, value round-trip, metrics shallow-copy guard, JSON round-trip). 201/201 pass (was 194). Ruff check + format clean.
- `grep -rn asdict scripts/ async_pipelines/` returns only documentation references (the inline comments documenting the prior asdict shape). No source-level asdict serialization remains.

**Why this work, this session:** Iteration 7 of the night session loop. After completing the observability-parity arc across `llm-cost-optimizer` (via #54), audit of `python-async-llm-pipelines` showed two parallel asdict surfaces that #45's package-level work hadn't covered. This PR completes both levels (package + script) of the arc for this repo, matching the sister-repo posture in `llm-cost-optimizer` after #54.

**Open questions / blockers:** none — ready for review.

**Next session:** Observability-parity arc fully saturated across both package and script levels in this repo. Future iterations can pivot to operator-blocked items (demo capture) or novel parity opportunities outside the asdict / to_dict arc.

## 2026-06-17 — Issue #48: Workflow YAML-parseability lock
**Duration:** ~7 min · **Branch:** `session/2026-06-17-1926-issue-48`

Added `tests/test_workflows_yaml_parseable.py` (3 tests for `ci.yml`)
and pulled `pyyaml>=6.0` into `dev` extras.

**Why this work, this session:** Ninth hop of the `portfolio-ops#30`
propagation arc.

**Open questions / blockers:** none — PR #49 open.

**Next session:** continue propagation to the remaining 3 repos.

## 2026-06-18 — Issue #50: timeout-minutes guard + lock test
**Duration:** ~10 min · **Branch:** `session/2026-06-18-0329-issue-50`

- Added `timeout-minutes: 15` to every job in `ci.yml` (`lint`, `test`, `memory-check`).
- Added `tests/test_workflows_timeout_minutes.py` — 10 new tests (1 smoke + 3 jobs × 3 parametrized invariants).

**Why this work, this session:** seventh hop in the portfolio-wide timeout-minutes propagation arc.

**Open questions / blockers:** none.

**Next session:** continue propagation. Four repos remain: agent-orchestration-platform (TS), mcp-server-cookbook (TS), ai-app-integration-tests (TS), portfolio-ops itself.

## 2026-06-18 — Issue #52: concurrency guard + lock test
**Duration:** ~9 min · **Branch:** `session/2026-06-18-1532-issue-52`

- Added top-level `concurrency:` to `ci.yml`.
- Copied lock test; docstring origin updated.

**Why this work, this session:** ninth per-repo hop in the
concurrency-lock arc.

**Open questions / blockers:** none. Test count 211 → 218.

**Next session:** continue propagation to remaining 3 repos.

## 2026-06-22 — Issue #54: return_exceptions must not collect BaseException
**Duration:** ~25 min · **Branch:** `session/2026-06-22-0510-issue-54`

- Found by reading the bounded-concurrency core: both `process._run_one` and `stream._consume` caught `BaseException` and stored it in the results list under `return_exceptions=True`. That option exists to keep a batch alive when one item's `fn` raises an ordinary `Exception` — but `BaseException` is too broad, so `KeyboardInterrupt`, `SystemExit`, and `asyncio.CancelledError` were swallowed into the output list. Demonstrated empirically: a `KeyboardInterrupt` raised mid-batch came back as `[10, KeyboardInterrupt(...), 30]` instead of interrupting the program. A stored `CancelledError` is worse — it defeats cooperative cancellation.
- Fix: collect only when `isinstance(e, Exception)`; re-raise anything else, at both sites. This mirrors `asyncio.gather(return_exceptions=True)`, which deliberately only collects `Exception`. The `return_exceptions=False` path is unchanged and `stream` still calls `queue.task_done()` before re-raising. 3 regression tests (custom non-Exception BaseException subclass to avoid `asyncio.run`'s KeyboardInterrupt signal quirks). Suite 218 → 221, ruff clean. PR #55 ready.

**Why this work, this session:** with the priority tier's genuine-bug surface exhausted for this run (nextjs, prompt-regression-suite, and embedding-model-shootout all reviewed and found genuinely clean — no fabricated work), I rotated to a non-tier repo. Concurrency code is the likeliest place for a real, review-resistant bug, and this one is a clean correctness/operability hazard (a swallowed Ctrl-C / cancellation), filed priority:high.

**Open questions / blockers:** none.

**Next session:** `StreamMetrics.max_queue_depth` is sampled after `await queue.put`, so it can undercount the true peak depth when a consumer drains during the put. Metrics-accuracy nit; low-pri filler if needed.

## 2026-06-22 — Issue #56: benchmark — attach_speedup dropped duplicate-named results
**Duration:** ~20 min · **Branch:** `session/2026-06-22-2322-issue-56`

- Found by a Phase A dogfood read of `benchmark.py`. `attach_speedup` built a `{pipeline_name: result}` dict from its input and then iterated `by_name.values()` to produce its output. That silently dropped duplicate-named measurements (running a pipeline twice for stable timings: 3 results in → 2 out) and coupled output identity to dict-insertion order rather than the input sequence — violating the docstring's per-input "Returns a new list" contract. The dict's only real job is to locate the `serial` baseline.
- Fix: materialize the input once (it's typed `Iterable`, possibly a one-shot generator), find the `serial` baseline by scanning that list, and map over the materialized list so output is 1:1 with input, order and duplicates preserved. No change to the speedup math or the serial/zero-duration handling the existing tests pin.
- 3 regression tests (duplicate measurements survive, input order preserved when serial isn't first, one-shot generator handled). The duplicate test fails pre-fix (2 ≠ 3), verified via git-stash. Suite 221 → 224, ruff clean. PR #57 ready.

**Why this work, this session:** the portfolio is saturated (no open actionable issues). I swept `core.py` and `tool_dispatch.py` (both genuinely clean, hardened through #32/#36/#46) and chunking-strategies-lab (clean; an agent's "semantic offset gap" candidate was a false positive — per-chunk D-005 holds and gap-free tiling isn't a semantic-strategy contract), then found this real silent-drop bug in the benchmark utility — exactly the "silent numerical quality" class the portfolio guards against, in a repo whose deliverable is trustworthy speedup numbers.

**Open questions / blockers:** none.

**Next session:** `StreamMetrics.max_queue_depth` is sampled after `await queue.put`, so it can undercount the true peak depth when a consumer drains during the put — metrics-accuracy nit, low-pri filler if needed (carried from the prior session and still open).

## 2026-06-23 — Issue #58: bench --out *.json clobbered the markdown report
**Duration:** ~20 min · **Branch:** `session/2026-06-23-0358-issue-58`

- Fixed a silent-data-loss bug in `scripts/bench_1000_doc.py`. It wrote the markdown report to `--out`, then derived the raw-JSON path with `out_path.with_suffix(".json")` — a no-op when `--out` already ends in `.json`. The JSON dump (no overwrite guard) then overwrote the markdown report on the same path, while the script still printed "benchmarks wrote <path>".
- On collision the script now appends `.json` to the name (`report.json` → `report.json.json`) so both survive. Added a regression test via the existing `_load_script` helper. Red pre-fix, green post-fix. Suite 224 → 225, ruff clean.

**Why this work, this session:** found by a different-angle second pass in the night session's Phase A dogfood wave (first pass on this repo was clean). A real silent-data-loss bug on the documented `--out` CLI flag.

**Open questions / blockers:** none.

**Next session:** `attach_speedup` returning `0.0×` (vs `None`) for a non-serial row with non-positive duration is only reachable with hand-built results; left out of scope.

---
## 2026-06-24 — Issue #60: attach_speedup returned 0.0 (not None) for a zero-duration candidate
**Duration:** ~14 min · **Branch:** `session/2026-06-24-0421-issue-60`

- `attach_speedup` returns `None` to signal an undefined speedup when the serial baseline ran in zero time, but the same divide-by-zero on the candidate axis (a non-serial run with `duration_seconds == 0`) returned `0.0` — which reads as the slowest result and would mis-rank an infinitely-fast pipeline. Made both branches return `None`.
- 1 new test mirroring the zero-serial case. Red via `git stash`, green after. Suite 225 → 226, ruff clean.

**Why this work, this session:** python-async-llm-pipelines was next non-tier in build sequence; tool_dispatch.py and core/benchmark were largely hardened, so the dogfood surfaced this low-reachability-but-genuine divide-by-zero sentinel inconsistency. Filed `priority:low` and was honest about reachability.

**Open questions / blockers:** none.

**Next session:** io_utils.py remains; vector-search-at-scale's dogfood this run produced a false positive (HNSW returning fewer than k with small ef_search is the recall sweep's measured behavior, not a bug) — don't re-file it.

## 2026-06-26 — Issue #62: guard make_batch_caller's batch_seconds
**Duration:** ~20 min · **Branch:** session/2026-06-26-0311-issue-62

- `make_batch_caller` is a public exported helper whose `batch_seconds` value went straight into `asyncio.sleep` without validation — the one latency/timing seam in `benchmark.py` that skipped the finite/non-negative guard every sibling already enforces (`Workload.llm_call_seconds`, the `timeout` params, the `concurrency`/`batch_size` int seams from #32/#34).
- A negative value makes the sleep return immediately (a `-5` sleep returns in ~0.02 ms), collapsing the batched pipeline's simulated round trip and inflating the reported `speedup_vs_serial` — the exact published-throughput corruption `Workload.__post_init__`'s comment already warns about. NaN/+Inf corrupt the asyncio timer heap or hang.
- Added an eager fail-at-construction guard naming the field, plus 10 parametrized tests (rejected: NaN/±Inf/negative; accepted: 0.0/positive/None). Full suite green (236), ruff clean.

**Why this work, this session:** Phase A selection landed here via the 36h staleness rule with zero open issues, so the README/code was audited for a real defect — this closes the last unguarded latency input in the benchmark module, extending the #32/#34/#54/#58/#60 hardening arc.

**Open questions / blockers:** none. `FakeLLM.latency_seconds` itself is still unvalidated (the fallback path) — deferred as a separate low-priority seam, only reachable if a caller hand-builds a FakeLLM with a bad latency.

**Next session:** python-async-llm-pipelines is fully hardened on the timing/finite-guard axis; rotate per selection rules.

## 2026-06-27 — Issue #64: regenerate stale backpressure artifact
**Duration:** ~15 min · **Branch:** `session/2026-06-27-0340-issue-64`

- The committed `docs/backpressure.json` predated #46 and still carried `metrics._started_monotonic` (a private timing checkpoint, 2 occurrences) — a field `StreamMetrics.to_dict` has correctly excluded since #46. The code path was already correct (the bench serializes via `r.to_dict()`); only the committed artifact was stale.
- Regenerated `docs/backpressure.{json,md}` honestly by re-running `python scripts/bench_backpressure.py --compare` (dep-free asyncio + tracemalloc, no API key). The new JSON has the clean 5-field metrics contract, the OOM-safety invariant (`max_queue_depth` ≤ `queue_size`, 8 and 32) holds, and timing fields differ as expected for a real re-measure (not hand-edited). Full suite green; the shape pins in `test_bench_backpressure.py` still hold. Docs-only change.

**Why this work, this session:** sixth issue of a multi-issue NIGHT run; chose to close a real pre-existing tracked issue rather than manufacture new dogfood work.

**Open questions / blockers:** none.

**Next session:** committed bench artifacts now match the post-#46 5-field metrics surface.

## 2026-06-27 — Issue #66: timeout path relabeled fn's own TimeoutError
**Duration:** ~25 min · **Branch:** `session/2026-06-27-0438-issue-66`

- All three timeout sites (`process`, `stream`, `dispatch_tool_calls`) wrapped the call in `asyncio.wait_for(fn(item), timeout)` and caught `TimeoutError` unconditionally as `PipelineTimeoutError`. But `wait_for` propagates the coroutine's *own* `TimeoutError` unchanged, so a `fn` re-raising a downstream socket/httpx timeout was indistinguishable from the harness deadline firing — the bare `except` relabeled the unrelated failure as a deadline breach with a deadline that never fired. The `timeout=None` path preserves the original error, proving the intended contract. This corrupts error types for any `fn` touching network IO — the library's primary use case.
- Fixed at all three sites with `async with asyncio.timeout(timeout) as cm:` + `if cm.expired(): raise PipelineTimeoutError(...)` / else `raise`, so only the deadline's own firing maps to `PipelineTimeoutError`. Added 3 tests (process/stream/dispatch preserve the domain `TimeoutError` under a generous non-firing timeout); the existing slow-path tests confirm a genuine deadline still raises `PipelineTimeoutError`. Suite 236 → 239, ruff clean.

**Why this work, this session:** fourteenth issue of a multi-issue NIGHT run; python-async's first dedicated bug-hunt surfaced this high-confidence three-site logic bug.

**Open questions / blockers:** none.

**Next session:** the timeout feature now preserves `fn`'s own `TimeoutError`; only a real deadline maps to `PipelineTimeoutError`.

## 2026-06-29 — Issue #68: serial-baseline speedup contract docstring was wrong
**Duration:** ~16 min · **Branch:** `session/2026-06-29-0318-issue-new`

- `RunResult.to_dict`'s docstring and `tests/test_benchmark_dump.py` claimed the serial row serializes `speedup_vs_serial=None` and that JSON consumers should route on `None` to skip the serial row. The shipped code does the opposite: `attach_speedup` gives the serial row its self-ratio `1.0`, `bench_1000_doc` always attaches before dumping, and the committed `docs/benchmarks.json` carries `("serial", 1.0)` with the README rendering `1.00×`. `None` actually marks the *unattached* case (the `run_pipeline` default, or a result set with no serial row), not the serial row — so a consumer following the documented contract would mishandle serial.
- Rewrote the `to_dict` docstring, fixed the coverage-matrix note, renamed the misnamed `..._for_serial_baseline` test to `..._when_unattached`, and added `test_attach_speedup_serial_row_serializes_as_one_not_none` to lock the real contract. No runtime behavior change (serial→`1.0` was already tested).

**Why this work, this session:** second issue of the night run; `python-async-llm-pipelines` was the stalest real repo (36h, selection rule 2). The repo is otherwise extremely mature (240 tests, every seam hardened) — this doc-contract drift was the one genuine gap found.

**Open questions / blockers:** none.

**Next session:** repo remains saturated; future drift on the `to_dict` speedup contract is now locked by an explicit attach-then-serialize test.

## 2026-06-29 — Issue #70: architecture.md documented a nonexistent per_item_timeout kwarg
**Duration:** ~17 min · **Branch:** `session/2026-06-29-0412-arch-timeout-kwarg`

- `docs/architecture.md` documented a `per_item_timeout` kwarg on process/stream, but the real keyword-only arg is `timeout` (a reader copying `process(..., per_item_timeout=5.0)` gets a TypeError). This is the exact #21 drift — already fixed in the README and locked, but the README-only lock test never checked architecture.md. Also fixed the `asyncio.wait_for` → `asyncio.timeout` mechanism wording.
- Renamed all three doc sites and added a lock test that derives the kwarg from `inspect.signature` and asserts architecture.md doesn't resurrect `per_item_timeout`.

**Why this work, this session:** fourteenth and final issue of the night run. Second PR in this repo (alongside #69); both append MEMORY → serial rebase at merge time expected. This issue exemplifies the systemic pattern the night run surfaced: every repo's architecture-doc test locks paths/decisions/banned-phrases but not symbol/kwarg/count accuracy, which is why doc-contract drift accumulated portfolio-wide.

**Open questions / blockers:** none.

**Next session:** the timeout kwarg name is now locked in both README and architecture.md.

## 2026-07-01 — Issue #72: timed-path docstrings named `asyncio.wait_for`, code uses `asyncio.timeout`
**Duration:** ~30 min · **Branch:** `session/2026-07-01-0305-issue-72`

- The `process` docstring (`core.py:125`) — the contract a reader of this reference repo copies — described the per-item timed path as wrapping `fn` in `asyncio.wait_for`. Post-#66 the implementation uses `asyncio.timeout()` + `cm.expired()` so only the deadline's own firing maps to `PipelineTimeoutError` (an inner downstream `TimeoutError` propagates unrelabeled). Fixed the named site plus two siblings of the same defect — the `dispatch_tool_calls` docstring (`tool_dispatch.py:137`) and the `core.py:140` NaN-rationale comment — and three README contract mentions (~179/221/263).
- Left the two intentional `wait_for()` *contrast* comments (`core.py:163`, `tool_dispatch.py:240`) that explain why #66 moved away, and two incidental test-internal mentions.
- +4 lock tests (`tests/test_docstring_timeout_api.py`, parametrized over `process`/`dispatch_tool_calls`): each docstring must name `asyncio.timeout` and must not carry `wait_for`. `inspect.getdoc` sees only the docstring, so it doesn't fight the contrast comments. All four fail pre-fix (stash-and-rerun), pass post-fix. Suite 245 passed, ruff + format clean.

**Why this work, this session:** python-async-llm-pipelines was the only repo stale beyond the 36h floor (~47h); all five priority-tier repos were under 18h. #72 was its single open issue — a low-priority docs followup — and is a further instance of the wait_for→timeout rename from #66 not fully propagating.

**Open questions / blockers:** none — ready for review.

**Next session:** continue the multi-issue loop; re-run repo selection.

## 2026-07-03 — Issue #74: symbol-resolution doc-lock (propagates portfolio-ops #55) (~30 min)

**What got done.** Added a symbol-resolution invariant to `tests/test_architecture_doc.py`: every `<submodule>.<symbol>` ref and multi-word CamelCase public type named in `docs/architecture.md` must resolve against the `async_pipelines` package, its submodules, or the Python builtins. This repo already carried the #70 `timeout` kwarg-name lock; the new check is orthogonal — it guards every named *type* (`FakeLLM`, `RunResult`, `StreamMetrics`, `ToolRegistry`, `ToolResult`, plus builtin `KeyboardInterrupt`). `None` is correctly excluded (no internal boundary). Baked in an inverse-safety-net test and hard-pins. Suite +4 tests, ruff clean. This completes the Python side of #55 propagation.

**Process note.** The code commit was briefly authored on `main` by mistake (the loop iteration skipped the `git checkout -b` step after filing the issue). Caught immediately: created the session branch at the commit, `reset --hard` local main to the prior commit, and force-restored `origin/main` to that prior commit (`44bed63`) with `--force-with-lease`. No trace remains on main; the work is homed on the session branch and PR #75.

**Why prioritized.** Fourth worked issue of the DAY run, the last Python gap repo for #55.

**Open questions / blockers.** None — ready for review.

**Next session:** verify the TS variants (mcp-server-cookbook, nextjs-streaming-ai-patterns, ai-app-integration-tests) already carry equivalent exported-name locks per their docstrings; if any lacks one, that's the remaining #55 scope.

## 2026-07-09 — Issue #76: bench_1000_doc bad-input exit-2 parity (~25 min)

**What got done.** `scripts/bench_1000_doc.py` constructed `Workload(...)` directly in `amain`, so a bad operator input (`--n 0`, `--concurrency 0`, `--batch-size 0`, negative `--latency`) let `Workload.__post_init__`'s `ValueError` escape as a raw traceback at exit 1. Its sibling `scripts/bench_backpressure.py` (`main_async`) already translates the same class of bad input to a clean stderr line at exit 2. Wrapped the `Workload(...)` construction in a `try/except ValueError` → `print("invalid workload: …", file=sys.stderr); return 2`, preserving the field-named message so the operator still learns which flag was wrong. Added 4 parametrized regression tests (each fails pre-fix with a raw `ValueError`, passes post-fix asserting `rc == 2`, a clean stderr line, no traceback, no artifact written) plus a lower-boundary test proving valid `n=1/concurrency=1/batch_size=1` still runs. Full suite 254 pass, ruff clean.

**Why prioritized.** No open issues in the priority tier; fell through lco (both open issues are JT-gated `decision-revisit`) and vsas (#71/#78 both JT-gated) to python-async-llm-pipelines, the stalest repo (~5 days). Found via the sibling-incomplete-fix meta-lens; on-theme with this cycle's portfolio-wide exit-code-contract sweep (leh#158, prs#113, ems#87), applied here to the operator-script input seam instead of a CLI write seam.

**Deferred.** `run_pipeline`'s `docs_per_second=0.0` on a zero-duration run has the same "0.0 misranks an infinitely-fast result" shape that #61's `attach_speedup` fix addressed, but fixing it needs a `float | None` contract change touching `to_dict` / the markdown renderer / README doc-locks — out of scope for this issue; file separately if pursued.

**Open questions / blockers.** None — PR #77 ready for review.

**Next session:** pyasync's exit-code / clean-error contract is now consistent across both bench scripts; the timeout-relabel guard (#66) is confirmed present in all three core paths (process/stream/tool_dispatch) — that lens is exhausted here.

## 2026-07-10 — Issue #78: non-finite --consumer-ms guard in bench_backpressure (~18 min, night)

**What got done.** `bench_backpressure.py`'s `main_async` validated `--consumer-ms` with only `if args.consumer_ms < 0:`, so `nan`/`inf` (both valid `float()` inputs argparse accepts, both `< 0` == `False`) slipped into `asyncio.sleep(consumer_ms / 1000.0)`: `nan` raised `ValueError: Invalid delay` (raw traceback, exit 1) and `inf` **hung forever** — worse than the pre-#76 state (a silent hang, no exit). This is the sibling gap of #62/#32 (timing/latency fields must be finite: `Workload.llm_call_seconds`, `make_batch_caller.batch_seconds`) and #76 (bad operator input → clean stderr + exit 2). `--consumer-ms` got the sign check but not the finiteness check.

Changed the guard to `not math.isfinite(args.consumer_ms) or args.consumer_ms < 0` (added `import math`), message "consumer-ms must be a finite number >= 0", mirroring the sibling timing guards. Four tests (parametrized `nan`/`inf` → exit 2 + clean stderr + no traceback + no artifact, which also pins "no hang" since `inf` would otherwise block the test; valid-finite still runs; negative still exits 2). Full suite (258) + ruff green. Verified firsthand, including confirming the `inf` hang via a background-process liveness check.

**Why prioritized.** Static priority:high queue globally exhausted; found via a dedicated deep pass (the first-wave combined agent had only lightly swept this repo) using the sibling-incomplete-fix / exit-code-contract lens.

**Open questions / blockers.** None — PR ready for review.

## 2026-07-12 — Issue #80: architecture.md mermaid names non-existent StreamMetrics fields + wrong timeout exception
**Duration:** ~16 min · **Branch:** `session/2026-07-12-0954-issue-80`

- The §3 mermaid node listed `StreamMetrics` fields `queue_depth_samples`/`producer_blocked_seconds`/`consumer_idle_seconds` — none of which exist (the real fields are `produced`, `consumed`, `producer_pauses`, `max_queue_depth`, `producer_pause_seconds`, used correctly by the README + `to_dict()`). The §5 timeout diagram labeled the captured exception `asyncio.TimeoutError`, but the code relabels it `PipelineTimeoutError` (what the caller catches). Fixed both mermaid nodes and added two lock tests deriving the truth from `dataclasses.fields(StreamMetrics)` and the exported `PipelineTimeoutError`, mirroring the existing kwarg-name lock.

**Why this work, this session:** Eighth hit of the run — the doc-drift lens on architecture.md mermaid diagrams; invented symbols a reader would grep for in vain.

**Open questions / blockers:** none — ready for review.

**Next session:** Phase A merge PR for #80. (aop architecture.md event-kind snippet 7-vs-9 is a lower-confidence sibling, noted for consideration.)

## 2026-07-13 (Night) — Issue #82: README tree + D-004 decorator claim + stale D-range
**Duration:** ~30 min · **Branch:** `session/2026-07-13-0549-issue-82` · **PR:** #83

Three doc-accuracy drifts, same class, one PR:
- **README tree** listed only `core.py` + `tool_dispatch.py`, omitting `benchmark.py` (#4, a documented shipped primitive) and `io_utils.py`. Added both + a tree-completeness lock (set-equality with the package's non-dunder modules, inverse-verified).
- **architecture.md D-004** claimed "no decorator-based registration" — but `@registry.tool(name)` is the *intended* design: D-004's own recorded rationale is `decorator_form_for_natural_registration`, it shipped in the original #2 impl, is used 10+ times in the tests, and the README demonstrates it. Corrected the prose to match the recorded decision (register()/decorator, no inheritance) — the decision itself is unchanged.
- **Stale `D-002…D-010` range**: the README carried both `D-010` and `D-011`; `test_readme_decision_range` took `max()`, so the stale lower citation passed green. Fixed the citation and strengthened the lock to require *every* `D-002…D-NNN` citation to equal the latest active id.

Verified all three flag pre-fix. Full suite 262 pass; ruff clean.

**Why this work, this session:** parallel Explore agents scanned the untouched repos (aop/ems/vsas/pyasync); pyasync's three drifts were all verified firsthand.

**Open questions / blockers:** none — ready for review.

**Next session:** the `max()`-based decision-range lock gap likely exists in the 7 sister repos that propagated the same test (chunking, leh, lco, prs, rag, ems, vsas — named in the test docstring) — check each for a stale *lower* `D-002…D-NNN` citation its max-based lock misses. Also still open from the agent sweep: vsas `weaviate-oss` vs the actual `weaviate` module dir; aop "five named tools" vs six registered (borderline — use-case acceptance framing).

## 2026-07-14 (night) — Issue #84: bench scripts leak a raw OSError on an unwritable --out path
**Duration:** ~25 min · **Branch:** `session/2026-07-14-0526-issue-84` · **PR:** #85

Both benchmark scripts document an exit-2 operator-input contract (`bench_1000_doc.amain` translates a bad `Workload(...)` input to exit 2; `bench_backpressure.main_async` guards `--n`/`--consumer-ms`), but the **output-write seam** was unguarded. A bad `--out`/`--out-md`/`--out-json` (a read-only filesystem, a permission-denied dir, or a path component that is a file) made `atomic_write_text` raise `OSError`, which escaped as a raw traceback at exit 1 — the "success" range — *after* the benchmark already ran. Fixed by wrapping each write block in `try/except OSError` → clean stderr + `return 2`, the write-seam sibling of llm-eval-harness #158/#159. Verified firsthand in the venv (pre-fix `--out /nonexistent-readonly/x.md` raised `OSError: Read-only file system`, exit 1). Two new lock tests (one per script) plus two existing `test_io_utils_atomic_write` routing tests updated from the old "OSError propagates" pin to the new exit-2 contract. Full suite (264) green, ruff clean.

**Why this work, this session:** Third hit of the night run — a firsthand sibling hunt on pyasync's own bad-input exit-2 vein (#76/#77, #78/#79), finding the write seam that the input-read seam fixes never covered. (The wave-2 agents covered lco/mcp; pyasync was uncovered.)

**Open questions / blockers:** none — PR #85 ready for review.

**Next session:** Phase A merge PR for #84.

## 2026-07-14 (night) — Issue #86: atomic_write_text overflows NAME_MAX on a long basename
**Duration:** ~10 min · **Branch:** `session/2026-07-14-0756-issue-86` · **PR:** #87

The cross-repo `atomic_write_text` temp-name-overflow bug (rag#128 / mcp#96), final leg: a destination basename near `NAME_MAX` (255 bytes) overflowed the temp name and raised `OSError` ENAMETOOLONG, though a plain `write_text` succeeds. Reachable from the bench scripts' `--out`/`--out-md`/`--out-json` paths. Verified firsthand; ported `_cap_base_for_temp`. Full suite (265) green.

**Why this work, this session:** Twelfth hit — completes the cross-repo atomic-write sweep. The identical vulnerable helper is now fixed in 8 of 9 repos (rag, mcp, leh, chunking, lco, ems, prs, pyasync); only `vector-search-at-scale` remains (deferred — it already received two PRs this run), a documented one-line follow-up (`vector_bench/io_utils.py`).

**Open questions / blockers:** none — PR #87 ready for review.

**Next session:** Phase A merge PR for #86; port the same cap to vsas to close the vein portfolio-wide.

## 2026-07-31 — ruff 0.16.1 started formatting Markdown (#88, PR)

CI installs ruff unpinned through `pip install -e '.[dev]'`, and ruff 0.16.1 —
released since the last green run — extended `ruff format` to Python code
blocks *inside Markdown*. Nothing in this repo changed; the tool's scope did.
Six portfolio repos broke the same way on the same day: rag-production-kit,
llm-eval-harness, chunking-strategies-lab and llm-cost-optimizer went red on the
morning's merges, while prompt-regression-suite and python-async-llm-pipelines
were latent, set to go red on their next push.

The trap is version skew. Local venvs still carry 0.15.13, so `ruff format
--check` passes locally and fails in CI; reproducing it at all meant installing
0.16.1 into a throwaway venv. I only found it because my own in-flight PR went
red on lint and `main` turned out to be red too.

Reformatting the Markdown would have been the wrong fix. The lint contract here
has always been "format Python source", and prose is not Python source. The
sharpest case is chunking-strategies-lab, where the same sweep wanted to rewrite
`data/corpus/05_async_pipelines.md` — a pinned benchmark corpus document.
Editing a code block inside it changes the text the chunkers run over and shifts
every canonical metric. A lint tool must never rewrite a benchmark input.

So: `extend-exclude = ["*.md"]`, which re-states the scope the config always
meant, plus a lock test so a future pyproject cleanup can't silently re-expand
it. The test asserts on the config rather than shelling out to ruff, because the
intent needs to be un-droppable and the assertion has to hold on any ruff
version — including ones predating the Markdown feature, which is the very skew
that let this land unnoticed. Amusingly, the lock test itself tripped a *second*
0.16.1 change: UP036 now flags the `sys.version_info >= (3, 11)` tomllib import
guard at `target-version = "py311"`. Lint rules drift on minor releases too, not
just formatter scope.

Pinning a ruff range in `.[dev]` is the deeper fix, but that is a dependency
policy call across six repos rather than a bug fix, so it is flagged for JT
rather than made unilaterally.

## 2026-08-04 — Issue #90: a comment that named the goal while the code did the opposite

`async_pipelines` has three public entry points, and on a fail-fast failure they
raise three different things. `process` and `stream` let `TaskGroup`'s
`ExceptionGroup` through with the original exception inside, so `except*
ValueError` catches a failing `fn`. `dispatch_tool_calls` unwraps and re-raises
`PipelineError`, so the same `except*` catches nothing and the type survives only
as `__cause__`. And an unregistered tool name raises `ToolNotFoundError` bare,
because that check sits in the pre-resolve loop outside the TaskGroup.

Every doc that touched the subject said they were the same. The one that gave it
away was a comment above the dispatcher's re-raise: *"via PipelineError (parity
with `async_pipelines.process()`)"*. `process` does not raise `PipelineError`.
The comment named the goal while the code achieved the opposite of it — which is
precisely why it went unnoticed for so long, and which is a lens worth keeping: a
comment asserting parity with a named sibling is a claim you can go and *run*.

The dispatcher's docstring was wrong too ("the first exception propagates wrapped
in `PipelineError`" — not for an unregistered name), `process`'s said the
exception "propagates" (which reads as a bare `except ValueError` and matches
nothing), `stream`'s said "see `process`", and architecture.md's D-006 called it
"one mental model". The README was the only doc that had it right; its timeout
example uses `except*`.

The part I want to record is what happened next. I built the obvious fix for the
third shape — wrap the unregistered-name raise like the branch nine lines below
it — and it worked. Then it turned `test_dispatch_unknown_tool_fail_fast_raises_
immediately` red. That test names and pins the bare raise on purpose. So the code
was right and the docstring was wrong, and I reverted rather than overwrite a
decision that already has a test behind it.

The generalisable rule: before calling a contract asymmetry a bug, grep the suite
for a test that names it. An explicitly named test means deliberate, which makes
it a decision-revisit rather than a fix. Same conclusion the nextjs partial-json
work reached, arrived at from the other direction.

So this shipped as documentation plus tests, no behaviour change, and #90 is
reclassified as a decision-revisit with three options written out. I lean toward
wrapping only the unregistered-name path — the within-function inconsistency is
the part that actually bites a caller, and the cross-function difference is
defensible once it's documented — but it flips a deliberate test, so it's JT's
call.

The doc lock is the piece I'd reuse. Rather than banning the word "parity", it
requires anything describing the dispatcher's failure mode to name all three
shapes. A future editor restating the claim has to confront what differs, instead
of being caught out by a keyword filter.

Also swept and clean while I was in here: `process` and `stream` guard
`concurrency`, `queue_size` and `timeout` thoroughly (int, not-bool, finite), and
both acquire the semaphore *before* starting the timeout, so queue wait doesn't
count against a per-item deadline. That ordering is easy to get wrong and both
sites have it right.

275 passed. Shipped as PR #91.

## 2026-08-13 — Escaping the one free-form cell in the benchmark table (#92)

**Duration:** ~30 min · **Issue:** #92 · **PR:** #93

`render_markdown` writes the 1000-doc benchmark table into `docs/benchmarks.md`, which is committed. `pipeline_name` is its one free-form cell — everything else is a formatted number — and it reached the table unescaped, so a pipe in the name added a column the header and separator didn't have. GitHub then draws a mangled grid rather than a value anyone would question.

It's reachable rather than theoretical: `run_pipeline(pipeline: Any, docs)` reads `.name` off a caller-supplied object.

The interesting part is how it was found. An hour earlier, closing the equivalent issue in vector-search-at-scale, I wrote that a sweep showed the portfolio's other markdown row builders already escape. That was overstated — I'd checked four repos and not this one. Re-reading my own claim turned up the eighth issue of the run, and I posted a correction on the earlier issue. The lesson is to enumerate what was actually checked before writing "the rest are clean".

Two omissions are deliberate and both are pinned by tests rather than left implicit. Backticks aren't handled, because this cell isn't a code span and a backtick is inert here. And the sibling `bench_backpressure.py` gets no equivalent fix, because all nine of its cells are numbers — asserted in a test, so if someone later adds a free-form cell there, the test fails instead of the omission going quiet.

---

## 2026-08-21 — two fields, one clock, opposite answers (#94)

`RunResult` has two numbers worked out from the same `duration_seconds`:
`speedup_vs_serial` and `docs_per_second`. When the duration was zero they
disagreed about what that meant.

`attach_speedup` returns `None`, and its comment explains the reasoning
carefully: a run that took no measurable time is *infinitely fast*, so the ratio
is undefined, and reporting `0.0` "reads as the slowest-possible result and would
mis-rank it on a dashboard/plot". Twenty lines earlier, `run_pipeline` computed
`docs_per_second` and fell back to exactly that `0.0` — on the `docs/s` column,
which is the one a reader scans first to see whether async actually helped.

The fix was already written in the same file. It just hadn't been applied to the
second field.

The interesting part was the deciding-whether-to-do-it part. Grepping for
`docs_per_second` turned up this repo's own MEMORY: a session back in July had
already found it, deferred it as "not churn worthy alone", and left a note saying
to file it separately if pursued. So the question wasn't whether it was a bug —
that was settled — but whether anything had changed.

Something had. The deferral rested on reachability, so I measured it:
`time.perf_counter()` returned identical consecutive values on 240 out of 2000
back-to-back reads on this machine. A zero delta isn't a theoretical worry about
clock resolution; it's simply what this clock does when the work between two
reads is short enough, which a handful of documents against the fake LLM
certainly is. That measurement is the whole argument for doing it now, and it's
the one the earlier session didn't have.

The earlier note also estimated the blast radius as `to_dict`, the markdown
renderer, and the README doc-locks. In practice `to_dict` needed no change at all
— `None` already serialized to `null` there for the sibling field — and the
renderer needed one line, because the em-dash convention was already sitting
directly above it. Worth remembering that a deferred estimate is a guess until
someone reads the code.

I did make one change beyond the minimum. The snapshot doc-lock formatted the
cell with an unconditional `:.1f`. Once an artifact can legitimately contain
`null`, that would crash the very lock meant to check it — so the cell now goes
through a `None`-safe helper, matching the pair of helpers already there for the
speedup column.

And I nearly shipped a bad test. My first version of the invariant test
constructed a `RunResult` with `docs_per_second=None` and asserted it was `None`
— which is handing in the answer, and passed perfectly well against the unfixed
source. Only two of eight tests were red. The helper now produces the result
*from* `run_pipeline` with a frozen clock, and four are red. A test that
constructs the value under test isn't evidence of anything.

One case is deliberately left alone: an empty document list with a real elapsed
time still reports `0.0 docs/s`. That zero is truthful — zero documents really
were processed. Only a zero *duration* is undefined. It has its own test, because
it's exactly the sort of thing a later reader would helpfully fold into the same
branch.

Nothing was regenerated. The committed benchmark JSON still carries its three
real throughput numbers, and the doc-locks pass against it untouched.

### Postscript — two mistakes this issue cost me, both caught before merge

**I committed regenerated benchmark artifacts.** A `git add -A` in a follow-up
commit swept up `docs/benchmarks.json` and `docs/benchmarks.md`, which a local
run had rewritten with fresh timings. Those timings disagreed with the README's
quoted cells, and `test_bench_table_snapshot.py` — the lock that exists for
precisely this — went red on CI. Both files are reverted to `main` in their own
commit; the source fix is untouched.

What made it slow to see is worth remembering. After the bad commit,
`git status` read clean and `git diff HEAD` showed nothing, because the change
was now *committed* rather than pending. The tell was that running the snapshot
test on its own failed while an earlier full-suite run had passed. When asking
what a branch actually changes, compare against `main`, not against the working
tree.

The rule: never `git add -A` in a repo that generates artifacts. Stage the paths
you meant to change.

**And I wrote a test that asserted a property of the host's clock.** It checked
that `time.perf_counter()` can return two identical consecutive readings — true
on this Mac, 240 times in 2000 — and it failed on the Linux CI runner, where
20,000 back-to-back reads produced none at all. I had even written in its
docstring that the deliberately weak threshold would stop it going flaky on a
finer clock. That was the wrong diagnosis: the threshold isn't the problem, the
subject is. Lowering it would have bought flakiness instead of an honest failure.
The measurement belongs in the issue and in the code comment as the argument for
fixing the bug; the behaviour belongs in a test with a frozen clock.

---

## 2026-08-24 — Issue #96: three of four fields rejected `bool`; the fourth defines the benchmark

**What got done.** `Workload.__post_init__` validates four fields. `n_docs`,
`concurrency` and `batch_size` all reject `bool` explicitly. `llm_call_seconds`
— the simulated per-call latency every published throughput number is built on
— did not.

The comment directly above those guards states the missing rule *and* names the
harm for the very field it skipped:

> bool subclasses int and flattens operator intent. NaN `llm_call_seconds`
> skews the published throughput numbers because the simulated-latency sleep
> becomes platform-dependent.

Measured:

```
n_docs=True             ValueError     concurrency=True   ValueError
batch_size=True         ValueError     llm_call_seconds=True   ACCEPTED
llm_call_seconds='0.02' TypeError (raw, outside the class's ValueError contract)
```

**Why `bool` matters more on a latency field.** The value flows into
`asyncio.sleep`, and `True` is one second. Measured: `asyncio.sleep(True)` slept
**1.002 s** against a `0.020 s` default — a 50× inflation of the thing the whole
benchmark measures. Magnitude comes from what the field feeds, not from the type
alone.

**A second harm worth always checking on a bool acceptance: the JSON egress.**
`to_dict` is documented as pinning the contract for "downstream JSON consumers
(notebook, CI parser, dashboard)", and it emitted:

```json
{"n_docs": 4, "llm_call_seconds": true, "concurrency": 32, "batch_size": 8}
```

A JSON **boolean** in a numeric field — rejected outright by a typed consumer,
silently propagated into arithmetic by a loose one.

**The sibling site had inherited the gap by design.** `make_batch_caller`'s
`batch_seconds` guard (from #62) says it "mirrors `llm_call_seconds`" — and it
did, including the missing `bool` check. `batch_seconds=True` made
`asyncio.sleep` wait a full second per batch, inflating `speedup_vs_serial` with
exactly the "plausible-but-wrong number" its own comment warns about. Fixing one
and not the other would have repeated how the gap arrived. A comment saying
"this mirrors X" is both a pointer to the next instance and a warning that X's
gaps were copied too.

**Scope discipline.** `int` and `0.0` stay accepted. A whole number of seconds
is a legitimate duration, the annotation is `float`, and `0.0` (no simulated
latency) is deliberately allowed by the existing `>= 0.0`. Tightening to "must
be a `float` instance" would have been a different, wrong change.

**On testing the 50× claim without asserting a host property.** The test asserts
the *ratio* `float(True) / 0.020 == 50`, which is a statement about `True == 1`
rather than about how fast this machine is, plus one cheap sleep to show the
ratio is not a bookkeeping identity.

**A negative result worth recording.** Before this, I swept all eight Python
repos for `os.environ.get` / `os.getenv` looking for the Python analogue of the
`??`-doesn't-default-an-empty-string class that produced four issues in the
TypeScript repos today. Every site uses `or`, which treats `""` as falsy
correctly. The Python half of the portfolio is clean on that class.

**Tests.** 29 new; 12 fail against a one-line narrowed revert. Suite 291 → 320
green, ruff clean.

## 2026-08-25 — #96 said it kept "one exception contract"; three seams disagreed (#98)

**What got done.** `#96` fixed a class at the two latency seams in `benchmark.py`,
and its docstring states the goal plainly: *"Non-numeric types raise `ValueError`
here rather than reaching `math.isfinite` and coming back as a raw `TypeError`, so
this class keeps one exception contract."* The three `timeout` seams — `process`,
`stream`, `dispatch_tool_calls`, which is the package's whole public API — were
never enumerated. `timeout="5"` raised a raw `TypeError: must be real number, not
str`, and `timeout=True` was accepted outright. There is now one
`_require_timeout_seconds` in `core`, imported by `tool_dispatch`.

**How it was found.** One grep for `isfinite` across the package: six hits, two
with the safe spelling and four without. The ratio was the finding before any
guard was read.

**The tightest piece of evidence.** `stream` validates three arguments.
`concurrency` and `queue_size` both check `isinstance` first; `timeout`, three
lines later, does not — under a comment reading "Integer + finite guards (#32) —
see `process` for harm rationale". The defect was the minority spelling, and the
majority was in the same function.

**The harm, not just the wrong exception type.** `asyncio.timeout(True)` arms a
one-second deadline. A 2.0 s task with `timeout=True` raised an `ExceptionGroup`
after 1.003 s — indistinguishable from a real timeout, which is how an operator
wiring `timeout` from a config table would experience it. That is `#96`'s own
measured `asyncio.sleep(True) → 1.002 s`, reached through the other parameter.

**A merge I decided against.** `benchmark._require_duration_seconds` is the same
shape but allows `0.0` on purpose ("no simulated latency"), where a timeout must
be strictly positive. Sharing one function with an `allow_zero` flag would make
both call sites read worse. Two rules with one shape.

**Open questions.** None. Probed `benchmark.py`'s two rate fields on the way past
— `docs_per_second` and `speedup_vs_serial` both return `None` on a zero
denominator, and the speedup guard covers both operands.

**Tests.** 49 new (`tests/test_timeout_type_domain.py`) — the full matrix across
all three seams, an accepted half so a reject-everything guard could not pass, and
`queue_size` as the already-correct control so the file demonstrates the
divergence rather than merely that a guard exists. Plus a lock that greps both
modules for a re-inlined check. Neutering only the `isinstance` line turns 13 of
49 red while every accepted row and the control stay green. Suite 320 → 369 green,
ruff clean.

## 2026-08-26 — a frozen dataclass with a mutable field (#100)

**What got done.** `RunResult.extra` was stored by reference on construction and
shallow-copied by `to_dict`. Both seams now deep-copy, with the ingress copy in
`__post_init__`.

**This repo had two thorough empty hunts earlier in the same run** — parameter
type-domain across the three public entry points (all five columns uniform) and
the JSON write seam (already `ensure_ascii`-safe and range-guarded). A third axis
paid. The 2026-08-25 rewrite of the two-empty-hunt rule held again: two empty
hunts mean those two *axes* are exhausted, not the repo.

**And the third axis was the prose-assertion lens applied as a grep.** I grepped
the package for *guarantee / always / never / exactly / cannot / is preserved /
by construction / identical* and read the hits. The second one was "`extra` is
shallow-copied **so callers cannot** accidentally mutate". A claim with its own
mechanism in it is the best kind, because you can check whether the mechanism
achieves the claim — and here "shallow" isolates depth 1 and nothing below it.
The word *shallow* was right there, next to the word *cannot*.

**`frozen=True` is a tell.** A frozen dataclass with a `dict` or `list` field
advertises an immutability it cannot deliver.

**The ingress side was worse and nobody had looked.** The docstring discussed only
the *returned* dict, so the constructor was never examined — mutating the source
dict after construction changed the frozen result, including *adding a new
top-level key*. A documented guarantee on one direction draws attention away from
the other.

**Putting the copy in `__post_init__` rather than at the call sites fixed
`attach_speedup` for free**, since its `extra=r.extra` lands in the same
constructor. When a field needs normalising, do it where the object is built.

**The pre-existing test was named after the mechanism** —
`test_run_result_to_dict_shallow_copies_extra` — and the mechanism was the bug.
It mutates at depth 1, the one depth that worked, so it passed throughout. A test
named after *how* instead of *what* keeps passing when the how is wrong. Renamed,
and kept as the depth-1 regression it always was.

**What made it `priority:high`:** the chain ends at `docs/benchmarks.json`.
Mutating a nested value in the dict `to_dict()` handed back changed the
`batch_size` written to that file from 8 to 1 — and that file is exactly what
handoff §10's "do not invent benchmark numbers" is about. Trace an aliasing bug
to the artifact it can change before deciding it is cosmetic.

**Tests.** 19 new. Neutering the ingress deep-copy turns 6 red; reverting the
egress one to `dict(self.extra)` turns 4 — exactly the depth-2, shared-state and
artifact rows. Suite 369 → 388 green, ruff clean, `docs/benchmarks.json`
byte-identical.


## 2026-08-27 - #102: "its one mutable field"

`#100`, which I merged this morning, fixed `RunResult.extra` - a frozen dataclass
whose one mutable field aliased the caller's dict. Its PR said `extra` was "its
one mutable field", which is true of `RunResult` and reads like a statement about
the package. A twenty-line script that lists every frozen dataclass with a
`dict`/`list` field found two. One was fixed.

`ToolCall.arguments` had the identical ingress defect - mutate the source after
construction and a new top-level key appears on a frozen object - and a worse
egress one, because `_run_with_telemetry` handed the live dict to a
caller-supplied tool function. A tool that writes to its arguments is entirely
ordinary. Six calls sharing one dict, with a tool doing `args["n"] += 1`,
returned `[1,2,3,4,5,6]` at concurrency 1, `[2,2,4,4,6,6]` at 2 and `[6,6,6,6,6,6]`
at 6. `concurrency` is documented as an upper bound on in-flight calls: a
throughput knob that was deciding the answers, in a library whose subject is
running things concurrently without changing what they mean. Worth asking of any
performance dial whether it can change a result.

The quieter harm is the one I would have missed without separate-dict cases:
`ToolCall` is the record of a request, and after dispatch it no longer described
the request. `ToolResult` carries `elapsed_ms` and `error_repr` so a run can be
reconstructed afterwards; a telemetry pair with one mutable half is not a record.

Three times this run a prior fix's own wording pointed at the site it missed -
`#146`'s "the shape the bridge now uses", `#150`'s "which this catches", and now
`#100`'s "its one mutable field". A scoped, true statement about one object reads
as a survey, and nobody re-checks a survey. Worth grepping my own PRs for "its
one" and "the only".

Two things about how the tests are written. The concurrency assertion compares
results *across* levels rather than to a hardcoded list, because the property is
that the knob stops mattering - a fixed expectation would pass just as well if
the knob started mattering differently - and a separate test pins the right
answer so "consistently wrong" cannot slip through. And the structural walk
asserts it found at least two classes, because a walk over a discovered
population that finds nothing passes vacuously. That is the second time today I
needed that arm.

I also said in the plan I would measure the deepcopy cost rather than assert it
was negligible. It is 2.6 microseconds, which is 26% of a no-op dispatch and
under 0.3% of one that awaits a single millisecond. Both numbers went in the PR,
including the unflattering one.

## 2026-09-02 — #104: both bench scripts reproduced their own guards' stated failure

`io_utils._cap_base_for_temp` shortens a destination's basename before it goes
into the temp filename `.<base>.<random>.tmp`. Its comment says "Budget is in
BYTES (NAME_MAX is a byte limit)", and that is true. The code under it counted
`base.encode("utf-8")` with the strict error handler, which is a *different*
set of bytes from the ones NAME_MAX limits.

The two counts agree for every name that is valid UTF-8 and disagree for the
rest by raising. POSIX path bytes — and `sys.argv` — decode through
`surrogateescape`, so a byte that isn't valid UTF-8 arrives as a lone surrogate
in U+DC80–U+DCFF, and strict encoding refuses it. `--out $'bench\xff.md'` was
enough: the cap raised `UnicodeEncodeError` before it ever got as far as
measuring anything.

**The guard already wrote the sentence.** `bench_1000_doc.py` wraps its write
and explains what the arm is for: "Without this guard it escaped `amain` as a
raw traceback at exit 1 — the 'success' range — *after* the benchmark already
ran." `UnicodeEncodeError` is a `ValueError`, not an `OSError`, so an
unencodable `--out` walks past the arm and reproduces that sentence word for
word. Measured: rc 1 with a traceback, after the full benchmark.

And I checked *both* scripts, not just the one I found first.
`bench_backpressure.py` carries the mirrored comment on `--out-md` /
`--out-json` and the mirrored gap — measured, also rc 1. A guard is per-script,
and a shared helper feeds a population of them; enumerate the callers rather
than fixing the first one. `benchmark.dump_benchmark_json` is library-public and
calls `atomic_write_text` bare, so an embedding caller written against the
`OSError` a plain `Path.write_text` of that target raises was exposed too.

The fix is one line: measure with `os.fsencode`, the filesystem encoding plus
its own error handler, which is exactly what the kernel receives.

**On testing.** Both CLI assertions run in real subprocesses, and that is
load-bearing twice: it exercises the actual argv road (`subprocess` fsencodes
the argument and the child decodes it back with `surrogateescape`, which is what
a shell `$'bench\xff.md'` does), and it gets the real `sys.stderr` with its
`backslashreplace` handler rather than the strict-encoding buffer a capture
fixture substitutes — which in the sibling `prompt-regression-suite` work
manufactured a very convincing second "bug" that does not exist.

The host must not decide the verdict either: ext4 accepts any non-NUL byte in a
filename so on CI the write succeeds, while APFS returns `EILSEQ`. What is
asserted is "no traceback, and if nothing was written the code is 2". The
pure-function half is a variant table over short/long crossed with ASCII,
multibyte, surrogate-bearing and mixed, asserting the capped name is a
character-boundary prefix, within budget, and **maximal** — that last one
because a cap returning `""` for everything satisfies the first two.

Reverting the single measurement line turns 10 of the 16 new assertions red and
leaves the 6 encodable-name controls green.

**Why this work, this session:** found by grepping the portfolio for
`_MAX_TEMP_BASE_BYTES` after hitting the same defect in `llm-eval-harness#226`.
This repo's only other open issue is a JT-gated decision-revisit (#90), so this
class was the actionable work here.

**Open questions / blockers:** none. Note for future sessions: this repo's
`.venv` has no `mypy` installed, so `ruff check` and `ruff format --check` are
the local gates.

**Next session:** one copy of the helper is left in the portfolio —
`mcp-server-cookbook`'s `filesystem-sandbox-py`.

## 2026-09-03 — #106: "this package's only other" was counting two of three

`ToolCall`'s docstring, added by #102, said `arguments` was the same shape #100
fixed on `RunResult.extra`, "which is this package's only other frozen
dataclass with a mutable field". `ToolResult` is a frozen dataclass with a
mutable field, declared three lines below that sentence.

An AST sweep finds exactly three: `RunResult.extra` (copies, #100),
`ToolCall.arguments` (copies, #102), `ToolResult.value` (does not). The claim
counted two of three, and the missing one was in the same file.

Measured, and it is not theoretical. A tool that returns state it retains — an
accumulator, a cache entry — makes the frozen `ToolResult` gain a **new
top-level key after construction**, which is verbatim the sentence #102 wrote
about its own sibling. The constructor aliases a caller's object. And three
results from three calls to one tool are the *same object*, so mutating any one
record's `value` mutates the others.

**I did not ship the obvious fix, and I think that is right.** `deepcopy`
matches the two siblings, but the siblings' field is `dict[str, Any]` from a
model — small and always copyable. `ToolResult.value` is `Any` and holds
whatever the tool returned. A blanket copy can *fail* on a connection or a file
handle, turning a successful call into a crash at the record boundary; and it
costs a full copy per result on the hot path of a benchmark harness, in the
repo whose spine is performance. The sibling field's *type* is what decides
whether the sibling's fix transfers, and here it does not transfer cleanly.
Three options with their costs are written up in the issue for JT.

What ships is the guard that would have caught it. Every frozen dataclass in
the package with a mutable field must be classified: it deep-copies, or it is
on an explicit documented-alias list naming the issue that owns the question.
The population is discovered by AST rather than hand-listed, because
hand-listing is the defect. `Any` is in the annotation set on purpose —
dropping it is exactly what hid `ToolResult`, and the variant that drops it
turns three tests red.

`ToolResult`'s behaviour is characterized, not approved, with the two fixed
siblings beside it as controls so the assertion reads as an asymmetry rather
than as normal. The most useful test is the one for the fix I *didn't* ship:
`test_a_non_deepcopyable_return_survives_today` goes red the moment someone
lands a blanket copy, so the tradeoff is enforced rather than merely written
down.

One process note: `ruff format` collapsed a multi-line call I had just written,
and my follow-up string replacement — which targeted the multi-line form —
matched nothing and reported success. After a format run, re-read the line
being patched or assert the replacement actually happened.

**Next session:** #90 and #106 are both open decision-revisits for JT.

---

## 2026-09-10 — the performance repo's headline claim was inverted (#108)

**Focus:** `docs/benchmarks.md`, `scripts/bench_1000_doc.py`, and the
60-second demo's narration.

**Why the docs.** This repo's code axes have been swept to an empty result four
times, and both open issues are genuinely JT-gated — #106 asks JT to choose
between three API options for `ToolResult.value` and its unambiguous half
already shipped in #107; #90 is a "unify or document?" on exception types. So
the only unswept surface was the published artifacts. That turned out to be
where the problem was.

**What got done.** The README has a paragraph literally titled "Honest framing
on the numbers", and it gets the physics right: a pure `await
asyncio.sleep(0.02)` has zero per-request CPU, socket, TLS and JSON cost, which
is exactly why it fans out perfectly, so the synthetic 30× is the *theoretical
upper bound* and real-API speedups land below it in the 5–20× spec range.
`README.md:41` says the same thing a second time.

`docs/benchmarks.md` said the opposite: the ratios "will widen because real API
I/O has more headroom for fan-out than the synthetic 20 ms sleep does". Real
having *more* headroom than a pure sleep is backwards, and it puts real-API
numbers above 30× — outside the range the README quotes as the answer. The same
sentence is narrated in the 60-second demo, which is one of the six items in the
portfolio quality bar, so a viewer was being told real numbers would beat what
they had just watched. Nothing in `tests/` mentioned either.

**The numbers were never the problem, and that is now a test rather than a
claim.** Re-derived from the workload the artifact declares: serial's floor is
40.0s against 43.311s measured, async's 1.25s against 1.427s, batched's 0.156s
against 0.172s. Each sits just above its theoretical floor and the JSON agrees
with the markdown to the digit.

**Two process choices worth keeping.** The locks assert the claim's *direction*,
never a phrasing — a substring match on one wording would go red on any rewrite
and would not have caught this, because the inverted sentence was perfectly
well-formed prose. And they assert the *positive* as well: the neighbour that
simply deletes the paragraph satisfies a "does not contain the wrong claim" test
completely, and leaves a reader swapping in a real client told nothing at all.
That neighbour is one red on the positive arm alone.

The generator is checked as well as its output, because regenerating is an
ordinary operator action here and a corrected artifact with an uncorrected
generator is one command from regressing. Reverting the doc alone leaves the
generator arm green, which is what proves those are two locks rather than one
wearing two hats.

**And the fix exposed a second defect, filed as #109 rather than fixed here.**
Regenerating the doc had to preserve the measured figures, so I rendered from
the committed JSON through the pure `render_markdown` instead of re-running.
That rewrote the host line from `CPython 3.14.0 ... 2026-05-15` to
`CPython 3.14.7 ... 2026-09-10` — `render_markdown` stamps the process doing the
*rendering*, not the run that *measured*, and `benchmarks.json` carries no
provenance for it to read instead. So a prose-only edit silently re-attributed a
four-month-old measurement to my interpreter. I restored the line by hand, pinned
that the doc names a host and a date, and wrote up the two coherent fixes for JT
— persisting provenance into the JSON, or refusing to render without it.

**Open questions / blockers:** #109 is a new JT decision about the shape of a
committed artifact that external parsers read. #106 and #90 remain JT-gated and
untouched.

## 2026-09-11 — the OOM-safety invariant was claimed over every `n` and shown at one (#111)

**What got done.** `stream`'s headline safety property is that peak in-memory items are
O(`queue_size`), not O(producer_rate × time). That claim was stated as quantified over
`n` in three places and demonstrated at a single point in all of them.

`docs/backpressure.md` said the bound holds "in every row above regardless of `n`", and
every row had `n=5000`. It could not have been otherwise: the benchmark had no `n` axis
at all — `--n` is a scalar, and the only row multiplier was `--compare`, whose own
comment says it adds "a **same-n** / 4x-queue cell". The generator knew `n` was fixed
and the generated document claimed independence from it. The unit test said "No matter
how many items flow through" and ran one `n` at one `queue_size`, which a bound
accidentally hardcoded to 8 passes exactly as written.

The third surface was live drift. The README publishes its own table and links to
`docs/backpressure.md` as the "full report", and the table was from a different run —
3.051 seconds against 3.371, 2707 pauses against 2523. `max_queue_depth` agreed in
both, which is the useful part: when two runs of one command disagree, the columns that
*match* are the host-independent ones, and those are the columns worth locking.

So the claim now lives where it can be proved without a particular machine: a
parametrised table across `n < queue_size`, `n == queue_size` and `n >> queue_size` at
four queue sizes, with a companion test that runs the two wrong bounds over the same
rows and fails if neither is violated. The trivially-satisfied row is included and
labelled as proving nothing on its own, so nine rows are not misread as nine
independent pieces of evidence. The benchmark gained a `--compare-n` axis, and the
renderer now computes its claim sentence from the rows it actually has — run it without
the flag and it says so, instead of repeating the over-claim.

**My first version did not survive its own falsification.** Reverting the invariant test
to its original single point while leaving the case table in place turned *nothing* red:
the companion test iterates the table directly, so it kept passing while the evidence
quietly shrank from nine rows to one. A case table with no assertion that it is wired
into the test it was written for is one the next edit can orphan — the same lesson the
call-site arm in `mcp-server-cookbook#172` taught me earlier in this same session. That
neighbour is red now.

**The pinning is split on purpose, and the split is asserted.** `n`, `queue_size` and
`max_queue_depth` describe the algorithm and are pinned across all three surfaces. The
timing columns describe a machine; they are pinned for the `.md`-against-`.json` pair,
which comes from one run and so is deterministic, and deliberately not against the
README. Locking a wall-clock number across runs is an assertion about this laptop, and
that is how a lock becomes flaky and then gets deleted.

**Why this was prioritized.** All three of this repo's open issues are decision-revisits
waiting on JT, so the work came from hunting, and "does the artifact demonstrate the
claim it is cited for" is the method that has paid in four repos tonight.

**Open questions / blockers:** none for #111. Regenerating the artifact re-stamps the
rendering host and date, which is exactly #109's point — left alone deliberately.

## 2026-09-22 — Issue #113: the lock that parses instead of matching
**Duration:** see the issue's plan/close comment timestamps · **Branch:** `session/2026-09-22-0751-issue-113`

The 1000-doc benchmark got half of #111's pair — the rendering locks — and not
the provenance one, which left the algorithm axis (`n_docs`, `concurrency`,
`batch_size`, `llm_call_seconds`) pinned nowhere. The README could have
documented `--n 200` while the committed JSON came from `--n 1000` and every
existing lock would have stayed green, because they all compare renderings of
whatever JSON is committed.

The design decision that made this worth more than a string comparison: the
lock **parses**. Each documented command is resolved through the script's own
parser and flag-to-workload mapping, which meant factoring `build_arg_parser()`
out of `main` and `workload_from_args()` out of `amain` — the whole production
change. It matters because no documented spelling passes `--latency` at all, so
the committed `llm_call_seconds: 0.02` arrives from an argparse *default*. A
string-matching lock is structurally blind to that: moving the default to 0.050
reddens six arms here and would not move a single documented command by a byte.
Ask of any doc-command lock which inputs reach the artifact without appearing
in the command.

The issue named three documented spellings; there are four.
`test_bench_table_snapshot.py` states the command twice — in its module
docstring and again in the `REGEN_HINT` constant that failures actually print.
Treating "the regen hint" as one surface would have reproduced the drift the
lock exists to catch, one string over. So the surfaces are discovered by
scanning and the count is asserted, which took folding two different
continuations: shell backslash-continuation, and Python adjacent-string-literal
concatenation. The second one then joined *all five* of `REGEN_HINT`'s literals,
so the command ran on into "Then update the README table cells…" and argparse
rejected the prose — fixed by also cutting at a literal two-character `\n`
escape. A regex over source text has to model the source language's own joining
rules.

Two honest notes. First, I tried to write a dropped-flag perturbation and it
passed against correct code: every documented flag passes exactly the parser's
own default, so a bare invocation resolves to the same workload as the fully
flagged one, and dropping a flag is a no-op today. Rather than quietly swapping
in a perturbation that worked, I gave that bound its own arm — if the documented
values ever stop being redundant with the defaults, it reddens and the
perturbation set should grow. Second, the gap is *latent*: the README is honest
today, as the issue measured, so grafting the two helpers onto the pre-change
script leaves all thirteen arms green. That is the correct result and saying so
beats manufacturing a red. The falsification is against the corpus — a real
`--n 200` edit to the README reddens exactly one arm.

I also nearly shipped a test that read its own source and asserted `"amain" not
in source`, which failed because the word appears in its own explanatory
comment. That is the "a lock that scans the repo scans itself" trap in
miniature; deleted, and the intent lives in the module docstring where it
belongs.

Suite 460 → 473. No artifact regenerated, no published number moved, no
decision recorded — this applies #111's established algorithm-vs-machine split
rather than making a new call.

**Open questions:** none.

## 2026-09-30 — Issue #115: the queue bound is not a memory bound
**Duration:** ~8 min · **Branch:** session/2026-09-30-0753-issue-115

- Four surfaces (README, the generated `docs/backpressure.md`, the bench docstring, architecture.md) described #111's true queue-depth bound as "peak in-memory items are O(queue_size)" and "safe to point at an unbounded source". `stream` returns every result in one list, so results are O(n), and the committed table's own heap column grew 9.5× as `n` grew 10×. All surfaces now say what is bounded and what isn't; the report was re-rendered from the committed JSON, with no re-measurement.
- New arms count live objects: peak live input is exactly 11 at every `n` (8 queued + 2 in flight + 1), and live results equal `n`.

**Why this work, this session:** pyasync was the stalest repo (7 days), and this was found by reading the numbers beside the claim.

**Open questions / blockers:** #116 (decision-revisit, JT) — whether to add a result sink or an async-iterator form so a truly unbounded source is safe.

**Next session:** nothing non-gated remains in pyasync (#90, #106, #109, #116 are all decision-revisits).

## 2026-09-30 — Issue #118: each bench run's raw JSON is its own
**Duration:** ~2 min · **Branch:** session/2026-09-30-0809-issue-118

- `--out run.a` and `--out run.b` both wrote `run.json`, so the second run overwrote the first run's raw results (and `--out docs/benchmarks.draft` would write over the committed `docs/benchmarks.json`). The JSON path now replaces only a `.md` suffix and appends otherwise; the documented names are unchanged.

**Why this work, this session:** the sibling of llm-cost-optimizer#231, found by the same method.

**Open questions / blockers:** merge #117 first; this branch only conflicts on MEMORY.

**Next session:** none.

## 2026-09-30 — Issue #120: the README benchmark command writes outside docs/
**Duration:** ~0 min · **Branch:** session/2026-09-30-0925-issue-120

- The "1000-doc benchmark (#4)" command had no `--out`, so running it overwrote the committed `docs/benchmarks.*` and turned the snapshot tests red. It now writes to `/tmp/bench.md` like the Demo copy, and a lock covers every README invocation.

**Why this work, this session:** found by the fresh-clone Quickstart audit.

**Open questions / blockers:** #117 and #119 are open here too (MEMORY conflicts only).

**Next session:** none.

## 2026-10-01 — Issue #122: the rendered Reproduce block reproduces the report, outside docs/
**Duration:** ~3 min · **Branch:** session/2026-10-01-0845-issue-122

- The "## Reproduce" block that `render_markdown` writes into every report dropped `--latency` and `--out`. Following it measured a different workload, and with the default `--out` it overwrote the committed artifacts. That's #120's harm, on the one spelling #121 missed. It now includes both flags. The committed `docs/benchmarks.md` carries the new block, and the provenance lock counts it as a fifth surface.
- `bench_backpressure --compare` help no longer promises a heap bound that #115 measured doesn't exist. 7 new tests; five revert probes all red.

**Why this work, this session:** found by this run's hunt.

**Open questions / blockers:** none.

**Next session:** none queued.

## 2026-10-01 — Issue #124: atomic writes keep normal file permissions
**Duration:** ~7 min · **Branch:** session/2026-10-01-0848-issue-124

- `atomic_write_text` created its temp file with `NamedTemporaryFile`, which is always 0600, and the rename carried that mode onto the target. Every report and benchmark JSON was owner-only, and rewriting an existing 0644 file made it 0600. The temp file is now opened 0o666 so the umask applies, and an existing file's mode is copied over before the rename. The temp-name cap, surrogate-path handling, fsync and cleanup are unchanged.
- 16 new tests (umask 022/077/027 for new files; 0644/0600/0640 overwrites under two umasks; `dump_benchmark_json`; temp-name shape; collision retry). The revert probe on main's helper gives 12 failed + 2 errors.

**Why this work, this session:** part of the portfolio-wide sweep (portfolio-ops#81).

**Open questions / blockers:** #123 is also open here (MEMORY conflict only).

**Next session:** none.

## 2026-10-02 — a bare string is refused where documents are expected (#126)

`run_pipeline(SerialPipeline(llm, llm), "summarize this doc")` reported 18
documents and made 36 LLM calls. `process("abc", fn)` fanned `fn` out over the
letters, and `process(b"ab", fn)` over integers. `process`, each pipeline's
`run`, and `run_pipeline` now refuse a bare string before any call. Each names
its own parameter and gives the working spelling. `run_pipeline` checks too:
it computes `n_docs` itself and accepts any pipeline object, so a third-party
pipeline that doesn't check would otherwise still have published a character
count. One test-writing trap: `make_batch_caller` never calls the fake LLM it
wraps, so "zero calls" through it is always true. The tests use a counting
batch caller instead. 28 new tests; each guard, reverted on its own, turns at
least one red.

## 2026-10-02 — the bench script's `--help` no longer tells you to overwrite the committed snapshot (#128)

#120 fixed the README's copy of the 1000-doc bench command, which left out
`--out` and so overwrote the committed `docs/benchmarks.*`, and added a test
that reads the README. The script's own docstring had the same commands, and
it doubles as `--help`. The docstring examples now write to `/tmp`. The one
deliberate "regenerate the snapshot" command is labelled as such. The test now
reads both the README and the docstring. Filed separately as #129: under
non-default arguments, two sentences of the rendered report contradict its own
numbers.

## 2026-10-02 — the bench report agrees with its own numbers under non-default arguments (#129)

Two sentences in the 1000-doc bench report were written for the default
settings. With `--latency 0.0004`, the workload line said "0 ms simulated per
call" directly above `sleep(0.0004)`. With `--concurrency 2`, the report said
real APIs land in a 5–20× range, right under a table whose own ceiling was
about 2×. The latency now prints as given. The real-API sentence is kept
word for word when the measured ceiling is at least 20×; otherwise it says
real speedups land below the measured ceiling. The committed report's ceiling
is 251×, so the committed file doesn't change. 8 new tests.

## 2026-10-02 — bench_backpressure's docstring no longer tells you to overwrite the committed artifact (#132)

The same problem fixed today for the 1000-doc bench, in the second bench
script. Its docstring's command left out the output flags, which default to
the committed files, and also left out the comparison flags that the committed
three-row table was produced with. Running it as written replaced the table
with a single row. The docstring now shows a `/tmp` example and the exact
regeneration command from the README, labelled as such. A test keeps the two
in step. 3 new tests.

## 2026-10-05 — the benchmark report names what a run changed (#135)

When a run's measured speedup is below the 5-20× range the README quotes, the
report explains why. It used to say the range assumes "the default
`--concurrency 32` workload", even for a run that used concurrency 32 and
changed only the document count. The report now names the whole default
workload and the flags this run changed, e.g. "this run used `--n 10`". The
defaults are defined once and shared by the command-line parser and the
sentence.

## 2026-10-05 — the backpressure report only counts runs where the bound applied (#134)

The backpressure report called its rows evidence that the queue bound holds at
any workload size. But a small comparison run can be smaller than the queue,
so the queue never fills and the bound never applies. The report now counts
only runs that actually filled the queue, and names the ones that didn't. It
also stopped telling readers to re-run with `--compare-n` when they already
had; it now says what workload size makes the comparison meaningful. The
committed report reads the same, since all of its runs filled the queue.

## 2026-10-05 — the README warns that the backpressure command rewrites the snapshot (#138)

The README's backpressure benchmark command, run as written, overwrote the
committed results files without saying so. The 1000-document commands had
been fixed for the same thing earlier. The README now labels that command as
the one that regenerates the snapshot, and shows how to write to `/tmp`
instead. A test checks that every benchmark command in the README either
writes outside `docs/` or says that it rewrites it.

## 2026-10-06 — the bench's real-API sentence reads the right row (#140)

The benchmark report says real-API speedups will land in the 5-20x range only
when this run's own measured speedup clears that range; otherwise it says they
will land below it. It took that measurement from the largest row, which is
almost always the batched one, which the same paragraph calls the exception.
With low concurrency, the async speedup was 2x and the report still promised
5-20x. It now reads the async row.

## 2026-10-06 — the demo runs one Python and states no stale numbers (#142)

The demo's first stage ran whatever `pytest` the shell found first, which here
was a different Python from the one the second stage used; with no `pytest` on
the path it failed outright. It now runs the same interpreter as the second
stage. Its closing narration also said "30x is the upper bound" right under a
table row showing 190x. The narration now refers to the measured async number
above it instead of quoting a fixed one.

## 2026-10-06 — the backpressure report admits when the bound was never reached (#144)

When no row of the backpressure benchmark filled its queue, the report still
described "the rows that filled the queue" as sharing one size, listed two
sizes, and then said a few lines later that neither row filled the queue. It
also presented "a fast producer cannot pile items up" as something the table
showed. In that case the report now says plainly that no row reached the
bound and what to run so that one does.

## 2026-10-06 — a failed batch starts no extra LLM call (#146)

When one item in `process` or `dispatch_tool_calls` failed, the slot it freed
woke the next waiting item before the batch's cancellation arrived, so one
more LLM or tool call started after the batch had already failed. The first
failure now sets a flag before giving up its slot, and anything that gets a
slot afterwards stops without calling. Runs that collect exceptions still
process every item.

## 2026-10-07 — the backpressure report stops contradicting itself (#149)

With `--compare`, the benchmark adds a second row with the same item count and
a bigger queue. The report grouped rows by item count alone, so it said the
rows at 20 items both filled the queue and never filled it, and it quoted the
wrong queue size in its advice. Rows are now named by item count and queue
size together. Also filed #148 for JT: a tool written as a plain (non-async)
function runs and then gets reported as failed, and the right fix is a
contract choice.
## 2026-10-07 — the fake LLM's latency is checked (#151)

The benchmark's fake LLM accepted any latency value. `True` made every call
sleep a full second, and a negative value made the batched pipeline report an
impossible 263,000 documents per second. It now applies the same check as the
other timing settings, and so does the batch caller for any LLM object.
## 2026-10-07 — absurdly large durations get the documented error (#153)

Passing an integer too big to be a floating-point number as a timeout or
latency raised an unexpected OverflowError instead of the ValueError the code
promises. Both validators now report it like any other invalid duration.
## 2026-10-07 — a nested tool timeout is reported as the tool's, not the caller's (#155)

If a tool itself ran a second batch of tool calls and that inner batch timed
out, the outer dispatcher reported the inner timeout as its own, with the wrong
deadline and item number. The dispatcher now passes through only timeouts it
raised itself; anything a tool raised is wrapped, as its documentation says.

## 2026-10-08 — writing a report to a symlink updates the linked file (#157)

The atomic file writer used by both benchmark scripts renamed its temporary
file onto the output path. When that path was a symlink, the rename replaced
the link with a plain file, and the file the link pointed to kept its old
contents, even though the script said it had written the report. A plain
`Path.write_text` writes through the link. The writer now follows the link
first and atomically replaces the file it points to.

## 2026-10-08 — the README's metrics example runs (#159)

An earlier fix (#115) changed the README's example producer so it takes a
message count, and updated the example right below it. The StreamMetrics
example further down still called it with no count, so pasting the README's
examples failed with a TypeError. It now passes `10_000` like the first
example. A new test checks that each README call to a function the README
defines matches that function's arguments.

## 2026-10-08 — a row that never made the producer wait is not evidence (#161)

The backpressure report treats a row as proof that the queue limit held if the
queue reached its size. When a row has exactly as many items as the queue holds,
the queue reaches its size only because every item went in. The producer never
had to wait, and a queue with no limit would produce the same row. With
`--n 80 --compare-n`, the report still cited that row as evidence. Rows now
count only when they have more items than the queue holds, which is the rule
the report's own advice already gave. The sentences about rows that don't count
no longer claim their depth stayed below the queue size.

## 2026-10-08 — a cancellation raised by the work itself no longer vanishes (#163)

Python's TaskGroup quietly ignores a task that ends with a "cancelled" error.
If the user's function raised one itself (for example by waiting on something
that another part of the program cancelled) and nobody had cancelled the
pipeline, that item's failure disappeared. `process` returned blank results,
tool dispatch returned fewer results than calls, and `stream` with one worker
hung forever. All three now check whether the pipeline itself is being
cancelled. If it is not, the error is reported as that item's failure, under
the usual fail-fast or collect-errors rule. Real cancellations behave exactly as
before.

## 2026-10-09 — The benchmark's ceiling is the async pipeline's own number (#165)

The benchmark report says real-API speedups will land below the speedup it
just measured. It picked that number as the largest in the table, leaving out
only the batched row. The serial baseline is always exactly 1.00×, so whenever
the async pipeline measured below 1× it quoted 1.00×, a figure no parallel
pipeline produced. The serial row is now excluded as well.

## 2026-10-09 — The bench scripts check their output paths before running (#167)

Both benchmark scripts reported an unwritable output path cleanly, but only
after the whole benchmark had run (up to about 45 seconds). One of them also
replaced its markdown report before finding that it could not write the
matching JSON, which left a new report beside missing raw data. Both now check
every output path before starting, the same way the real write would.

One slip worth recording: my first test let the unfixed script overwrite the
repo's committed `docs/backpressure.md`, because one output flag was left at
its default. The suite caught it, and the file was restored. The tests now
always point both outputs at a temporary folder.

## 2026-10-12 — `stream()` no longer hangs when its source is cancelled (#169)

An earlier fix (#163) stopped `stream()` from hanging when an item's function
raised a cancellation error on its own. The same thing could happen in the
source that feeds the pipeline, and there it still made `stream()` wait
forever. That case now raises a clear pipeline error naming the producer. A
real cancellation from the caller still stops the pipeline as before.

## 2026-10-12 — `stream()` stops calling the model once the batch has failed (#171)

An earlier fix (#146) stopped `process()` and tool dispatch from starting new
calls after one item had already failed the batch. `stream()` was left out
because it looked fine with one worker. With several workers, it went on to
start extra calls (up to three more with four workers) that could only be
thrown away. Each extra call is a paid model request. It now stops the same way.

## 2026-10-13 — `stream()` also stops calling the model when the source fails (#173)

Yesterday's fix (#171) made `stream()` stop starting new calls once a worker's
call had failed the batch. The source feeding the pipeline can fail the batch
too, and that path did not set the same stop flag, so a worker finishing at
that moment still picked up one more queued item and made one more paid call
whose result was thrown away. This happened even with a single worker. The
source's failure now stops new calls the same way.

## 2026-10-13 — the backpressure metric's docs pointed at the wrong end (#176)

`StreamMetrics.producer_pauses` counts how often the producer had to wait for
room in the queue. Its documentation said a non-zero count meant the producer
was the slow side. It means the opposite: the queue only fills when the
workers can't keep up. The README's sentence was muddled in the same way,
although its advice (add workers) was right. Since the metric exists to tell
an operator which end is the bottleneck, getting the direction wrong sends
them to the wrong end. Both texts are corrected. A new test runs a slow
producer (0 pauses) and slow workers (24 pauses), then checks that each text
names the workers as the slow end.

## 2026-10-13 — `stream()` documents its timeout (#178)

`stream()` has accepted a per-item `timeout` since #5, and the README says so.
The function's own documentation never mentioned it, even though it covered
every other option and both sibling functions describe theirs. That left out
one difference: when a `stream()` item times out, the error's index counts
items in the order they were processed, not the order they came in. The
documentation now covers this. The existing documentation check, which only
looked at the other two functions, now checks all three. A new check also
fails if any of their options is undocumented.

## 2026-10-14 — the real-API swap covers two of the three benchmark rows (#181)

The benchmark docs said that swapping the fake LLM for a real client and
re-running gives real numbers for "the same table". The batched row is built
from a helper that only simulates a batch endpoint and never calls the client it
is given. After the swap that row kept reporting a synthetic sleep, compared
against a real serial baseline (37x in a small run). The helper's own description
also said it made per-item calls, which it never did. Every place that gives the
swap instruction now says it reaches the serial and async rows only, and that a
real batched row needs a real batch endpoint. No numbers changed.

## 2026-10-14 — the 1000-doc bench rejects an empty output path cleanly (#183)

Giving the 1000-doc benchmark an output path with no file name (an empty
string, such as an unset shell variable, or `.` or `/`) crashed with a Python
traceback and exit code 1. Every other bad output path gets a one-line
"could not write report" message and exit code 2. These three now get the same
message and code, before any benchmark work runs.

## 2026-10-14 — a large `concurrency` no longer costs `stream()` anything (#180)

`concurrency` is a ceiling on how many items `stream()` works on at once. It
started that many workers before reading a single item, though, so a high
ceiling cost time and memory even for a tiny input: two items with a ceiling
of a million took 25 seconds and 1.3 GiB, and an absurdly large ceiling never
finished. `process()` and tool dispatch never had this problem because they
make one task per item. `stream()` now starts a worker as each item arrives,
up to the ceiling, so it never runs more workers than it has items. With more
items than the ceiling it still runs the full number in parallel. The
fail-fast behaviour from #172/#174 is unchanged: no new worker is started
once the batch has failed.

## 2026-10-14 — the bench scripts no longer crash printing an unusual file name (#186)

An earlier fix (#104) let both benchmark scripts write their reports to a file
whose name contains a byte that isn't valid UTF-8. The scripts then print
"wrote <path>". Under most UTF-8 language settings (anything except the plain
"C" setting CI uses) Python refuses to print that character. The script then
crashed after the benchmark had run, leaving the markdown report written and
its JSON companion missing, which is the half-finished state #167 was meant to
prevent. The path is now printed with the odd byte shown as `\xff`, which can't
fail. The new tests force the strict printing mode so the result no longer
depends on the machine's language settings.

## 2026-10-15 — the backpressure bench refuses one file named for both reports (#188)

The backpressure benchmark takes two output paths, one for the markdown report
and one for the JSON. If both pointed at the same file (the same name, a
`./` spelling, or a symlink), the JSON overwrote the report and the script
still printed both "wrote" lines and exited 0. The 1000-doc benchmark has
guarded against this since #118. The backpressure script now stops before the
run with a one-line "could not write report: ... name the same file" message
and exit code 2.

## 2026-10-15 — a timeout error can now be copied and sent between processes (#190)

The error raised when an item exceeds its `timeout` could not be copied, and
could not be rebuilt after being sent to another process. Python rebuilds an
exception by calling its constructor with the stored message, but this error's
constructor only accepts its two named fields (the item index and the
timeout). That meant a `return_exceptions=True` result list containing one
timed-out item could not be deep-copied. Returned from a worker in a process
pool, the same list crashed the whole pool. The error now tells Python to
rebuild it from those two fields. Copying, pickling and process pools all work,
and the type, message, `.index` and `.timeout_s` are all preserved.

## 2026-10-15 — the architecture doc's timeout and atomic-write sections match the code (#192)

`docs/architecture.md` said the per-item `timeout` option "doesn't change tool
dispatch's surface". In fact tool dispatch has accepted the same `timeout`
since #26, and the README documents it. The doc's own opening line says every
primitive has one, so the doc contradicted itself. The atomic-write section
also described a `<dest>.tmp` temporary file, but the helper actually creates a
hidden `.<name>.<random>.tmp` file. Both sections are corrected, and two new
checks read the code to keep them correct: one finds every public function with
a `timeout` option, the other compares the documented temp name against a real
one.

## 2026-10-15 — `stream()` can be cancelled even when the work inside it ignores a cancel (#194)

Some functions catch a cancellation so they can clean up, and then return a
fallback value instead of passing the cancellation on. Some data sources
retry their fetch when they are cancelled. Passed to `process()`, such a
function did no harm: the batch still stopped. Passed to `stream()`, it
froze the call for good. Cancelling it again did nothing, and a timeout
wrapped around it never fired. `stream()` keeps a few workers looping
over a queue. After the function returned, its worker went back to wait
on the queue, but the side that would have filled it had already been
stopped. A data source that ignored a cancel caused the same freeze from
the other side. Both loops now check whether they've been asked to stop
before they wait again, so `stream()` stops the way `process()` does.

## 2026-10-16 — Streams no longer hang on Python 3.11/3.12 when a step uses its own TaskGroup (#196)

Yesterday's #194 fix decided a pipeline worker had been cancelled by checking
the worker task's cancellation count. On Python 3.11 and 3.12, the versions CI
tests, that count also goes up when a step runs its own TaskGroup and handles a
failure inside it, even though nothing is being cancelled. So `stream()` hung
and `process()` silently dropped items on exactly the interpreters CI uses.
Newer Pythons fixed the underlying CPython behaviour, which is why it didn't
show on the development machine. The pipeline now asks a question it can
answer reliably: has the caller been cancelled since the pipeline started, or
has the batch already failed? Tests run the scenario on 3.11, 3.12 and 3.14,
including one shape that raises the count on every version.

## 2026-10-16 — The benchmark report's sentence matches its own table (#198)

The report decided which sentence to print using the exact speedup, while the
table showed it rounded to two places. A 19.996× run therefore showed
"20.00×" in the table and then said real APIs would land below "the 20.00×
measured above". The sentence is now chosen from the rounded value the reader
sees.

## 2026-10-19 — A step's timeout is reported as a timeout again on Python 3.11/3.12 (#200)

Last week's #196 fix stopped the pipeline trusting a task's cancellation count,
which Python 3.11 and 3.12 leave raised after a step handles a failure inside
its own TaskGroup. Python's own `asyncio.timeout` still reads that count, though.
So when such a step then ran past its per-item deadline, the timeout came out
as a plain cancellation, and the pipeline reported it as "fn raised
CancelledError" instead of `PipelineTimeoutError`. Callers who catch timeouts
to retry missed them. The pipeline now checks whether the deadline actually
fired and the pipeline is not shutting down; if both hold, it reports a
timeout. Tests cover the TaskGroup case (which only breaks on 3.11/3.12) and a
version-independent case (which broke on 3.14 too).

## 2026-10-19 — The backpressure report's "no row filled" advice names the right queue size (#202)

When no row in the backpressure benchmark filled the queue and `--compare` was
on, the advice told the reader to run with an `--n` above the *4x comparison*
queue (32) rather than the base queue (8). That made the condition sound four
times harder to meet than it is. #149 had fixed exactly this in the
neighbouring sentence; this applies the same fix to the no-fill sentence. The
committed benchmark doc never reaches this branch, so it is unchanged.

## 2026-10-20 — A handled failure no longer leaves the caller looking cancelled (#204)

On Python 3.11 and 3.12, the task-group machinery inside `process`, `stream`
and `dispatch_tool_calls` left a "cancel requested" mark on the caller after
a failure the caller had caught. Two things then went wrong. The caller's own
timeout reported a cancellation instead of a timeout, and a real cancellation
that arrived during the shutdown was silently lost. Python 3.13 fixed this in
the standard library. The library now applies the same correction itself on
3.11 and 3.12, so all three versions behave alike. Tests run the same checks
on every version.

## 2026-10-20 — This morning's cancellation fix no longer cancels by mistake (#206)

The #204 fix re-delivered a cancellation whenever the caller looked "being
cancelled" after a handled failure. On Python 3.11 and 3.12, a caller that had
earlier handled a failure in a task group of its own already looked that way,
even though nobody had cancelled it. The library then cancelled it for real,
and the program stopped. The fix now only re-delivers a cancellation that
arrived while the library was working.

## 2026-10-20 — The backpressure report's single-`n` advice names the base queue size (#208)

When the filled rows in the backpressure benchmark all shared one `n` and the
4x `--compare` row had also filled, the advice told the reader to make
`n // 10` exceed both queue sizes ("[4, 16]"). That sounds like `--n` 170 is
needed when `--n` 50 already works. A `--compare-n` row always runs at the
base `--queue-size`. Both advice sentences now quote that one number, so this
third variant of the #149/#202 mistake is gone. The committed benchmark doc
does not reach this sentence, so it is unchanged.

## 2026-10-21 — A timeout that already did its job no longer cancels the caller later (#210)

The #204 fix re-delivered a swallowed cancellation the moment the library's
task group finished. On Python 3.11 and 3.12 that left a hidden "cancel at the
next pause" flag on the caller. If the cancellation actually came from the
caller's own timeout or task group, that owner cleaned it up on the way out,
but the flag survived. The caller was then cancelled anyway. The library now
waits one step before re-delivering, and checks again whether anyone is still
cancelling. A cancellation from outside still arrives as before. One known
difference with 3.13 remains and is now written in the code: a caller that is
already being cancelled and runs a pipeline as cleanup continues on 3.11/3.12.

## 2026-10-21 — Tool dispatch stops after a failure on the default setting too (#212)

The #146 "start nothing new after a failure" guard only ran when a
`concurrency` limit was set. On the default (no limit), every tool call starts
in the same moment. A tool that failed straight away, such as a `KeyError` on a
missing argument, still let all its siblings run, side effects included: 5 calls
ran 5 tools, where a limit of 5 ran one. Both paths now share the same guarded
code, so the default stops after the first failure like every other setting.
Collect-all mode (`return_exceptions=True`) still runs every tool. PR #213.

## 2026-10-22 — A cancel already waiting when a pipeline starts is a cancel again (#215)

The #196 fix decided "the caller cancelled us" by checking whether the caller's
cancel count went up after the pipeline started. A cancel that was already
waiting when the call began had raised the count beforehand. So `process` and
tool dispatch reported each interrupted item as "fn raised CancelledError, but
the pipeline was not cancelled", and the caller got an error instead of being
cancelled. This happened on every Python version. The usual way in is a retry
loop around a fail-fast call that gets cancelled mid-teardown. On 3.11/3.12 the
library's own delayed re-delivery of that cancel also leaves the count
unchanged. The check now also treats a cancel waiting at the start, or
re-delivered after it, as a cancellation. `stream` was already right. PR #217.

## 2026-10-23 — The README's timeout feature bullet now says when the batch survives (#221)

The feature list said a `timeout` raises `PipelineTimeoutError` per item
"without poisoning the rest of the batch". That only holds with
`return_exceptions=True`. By default `process` is fail-fast: one timeout cancels
the batch and the results that had already finished are thrown away. The
timeouts section and the architecture doc already said so. The bullet now names
fail-fast as the default and limits the claim to `return_exceptions=True`. A new
test checks every "doesn't poison" claim in the README and docs. Each claim must
name `return_exceptions=True` in its own paragraph or bullet. PR #223.

## 2026-10-23 — A cancel waiting when a pipeline starts is no longer lost on 3.11/3.12 (#219)

The #206 fix stopped the library's TaskGroup backport from re-delivering a
cancel count the caller brought in, because on 3.11/3.12 that count can be a
harmless leftover. But a count brought in can also be a real cancel: one
already waiting when the call began, or one the previous call's delayed
re-delivery lands just after the next call starts (a retry with no pause in
between). If an item then failed before its first await, the group swallowed
that cancel and nothing re-delivered it, so a cancelled caller ran to
completion. The backport now uses the same two signals #215 gave the pipeline's
cancel check, and counts one such cancel as its own. A leftover count on its own
is still left alone. 3.13+ already behaved this way. PR #224.

## 2026-10-23 — bench_1000_doc refuses a symlink that would merge its two reports (#220)

`bench_1000_doc` works out its JSON path from `--out`, and since #118 the two
names never clash. But the writer follows symlinks. So if `bench.json` was a
symlink to `bench.md`, the raw results replaced the markdown report, both
"wrote" lines still printed, and the run exited 0. The script now runs the same
same-file check `bench_backpressure` has used since #188. If the pair resolves
to one file, it exits 2 before the benchmark runs and writes nothing. That
script's comment claiming bench_1000_doc was already safe is corrected. PR #222.

## 2026-10-26 — The bare-string guard also refuses the stdlib's string and bytes wrappers (#225)

The #126 guard refused a bare `str`, `bytes` or `bytearray` passed where a
collection of documents is expected. But `collections.UserString`, a
`memoryview` of bytes and an `array('u', ...)` got through and were split into
one item per character or byte, exactly what #126 was meant to stop. One
`UserString` document became 18 documents and 36 LLM calls. The guard now
refuses all three, each with a hint for the working spelling. A numeric array,
or a memoryview over one, is still accepted because it really is a collection
of numbers. PR #227.

## 2026-10-26 — The batched pipeline refuses a batch that comes back the wrong length (#226)

`BatchedAsyncPipeline` assumed each batch caller returns one output per input,
in order, but never checked it. Real batch APIs can drop errored or expired
items. When a batch came back short, the pipeline quietly lost docs, and
`run_pipeline` still counted every doc, so docs/s looked better than it was.
The second caller also got the shortened list, so later docs were paired with
the wrong outputs. Each batch is now checked after each caller. A mismatch
raises `ValueError` naming which caller, which batch, and how many outputs were
expected versus returned, and the second caller is never sent a misaligned
batch. PR #228.

## 2026-10-26 — The batched pipeline refuses a batch caller that returns one string (#229)

The #226 check compared how many outputs a batch caller returned with how many
inputs it was sent, but a plain string has a length too. A caller that returned
`"ABAB"` for a batch of four passed the check, and the pipeline split it into
four one-letter outputs. A string of the wrong length was reported as "returned
3 outputs", counting letters. The check now first refuses a bare string or
bytes value (and the stdlib wrappers from #225), with the same message the
`docs` guard uses, naming the caller and the batch. Any real collection,
including a tuple, is still accepted. PR #230.

## 2026-10-27 — The batched pipeline reads a generator batch once and refuses a set (#231)

The #226 check called `len()` on each batch caller's output. A caller that
returned a generator or `map`, which worked before #226, then failed with a
bare `TypeError` that named neither the caller nor the batch. A caller that
returned a `set` passed the check, and its outputs came back in hash order,
so docs were paired with the wrong outputs. Sets and dicts (and dict key or
item views) are now refused with a named error, because outputs are matched
to inputs by position. Any other iterator is read once into a list, stopping
one item past the batch size so an endless generator fails instead of hanging.
That list is what the second caller receives. A caller that returns `None`
also gets a named error. PR #233.

## 2026-10-28 — Bench output names that differ only in case are refused on macOS (#234)

The benchmark scripts refuse to write the report and the raw JSON to the same
file. On a Mac, `Report.md` and `report.md` are the same file, but the check
only noticed when the file already existed. On a fresh folder, the JSON
silently replaced the report. The scripts now ask the filesystem directly
whether the two names are one file, so the run is refused before it starts.
The new tests run on a Mac and are skipped on the Linux CI machines, which
cannot show the problem. PR #235.

## 2026-10-28 — The benchmark runner accepts any list-like input (#236)

Passing the documents as a generator made the serial and async benchmarks run
every model call and only then fail while counting the documents. The batched
one failed straight away, so the three disagreed. The documents are now read
once, up front, so a generator is timed exactly like a list on all three
pipelines.

## 2026-10-29 — Redirecting one backpressure output no longer rewrites the other committed file (#238)

The backpressure demo writes a markdown report and a JSON file, and both
defaulted to the committed copies in `docs/`. If you sent only one of them
somewhere else, the other one still overwrote its committed file, so the
committed pair ended up coming from two different runs. Now, if you give only
one of the two, the other is written next to it. Giving neither still
regenerates the committed pair. A lone flag with no file name (empty or `.`)
is refused before the run starts. PR #241.

## 2026-10-29 — Memory-mapped files and ctypes text buffers count as one document (#239)

The check that stops one document being split into characters let a
memory-mapped file (`mmap`) through. One mapped document became one document
per byte: 18 documents and 36 model calls for "summarize this doc". A search
of the standard library turned up one more type that splits the same way:
ctypes text buffers (`create_string_buffer` and `create_unicode_buffer`).
Both are now refused, and the error message says how to pass the document
correctly. Buffers of numbers, such as `array('B')`, are still accepted as
lists of numbers. PR #242.

## 2026-10-29 — The batched pipeline accepts any list-like input when called directly (#240)

The previous fix made the benchmark runner read the documents into a list
first, but calling the batched pipeline's own `run` with a generator, a deque
or a dictionary's keys still crashed, because it sliced and counted the input
before reading it. The serial and async pipelines already accepted those. The
batched pipeline now reads the documents once, up front, so all three behave
the same. PR #243.

## 2026-10-30 — A lone output flag spelled `.MD` keeps the committed pair together (#244)

When only one benchmark output was named, the scripts put the other one next to
it by swapping the suffix. That swap only happened for a lowercase `.md` or
`.json`, so `docs/backpressure.MD` got a new `backpressure.MD.json`. On a Mac,
`backpressure.MD` is the same file as the committed `backpressure.md`, so the
report was rewritten and the committed JSON was left over from an older run.
Both scripts now share one helper that ignores the suffix's case, so `.MD`
writes next to the committed JSON and both files change together. PR #245.

## 2026-10-30 — A read-only benchmark output is no longer silently overwritten (#246)

Every output goes through a helper that writes a temporary file and renames it
over the target, so an interrupted write cannot leave a half-written file. A
rename only needs permission on the directory, though, so a report made
read-only with `chmod 444` was rewritten anyway, and the pre-flight check the
benchmark scripts run before a benchmark approved it too. A plain file write
refuses in that case, and the scripts already listed a read-only path as an
unwritable output that should exit 2. The helper and the pre-flight now both
check that an existing target is writable, so the scripts stop with exit 2
before running and the file is left as it was. New files and writable files
behave as before. PR #247.

## 2026-10-30 — `.MD` on Linux no longer rewrites the committed JSON (#248)

The previous fix (#245) made a lone `--out-md docs/backpressure.MD` write its
JSON to `backpressure.json`, because on a Mac `backpressure.MD` is the committed
report. On Linux and in CI, though, it is a new file, so that swap overwrote the
committed JSON from a different run, with exit 0. The scripts now ask the
filesystem whether the differently-cased name really is the committed file. They
swap the suffix only if it is, and otherwise write `backpressure.MD.json` beside
it and leave the committed pair alone. The tests check whichever filesystem they
run on, so CI now covers the Linux behaviour. PR #249.

## 2026-12-01 — `--out /dev/null` and a named pipe now work as outputs (#250)

Every output goes through a helper that writes a temporary file next to the
target and renames it into place. That is right for an ordinary file and wrong
for anything else. Writing to `/dev/null` failed, because the temporary file
cannot be created in `/dev`, so `bench_backpressure.py --out-md /dev/null`
exited 2. Writing to a named pipe appeared to succeed but replaced the pipe
with an ordinary file, so the program reading the pipe never received anything.
The helper now notices when an existing target is a device, a pipe or a socket
and writes to it directly, with no temporary file. The pre-flight check the
benchmark scripts run answers from the target's own write permission in that
case and never opens it, since opening a pipe nobody is reading would wait
forever. Ordinary files, new files, read-only files and directories behave as
before. Two cases still exit 2 and were left alone: `bench_1000_doc.py --out
/dev/null` (it wants to write `/dev/null.json` beside it) and
`bench_backpressure.py` with both outputs set to `/dev/null` (the same-file
guard refuses it). PR #251.

## 2026-12-04 — `--out-md /dev/stdout > file` now works, and a socket is refused before the run (#252)

Two outputs the previous fix (#250) left wrong. First, asking a benchmark
script to write its report to `/dev/stdout` failed whenever stdout was
redirected to a file: the helper looked at what `/dev/stdout` pointed to, saw
an ordinary file, and tried to create its temporary file inside `/dev/fd`,
which is impossible. `bench_backpressure.py --out-md /dev/stdout --out-json
r1.json > o1.txt` exited 2 and left `o1.txt` empty, while the same command
piped into `cat` worked. The helper now recognises a name for an open
descriptor (`/dev/stdout`, `/dev/stderr`, `/dev/fd/3`, the `/proc/.../fd/N`
names on Linux, or a symlink to one) from the path as typed and writes to a
duplicate of that descriptor. The report lands where the next `print` would
have, so lines already in a file opened with `>>` are kept and the lines the
script printed earlier come out before the report. The same command now exits
0 and `o1.txt` holds 1561 bytes.

Second, the pre-flight check accepted a Unix socket as an output, and the
write then failed after the whole benchmark had run. The check now makes the
same open the writer makes and reports the same error before anything runs.

Left alone: `bench_1000_doc.py --out /dev/stdout` still exits 2 before the run,
because that script also writes a JSON file beside `--out` and
`/dev/stdout.json` cannot be created; and naming `/dev/stdout` for both outputs
of `bench_backpressure.py` is refused by the existing same-file guard. Linux
was not available in the session, so the CI run on the pull request is the
Linux measurement. 50 new tests. PR #253.

## 2026-12-09 — A report sent to `/dev/stderr` under `2>&1` now follows the lines already printed (#254)

The previous fix (#252) made a report written to `/dev/stdout` come out after
the lines the script had printed, by flushing Python's output buffer before the
write. It decided whether to flush by comparing descriptor numbers, so it did
nothing when the report went to a different number that leads to the same
place. With `--out-md /dev/stderr > c.txt 2>&1`, or `--out-md /dev/fd/3 3>&1`,
`bench_backpressure.py` put the report's title on line 1 of the output and the
`n=20 ...` line, which it prints before writing the report, on line 18.

The helper now flushes both `sys.stdout` and `sys.stderr` before it writes to
any of the process's own descriptors, whatever the number. Flushing a stream
only sends its text to that stream's own destination, so when the report goes
somewhere else nothing changes for a reader. It also flushes the interpreter's
original streams, for a caller that printed and then replaced `sys.stdout`;
that case printed the written text first before the change, and was brought
over from the same fix in chunking-strategies-lab (#339). A stream that is
missing, closed or unable to flush is skipped and the write goes ahead. After
the change both commands above give the `n=20 ...` line on line 1 and the
report title on line 2.

The new test file has 49 cases, each running a real child process with stdout
on a file or a pipe. With the source change reverted 20 fail and 29 pass. The
29 are 9 controls where the report goes somewhere other than stdout, 2
`/dev/stdout` cases the previous fix already handled, and 18 cases checking
that an unflushable stream does not stop the write; those 18 all fail against
a version of the fix with its safety checks removed. Full suite: 1191 passed
and 3 skipped before, 1240 passed and 3 skipped after, on Python 3.12 and
3.11. Linux was not available in the session, so the CI run on the pull
request is the Linux measurement. An earlier session had drafted the
two-stream flush and most of the tests; this one finished it. PR #255.

## 2026-12-10 — A descriptor path with a number too large to be a descriptor is now refused instead of crashing (#256)

The file-writing helper recognises a name such as `/dev/fd/7` as "the handle
this program already has open as number 7" (#252). It converted the digits in
the name with Python's `int()` and passed the result to the operating system.
A handle number is a C `int`, so anything above 2147483647 made the system
call raise `OverflowError`, and Python refuses to convert more than 4300
digits at all and raises `ValueError`. The bench scripts only treat `OSError`
as a failed write. Measured before the change, on macOS with Python 3.12:
`bench_1000_doc.py --out /dev/fd/999999999999` and the same path given to
`bench_backpressure.py --out-md` or `--out-json` ended in a traceback with
exit status 1. So did a path with 4301 digits, 4301 zeros in front of the
number of a handle that really was open, and a 4301-digit process id in
`/proc/<pid>/fd/1`. The exception came from the check the scripts make before
the benchmark starts, so nothing had been run or printed yet.

The helper now reads the number from the digits itself. Leading zeros are
dropped, as before. If more than ten digits remain, or the value is above
2147483647, the name is treated as a handle that does not exist, and the
check and the writer both report "bad file descriptor" with the path in the
message, which is what they already reported for a small number that is not
open. The process id in a `/proc` path is compared with this program's own id
as text, so it is never converted either; an id that is not ours is left to
the operating system, which reports that the name does not exist or is too
long. Measured after the change, every one of the commands above prints one
"could not write report" line and exits with status 2.

The new test file has 180 cases covering the boundary on both sides
(2147483647 and 2147483648, ten, eleven and twelve digits, 4300 and 4301
digits, 100000 digits, leading zeros) for the handle number and for the
process id, through the library functions and through every output flag of
both scripts. With the source change reverted 125 fail and 55 pass. The 55 are
all controls for inputs the old code already handled: numbers in range, a
closed handle, the largest C `int`, short runs of leading zeros, and process
ids of 4300 digits or fewer. Full suite: 1240 passed and 3 skipped before,
1420 passed and 3 skipped after, on Python 3.11 and 3.12. Linux was not
available in the session, so the CI run on the pull request is the Linux
measurement. The fix follows the shape of rag-production-kit #451, with one
difference: a process id written with leading zeros still counts as this
program's own here, as it did before the change.

## 2026-12-22 — The batch length check now counts the batch before the caller can change it (#258)

The batched pipeline sends documents to a "batch caller" in groups and expects
one output back per document, in order. Since #226 it raises an error when a
caller returns too few or too many. That check compared the number of outputs
with the length of the list the caller had been given, and it read that length
after the caller returned. A caller is free to change the list it receives. If
it removed rejected documents from that list and answered for the rest, both
numbers shrank together and the check passed. Measured before the change, with
8 documents in batches of 4 on Python 3.11 and 3.12: a first-stage caller that
removed one blank document in place produced 7 outputs with no error, and
`run_pipeline` still reported 8 documents; a second-stage caller that called
`items.pop()` produced 6; a caller that appended an item and answered for all
five produced 10. The check was also wrong in the other direction: a caller
that returned the right four outputs and then appended to or cleared its list
was refused with a message about "5 items" or "0 items".

The pipeline now counts each batch before the first call and holds both
callers to that number. `run_pipeline` had the same habit with the whole
document list, so a pipeline that emptied the list it was handed was reported
as having processed 0 documents at 0.0 documents per second; it now counts the
documents before the run. Measured after the change, the three silent cases
raise the error naming batch 0 of 4 items, the two wrongly refused cases
return 8 outputs in document order, and the emptied-list case reports 8.

The callers are not given an extra copy of their batch. The list a caller
receives was already made by the pipeline for that call, so writing to it does
not touch the list the user passed in, and after this change the pipeline
reads nothing from it once the call has returned. Two tests pin that. One
thing is still not caught and is now written in the class's documentation: a
caller that reorders its list and answers in the new order returns the right
number of outputs, and the pipeline, which matches outputs to documents by
position, cannot tell.

There are 29 new tests in `tests/test_batch_caller_length.py`. With the source
change reverted 24 fail and 5 pass; the 5 are controls for behaviour that was
already correct or that this change leaves alone. Full suite: 1420 passed and
3 skipped before, 1449 passed and 3 skipped after, on Python 3.11 and 3.12.
Linux was not run in the session; the change has no platform-specific code.

## 2026-12-22 — A terminal that cannot show the report's characters no longer ends the benchmark half-written (#259)

Both benchmark scripts print to the terminal as they go, and some of what
they print is not plain ASCII: the report that `bench_1000_doc.py` echoes
contains `→`, `·`, `×` and `—`, its `--help` text contains `—`, and
`bench_backpressure.py` prints a `→` in the progress line for each cell. When
the terminal's encoding has no such character (ASCII or Latin-1, for example
with `PYTHONIOENCODING=ascii`), Python raises `UnicodeEncodeError` at the
print. Measured before the change on macOS with Python 3.11:
`bench_1000_doc.py` wrote the markdown report, failed while echoing it, and
ended in a traceback with exit status 1 and no JSON file beside the markdown.
`bench_backpressure.py` failed on its first progress line and wrote nothing.
`bench_1000_doc.py --help` failed too. An earlier fix (#186) had made the
"wrote <path>" line safe, but only that line and only for a UTF-8 terminal.

There are two changes. A new helper in `io_utils.py`,
`tolerate_unencodable`, switches the output stream to print a character it
cannot encode as an escape such as `→` instead of raising. Both scripts
call it on standard output before they parse their arguments. It does nothing
when the stream is already set to a mode that cannot raise, so an operator's
own choice is kept, and text the terminal can show is printed exactly as
before. Second, neither script prints anything between writing its two files
any more: the files are written first and the echo and the "wrote" lines
follow, in the same order as before. Measured after the change, every command
above exits with status 0 and both files written. The error lines the scripts
print needed no change, because Python always opens standard error in the
escaping mode.

The new test file has 33 cases. The script cases run a child process with the
encoding forced to ASCII or Latin-1 and check the raw bytes it printed. With
the source change reverted (and an empty stand-in for the new helper so the
test file still loads) 21 fail and 12 pass; the 12 are controls for inputs
that already worked. Full suite: 1420 passed and 3 skipped before, 1453
passed and 3 skipped after, on Python 3.11 and 3.12. Linux was not available
in the session, so the CI run on the pull request is the Linux measurement.
An output stream that fails for another reason, such as a closed pipe, is not
covered by this change.

## 2026-12-23 — With no standard error, the bench scripts no longer print their error lines to standard output (#262)

Some cron wrappers and daemons start a program with standard error closed
(`2>&-` in a shell). Python then sets `sys.stderr` to `None`, and a
`print(..., file=None)` writes to standard output instead. Every error line
the two bench scripts print, and the usage text argparse prints for a
mistyped flag, was therefore written to standard output, at the same exit
status. Measured before the change on macOS with Python 3.11 and 3.12:
`bench_backpressure.py --n 0` printed 52 bytes to standard output and
`--bogus` printed 306, where the same commands with standard error sent to
`/dev/null` print none. Eleven commands behaved this way.

The issue asked for one more measurement: whether an output file is opened on
descriptor 2 in that mode, as it was in three sibling repos. Here it is not.
Both scripts start the asyncio event loop before they open any file, and the
loop's internal selector takes descriptor 2; the report's temporary file is
descriptor 5. That had one visible effect: `bench_backpressure.py --out-md
/dev/stderr --out-json a.json` succeeds when standard error is `/dev/null`,
but with it closed the report was written to the selector, which failed, and
the run exited with status 2 and no JSON file.

The change adds `standing_in_for_a_missing_stderr` to `io_utils.py`, the same
helper already merged in llm-eval-harness and chunking-strategies-lab, and
applies it to `main` in both scripts. While `main` runs, a missing
`sys.stderr` is replaced by a stream that discards what it is given, and a
closed descriptor 2 is opened on the null device. Both are put back when
`main` ends, so a program that calls `main` itself keeps its own settings. A
standard error that exists is not touched. Measured after the change, all
eleven commands print nothing to standard output in either mode, and the
`/dev/stderr` command exits 0 with its JSON file in both.

The new test file has 32 cases. Each command runs in a child process whose
descriptor 2 is really closed and is compared with the same command run with
standard error on the null device. With the three source files reverted, 24
fail and 8 pass; the 8 are controls for commands that already behaved the
same. Full suite: 1485 tests collected before, 1514 passed and 3 skipped
after, on Python 3.11 and 3.12. Linux was not available in the session, so
the CI run on the pull request is the Linux measurement. The demo shell
script was not run as a whole with standard error closed, because its first
stage is the whole test suite.

## 2026-12-25 — `run_pipeline` reads the pipeline's name before the run, not after it (#265)

`run_pipeline` accepts any object as its pipeline. It read `pipeline.name`
only when it built the result, after the run had finished. A caller's own
pipeline class with a `run` method and no `name` attribute therefore ran the
whole workload first: with 50 documents and one `FakeLLM`, the error
`'TwoStage' object has no attribute 'name'` arrived after 50 LLM calls. With a
real client those are paid calls. This is the shape issues #236 and #258 fixed
for `len(docs)` in the same function.

The function now reads `pipeline.name` and `pipeline.run` straight after it
refuses a bare string, before it copies `docs` into a list and before the
timer starts. The same error is raised after 0 calls, and a generator passed
as `docs` has not been read when it fails. The error is Python's own, which
names the attribute and the class. A pipeline whose `run` rebinds or deletes
its own `name` is reported under the name it had before the run; before, the
first was reported under the new name and the second raised after 50 calls.
The docstring now says the function needs `run` and `name`.

The issue also asked for a search of the rest of `benchmark.py` and the two
scripts for the same shape. Nothing else needed a change. `bench_1000_doc.py`
reads nothing from a pipeline after the run. `bench_backpressure.py` reads its
own metrics object and its own arguments after `stream` returns, which are
measurements that only exist then. `make_batch_caller` reads `llm.call_id`
after a simulated sleep, but through `getattr` with a default, so it cannot
raise.

The new test file has 9 cases. With `benchmark.py` restored from `main`, 5
fail and 4 pass; the 4 are controls for pipelines that have a name. Full
suite: 1523 passed and 3 skipped on Python 3.11 and 3.12. Linux was not
available in the session. `name` is not checked to be a string.

## 2026-12-25 — The `PipelineError` docstring and the README's stream input bound now say what the code does (#264)

Two statements the package made about itself were wrong. Neither was a bug in
behaviour, and this session changed no behaviour.

The first was the docstring of `PipelineError`, which said the class was
"currently reserved for future use". That text dates from the first commit.
Since then all three primitives have come to produce the class.
`dispatch_tool_calls` re-raises a failing tool as a `PipelineError` with the
original exception as its cause. `process` and `stream` create one when `fn`
raises `CancelledError` although nobody cancelled the pipeline, and `stream`
does the same for its source. The docstring now lists those cases per
primitive, says that `process` and `stream` otherwise pass `fn`'s own
exception through inside an `ExceptionGroup`, and mentions the timeout
subclass. Issue #90, which asks whether these shapes should be unified, is
still open; the docstring describes today's behaviour and takes no side.

The second was the README's bound on how far `stream`'s producer can get
ahead. It said `queue_size` items, plus `concurrency` in flight, in three
places. The producer has already taken an item from the source when it finds
the queue full, and it holds that item until there is room, so the real
figures are one higher. Measured with every `fn` call parked on an event: at
`queue_size=50` and `concurrency=10`, 51 items had left the source without
being started and 61 without being finished, where the README gave 50 and 60.
Two existing tests already used the higher number. The README now states
`queue_size + 1` and `queue_size + 1 + concurrency`, with a worked example for
its own snippet, and says that the `max_queue_depth` metric reads the queue
and so does not count the held item.

The new test file has 33 cases. The bound is measured without sleeps or
timing thresholds: the test counts pulls, starts and finishes, and treats the
run as stalled after ten event-loop steps with no new pull. The README tests
read each bound expression out of the README, evaluate it for five settings
and compare it with the measurement, so a reworded sentence with the wrong
number fails. With the README and `core.py` restored to the previous commit,
17 of the 33 fail and 16 pass on both Python 3.11 and 3.12; the 16 are
controls that only exercise behaviour, which did not change. Full suite: 1547
passed and 3 skipped on both interpreters. Linux was not run locally, so the
CI run on pull request 267 is the Linux measurement.
