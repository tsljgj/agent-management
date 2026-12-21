import base64
import json
import sys
import time
from datetime import datetime, timezone

import pytest

from redline import cli
from redline.config import Account, load_accounts
from redline.providers import claude, codex, fetch_usage
from redline.models import pct, spent


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("REDLINE_HOME", str(tmp_path / "am"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    (tmp_path / "home").mkdir()
    return tmp_path


def _jwt(claims: dict) -> str:
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{enc({'alg': 'none'})}.{enc(claims)}.sig"


def _claude_account(tmp_path, name="c1", expires_in=3600):
    home = tmp_path / name
    home.mkdir()
    (home / ".credentials.json").write_text(json.dumps({
        "claudeAiOauth": {
            "accessToken": "at-old", "refreshToken": "rt-old",
            "expiresAt": int((time.time() + expires_in) * 1000),
            "scopes": ["user:inference", "user:profile"],
            "subscriptionType": "max", "rateLimitTier": "default_claude_max_20x",
        },
        "mcpOAuth": {"keep": "me"},
    }))
    (home / ".claude.json").write_text(json.dumps({"oauthAccount": {"emailAddress": f"{name}@x.com"}}))
    return Account(name=name, provider="claude", home=str(home))


CLAUDE_USAGE = {
    "five_hour": {"utilization": 42.0, "resets_at": "2030-01-01T10:00:00.123Z"},
    "seven_day": {"utilization": 12.5, "resets_at": "2030-01-05T00:00:00Z"},
    "seven_day_opus": None,
    "extra_usage": {"is_enabled": True, "monthly_limit": 5000, "used_credits": 1234, "currency": "USD"},
}

CODEX_USAGE = {
    "plan_type": "pro",
    "rate_limit": {
        "allowed": True, "limit_reached": False,
        "primary_window": {"used_percent": 30, "limit_window_seconds": 18000, "reset_after_seconds": 100, "reset_at": 1893456000},
        "secondary_window": {"used_percent": 70, "limit_window_seconds": 604800, "reset_after_seconds": 100, "reset_at": 1893900000},
    },
    "credits": {"has_credits": True, "unlimited": False, "balance": "12.5"},
}


def test_claude_parse_usage():
    windows, extra = claude.parse_usage(CLAUDE_USAGE)
    # one point under the endpoint's number, as Claude itself shows it
    assert [(w.name, w.used_percent) for w in windows] == [("5h", 41.0), ("7d", 11.5)]
    assert windows[0].resets_at == datetime(2030, 1, 1, 10, 0, 0, 123000, tzinfo=timezone.utc)
    assert extra == {"extra usage": "12.34 / 50.00 USD"}


def test_claude_percent_reads_one_less_and_100_reads_99_still_usable():
    assert claude.shown_percent(42.0) == 41.0
    assert claude.shown_percent(0.4) == 0.0 and claude.shown_percent(0) == 0.0
    assert claude.shown_percent(100.0) == claude.AT_CAP and claude.shown_percent(99.5) == 98.5
    assert not spent(claude.shown_percent(100.0)) and pct(claude.shown_percent(100.0)) == "99%"
    windows, _ = claude.parse_usage({"five_hour": {"utilization": 100, "resets_at": None},
                                     "limits": [{"percent": 1, "group": "7d", "scope": {"model": {"id": "x"}}}]})
    assert [(w.name, w.used_percent) for w in windows] == [("5h", claude.AT_CAP), ("7d x", 0.0)]


def test_claude_reads_every_weekly_window_by_its_key_and_fable_once():
    doc = {"five_hour": {"utilization": 10, "resets_at": "2026-12-22T03:00:00Z"},
           "seven_day": {"utilization": 30, "resets_at": "2026-12-25T00:00:00Z"},
           "seven_day_fable": {"utilization": 51, "resets_at": "2026-12-25T00:00:00Z"},
           "seven_day_oauth_apps": None, "extra_usage": {"is_enabled": False},
           "limits": [{"percent": 50, "group": "weekly", "scope": {"model": {"display_name": "Fable"}}}]}
    windows, _ = claude.parse_usage(doc)
    assert [(w.name, w.used_percent) for w in windows] == [("5h", 9.0), ("7d", 29.0), ("7d fable", 50.0)]
    assert windows[0].resets_at is not None


def test_claude_reset_credits_show_like_codex_when_the_document_has_them():
    _, extra = claude.parse_usage({"reset_credits": [{"title": "5h reset", "expires_at": "2026-12-30T00:00:00Z"}]})
    assert extra["banked_resets"] == {"available": 1, "credits": [{"title": "5h reset", "expires_at": "2026-12-30T00:00:00Z"}]}
    assert "banked_resets" not in claude.parse_usage({})[1]
    assert claude.doc_shape({"a": {"b": 1.5}, "c": [{"d": "x"}]}) == {"a": {"b": "float"}, "c": [{"d": "str"}]}


def test_codex_parse_usage():
    windows, extra = codex.parse_usage(CODEX_USAGE)
    assert [(w.name, w.used_percent) for w in windows] == [("5h", 30.0), ("7d", 70.0)]
    assert windows[1].resets_at == datetime.fromtimestamp(1893900000, tz=timezone.utc)
    assert extra == {"credits": "12.5"}


def test_codex_credits_shown_whenever_there_is_a_balance():
    assert codex.credits({"has_credits": False, "unlimited": False, "balance": "25"}) == "25"
    assert codex.credits({"has_credits": True, "balance": "0"}) == "0"
    assert codex.credits({"has_credits": False, "balance": "0"}) is None
    assert codex.credits({"has_credits": False, "balance": None}) is None
    assert codex.credits({"unlimited": True}) == "unlimited"
    assert codex.credits({"has_credits": True, "balance": "12.50", "approx_local_messages": [40, 60]}) == "12.5 (~40-60 msgs)"
    assert codex.credits(None) is None


def test_keychain_service_name(tmp_path):
    default = Account("d", "claude", "~/.claude")
    assert claude.keychain_service(default) == "Claude Code-credentials"
    custom = Account("w", "claude", "/Users/me/.claude-work")
    svc = claude.keychain_service(custom)
    assert svc.startswith("Claude Code-credentials-") and len(svc) == len("Claude Code-credentials-") + 8


def test_claude_fetch(tmp_path, monkeypatch):
    acct = _claude_account(tmp_path)
    seen = {}

    def fake(method, url, headers=None, **kw):
        if url == claude.PROFILE_URL:
            return {"organization": {"organization_type": "claude_max", "subscription_ends_at": "2026-10-15T00:00:00Z"}}
        seen.update(headers)
        assert url == claude.USAGE_URL
        return CLAUDE_USAGE

    monkeypatch.setattr(claude, "request_json", fake)
    claude._profiles.clear()
    u = fetch_usage(acct)
    assert u.ok and u.email == "c1@x.com" and u.plan == "max 20x"
    assert u.renews_at.startswith("2026-10-15")
    assert seen["anthropic-beta"] == "oauth-2025-04-20" and seen["Authorization"] == "Bearer at-old"


def test_claude_expired_without_refresh_does_not_touch_tokens(tmp_path, monkeypatch):
    acct = _claude_account(tmp_path, expires_in=-10)
    monkeypatch.setattr(claude, "request_json", lambda *a, **k: pytest.fail("no network expected"))
    u = fetch_usage(acct)
    assert not u.ok and "expired" in u.error


def test_claude_refresh_writes_back_rotated_tokens(tmp_path, monkeypatch):
    acct = _claude_account(tmp_path, expires_in=-10)

    def fake(method, url, headers=None, json_body=None, **kw):
        if url == claude.TOKEN_URL:
            assert json_body["refresh_token"] == "rt-old" and json_body["client_id"] == claude.CLIENT_ID
            # "claude-code/2.1.0" always gets a 429 from the token endpoint
            assert headers["User-Agent"] == claude.TOKEN_USER_AGENT != claude.USER_AGENT
            return {"access_token": "at-new", "refresh_token": "rt-new", "expires_in": 3600,
                    "refresh_token_expires_in": 30 * 86400}
        assert headers["Authorization"] == "Bearer at-new"
        return CLAUDE_USAGE

    monkeypatch.setattr(claude, "request_json", fake)
    u = fetch_usage(acct, refresh_tokens=True)
    assert u.ok
    saved = json.loads((acct.home_path / ".credentials.json").read_text())
    assert saved["claudeAiOauth"]["refreshToken"] == "rt-new"
    assert saved["claudeAiOauth"]["refreshTokenExpiresAt"] / 1000 - time.time() > 29 * 86400
    assert saved["claudeAiOauth"]["subscriptionType"] == "max"
    assert saved["mcpOAuth"] == {"keep": "me"}
    if sys.platform != "win32":
        assert (acct.home_path / ".credentials.json").stat().st_mode & 0o777 == 0o600


def test_claude_refresh_rate_limited_backs_off(tmp_path, monkeypatch):
    from redline.http import HTTPStatusError

    acct = _claude_account(tmp_path, expires_in=-10)
    calls = []

    def fake(method, url, **kw):
        calls.append(url)
        raise HTTPStatusError(429, '{"error": {"type": "rate_limit_error"}}', url)

    monkeypatch.setattr(claude, "request_json", fake)
    monkeypatch.setattr(claude, "_refresh_blocked", {})
    u1 = fetch_usage(acct, refresh_tokens=True)
    u2 = fetch_usage(acct, refresh_tokens=True)
    assert calls == [claude.TOKEN_URL]  # the second sync doesn't ask again
    assert not u1.ok and "rate limited" in u1.error and "next time you use this account" in u1.error
    assert not u2.ok and "next try in" in u2.error
    saved = json.loads((acct.home_path / ".credentials.json").read_text())
    assert saved["claudeAiOauth"]["refreshToken"] == "rt-old"  # untouched


def test_claude_refresh_backoff_is_shared_persisted_and_honours_retry_after(tmp_path, monkeypatch):
    from redline.http import HTTPStatusError

    a, b = _claude_account(tmp_path, "a", expires_in=-10), _claude_account(tmp_path, "b", expires_in=-10)
    calls = []

    def fake(method, url, **kw):
        calls.append(url)
        raise HTTPStatusError(429, "slow down", url, {"Retry-After": "120"})

    monkeypatch.setattr(claude, "request_json", fake)
    monkeypatch.setattr(claude, "_refresh_blocked", {})
    fetch_usage(a, refresh_tokens=True)
    u = fetch_usage(b, refresh_tokens=True)
    assert calls == [claude.TOKEN_URL]  # the other account waits too
    assert "next try in 2 min" in u.error
    monkeypatch.setattr(claude, "_refresh_blocked", {})  # a restart: the wait comes back from disk
    assert "next try in" in fetch_usage(b, refresh_tokens=True).error and len(calls) == 1

    monkeypatch.setattr(claude, "_refresh_blocked", {"until": time.time() - 1})
    monkeypatch.setattr(claude, "request_json", lambda m, url, **kw: {"access_token": "at-new", "expires_in": 3600}
                        if url == claude.TOKEN_URL else CLAUDE_USAGE)
    assert fetch_usage(a, refresh_tokens=True).ok
    assert not claude._backoff_path().exists()


def test_claude_manual_renew_tries_during_the_wait(tmp_path, monkeypatch):
    from redline.providers import refresh_account

    acct = _claude_account(tmp_path, expires_in=-10)
    monkeypatch.setattr(claude, "_refresh_blocked", {"until": time.time() + 600})
    monkeypatch.setattr(claude, "request_json", lambda m, url, **kw: {"access_token": "at-new", "expires_in": 3600})
    with pytest.raises(Exception, match="next try in"):
        refresh_account(acct)  # a background sync sits the wait out
    refresh_account(acct, manual=True)  # wake / ⟳ renew: someone asked, so try now
    assert json.loads((acct.home_path / ".credentials.json").read_text())["claudeAiOauth"]["accessToken"] == "at-new"
    assert not claude._backoff_path().exists()


def test_claude_refresh_rejected_asks_for_login(tmp_path, monkeypatch):
    from redline.http import HTTPStatusError

    acct = _claude_account(tmp_path, expires_in=-10)
    monkeypatch.setattr(claude, "request_json",
                        lambda m, url, **kw: (_ for _ in ()).throw(HTTPStatusError(400, '{"error": "invalid_grant"}', url)))
    u = fetch_usage(acct, refresh_tokens=True)
    assert not u.ok and "log in again" in u.error


def test_codex_fetch(tmp_path, monkeypatch):
    home = tmp_path / "cx"
    home.mkdir()
    id_token = _jwt({"email": "me@openai.test", "https://api.openai.com/auth": {"chatgpt_plan_type": "plus", "chatgpt_account_id": "acc-1",
                                                                              "chatgpt_subscription_active_until": "2026-11-02T08:00:00+00:00"}})
    (home / "auth.json").write_text(json.dumps({
        "OPENAI_API_KEY": None,
        "tokens": {"id_token": id_token, "access_token": _jwt({"exp": time.time() + 3600}), "refresh_token": "r", "account_id": "acc-1"},
    }))
    seen = {}
    monkeypatch.setattr(codex, "request_json", lambda m, url, headers=None, **k: seen.update(headers) or CODEX_USAGE)
    u = fetch_usage(Account("cx", "codex", str(home)))
    assert u.ok and u.email == "me@openai.test" and u.plan == "pro"
    assert seen["ChatGPT-Account-Id"] == "acc-1"
    assert u.renews_at.startswith("2026-11-02")


def test_missing_credentials_is_reported(tmp_path):
    u = fetch_usage(Account("nope", "codex", str(tmp_path / "missing")))
    assert not u.ok and "not logged in" in u.error


def test_cli_add_list_usage_json(tmp_path, monkeypatch, capsys):
    assert cli.main(["add", "claude", "work", "--note", "work acct"]) == 0
    acct = load_accounts()[0]
    assert acct.home_path.is_dir() and acct.env() == {"CLAUDE_CONFIG_DIR": str(acct.home_path)}
    assert cli.main(["add", "claude", "work"]) == 1  # duplicate

    src = _claude_account(tmp_path, "src")
    (acct.home_path / ".credentials.json").write_text((src.home_path / ".credentials.json").read_text())
    monkeypatch.setattr(claude, "request_json", lambda *a, **k: CLAUDE_USAGE)
    capsys.readouterr()
    assert cli.main(["usage", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out[0]["account"] == "work" and out[0]["windows"][0]["used_percent"] == 41.0

    assert cli.main(["usage"]) == 0
    text = capsys.readouterr().out
    assert "work" in text and "41%" in text and "resets in" in text

    assert cli.main(["env", "work"]) == 0
    assert "export CLAUDE_CONFIG_DIR=" in capsys.readouterr().out
    assert cli.main(["rm", "work"]) == 0 and load_accounts() == []


def test_cli_scan_default_homes(tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    (home / ".codex").mkdir()
    (home / ".codex" / "auth.json").write_text(json.dumps(
        {"OPENAI_API_KEY": None, "tokens": {"access_token": "x", "id_token": _jwt({"email": "a@b.c"})}}))
    assert cli.main(["scan"]) == 0
    accts = load_accounts()
    assert [a.name for a in accts] == ["a@b.c"] and accts[0].note == "a@b.c"
    assert cli.main(["scan"]) == 0  # idempotent
    assert len(load_accounts()) == 1


def test_claude_renewal_from_subscription_start():
    assert claude.paid_until({"organization": {"subscription_created_at": "2025-03-12T09:00:00Z"}}) == {
        "renews_at": "2025-03-12T09:00:00+00:00", "renews_kind": "start"}
    assert claude.paid_until({"organization": {}}) == {}


def test_set_renews(tmp_path, monkeypatch):
    from redline import actions

    monkeypatch.setenv("REDLINE_HOME", str(tmp_path / "rh"))
    actions.add_account("claude", "w", home=str(tmp_path / "w"))
    assert "renews 2026-10-03" in actions.dispatch("renew", {"name": "w", "date": "2026-10-03"})
    assert load_accounts()[0].renews == "2026-10-03"
    with pytest.raises(actions.ActionError):
        actions.dispatch("renew", {"name": "w", "date": "soon"})
    actions.dispatch("renew", {"name": "claude:w", "date": "-"})
    assert load_accounts()[0].renews == ""
    actions.dispatch("renew", {"name": "w", "date": "2026-12-28 14:03"})   # to the minute, local time
    assert load_accounts()[0].renews == "2026-12-28T14:03:00"
    # a Gemini login is no account: its date is kept in the settings and shows in the details
    actions.dispatch("renew", {"name": "gemini:me", "date": "2027-01-02"})
    assert actions.account_details()["gemini:me"]["renews"] == "2027-01-02"
    actions.dispatch("renew", {"name": "me", "provider": "gemini", "date": "-"})
    assert "gemini:me" not in actions.account_details()


def test_a_changed_subscription_shows_without_waiting_hours(tmp_path, monkeypatch):
    """The profile (the plan) was cached for 6 h: an upgrade or a cancellation took that long to show."""
    acct = _claude_account(tmp_path)
    org = {"organization_type": "claude_pro", "rate_limit_tier": "default_claude_pro"}
    reads = []

    def fake(method, url, headers=None, **kw):
        if url == claude.PROFILE_URL:
            reads.append(dict(org))
            return {"organization": dict(org)}
        return CLAUDE_USAGE

    monkeypatch.setattr(claude, "request_json", fake)
    claude._profiles.clear()
    clock = [1_000_000.0]
    monkeypatch.setattr(claude.time, "time", lambda: clock[0])
    assert fetch_usage(acct).plan == "pro" and len(reads) == 1
    org.update(organization_type="claude_max", rate_limit_tier="default_claude_max_20x")
    clock[0] += 60
    assert fetch_usage(acct).plan == "pro" and len(reads) == 1      # cached between polls
    claude.expire_profiles()                                          # a manual sync (⟳) re-reads it
    assert fetch_usage(acct).plan == "max 20x" and len(reads) == 2
    org.update(organization_type="claude_pro", rate_limit_tier="default_claude_pro")
    clock[0] += claude.PROFILE_TTL + 1                                # and so does the next poll after 30 min
    assert fetch_usage(acct).plan == "pro" and len(reads) == 3
    # the local files changing (a new login on another plan) re-reads it at once
    creds = json.loads((tmp_path / "c1" / ".credentials.json").read_text())
    creds["claudeAiOauth"]["rateLimitTier"] = "default_claude_max_5x"
    (tmp_path / "c1" / ".credentials.json").write_text(json.dumps(creds))
    clock[0] += 60
    fetch_usage(acct)
    assert len(reads) == 4


def test_usage_that_contradicts_a_free_plan_re_reads_it():
    free = {"organization": {"organization_type": "claude_free"}}
    paid = {"organization": {"organization_type": "claude_max"}}
    assert claude.plan_signal(free, True) and claude.plan_signal(paid, False)
    assert not claude.plan_signal(free, False) and not claude.plan_signal(paid, True)
    assert not claude.plan_signal({}, True) and not claude.plan_signal(paid, None)
