"""`atomic_write_text` writes straight through a device or FIFO (#250, #252).

Temp-file-plus-rename only makes sense for a regular file. Measured on `main`
31520dc: `atomic_write_text("/dev/null", "x")` and `check_writable("/dev/null")`
raised `PermissionError` naming `/dev/.null.<hex>.tmp` (the temp file cannot be
created in `/dev`), a symlink to `/dev/null` failed the same way, a FIFO was
replaced by a 5-byte regular file so its reader never saw the data, and
`bench_backpressure.py --out-md /dev/null` exited 2. `Path.write_text`, the
call the helper replaced, writes all of these.

Nothing here depends on the host beyond POSIX: `/dev/null` is a writable
character device and a FIFO delivers bytes to its reader on Linux and macOS
alike. The permission arms skip as root, which GitHub's runners are not.

No FIFO test can hang the suite. The read end is opened non-blocking in the
test's own thread before anything writes, so the writer's open cannot wait for
a reader, and the reader thread polls against a deadline and is joined with a
timeout. `check_writable` on a FIFO nobody reads runs in a thread with a join
timeout, since the regression it guards against is a blocking open.
"""

from __future__ import annotations

import errno
import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BENCH_PY = ROOT / "scripts" / "bench_backpressure.py"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from async_pipelines.io_utils import atomic_write_text, check_writable  # noqa: E402

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX device and FIFO nodes")

needs_fifo = pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="os.mkfifo is not available")
not_root = pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0,
    reason="root bypasses permission bits",
)

DEADLINE_S = 10.0
TEXT = "héllo\nsecond line\n"


class FifoReader:
    """Drains a FIFO in a thread, with a deadline; never blocks the caller."""

    def __init__(self, path: Path) -> None:
        # Non-blocking, so this open returns at once and every later
        # open-for-write of the FIFO finds a reader and returns at once too.
        self._fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        self._written = threading.Event()
        self._chunks: list[bytes] = []
        self._thread = threading.Thread(target=self._drain, daemon=True)
        self._thread.start()

    def _drain(self) -> None:
        deadline = time.monotonic() + DEADLINE_S
        while time.monotonic() < deadline:
            try:
                chunk = os.read(self._fd, 65536)
            except BlockingIOError:
                chunk = None  # a writer is connected and has sent nothing yet
            if chunk:
                self._chunks.append(chunk)
                continue
            # End of file only counts once the writer has returned: before any
            # writer connects, a non-blocking read reports end of file as well.
            if chunk == b"" and self._written.is_set():
                return
            time.sleep(0.005)

    def finish(self) -> bytes:
        """Call after the write returned; the bytes the reader received."""
        self._written.set()
        self._thread.join(DEADLINE_S + 5)
        alive = self._thread.is_alive()
        os.close(self._fd)
        assert not alive, "the FIFO reader thread did not finish"
        return b"".join(self._chunks)


@pytest.fixture
def fifo(tmp_path: Path) -> Path:
    path = tmp_path / "pipe"
    os.mkfifo(path)
    return path


def _is_fifo(path: Path) -> bool:
    return stat.S_ISFIFO(os.lstat(path).st_mode)


def _names(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.iterdir())


def _call_with_timeout(fn, *args) -> BaseException | None:  # type: ignore[no-untyped-def]
    """Run `fn(*args)` in a thread; fail instead of hanging if it blocks."""
    raised: list[BaseException] = []

    def run() -> None:
        try:
            fn(*args)
        except BaseException as e:  # noqa: BLE001 - handed back to the test
            raised.append(e)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(DEADLINE_S)
    assert not thread.is_alive(), f"{fn.__name__} blocked for {DEADLINE_S}s"
    return raised[0] if raised else None


# --- /dev/null ---------------------------------------------------------------


def test_dev_null_is_written_and_stays_a_device() -> None:
    assert stat.S_ISCHR(os.stat("/dev/null").st_mode)
    atomic_write_text("/dev/null", TEXT)
    assert stat.S_ISCHR(os.stat("/dev/null").st_mode)
    assert Path("/dev/null").read_bytes() == b""


def test_check_writable_passes_dev_null() -> None:
    check_writable("/dev/null")
    assert stat.S_ISCHR(os.stat("/dev/null").st_mode)


def test_symlink_to_dev_null_is_written_and_stays_a_link(tmp_path: Path) -> None:
    link = tmp_path / "discard.md"
    link.symlink_to("/dev/null")
    check_writable(link)
    atomic_write_text(link, TEXT)
    assert link.is_symlink()
    assert os.readlink(link) == "/dev/null"
    assert _names(tmp_path) == ["discard.md"]


# --- FIFO --------------------------------------------------------------------


@needs_fifo
def test_fifo_reader_receives_the_text_and_the_path_stays_a_fifo(fifo: Path) -> None:
    reader = FifoReader(fifo)
    try:
        atomic_write_text(fifo, TEXT)
    finally:
        received = reader.finish()
    assert received == TEXT.encode("utf-8")
    assert _is_fifo(fifo)
    assert _names(fifo.parent) == ["pipe"]


@needs_fifo
def test_fifo_behind_a_symlink_is_written_through(fifo: Path) -> None:
    link = fifo.parent / "out.md"
    link.symlink_to(fifo)
    reader = FifoReader(fifo)
    try:
        atomic_write_text(link, TEXT)
    finally:
        received = reader.finish()
    assert received == TEXT.encode("utf-8")
    assert link.is_symlink()
    assert _is_fifo(fifo)
    assert _names(fifo.parent) == ["out.md", "pipe"]


@needs_fifo
def test_fifo_gets_the_bytes_a_regular_file_gets_for_a_given_encoding(fifo: Path) -> None:
    # Same text layer on both paths: the requested encoding, default newlines.
    # latin-1, so the bytes differ from the UTF-8 default and carry no BOM
    # (Python's text layer leaves the BOM off a stream that cannot seek).
    regular = fifo.parent / "regular.txt"
    atomic_write_text(regular, TEXT, encoding="latin-1")
    reader = FifoReader(fifo)
    try:
        atomic_write_text(fifo, TEXT, encoding="latin-1")
    finally:
        received = reader.finish()
    assert received == regular.read_bytes() == TEXT.encode("latin-1")
    assert received != TEXT.encode("utf-8")


@needs_fifo
@not_root
def test_fifo_in_a_read_only_directory_is_written(tmp_path: Path) -> None:
    # Nothing is created beside the node, so the directory's write bit is not
    # needed: the same reason `/dev/null` works for a non-root user.
    locked = tmp_path / "locked"
    locked.mkdir()
    pipe = locked / "pipe"
    os.mkfifo(pipe)
    locked.chmod(0o555)
    try:
        assert _call_with_timeout(check_writable, pipe) is None
        reader = FifoReader(pipe)
        try:
            atomic_write_text(pipe, TEXT)
        finally:
            received = reader.finish()
        assert received == TEXT.encode("utf-8")
        assert _is_fifo(pipe)
        assert _names(locked) == ["pipe"]
    finally:
        locked.chmod(0o755)


@needs_fifo
def test_check_writable_passes_a_fifo_nobody_reads_without_opening_it(fifo: Path) -> None:
    # Opening a FIFO for writing blocks until a reader arrives. The pre-flight
    # must answer from the permission bits alone.
    assert _call_with_timeout(check_writable, fifo) is None
    assert _is_fifo(fifo)
    assert _names(fifo.parent) == ["pipe"]


@needs_fifo
@not_root
def test_check_writable_refuses_a_read_only_fifo_by_name(fifo: Path) -> None:
    fifo.chmod(0o444)
    raised = _call_with_timeout(check_writable, fifo)
    assert isinstance(raised, PermissionError)
    assert raised.errno == errno.EACCES
    assert raised.filename == str(fifo)
    assert _is_fifo(fifo)
    assert _names(fifo.parent) == ["pipe"]


@needs_fifo
@not_root
def test_writer_refuses_a_read_only_fifo_and_leaves_it_a_fifo(fifo: Path) -> None:
    fifo.chmod(0o444)
    raised = _call_with_timeout(atomic_write_text, fifo, TEXT)
    assert isinstance(raised, PermissionError)
    assert raised.errno == errno.EACCES
    assert _is_fifo(fifo)
    assert _names(fifo.parent) == ["pipe"]


# --- socket ------------------------------------------------------------------


@pytest.fixture
def unix_socket() -> Iterator[Path]:
    # A short directory of its own: a socket path is limited to about 100
    # bytes, which pytest's tmp_path can exceed on macOS.
    with tempfile.TemporaryDirectory(prefix="aw250-", dir="/tmp") as d:
        path = Path(d) / "s"
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            server.bind(str(path))
            yield path
        finally:
            server.close()


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="no UNIX sockets")
def test_socket_open_error_propagates_and_the_socket_is_left_alone(unix_socket: Path) -> None:
    # A socket cannot be opened as a file. The kernel's own error reaches the
    # caller (the number differs by platform), and the node is not replaced by
    # a regular file, which is what the rename did.
    with pytest.raises(OSError) as plain:  # noqa: PT011 - the errno is compared below
        unix_socket.write_text(TEXT)
    with pytest.raises(OSError) as ours:  # noqa: PT011 - the errno is compared below
        atomic_write_text(unix_socket, TEXT)
    assert ours.value.errno == plain.value.errno
    assert stat.S_ISSOCK(os.lstat(unix_socket).st_mode)
    assert _names(unix_socket.parent) == ["s"]


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="no UNIX sockets")
def test_check_writable_refuses_a_socket_with_the_error_the_writer_gets(
    unix_socket: Path,
) -> None:
    # #252: the pre-flight passed a socket and the writer then failed on it,
    # after the run. Both now raise the kernel's error for the open; the number
    # is the platform's (ENXIO on Linux, EOPNOTSUPP on macOS), so the two are
    # compared with each other and not with a constant.
    with pytest.raises(OSError) as checked:  # noqa: PT011 - compared below
        check_writable(unix_socket)
    with pytest.raises(OSError) as written:  # noqa: PT011 - compared below
        atomic_write_text(unix_socket, TEXT)
    assert type(checked.value) is type(written.value)
    assert checked.value.errno == written.value.errno
    assert checked.value.errno != errno.EACCES
    assert checked.value.filename == written.value.filename == str(unix_socket)
    assert stat.S_ISSOCK(os.lstat(unix_socket).st_mode)
    assert _names(unix_socket.parent) == ["s"]


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="no UNIX sockets")
def test_bench_backpressure_out_md_socket_is_refused_before_the_run(
    unix_socket: Path, tmp_path: Path
) -> None:
    out_json = tmp_path / "r.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(BENCH_PY),
            *("--n", "12", "--queue-size", "4", "--consumer-ms", "0"),
            *("--out-md", str(unix_socket), "--out-json", str(out_json)),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert proc.returncode == 2
    assert "could not write report" in proc.stderr
    assert str(unix_socket) in proc.stderr
    assert proc.stdout == "", "the benchmark ran before the socket was refused"
    assert _names(tmp_path) == []
    assert stat.S_ISSOCK(os.lstat(unix_socket).st_mode)


# --- controls: everything else behaves as before -----------------------------


def test_control_regular_file_is_replaced_by_rename(tmp_path: Path) -> None:
    target = tmp_path / "r.md"
    target.write_text("old\n")
    target.chmod(0o640)
    before = os.stat(target).st_ino
    # A hard link keeps the old inode alive so the new file cannot reuse its number.
    os.link(target, tmp_path / "keep")
    check_writable(target)
    atomic_write_text(target, TEXT)
    after = os.stat(target)
    assert target.read_bytes() == TEXT.encode("utf-8")
    assert after.st_ino != before, "a regular file is still written by temp file and rename"
    assert stat.S_IMODE(after.st_mode) == 0o640
    assert (tmp_path / "keep").read_text() == "old\n"
    assert _names(tmp_path) == ["keep", "r.md"]


def test_control_missing_target_is_created_with_its_parents(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b" / "new.md"
    atomic_write_text(target, TEXT)
    assert target.read_bytes() == TEXT.encode("utf-8")
    assert stat.S_ISREG(os.lstat(target).st_mode)
    assert _names(target.parent) == ["new.md"]


@not_root
def test_control_read_only_file_is_still_refused(tmp_path: Path) -> None:
    target = tmp_path / "frozen.md"
    target.write_text("old\n")
    target.chmod(0o444)
    try:
        for fn, args in ((check_writable, (target,)), (atomic_write_text, (target, TEXT))):
            with pytest.raises(PermissionError) as raised:
                fn(*args)
            assert raised.value.errno == errno.EACCES
        assert target.read_text() == "old\n"
        assert _names(tmp_path) == ["frozen.md"]
    finally:
        target.chmod(0o644)


def test_control_directory_is_still_refused(tmp_path: Path) -> None:
    target = tmp_path / "adir"
    target.mkdir()
    with pytest.raises(IsADirectoryError):
        check_writable(target)
    with pytest.raises(IsADirectoryError):
        atomic_write_text(target, TEXT)
    assert target.is_dir()
    assert _names(tmp_path) == ["adir"]
    assert _names(target) == []


@not_root
def test_control_unusable_parent_is_still_refused(tmp_path: Path) -> None:
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o555)
    try:
        for fn, args in (
            (check_writable, (locked / "new.md",)),
            (atomic_write_text, (locked / "new.md", TEXT)),
        ):
            with pytest.raises(PermissionError):
                fn(*args)
        assert _names(locked) == []
    finally:
        locked.chmod(0o755)


# --- the script --------------------------------------------------------------


def test_bench_backpressure_out_md_dev_null_exits_zero(tmp_path: Path) -> None:
    out_json = tmp_path / "r.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(BENCH_PY),
            *("--n", "12", "--queue-size", "4", "--consumer-ms", "0"),
            *("--out-md", "/dev/null", "--out-json", str(out_json)),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert "could not write report" not in proc.stderr
    assert "wrote /dev/null" in proc.stdout
    assert len(json.loads(out_json.read_text())["results"]) == 1
    assert stat.S_ISCHR(os.stat("/dev/null").st_mode)
    assert _names(tmp_path) == ["r.json"]
