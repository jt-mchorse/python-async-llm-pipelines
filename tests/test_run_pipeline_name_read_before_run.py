"""`run_pipeline` reads `pipeline.name` before the run, not after it (#265).

`pipeline_name=pipeline.name` was evaluated when the `RunResult` was built,
after `await pipeline.run(docs)`. `pipeline` is `Any`, so an object with `run`
and no `name` ran the whole workload first. Measured on `main` (eb5176a,
py3.11.14 and 3.12.12), 50 docs through one `FakeLLM`: `AttributeError:
'TwoStage' object has no attribute 'name'` after 50 LLM calls. The same shape
as `len(docs)` in #236 and #258.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest

from async_pipelines.benchmark import FakeLLM, run_pipeline
from tests.test_bare_string_inputs import _NAMES, _pipelines

DOCS = [f"doc-{i}" for i in range(50)]


class _Nameless:
    """A third-party pipeline: has `run`, no `name`."""

    def __init__(self) -> None:
        self.llm = FakeLLM(latency_seconds=0)

    async def run(self, docs: list[str]) -> list[str]:
        return [await self.llm(doc) for doc in docs]


class _Named(_Nameless):
    name = "third-party"


class _Renaming(_Nameless):
    """Rebinds its own `name` while it runs."""

    def __init__(self) -> None:
        super().__init__()
        self.name = "before"

    async def run(self, docs: list[str]) -> list[str]:
        out = await super().run(docs)
        self.name = "after"
        return out


class _Unnaming(_Nameless):
    """Deletes its own `name` while it runs."""

    def __init__(self) -> None:
        super().__init__()
        self.name = "before"

    async def run(self, docs: list[str]) -> list[str]:
        out = await super().run(docs)
        del self.name
        return out


def test_a_pipeline_without_a_name_fails_before_any_llm_call() -> None:
    pipeline = _Nameless()
    with pytest.raises(AttributeError, match="name") as exc:
        asyncio.run(run_pipeline(pipeline, list(DOCS)))
    assert pipeline.llm.call_count == 0  # was 50
    # Python's own message for the missing attribute, naming the class too.
    assert "'_Nameless' object has no attribute 'name'" in str(exc.value)


def test_a_pipeline_without_a_name_leaves_a_one_shot_docs_unread() -> None:
    read: list[str] = []

    def docs() -> Iterator[str]:
        for doc in DOCS:
            read.append(doc)
            yield doc

    pipeline = _Nameless()
    with pytest.raises(AttributeError, match="name"):
        asyncio.run(run_pipeline(pipeline, docs()))
    assert read == []  # was all 50: `list(docs)` ran, then the pipeline
    assert pipeline.llm.call_count == 0


def test_a_pipeline_without_run_fails_before_docs_is_read() -> None:
    class NoRun:
        name = "no-run"

    read: list[str] = []

    def docs() -> Iterator[str]:
        for doc in DOCS:
            read.append(doc)
            yield doc

    with pytest.raises(AttributeError, match="run"):
        asyncio.run(run_pipeline(NoRun(), docs()))
    assert read == []  # was all 50


def test_a_run_that_rebinds_its_name_is_reported_under_the_name_read_before_it() -> None:
    # The name read before the run, not the one `run` left behind: the result
    # describes the pipeline the caller handed over.
    pipeline = _Renaming()
    result = asyncio.run(run_pipeline(pipeline, list(DOCS)))
    assert result.pipeline_name == "before"  # was "after"
    assert pipeline.name == "after"
    assert (pipeline.llm.call_count, result.n_docs) == (50, 50)


def test_a_run_that_deletes_its_name_is_reported_under_the_name_read_before_it() -> None:
    pipeline = _Unnaming()
    result = asyncio.run(run_pipeline(pipeline, list(DOCS)))  # was AttributeError after 50 calls
    assert result.pipeline_name == "before"
    assert not hasattr(pipeline, "name")
    assert (pipeline.llm.call_count, result.n_docs) == (50, 50)


def test_a_third_party_pipeline_with_a_name_is_timed_as_before() -> None:
    # Control (held before #265).
    pipeline = _Named()
    result = asyncio.run(run_pipeline(pipeline, list(DOCS)))
    assert (result.pipeline_name, result.n_docs, pipeline.llm.call_count) == ("third-party", 50, 50)


@pytest.mark.parametrize("which", range(3), ids=_NAMES)
def test_the_shipped_pipelines_keep_their_names(which: int) -> None:
    # Control (held before #265).
    pipeline, llms = _pipelines()[which]
    result: Any = asyncio.run(run_pipeline(pipeline, ["a", "b", "c", "d"]))
    assert result.pipeline_name == _NAMES[which]
    assert result.n_docs == 4
    assert all(llm.call_count > 0 for llm in llms)
