"""A report written to a descriptor name follows what was already printed (#254).

#252 made `atomic_write_text` flush `sys.stdout` before writing through
`/dev/stdout`, so the report lands after the lines printed before it. The flush
was decided by descriptor NUMBER, so it did not happen when the report went to
a different number that leads to the same place: `/dev/stderr` under `2>&1`,
`/dev/fd/3` under `3>&1`. Measured on `main` f70d06a (macOS, Python 3.12.12):
`bench_backpressure.py --out-md /dev/stderr --out-json a.json > c.txt 2>&1`
put the 17-line report on lines 1-17 and the `n=20 ...` line, printed before
the write, on line 18.

The same number test missed text printed before the caller replaced
`sys.stdout` (`contextlib.redirect_stdout` around the write): that text is in
the original stream's buffer and the replacement has no descriptor. Measured
on the same commit: print, swap, write to `/dev/stdout`, restore, print came
out as the written text first.

Every arm runs a real child process under `/bin/sh`, which performs the
redirect, with stdout on a file or on a pipe and never a terminal: a terminal
is line-buffered and hides the bug. The child reports through a JSON file, so
its stdout and stderr hold only what the code under test wrote.

Nothing here depends on the platform. The text goes through a duplicate of the
descriptor (#252), which shares the file offset with descriptor 1 under
`2>&1` on Linux and on macOS alike, so the expected bytes are the same on
both; the `/proc/self/fd` spellings are added where `/proc` exists.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BACKPRESSURE_PY = ROOT / "scripts" / "bench_backpressure.py"

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX descriptor names")

HAS_PROC_FD = os.path.isdir("/proc/self/fd")

TEXT = "report line one\nreport line two\n"
BEFORE = "printed before\n"
AFTER = "printed after\n"


def _fd_names(std_name: str, fd: int) -> list[str]:
    names = [std_name] if std_name else []
    names.append(f"/dev/fd/{fd}")
    if HAS_PROC_FD:
        names.append(f"/proc/self/fd/{fd}")
    return names


STDERR_NAMES = _fd_names("/dev/stderr", 2)
STDOUT_NAMES = _fd_names("/dev/stdout", 1)
FD3_NAMES = _fd_names("", 3)
DESTINATIONS = ["file", "pipe"]

# argv: result file, then (verb, arg) pairs. `out` and `err` write to
# `sys.stdout` / `sys.stderr` without flushing; `write` calls
# `atomic_write_text` and records the exception or None; `close` and `none`
# close a stream or replace it with None, as `pythonw` does; `swap` replaces
# it with a `StringIO`, `noflush` with an object that has no `flush`,
# `raising` with one whose `flush` raises `OSError`; `restore` puts the
# interpreter's original stream back.
CHILD = f"""
import io, json, sys
sys.path.insert(0, {str(ROOT)!r})
from async_pipelines.io_utils import atomic_write_text


class NoFlush:
    def write(self, text):
        return len(text)


class Raising(NoFlush):
    def flush(self):
        raise OSError(5, "flush failed")


result, steps = sys.argv[1], sys.argv[2:]
record = []
for verb, arg in zip(steps[::2], steps[1::2]):
    if verb == "out":
        sys.stdout.write(arg)
    elif verb == "err":
        sys.stderr.write(arg)
    elif verb == "write":
        try:
            atomic_write_text(arg, {TEXT!r})
        except BaseException as e:
            record.append(type(e).__name__ + ": " + str(e))
        else:
            record.append(None)
    elif verb == "close":
        getattr(sys, arg).close()
    elif verb == "none":
        setattr(sys, arg, None)
    elif verb == "swap":
        setattr(sys, arg, io.StringIO())
    elif verb == "noflush":
        setattr(sys, arg, NoFlush())
    elif verb == "raising":
        setattr(sys, arg, Raising())
    elif verb == "restore":
        setattr(sys, arg, getattr(sys, "__" + arg + "__"))
with open(result, "w") as fh:
    json.dump(record, fh)
"""


class Ran:
    def __init__(self, record: list[object], stdout: str, stderr: str) -> None:
        self.record = record
        self.stdout = stdout
        self.stderr = stderr


def _sh(
    tmp_path: Path, argv: list[str], redirect: str, destination: str, cwd: Path | None = None
) -> tuple[int, str, str]:
    """Run *argv* under `/bin/sh` with *redirect* applied; stdout on a file or a pipe.

    Stderr goes to a file of its own unless *redirect* sends it elsewhere.
    Returns the exit status and what arrived on stdout's and stderr's
    destinations.
    """
    out_file, err_file = tmp_path / "stdout.txt", tmp_path / "stderr.txt"
    command = ["/bin/sh", "-c", f'exec "$@" {redirect}', "sh", *argv]
    with open(err_file, "wb") as fe:
        if destination == "file":
            with open(out_file, "wb") as fo:
                proc = subprocess.run(
                    command, stdout=fo, stderr=fe, cwd=cwd, check=False, timeout=120
                )
            stdout = out_file.read_bytes()
        else:
            proc = subprocess.run(
                command, stdout=subprocess.PIPE, stderr=fe, cwd=cwd, check=False, timeout=120
            )
            stdout = proc.stdout
    return proc.returncode, stdout.decode("utf-8"), err_file.read_text(encoding="utf-8")


def _child(tmp_path: Path, redirect: str, destination: str, *steps: str) -> Ran:
    result = tmp_path / "child-result.json"
    code, stdout, stderr = _sh(
        tmp_path, [sys.executable, "-c", CHILD, str(result), *steps], redirect, destination
    )
    assert code == 0, stderr
    return Ran(json.loads(result.read_text()), stdout, stderr)


# --- the descriptor shares stdout's redirect ---------------------------------


@pytest.mark.parametrize("destination", DESTINATIONS)
@pytest.mark.parametrize("name", STDERR_NAMES)
def test_report_to_stderr_under_2_to_1_follows_lines_printed_to_stdout(
    tmp_path: Path, name: str, destination: str
) -> None:
    ran = _child(tmp_path, "2>&1", destination, "out", BEFORE, "write", name, "out", AFTER)
    assert ran.record == [None]
    assert ran.stdout == BEFORE + TEXT + AFTER
    assert ran.stderr == ""


@pytest.mark.parametrize("destination", DESTINATIONS)
@pytest.mark.parametrize("name", FD3_NAMES)
def test_report_to_descriptor_3_under_3_to_1_follows_lines_printed_to_stdout(
    tmp_path: Path, name: str, destination: str
) -> None:
    ran = _child(tmp_path, "3>&1", destination, "out", BEFORE, "write", name, "out", AFTER)
    assert ran.record == [None]
    assert ran.stdout == BEFORE + TEXT + AFTER
    assert ran.stderr == ""


@pytest.mark.parametrize("destination", DESTINATIONS)
@pytest.mark.parametrize("name", STDOUT_NAMES)
def test_report_to_stdout_under_2_to_1_follows_an_unfinished_stderr_line(
    tmp_path: Path, name: str, destination: str
) -> None:
    # The mirror image. `sys.stderr` is line-buffered, so text with no newline
    # yet stays in its buffer; the report must not overtake it.
    ran = _child(tmp_path, "2>&1", destination, "err", "progress: ", "write", name, "err", "done\n")
    assert ran.record == [None]
    assert ran.stdout == "progress: " + TEXT + "done\n"


# --- controls: the descriptor leads somewhere else ---------------------------


@pytest.mark.parametrize("destination", DESTINATIONS)
@pytest.mark.parametrize("name", STDERR_NAMES)
def test_report_to_stderr_on_its_own_file_leaves_stdout_lines_in_stdout(
    tmp_path: Path, name: str, destination: str
) -> None:
    # No `2>&1`: stderr has its own file. Flushing stdout before the write
    # sends its lines to stdout's destination, not to the report's.
    ran = _child(tmp_path, "", destination, "out", BEFORE, "write", name, "out", AFTER)
    assert ran.record == [None]
    assert ran.stdout == BEFORE + AFTER
    assert ran.stderr == TEXT


@pytest.mark.parametrize("destination", DESTINATIONS)
def test_report_to_descriptor_3_on_its_own_file_leaves_both_streams_alone(
    tmp_path: Path, destination: str
) -> None:
    three = tmp_path / "three.txt"
    ran = _child(
        tmp_path,
        f'3>"{three}"',
        destination,
        *("out", BEFORE, "err", "warning\n", "write", "/dev/fd/3", "out", AFTER),
    )
    assert ran.record == [None]
    assert three.read_text() == TEXT
    assert ran.stdout == BEFORE + AFTER
    assert ran.stderr == "warning\n"


@pytest.mark.parametrize("destination", DESTINATIONS)
def test_report_to_stdout_with_stderr_elsewhere_keeps_stderr_text_in_stderr(
    tmp_path: Path, destination: str
) -> None:
    ran = _child(
        tmp_path,
        "",
        destination,
        *("out", BEFORE, "err", "progress: ", "write", "/dev/stdout", "err", "done\n"),
    )
    assert ran.record == [None]
    assert ran.stdout == BEFORE + TEXT
    assert ran.stderr == "progress: done\n"


# --- a stream that cannot be flushed -----------------------------------------


@pytest.mark.parametrize("destination", DESTINATIONS)
@pytest.mark.parametrize("how", ["close", "none"])
def test_a_closed_or_missing_sys_stdout_does_not_stop_a_write_to_stderr(
    tmp_path: Path, how: str, destination: str
) -> None:
    ran = _child(tmp_path, "", destination, how, "stdout", "write", "/dev/stderr")
    assert ran.record == [None]
    assert ran.stderr == TEXT
    assert ran.stdout == ""


@pytest.mark.parametrize("destination", DESTINATIONS)
@pytest.mark.parametrize("how", ["close", "none"])
def test_a_closed_or_missing_sys_stderr_does_not_stop_a_write_to_stdout(
    tmp_path: Path, how: str, destination: str
) -> None:
    ran = _child(
        tmp_path,
        "",
        destination,
        "out",
        BEFORE,
        how,
        "stderr",
        "write",
        "/dev/stdout",
        "out",
        AFTER,
    )
    assert ran.record == [None]
    assert ran.stdout == BEFORE + TEXT + AFTER
    assert ran.stderr == ""


@pytest.mark.parametrize("destination", DESTINATIONS)
def test_both_streams_missing_does_not_stop_a_write_to_descriptor_3(
    tmp_path: Path, destination: str
) -> None:
    ran = _child(
        tmp_path, "3>&1", destination, "none", "stdout", "none", "stderr", "write", "/dev/fd/3"
    )
    assert ran.record == [None]
    assert ran.stdout == TEXT
    assert ran.stderr == ""


@pytest.mark.parametrize("destination", DESTINATIONS)
@pytest.mark.parametrize("how", ["noflush", "raising"])
@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_a_replacement_stream_that_cannot_flush_does_not_stop_the_write(
    tmp_path: Path, stream: str, how: str, destination: str
) -> None:
    ran = _child(
        tmp_path, "3>&1", destination, how, stream, "write", "/dev/fd/3", "restore", stream
    )
    assert ran.record == [None]
    assert ran.stdout == TEXT
    assert ran.stderr == ""


# --- text printed before the caller replaced the stream ----------------------


@pytest.mark.parametrize("destination", DESTINATIONS)
@pytest.mark.parametrize(
    ("name", "redirect"), [("/dev/stdout", ""), ("/dev/stderr", "2>&1"), ("/dev/fd/3", "3>&1")]
)
def test_lines_printed_before_sys_stdout_was_replaced_still_come_first(
    tmp_path: Path, name: str, redirect: str, destination: str
) -> None:
    # `contextlib.redirect_stdout` around the write: the lines printed before
    # it are in the ORIGINAL stream's buffer, and `sys.stdout` is a `StringIO`.
    ran = _child(
        tmp_path,
        redirect,
        destination,
        *("out", BEFORE, "swap", "stdout", "out", "captured\n"),
        *("write", name, "restore", "stdout", "out", AFTER),
    )
    assert ran.record == [None]
    assert ran.stdout == BEFORE + TEXT + AFTER
    assert ran.stderr == ""


# --- the script, with the commands from the issue ----------------------------

SMALL_RUN = ["--n", "12", "--queue-size", "4", "--consumer-ms", "0"]
REPORT_TITLE = "# Backpressure demo (#3)\n"


@pytest.mark.parametrize("destination", DESTINATIONS)
@pytest.mark.parametrize(
    ("name", "redirect"),
    [("/dev/stderr", "2>&1"), ("/dev/fd/3", "3>&1"), ("/dev/stdout", "2>&1")],
)
def test_bench_backpressure_report_follows_the_lines_printed_before_it(
    tmp_path: Path, name: str, redirect: str, destination: str
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    code, text, stderr = _sh(
        tmp_path,
        [
            sys.executable,
            str(BACKPRESSURE_PY),
            *SMALL_RUN,
            "--out-md",
            name,
            "--out-json",
            "r.json",
        ],
        redirect,
        destination,
        cwd=work,
    )
    assert code == 0, text + stderr
    assert text.count(REPORT_TITLE) == 1
    cell, title = text.index("n=12 qs=4"), text.index(REPORT_TITLE)
    wrote_md, wrote_json = text.index(f"wrote {name}\n"), text.index("wrote r.json\n")
    assert cell < title < wrote_md < wrote_json
    # The report is whole and nothing printed is inside it.
    assert text[title:wrote_md].rstrip("\n").endswith("this table is the measured illustration.")
    assert len(json.loads((work / "r.json").read_text())["results"]) == 1


def test_bench_backpressure_report_on_stderrs_own_file_is_only_the_report(tmp_path: Path) -> None:
    # Control: stderr is not stdout. The report is alone in stderr's file and
    # the script's printed lines are all in stdout's.
    work = tmp_path / "work"
    work.mkdir()
    code, text, stderr = _sh(
        tmp_path,
        [
            sys.executable,
            str(BACKPRESSURE_PY),
            *SMALL_RUN,
            *("--out-md", "/dev/stderr", "--out-json", "r.json"),
        ],
        "",
        "file",
        cwd=work,
    )
    assert code == 0, stderr
    assert stderr.startswith(REPORT_TITLE)
    assert "n=12 qs=4" not in stderr
    assert "wrote " not in stderr
    assert REPORT_TITLE not in text
    lines = text.splitlines()
    assert lines[0].startswith("n=12 qs=4")
    assert lines[1:] == ["wrote /dev/stderr", "wrote r.json"]
