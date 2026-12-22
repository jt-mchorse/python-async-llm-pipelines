"""A stdout that cannot encode the report cannot end the run (#259).

#186 made the "wrote <path>" line printable. The lines around it were not:
the report body `bench_1000_doc.py` prints holds `→`, `·`, `×` and `—`, its
`--help` holds `—`, and `bench_backpressure.py`'s per-cell progress line holds
`→`. On an ASCII or Latin-1 stdout the first of them raised
`UnicodeEncodeError`, a `ValueError` the scripts' `except OSError` does not
catch. `bench_1000_doc.py` printed the body between its two writes, so it ended
at exit 1 with a traceback, the markdown written and no JSON -- the half pair
#167 exists to prevent. `bench_backpressure.py` ended the same way after its
first cell, with nothing written.

The children run with `PYTHONIOENCODING` set, which fixes the encoding of both
standard streams whatever locales the host has installed. Their output is
captured as bytes and decoded here in the encoding that was forced.
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

from async_pipelines.io_utils import tolerate_unencodable

_REPO_ROOT = Path(__file__).resolve().parents[1]

_BENCH_1000 = (
    "scripts/bench_1000_doc.py",
    *("--n", "4", "--latency", "0.001", "--concurrency", "2", "--batch-size", "2"),
)
_BACKPRESSURE = (
    "scripts/bench_backpressure.py",
    *("--n", "20", "--queue-size", "2", "--consumer-ms", "0", "--concurrency", "2"),
)

ARROW = chr(0x2192)
E_ACUTE = chr(0xE9)

# (PYTHONIOENCODING, the codec to decode the child's bytes with). The explicit
# `:strict` row is the same stream spelled out; `utf-8` cannot encode nothing
# here and is the control arm further down.
NARROW = [("ascii", "ascii"), ("ascii:strict", "ascii"), ("latin-1", "latin-1")]


def _run(ioencoding: str, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, *args],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        check=False,
        env={**os.environ, "PYTHONIOENCODING": ioencoding},
    )


def _assert_whole_pair(proc: subprocess.CompletedProcess[bytes], md: Path, js: Path) -> None:
    stderr = proc.stderr.decode("utf-8", errors="replace")
    assert "Traceback" not in stderr, stderr
    assert (md.exists(), js.exists()) == (True, True), stderr
    assert proc.returncode == 0, stderr


@pytest.mark.parametrize(("ioencoding", "codec"), NARROW)
def test_bench_1000_doc_on_a_narrow_stdout_writes_the_pair(
    tmp_path: Path, ioencoding: str, codec: str
) -> None:
    md = tmp_path / "bench.md"
    proc = _run(ioencoding, *_BENCH_1000, "--out", str(md))
    _assert_whole_pair(proc, md, md.with_suffix(".json"))
    out = proc.stdout.decode(codec)  # strict: every byte is in the forced encoding
    # The report body was printed, with the arrow escaped, and both "wrote"
    # lines followed it.
    assert "\\u2192" in out
    assert ARROW not in out
    assert out.index("\\u2192") < out.index(f"benchmarks wrote {md}")
    assert f"raw results wrote {md.with_suffix('.json')}" in out
    # The file is not what was degraded.
    assert ARROW in md.read_text(encoding="utf-8")


@pytest.mark.parametrize(("ioencoding", "codec"), NARROW)
def test_bench_backpressure_on_a_narrow_stdout_writes_the_pair(
    tmp_path: Path, ioencoding: str, codec: str
) -> None:
    md, js = tmp_path / "bp.md", tmp_path / "bp.json"
    proc = _run(ioencoding, *_BACKPRESSURE, "--out-md", str(md), "--out-json", str(js))
    _assert_whole_pair(proc, md, js)
    out = proc.stdout.decode(codec)
    assert "qs=2 cms=0.0 c=2 \\u2192 duration=" in out
    assert f"wrote {md}\nwrote {js}\n" in out


@pytest.mark.parametrize("ioencoding", ["ascii", "latin-1"])
def test_bench_backpressure_every_progress_line_prints_on_a_narrow_stdout(
    tmp_path: Path, ioencoding: str
) -> None:
    md, js = tmp_path / "bp.md", tmp_path / "bp.json"
    proc = _run(
        ioencoding,
        *_BACKPRESSURE,
        *("--compare", "--compare-n"),
        *("--out-md", str(md), "--out-json", str(js)),
    )
    _assert_whole_pair(proc, md, js)
    assert proc.stdout.count(b"\\u2192 duration=") == 3


@pytest.mark.parametrize(("ioencoding", "codec"), NARROW)
def test_bench_1000_doc_help_prints_on_a_narrow_stdout(ioencoding: str, codec: str) -> None:
    proc = _run(ioencoding, "scripts/bench_1000_doc.py", "--help")
    assert b"Traceback" not in proc.stderr, proc.stderr
    assert proc.returncode == 0
    out = proc.stdout.decode(codec)
    assert "\\u2014" in out
    assert "--batch-size" in out


def test_bench_backpressure_help_prints_on_an_ascii_stdout() -> None:
    # Control: this help text is ASCII, so it printed before the fix too.
    proc = _run("ascii", "scripts/bench_backpressure.py", "--help")
    assert (proc.returncode, proc.stderr) == (0, b"")
    assert b"--queue-size" in proc.stdout


def test_bench_1000_doc_wrote_line_with_a_name_ascii_lacks(tmp_path: Path) -> None:
    # `display_path` (#186) returns text a UTF-8 stream can print; an ASCII one
    # cannot print a valid `é` either.
    md = tmp_path / f"bench-{E_ACUTE}.md"
    proc = _run("ascii", *_BENCH_1000, "--out", str(md))
    _assert_whole_pair(proc, md, md.with_suffix(".json"))
    out = proc.stdout.decode("ascii")
    assert "benchmarks wrote " in out
    assert "bench-\\xe9.md" in out
    assert "bench-\\xe9.json" in out


def test_bench_backpressure_wrote_line_with_a_name_ascii_lacks(tmp_path: Path) -> None:
    md = tmp_path / f"bp-{E_ACUTE}.md"
    js = tmp_path / f"bp-{E_ACUTE}.json"
    proc = _run("ascii", *_BACKPRESSURE, "--out-md", str(md), "--out-json", str(js))
    _assert_whole_pair(proc, md, js)
    out = proc.stdout.decode("ascii")
    assert "bp-\\xe9.md\nwrote " in out
    assert out.endswith("bp-\\xe9.json\n")


def test_utf8_stdout_prints_the_report_unescaped(tmp_path: Path) -> None:
    # Control: a stream that can encode the report gets it as written.
    md = tmp_path / "bench.md"
    proc = _run("utf-8:strict", *_BENCH_1000, "--out", str(md))
    _assert_whole_pair(proc, md, md.with_suffix(".json"))
    out = proc.stdout.decode("utf-8")
    assert "\\u" not in out
    assert out.startswith(md.read_text(encoding="utf-8"))

    bp_md, bp_js = tmp_path / "bp.md", tmp_path / "bp.json"
    proc = _run("utf-8:strict", *_BACKPRESSURE, "--out-md", str(bp_md), "--out-json", str(bp_js))
    _assert_whole_pair(proc, bp_md, bp_js)
    assert f"c=2 {ARROW} duration=" in proc.stdout.decode("utf-8")


def test_an_operators_own_error_handler_is_kept(tmp_path: Path) -> None:
    # Control: `ascii:replace` never raised, and still prints `?`, not `→`.
    md, js = tmp_path / "bp.md", tmp_path / "bp.json"
    proc = _run("ascii:replace", *_BACKPRESSURE, "--out-md", str(md), "--out-json", str(js))
    _assert_whole_pair(proc, md, js)
    assert b"c=2 ? duration=" in proc.stdout
    assert b"\\u2192" not in proc.stdout


def test_stderr_lines_print_on_an_ascii_stream(tmp_path: Path) -> None:
    # Control: `PYTHONIOENCODING` sets stderr's encoding too, but Python always
    # opens stderr with `backslashreplace`, so the exit-2 lines never raised.
    same = tmp_path / f"{E_ACUTE}.md"
    proc = _run("ascii", *_BACKPRESSURE, "--out-md", str(same), "--out-json", str(same))
    assert proc.returncode == 2
    assert b"Traceback" not in proc.stderr
    assert b"\\xe9.md' name the same file" in proc.stderr
    assert list(tmp_path.iterdir()) == []

    md = tmp_path / f"{E_ACUTE}-dir" / "bench.md"
    md.parent.write_text("a file where a directory is needed", encoding="utf-8")
    proc = _run("ascii", *_BENCH_1000, "--out", str(md))
    assert proc.returncode == 2
    assert b"Traceback" not in proc.stderr
    assert b"could not write report: " in proc.stderr
    assert b"\\xe9-dir" in proc.stderr


# No print sits between the two writes, so a stdout that fails in a way
# `tolerate_unencodable` cannot prevent still finds the pair whole. The child
# swaps in a stream with no `reconfigure` whose write raises on *mark*.
_RAISING_STDOUT = """
import runpy, sys

class Raising:
    encoding = "ascii"
    errors = "strict"
    def write(self, text):
        if mark in text:
            raise UnicodeEncodeError("ascii", text, 0, 1, "a stream that cannot be reconfigured")
        return len(text)
    def flush(self):
        pass

mark, script = sys.argv[1], sys.argv[2]
sys.argv = sys.argv[2:]
sys.stdout = Raising()
runpy.run_path(script, run_name="__main__")
"""


@pytest.mark.parametrize(
    ("mark", "command", "flags"),
    [
        # Every write: the report body is the first thing printed.
        ("", _BENCH_1000, ("--out", "bench.md")),
        # Only the "wrote" lines, so the run gets past its progress line.
        ("wrote", _BACKPRESSURE, ("--out-md", "bench.md", "--out-json", "bench.json")),
    ],
    ids=["bench_1000_doc", "bench_backpressure"],
)
def test_a_print_that_raises_anyway_finds_both_files_written(
    tmp_path: Path, mark: str, command: tuple[str, ...], flags: tuple[str, ...]
) -> None:
    args = [str(tmp_path / f) if f.startswith("bench.") else f for f in flags]
    proc = _run("utf-8", "-c", _RAISING_STDOUT, mark, *command, *args)
    assert b"a stream that cannot be reconfigured" in proc.stderr  # the print did raise
    assert sorted(p.name for p in tmp_path.iterdir()) == ["bench.json", "bench.md"]


def _wrapper(encoding: str, errors: str) -> tuple[io.BytesIO, io.TextIOWrapper]:
    raw = io.BytesIO()
    return raw, io.TextIOWrapper(raw, encoding=encoding, errors=errors, write_through=True)


@pytest.mark.parametrize("errors", ["strict", "surrogateescape", "surrogatepass"])
@pytest.mark.parametrize(
    ("encoding", "expected"),
    [
        ("ascii", b"a \\u2192 \\xe9 \\xb7 \\xd7 \\u2014 z"),
        ("latin-1", b"a \\u2192 \xe9 \xb7 \xd7 \\u2014 z"),
    ],
)
def test_tolerate_unencodable_escapes_only_what_the_encoding_lacks(
    errors: str, encoding: str, expected: bytes
) -> None:
    raw, stream = _wrapper(encoding, errors)
    tolerate_unencodable(stream)
    text = f"a {ARROW} {E_ACUTE} {chr(0xB7)} {chr(0xD7)} {chr(0x2014)} z"
    stream.write(text)
    assert raw.getvalue() == expected


@pytest.mark.parametrize("errors", ["strict", "surrogateescape"])
def test_tolerate_unencodable_leaves_encodable_text_alone(errors: str) -> None:
    raw, stream = _wrapper("utf-8", errors)
    tolerate_unencodable(stream)
    text = f"a {ARROW} {E_ACUTE} z\n"
    stream.write(text)
    assert raw.getvalue() == text.encode("utf-8")


@pytest.mark.parametrize(
    "errors", ["replace", "ignore", "backslashreplace", "xmlcharrefreplace", "namereplace"]
)
def test_tolerate_unencodable_keeps_a_handler_that_cannot_raise(errors: str) -> None:
    _, stream = _wrapper("ascii", errors)
    tolerate_unencodable(stream)
    assert stream.errors == errors


def test_tolerate_unencodable_accepts_a_stream_it_cannot_change() -> None:
    tolerate_unencodable(None)  # `sys.stdout` when the descriptor is closed
    tolerate_unencodable(io.StringIO())
    tolerate_unencodable(object())
    _, closed = _wrapper("ascii", "strict")
    closed.close()
    tolerate_unencodable(closed)
    raw, detached = _wrapper("ascii", "strict")
    detached.detach()
    tolerate_unencodable(detached)
