"""Claude Code (Free / Pro / Max / Team claude.ai login via OAuth).

Credentials: $CLAUDE_CONFIG_DIR/.credentials.json (Linux/Windows) or the macOS
Keychain item "Claude Code-credentials[-<sha256(dir)[:8]>]".
Usage:       GET https://api.anthropic.com/api/oauth/usage
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..config import Account
from ..http import HTTPStatusError, request_json
from ..models import ProviderError, Usage, Window, pct
from ._util import cli_lock, parse_iso, read_json, same_login, token_id, write_json_atomic

USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
PROFILE_URL = "https://api.anthropic.com/api/oauth/profile"
TOKEN_URL = "https://platform.claude.com/v1/oauth/token"
CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
OAUTH_BETA = "oauth-2025-04-20"
USER_AGENT = "claude-code/2.1.0"
# The token endpoint answers any request whose User-Agent is "claude-code/2.1.0" with 429, whatever
# the token (checked 2026-10-02 with a made-up refresh token: 429 vs. a real 400 invalid_grant).
# Claude Code itself refreshes through plain axios, so send what it sends.
TOKEN_USER_AGENT = "axios/1.9.0"

# response key -> display name, in display order
WINDOW_KEYS = [
    ("five_hour", "5h"),
    ("seven_day", "7d"),
    ("seven_day_opus", "7d opus"),
    ("seven_day_sonnet", "7d sonnet"),
]


@dataclass
class Creds:
    data: dict  # whole credentials document (other keys like mcpOAuth must be preserved)
    source: str  # "file" or "keychain"
    path: Path | None = None
    account: Account | None = None  # whose home the file was read from
    login: tuple = (None, None)  # login_ref() when it was read: a refresh must not adopt someone else's

    @property
    def oauth(self) -> dict:
        return self.data.get("claudeAiOauth") or {}

    @property
    def expired(self) -> bool:
        exp = self.oauth.get("expiresAt")
        return bool(exp) and exp / 1000 < time.time() + 60


def keychain_service(account: Account) -> str:
    if account.is_default_home:
        return "Claude Code-credentials"
    # Claude Code hashes the literal CLAUDE_CONFIG_DIR value; redline always exports
    # the expanded absolute path, so hash exactly that.
    raw = unicodedata.normalize("NFC", str(account.home_path))
    return "Claude Code-credentials-" + hashlib.sha256(raw.encode()).hexdigest()[:8]


def _read_keychain(account: Account) -> dict | None:
    if sys.platform != "darwin":
        return None
    user = os.environ.get("USER", "")
    try:
        out = subprocess.run(
            ["security", "find-generic-password", "-a", user, "-w", "-s", keychain_service(account)],
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0 or not out.stdout.strip():
        return None
    try:
        return json.loads(out.stdout.strip())
    except json.JSONDecodeError:
        return None


def load_creds(account: Account) -> Creds | None:
    path = account.home_path / ".credentials.json"
    data = read_json(path)
    if data and data.get("claudeAiOauth"):
        return Creds(data=data, source="file", path=path, account=account, login=login_ref(account))
    data = _read_keychain(account)
    if data and data.get("claudeAiOauth"):
        return Creds(data=data, source="keychain")
    return None


def has_credentials(account: Account) -> bool:
    c = load_creds(account)
    return bool(c and c.oauth.get("accessToken"))


def _oauth_account(account: Account) -> dict:
    """oauthAccount cached by Claude Code in its .claude.json (no network needed).

    The default home's lives in ~/.claude.json: that is what Claude Code reads when CLAUDE_CONFIG_DIR
    is unset, which is how redline runs it for the default account (Account.env) and how VS Code
    runs it. Redline's own environment doesn't matter (it may be started from another workspace).
    """
    if account.is_default_home:
        candidates = [Path("~/.claude.json").expanduser(), account.home_path / ".config.json"]
    else:
        candidates = [account.home_path / ".claude.json", account.home_path / ".config.json"]
    for p in candidates:
        try:
            doc = read_json(p)
        except (ValueError, OSError):  # JSONDecodeError / UnicodeDecodeError are ValueErrors
            continue
        acct = (doc or {}).get("oauthAccount") if isinstance(doc, dict) else None
        if isinstance(acct, dict) and acct.get("emailAddress"):
            return acct
    return {}


def _cached_identity(account: Account) -> tuple[str | None, str | None]:
    """Email / org type cached by Claude Code in its .claude.json (no network needed)."""
    acct = _oauth_account(account)
    return acct.get("emailAddress"), acct.get("organizationName")


def login_ref(account: Account) -> tuple[str | None, str | None]:
    """(account uuid, email) of the login cached in this home, either None when unknown."""
    acct = _oauth_account(account)
    uuid, email = acct.get("accountUuid"), acct.get("emailAddress")
    return (uuid if isinstance(uuid, str) and uuid else None,
            email.strip().casefold() if isinstance(email, str) and email.strip() else None)


def identity(account: Account) -> str | None:
    return _cached_identity(account)[0]


def token_state(account: Account) -> str:
    """"ok", "expired" (refreshable) or "missing" (needs an interactive login)."""
    c = load_creds(account)
    if c is None or not c.oauth.get("accessToken"):
        return "missing"
    if c.expired:
        return "expired" if c.oauth.get("refreshToken") and c.source == "file" else "missing"
    return "ok"


def refresh_account(account: Account, manual: bool = False) -> None:
    c = load_creds(account)
    if c is None:
        raise ProviderError("not logged in")
    refresh(c, manual=manual)


def refresh(creds: Creds, force: bool = False, manual: bool = False) -> None:
    """Refresh the access token and persist the rotated tokens back to the file.

    Claude rotates refresh tokens, so writing back is mandatory, otherwise the CLI's
    copy becomes invalid. Keychain-stored credentials are left for the CLI to refresh.
    manual: someone asked for it (wake / renew), so try now even during a rate-limit wait.
    """
    if creds.source != "file" or creds.path is None:
        raise ProviderError(
            "access token expired (stored in Keychain); run `claude` in this account once to refresh it"
        )
    with cli_lock(creds.path.parent):
        # Another process (usually the CLI itself) may have refreshed while we waited.
        latest = read_json(creds.path)
        if latest is None or _moved(creds):  # a default-login switch: never adopt or write another login
            raise ProviderError(MOVED)
        fresh = Creds(latest, "file", creds.path)
        rotated = fresh.oauth.get("accessToken") != creds.oauth.get("accessToken")
        if fresh.oauth and (rotated or (not force and not fresh.expired)):
            creds.data = latest
            return
        _refresh_locked(creds, manual)


MOVED = "login moved while refreshing; retry"
REJECTED = "access token expired and the refresh token was rejected; log in again"


def _moved(creds: Creds) -> bool:
    """Does creds' home now hold a different login than when creds were read?"""
    return creds.account is not None and not same_login(creds.login, login_ref(creds.account))


# A refresh token the server rejected, per credentials file: background refreshes don't send it
# again (the endpoint limits the client, so a dead login would eat every account's budget) until
# the file holds another one. A manual wake / renew still tries.
_rejected: dict[str, str] = {}  # str(path) -> token_id(refresh token)

REFRESH_BACKOFF = 30 * 60  # after the token endpoint says 429 (without Retry-After), leave it alone this long
IDLE_HINT = "it updates the next time you use this account in claude, or log in again"
# One wait for every account: the token endpoint limits the client, not a single login, so
# asking again for the next account right after a 429 only extends the block. Kept on disk so
# a restart (self-update, reboot) doesn't ask again straight away.
_refresh_blocked: dict[str, float] = {}  # {"until": epoch}, loaded lazily from _backoff_path()


def _backoff_path() -> Path:
    from ..config import redline_home

    return redline_home() / "claude_refresh_backoff.json"


def _blocked_until() -> float:
    if "until" not in _refresh_blocked:
        try:
            _refresh_blocked["until"] = float((read_json(_backoff_path()) or {}).get("until") or 0)
        except (ValueError, OSError, TypeError):
            _refresh_blocked["until"] = 0.0
    return _refresh_blocked["until"]


def _set_blocked(until: float) -> None:
    _refresh_blocked["until"] = until
    try:
        path = _backoff_path()
        if until:
            path.parent.mkdir(parents=True, exist_ok=True)
            write_json_atomic(path, {"until": until})
        else:
            path.unlink(missing_ok=True)
    except OSError:
        pass


def _retry_after(e: HTTPStatusError) -> float | None:
    v = e.headers.get("retry-after")
    try:
        return max(0.0, float(v)) if v else None
    except ValueError:  # an HTTP date
        from email.utils import parsedate_to_datetime

        try:
            return max(0.0, parsedate_to_datetime(v).timestamp() - time.time())
        except (TypeError, ValueError):
            return None


def _refresh_locked(creds: Creds, manual: bool = False) -> None:
    rt = creds.oauth.get("refreshToken")
    if not rt:
        raise ProviderError("access token expired and no refresh token is stored; log in again")
    if not manual and _rejected.get(str(creds.path)) == token_id(rt):
        raise ProviderError(REJECTED)
    wait = _blocked_until() - time.time()
    if wait > 0 and not manual:
        raise ProviderError(f"access token expired; renewing is rate limited (next try in {max(1, round(wait / 60))} min); "
                            + IDLE_HINT)
    body = {"grant_type": "refresh_token", "refresh_token": rt, "client_id": CLIENT_ID}
    scopes = creds.oauth.get("scopes")
    if scopes:
        body["scope"] = " ".join(scopes)
    try:
        resp = request_json("POST", TOKEN_URL, headers={"User-Agent": TOKEN_USER_AGENT}, json_body=body)
    except HTTPStatusError as e:
        if e.status == 429:
            from ..applog import log

            after = _retry_after(e)
            log.warning("claude token refresh: 429 (retry-after=%s) %s", e.headers.get("retry-after"), e.body[:300])
            _set_blocked(time.time() + (after if after else REFRESH_BACKOFF))
            raise ProviderError("access token expired; renewing it was rate limited; " + IDLE_HINT) from None
        if "oauth_not_allowed" in e.body or "not allowed for this organization" in e.body:
            raise ProviderError(NO_CLAUDE_CODE) from None
        if e.status in (400, 401) and "invalid_grant" in e.body:
            _rejected[str(creds.path)] = token_id(rt)
            raise ProviderError(REJECTED) from None
        raise
    _rejected.pop(str(creds.path), None)
    if _blocked_until():
        _set_blocked(0)
    if not resp.get("access_token"):
        raise ProviderError(f"token refresh returned no access_token: {list(resp)}")
    # Re-read right before writing so we don't clobber a concurrent CLI write of other keys. If the
    # file no longer holds the login we refreshed (a switch or a fresh login landed meanwhile),
    # writing would put this login's tokens under someone else's: drop them instead.
    latest = read_json(creds.path)
    if latest is None or (latest.get("claudeAiOauth") or {}).get("refreshToken") != rt or _moved(creds):
        from ..applog import log

        log.warning("claude token refresh: %s changed during the refresh; not writing", creds.path)
        raise ProviderError(MOVED)
    oauth = dict(latest.get("claudeAiOauth") or {})
    oauth["accessToken"] = resp["access_token"]
    if resp.get("refresh_token"):
        oauth["refreshToken"] = resp["refresh_token"]
    if resp.get("expires_in"):
        oauth["expiresAt"] = int((time.time() + int(resp["expires_in"])) * 1000)
    if isinstance(resp.get("refresh_token_expires_in"), (int, float)):  # stored the way Claude Code stores it
        oauth["refreshTokenExpiresAt"] = int((time.time() + resp["refresh_token_expires_in"]) * 1000)
    if resp.get("scope"):
        oauth["scopes"] = resp["scope"].split()
    latest["claudeAiOauth"] = oauth
    write_json_atomic(creds.path, latest)
    creds.data = latest


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "anthropic-beta": OAUTH_BETA,
        "User-Agent": USER_AGENT,
    }


# The usage endpoint reads one point higher than what Claude itself shows for the same window (the
# user compared them across their accounts, 2026-11). Shown as Claude shows it: one less, never
# below 0. At 100 the endpoint says no more than "99 and up" (the user found such accounts still
# usable, 2026-12), so it is kept just under full: 99%, not MAX.
PERCENT_OFFSET = 1.0
AT_CAP = 99.9


def shown_percent(raw: float) -> float:
    if raw >= 100:
        return AT_CAP
    return max(0.0, raw - PERCENT_OFFSET)


def _window_label(key: str) -> str | None:
    """five_hour -> 5h, seven_day -> 7d, seven_day_opus -> 7d opus, seven_day_fable -> 7d fable."""
    if key == "five_hour":
        return "5h"
    if key == "seven_day":
        return "7d"
    if key.startswith("seven_day_"):
        return "7d " + key[len("seven_day_"):].replace("_", " ")
    return None


def parse_usage(doc: dict) -> tuple[list[Window], dict]:
    windows: list[Window] = []
    keyed = [(k, _window_label(k)) for k in doc] if isinstance(doc, dict) else []
    order = {k: i for i, (k, _) in enumerate(WINDOW_KEYS)}
    for key, label in sorted((kl for kl in keyed if kl[1]), key=lambda kl: (order.get(kl[0], 9), kl[0])):
        w = doc.get(key)
        if isinstance(w, dict) and w.get("utilization") is not None:
            windows.append(Window(label, shown_percent(float(w["utilization"])), parse_iso(w.get("resets_at"))))
    # Newer model-scoped weekly limits.
    for lim in doc.get("limits") or []:
        if not isinstance(lim, dict) or lim.get("percent") is None:
            continue
        model = ((lim.get("scope") or {}).get("model") or {})
        name = model.get("display_name") or model.get("id") or lim.get("kind") or "limit"
        label = f"{lim.get('group') or ''} {name}".strip()
        if any(w.name == label or w.name.casefold() == niceish(label) for w in windows):
            continue
        windows.append(Window(label, shown_percent(float(lim["percent"])), parse_iso(lim.get("resets_at"))))
    extra: dict = {}
    eu = doc.get("extra_usage")
    if isinstance(eu, dict) and eu.get("is_enabled"):
        used, limit = eu.get("used_credits"), eu.get("monthly_limit")
        cur = eu.get("currency") or "USD"
        if used is not None and limit:
            # Values are reported in cents.
            extra["extra usage"] = f"{used / 100:.2f} / {limit / 100:.2f} {cur}"
        elif eu.get("utilization") is not None:
            extra["extra usage"] = pct(float(eu["utilization"]))
    resets = reset_credits(doc)
    if resets is not None:
        extra["banked_resets"] = resets
    return windows, extra


def niceish(label: str) -> str:
    """"weekly Fable" -> "7d fable": the same limit under its two spellings."""
    m = label.split(" ", 1)
    if len(m) == 2 and m[0].casefold() in ("weekly", "7d", "seven_day"):
        return "7d " + m[1].casefold()
    return label.casefold()


# Claude gives a usage reset now and then (claude.ai, Settings > Usage > Resets: one that refills the
# 5h or the weekly limit, with an expiry). Whether the OAuth usage document carries them is not
# known (no field seen as of 2026-12); these are the shapes Codex uses for the same thing, so a
# list or count under a key like these shows up the way Codex's does.
_RESET_KEYS = ("rate_limit_reset_credits", "reset_credits", "usage_reset_credits", "resets", "usage_resets")


def reset_credits(doc) -> dict | None:
    if not isinstance(doc, dict):
        return None
    for key in _RESET_KEYS:
        v = doc.get(key)
        if isinstance(v, list):
            credits = [c for c in v if isinstance(c, dict)]
            out = [{"title": c.get("title") or c.get("name") or c.get("kind") or c.get("type"),
                    "expires_at": c.get("expires_at") or c.get("expiresAt")} for c in credits]
            return {"available": len(out), "credits": out}
        if isinstance(v, dict):
            n = v.get("available") if isinstance(v.get("available"), int) else v.get("count")
            lst = v.get("credits") or v.get("items")
            out = {"available": n if isinstance(n, int) and not isinstance(n, bool) else None}
            if isinstance(lst, list):
                out["credits"] = [{"title": c.get("title") or c.get("kind"), "expires_at": c.get("expires_at")}
                                  for c in lst if isinstance(c, dict)]
                if out["available"] is None:
                    out["available"] = len(out["credits"])
            if out["available"] is not None or "credits" in out:
                return out
        if isinstance(v, int) and not isinstance(v, bool):
            return {"available": v}
    return None


def doc_shape(doc, depth: int = 0):
    """Key names and value types only (never a value): what the usage document holds, for the log."""
    if isinstance(doc, dict) and depth < 3:
        return {k: doc_shape(v, depth + 1) for k, v in doc.items()}
    if isinstance(doc, list):
        return [doc_shape(doc[0], depth + 1)] if doc and depth < 3 else []
    return type(doc).__name__


_shapes_logged: set[str] = set()


NO_CLAUDE_CODE = ("Claude Code is not included in this plan; the usage endpoint says OAuth is not allowed for "
                  "this organization (subscribe to Pro or Max to use it)")
USAGE_BACKOFF_MAX = 3600
# The usage endpoint limits each login: a 429 carries Retry-After (about 20 min, seen 2026-10-18 on a
# Free login). Asking again before then only gets more 429s, so the login is left alone until then.
_usage_blocked: dict[str, float] = {}  # _profile_key() -> epoch


def fetch_usage(account: Account, refresh_tokens: bool = False) -> Usage:
    try:
        return _fetch_usage(account, refresh_tokens)
    except ProviderError as e:
        # No subscription (Claude Code cached its org as Free, or the endpoints said so): the login
        # may be fine or not, but there is nothing to log in for. Shown as "no subscription", with
        # its email and plan, instead of a login prompt.
        if str(e) == NO_CLAUDE_CODE or _cached_free(account):
            email, _ = _cached_identity(account)
            u = Usage(account=account.name, provider="claude", ok=False, email=email, plan="free",
                      error=NO_CLAUDE_CODE)
            u._plan_from_cache = True  # not a live reading: never recorded as "seen Free" (planlog)
            return u
        raise


def _cached_free(account: Account) -> bool:
    return _oauth_account(account).get("organizationType") == "claude_free"


def _fetch_usage(account: Account, refresh_tokens: bool = False) -> Usage:
    creds = load_creds(account)
    if creds is None:
        raise ProviderError(f"not logged in (no credentials in {account.home_path}); run `redline login {account.name}`")
    oauth = creds.oauth
    if creds.expired:
        if not refresh_tokens:
            raise ProviderError(
                "access token expired; run `claude` in this account once, or pass --refresh-tokens"
            )
        refresh(creds)
        oauth = creds.oauth
    token = oauth.get("accessToken")
    if not token:
        raise ProviderError("credentials have no access token; log in again")

    key = _profile_key(account, creds)
    wait = _usage_blocked.get(key, 0) - time.time()
    if wait > 0:
        return _unfetched(account, creds, key, _usage_limited(wait))
    try:
        try:
            doc = request_json("GET", USAGE_URL, headers=_headers(token))
        except HTTPStatusError as e:
            if e.status == 401 and refresh_tokens and creds.source == "file":
                refresh(creds, force=True)
                doc = request_json("GET", USAGE_URL, headers=_headers(creds.oauth["accessToken"]))
            else:
                raise
    except HTTPStatusError as e:
        if e.status == 403 and "oauth_not_allowed_for_organization" in e.body:
            # A Free plan (a lapsed subscription too): the login is fine, the plan has no Claude Code.
            # Logging in again or waking can't change that, so don't say the token is at fault.
            return _unfetched(account, creds, key, NO_CLAUDE_CODE, usage_ok=False)
        if e.status in (401, 403):
            # Ask the profile endpoint (another door, same token) whose fault it is: a login it still
            # accepts is not signed out, and a plan it calls Free has no subscription.
            seen = _refused_why(account, creds, key)
            if seen is not None:
                return seen
            if e.status == 401:
                raise ProviderError("unauthorized (token expired or revoked); run `claude` in this account or pass --refresh-tokens") from None
            raise ProviderError("forbidden: token lacks the user:profile scope (re-run `claude /login`)") from None
        if e.status == 429:
            after = _retry_after(e)
            if after:
                _usage_blocked[key] = time.time() + min(after, USAGE_BACKOFF_MAX)
            return _unfetched(account, creds, key, _usage_limited(after))
        raise
    _usage_blocked.pop(key, None)
    if key not in _shapes_logged:
        from ..applog import log

        _shapes_logged.add(key)
        log.info("claude usage fields: %s", json.dumps(doc_shape(doc))[:1500])

    windows, extra = parse_usage(doc)
    email, org = _cached_identity(account)
    cached = _oauth_account(account)
    prof = _profile(_profile_key(account, creds), creds.oauth["accessToken"], force=email is None,
                    hint=plan_hint(creds.oauth, cached), usage_ok=True)
    if email is None:
        a = prof.get("account") or {}
        email = a.get("email_address") or a.get("email")
    plan = plan_of(creds.oauth, prof, cached)
    return Usage(
        account=account.name, provider="claude", ok=True,
        email=email, plan=plan, windows=windows, extra=extra,
        **({} if plan == "free" else paid_until(prof)),
    )


def _refused_why(account: Account, creds: Creds, key: str) -> Usage | None:
    """The usage endpoint refused the token: a Usage saying why, when the profile can tell."""
    try:
        prof = request_json("GET", PROFILE_URL, headers=_headers(creds.oauth["accessToken"])) or {}
    except (HTTPStatusError, ProviderError):
        return None
    if not (prof.get("organization") or prof.get("account")):
        return None
    hit = _profiles.get(key)
    _profiles[key] = (time.time(), prof, hit[2] if hit else ())
    _live[key] = bool((prof.get("organization") or {}).get("organization_type"))
    if (prof.get("organization") or {}).get("organization_type") == "claude_free":
        return _unfetched(account, creds, key, NO_CLAUDE_CODE, usage_ok=False)
    return _unfetched(account, creds, key, REFUSED)


REFUSED = "the usage endpoint refused this login, though the login itself still works; try again later"


def _usage_limited(wait: float | None) -> str:
    if wait:
        return f"rate limited by the usage endpoint; next try in {max(1, round(wait / 60))} min"
    return "rate limited by the usage endpoint; poll less often"


def _unfetched(account: Account, creds: Creds, key: str, error: str, usage_ok: bool | None = None) -> Usage:
    """No numbers this time, but whose login it is and its plan still come from the profile endpoint."""
    email = _cached_identity(account)[0]
    cached = _oauth_account(account)
    prof = _profile(key, creds.oauth["accessToken"], force=email is None, hint=plan_hint(creds.oauth, cached),
                    usage_ok=usage_ok)
    if email is None:
        a = prof.get("account") or {}
        email = a.get("email_address") or a.get("email")
    plan = plan_of(creds.oauth, prof, cached)
    if plan == "free":  # its usage answers 403 or 429 by turns; either way the plan has no Claude Code
        error = NO_CLAUDE_CODE
    return Usage(
        account=account.name, provider="claude", ok=False, email=email, plan=plan, error=error,
        **({} if plan == "free" else paid_until(prof)),
    )


# organization_type -> plan, the way Claude Code maps it (2.1.282); "claude_free" has no subscription
PLANS = {"claude_max": "max", "claude_pro": "pro", "claude_team": "team", "claude_enterprise": "enterprise"}


def plan_of(oauth: dict, prof: dict, cached: dict) -> str | None:
    """The plan the login is on now: "max 20x", "pro", ..., "free" without a subscription.

    subscriptionType in .credentials.json is the plan on the day of the login (a token refresh doesn't
    update it): a Max that lapsed to Free kept showing as Max 20x, a Pro upgraded to Max as Pro. The
    profile says it live; Claude Code's cached oauthAccount comes next, the stored subscriptionType last.
    """
    org = prof.get("organization") or {}
    if org.get("organization_type"):
        kind, tier = org["organization_type"], org.get("rate_limit_tier")
    else:
        kind, tier = cached.get("organizationType"), cached.get("organizationRateLimitTier")
    if kind == "claude_free":
        return "free"
    plan = PLANS.get(kind) if kind else None
    if plan is None:
        plan, tier = oauth.get("subscriptionType"), None
    tier = tier or oauth.get("rateLimitTier") or ""
    if plan == "max" and "20x" in tier:
        return "max 20x"
    if plan == "max" and "5x" in tier:
        return "max 5x"
    return plan


def org_uuid(account: Account) -> str | None:
    """The claude.ai organization of the login in this home, live from the profile endpoint
    (Claude Code's cached copy if that can't be reached). Used to tell whose Console session it is."""
    creds = load_creds(account)
    if creds is None or not creds.oauth.get("accessToken"):
        raise ProviderError("not logged in")
    try:
        if creds.expired:
            refresh(creds, manual=True)
        prof = request_json("GET", PROFILE_URL, headers=_headers(creds.oauth["accessToken"])) or {}
        uuid = (prof.get("organization") or {}).get("uuid")
    except ProviderError:
        uuid = None
    if not (isinstance(uuid, str) and uuid):
        uuid = _oauth_account(account).get("organizationUuid")
    return uuid if isinstance(uuid, str) and uuid else None


# The plan comes from the profile. It used to be kept 6 h, so a plan change (Pro -> Max, a lapse to
# Free) showed only hours later. Now it is read again every 30 min, at once on a manual sync, and
# at once whenever something says the plan may have changed (plan_hint, plan_signal).
PROFILE_TTL = 30 * 60
SIGNAL_MIN = 5 * 60  # a usage answer that contradicts the plan re-reads it, at most this often
_profiles: dict[str, tuple[float, dict, tuple]] = {}  # login -> (fetched, profile, plan_hint when read)
# login -> did the last _profile() give a profile read within PROFILE_TTL (not a stale copy after an error)
_live: dict[str, bool] = {}


def plan_live(account: Account) -> bool:
    """The plan of the last fetch for this login came from a profile read just now (or within
    PROFILE_TTL), not from Claude Code's local cache or an old copy kept after an error."""
    creds = load_creds(account)
    return bool(creds) and _live.get(_profile_key(account, creds), False)


def expire_profiles() -> None:
    """A manual sync: read every login's plan again on this poll."""
    for key, (_, prof, hint) in list(_profiles.items()):
        _profiles[key] = (0.0, prof, hint)


def plan_hint(oauth: dict, cached: dict) -> tuple:
    """What the local files say about the plan. Claude Code rewrites its cached oauthAccount (and a
    new login its subscriptionType) when the plan changes: a different hint means read the profile."""
    return (oauth.get("subscriptionType"), oauth.get("rateLimitTier"),
            cached.get("organizationType"), cached.get("organizationRateLimitTier"))


def plan_signal(prof: dict, usage_ok: bool | None) -> bool:
    """The usage endpoint disagrees with the cached plan: a Free plan whose usage answers (it was
    upgraded), or a paid one the endpoint now refuses (it lapsed)."""
    if usage_ok is None or not prof:
        return False
    kind = (prof.get("organization") or {}).get("organization_type")
    if not kind:
        return False
    return (kind == "claude_free") == usage_ok


def _profile_key(account: Account, creds: Creds) -> str:
    """Whose profile this is. Not the directory: the default one (~/.claude) changes hands on a switch."""
    uuid, email = login_ref(account)
    if uuid or email:
        return f"login:{uuid or ''}:{email or ''}"
    return "token:" + token_id(creds.oauth.get("refreshToken") or creds.oauth.get("accessToken") or "")


def _profile(key: str, token: str, force: bool = False, hint: tuple = (), usage_ok: bool | None = None) -> dict:
    hit = _profiles.get(key)
    age = time.time() - hit[0] if hit else 0.0
    if (hit and not force and age < PROFILE_TTL and hit[2] == hint
            and not (age >= SIGNAL_MIN and plan_signal(hit[1], usage_ok))):
        _live[key] = bool((hit[1].get("organization") or {}).get("organization_type"))
        return hit[1]
    try:
        prof = request_json("GET", PROFILE_URL, headers=_headers(token)) or {}
    except ProviderError:
        _live[key] = False  # an old copy, or nothing: not a reading of the plan now
        return hit[1] if hit else {}
    _live[key] = bool((prof.get("organization") or {}).get("organization_type"))
    from ..applog import log

    if hit is None:
        log.info("claude profile fields: organization=%s account=%s",
                 sorted((prof.get("organization") or {}).keys()), sorted((prof.get("account") or {}).keys()))
    else:
        was = (hit[1].get("organization") or {}), (prof.get("organization") or {})
        if (was[0].get("organization_type"), was[0].get("rate_limit_tier")) != (
                was[1].get("organization_type"), was[1].get("rate_limit_tier")):
            log.info("claude plan changed: %s/%s -> %s/%s", was[0].get("organization_type"),
                     was[0].get("rate_limit_tier"), was[1].get("organization_type"), was[1].get("rate_limit_tier"))
    _profiles[key] = (time.time(), prof, hint)
    return prof


_UNTIL_KEYS = ("subscription_ends_at", "subscription_end_date", "subscription_expires_at", "current_period_end",
               "period_end", "renews_at", "renewal_date", "next_billing_date", "next_charge_date", "paid_until")


def paid_until(prof: dict) -> dict:
    """{renews_at, renews_kind} for Usage. The OAuth profile has no end date (checked up to Claude
    Code 2.1.283), only organization.subscription_created_at; monthly plans renew on that day of
    the month, so the console rolls it forward. An explicit end date wins if one ever shows up."""
    org = prof.get("organization") or {}
    for part in (org, prof.get("account") or {}):
        for k in _UNTIL_KEYS:
            d = _date(part.get(k))
            if d:
                return {"renews_at": d, "renews_kind": "end"}
    d = _date(org.get("subscription_created_at"))
    return {"renews_at": d, "renews_kind": "start"} if d else {}


def _date(v) -> str | None:
    if isinstance(v, (int, float)) and v > 0:
        return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, timezone.utc).isoformat()
    if isinstance(v, str) and v:
        d = parse_iso(v)
        return d.isoformat() if d else None
    return None
