"""Gemini CLI quota: read-only, from the Gemini CLI's own login; the credentials file is never written."""

from __future__ import annotations

import json
import time

import pytest

from redline import cli
from redline.http import HTTPStatusError
from redline.providers import gemini


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("REDLINE_HOME", str(tmp_path / "rl"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    for k in ("GEMINI_OAUTH_CLIENT_ID", "GEMINI_OAUTH_CLIENT_SECRET", "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_PROJECT_ID"):
        monkeypatch.delenv(k, raising=False)
    (tmp_path / "home").mkdir()
    gemini._tokens.clear(); gemini._tiers.clear(); gemini._client.clear()
    return tmp_path


def _login(tmp_path, email="me@gmail.com", expires_in=3600):
    home = tmp_path / "home" / ".gemini"
    home.mkdir(parents=True)
    creds = {"access_token": "ya29.old", "refresh_token": "1//rt", "token_type": "Bearer",
             "expiry_date": int((time.time() + expires_in) * 1000)}
    (home / "oauth_creds.json").write_text(json.dumps(creds))
    (home / "google_accounts.json").write_text(json.dumps({"active": email, "old": []}))
    return home


QUOTA = {"buckets": [
    {"modelId": "gemini-2.5-pro", "tokenType": "REQUESTS", "remainingFraction": 0.6, "resetTime": "2026-11-26T08:00:00Z"},
    {"modelId": "gemini-3-pro-preview", "tokenType": "REQUESTS", "remainingFraction": 0.25, "resetTime": "2026-11-26T09:00:00Z"},
    {"modelId": "gemini-2.5-flash", "tokenType": "REQUESTS", "remainingFraction": 0.95},
    {"modelId": "gemini-2.5-flash-lite", "remainingFraction": 1},
    {"modelId": "bad", "remainingFraction": "x"},
]}
LOAD = {"currentTier": {"id": "standard-tier"}, "paidTier": {"id": "g1-pro-tier", "name": "Gemini Code Assist in Google One AI Pro"},
        "cloudaicompanionProject": "proj-123"}


def test_quota_is_one_window_per_family_with_the_least_left_and_models_rounded_down():
    windows, extra = gemini.parse_quota(QUOTA)
    assert [(w.name, round(w.used_percent, 2)) for w in windows] == [("pro", 75.0), ("flash", 5.0), ("flash-lite", 0.0)]
    assert windows[0].resets_at.isoformat().startswith("2026-11-26T09:00")
    assert extra["models"]["gemini-2.5-pro"] == "60% left" and extra["models"]["gemini-3-pro-preview"] == "25% left"
    assert "bad" not in extra["models"]
    assert gemini.parse_quota({}) == ([], {}) and gemini.parse_quota(None) == ([], {})


def test_plan_prefers_the_paid_tier_and_falls_back_to_its_name():
    assert gemini.plan_of(LOAD) == "ai pro"
    assert gemini.plan_of({"currentTier": {"id": "free-tier"}}) == "free"
    assert gemini.plan_of({"currentTier": {"id": "x-tier", "name": "Some Tier"}}) == "some tier"
    assert gemini.plan_of({}) is None
    assert gemini.project_of(LOAD) == "proj-123" and gemini.project_of({"cloudaicompanionProject": {"id": "p2"}}) == "p2"


def test_fetch_reads_tier_and_quota_with_the_stored_token(tmp_path, monkeypatch):
    home = _login(tmp_path)
    calls = []

    def fake(method, url, headers=None, json_body=None, form_body=None):
        calls.append((url, headers["Authorization"], json_body))
        return LOAD if url == gemini.LOAD_URL else QUOTA

    monkeypatch.setattr(gemini, "request_json", fake)
    u = gemini.fetch_usage(home, "me")
    assert u.ok and u.provider == "gemini" and u.email == "me@gmail.com" and u.plan == "ai pro"
    assert [w.name for w in u.windows] == ["pro", "flash", "flash-lite"] and u.extra["project"] == "proj-123"
    assert calls[1] == (gemini.QUOTA_URL, "Bearer ya29.old", {"project": "proj-123"})
    gemini.fetch_usage(home, "me")
    assert [c[0] for c in calls].count(gemini.LOAD_URL) == 1   # the tier is cached


def test_an_expired_token_is_renewed_in_memory_only(tmp_path, monkeypatch):
    home = _login(tmp_path, expires_in=-60)
    before = (home / "oauth_creds.json").read_text()
    monkeypatch.setenv("GEMINI_OAUTH_CLIENT_ID", "id.apps.googleusercontent.com")
    monkeypatch.setenv("GEMINI_OAUTH_CLIENT_SECRET", "sec")
    seen = []

    def fake(method, url, headers=None, json_body=None, form_body=None):
        if url == gemini.TOKEN_URL:
            seen.append(form_body)
            return {"access_token": "ya29.new", "expires_in": 3599}
        assert headers["Authorization"] == "Bearer ya29.new"
        return LOAD if url == gemini.LOAD_URL else QUOTA

    monkeypatch.setattr(gemini, "request_json", fake)
    assert gemini.fetch_usage(home, "me").ok
    assert gemini.fetch_usage(home, "me").ok
    assert len(seen) == 1 and seen[0]["grant_type"] == "refresh_token" and seen[0]["client_id"].startswith("id.")
    assert (home / "oauth_creds.json").read_text() == before   # never written back


def test_failures_say_what_to_do_and_never_raise(tmp_path, monkeypatch):
    home = _login(tmp_path, expires_in=-60)
    monkeypatch.setattr(gemini, "_cli_files", lambda: [])
    monkeypatch.setattr(gemini, "request_json", lambda *a, **k: pytest.fail("no network without a client"))
    u = gemini.fetch_usage(home, "me")
    assert not u.ok and "run `gemini`" in u.error and u.email == "me@gmail.com"

    monkeypatch.setenv("GEMINI_OAUTH_CLIENT_ID", "id.apps.googleusercontent.com")
    monkeypatch.setenv("GEMINI_OAUTH_CLIENT_SECRET", "sec")

    def revoked(*a, **k):
        raise HTTPStatusError(400, '{"error": "invalid_grant"}', gemini.TOKEN_URL)

    monkeypatch.setattr(gemini, "request_json", revoked)
    assert "log in again" in gemini.fetch_usage(home, "me").error

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(gemini, "request_json", boom)
    assert not gemini.fetch_usage(home, "me").ok
    assert not gemini.fetch_usage(tmp_path / "nowhere", "x").ok


def test_the_client_is_read_from_the_installed_cli(tmp_path, monkeypatch):
    bundle = tmp_path / "gemini.js"
    bundle.write_bytes(b'var OAUTH_CLIENT_ID = "123-abc.apps.googleusercontent.com";\nvar OAUTH_CLIENT_SECRET = "GOCSPX-xyz";')
    monkeypatch.setattr(gemini, "_cli_files", lambda: [bundle])
    assert gemini.oauth_client() == ("123-abc.apps.googleusercontent.com", "GOCSPX-xyz")


def test_the_client_is_found_in_a_split_bundle(tmp_path, monkeypatch):
    """Newer CLIs (0.74.1 checked) split the bundle: the OAuth client is in a chunk, not in gemini.js."""
    prefix = tmp_path / "npm"
    bundle = prefix / "node_modules" / "@google" / "gemini-cli" / "bundle"
    bundle.mkdir(parents=True)
    (bundle / "gemini.js").write_text("import './chunk-AAA.js';")
    (bundle / "chunk-AAA.js").write_text("var x = 1;")
    (bundle / "chunk-PG6NRKGF.js").write_text(
        'var OAUTH_CLIENT_ID = "681-x.apps.googleusercontent.com";\nvar OAUTH_CLIENT_SECRET = "GOCSPX-abc";')
    exe = prefix / "gemini.cmd"
    exe.write_text("@echo off")
    monkeypatch.setattr(gemini.shutil, "which", lambda name: str(exe) if name == "gemini" else None)
    monkeypatch.delenv("APPDATA", raising=False)
    assert gemini.oauth_client() == ("681-x.apps.googleusercontent.com", "GOCSPX-abc")


def test_collect_includes_gemini_logins_named_by_the_address(tmp_path, monkeypatch):
    _login(tmp_path, email="alice@gmail.com")
    monkeypatch.setattr(gemini, "request_json", lambda m, url, **k: LOAD if url == gemini.LOAD_URL else QUOTA)
    out = cli.collect([])
    assert [(u.provider, u.account) for u in out] == [("gemini", "alice")]
    assert cli.collect([], gemini=False) == []
    assert gemini.name_for(tmp_path, "alice@gmail.com", {"alice"}) == "alice-2"


def test_a_refusal_says_googles_own_reason_and_why_the_project_is_missing(tmp_path, monkeypatch):
    home = _login(tmp_path)

    def fake(method, url, **kw):
        if url == gemini.LOAD_URL:
            raise HTTPStatusError(400, json.dumps({"error": {"status": "FAILED_PRECONDITION", "message": "User not onboarded"}}), url)
        raise HTTPStatusError(403, json.dumps({"error": {"code": 403, "status": "PERMISSION_DENIED",
                                                          "message": "Cloud AI Companion API has not been used"}}), url)

    monkeypatch.setattr(gemini, "request_json", fake)
    u = gemini.fetch_usage(home, "me")
    assert not u.ok and "HTTP 403" in u.error
    assert "PERMISSION_DENIED: Cloud AI Companion API has not been used" in u.error
    assert "loadCodeAssist HTTP 400 (FAILED_PRECONDITION: User not onboarded)" in u.error
    assert "no Code Assist project" in u.error
    assert "ya29" not in u.error and "1//rt" not in u.error


def test_the_cli_home_variable_moves_the_gemini_dir_and_diagnose_says_what_it_found(tmp_path, monkeypatch):
    other = tmp_path / "elsewhere"
    monkeypatch.setenv("GEMINI_CLI_HOME", str(other))
    assert gemini.homes() == [other / ".gemini"]
    monkeypatch.delenv("GEMINI_CLI_HOME")
    home = _login(tmp_path)
    (home / "settings.json").write_text(json.dumps({"security": {"auth": {"selectedType": "oauth-personal"}}}))
    monkeypatch.setattr(gemini, "cli_path", lambda: None)
    monkeypatch.setattr(gemini, "_cli_files", lambda: [])
    d = gemini.diagnose()
    assert d["cli"] is None and d["client"] is False and not d["encrypted_storage"]
    assert d["homes"] == [{"path": str(home), "exists": True, "creds": True, "refresh_token": True,
                           "expires_at": d["homes"][0]["expires_at"], "email": "me@gmail.com", "auth_type": "oauth-personal"}]
    assert "ya29" not in json.dumps(d) and "1//rt" not in json.dumps(d)


def test_logging_in_opens_the_gemini_cli_or_says_it_is_missing(monkeypatch):
    from redline import actions, clis

    monkeypatch.setattr(clis, "find_cli", lambda name: None)
    with pytest.raises(actions.ActionError, match="npm install -g @google/gemini-cli"):
        actions.dispatch("gemini-login", {})
    opened = []
    monkeypatch.setattr(clis, "find_cli", lambda name: "/usr/bin/gemini")
    monkeypatch.setattr(actions, "_spawn_terminal", lambda argv, env, title, exports=None: opened.append(argv))
    assert "Login with Google" in actions.dispatch("gemini-login", {})
    assert opened == [["/usr/bin/gemini"]]


def test_adding_an_account_gives_it_a_folder_of_its_own_and_keeps_the_first(tmp_path, monkeypatch):
    from redline import actions, clis
    from redline.config import load_settings

    first = _login(tmp_path)
    opened = []
    monkeypatch.setattr(clis, "find_cli", lambda name: "/usr/bin/gemini")
    monkeypatch.setattr(actions, "_spawn_terminal", lambda argv, env, title, exports=None: opened.append((argv, env)))
    before = (first / "oauth_creds.json").read_text()
    msg = actions.dispatch("gemini-add", {})
    assert "Login with Google" in msg
    homes = [str(h) for h in gemini.homes()]
    assert homes[0] == str(first) and homes[1].endswith(str(gemini.extra_root().name) + "/2/.gemini".replace("/", __import__("os").sep))
    assert load_settings()["gemini_homes"] == homes
    # the terminal runs the CLI with its home pointed at the new folder; the first login is untouched
    env = opened[0][1]
    assert env["GEMINI_CLI_HOME"] == str(gemini.homes()[1].parent)
    assert (first / "oauth_creds.json").read_text() == before
    assert gemini.env_for(first) == {"GEMINI_CLI_HOME": None}
    # signed in there: both show, each by its own address
    second = gemini.homes()[1]
    (second / "oauth_creds.json").write_text(json.dumps({"access_token": "ya29.b", "refresh_token": "1//b",
                                                         "expiry_date": int((time.time() + 3600) * 1000)}))
    (second / "google_accounts.json").write_text(json.dumps({"active": "work@gmail.com"}))
    monkeypatch.setattr(gemini, "request_json", lambda m, url, **k: LOAD if url == gemini.LOAD_URL else QUOTA)
    us = gemini.collect()
    assert [u.account for u in us] == ["me", "work"] and all(u.ok for u in us)
    assert us[1].extra["dir"] == {"path": str(second), "default": False}
    # a third gets the next folder; signing in again opens the CLI in that account's own folder
    actions.dispatch("gemini-add", {})
    assert str(gemini.homes()[2]).endswith("3" + __import__("os").sep + ".gemini")
    actions.dispatch("gemini-login", {"home": str(second)})
    assert opened[-1][1]["GEMINI_CLI_HOME"] == str(second.parent)
    with pytest.raises(actions.ActionError):
        actions.dispatch("gemini-login", {"home": "/somewhere/else"})
    # removing takes it off the list, never the files, and never the CLI's own folder
    actions.dispatch("gemini-remove", {"home": str(second)})
    assert str(second) not in [str(h) for h in gemini.homes()] and (second / "oauth_creds.json").exists()
    with pytest.raises(actions.ActionError):
        actions.dispatch("gemini-remove", {"home": str(first)})
