"""Which projects an account has been used in lately (read from the CLIs' own transcripts).

Claude Code: <home>/projects/<encoded cwd>/<session>.jsonl, every line carries "cwd".
Codex:       <home>/sessions/YYYY/MM/DD/rollout-*.jsonl, first line is session_meta with "cwd".
The VS Code extensions write the same files, so extension chats show up too.

Transcripts in the default dir (~/.claude, ~/.codex) belong to whichever account was
the default at the time, so they are attributed by slots.active_periods.
"""

from __future__ import annotations

import json
import os
import time
from datetime import date, timedelta
from pathlib import Path

from .config import Account

ACTIVE_SECS = 180  # a transcript written this recently = a chat running right now
DAYS = 7


def _first_cwd(path: Path, max_lines: int = 40) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f):
                if i >= max_lines:
                    break
                if '"cwd"' not in line:
                    continue
                try:
                    doc = json.loads(line)
                except ValueError:
                    continue
                cwd = doc.get("cwd") or (doc.get("payload") or {}).get("cwd")
                if cwd:
                    return cwd
    except OSError:
        pass
    return None


# Every transcript time per cwd, not just the newest: in the default dir one project can have been
# used by several accounts in turn, and each of them gets the times from its own periods.


def _claude(home: Path, since: float) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    root = home / "projects"
    try:
        dirs = list(os.scandir(root))
    except OSError:
        return out
    for d in dirs:
        if not d.is_dir():
            continue
        times, newest, newest_path = [], 0.0, None
        try:
            for f in os.scandir(d.path):
                if f.name.endswith(".jsonl"):
                    m = f.stat().st_mtime
                    if m >= since:
                        times.append(m)
                    if m > newest:
                        newest, newest_path = m, f.path
        except OSError:
            continue
        if newest_path and times:
            cwd = _first_cwd(Path(newest_path)) or d.name
            out.setdefault(cwd, []).extend(times)
    return out


def _codex(home: Path, since: float) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    today = date.today()
    for n in range(DAYS + 1):
        day = today - timedelta(days=n)
        d = home / "sessions" / f"{day.year:04d}" / f"{day.month:02d}" / f"{day.day:02d}"
        try:
            files = list(os.scandir(d))
        except OSError:
            continue
        for f in files:
            if not f.name.endswith(".jsonl"):
                continue
            try:
                m = f.stat().st_mtime
            except OSError:
                continue
            if m < since:
                continue
            cwd = _first_cwd(Path(f.path), max_lines=3)
            if cwd:
                out.setdefault(cwd, []).append(m)
    return out


def recent(account: Account, limit: int = 5) -> list[dict]:
    """[{"path", "at", "active"}], newest first, for the last DAYS days."""
    from .slots import active_periods, is_slot, slot_dir

    now = time.time()
    since = now - DAYS * 86400
    scan = _claude if account.provider == "claude" else _codex
    seen: dict[str, float] = {}

    def add(found: dict[str, list[float]], periods: list[tuple[float, float]] | None = None) -> None:
        for cwd, times in found.items():
            for at in times:
                if periods is not None and not any(f <= at < t for f, t in periods):  # half-open: a switch instant has one owner
                    continue
                seen[cwd] = max(seen.get(cwd, 0), at)

    if not is_slot(account.provider, account.home_path):
        add(scan(account.home_path, since))
    periods = active_periods(account)
    if is_slot(account.provider, account.home_path) and not periods:
        add(scan(account.home_path, since))  # never switched: the default dir is simply this account's
    elif periods:
        add(scan(slot_dir(account.provider), since), periods)
    items = sorted(seen.items(), key=lambda kv: -kv[1])[:limit]
    return [{"path": p, "at": at, "active": now - at < ACTIVE_SECS} for p, at in items]


# ------------------------------------------------------------ "you've hit your limit" (Claude)

# When a limit is really used up, Claude Code refuses the request and writes that refusal into the
# transcript as an assistant message marked "isApiErrorMessage": "You've hit your limit · resets
# 3pm" (older builds: "Claude AI usage limit reached|<epoch>"). The usage endpoint can't tell that
# apart from 99-and-a-bit (both read 100), so a refusal inside the current window is the proof.
LIMIT_TEXT = ("hit your limit", "hit your usage limit", "usage limit reached", "rate_limit_error")
TAIL = 256 * 1024  # a refusal is near the end of the transcript it ends; never read whole files
_hits_cache: dict[str, tuple[float, int, float | None]] = {}  # path -> (mtime, size, newest refusal epoch)


def _ts(doc: dict) -> float | None:
    from .providers._util import parse_iso

    t = doc.get("timestamp")
    d = parse_iso(t) if isinstance(t, str) else None
    return d.timestamp() if d else None


def _refusal_text(doc: dict) -> str:
    msg = doc.get("message") if isinstance(doc.get("message"), dict) else {}
    parts = msg.get("content")
    if isinstance(parts, str):
        return parts
    if isinstance(parts, list):
        return " ".join(p.get("text", "") for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str))
    return ""


def _last_refusal(path: str, mtime: float, size: int) -> float | None:
    hit = _hits_cache.get(path)
    if hit and hit[0] == mtime and hit[1] == size:
        return hit[2]
    newest = None
    try:
        with open(path, "rb") as f:
            if size > TAIL:
                f.seek(size - TAIL)
                f.readline()  # skip the partial line
            for raw in f:
                if b"isApiErrorMessage" not in raw:
                    continue
                try:
                    doc = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    continue
                if not isinstance(doc, dict) or doc.get("isApiErrorMessage") is not True:
                    continue
                text = (_refusal_text(doc) + " " + str(doc.get("error") or "")).lower()
                if not any(k in text for k in LIMIT_TEXT):
                    continue
                at = _ts(doc)
                if at is not None and (newest is None or at > newest):
                    newest = at
    except OSError:
        return None
    _hits_cache[path] = (mtime, size, newest)
    return newest


def _refusals(home: Path, since: float) -> list[float]:
    out = []
    try:
        dirs = list(os.scandir(home / "projects"))
    except OSError:
        return out
    for d in dirs:
        if not d.is_dir():
            continue
        try:
            for f in os.scandir(d.path):
                if not f.name.endswith(".jsonl"):
                    continue
                st = f.stat()
                if st.st_mtime < since:
                    continue
                at = _last_refusal(f.path, st.st_mtime, st.st_size)
                if at is not None and at >= since:
                    out.append(at)
        except OSError:
            continue
    return out


def limit_hit(account: Account, since: float) -> float | None:
    """When Claude Code last refused this account for a used-up limit, at or after `since` (epoch);
    None if it hasn't. Transcripts in the default dir count only while this account was the default."""
    from .slots import active_periods, is_slot, slot_dir

    if account.provider != "claude":
        return None
    times: list[float] = []
    if not is_slot(account.provider, account.home_path):
        times += _refusals(account.home_path, since)
    periods = active_periods(account)
    if is_slot(account.provider, account.home_path) and not periods:
        times += _refusals(account.home_path, since)
    elif periods:
        times += [t for t in _refusals(slot_dir(account.provider), since) if any(f <= t < e for f, e in periods)]
    return max(times) if times else None
