"""Native quality-gate executable. No Hermes import or provider access."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import time

BINDING = re.compile(r"[a-f0-9]{64}\Z")
MAX_RECEIPT = 16384
WAIT_SECONDS = 180
APPROVAL_TTL = 45


def _directory(root: Path) -> Path:
    root = Path(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("review receipt directory must be private and owned by the current user")
    return root


@contextmanager
def locked(root: Path, key: str):
    if not BINDING.fullmatch(key):
        raise ValueError("invalid goal binding")
    root = _directory(root)
    fd = os.open(root / ".receipts.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+b") as lock:
        if not stat.S_ISREG(os.fstat(lock.fileno()).st_mode):
            raise ValueError("invalid lock")
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield root / (key + ".json")


def read(path: Path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_size > MAX_RECEIPT:
            raise ValueError("invalid receipt file")
        value = json.loads(stream.read(MAX_RECEIPT + 1))
    if not isinstance(value, dict):
        raise ValueError("invalid receipt")
    return value


def write(path: Path, value: dict):
    data = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    if len(data) > MAX_RECEIPT:
        raise ValueError("oversized receipt")
    fd, name = tempfile.mkstemp(prefix=".receipt-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def process_identity(pid: int) -> str:
    """Linux process start tick protects against stale approvals after process death/PID reuse."""
    try:
        return (Path("/proc") / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError, ValueError):
        return ""


def _is_owner_or_descendant(pid: int) -> bool:
    current = os.getpid()
    for _ in range(64):
        if current == pid:
            return True
        if current <= 1:
            return False
        try:
            current = int((Path("/proc") / str(current) / "stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            return False
    return False


def check(root: Path, key: str, cwd: Path, *, wait_seconds=WAIT_SECONDS, clock=time.time, monotonic=time.monotonic, sleep=time.sleep):
    deadline = monotonic() + wait_seconds
    while True:
        with locked(root, key) as path:
            receipt = read(path)
            if not receipt or receipt.get("binding") != key:
                return 1, "Independent review missing. Run another goal turn with Goal Review Gate enabled."
            pid = receipt.get("pid")
            if type(pid) is not int or pid < 1 or not receipt.get("process") or process_identity(pid) != receipt["process"] or not _is_owner_or_descendant(pid):
                path.unlink(missing_ok=True)
                return 1, "Independent review belongs to a stopped reviewer process."
            if receipt.get("cwd") != str(cwd.resolve()):
                path.unlink(missing_ok=True)
                return 1, "Review workspace does not match the native quality gate workspace."
            age = clock() - float(receipt.get("updated", 0))
            if age < -2 or age > (APPROVAL_TTL if receipt.get("status") == "approved" else WAIT_SECONDS + 30):
                path.unlink(missing_ok=True)
                return 1, "Independent review expired. A fresh turn is required."
            if receipt.get("status") != "pending":
                path.unlink()  # Every receipt, including a rejection, can be consumed only once.
                if receipt.get("status") == "approved" and type(receipt.get("verified_tools")) is int and receipt["verified_tools"] > 0:
                    return 0, "Independent review approved with observed successful inspection."
                return 1, str(receipt.get("feedback") or "Independent review did not approve.")[:2500]
            if monotonic() >= deadline:
                path.unlink()
                return 1, "Independent review timed out; no approval was issued."
        sleep(min(0.25, max(0, deadline - monotonic())))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipts", type=Path, required=True)
    parser.add_argument("--binding", required=True)
    args = parser.parse_args()
    try:
        code, message = check(args.receipts, args.binding, Path.cwd())
    except (OSError, ValueError, TypeError, OverflowError):
        code, message = 1, "Independent review receipt unavailable or invalid."
    print(message)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
