"""`atomic_write_text` writes through a name for an open descriptor (#252).

`/dev/stdout`, `/dev/stderr`, `/dev/fd/N` and Linux's `/proc/self/fd/N` do not
lead to a file of their own: they lead to whatever the descriptor is open on.
Measured on `main` e3ff3fe (macOS): `bench_backpressure.py --out-md /dev/stdout
--out-json r1.json > o1.txt` exited 2 with `No such file or directory:
'/dev/fd/.1.<hex>.tmp'` and left `o1.txt` empty, while the same command piped
into `cat` exited 0. With stdout on a file the name stats as a regular file, so
the write went to temp-file-plus-rename.

The behaviour these tests pin, on macOS and Linux alike: the text is appended
at the descriptor's current position, through a duplicate of the descriptor.
Earlier output on the descriptor survives and later output follows the text,
under `>` and under `>>`. That is what `Path.write_text("/dev/stdout")` does on
macOS. It is deliberately NOT what it does on Linux, where reopening
`/proc/self/fd/1` truncates the redirect's target and starts a second file
offset at 0; the issue asks that earlier lines survive.

Every arm that involves descriptors 0-2 runs in a child process, because
pytest owns those in this one. The child reports through a JSON file, so its
stdout and stderr hold only what the code under test wrote. Nothing here
depends on the platform except the two arms marked Linux-only, which need
`/proc`; no arm skips on Linux.
"""

from __future__ import annotations

import errno
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BACKPRESSURE_PY = ROOT / "scripts" / "bench_backpressure.py"
BENCH_1000_PY = ROOT / "scripts" / "bench_1000_doc.py"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from async_pipelines.io_utils import (  # noqa: E402
    _descriptor_alias,
    _own_descriptor,
    atomic_write_text,
    check_writable,
    same_file,
    sibling_path,
)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX descriptor names")

HAS_PROC_FD = os.path.isdir("/proc/self/fd")
linux_only = pytest.mark.skipif(not HAS_PROC_FD, reason="needs /proc/<pid>/fd (Linux)")

TEXT = "héllo\nsecond line\n"
TEXT_BYTES = TEXT.encode("utf-8")

# Spellings of "descriptor 1" for the child. The `/proc` one exists on Linux
# only; the other two exist on both systems.
STDOUT_NAMES = ["/dev/stdout", "/dev/fd/1"] + (["/proc/self/fd/1"] if HAS_PROC_FD else [])

# argv: result file, then (verb, arg) pairs. Verbs: `check` and `write` call
# the two functions on a path and record the error or None; `raw` writes a
# marker straight to descriptor 1 and `print` writes one to `sys.stdout`
# without flushing; `same` records `same_file(a, b)` for `a|b`.
CHILD = f"""
import json, os, sys
sys.path.insert(0, {str(ROOT)!r})
from async_pipelines.io_utils import atomic_write_text, check_writable, same_file

def attempt(fn, *args):
    try:
        fn(*args)
    except OSError as e:
        return [type(e).__name__, e.errno, e.filename]
    return None

result, steps = sys.argv[1], sys.argv[2:]
out = []
for verb, arg in zip(steps[::2], steps[1::2]):
    if verb == "check":
        out.append(attempt(check_writable, arg))
    elif verb == "write":
        out.append(attempt(atomic_write_text, arg, {TEXT!r}))
    elif verb == "raw":
        os.write(1, arg.encode())
    elif verb == "print":
        sys.stdout.write(arg)  # buffered: stdout is a file or a pipe here
    elif verb == "same":
        a, b = arg.split("|")
        out.append(same_file(a, b))
with open(result, "w") as fh:
    json.dump(out, fh)
"""


def _child(tmp_path: Path, *steps: str, **popen: object) -> list[object]:
    result = tmp_path / "child-result.json"
    proc = subprocess.run(
        [sys.executable, "-c", CHILD, str(result), *steps],
        check=False,
        timeout=60,
        **popen,  # type: ignore[call-overload]
    )
    assert proc.returncode == 0, getattr(proc, "stderr", None)
    out: list[object] = json.loads(result.read_text())
    result.unlink()
    return out


def _names(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.iterdir())


# --- which names are descriptor names ----------------------------------------


@pytest.mark.parametrize(
    ("name", "fd"),
    [
        ("/dev/stdin", 0),
        ("/dev/stdout", 1),
        ("/dev/stderr", 2),
        ("/dev/fd/7", 7),
        ("/dev/fd/../fd/7", 7),
        ("/proc/self/fd/1", 1),
        ("/proc/thread-self/fd/12", 12),
        (f"/proc/{os.getpid()}/fd/5", 5),
    ],
)
def test_descriptor_names_are_recognised_from_the_name_alone(name: str, fd: int) -> None:
    alias = _descriptor_alias(name)
    assert alias is not None
    assert _own_descriptor(alias) == fd


def test_another_processes_descriptor_is_a_descriptor_name_but_not_ours() -> None:
    alias = _descriptor_alias(f"/proc/{os.getppid()}/fd/1")
    assert alias is not None
    assert _own_descriptor(alias) is None


@pytest.mark.parametrize(
    "name",
    ["/dev/null", "/dev/stdout.json", "/dev/fd/1.json", "/dev/fd", "/proc/self/fd", "/dev/tty"],
)
def test_neighbouring_names_are_not_descriptor_names(name: str) -> None:
    assert _descriptor_alias(name) is None


def test_ordinary_paths_are_not_descriptor_names(tmp_path: Path) -> None:
    # The patterns are anchored at the root: `dev/fd/1` under another directory
    # is a file, and so are a plain file, a missing one and a link to a file.
    lookalike = tmp_path / "dev" / "fd" / "1"
    lookalike.parent.mkdir(parents=True)
    lookalike.write_text("x")
    (tmp_path / "stdout").write_text("x")
    (tmp_path / "link").symlink_to(tmp_path / "stdout")
    (tmp_path / "loop").symlink_to(tmp_path / "loop")
    for path in (lookalike, tmp_path / "stdout", tmp_path / "missing", tmp_path / "link"):
        assert _descriptor_alias(path) is None, path
    assert _descriptor_alias(tmp_path / "loop") is None


def test_a_symlink_chain_to_a_descriptor_name_is_one(tmp_path: Path) -> None:
    (tmp_path / "out.md").symlink_to("/dev/stdout")
    (tmp_path / "again.md").symlink_to("out.md")
    (tmp_path / "fds").symlink_to("/dev/fd")
    assert _descriptor_alias(tmp_path / "out.md") == "/dev/stdout"
    assert _descriptor_alias(tmp_path / "again.md") == "/dev/stdout"
    # A link to the directory: the last component is not a link at all.
    alias = _descriptor_alias(tmp_path / "fds" / "2")
    assert alias is not None
    assert _own_descriptor(alias) == 2


# --- stdout redirected to a file ---------------------------------------------


@pytest.mark.parametrize("name", STDOUT_NAMES)
def test_stdout_redirected_to_a_file_receives_the_text(tmp_path: Path, name: str) -> None:
    out = tmp_path / "o1.txt"
    with open(out, "wb") as fh:
        inode = os.fstat(fh.fileno()).st_ino
        result = _child(tmp_path, "check", name, "write", name, stdout=fh)
    assert result == [None, None]
    assert out.read_bytes() == TEXT_BYTES
    assert os.stat(out).st_ino == inode, "the redirect target was replaced by a rename"
    assert _names(tmp_path) == ["o1.txt"]


@pytest.mark.parametrize("name", STDOUT_NAMES)
def test_stdout_appended_to_a_file_keeps_the_lines_already_there(tmp_path: Path, name: str) -> None:
    # `>> log`. A fresh open of the name truncates the log on Linux.
    out = tmp_path / "log.txt"
    out.write_bytes(b"first line\n")
    with open(out, "ab") as fh:
        result = _child(tmp_path, "check", name, "write", name, stdout=fh)
    assert result == [None, None]
    assert out.read_bytes() == b"first line\n" + TEXT_BYTES
    assert _names(tmp_path) == ["log.txt"]


@pytest.mark.parametrize("name", STDOUT_NAMES)
def test_text_lands_between_earlier_and_later_output_on_the_descriptor(
    tmp_path: Path, name: str
) -> None:
    # `> out`, not append. The text shares descriptor 1's file offset, so what
    # the process wrote before is not truncated and what it writes after does
    # not overwrite the text.
    out = tmp_path / "o.txt"
    with open(out, "wb") as fh:
        result = _child(
            tmp_path,
            *("raw", "before\n", "check", name, "write", name, "raw", "after\n"),
            stdout=fh,
        )
    assert result == [None, None]
    assert out.read_bytes() == b"before\n" + TEXT_BYTES + b"after\n"


@pytest.mark.parametrize("name", STDOUT_NAMES)
def test_text_follows_lines_still_in_the_sys_stdout_buffer(tmp_path: Path, name: str) -> None:
    # Redirected, `sys.stdout` is block-buffered. Without a flush before the
    # write the printed line stayed in the buffer and came out after the text.
    out = tmp_path / "o.txt"
    with open(out, "wb") as fh:
        result = _child(
            tmp_path,
            *("print", "printed before\n", "write", name, "print", "printed after\n"),
            stdout=fh,
        )
    assert result == [None]
    assert out.read_bytes() == b"printed before\n" + TEXT_BYTES + b"printed after\n"


@pytest.mark.parametrize("name", STDOUT_NAMES)
def test_stdout_piped_receives_the_text(tmp_path: Path, name: str) -> None:
    result = _child(
        tmp_path, "check", name, "write", name, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    assert result == [None, None]
    assert _names(tmp_path) == []


def test_stdout_piped_bytes_are_the_text(tmp_path: Path) -> None:
    result_file = tmp_path / "child-result.json"
    proc = subprocess.run(
        [sys.executable, "-c", CHILD, str(result_file), "write", "/dev/stdout"],
        capture_output=True,
        check=False,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == TEXT_BYTES
    assert json.loads(result_file.read_text()) == [None]


def test_dev_stderr_writes_to_stderr_and_not_stdout(tmp_path: Path) -> None:
    out, err = tmp_path / "out.txt", tmp_path / "err.txt"
    with open(out, "wb") as fo, open(err, "wb") as fe:
        result = _child(
            tmp_path, "check", "/dev/stderr", "write", "/dev/stderr", stdout=fo, stderr=fe
        )
    assert result == [None, None]
    assert err.read_bytes() == TEXT_BYTES
    assert out.read_bytes() == b""


def test_a_numbered_descriptor_receives_the_text(tmp_path: Path) -> None:
    # `--out /dev/fd/3 3> file`. `pass_fds` keeps the parent's number.
    out = tmp_path / "three.txt"
    with open(out, "wb") as fh:
        name = f"/dev/fd/{fh.fileno()}"
        result = _child(
            tmp_path,
            *("check", name, "write", name),
            pass_fds=(fh.fileno(),),
            stdout=subprocess.DEVNULL,
        )
    assert result == [None, None]
    assert out.read_bytes() == TEXT_BYTES
    assert _names(tmp_path) == ["three.txt"]


def test_a_symlink_to_dev_stdout_is_written_through_and_stays_a_link(tmp_path: Path) -> None:
    link = tmp_path / "report.md"
    link.symlink_to("/dev/stdout")
    out = tmp_path / "o.txt"
    with open(out, "wb") as fh:
        result = _child(tmp_path, "check", str(link), "write", str(link), stdout=fh)
    assert result == [None, None]
    assert out.read_bytes() == TEXT_BYTES
    assert os.readlink(link) == "/dev/stdout"
    assert _names(tmp_path) == ["o.txt", "report.md"]


def test_a_descriptor_in_this_process_is_appended_to_and_left_open(tmp_path: Path) -> None:
    out = tmp_path / "mine.txt"
    with open(out, "wb") as fh:
        fh.write(b"head\n")
        fh.flush()
        name = f"/dev/fd/{fh.fileno()}"
        check_writable(name)
        atomic_write_text(name, TEXT)
        fh.write(b"tail\n")  # still open: only the duplicate was closed
    assert out.read_bytes() == b"head\n" + TEXT_BYTES + b"tail\n"
    assert _names(tmp_path) == ["mine.txt"]


# --- the pre-flight agrees with the writer -----------------------------------


def test_a_closed_descriptor_is_refused_by_both_with_one_error(tmp_path: Path) -> None:
    # The child inherits 0-2 only (`close_fds`), so 197 is not open in it.
    name = "/dev/fd/197"
    check, write = _child(tmp_path, "check", name, "write", name, stdout=subprocess.DEVNULL)
    assert check == write == ["OSError", errno.EBADF, name]
    assert _names(tmp_path) == []


def test_a_read_only_descriptor_is_refused_by_both_with_one_error(tmp_path: Path) -> None:
    # `--out /dev/stdin < file`: the name stats as a writable regular file, the
    # descriptor is open for reading only.
    source = tmp_path / "in.txt"
    source.write_bytes(b"input\n")
    with open(source, "rb") as fh:
        check, write = _child(
            tmp_path,
            *("check", "/dev/stdin", "write", "/dev/stdin"),
            stdin=fh,
            stdout=subprocess.DEVNULL,
        )
    assert check == write == ["OSError", errno.EBADF, "/dev/stdin"]
    assert source.read_bytes() == b"input\n"
    assert _names(tmp_path) == ["in.txt"]


# --- same_file ---------------------------------------------------------------


def test_same_file_compares_descriptor_names_by_what_they_are_open_on(tmp_path: Path) -> None:
    out, err = tmp_path / "out.txt", tmp_path / "err.txt"
    missing = tmp_path / "new.json"
    pairs = [
        "/dev/stdout|/dev/stdout",
        "/dev/stdout|/dev/fd/1",
        "/dev/stdout|/dev/stderr",
        f"/dev/stdout|{out}",
        f"{out}|/dev/stdout",
        f"/dev/stdout|{err}",
        f"/dev/stdout|{missing}",
        f"{missing}|/dev/stdout",
    ]
    steps = [s for pair in pairs for s in ("same", pair)]
    with open(out, "wb") as fo, open(err, "wb") as fe:
        separate = _child(tmp_path, *steps, stdout=fo, stderr=fe)
    assert separate == [True, True, False, True, True, False, False, False]
    assert not missing.exists(), "the probe for an absent pair must not run on a descriptor name"
    with open(out, "wb") as fo:
        merged = _child(tmp_path, "same", "/dev/stdout|/dev/stderr", stdout=fo, stderr=fo)
    assert merged == [True]  # `2>&1`: one file


def test_same_file_on_a_piped_stdout_and_a_new_file_is_false_not_an_error(
    tmp_path: Path,
) -> None:
    # On Linux `realpath("/dev/stdout")` is then `/proc/<pid>/fd/pipe:[N]`,
    # which does not exist, and neither does the new file: the old code went on
    # to create the first name. Two separate pipes are two files.
    missing = tmp_path / "r.json"
    result = _child(
        tmp_path,
        *("same", f"/dev/stdout|{missing}", "same", "/dev/stdout|/dev/stderr"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert result == [False, False]
    assert _names(tmp_path) == []


# --- sibling_path ------------------------------------------------------------


@pytest.mark.parametrize("name", ["/dev/stdout", "/dev/fd/1", "/dev/stderr"])
def test_sibling_of_a_descriptor_name_is_the_plain_appended_path(name: str) -> None:
    # One stream cannot hold two artifacts. The derived name is an ordinary
    # path, not a descriptor name, and the pre-flight refuses it (see the
    # bench_1000_doc arm below).
    sibling = sibling_path(name, ".md", ".json")
    assert sibling == Path(name + ".json")
    assert _descriptor_alias(sibling) is None


# --- another process's descriptor (Linux) ------------------------------------


@linux_only
def test_proc_pid_fd_of_this_process_is_appended_to(tmp_path: Path) -> None:
    out = tmp_path / "mine.txt"
    with open(out, "wb") as fh:
        fh.write(b"head\n")
        fh.flush()
        name = f"/proc/{os.getpid()}/fd/{fh.fileno()}"
        check_writable(name)
        atomic_write_text(name, TEXT)
    assert out.read_bytes() == b"head\n" + TEXT_BYTES


@linux_only
def test_another_processes_descriptor_is_opened_by_name_not_renamed_over(tmp_path: Path) -> None:
    # It cannot be duplicated, so it is opened as `Path.write_text` opens it:
    # truncated. What must not happen is the rename, which `realpath` (the
    # other process's file) used to lead to.
    out = tmp_path / "theirs.txt"
    out.write_bytes(b"old contents, longer than the text that replaces them\n")
    inode = os.stat(out).st_ino
    with open(out, "ab") as fh:
        sleeper = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            stdout=fh,
        )
    try:
        name = f"/proc/{sleeper.pid}/fd/1"
        alias = _descriptor_alias(name)
        assert alias is not None
        assert _own_descriptor(alias) is None
        check_writable(name)
        assert out.read_bytes().startswith(b"old contents"), "the pre-flight wrote"
        atomic_write_text(name, TEXT)
        assert out.read_bytes() == TEXT_BYTES
        assert os.stat(out).st_ino == inode
        assert same_file(name, out)
        assert _names(tmp_path) == ["theirs.txt"]
    finally:
        sleeper.kill()
        sleeper.wait(timeout=30)


# --- the scripts -------------------------------------------------------------

SMALL_RUN = ("--n", "12", "--queue-size", "4", "--consumer-ms", "0")
REPORT_TITLE = "# Backpressure demo (#3)\n"


def _run_script(script: Path, *args: str, cwd: Path, **popen: object) -> int:
    proc = subprocess.run(
        [sys.executable, str(script), *args],
        cwd=cwd,
        check=False,
        timeout=120,
        **popen,  # type: ignore[call-overload]
    )
    return proc.returncode


def test_bench_backpressure_out_md_dev_stdout_redirected_to_a_file(tmp_path: Path) -> None:
    # The command from the issue.
    out, err = tmp_path / "o1.txt", tmp_path / "e1.txt"
    with open(out, "wb") as fo, open(err, "wb") as fe:
        code = _run_script(
            BACKPRESSURE_PY,
            *SMALL_RUN,
            *("--out-md", "/dev/stdout", "--out-json", "r1.json"),
            cwd=tmp_path,
            stdout=fo,
            stderr=fe,
        )
    text = out.read_text()
    assert code == 0, err.read_text()
    assert err.read_text() == ""
    assert text.count(REPORT_TITLE) == 1
    assert "| n | queue_size |" in text
    # The script's own stdout lines are in the same file, none of them lost.
    assert "n=12 qs=4" in text
    assert "wrote /dev/stdout\n" in text
    assert "wrote r1.json\n" in text
    assert len(json.loads((tmp_path / "r1.json").read_text())["results"]) == 1
    assert _names(tmp_path) == ["e1.txt", "o1.txt", "r1.json"]


def test_bench_backpressure_out_md_dev_stdout_appended_to_a_file(tmp_path: Path) -> None:
    out = tmp_path / "log.txt"
    out.write_text("first line\n")
    with open(out, "ab") as fo:
        code = _run_script(
            BACKPRESSURE_PY,
            *SMALL_RUN,
            *("--out-md", "/dev/stdout", "--out-json", "r1.json"),
            cwd=tmp_path,
            stdout=fo,
            stderr=subprocess.PIPE,
        )
    text = out.read_text()
    assert code == 0
    # In the order the script produced them: the line already in the log, the
    # per-cell line it printed during the run, the report, the "wrote" line.
    assert text.startswith("first line\nn=12 qs=4")
    assert text.index("n=12 qs=4") < text.index(REPORT_TITLE) < text.index("wrote /dev/stdout\n")
    assert text.count(REPORT_TITLE) == 1


def test_bench_backpressure_out_md_dev_stdout_piped(tmp_path: Path) -> None:
    proc = subprocess.run(
        [
            sys.executable,
            str(BACKPRESSURE_PY),
            *SMALL_RUN,
            *("--out-md", "/dev/stdout", "--out-json", "r1.json"),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.count(REPORT_TITLE) == 1
    assert "wrote /dev/stdout\n" in proc.stdout
    assert _names(tmp_path) == ["r1.json"]


def test_bench_backpressure_both_flags_dev_stdout_is_refused_before_the_run(
    tmp_path: Path,
) -> None:
    # Two artifacts on one stream: the same-file guard's answer, as for two
    # flags naming one regular file (#188) and for `/dev/null` twice. Refused
    # before the benchmark, for a file and for a pipe.
    args = (*SMALL_RUN, "--out-md", "/dev/stdout", "--out-json", "/dev/stdout")
    out, err = tmp_path / "o.txt", tmp_path / "e.txt"
    with open(out, "wb") as fo, open(err, "wb") as fe:
        code = _run_script(BACKPRESSURE_PY, *args, cwd=tmp_path, stdout=fo, stderr=fe)
    assert code == 2
    assert "name the same file" in err.read_text()
    assert out.read_text() == "", "the benchmark ran"
    piped = subprocess.run(
        [sys.executable, str(BACKPRESSURE_PY), *args],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert piped.returncode == 2
    assert "name the same file" in piped.stderr
    assert piped.stdout == ""


def test_bench_backpressure_markdown_to_stdout_and_json_to_stderr(tmp_path: Path) -> None:
    # Two descriptors on two files are two files, so this pair is allowed.
    out, err = tmp_path / "o.txt", tmp_path / "e.txt"
    with open(out, "wb") as fo, open(err, "wb") as fe:
        code = _run_script(
            BACKPRESSURE_PY,
            *SMALL_RUN,
            *("--out-md", "/dev/stdout", "--out-json", "/dev/stderr"),
            cwd=tmp_path,
            stdout=fo,
            stderr=fe,
        )
    assert code == 0, err.read_text()
    assert out.read_text().count(REPORT_TITLE) == 1
    assert len(json.loads(err.read_text())["results"]) == 1
    assert _names(tmp_path) == ["e.txt", "o.txt"]


def test_bench_backpressure_dev_stdout_and_the_file_it_is_redirected_to_is_refused(
    tmp_path: Path,
) -> None:
    # `--out-md /dev/stdout --out-json o.txt > o.txt`: the JSON's rename would
    # take the name away from the file stdout is writing.
    out, err = tmp_path / "o.txt", tmp_path / "e.txt"
    with open(out, "wb") as fo, open(err, "wb") as fe:
        code = _run_script(
            BACKPRESSURE_PY,
            *SMALL_RUN,
            *("--out-md", "/dev/stdout", "--out-json", "o.txt"),
            cwd=tmp_path,
            stdout=fo,
            stderr=fe,
        )
    assert code == 2
    assert "name the same file" in err.read_text()
    assert out.read_text() == ""


@pytest.mark.skipif(os.access("/dev", os.W_OK), reason="/dev is writable here (root)")
def test_bench_1000_doc_out_dev_stdout_is_refused_before_the_run(tmp_path: Path) -> None:
    # This script always writes a JSON beside `--out`, and `/dev/stdout.json`
    # cannot be created, so it stops before the run with exit 2, as it does for
    # `--out /dev/null`.
    out, err = tmp_path / "o.txt", tmp_path / "e.txt"
    with open(out, "wb") as fo, open(err, "wb") as fe:
        code = _run_script(
            BENCH_1000_PY, "--out", "/dev/stdout", cwd=tmp_path, stdout=fo, stderr=fe
        )
    assert code == 2
    assert "could not write report" in err.read_text()
    assert out.read_text() == "", "the benchmark ran"
    assert not stat.S_ISREG(os.lstat("/dev/stdout").st_mode)
    assert _names(tmp_path) == ["e.txt", "o.txt"]
