"""When a Claude login started paying, as redline's own polls saw it.

The OAuth profile only says when a subscription was first created, which an upgrade or a new
subscription after a lapse does not move, so a renewal rolled forward from it can be days off. What
redline can see for itself is the plan changing: the last poll that read the plan as Free and the
first one that read it as paid bracket the moment the subscription began. Polls close together
(redline running) pin it to a few minutes; with redline off in between it is a range, and it is
shown as one.

Only plans read live from the profile endpoint count. A failed read, an expired token, a refused
usage call or a plan taken from Claude Code's local cache never counts as "Free", or a login that
merely could not be read would look like a new subscription.

Kept per login (the hashed identity key, never an email or a token) in ~/.redline/plan_history.json.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone

from .providers._util import read_json, write_json_atomic

SAVE_EVERY = 10 * 60  # while nothing changes, the "last seen Free" time is written at most this often
_lock = threading.Lock()
_now = time.time  # tests move it
_state: dict | None = None
_saved_at = 0.0


def _path():
    from .config import redline_home

    return redline_home() / "plan_history.json"


def _load() -> dict:
    global _state
    if _state is None:
        try:
            doc = read_json(_path())
        except (OSError, ValueError):
            doc = None
        _state = doc if isinstance(doc, dict) else {}
    return _state


def _save(force: bool = False) -> None:
    global _saved_at
    now = time.time()
    if not force and now - _saved_at < SAVE_EVERY:
        return
    try:
        p = _path()
        p.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(p, _load())
        _saved_at = now
    except OSError:
        pass


def reset() -> None:
    """Tests: forget what is in memory."""
    global _state, _saved_at
    _state, _saved_at = None, 0.0


def _tier(plan: str) -> str:
    return plan.strip().lower()


def observe(key: str | None, plan: str | None, now: float | None = None) -> None:
    """Record the plan a live profile read gave for this login at `now`."""
    if not key or not isinstance(plan, str) or not plan.strip():
        return
    now = _now() if now is None else now
    plan = _tier(plan)
    with _lock:
        st = _load().setdefault(key, {})
        prev = st.get("plan")
        changed = prev != plan
        if plan == "free":
            st["last_free"] = now
        elif prev == "free" and st.get("last_free"):
            # Free last time, paid now: a subscription began in between
            st["start"] = {"from": st["last_free"], "to": now, "plan": plan}
            st.pop("tier_change", None)
        elif prev and prev != plan and st.get("start") and not (plan.startswith(prev) or prev.startswith(plan)):
            # paid to another paid tier (Pro -> Max 5x...): whether that moves the billing day is not known
            st["tier_change"] = {"from": st.get("seen", now), "to": now, "was": prev, "now": plan}
        st["plan"], st["seen"] = plan, now
        _save(force=changed)


def subscription(key: str | None) -> dict | None:
    """{"from", "to" (ISO), "plan", "tier_change"?} for the latest Free -> paid seen, None if never."""
    if not key:
        return None
    with _lock:
        st = _load().get(key) or {}
        start = st.get("start")
        if not isinstance(start, dict) or st.get("plan") == "free":
            return None  # never seen starting, or Free again now (that subscription is over)
        iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat()  # noqa: E731
        out = {"from": iso(start["from"]), "to": iso(start["to"]), "plan": start.get("plan")}
        tc = st.get("tier_change")
        if isinstance(tc, dict):
            out["tier_change"] = {"from": iso(tc["from"]), "to": iso(tc["to"]), "was": tc.get("was"), "now": tc.get("now")}
        return out
