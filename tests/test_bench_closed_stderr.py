"""With no stderr, diagnostics are dropped and nothing else changes (#262).

Python sets `sys.stderr` to `None` when descriptor 2 is closed at start-up
(`2>&-`). `print(..., file=None)` writes to stdout, so every error line the
bench scripts print and every argparse usage block was written to stdout:
`bench_backpressure.py --n 0 2>&-` printed 52 bytes there and `--bogus` 306,
where `2>/dev/null` prints none, at the same exit 2.

Each child-process row runs one command twice, once with descriptor 2 on the
null device and once with descriptor 2 really closed, and compares the two
stdouts, the files written and the two exit codes. `subprocess` has no way to
say "closed" for a standard stream, so the child closes descriptor 2 itself
between `fork` and `exec`. Rows whose output carries timings are compared with
the numbers blanked and by the keys of the JSON they write.

The entry points are `scripts/bench_1000_doc.py` and
`scripts/bench_backpressure.py`. There is no console script and no
`python -m` module; `scripts/capture_demo.sh` is a shell script whose bench
stage runs `bench_1000_doc.py`.

Every child runs in a scratch directory with explicit output paths, so a row
that reaches a write cannot touch the committed `docs/` files.
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from async_pipelines import io_utils

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import scripts.bench_1000_doc as b1000  # noqa: E402
import scripts.bench_backpressure as bp  # noqa: E402

_TIMEOUT_S = 300.0
_BENCH_1000 = [sys.executable, str(_REPO_ROOT / "scripts" / "bench_1000_doc.py")]
_BACKPRESSURE = [sys.executable, str(_REPO_ROOT / "scripts" / "bench_backpressure.py")]
_SMALL_1000 = ["--n", "8", "--latency", "0.001", "--concurrency", "4", "--batch-size", "2"]
_SMALL_BP = ["--n", "20", "--queue-size", "4", "--consumer-ms", "1", "--concurrency", "2"]

child_process = pytest.mark.skipif(sys.platform == "win32", reason="POSIX descriptors")


def _close_descriptors(*fds: int) -> None:
    for fd in fds:
        os.close(fd)


def _run(
    argv: list[str],
    *,
    cwd: Path,
    closed: tuple[int, ...] = (),
    stderr: int = subprocess.DEVNULL,
) -> subprocess.CompletedProcess[bytes]:
    """Run *argv*; the descriptors in *closed* are closed in the child before it starts.

    The child imports this checkout whatever is installed: `PYTHONPATH` is absolute.
    """
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(_REPO_ROOT), env.get("PYTHONPATH", "")])
    return subprocess.run(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=stderr,
        timeout=_TIMEOUT_S,
        cwd=str(cwd),
        env=env,
        check=False,
        preexec_fn=(lambda: _close_descriptors(*closed)) if closed else None,
    )


def _a_regular_file(directory: Path) -> Path:
    """A file to use as a path component: a write beneath it fails with ENOTDIR."""
    path = directory / "a-file"
    path.write_text("x", encoding="utf-8")
    return path


# A row builds its command from the scratch directory it runs in, which is
# where any file it writes goes. The two runs of a row get separate directories.
Build = Callable[[Path], list[str]]

# Rows that end before the benchmark runs, or at its write, with a line on
# stderr and nothing on stdout. name -> argv builder. All exit 2.
ERROR_ROWS: dict[str, Build] = {
    # The three rows of the issue's table.
    "1000-out-dev-stdout": lambda d: [*_BENCH_1000, "--out", "/dev/stdout"],
    "bp-n-0": lambda d: [*_BACKPRESSURE, "--n", "0", "--out-md", "a.md"],
    "bp-unknown-flag": lambda d: [*_BACKPRESSURE, "--bogus"],
    # Every other stderr line the two scripts print.
    "1000-invalid-workload": lambda d: [*_BENCH_1000, "--n", "0", "--out", "b.md"],
    "1000-out-names-no-file": lambda d: [*_BENCH_1000, "--out", ""],
    "1000-unknown-flag": lambda d: [*_BENCH_1000, "--bogus"],
    "1000-out-under-a-file": lambda d: [
        *_BENCH_1000,
        *_SMALL_1000,
        "--out",
        str(_a_regular_file(d) / "x" / "b.md"),
    ],
    "bp-consumer-ms-nan": lambda d: [*_BACKPRESSURE, "--consumer-ms", "nan", "--out-md", "a.md"],
    "bp-out-md-names-no-file": lambda d: [*_BACKPRESSURE, "--out-md", ""],
    "bp-out-pair-is-one-file": lambda d: [*_BACKPRESSURE, "--out-md", "a", "--out-json", "a"],
    "bp-out-md-under-a-file": lambda d: [
        *_BACKPRESSURE,
        *_SMALL_BP,
        "--out-md",
        str(_a_regular_file(d) / "x" / "a.md"),
    ],
}

_DEV_IS_WRITABLE = os.access("/dev", os.W_OK)  # root: `/dev/stdout.json` can be created


def _files(directory: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(directory)): p.read_bytes()
        for p in sorted(directory.rglob("*"))
        if p.is_file()
    }


@child_process
def test_the_child_really_starts_without_a_stderr(tmp_path: Path) -> None:
    """The helper is what every row rests on: check it does what it says."""
    program = "import os, sys\nprint(sys.stderr is None)\nos.fstat(2)\n"
    with_stderr = _run([sys.executable, "-c", program], cwd=tmp_path)
    without = _run([sys.executable, "-c", program], cwd=tmp_path, closed=(2,))
    assert (with_stderr.stdout, with_stderr.returncode) == (b"False\n", 0)
    assert without.stdout == b"True\n"
    assert without.returncode == 1  # `os.fstat(2)` raised: the descriptor is closed


@child_process
@pytest.mark.parametrize("name", sorted(ERROR_ROWS))
def test_an_error_run_prints_nothing_to_stdout_with_no_stderr(name: str, tmp_path: Path) -> None:
    if name == "1000-out-dev-stdout" and _DEV_IS_WRITABLE:
        pytest.skip("/dev is writable here (root), so this command runs the benchmark")
    outcomes = []
    for mode, closed in (("with", ()), ("without", (2,))):
        cwd = tmp_path / mode
        cwd.mkdir()
        done = _run(ERROR_ROWS[name](cwd), cwd=cwd, closed=closed)
        outcomes.append((done.returncode, done.stdout, _files(cwd)))
    with_stderr, without = outcomes
    assert with_stderr[:2] == (2, b"")
    assert without == with_stderr


@child_process
@pytest.mark.parametrize("script", [_BENCH_1000, _BACKPRESSURE], ids=["1000", "bp"])
def test_help_is_the_same_with_no_stderr(script: list[str], tmp_path: Path) -> None:
    """Control: `--help` goes to stdout and was the same before the fix."""
    with_stderr = _run([*script, "--help"], cwd=tmp_path)
    without = _run([*script, "--help"], cwd=tmp_path, closed=(2,))
    assert with_stderr.returncode == without.returncode == 0
    assert with_stderr.stdout.startswith(b"usage: ")
    assert without.stdout == with_stderr.stdout


def _masked(stdout: bytes) -> bytes:
    """A run's stdout with every measured number blanked."""
    return re.sub(rb"\d+(\.\d+)?", b"#", stdout)


def _shape(value: object) -> object:
    """A JSON value with its leaves replaced by their type names."""
    if isinstance(value, dict):
        return {key: _shape(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_shape(item) for item in value]
    return type(value).__name__


def _structure(done: subprocess.CompletedProcess[bytes], cwd: Path) -> tuple[object, ...]:
    """What a successful run produced, without its timings."""
    written = {}
    for path in sorted(cwd.iterdir()):
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".json":
            written[path.name] = _shape(json.loads(text))
        else:
            written[path.name] = _masked(text.encode("utf-8"))
    return (done.returncode, _masked(done.stdout), written)


# Successful runs. name -> (argv, the files the run writes). The first two wrote
# nothing to stderr and were the same before the fix; the third was not.
SUCCESS_ROWS: dict[str, tuple[list[str], list[str]]] = {
    "1000": ([*_BENCH_1000, *_SMALL_1000, "--out", "b.md"], ["b.json", "b.md"]),
    "bp": (
        [*_BACKPRESSURE, *_SMALL_BP, "--out-md", "a.md", "--out-json", "a.json"],
        ["a.json", "a.md"],
    ),
    # Under `2>/dev/null` the report written to `/dev/stderr` is discarded and
    # the run succeeds. With descriptor 2 closed, the event loop's selector was
    # given that number and the write to it failed: exit 2 and no JSON.
    "bp-out-md-dev-stderr": (
        [*_BACKPRESSURE, *_SMALL_BP, "--out-md", "/dev/stderr", "--out-json", "a.json"],
        ["a.json"],
    ),
}
SUCCESS_CONTROLS = {"1000", "bp"}


@child_process
@pytest.mark.parametrize("name", sorted(SUCCESS_ROWS))
def test_a_successful_run_has_the_same_structure_with_no_stderr(name: str, tmp_path: Path) -> None:
    argv, files = SUCCESS_ROWS[name]
    outcomes = []
    for mode, closed in (("with", ()), ("without", (2,))):
        cwd = tmp_path / mode
        cwd.mkdir()
        done = _run(argv, cwd=cwd, closed=closed)
        assert done.returncode == 0, mode
        assert sorted(p.name for p in cwd.iterdir()) == files, mode
        outcomes.append(_structure(done, cwd))
    assert outcomes[0][1].count(b"\n") >= 3  # progress or report lines were printed
    assert outcomes[1] == outcomes[0]


def test_the_success_controls_are_rows_of_the_table() -> None:
    assert set(SUCCESS_ROWS) > SUCCESS_CONTROLS


@child_process
def test_the_diagnostics_still_reach_a_stderr_that_exists(tmp_path: Path) -> None:
    """Control: the lines are dropped only when there is nowhere to send them."""
    expected = {
        "bp-n-0": b"n, queue-size, and concurrency must all be positive\n",
        "bp-consumer-ms-nan": b"consumer-ms must be a finite number >= 0\n",
        "1000-invalid-workload": b"invalid workload: n_docs must be >= 1; got 0\n",
        "1000-out-names-no-file": b"could not write report: --out '' names no file\n",
    }
    for name, line in expected.items():
        cwd = tmp_path / name
        cwd.mkdir()
        done = _run(ERROR_ROWS[name](cwd), cwd=cwd, stderr=subprocess.PIPE)
        assert (done.returncode, done.stdout, done.stderr) == (2, b"", line)
    for name in ("bp-unknown-flag", "1000-unknown-flag"):
        done = _run(ERROR_ROWS[name](tmp_path), cwd=tmp_path, stderr=subprocess.PIPE)
        assert done.returncode == 2
        assert done.stderr.startswith(b"usage: ")
        assert b"unrecognized arguments: --bogus" in done.stderr


# --- descriptor 2 while an entry point runs ---

DESCRIPTOR_PROGRAM = """
import json, os, sys, tempfile
from async_pipelines import io_utils

seen = {}


def is_null_device(fd):
    try:
        return os.path.samestat(os.fstat(fd), os.stat(os.devnull))
    except OSError:
        return None  # closed


@io_utils.standing_in_for_a_missing_stderr()
def body():
    with tempfile.TemporaryFile() as opened:
        seen["opened_on"] = opened.fileno()
    seen["during"] = is_null_device(2)
    seen["inheritable_during"] = os.get_inheritable(2)
    seen["stderr_during"] = type(sys.stderr).__name__
    sys.stderr.write("dropped")
    sys.stderr.flush()
    return 7


seen["code"] = body()
seen["after"] = is_null_device(2)
seen["stderr_after"] = type(sys.stderr).__name__
seen["stdin_after"] = is_null_device(0)
print(json.dumps(seen))
"""


@child_process
def test_a_closed_descriptor_2_is_on_the_null_device_while_the_block_runs(tmp_path: Path) -> None:
    done = _run([sys.executable, "-c", DESCRIPTOR_PROGRAM], cwd=tmp_path, closed=(2,))
    seen = json.loads(done.stdout)
    assert seen["opened_on"] != 2
    assert seen["during"] is True
    assert seen["inheritable_during"] is True  # a child process gets a stderr too
    assert seen["stderr_during"] == "_DiscardingStream"
    assert seen["code"] == 7
    # ...and both are put back, for a program that calls `main` in process.
    assert seen["after"] is None
    assert seen["stderr_after"] == "NoneType"


@child_process
def test_closed_descriptors_0_and_2_leave_0_closed_afterwards(tmp_path: Path) -> None:
    """`os.open` returns 0 here, so the null device is moved to 2 and 0 is closed again."""
    done = _run([sys.executable, "-c", DESCRIPTOR_PROGRAM], cwd=tmp_path, closed=(0, 2))
    seen = json.loads(done.stdout)
    assert seen["during"] is True
    assert seen["opened_on"] == 0  # still the lowest free number, and not 2
    assert (seen["after"], seen["stdin_after"]) == (None, None)


@child_process
def test_an_open_descriptor_2_is_left_alone(tmp_path: Path) -> None:
    """Control: a stderr that exists is not replaced by anything."""
    done = _run([sys.executable, "-c", DESCRIPTOR_PROGRAM], cwd=tmp_path)
    seen = json.loads(done.stdout)
    assert seen["stderr_during"] == seen["stderr_after"] == "TextIOWrapper"
    assert (seen["during"], seen["after"]) == (True, True)  # `_run` put it on the null device


REPOINTED_PROGRAM = """
import os, sys
from async_pipelines import io_utils


@io_utils.standing_in_for_a_missing_stderr()
def body():
    fd = os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT, 0o600)
    os.dup2(fd, 2)
    os.close(fd)
    return 0


body()
print(os.path.samestat(os.fstat(2), os.stat(sys.argv[1])))
"""


@child_process
def test_a_descriptor_2_the_block_pointed_elsewhere_is_not_closed(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere.log"
    argv = [sys.executable, "-c", REPOINTED_PROGRAM, str(target)]
    done = _run(argv, cwd=tmp_path, closed=(2,))
    assert done.stdout == b"True\n"


# Runs a bench script as `__main__` in a child and reports, for each temp file
# `atomic_write_text` creates, the descriptor it was given and whether
# descriptor 2 was the null device at that moment. The scripts start an asyncio
# event loop before they open any file, and the loop's selector takes the
# lowest free descriptor: measured before the fix, that was descriptor 2 for the
# whole run, so the temp file itself never was.
RECORDING_PROGRAM = """
import json, os, runpy, sys

seen = {"temp_fds": [], "fd2_is_null_device": [], "opened_on_2": []}
real_open = os.open


def recording_open(path, *args, **kwargs):
    fd = real_open(path, *args, **kwargs)
    if fd == 2:
        seen["opened_on_2"].append(os.fspath(path))
    if os.fspath(path).endswith(".tmp"):
        seen["temp_fds"].append(fd)
        try:
            null = os.path.samestat(os.fstat(2), os.stat(os.devnull))
        except OSError:
            null = None  # closed
        seen["fd2_is_null_device"].append(null)
    return fd


os.open = recording_open
script = sys.argv[1]
sys.argv = sys.argv[1:]
try:
    runpy.run_path(script, run_name="__main__")
except SystemExit as e:
    seen["code"] = e.code
try:
    os.fstat(2)
    seen["fd2_after"] = "open"
except OSError:
    seen["fd2_after"] = "closed"
seen["stderr_after"] = type(sys.stderr).__name__
seen["devnull"] = os.devnull
print(json.dumps(seen))
"""


@child_process
@pytest.mark.parametrize("name", sorted(SUCCESS_CONTROLS))
def test_descriptor_2_is_the_null_device_while_the_report_is_written(
    name: str, tmp_path: Path
) -> None:
    argv, files = SUCCESS_ROWS[name]
    done = _run([sys.executable, "-c", RECORDING_PROGRAM, *argv[1:]], cwd=tmp_path, closed=(2,))
    seen = json.loads(done.stdout.splitlines()[-1])
    assert seen["code"] == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == files
    assert len(seen["temp_fds"]) >= 2  # one temp file per artifact at least
    assert 2 not in seen["temp_fds"]
    assert set(seen["fd2_is_null_device"]) == {True}
    assert seen["opened_on_2"] == [seen["devnull"]]
    # ...and `main` put both back before the script exited.
    assert (seen["fd2_after"], seen["stderr_after"]) == ("closed", "NoneType")


# --- in process: a caller of `main` whose `sys.stderr` is `None` ---


def test_bench_1000_doc_main_in_process_returns_2_for_an_invalid_workload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stderr", None)
    code = b1000.main(["--n", "0", "--out", str(tmp_path / "b.md")])
    assert sys.stderr is None  # the caller's own setting is put back
    monkeypatch.undo()
    assert code == 2
    assert capsys.readouterr().out == ""
    assert list(tmp_path.iterdir()) == []


def test_bench_1000_doc_main_in_process_keeps_argparse_usage_off_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stderr", None)
    with pytest.raises(SystemExit) as raised:
        b1000.main(["--bogus"])
    assert sys.stderr is None  # put back on the way out of an exception too
    monkeypatch.undo()
    assert raised.value.code == 2
    assert capsys.readouterr().out == ""


def test_bench_backpressure_main_in_process_returns_2_for_a_bad_n(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out_md = str(tmp_path / "a.md")
    monkeypatch.setattr(sys, "argv", ["bench_backpressure.py", "--n", "0", "--out-md", out_md])
    monkeypatch.setattr(sys, "stderr", None)
    code = bp.main()
    assert sys.stderr is None
    monkeypatch.undo()
    assert code == 2
    assert capsys.readouterr().out == ""
    assert list(tmp_path.iterdir()) == []


def test_bench_backpressure_main_in_process_keeps_argparse_usage_off_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["bench_backpressure.py", "--bogus"])
    monkeypatch.setattr(sys, "stderr", None)
    with pytest.raises(SystemExit) as raised:
        bp.main()
    assert sys.stderr is None
    monkeypatch.undo()
    assert raised.value.code == 2
    assert capsys.readouterr().out == ""


def test_bench_1000_doc_main_in_process_still_writes_to_a_stderr_that_exists(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Control: with a stderr, the line goes to it, as before."""
    code = b1000.main(["--n", "0", "--out", str(tmp_path / "b.md")])
    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert captured.err == "invalid workload: n_docs must be >= 1; got 0\n"


def test_an_existing_stderr_is_left_in_place(monkeypatch: pytest.MonkeyPatch) -> None:
    """Control: the block writes to the stream the caller has, and leaves it there."""
    mine = io.StringIO()
    monkeypatch.setattr(sys, "stderr", mine)
    seen: list[object] = []

    @io_utils.standing_in_for_a_missing_stderr()
    def body() -> int:
        seen.append(sys.stderr)
        print("to stderr", file=sys.stderr)
        return 0

    assert body() == 0
    assert seen == [mine]
    assert sys.stderr is mine
    assert mine.getvalue() == "to stderr\n"


def test_a_block_inside_a_block_restores_once_at_the_outer_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "stderr", None)
    with io_utils.standing_in_for_a_missing_stderr():
        with io_utils.standing_in_for_a_missing_stderr():
            pass
        assert sys.stderr is not None  # the inner block did not take it away
    assert sys.stderr is None
