"""Streaming Parquet ZSTD and DuckDB I/O boundary with TOCTOU-resistant confinement."""

from __future__ import annotations

import errno
import os
import stat
import tempfile
from pathlib import Path

import duckdb
import polars as pl

from llmops_engine.domain.result import Err, IOErrorInfo, Ok, Result

_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)


def _check_symlinks_under_base(path: Path, base_dir: Path | None) -> IOErrorInfo | None:
    if path.is_symlink():
        return IOErrorInfo(path=str(path), reason="Symlink paths are not allowed")
    if base_dir is None:
        for parent in path.parents:
            if parent.is_symlink():
                return IOErrorInfo(path=str(parent), reason="Symlink ancestor is not allowed")
        return None
    if base_dir.is_symlink():
        return IOErrorInfo(path=str(base_dir), reason="Symlink base directory is not allowed")
    for parent in path.parents:
        if parent == base_dir:
            break
        if parent.is_symlink():
            return IOErrorInfo(path=str(parent), reason="Symlink ancestor is not allowed")
    return None


def _validate_path(path: Path, base_dir: Path | None) -> IOErrorInfo | None:
    sym_err = _check_symlinks_under_base(path, base_dir)
    if sym_err is not None:
        return sym_err
    if base_dir is not None:
        resolved_base = base_dir.resolve()
        resolved_target = path.resolve()
        if not resolved_target.is_relative_to(resolved_base):
            return IOErrorInfo(path=str(path), reason="Path escapes allowed base directory")
    return None


def _step_dir_fd(cur_fd: int, part: str, create: bool) -> int:
    if create:
        try:
            os.mkdir(part, 0o755, dir_fd=cur_fd)
        except FileExistsError:
            pass
    return os.open(part, os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW, dir_fd=cur_fd)


def _open_dir_nofollow(target_dir: Path, base_dir: Path | None, create: bool) -> int:
    if base_dir is not None:
        if create and not base_dir.exists():
            base_dir.mkdir(parents=True, exist_ok=True)
        root = base_dir.resolve()
        rel_parts = target_dir.resolve().relative_to(root).parts
        cur_fd = os.open(root, os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW)
    else:
        if create and not target_dir.exists():
            target_dir.mkdir(parents=True, exist_ok=True)
        anchor = Path(target_dir.anchor or ".")
        rel_parts = target_dir.parts[1:] if target_dir.anchor else target_dir.parts
        cur_fd = os.open(anchor, os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW)

    for part in rel_parts:
        try:
            next_fd = _step_dir_fd(cur_fd, part, create)
        finally:
            os.close(cur_fd)
        cur_fd = next_fd
    return cur_fd


def scan_parquet(path: Path, base_dir: Path | None = None) -> Result[pl.LazyFrame, IOErrorInfo]:
    """Read a Parquet regular file safely without symlinks or check-to-use races."""
    err_info = _validate_path(path, base_dir)
    if err_info is not None:
        return Err(err_info)
    try:
        dir_fd = _open_dir_nofollow(path.parent, base_dir, create=False)
    except OSError as exc:
        msg = "Symlink paths are not allowed" if exc.errno == errno.ELOOP else "Path does not exist"
        return Err(IOErrorInfo(path=str(path), reason=msg))

    try:
        fd = os.open(path.name, os.O_RDONLY | _O_NOFOLLOW, dir_fd=dir_fd)
    except OSError as exc:
        os.close(dir_fd)
        msg = "Symlink paths are not allowed" if exc.errno == errno.ELOOP else "Path does not exist"
        return Err(IOErrorInfo(path=str(path), reason=msg))

    os.close(dir_fd)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            os.close(fd)
            return Err(IOErrorInfo(path=str(path), reason="Target is not a regular file"))
        with os.fdopen(fd, "rb") as fh:
            return Ok(pl.read_parquet(fh).lazy())
    except OSError as exc:
        return Err(IOErrorInfo(path=str(path), reason=str(exc)))


def sink_parquet(
    lf: pl.LazyFrame,
    path: Path,
    base_dir: Path | None = None,
) -> Result[Path, IOErrorInfo]:
    """Stream a LazyFrame to Parquet ZSTD atomically inside an O_NOFOLLOW-pinned directory."""
    err_info = _validate_path(path, base_dir)
    if err_info is not None:
        return Err(err_info)
    try:
        dir_fd = _open_dir_nofollow(path.parent, base_dir, create=True)
    except OSError as exc:
        return Err(IOErrorInfo(path=str(path), reason=str(exc)))

    tmp_path: Path | None = None
    try:
        resolved_parent = path.parent.resolve()
        with tempfile.NamedTemporaryFile(
            dir=resolved_parent,
            prefix=".sink_",
            suffix=".parquet",
            delete=False,
        ) as tmp:
            tmp_path = Path(tmp.name)
        lf.sink_parquet(tmp_path, compression="zstd")
        os.replace(tmp_path.name, path.name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        return Ok(path)
    except OSError as exc:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        return Err(IOErrorInfo(path=str(path), reason=str(exc)))
    finally:
        os.close(dir_fd)


def query_duckdb(
    sql: str,
    params: list[object] | None = None,
    allowed_dir: Path | None = None,
) -> list[tuple[object, ...]]:
    """Execute a parameterized query on an isolated in-memory DuckDB connection."""
    with duckdb.connect(":memory:") as con:
        if allowed_dir is not None:
            resolved = str(allowed_dir.resolve())
            con.execute("SET allowed_directories = [?]", [resolved])
        con.execute("SET enable_external_access = false")
        con.execute("SET lock_configuration = true")
        rel = con.execute(sql, params or [])
        return rel.fetchall()


def read_text_safe(path: Path, base_dir: Path | None = None) -> Result[str, IOErrorInfo]:
    """Read a UTF-8 regular file safely without symlinks or TOCTOU races."""
    err_info = _validate_path(path, base_dir)
    if err_info is not None:
        return Err(err_info)
    try:
        dir_fd = _open_dir_nofollow(path.parent, base_dir, create=False)
    except OSError as exc:
        msg = "Symlink paths are not allowed" if exc.errno == errno.ELOOP else "Path does not exist"
        return Err(IOErrorInfo(path=str(path), reason=msg))

    try:
        fd = os.open(path.name, os.O_RDONLY | _O_NOFOLLOW, dir_fd=dir_fd)
    except OSError as exc:
        os.close(dir_fd)
        msg = "Symlink paths are not allowed" if exc.errno == errno.ELOOP else "Path does not exist"
        return Err(IOErrorInfo(path=str(path), reason=msg))

    os.close(dir_fd)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            os.close(fd)
            return Err(IOErrorInfo(path=str(path), reason="Target is not a regular file"))
        with os.fdopen(fd, "r", encoding="utf-8") as fh:
            return Ok(fh.read())
    except OSError as exc:
        return Err(IOErrorInfo(path=str(path), reason=str(exc)))


def write_bytes_safe(
    data: bytes,
    path: Path,
    base_dir: Path | None = None,
) -> Result[Path, IOErrorInfo]:
    """Atomically write bytes inside an O_NOFOLLOW-pinned directory."""
    err_info = _validate_path(path, base_dir)
    if err_info is not None:
        return Err(err_info)
    try:
        dir_fd = _open_dir_nofollow(path.parent, base_dir, create=True)
    except OSError as exc:
        return Err(IOErrorInfo(path=str(path), reason=str(exc)))

    tmp_path: Path | None = None
    try:
        resolved_parent = path.parent.resolve()
        with tempfile.NamedTemporaryFile(
            dir=resolved_parent,
            prefix=".tmp_",
            delete=False,
        ) as tmp:
            tmp.write(data)
            tmp_path = Path(tmp.name)
        os.replace(tmp_path.name, path.name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        return Ok(path)
    except OSError as exc:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        return Err(IOErrorInfo(path=str(path), reason=str(exc)))
    finally:
        os.close(dir_fd)


def write_text_safe(
    content: str,
    path: Path,
    base_dir: Path | None = None,
) -> Result[Path, IOErrorInfo]:
    """Atomically write UTF-8 text inside an O_NOFOLLOW-pinned directory."""
    return write_bytes_safe(content.encode("utf-8"), path, base_dir=base_dir)
