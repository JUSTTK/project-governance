"""Preflight a batch, stage all bytes, then publish each document atomically."""
import os
import stat
import tempfile
from collections.abc import Iterator
from contextlib import ExitStack
from pathlib import Path

from inventory import MAX_BYTES, linked

Change = tuple[str, bytes | None, bytes]


def safe(root: Path, rel: str | Path) -> Path:
    """仅允许固定目标，拒绝重定向到项目外的路径与大小写混写。"""
    root = Path(root).resolve(strict=True)
    path = root
    for part in Path(rel).parts:
        if path.is_dir() and any(p.name.casefold() == part.casefold() and p.name != part for p in path.iterdir()):
            raise ValueError(f"{rel} 存在文件名大小写冲突")
        path = path / part
        if os.path.lexists(path) and linked(path):
            raise ValueError(f"{rel} 包含链接或联接点")
    if not path.resolve().is_relative_to(root):
        raise ValueError("目标越过项目根目录")
    if path.exists() and (not path.is_file() or path.stat().st_size > MAX_BYTES or path.stat().st_nlink > 1):
        raise ValueError(f"{rel} 不是可安全更新的普通文件")
    return path


def default_mode() -> int:
    """新文件沿用进程 umask，与普通创建文件的权限一致，而不是临时文件的 0600。"""
    mask = os.umask(0)
    os.umask(mask)
    return 0o666 & ~mask


def validate_size(rel: str, after: bytes) -> None:
    if len(after) > MAX_BYTES:
        raise ValueError(f"{rel} 生成结果超过 {MAX_BYTES} 字节，请拆分文档")


def _check(root: Path, rel: str, before: bytes | None) -> Path:
    path = safe(root, rel)
    if before is None:
        if os.path.lexists(path):
            raise FileExistsError(f"{rel} 已存在，请重新预览")
    elif path.read_bytes() != before:
        raise ValueError(f"{rel} 已变化，请重新预览")
    return path


def publish(root: Path, changes: list[Change]) -> Iterator[str]:
    """Stage the whole batch before the first publication. Never undo concurrent edits."""
    for rel, before, after in changes:
        validate_size(rel, after)
        _check(root, rel, before)
    with ExitStack() as cleanup:
        staged = []
        for rel, before, after in changes:
            path = _check(root, rel, before)
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
                tmp = Path(stream.name)
                cleanup.callback(tmp.unlink, missing_ok=True)
                if stream.write(after) != len(after):
                    raise OSError(f"{rel} 暂存写入不完整")
                stream.flush()
                os.fsync(stream.fileno())
            tmp.chmod(default_mode() if before is None else stat.S_IMODE(path.stat().st_mode))
            staged.append((rel, before, tmp))
        for rel, before, tmp in staged:
            path = _check(root, rel, before)
            if before is not None:
                os.replace(tmp, path)
            else:
                try:
                    os.link(tmp, path)
                except OSError:
                    # Windows rename is no-clobber. POSIX rename would replace a concurrent file.
                    if os.name != "nt":
                        raise
                    os.rename(tmp, path)
                else:
                    tmp.unlink()
            yield rel


def replace_file(root: Path, rel: str, before: bytes | None, after: bytes) -> None:
    list(publish(root, [(rel, before, after)]))
