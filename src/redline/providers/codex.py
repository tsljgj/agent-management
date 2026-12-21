"""OpenAI Codex CLI (ChatGPT Free / paid plan login).

Credentials: $CODEX_HOME/auth.json
Usage:       GET https://chatgpt.com/backend-api/wham/usage
"""

from __future__ import annotations

import base64
import json
import math
import platform
from datetime import datetime, timezone

from ..config import Account
from ..http import HTTPStatusError, request_json
from ..models import ProviderError, Usage, Window
from ._util import cli_lock, from_epoch, parse_iso, read_json, same_login, token_id, write_json_atomic

USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"
RESET_CREDITS_URL = "https://chatgpt.com/backend-api/wham/rate-limit-reset-credits"
TOKEN_URL = "https://auth.openai.com/oauth/token"
CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
# Identify like the Codex CLI does (chatgpt.com's edge is picky about unknown clients).
ORIGINATOR = "codex_cli_rs"
USER_AGENT = f"{ORIGINATOR}/0.50.0 ({platform.system()} {platform.release()}; {platform.machine() or 'unknown'}) redline"
AUTH_CLAIM = "https://api.openai.com/auth"
PROFILE_CLAIM = "https://api.openai.com/profile"


def _auth_path(account: Account):
    return account.home_path / "auth.json"


def load_auth(account: Account) -> dict | None:
    doc = read_json(_auth_path(account))
    if doc and (doc.get("tokens") or {}).get("access_token"):
        return doc
    return None


def has_credentials(account: Account) -> bool:
    return load_auth(account) is not None


def chatgpt_user_id(tokens: dict) -> str | None:
    """The person signed in. chatgpt_account_id is the workspace: Team / Business seats share it."""
    for token in (tokens.get("id_token"), tokens.get("access_token")):
        claims = jwt_claims(token)
        auth = claims.get(AUTH_CLAIM) if isinstance(claims.get(AUTH_CLAIM), dict) else {}
        user = auth.get("chatgpt_user_id") or auth.get("user_id") or claims.get("sub")
        if isinstance(user, str) and user:
            return user
    return None


def jwt_claims(token: str | None) -> dict:
    """Decode a JWT payload without verifying it (display purposes only)."""
    if not token or token.count(".") < 2:
        return {}
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(payload))
    except (ValueError, json.JSONDecodeError):
        return {}


def _window_label(seconds: int | None, fallback: str) -> str:
    seconds = _num(seconds)
    if seconds is None or seconds <= 0:
        return fallback
    hours = seconds / 3600
    if hours < 24:
        return f"{hours:g}h"
    return f"{hours / 24:g}d"


def _parse_rate_limit(rl: dict | None, prefix: str = "") -> list[Window]:
    out: list[Window] = []
    if not isinstance(rl, dict):
        return out
    now = datetime.now(timezone.utc).timestamp()
    for key, fallback in (("primary_window", "primary"), ("secondary_window", "secondary")):
        w = rl.get(key)
        if not isinstance(w, dict):
            continue
        raw_reset = _num(w.get("reset_at"))
        raw_after = _num(w.get("reset_after_seconds"))
        reset = raw_reset if raw_reset is not None and raw_reset > 0 else None
        if reset is None and raw_after is not None and raw_after > 0:
            reset = now + raw_after
        try:
            resets_at = from_epoch(reset)
        except (OverflowError, OSError, ValueError):
            resets_at = None
        label = (prefix + _window_label(w.get("limit_window_seconds"), fallback)).strip()
        out.append(Window(label, _num(w.get("used_percent")), resets_at, raw_reset, raw_after))
    return out


def parse_usage(doc: dict) -> tuple[list[Window], dict]:
    windows = _parse_rate_limit(doc.get("rate_limit"))
    for extra_rl in doc.get("additional_rate_limits") or []:
        if isinstance(extra_rl, dict):
            name = extra_rl.get("limit_name") or extra_rl.get("metered_feature") or "extra"
            windows += _parse_rate_limit(extra_rl.get("rate_limit"), prefix=f"{name} ")
    # Alert baselines are keyed by label: limits sharing one (same or missing limit_name)
    # would overwrite each other every poll and alert each time.
    seen: dict[str, int] = {}
    for w in windows:
        seen[w.name] = seen.get(w.name, 0) + 1
        if seen[w.name] > 1:
            w.name = f"{w.name} #{seen[w.name]}"
    extra: dict = {}
    c = credits(doc.get("credits"))
    if c:
        extra["credits"] = c
    resets = banked_resets(doc.get("rate_limit_reset_credits"))
    if resets is not None:
        extra["banked_resets"] = resets
    rl = doc.get("rate_limit")
    if isinstance(rl, dict) and rl.get("limit_reached"):
        extra["status"] = "LIMIT REACHED"
    if isinstance(rl, dict) and (rl.get("limit_reached") is False or rl.get("allowed") is True):
        # The percentage is rounded: 100 while Codex still says the limit is not reached means
        # "99 and up", still usable (the user saw it, 2026-12). Kept just under full, not MAX.
        for w in windows:
            if w.used_percent is not None and w.used_percent >= 100:
                w.used_percent = AT_CAP
    return windows, extra


AT_CAP = 99.9


def _num(v) -> float | None:
    if isinstance(v, bool):
        return None
    try:
        value = float(v)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def credits(c) -> str | None:
    """Extra credits on top of the plan's windows (bought, or granted by OpenAI), e.g. "12.5" or
    "12.5 (~40-60 msgs)". Shown whenever there is a balance, even if has_credits says otherwise."""
    if not isinstance(c, dict):
        return None
    if c.get("unlimited"):
        return "unlimited"
    bal = _num(c.get("balance"))
    if bal is None or (not bal and not c.get("has_credits")):
        return None
    text = f"{bal:g}"
    msgs = c.get("approx_local_messages")
    if isinstance(msgs, (list, tuple)) and len(msgs) == 2 and all(_num(m) is not None for m in msgs):
        lo, hi = (int(_num(m)) for m in msgs)
        text += f" (~{lo}-{hi} msgs)" if lo != hi else f" (~{lo} msgs)"
    elif _num(msgs) is not None:
        text += f" (~{int(_num(msgs))} msgs)"
    return text


def _reset_credit_time(value) -> str | None:
    """Normalize service dates to UTC without guessing an unreported expiry."""
    number = _num(value)
    try:
        date = (from_epoch(number) if number is not None and number > 0 else
                parse_iso(value) if isinstance(value, str) and number is None else None)
        return date.astimezone(timezone.utc).isoformat() if date else None
    except (OverflowError, OSError, ValueError):
        return None


def banked_resets(value) -> dict | None:
    """Keep banked resets separate from purchased credits and current applicability.

    The usage endpoint can report available resets while none are applicable to
    the current limits. Missing counts are unknown, not zero.
    """
    if not isinstance(value, dict):
        return None
    result: dict = {}
    for source, target in (("available_count", "available"), ("applicable_available_count", "applicable")):
        count = _num(value.get(source))
        if count is not None and count >= 0 and count.is_integer():
            result[target] = int(count)
    if isinstance(value.get("credits"), list):
        result["credits"] = []
        for credit in value["credits"]:
            if not isinstance(credit, dict) or credit.get("status") != "available":
                continue
            result["credits"].append({
                "id": credit.get("id") if isinstance(credit.get("id"), str) else None,
                "title": credit.get("title") if isinstance(credit.get("title"), str) else None,
                "granted_at": _reset_credit_time(credit.get("granted_at")),
                "expires_at": _reset_credit_time(credit.get("expires_at")),
            })
        result["credits"].sort(key=lambda c: (c["expires_at"] is None, c["expires_at"] or ""))
    return result or None


def _fetch_banked_reset_details(auth: dict, extra: dict) -> None:
    resets = extra.get("banked_resets")
    if resets is None or resets.get("available") == 0 or "credits" in resets:
        return
    # /usage only supplies counts. Details are optional: failure here must not
    # discard valid quota windows or turn a logged-in account into an error.
    try:
        details = banked_resets(request_json("GET", RESET_CREDITS_URL, headers=_headers(auth)))
    except ProviderError:
        return
    if details is not None:
        resets.update(details)


MOVED = "login moved while refreshing; retry"
REJECTED = "access token expired and the refresh token was rejected; log in again"
# What the token endpoint says about a refresh token that will never work again.
_DEAD = ("invalid_grant", "refresh_token_reused", "refresh_token_expired", "refresh_token_invalidated")
# A rejected refresh token, per auth.json: background refreshes don't send it again until the file
# holds another one (it would be POSTed on every poll forever). A manual wake still tries.
_rejected: dict[str, str] = {}  # str(path) -> token_id(refresh token)


def login_ref(auth: dict | None) -> tuple[str | None, str | None]:
    """(ChatGPT account id, email) of a login; either None when unknown."""
    tokens = (auth or {}).get("tokens") or {}
    claims = jwt_claims(tokens.get("id_token"))
    account_id = tokens.get("account_id") or (claims.get(AUTH_CLAIM) or {}).get("chatgpt_account_id")
    email = claims.get("email") or (claims.get(PROFILE_CLAIM) or {}).get("email")
    return (account_id if isinstance(account_id, str) and account_id else None,
            email.strip().casefold() if isinstance(email, str) and email.strip() else None)


def refresh(account: Account, auth: dict, manual: bool = False) -> dict:
    """Refresh tokens and write them back to auth.json.

    OpenAI refresh tokens are single-use, so the new ones must be persisted or the
    Codex CLI will fail with `refresh_token_reused`.
    manual: someone asked for it (wake), so try even a refresh token that was rejected before.
    """
    with cli_lock(account.home_path):  # redline's own lock: a default-login switch moves this file
        current = read_json(_auth_path(account))
        if (current is None or not (current.get("tokens") or {}).get("access_token")
                or not same_login(login_ref(auth), login_ref(current))):
            raise ProviderError(MOVED)  # a default-login switch or another login: not ours to adopt
        if (current.get("tokens") or {}).get("refresh_token") != (auth.get("tokens") or {}).get("refresh_token"):
            return current  # refreshed by someone else meanwhile
        return _refresh_locked(account, current, manual)


def _refresh_locked(account: Account, auth: dict, manual: bool = False) -> dict:
    rt = (auth.get("tokens") or {}).get("refresh_token")
    if not rt:
        raise ProviderError("token rejected and no refresh token stored; run `codex login` again")
    path = str(_auth_path(account))
    if not manual and _rejected.get(path) == token_id(rt):
        raise ProviderError(REJECTED)
    try:
        resp = request_json(
            "POST", TOKEN_URL,
            json_body={"client_id": CLIENT_ID, "grant_type": "refresh_token", "refresh_token": rt},
        )
    except HTTPStatusError as e:
        if e.status in (400, 401) and any(code in e.body for code in _DEAD):
            _rejected[path] = token_id(rt)
            raise ProviderError(REJECTED) from None
        raise
    _rejected.pop(path, None)
    # Write only over the login we refreshed: a switch or a fresh login that landed meanwhile
    # must not get this login's tokens.
    latest = read_json(_auth_path(account))
    if (latest is None or (latest.get("tokens") or {}).get("refresh_token") != rt
            or not same_login(login_ref(auth), login_ref(latest))):
        from ..applog import log

        log.warning("codex token refresh: %s changed during the refresh; not writing", path)
        raise ProviderError(MOVED)
    tokens = dict(latest.get("tokens") or {})
    for k in ("id_token", "access_token", "refresh_token"):
        if resp.get(k):
            tokens[k] = resp[k]
    latest["tokens"] = tokens
    latest["last_refresh"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    write_json_atomic(_auth_path(account), latest)
    return latest


def identity(account: Account) -> str | None:
    auth = load_auth(account)
    if not auth:
        return None
    c = jwt_claims(auth["tokens"].get("id_token"))
    return c.get("email") or (c.get(PROFILE_CLAIM) or {}).get("email")


def token_state(account: Account) -> str:
    auth = load_auth(account)
    if auth is None:
        return "missing"
    exp = jwt_claims(auth["tokens"]["access_token"]).get("exp")
    if exp and exp < datetime.now(timezone.utc).timestamp() + 60:
        return "expired" if auth["tokens"].get("refresh_token") else "missing"
    return "ok"


def refresh_account(account: Account, manual: bool = False) -> None:
    auth = load_auth(account)
    if auth is None:
        raise ProviderError("not logged in")
    refresh(account, auth, manual=manual)


def _headers(auth: dict) -> dict[str, str]:
    tokens = auth["tokens"]
    h = {"Authorization": f"Bearer {tokens['access_token']}", "User-Agent": USER_AGENT, "originator": ORIGINATOR}
    account_id = tokens.get("account_id") or jwt_claims(tokens.get("id_token")).get(AUTH_CLAIM, {}).get(
        "chatgpt_account_id"
    )
    if account_id:
        h["ChatGPT-Account-Id"] = account_id
    if jwt_claims(tokens.get("id_token")).get(AUTH_CLAIM, {}).get("chatgpt_account_is_fedramp"):
        h["X-OpenAI-Fedramp"] = "true"
    return h


_credits_logged: set[str] = set()


def fetch_usage(account: Account, refresh_tokens: bool = False) -> Usage:
    auth = load_auth(account)
    if auth is None:
        doc = read_json(_auth_path(account))
        if doc and doc.get("OPENAI_API_KEY"):
            raise ProviderError("logged in with an API key; usage limits only exist for ChatGPT logins")
        raise ProviderError(
            f"not logged in (no ChatGPT tokens in {_auth_path(account)}; if you use "
            f"cli_auth_credentials_store=keyring this tool can't read them); run `redline login {account.name}`"
        )

    exp = jwt_claims(auth["tokens"]["access_token"]).get("exp")
    if exp and exp < datetime.now(timezone.utc).timestamp() + 60 and refresh_tokens:
        auth = refresh(account, auth)

    try:
        doc = request_json("GET", USAGE_URL, headers=_headers(auth))
    except HTTPStatusError as e:
        if e.status == 401 and refresh_tokens:
            auth = refresh(account, auth)
            doc = request_json("GET", USAGE_URL, headers=_headers(auth))
        elif e.status == 401:
            raise ProviderError("unauthorized (token expired); run `codex` in this account or pass --refresh-tokens") from None
        else:
            raise

    windows, extra = parse_usage(doc)
    _fetch_banked_reset_details(auth, extra)
    if account.key not in _credits_logged:
        from ..applog import log

        _credits_logged.add(account.key)
        log.info("codex %s credits: %s", account.name, json.dumps(doc.get("credits"))[:300])
    id_claims = jwt_claims(auth["tokens"].get("id_token"))
    email = id_claims.get("email") or (id_claims.get(PROFILE_CLAIM) or {}).get("email")
    plan = doc.get("plan_type") or (id_claims.get(AUTH_CLAIM) or {}).get("chatgpt_plan_type")
    return Usage(
        account=account.name, provider="codex", ok=True,
        email=email, plan=plan, windows=windows, extra=extra,
        renews_at=paid_until(id_claims), renews_kind="end",
    )


def paid_until(id_claims: dict) -> str | None:
    """The id_token says until when the ChatGPT subscription is paid (as of the last token refresh)."""
    v = (id_claims.get(AUTH_CLAIM) or {}).get("chatgpt_subscription_active_until")
    d = from_epoch(v) if isinstance(v, (int, float)) else parse_iso(v) if isinstance(v, str) else None
    return d.isoformat() if d else None
