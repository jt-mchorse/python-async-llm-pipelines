"""A descriptor name whose number is too large is a refused write, not a traceback (#256).

Measured on `main` 3d6757b (macOS, Python 3.12): `check_writable`,
`atomic_write_text` and `same_file` raised `OverflowError` for `/dev/fd/N` with
N from `2147483648` up to 4300 digits, and `ValueError` from 4301 digits, where
`int()` itself refuses the conversion. A 4301-digit pid in `/proc/<pid>/fd/1`
was the same `ValueError`. Neither is an `OSError`, which is all the bench
scripts' write seams catch, so `bench_1000_doc.py --out /dev/fd/999999999999`
ended in a traceback at exit 1 where `--out /dev/fd/197` was the write error at
exit 2.

The behaviour these tests pin: a number no descriptor can have is refused as
`OSError(EBADF)` naming the path, by the pre-flight and by the writer alike.
Leading zeros are not part of the number, however many there are. A pid is
compared as text and never converted, so one that is not this process's stays
another process's descriptor and gets whatever error the kernel gives the name.

Nothing here opens a `/proc` path that exists, so every arm runs on macOS and
on Linux. The rows marked "control" passed before the change.
"""

from __future__ import annotations

import errno
import os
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
)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX descriptor names")

MAX_C_INT = 2**31 - 1
PID = str(os.getpid())

# The directories whose entries name THIS process's descriptors. Only the name
# is read for a number that is refused, so the `/proc` ones need no `/proc`.
OWN_FD_DIRS = ["/dev/fd", "/proc/self/fd", "/proc/thread-self/fd", f"/proc/{PID}/fd"]
OWN_FD_IDS = ["dev_fd", "proc_self", "proc_thread_self", "proc_own_pid"]

# (id, digits). None of these is a descriptor number.
TOO_LARGE = [
    ("one_past_the_largest_c_int", str(MAX_C_INT + 1)),
    ("ten_nines", "9" * 10),
    ("eleven_digits", "9" * 11),
    ("twelve_digits", "9" * 12),
    ("4300_digits", "9" * 4300),
    ("4301_digits", "9" * 4301),
    ("100000_digits", "1" * 100000),
    ("zeros_then_one_past_the_largest_c_int", "000" + str(MAX_C_INT + 1)),
    ("4301_zeros_then_twelve_digits", "0" * 4301 + "9" * 12),
]


def _attempt(fn, *args: object) -> tuple[str, int | None, object] | None:
    """What *fn* raised, as (type name, errno, filename); `None` if it returned.

    Every exception is caught, not only `OSError`, so that a `ValueError` or an
    `OverflowError` shows up in the assertion as what it is.
    """
    try:
        fn(*args)
    except Exception as e:
        return (type(e).__name__, getattr(e, "errno", None), getattr(e, "filename", None))
    return None


def _closed_descriptor() -> int:
    """A small number that is not an open descriptor in this process."""
    fd = os.open(os.devnull, os.O_WRONLY)
    os.close(fd)
    return fd


# --- the number, from the name alone -----------------------------------------


@pytest.mark.parametrize(
    ("digits", "fd"),
    [
        ("0", 0),
        ("7", 7),
        ("007", 7),
        ("000", 0),
        (str(MAX_C_INT), MAX_C_INT),
        ("00" + str(MAX_C_INT), MAX_C_INT),
    ],
)
@pytest.mark.parametrize("directory", OWN_FD_DIRS, ids=OWN_FD_IDS)
def test_control_a_number_a_descriptor_can_have_is_read_as_that_number(
    directory: str, digits: str, fd: int
) -> None:
    alias = _descriptor_alias(f"{directory}/{digits}")
    assert alias is not None
    assert _own_descriptor(alias) == fd


@pytest.mark.parametrize("zeros", [4301, 100000])
@pytest.mark.parametrize("directory", OWN_FD_DIRS, ids=OWN_FD_IDS)
def test_leading_zeros_of_any_length_are_not_part_of_the_number(directory: str, zeros: int) -> None:
    alias = _descriptor_alias(f"{directory}/{'0' * zeros}7")
    assert alias is not None
    assert _own_descriptor(alias) == 7
    alias = _descriptor_alias(f"{directory}/{'0' * zeros}")
    assert alias is not None
    assert _own_descriptor(alias) == 0


@pytest.mark.parametrize("digits", [d for _, d in TOO_LARGE], ids=[i for i, _ in TOO_LARGE])
@pytest.mark.parametrize("directory", OWN_FD_DIRS, ids=OWN_FD_IDS)
def test_a_number_no_descriptor_can_have_is_ours_and_names_no_descriptor(
    directory: str, digits: str
) -> None:
    # Still one of this process's names (not `None`, which would send it to the
    # open-by-name path), and not a number that could be open.
    alias = _descriptor_alias(f"{directory}/{digits}")
    assert alias is not None
    fd = _own_descriptor(alias)
    assert fd is not None
    assert fd < 0


# --- the pre-flight and the writer -------------------------------------------


@pytest.mark.parametrize("digits", [d for _, d in TOO_LARGE], ids=[i for i, _ in TOO_LARGE])
@pytest.mark.parametrize("directory", OWN_FD_DIRS, ids=OWN_FD_IDS)
def test_a_number_no_descriptor_can_have_is_refused_as_ebadf_naming_the_path(
    directory: str, digits: str
) -> None:
    name = f"{directory}/{digits}"
    refusal = ("OSError", errno.EBADF, name)
    assert _attempt(check_writable, name) == refusal
    assert _attempt(atomic_write_text, name, "text") == refusal


@pytest.mark.parametrize("directory", OWN_FD_DIRS, ids=OWN_FD_IDS)
def test_control_the_largest_c_int_is_refused_as_ebadf_naming_the_path(directory: str) -> None:
    # In range, so it reaches the kernel, which says it is not open.
    name = f"{directory}/{MAX_C_INT}"
    refusal = ("OSError", errno.EBADF, name)
    assert _attempt(check_writable, name) == refusal
    assert _attempt(atomic_write_text, name, "text") == refusal


@pytest.mark.parametrize("directory", OWN_FD_DIRS, ids=OWN_FD_IDS)
def test_control_a_closed_descriptor_in_range_is_refused_as_ebadf_naming_the_path(
    directory: str,
) -> None:
    name = f"{directory}/{_closed_descriptor()}"
    refusal = ("OSError", errno.EBADF, name)
    assert _attempt(check_writable, name) == refusal
    assert _attempt(atomic_write_text, name, "text") == refusal


@pytest.mark.parametrize(
    "digits",
    [str(MAX_C_INT), str(MAX_C_INT + 1), "9" * 12, "9" * 4300, "9" * 4301],
    ids=["control_largest_c_int", "one_past", "twelve_digits", "4300_digits", "4301_digits"],
)
def test_same_file_on_a_number_no_descriptor_can_have_is_an_oserror(
    tmp_path: Path, digits: str
) -> None:
    # The scripts call `same_file` inside the same `except OSError` as the
    # pre-flight. It reports what `os.fstat` reports for a descriptor that is
    # not open. The other file exists, so that it is not the one reported.
    name = f"/dev/fd/{digits}"
    other = tmp_path / "report.json"
    other.write_text("{}")
    for pair in ((name, other), (other, name)):
        outcome = _attempt(same_file, *pair)
        assert outcome is not None
        assert outcome[:2] == ("OSError", errno.EBADF)
    assert other.read_text() == "{}"


# Where the number sits: `{}` is the digits. The `/proc` ones need no `/proc`:
# `/proc/<this pid>/fd/N` is recognised from the name and written through a
# duplicate of descriptor N.
ZERO_LED_FORMS = {
    "dev_fd": "/dev/fd/{}",
    "control_proc_own_pid": f"/proc/{PID}/fd/{{}}",
    "control_proc_own_pid_after_two_zeros": f"/proc/00{PID}/fd/{{}}",
    "proc_own_pid_after_4301_zeros": f"/proc/{'0' * 4301}{PID}/fd/{{}}",
}


@pytest.mark.parametrize(
    "zeros", [0, 3, 4301, 100000], ids=["control_0", "control_3", "4301", "100000"]
)
@pytest.mark.parametrize("form", list(ZERO_LED_FORMS))
def test_an_open_descriptor_is_written_whatever_zeros_lead_its_number(
    tmp_path: Path, form: str, zeros: int
) -> None:
    out = tmp_path / "mine.txt"
    with open(out, "wb") as fh:
        fh.write(b"head\n")
        fh.flush()
        name = ZERO_LED_FORMS[form].format("0" * zeros + str(fh.fileno()))
        assert _attempt(check_writable, name) is None
        assert _attempt(atomic_write_text, name, "text\n") is None
        fh.write(b"tail\n")
    assert out.read_bytes() == b"head\ntext\ntail\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["mine.txt"]


# --- the pid ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("pid", "fd"),
    [
        (str(MAX_C_INT + 1), "1"),
        ("9" * 12, "1"),
        ("9" * 4300, "1"),
        ("9" * 4301, "1"),
        ("1" * 100000, "1"),
        ("9" * 4301, "9" * 4301),
        (PID + "0", "9" * 4301),
    ],
    ids=[
        "control_one_past_the_largest_c_int",
        "control_twelve_digits",
        "control_4300_digits",
        "4301_digits",
        "100000_digits",
        "4301_digits_and_a_4301_digit_fd",
        "control_another_pid_and_a_4301_digit_fd",
    ],
)
def test_a_pid_that_is_not_ours_is_another_processs_descriptor_and_an_oserror(
    tmp_path: Path, pid: str, fd: str
) -> None:
    # No such process, or a name too long for the kernel: which errno is the
    # platform's business. What is pinned is that it is an `OSError`, from the
    # pre-flight, the writer and `same_file` alike. (`same_file` returns False
    # for a name that merely does not exist.)
    name = f"/proc/{pid}/fd/{fd}"
    alias = _descriptor_alias(name)
    assert alias is not None
    assert _own_descriptor(alias) is None
    for outcome in (_attempt(check_writable, name), _attempt(atomic_write_text, name, "text")):
        assert outcome is not None
        kind, code, filename = outcome
        assert kind in ("OSError", "FileNotFoundError", "PermissionError"), outcome
        assert isinstance(code, int)
        assert filename == name
    outcome = _attempt(same_file, name, tmp_path / "report.json")
    assert outcome is None or outcome[0] in ("OSError", "FileNotFoundError", "PermissionError")


# --- the scripts -------------------------------------------------------------

SMALL_BP = ("--n", "12", "--queue-size", "4", "--consumer-ms", "0")
SMALL_1000 = ("--n", "20", "--concurrency", "4", "--batch-size", "2")

# (id, path, the errno the message must carry or None for "the platform's").
BAD_OUT = [
    ("control_closed_descriptor", "/dev/fd/197", errno.EBADF),
    ("control_largest_c_int", f"/dev/fd/{MAX_C_INT}", errno.EBADF),
    ("one_past_the_largest_c_int", f"/dev/fd/{MAX_C_INT + 1}", errno.EBADF),
    ("twelve_digits", "/dev/fd/999999999999", errno.EBADF),
    ("4300_digits", "/dev/fd/" + "9" * 4300, errno.EBADF),
    ("4301_digits", "/dev/fd/" + "9" * 4301, errno.EBADF),
    ("proc_self_twelve_digits", "/proc/self/fd/999999999999", errno.EBADF),
    ("proc_self_4301_digits", "/proc/self/fd/" + "9" * 4301, errno.EBADF),
    ("control_pid_of_4300_digits", "/proc/" + "9" * 4300 + "/fd/1", None),
    ("pid_of_4301_digits", "/proc/" + "9" * 4301 + "/fd/1", None),
]

# Every flag of the two scripts that takes an output path. `{}` is the path.
OUT_FLAGS = {
    "bench_1000_doc_out": (BENCH_1000_PY, *SMALL_1000, "--out", "{}"),
    "bench_backpressure_out_md": (BACKPRESSURE_PY, *SMALL_BP, "--out-md", "{}"),
    "bench_backpressure_out_md_beside_a_json_file": (
        *(BACKPRESSURE_PY, *SMALL_BP),
        *("--out-md", "{}", "--out-json", "r.json"),
    ),
    "bench_backpressure_out_json_beside_a_md_file": (
        *(BACKPRESSURE_PY, *SMALL_BP),
        *("--out-md", "r.md", "--out-json", "{}"),
    ),
}


@pytest.mark.parametrize(
    ("path", "code"), [(p, c) for _, p, c in BAD_OUT], ids=[i for i, _, _ in BAD_OUT]
)
@pytest.mark.parametrize("flags", list(OUT_FLAGS))
def test_a_script_given_such_a_path_exits_2_with_one_line_before_the_run(
    tmp_path: Path, flags: str, path: str, code: int | None
) -> None:
    # The commands from the issue, and the same paths through the other script.
    script, *args = OUT_FLAGS[flags]
    proc = subprocess.run(
        [sys.executable, str(script), *(str(a).replace("{}", path) for a in args)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert proc.returncode == 2, proc.stderr[-2000:]
    assert "Traceback" not in proc.stderr
    assert proc.stderr.count("\n") == 1, proc.stderr[-2000:]
    if code is None:
        assert proc.stderr.startswith("could not write report: [Errno ")
    else:
        assert (
            proc.stderr == f"could not write report: [Errno {code}] {os.strerror(code)}: {path!r}\n"
        )
    assert proc.stdout == "", "the benchmark ran"
    assert list(tmp_path.iterdir()) == []
