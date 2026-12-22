"""Which Roblox clients are actually running right now.

The account list knows what the *cookie* can do; this module answers a different
question: is a Roblox Player process alive on this machine, and which stored
account does it belong to? Everything except the two thin IO helpers is pure
logic so the parsing and matching can be unit-tested without Windows, Tk or a
real Roblox install.
"""
from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass

# Roblox ships several executables; only these mean "a client may be on screen".
ROBLOX_IMAGE_HINTS = (
    "robloxplayerbeta",
    "robloxplayerbeta_launcher",
    "robloxplayerlauncher",
    "robloxplayer",
)

_CSV_HEADER_HINTS = ("image name", "pid")


@dataclass(frozen=True)
class RobloxProcess:
    pid: int
    image: str = ""
    command: str = ""
    memory_kb: int = 0
    elapsed: str = ""

    @property
    def title(self) -> str:
        return self.image or self.command or f"pid {self.pid}"


@dataclass(frozen=True)
class SessionRow:
    process: RobloxProcess
    account_id: str = ""
    name: str = ""
    matched_by: str = ""  # "pid" when a stored last_pid matched, else ""

    @property
    def matched(self) -> bool:
        return bool(self.account_id)


def is_roblox_process(text: str) -> bool:
    lowered = (text or "").lower()
    return any(hint in lowered for hint in ROBLOX_IMAGE_HINTS)


def _int(value: object, default: int = 0) -> int:
    try:
        return int(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def _memory_kb(value: object) -> int:
    """``tasklist`` prints e.g. ``123,456 K``; ``ps`` prints KiB directly."""
    text = str(value or "").strip().strip('"').replace(",", "").replace("\u00a0", " ")
    if not text:
        return 0
    upper = text.upper()
    if upper.endswith("K"):
        return _int(text[:-1])
    if upper.endswith("M"):
        return _int(text[:-1]) * 1024
    if upper.endswith("G"):
        return _int(text[:-1]) * 1024 * 1024
    return _int(text)


def parse_tasklist_csv(text: str) -> list[RobloxProcess]:
    """Parse ``tasklist /fo csv /nh`` output, keeping only Roblox images.

    Columns: ``"Image Name","PID","Session Name","Session#","Mem Usage"``.
    Quoted fields may contain commas, so the split is quote-aware.
    """
    rows: list[RobloxProcess] = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("INFO:"):
            continue
        fields = _split_csv(line)
        if len(fields) < 2:
            continue
        image = fields[0].strip().strip('"')
        if image.lower() in _CSV_HEADER_HINTS:
            continue
        if not is_roblox_process(image):
            continue
        pid = _int(fields[1].strip().strip('"'), -1)
        if pid <= 0:
            continue
        rows.append(RobloxProcess(
            pid=pid,
            image=image,
            memory_kb=_memory_kb(fields[4]) if len(fields) > 4 else 0,
        ))
    return rows


def _split_csv(line: str) -> list[str]:
    fields: list[str] = []
    current: list[str] = []
    quoted = False
    for char in line:
        if char == '"':
            quoted = not quoted
            current.append(char)
        elif char == "," and not quoted:
            fields.append("".join(current))
            current = []
        else:
            current.append(char)
    fields.append("".join(current))
    return fields


def parse_ps_output(text: str) -> list[RobloxProcess]:
    """Parse ``ps -eo pid=,etime=,rss=,args=`` output (Linux/macOS fallback)."""
    rows: list[RobloxProcess] = []
    for line in (text or "").splitlines():
        parts = line.split(None, 3)
        if len(parts) < 2:
            continue
        pid = _int(parts[0], -1)
        if pid <= 0:
            continue
        elapsed = parts[1]
        memory = 0
        command = ""
        if len(parts) == 4:
            memory = _int(parts[2])
            command = parts[3]
        elif len(parts) == 3:
            command = parts[2]
        if not is_roblox_process(command) and not is_roblox_process(parts[0]):
            continue
        rows.append(RobloxProcess(
            pid=pid, command=command, memory_kb=memory, elapsed=elapsed,
        ))
    return rows


def match_processes(processes, accounts) -> list[SessionRow]:
    """Attach stored accounts to live processes through their recorded last PID."""
    by_pid: dict[int, dict] = {}
    for account in accounts or []:
        pid = _int(account.get("last_pid"), 0)
        if pid > 0:
            by_pid[pid] = account
    rows: list[SessionRow] = []
    for process in sorted(processes or [], key=lambda item: item.pid):
        account = by_pid.get(process.pid)
        if account is not None:
            rows.append(SessionRow(
                process=process,
                account_id=str(account.get("id", "")),
                name=_account_name(account),
                matched_by="pid",
            ))
        else:
            rows.append(SessionRow(process=process))
    # Matched clients first: they are the ones the user can act on.
    rows.sort(key=lambda row: (not row.matched, row.name.lower(), row.process.pid))
    return rows


def _account_name(account: dict) -> str:
    for key in ("label", "alias", "username", "display_name"):
        value = str(account.get(key) or "").strip()
        if value:
            return value
    return str(account.get("id") or "")


def summarize(rows) -> dict:
    items = list(rows or [])
    matched = sum(1 for row in items if row.matched)
    return {
        "total": len(items),
        "matched": matched,
        "unmatched": len(items) - matched,
        "memory_kb": sum(row.process.memory_kb for row in items),
    }


def format_memory(kb: int) -> str:
    value = max(0, _int(kb))
    if value >= 1024 * 1024:
        return f"{value / (1024 * 1024):.1f} GB"
    if value >= 1024:
        return f"{value / 1024:.0f} MB"
    return f"{value} KB"


def kill_command(pid: int, platform: str | None = None) -> list[str]:
    """The exact command that ends one process; never a wildcard match."""
    platform = sys.platform if platform is None else platform
    if platform.startswith("win"):
        return ["taskkill", "/PID", str(int(pid)), "/F", "/T"]
    return ["kill", "-TERM", str(int(pid))]


def process_list_command(platform: str | None = None) -> list[str]:
    platform = sys.platform if platform is None else platform
    if platform.startswith("win"):
        return ["tasklist", "/fo", "csv", "/nh"]
    return ["ps", "-eo", "pid=,etime=,rss=,args="]


def parse_process_output(text: str, platform: str | None = None) -> list[RobloxProcess]:
    platform = sys.platform if platform is None else platform
    if platform.startswith("win"):
        return parse_tasklist_csv(text)
    return parse_ps_output(text)


def list_roblox_processes(runner=None, platform: str | None = None) -> list[RobloxProcess]:
    """Best-effort live enumeration; failures return an empty list, never raise."""
    runner = runner or subprocess.run
    command = process_list_command(platform)
    try:
        completed = runner(
            command, capture_output=True, text=True, timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            if (platform or sys.platform).startswith("win") else 0,
        )
    except Exception:  # noqa: BLE001 - enumeration is best-effort
        return []
    text = getattr(completed, "stdout", "") or ""
    return parse_process_output(text, platform)


def terminate(pid: int, runner=None, platform: str | None = None) -> tuple[bool, str]:
    """End a single process. Returns ``(ok, message)``; never raises."""
    if _int(pid) <= 0:
        return False, "Invalid PID"
    runner = runner or subprocess.run
    platform = sys.platform if platform is None else platform
    command = kill_command(pid, platform)
    try:
        completed = runner(
            command, capture_output=True, text=True, timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            if platform.startswith("win") else 0,
        )
    except Exception as exc:  # noqa: BLE001 - a failed kill is reported, not raised
        return False, f"{type(exc).__name__}: {exc}"
    code = getattr(completed, "returncode", 0)
    if code == 0:
        return True, f"Ended PID {pid}"
    detail = (getattr(completed, "stderr", "") or getattr(completed, "stdout", "") or "").strip()
    return False, detail or f"Exit code {code}"


__all__ = [
    "ROBLOX_IMAGE_HINTS",
    "RobloxProcess",
    "SessionRow",
    "format_memory",
    "is_roblox_process",
    "kill_command",
    "list_roblox_processes",
    "match_processes",
    "parse_process_output",
    "parse_ps_output",
    "parse_tasklist_csv",
    "process_list_command",
    "summarize",
    "terminate",
]

# Keep the import used on platforms without os.getpid helpers in tests.
_ = os
