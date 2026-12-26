"""File checkpoints and undo for Toren's file-mutating tools.

Every time a Toren tool is about to write, edit, patch, move or delete a
file, the previous contents are snapshotted here first. ``toren undo`` (or
``/undo`` in the TUI) restores the most recent checkpoint. Checkpoints are
consumed as they are restored so repeated undo walks backwards through
history.

Storage lives in ``~/.config/toren/checkpoints`` (override with
``TOREN_CHECKPOINTS_DIR``). Files are private (0600) JSON blobs containing
base64 snapshots, so binary files are preserved too.
"""

from __future__ import annotations

import base64
import json
import os
import time
import uuid
from typing import Any, Iterable

MAX_SNAPSHOT_BYTES = 5 * 1024 * 1024
MAX_CHECKPOINTS = 80


def checkpoints_dir() -> str:
    configured = os.environ.get("TOREN_CHECKPOINTS_DIR")
    if configured:
        return os.path.abspath(os.path.expanduser(configured))
    return os.path.abspath(os.path.expanduser("~/.config/toren/checkpoints"))


def _ensure_dir() -> str:
    path = checkpoints_dir()
    os.makedirs(path, mode=0o700, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def _resolve(path: str, cwd: str | None = None) -> str:
    raw = os.path.expanduser(str(path or ""))
    if not os.path.isabs(raw):
        raw = os.path.join(cwd or os.getcwd(), raw)
    return os.path.abspath(raw)


def _iso(timestamp: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(timestamp))


def _checkpoint_files(directory: str | None = None) -> list[str]:
    directory = directory or checkpoints_dir()
    try:
        names = [
            name
            for name in os.listdir(directory)
            if name.endswith(".json") and not name.startswith(".")
        ]
    except OSError:
        return []
    return [os.path.join(directory, name) for name in sorted(names)]


def _read(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _meta(data: dict, checkpoint_id: str) -> dict:
    files = []
    for entry in data.get("files") or []:
        if not isinstance(entry, dict):
            continue
        files.append(
            {
                "path": str(entry.get("path") or ""),
                "existed": bool(entry.get("existed")),
                "size": int(entry.get("size") or 0),
                "restorable": bool(entry.get("restorable", True)),
            }
        )
    created_ts = float(data.get("created_ts") or 0)
    return {
        "id": str(data.get("id") or checkpoint_id),
        "created": str(data.get("created") or _iso(created_ts)),
        "created_ts": created_ts,
        "tool": str(data.get("tool") or "tool"),
        "cwd": str(data.get("cwd") or ""),
        "files": files,
        "total_size": sum(item["size"] for item in files if item["existed"]),
    }


def create_checkpoint(
    files: Iterable[str],
    tool: str = "tool",
    cwd: str | None = None,
) -> dict | None:
    """Snapshot *files* before a mutation. Returns checkpoint metadata or None.

    Non-existent paths are recorded too, so undo removes files that the tool
    newly created.
    """
    seen: set[str] = set()
    paths: list[str] = []
    for item in files:
        if not item:
            continue
        resolved = _resolve(str(item), cwd)
        if resolved not in seen:
            seen.add(resolved)
            paths.append(resolved)
    if not paths:
        return None

    entries: list[dict] = []
    for path in paths:
        entry: dict[str, Any] = {"path": path, "existed": False, "size": 0, "restorable": True}
        if os.path.isfile(path) and not os.path.islink(path):
            try:
                stat = os.stat(path)
                if stat.st_size > MAX_SNAPSHOT_BYTES:
                    entry.update(existed=True, size=int(stat.st_size), restorable=False)
                else:
                    with open(path, "rb") as handle:
                        raw = handle.read()
                    entry.update(
                        existed=True,
                        size=len(raw),
                        mode=stat.st_mode & 0o777,
                        data=base64.b64encode(raw).decode("ascii"),
                    )
            except OSError:
                entry.update(existed=True, restorable=False)
        elif os.path.islink(path):
            try:
                entry.update(existed=True, size=0, restorable=True, symlink=os.readlink(path))
            except OSError:
                entry.update(existed=True, restorable=False)
        entries.append(entry)

    directory = _ensure_dir()
    checkpoint_id = f"{time.time_ns():020d}-{uuid.uuid4().hex[:8]}"
    now = time.time()
    payload = {
        "version": 1,
        "id": checkpoint_id,
        "created_ts": now,
        "created": _iso(now),
        "tool": str(tool or "tool"),
        "cwd": os.path.abspath(cwd or os.getcwd()),
        "files": entries,
    }
    target = os.path.join(directory, checkpoint_id + ".json")
    temp = target + ".tmp"
    try:
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        try:
            os.chmod(temp, 0o600)
        except OSError:
            pass
        os.replace(temp, target)
    except OSError:
        try:
            if os.path.exists(temp):
                os.unlink(temp)
        except OSError:
            pass
        return None
    _prune(directory)
    return _meta(payload, checkpoint_id)


def _prune(directory: str) -> None:
    files = _checkpoint_files(directory)
    excess = len(files) - MAX_CHECKPOINTS
    for path in files[: max(0, excess)]:
        try:
            os.unlink(path)
        except OSError:
            pass


def list_checkpoints(limit: int | None = 20) -> list[dict]:
    """List checkpoints newest first (metadata only)."""
    out: list[dict] = []
    for path in reversed(_checkpoint_files()):
        data = _read(path)
        if data is None:
            continue
        fallback = os.path.splitext(os.path.basename(path))[0]
        out.append(_meta(data, fallback))
        if limit is not None and len(out) >= max(0, int(limit)):
            break
    return out


def checkpoint_path(checkpoint_id: str) -> str | None:
    directory = checkpoints_dir()
    candidate = os.path.join(directory, str(checkpoint_id) + ".json")
    if os.path.commonpath([directory, os.path.abspath(candidate)]) != os.path.abspath(directory):
        return None
    return candidate if os.path.isfile(candidate) else None


def restore_checkpoint(checkpoint_id: str | None = None) -> tuple[bool, str]:
    """Restore a checkpoint (default newest) and consume it."""
    if checkpoint_id:
        path = checkpoint_path(checkpoint_id)
        if path is None:
            return False, f"checkpoint not found: {checkpoint_id}"
    else:
        files = _checkpoint_files()
        path = files[-1] if files else None
        if path is None:
            return False, "no checkpoints to undo"
    data = _read(path or "")
    if data is None:
        return False, "checkpoint file is unreadable"
    entries = [entry for entry in data.get("files") or [] if isinstance(entry, dict)]
    restored = 0
    skipped = 0
    errors: list[str] = []
    for entry in entries:
        target = str(entry.get("path") or "")
        if not target:
            continue
        if not entry.get("restorable", True):
            skipped += 1
            continue
        try:
            if entry.get("symlink") is not None:
                parent = os.path.dirname(target)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                if os.path.lexists(target):
                    os.unlink(target)
                os.symlink(str(entry.get("symlink")), target)
                restored += 1
                continue
            if entry.get("existed"):
                parent = os.path.dirname(target)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                raw = base64.b64decode(str(entry.get("data") or ""))
                with open(target, "wb") as handle:
                    handle.write(raw)
                mode = entry.get("mode")
                if isinstance(mode, int):
                    try:
                        os.chmod(target, mode)
                    except OSError:
                        pass
                restored += 1
            else:
                if os.path.isdir(target) and not os.path.islink(target):
                    # Do not recursively delete directories during undo.
                    skipped += 1
                    continue
                if os.path.lexists(target):
                    os.unlink(target)
                restored += 1
        except Exception as exc:
            errors.append(f"{target}: {exc}")
    if errors:
        return False, "could not restore: " + "; ".join(errors[:3])
    try:
        os.unlink(path)  # type: ignore[arg-type]
    except OSError:
        pass
    tool = str(data.get("tool") or "tool")
    detail = f"restored {restored} path(s) from {tool} checkpoint"
    if skipped:
        detail += f" · skipped {skipped} (too large or directory)"
    return True, detail


def undo_latest(steps: int = 1) -> tuple[bool, str]:
    """Restore the *steps* most recent checkpoints."""
    steps = max(1, int(steps))
    messages: list[str] = []
    for _ in range(steps):
        ok, message = restore_checkpoint(None)
        if not ok:
            if messages:
                return True, "; ".join(messages) + f"; stopped: {message}"
            return False, message
        messages.append(message)
    return True, "; ".join(messages)


def format_checkpoint(item: dict) -> str:
    """One-line human summary of checkpoint metadata."""
    files = item.get("files") or []
    ids = []
    for entry in files[:3]:
        base = os.path.basename(str(entry.get("path") or ""))
        ids.append(base + ("" if entry.get("existed") else " (new)"))
    if len(files) > 3:
        ids.append(f"+{len(files) - 3} more")
    stamp = str(item.get("created") or "").replace("T", " ")[:19]
    return f"{item.get('id')}  {stamp}  {item.get('tool')}  {', '.join(ids) or '(no files)'}"


__all__ = [
    "checkpoints_dir",
    "create_checkpoint",
    "list_checkpoints",
    "restore_checkpoint",
    "undo_latest",
    "format_checkpoint",
    "checkpoint_path",
]
