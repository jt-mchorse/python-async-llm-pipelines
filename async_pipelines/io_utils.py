"""Atomic on-disk write helper.

The benchmark scripts in `scripts/` write artifacts (markdown rendered
into the README's "Benchmark Results" section, plus companion JSON
consumed by downstream plotting/aggregation tooling). `Path.write_text`
is not atomic: SIGINT/SIGTERM/disk-full/OOM between the implicit
`open(..., "w")` truncate and `close()` flush leaves the destination
zero-length or partial.

`atomic_write_text` writes to a sibling temp file in the destination's
parent directory, `fsync`s, then `os.replace`s. Same-directory
placement is load-bearing: it guarantees the rename is same-filesystem
so the POSIX rename can't fall back to a copy.

That is what it does for a regular file, existing or new. An existing
destination that is a device or a FIFO (`--out /dev/null`, a named pipe) is
written straight through instead, since a rename would fail or replace the
node (#250). So is a name for an open descriptor (`--out /dev/stdout`,
`/dev/fd/3`), whatever the descriptor is open on (#252). A directory, a
read-only file and a socket are refused.

Pattern mirrors the portfolio siblings:
- `rag_kit/io_utils.atomic_write_text` (rag-production-kit#44/#45)
- `eval_harness/io_utils.atomic_write_text` (llm-eval-harness#51, D-015)
- `emb_shootout/io_utils.atomic_write_text` (embedding-model-shootout#37, D-009)
- `prompt_regression/io.atomic_write_text` (prompt-regression-suite#40)
"""

from __future__ import annotations

import contextlib
import errno
import io
import os
import re
import secrets
import stat
import sys
from collections.abc import Iterator
from pathlib import Path

# Cap the target basename's contribution to the temp filename. The temp name is
# `.<base>.<random>.tmp`; the affixes add ~13-20 bytes, so prepending a full
# basename that is itself near NAME_MAX (255 on ext4/APFS) overflows the limit
# and the write fails with `OSError: [Errno 63] File name too long` — even though
# a plain `Path.write_text` of that same target succeeds (sibling of
# rag-production-kit#128 and mcp-server-cookbook#96). The base in the temp name
# is cosmetic (`ls`-ability); uniqueness comes from `_create_temp`'s random
# component, so truncating it is safe. Budget is in BYTES (NAME_MAX is a byte
# limit) and we trim on a char boundary so multibyte names are never split
# mid-codepoint.
_MAX_TEMP_BASE_BYTES = 200


def _name_bytes(base: str) -> int:
    """Length of *base* in the bytes the filesystem actually sees.

    `os.fsencode`, not `base.encode("utf-8")` (#104). Both halves of the
    comment above are true and the old implementation still counted the wrong
    bytes: NAME_MAX limits the bytes handed to the kernel, which is
    `os.fsencode` — `sys.getfilesystemencoding()` together with
    `sys.getfilesystemencodeerrors()`, i.e. `surrogateescape` on POSIX.

    That handler is why the distinction bites rather than being pedantry. A
    path byte that is not valid UTF-8 arrives in Python as a lone surrogate in
    `U+DC80..U+DCFF`, and strict `str.encode("utf-8")` refuses to encode it —
    so `_cap_base_for_temp` used to raise `UnicodeEncodeError` on a destination
    the OS can name, *before* reaching the length question. `sys.argv` decodes
    with the same handler, so `--out $'bench\\xff.md'` is enough.

    `UnicodeEncodeError` is a `ValueError`, so neither bench script's
    `except OSError` guard caught it — and both guards exist to prevent exactly
    what it produced. `bench_1000_doc.py`: "Without this guard it escaped
    `amain` as a raw traceback at exit 1 — the 'success' range — *after* the
    benchmark already ran". `bench_backpressure.py` carries the mirrored
    comment for `--out-md` / `--out-json`. Measured, both exited 1 with a
    traceback on a name carrying one non-UTF-8 byte.
    `benchmark.dump_benchmark_json` is library-public and calls
    `atomic_write_text` bare, so an embedding caller written against the
    `OSError` a plain `Path.write_text` of that target raises was exposed too.

    `os.fsencode` never raises: `surrogateescape` on POSIX, `surrogatepass` on
    Windows, so every `str` a `Path` can hold round-trips. For a name that is
    valid UTF-8 it returns exactly the old number, so the budget is unchanged
    for every name that worked before.
    """
    return len(os.fsencode(base))


def _cap_base_for_temp(base: str) -> str:
    if _name_bytes(base) <= _MAX_TEMP_BASE_BYTES:
        return base
    out = base
    while out and _name_bytes(out) > _MAX_TEMP_BASE_BYTES:
        out = out[:-1]
    return out


def atomic_write_text(path: str | Path, text: str, encoding: str = "utf-8") -> None:
    """Write *text* to *path* atomically.

    On success the destination contains exactly *text*. On any failure
    path (signal, disk-full, OOM during flush), the destination is
    either unchanged (overwrite case) or absent (new-file case) —
    never partial.

    Parent directories are created with `mkdir(parents=True,
    exist_ok=True)`.

    That contract is for a regular file, existing or not yet created. An
    existing target that is neither a regular file nor a directory -- a
    character device such as `/dev/null`, a FIFO -- is opened and written
    straight through, as `Path.write_text` writes it, with no temp file and no
    rename (#250). See `_is_special_target`. A socket takes that path too and
    the open fails, as it does for `Path.write_text`: a socket cannot be opened
    as a file. A directory is still refused, and so is a read-only file (#246).

    A name for an open descriptor (`/dev/stdout`, `/dev/fd/3`) is written
    through the descriptor, appended at its current position, whatever it is
    open on (#252). See `_descriptor_alias`. When the descriptor is one of this
    process's own, `sys.stdout` and `sys.stderr` are flushed first, so *text*
    follows what the process has already printed, whichever of its descriptors
    that went to (#254).
    """
    alias = _descriptor_alias(path)
    if alias is not None:
        fd = _open_descriptor_alias(path, alias)
        if _own_descriptor(alias) is not None:
            # After the open, so a descriptor that cannot be written raises
            # with nothing flushed; before the write, so the text follows what
            # the process has already printed (#254).
            _flush_standard_streams()
        # `closefd` is the default: the duplicate is closed, the descriptor
        # it was made from stays open for whoever owns it.
        with open(fd, "w", encoding=encoding) as out:
            out.write(text)
        return
    target = _resolve_symlinked_target(Path(path))
    # A read-only existing target is refused, as `Path.write_text` refuses it,
    # instead of being renamed over (#246). See `_refuse_unwritable_target`.
    _refuse_unwritable_target(target)
    if _is_special_target(target):
        # Same text layer as the temp path below: *encoding*, default newline.
        # One difference comes from Python, not from here: on a stream that
        # cannot seek (a FIFO) the text layer leaves off the BOM that utf-16,
        # utf-32 and utf-8-sig put at the start of a file, as it does for
        # `Path.write_text`.
        with open(target, "w", encoding=encoding) as out:
            out.write(text)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        fd, tmp_path = _create_temp(target)
        # `os.fdopen` owns *fd* from here: if it raises (unknown codec), `io.open`
        # has already closed it, and the `finally` below removes the temp file.
        with os.fdopen(fd, "w", encoding=encoding) as tmp:
            tmp.write(text)
            tmp.flush()
            os.fsync(tmp.fileno())
        _copy_existing_mode(target, tmp_path)
        os.replace(tmp_path, target)
        tmp_path = None
    finally:
        if tmp_path is not None:
            with contextlib.suppress(FileNotFoundError):
                tmp_path.unlink()


def check_writable(path: str | Path) -> None:
    """Raise the `OSError` `atomic_write_text(path, ...)` would, without writing (#167).

    The bench scripts translated an unwritable output path into a clean exit 2,
    but only once the benchmark had run -- ~45 s for `bench_1000_doc` at its
    defaults -- and `bench_1000_doc` replaced its markdown before it found the
    JSON path unwritable. This does what the writer does -- the same symlink
    resolution (#157), the same parent `mkdir`, the same exclusively-created
    temp file beside the target -- and removes the temp file, so a path passes
    exactly when the real write would get that far. An existing directory is
    refused too: the final `os.replace` onto it fails, and so is a read-only
    existing file, which the writer refuses before its temp file (#246). The
    preflight llm-eval-harness#287 and vector-search-at-scale#207 added.

    A device or FIFO is written straight through by the writer, with no temp
    file (#250), so for one of those the answer is the target's own write
    permission and the directory around it is not consulted: `/dev/null` passes
    though nothing can be created in `/dev`. Neither is opened, so a FIFO with
    no reader does not block here.

    A socket is refused (#252). The writer opens it like a device and the open
    fails, so passing it here cost the whole benchmark before the exit 2. The
    error is the kernel's own, from the same open (`ENXIO` on Linux,
    `EOPNOTSUPP` on macOS); that open cannot block and cannot succeed.

    A name for an open descriptor (`/dev/stdout`, `/dev/fd/3`) passes when the
    writer could write to that descriptor: it is open, and open for writing
    (#252). See `_descriptor_alias`.
    """
    alias = _descriptor_alias(path)
    if alias is not None:
        if _own_descriptor(alias) is not None:
            os.close(_open_descriptor_alias(path, alias))
        elif not os.access(path, os.W_OK):
            # Another process's descriptor: not opened, since the writer's open
            # truncates. `os.stat` first so a missing one says so.
            os.stat(path)
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), os.fspath(path))
        return
    target = _resolve_symlinked_target(Path(path))
    if target.is_dir():
        raise IsADirectoryError(21, "Is a directory", str(target))
    # The writer's own check, so a 0444 output fails here and not after the run.
    # Its `os.stat` is what `_copy_existing_mode` stats: a link loop raises here.
    _refuse_unwritable_target(target)
    if _is_special_target(target):
        if stat.S_ISSOCK(os.stat(target).st_mode):
            os.close(os.open(target, os.O_WRONLY))
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = _create_temp(target)
    os.close(fd)
    tmp_path.unlink()


def same_file(a: str | Path, b: str | Path) -> bool:
    """Whether writing *a* and writing *b* would write one file (#188, #220, #234).

    `realpath` covers `./`, `..` and symlinks, existing or dangling, and
    `samefile` covers an existing alias it cannot see (a hard link, or a name
    that differs only in case or Unicode normalization on a filesystem that
    ignores the difference, which is macOS's default). The bench scripts ran
    `samefile` only when *both* files existed, so on a fresh output directory
    `Report.md` and `report.md` compared as different, both writes landed in one
    file, and the JSON replaced the report at exit 0 (#234). Whether two absent
    names alias is the filesystem's rule, not a string comparison, so it is
    asked: *a* is created exclusively, *b* is checked, and *a* is removed. If
    only one of them exists they cannot be one file. Call after `check_writable`
    on both, which creates the parent directories.

    A name for an open descriptor (`/dev/stdout`, `/dev/fd/3`) is compared by
    what the descriptor is open on (#252): its `realpath` is the redirect's
    target on Linux and can be a name that does not exist (`pipe:[N]`), which
    the create-and-check step above then tried to create. So `/dev/stdout`
    twice is one file, `/dev/stdout` and `/dev/stderr` are one file when both
    lead to the same terminal or the same redirect target and two when they do
    not, and `/dev/stdout` is the same file as `out.md` under `> out.md`.
    """
    alias_a, alias_b = _descriptor_alias(a), _descriptor_alias(b)
    if alias_a is not None or alias_b is not None:
        try:
            return os.path.samestat(_stat_through(a, alias_a), _stat_through(b, alias_b))
        except FileNotFoundError:
            # The other path is a file that does not exist yet.
            return False
    ra, rb = os.path.realpath(a), os.path.realpath(b)
    if ra == rb:
        return True
    a_exists, b_exists = os.path.exists(ra), os.path.exists(rb)
    if a_exists and b_exists:
        return os.path.samefile(ra, rb)
    if a_exists or b_exists:
        return False
    fd = os.open(ra, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        return os.path.exists(rb) and os.path.samefile(ra, rb)
    finally:
        os.unlink(ra)


def sibling_path(path: str | Path, own: str, other: str) -> Path:
    """The `other`-suffixed file that belongs beside *path* (#118, #238, #244, #248).

    Swap the suffix when it is *path*'s own (`bp.md` -> `bp.json`), append
    otherwise (`run.a` -> `run.a.json`), so two runs with different suffixes do
    not share a sibling (#118). Appending to the name rather than calling
    `with_name` keeps a path like `..` from raising; `check_writable` refuses it
    as a directory.

    A suffix that is *own* in another case (`.MD`) is the filesystem's call,
    not a string comparison's. On macOS's default filesystem
    `docs/backpressure.MD` *is* the committed `backpressure.md`, so appending
    (`backpressure.MD.json`) rewrote the report and left the committed JSON
    from another run, at exit 0 (#244). On a case-sensitive one it is a new
    file, so swapping -- #245 lowered the suffix everywhere -- pointed the
    derived JSON at the committed `backpressure.json` and rewrote that instead
    (#248). So the suffix is swapped only when `same_file` says *path* aliases
    `path.with_suffix(own)`, which keeps the pair together where it is one
    pair, and appended otherwise, which touches nothing committed. With no
    parent directory yet nothing there can be committed, so it appends; a probe
    that fails appends too, and `check_writable` reports the error.

    A descriptor name gets no special treatment (#252): `/dev/stdout` derives
    `/dev/stdout.json`, which is an ordinary path in `/dev` that
    `check_writable` refuses before the run, as it does for `/dev/null.json`.
    One stream cannot hold two artifacts, so there is no better sibling.
    """
    p = Path(path)
    if p.suffix == own:
        return p.with_suffix(other)
    if p.suffix.lower() == own.lower() and _aliases(p, p.with_suffix(own)):
        return p.with_suffix(other)
    return p.parent / (p.name + other)


def _aliases(a: Path, b: Path) -> bool:
    """`same_file(a, b)` when *a*'s directory exists; `False` otherwise or on error."""
    if not a.parent.is_dir():
        return False
    try:
        return same_file(a, b)
    except OSError:
        return False


def display_path(path: str | Path) -> str:
    """*path* as text any UTF-8 stream can print, e.g. a "wrote <path>" line (#186).

    A name byte that is not valid UTF-8 reaches Python as a lone surrogate
    (`surrogateescape`, see `_name_bytes`), and printing it raises
    `UnicodeEncodeError` unless `sys.stdout`'s error handler happens to be
    `surrogateescape` -- true for the C / C.UTF-8 locale CI runs in, false for
    `en_US.UTF-8` and every other UTF-8 locale. The bench scripts printed the
    path between their two writes, so a name the write had just accepted ended
    the run at exit 1 with the markdown written and no JSON.

    The undecodable bytes are shown as `\\xff`, the shell's own `$'...'`
    spelling; a name that is valid UTF-8 comes back unchanged.
    """
    return os.fsencode(path).decode("utf-8", "backslashreplace")


#: The codec error handlers under which a write to a text stream can raise.
_RAISING_ERROR_HANDLERS = frozenset({"strict", "surrogateescape", "surrogatepass"})


def tolerate_unencodable(stream: object) -> None:
    """Make *stream* print what its encoding lacks as `\\uXXXX`, not raise (#259).

    `display_path` (#186) covers one line and one encoding. The bench scripts
    also print a report body, progress lines and `--help` text holding `→`,
    `·`, `×` and `—`, and a stdout that is ASCII or Latin-1
    (`PYTHONIOENCODING=ascii`, `LC_ALL=en_US.ISO8859-1`) raised
    `UnicodeEncodeError` on the first of them: a traceback at exit 1 after the
    benchmark had run, with the markdown written and no JSON. That error is a
    `ValueError`, so the scripts' `except OSError` never saw it.

    Only a handler that can raise is replaced, so an operator's own
    `PYTHONIOENCODING=ascii:replace` is kept, and text the stream can encode
    is printed exactly as before. `sys.stderr` needs no call: Python opens it
    with `backslashreplace` whatever the locale. A stream with no
    `reconfigure` (None, a `StringIO`) or one that refuses it is left alone.
    """
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is None or getattr(stream, "errors", None) not in _RAISING_ERROR_HANDLERS:
        return
    with contextlib.suppress(ValueError, OSError):  # closed or detached
        reconfigure(errors="backslashreplace")


class _DiscardingStream(io.TextIOBase):
    """A text stream that accepts every write and keeps none of it."""

    def writable(self) -> bool:
        return True

    def write(self, s: str) -> int:
        return len(s)


@contextlib.contextmanager
def standing_in_for_a_missing_stderr() -> Iterator[None]:
    """Give the block a stderr to write to when the process has none (#262).

    Python sets `sys.stderr` to `None` when descriptor 2 is closed at start-up
    (`2>&-`, some cron wrappers and daemons). `print(..., file=None)` writes to
    `sys.stdout`, and that is what every `print(..., file=sys.stderr)` in the
    bench scripts and every `argparse` usage error then is. Measured here:
    `bench_backpressure.py --n 0 2>&-` put its error line on stdout and
    `--bogus` put the usage block there, both at the same exit 2, so a wrapper
    that keeps stdout as the artifact found a diagnostic in it. Handled around
    the whole of an entry point's `main`, so a stderr write added later is
    covered without anyone remembering to guard it.

    Two things are put in place for the block, and both are undone when it
    ends, so a program that calls `main()` in process finds `sys.stderr` and
    descriptor 2 as it left them:

    - `sys.stderr`, when it is `None`, is a stream that discards what it is
      given. With no stderr there is nowhere to deliver a diagnostic; stdout,
      the files written and the exit code are what they would have been.
    - Descriptor 2, when it is closed, is opened on the null device. The
      operating system hands out the lowest free number, and in these scripts
      the next thing opened is the asyncio event loop's selector: measured
      on macOS, the loop's kqueue was descriptor 2 for the whole run (the
      report's temp file was descriptor 5). So `--out-md /dev/stderr`, a
      discard under `2>/dev/null`, was a write to the selector: `could not
      write report: [Errno 6] Device not configured`, exit 2 and no JSON where
      the other mode exits 0. Anything else writing to descriptor 2 by number
      (C code, `faulthandler`, a child process that inherits it) would have
      reached the selector too. If the null device cannot be opened the block
      runs without it.

    A stderr that exists is left alone, whatever it is. So is a descriptor 2
    that is open, even when `sys.stderr` is `None`. Usable as a decorator.
    """
    occupied = _occupy_closed_descriptor_2()
    replaced = sys.stderr is None
    if replaced:
        sys.stderr = _DiscardingStream()
    try:
        yield
    finally:
        if replaced:
            sys.stderr = None
        if occupied is not None:
            _release_descriptor_2(occupied)


_STDERR_FD = 2


def _occupy_closed_descriptor_2() -> tuple[int, int] | None:
    """Open the null device on descriptor 2 if it is closed.

    Returns the `(st_dev, st_ino)` of what was opened, or `None` if
    descriptor 2 was already open or the null device could not be put there.
    """
    try:
        os.fstat(_STDERR_FD)
    except OSError as e:
        if e.errno != errno.EBADF:
            return None
    else:
        return None
    try:
        fd = os.open(os.devnull, os.O_WRONLY)
    except OSError:
        return None
    try:
        if fd != _STDERR_FD:
            # Descriptor 0 or 1 was closed as well and `os.open` returned that
            # one; `dup2` leaves the copy inheritable, as a stderr is.
            try:
                os.dup2(fd, _STDERR_FD)
            finally:
                os.close(fd)
        else:
            os.set_inheritable(_STDERR_FD, True)
        st = os.fstat(_STDERR_FD)
    except OSError:
        return None
    return (st.st_dev, st.st_ino)


def _release_descriptor_2(occupied: tuple[int, int]) -> None:
    """Close descriptor 2 again if it is still what `_occupy_closed_descriptor_2` opened.

    The block may have pointed descriptor 2 somewhere else in the meantime;
    that descriptor is not this function's to close.
    """
    try:
        st = os.fstat(_STDERR_FD)
    except OSError:
        return
    if (st.st_dev, st.st_ino) == occupied:
        with contextlib.suppress(OSError):
            os.close(_STDERR_FD)


# File mode (#124, portfolio-ops#81). This helper used to create its temp file
# with `tempfile.NamedTemporaryFile`, which always opens 0600 regardless of the
# umask, and `os.replace` carries the temp file's mode onto the target. So every
# file it wrote was owner-only, and an overwrite of an existing 0644 file
# demoted it to 0600 — neither of which the `Path.write_text` it replaced did.
# The temp file is now opened with mode 0o666 so the KERNEL applies the umask
# (reading the umask via `os.umask(0); os.umask(old)` would briefly set a
# process-wide umask of 0 for every other thread), and an existing target's
# mode is copied onto the temp file before the rename.
_TEMP_ATTEMPTS = 100


def _create_temp(target: Path) -> tuple[int, Path]:
    """Exclusively create `.<capped-base>.<random>.tmp` beside *target*.

    Same name shape and random-component length (8 chars) as the
    `NamedTemporaryFile` it replaces, so `_MAX_TEMP_BASE_BYTES` budgets it
    unchanged. `O_EXCL` gives the same no-clobber guarantee; a collision just
    draws another name.
    """
    prefix = f".{_cap_base_for_temp(target.name)}."
    for _ in range(_TEMP_ATTEMPTS):
        candidate = target.parent / f"{prefix}{secrets.token_hex(4)}.tmp"
        try:
            fd = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
        except FileExistsError:
            continue
        return fd, candidate
    raise FileExistsError(f"could not create a unique temp file beside {target}")


def _resolve_symlinked_target(target: Path) -> Path:
    """The file a write to *target* lands in: through a symlink, as `Path.write_text` does (#157).

    `os.replace` renames onto the LINK, not the file it points at. Writing to a
    symlinked destination therefore turned the link into a regular file and left
    the linked file holding its old contents, while `Path.write_text` -- the
    call this helper replaced, and whose behaviour #124 restored for file mode --
    writes through it. `_copy_existing_mode` already followed the link (`os.stat`),
    so the helper copied the linked file's mode onto a file that then replaced
    the link instead.

    Resolving here also puts the temp file beside the RESOLVED file, which keeps
    the rename on one filesystem when the link points to another one. A dangling
    link resolves to the path it names, which the write then creates, as
    `Path.write_text` would. A plain path is returned unchanged.
    """
    if not target.is_symlink():
        return target
    return Path(os.path.realpath(target))


def _refuse_unwritable_target(target: Path) -> None:
    """Raise `PermissionError` if *target* exists and cannot be written (#246).

    `os.replace` swaps the directory ENTRY, so only the directory's write bit is
    checked and the target's own is never consulted: a `chmod 444` output was
    silently rewritten, mode still 0444. `Path.write_text`, the call this helper
    replaced, opens the file for writing and fails with `EACCES`, and the bench
    scripts' write seams name "a read-only filesystem" among the unwritable
    outputs they turn into exit 2. Raising the same error here, before the temp
    file exists, keeps that contract and leaves nothing behind.

    `os.access` asks the kernel the same question the open would, so root (which
    `Path.write_text` lets through) still writes. The `os.stat` first keeps a
    missing target -- the create case -- out of the check, and lets a link loop
    raise its own `ELOOP` rather than a misleading `EACCES`. Like
    `Path.write_text`, this is a check at open time, not a lock: a `chmod`
    racing the write is not covered. Port of prompt-regression-suite#318.
    """
    try:
        os.stat(target)
    except FileNotFoundError:
        return
    if not os.access(target, os.W_OK):
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(target))


def _is_special_target(target: Path) -> bool:
    """Whether *target* exists and is neither a regular file nor a directory (#250).

    Temp-file-plus-rename is only meaningful for a regular file. For a
    character device it cannot work at all: the temp file has to be created in
    the device's directory, so `/dev/null` failed with an error naming
    `/dev/.null.<random>.tmp`, where `Path.write_text` just writes. For a FIFO
    it works and does the wrong thing: the rename replaced the pipe with a
    regular file, so the process reading the pipe waited forever on a name that
    no longer led to it. The symlink fix (#157) and the read-only fix (#246)
    each restored `Path.write_text`'s behaviour for one kind of existing
    target; this is the kind neither covered. Atomicity has no meaning for a
    device or a pipe, so nothing is lost by writing through.

    Called after `_resolve_symlinked_target`, so a link to `/dev/null` is seen
    as the device, and after `_refuse_unwritable_target`, whose `os.stat` has
    already let every error but a missing target propagate. A missing target
    is the create case and a directory keeps its refusal: both answer `False`.
    """
    try:
        mode = os.stat(target).st_mode
    except FileNotFoundError:
        return False
    return not stat.S_ISREG(mode) and not stat.S_ISDIR(mode)


# Names for an open descriptor (#252). `/dev/stdout` and its two siblings,
# `/dev/fd/N` (macOS's fdescfs; a link to `/proc/self/fd` on Linux), and Linux's
# `/proc/self/fd/N`, `/proc/thread-self/fd/N` and `/proc/<pid>/fd/N`.
_STD_STREAMS = {"/dev/stdin": 0, "/dev/stdout": 1, "/dev/stderr": 2}
_FD_ENTRY = re.compile(r"/(?:dev|proc/(?P<owner>self|thread-self|[0-9]+))/fd/(?P<fd>[0-9]+)")
_MAX_LINK_HOPS = 40

# A descriptor is a C `int`: the largest is `2**31 - 1`, which has ten digits.
# A longer run of digits in a descriptor name is never handed to `int()`, which
# raises `ValueError` past 4300 digits, and a number above the largest is never
# handed to `fcntl` or `os.dup`, which raise `OverflowError` (#256). Both are
# `_NO_DESCRIPTOR` instead. See `_descriptor_number`.
_MAX_DESCRIPTOR = 2**31 - 1
_MAX_DESCRIPTOR_DIGITS = 10
_NO_DESCRIPTOR = -1


def _descriptor_alias(path: str | Path) -> str | None:
    """The descriptor name *path* is or links to, e.g. `/dev/fd/1`; `None` if it is not one (#252).

    Such a name does not lead to a file of its own: it leads to whatever the
    descriptor is open on. Everything else in this module starts from
    `realpath` or `os.stat`, and both look straight through it. With stdout
    redirected to a file, `/dev/stdout` stats as a regular file, so the write
    went to temp-file-plus-rename: on macOS the temp file was attempted inside
    `/dev/fd` (`No such file or directory: '/dev/fd/.1.<hex>.tmp'`, exit 2,
    while `| cat` worked because a pipe is not a regular file); on Linux
    `realpath` is the redirect's target itself, so the rename would swap a new
    file in under the shell's open descriptor. With stdout piped, Linux's
    `realpath` is `/proc/<pid>/fd/pipe:[N]`, which does not exist.

    So the question is asked of the NAME, before anything resolves it: *path*
    itself, then each symlink target in turn, so `out.md -> /dev/stdout` and
    macOS's own `/dev/stdout -> fd/1` are both seen. Each hop is looked at as
    written and with its directory resolved, which covers a link to the
    `/dev/fd` directory. The patterns are anchored at the root, so a file
    named `fd/1` anywhere else is not matched.
    """
    hop = os.path.abspath(os.fspath(path))
    for _ in range(_MAX_LINK_HOPS):
        head, name = os.path.split(hop)
        for form in (hop, os.path.join(os.path.realpath(head), name)):
            if form in _STD_STREAMS or _FD_ENTRY.fullmatch(form):
                return form
        try:
            link = os.readlink(hop)
        except (OSError, ValueError):
            return None
        # Relative to the directory the link is really in, so a `..` in the
        # link text is not applied to a symlinked directory's own name.
        hop = os.path.normpath(os.path.join(os.path.realpath(head), link))
    return None


def _descriptor_number(digits: str) -> int:
    """The descriptor number a run of *digits* in a descriptor name spells (#256).

    Leading zeros do not count, as they do not for `int()`: `/dev/fd/01` is
    descriptor 1. A number no descriptor can have is `_NO_DESCRIPTOR`: one
    with more than `_MAX_DESCRIPTOR_DIGITS` digits after the zeros, whatever
    its length, and a ten-digit one above `_MAX_DESCRIPTOR`. Neither
    `ValueError` nor `OverflowError` is an `OSError`, which is all the bench
    scripts' write seams catch, so `--out /dev/fd/999999999999` and `--out
    /dev/fd/<4301 digits>` were tracebacks at exit 1 where `/dev/fd/197` was
    the write error at exit 2.
    """
    significant = digits.lstrip("0")
    if len(significant) > _MAX_DESCRIPTOR_DIGITS:
        return _NO_DESCRIPTOR
    number = int(significant or "0")
    return number if number <= _MAX_DESCRIPTOR else _NO_DESCRIPTOR


def _own_descriptor(alias: str) -> int | None:
    """The descriptor number *alias* names in THIS process; `None` for another process's.

    A number too large to be a descriptor is still a name for one of ours, and
    comes back as `_NO_DESCRIPTOR`, which `_open_descriptor_alias` refuses as
    it refuses a closed one (#256). The owner is compared with this process's
    pid as text, leading zeros aside, so a pid of any length is never
    converted either; one that is not ours stays on the open-by-name path and
    gets the kernel's own error.
    """
    if alias in _STD_STREAMS:
        return _STD_STREAMS[alias]
    match = _FD_ENTRY.fullmatch(alias)
    assert match is not None, alias
    owner = match["owner"]
    if owner in (None, "self", "thread-self") or owner.lstrip("0") == str(os.getpid()):
        return _descriptor_number(match["fd"])
    return None


def _open_descriptor_alias(path: str | Path, alias: str) -> int:
    """A descriptor to write *path* through; the caller closes it (#252).

    For one of this process's own descriptors that is a DUPLICATE of it, not a
    fresh open of the name. The two are the same thing on macOS, where opening
    `/dev/fd/N` duplicates descriptor N. On Linux a fresh open of
    `/proc/self/fd/N` is a second, independent open of the file: `open(..,
    "w")` truncates it, which under `>> log` deletes the lines already in the
    log, and it starts at offset 0 while descriptor N keeps its own offset, so
    under `> out` whatever the process prints next overwrites the start of the
    text. A duplicate shares the offset and the append flag, so on both
    systems the text lands where the next write to the descriptor would have
    (`atomic_write_text` flushes `sys.stdout` and `sys.stderr` first, see
    `_flush_standard_streams`, so that includes the next `print`), and it also
    works when the descriptor is a socket, which Linux refuses to reopen.

    A descriptor that is closed, or open for reading only (`/dev/stdin` fed
    from a file), raises `EBADF` naming *path*, and so does a number too large
    to be a descriptor at all (`_NO_DESCRIPTOR`, #256). The check is made
    here, before anything is written, so `check_writable` (which calls this
    and closes the result) and the writer cannot disagree.

    Another process's descriptor (`/proc/<pid>/fd/N`) cannot be duplicated, so
    it is opened by name and truncated, as `Path.write_text` opens it.
    """
    fd = _own_descriptor(alias)
    if fd is None:
        return os.open(path, os.O_WRONLY | os.O_TRUNC)
    import fcntl  # POSIX only, and so is every name `_descriptor_alias` matches

    try:
        # Asked first: `fcntl` answers a negative number with a `ValueError`,
        # where the kernel's answer for it is the `EBADF` raised here.
        if fd == _NO_DESCRIPTOR:
            raise OSError(errno.EBADF, os.strerror(errno.EBADF))
        if fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDONLY:
            raise OSError(errno.EBADF, os.strerror(errno.EBADF))
        return os.dup(fd)
    except OSError as e:
        raise OSError(e.errno, e.strerror, os.fspath(path)) from None


def _flush_standard_streams() -> None:
    """Flush what this process has printed, before a write to one of its own descriptors (#252, #254).

    Redirected to a file or a pipe, `sys.stdout` holds what was printed in a
    buffer until it fills or the process exits. Text written straight to the
    descriptor would then land BEFORE lines printed earlier: the bench scripts
    print one line per cell and then write the report, and the report came out
    ahead of them.

    Both streams are flushed, whichever descriptor the write goes to. This
    used to flush a stream only when its own descriptor number was the
    target's, which compares numbers and not what they are open on: under
    `2>&1` descriptor 2 leads where descriptor 1 leads, and so does descriptor
    3 under `3>&1`, so `--out-md /dev/stderr` and `--out-md /dev/fd/3` still
    put the report ahead of the lines already printed to stdout (#254). A
    flush sends a stream's buffered text to that stream's own destination and
    nowhere else, so when the target leads somewhere different it changes
    nothing a reader can see: the lines arrive in their own file, in order, a
    little sooner.

    `sys.__stdout__` and `sys.__stderr__` are flushed as well: a caller that
    printed and then replaced `sys.stdout` (`contextlib.redirect_stdout`)
    left that text in the original stream's buffer, and the replacement
    usually has no descriptor at all.

    A stream that is `None` (the descriptor was closed at start-up, or
    `pythonw`), closed, detached, or a replacement with no `flush` is skipped,
    and so is one whose flush fails: none of those is a failure of the write
    the caller asked for, which reports its own error.
    """
    seen: set[int] = set()
    for stream in (sys.stdout, sys.stderr, sys.__stdout__, sys.__stderr__):
        if stream is None or id(stream) in seen:
            continue
        seen.add(id(stream))
        with contextlib.suppress(AttributeError, OSError, ValueError):
            stream.flush()


def _stat_through(path: str | Path, alias: str | None) -> os.stat_result:
    """What a write to *path* lands in: the open descriptor for an alias of our own.

    `os.fstat` answers `_NO_DESCRIPTOR` with `EBADF`, as it answers a closed one.
    """
    fd = _own_descriptor(alias) if alias is not None else None
    return os.stat(path) if fd is None else os.fstat(fd)


def _copy_existing_mode(target: Path, tmp_path: Path) -> None:
    """Give *tmp_path* the permission bits of *target*, if *target* exists."""
    try:
        mode = stat.S_IMODE(os.stat(target).st_mode)
    except FileNotFoundError:
        return
    os.chmod(tmp_path, mode)
