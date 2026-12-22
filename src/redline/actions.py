"""Account operations shared by the CLI and the console (add / import / login / launch...)."""

from __future__ import annotations

import functools
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from .config import (
    DEFAULT_HOMES,
    EDIT_LOCK,
    PROVIDERS,
    Account,
    redline_home,
    find_account,
    load_accounts,
    load_removed,
    name_taken,
    save_accounts,
    split_ref,
    save_removed,
    validate_name,
)
from .procenv import child_env
from .providers import has_credentials

LOGIN_COMMANDS = {
    "claude": ["claude", "/login"],
    "codex": ["codex", "login"],
}


class ActionError(Exception):
    pass


def _edits_config(fn):
    """Run under the lock every config.json read-modify-write takes (the monitor rewrites it too)."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with EDIT_LOCK:
            return fn(*args, **kwargs)
    return wrapper


@_edits_config
def add_account(provider: str, name: str, home: str | None = None, note: str = "",
                auto_name: bool = False) -> Account:
    if provider not in PROVIDERS:
        raise ActionError(f"unknown provider {provider!r} (choose from {', '.join(PROVIDERS)})")
    try:
        validate_name(name)
    except ValueError as e:
        raise ActionError(str(e)) from None
    accounts = load_accounts()
    if name_taken(accounts, provider, name):
        raise ActionError(f"{provider} account {name!r} already exists")
    # a relative --home must not depend on the working directory of whoever reads it later
    home = str(Path(home).expanduser().resolve()) if home else str(redline_home() / "accounts" / f"{provider}-{name}")
    acct = Account(name=name, provider=provider, home=home, note=note, auto_name=auto_name)
    acct.home_path.mkdir(parents=True, exist_ok=True)
    accounts.append(acct)
    save_accounts(accounts)
    _forget_removed(acct)
    return acct


def _forget_removed(acct: Account) -> None:
    """Re-adding an account (same name or same dir) clears its 'removed' record."""
    removed = load_removed()
    keep = [r for r in removed if r.provider != acct.provider
            or (r.name != acct.name and _resolved(r.home_path) != _resolved(acct.home_path))]
    if len(keep) != len(removed):
        save_removed(keep)


def unique_name(base: str, taken: set[str]) -> str:
    base = re.sub(r"[^A-Za-z0-9._@+-]+", "-", base).strip("-._") or "account"
    name, i = base, 2
    while name in taken:
        name, i = f"{base}-{i}", i + 1
    return name


def account_details() -> dict[str, dict]:
    """Static per-account facts for the console's details view (no network)."""
    from . import browsers
    from .login import expected_email, login_mismatch, resolve_profile
    from .providers import identity
    from .sessions import recent
    from .slots import effective, is_active, is_slot, load_state

    profs = browsers.all_profiles()
    state = load_state()
    out = {}
    accounts = load_accounts()
    shared_quota = {}
    from .providers import codex

    for a in accounts:
        if a.provider != "codex":
            continue
        try:
            auth = codex.load_auth(effective(a)) or {}
        except (OSError, ValueError, TypeError):
            continue
        tokens = auth.get("tokens") or {}
        account_id = tokens.get("account_id") or codex.jwt_claims(tokens.get("id_token")).get(
            codex.AUTH_CLAIM, {}).get("chatgpt_account_id")
        if account_id:  # the same person in the same workspace (Team seats share the workspace id)
            shared_quota.setdefault((account_id, codex.chatgpt_user_id(tokens)), []).append(a.key)
    peers = {key: [other.split(":", 1)[1] for other in keys if other != key]
             for keys in shared_quota.values() if len(keys) > 1 for key in keys}
    for a in accounts:
        p = resolve_profile(a, profs)
        email = identity(a)
        intended_email = expected_email(a)
        try:
            projects = recent(a)
        except Exception:
            projects = []
        out[a.key] = {
            "home": str(a.home_path),
            "email": email or intended_email or "",
            "expected_email": intended_email or "",
            "login_mismatch": login_mismatch(a, email),
            "profile": {"spec": p.spec, "name": p.name, "email": p.email, "bound": bool(a.browser_profile)} if p else None,
            # the login VS Code and plain `claude` / `codex` use
            "default": is_active(a, state) or (not state.get(a.provider, {}).get("home") and is_slot(a.provider, a.home_path)),
            "projects": projects,
            "renews": a.renews,
            "renews_set": a.renews_set,
            "shared_quota_with": peers.get(a.key, []),
        }
    try:  # Gemini logins are not accounts; only the date you set for one is kept
        from .config import load_settings

        for name, when in (load_settings().get("gemini_renews") or {}).items():
            if isinstance(name, str) and isinstance(when, str):
                out[f"gemini:{name}"] = {"renews": when}
    except Exception:
        pass
    return out


def candidates(provider: str) -> dict:
    """What the console's `+` panel offers for this provider.

    removed:  accounts the user removed earlier (one click restores them)
    profiles: browser profiles whose Google account isn't used by any account of this provider yet
    """
    from . import browsers
    from .login import resolve_profile
    from .providers import identity

    if provider not in PROVIDERS:
        raise ActionError(f"unknown provider {provider!r}")
    accounts = [a for a in load_accounts() if a.provider == provider]
    used_emails, used_specs = set(), set()
    profs = browsers.all_profiles()
    for a in accounts:
        for e in (identity(a), a.note if "@" in a.note else None):
            if e:
                used_emails.add(e.lower())
        p = resolve_profile(a, profs)
        if p:
            used_specs.add(p.spec)
    logged_in_as = {e.lower() for e in map(identity, accounts) if e}
    removed = [
        {"name": r.name, "email": identity(r) or (r.note if "@" in r.note else ""), "logged_in": has_credentials(r)}
        for r in load_removed() if r.provider == provider
    ]
    # a removed copy of a login some account already has is just noise (`removed` still lists it)
    removed = [r for r in removed if r["email"].lower() not in logged_in_as]
    removed_emails = {r["email"].lower() for r in removed if r["email"]}
    profiles = [
        p.to_dict() for p in profs
        if p.email and p.email.lower() not in used_emails | removed_emails and p.spec not in used_specs
    ]
    return {"provider": provider, "removed": removed, "profiles": profiles}


@_edits_config
def add_from_profile(provider: str, spec: str) -> Account:
    """New account for the Google account signed in to browser profile `spec`, bound to it."""
    from . import browsers

    prof = browsers.find_profile(spec)
    if prof is None:
        raise ActionError(f"browser profile {spec!r} not found")
    taken = {a.name for a in load_accounts() if a.provider == provider}
    base = prof.email or prof.name
    acct = add_account(provider, unique_name(base, taken), note=prof.email, auto_name=bool(prof.email))
    accounts = load_accounts()
    for a in accounts:
        if a.key == acct.key:
            a.browser_profile = prof.spec
    save_accounts(accounts)
    acct.browser_profile = prof.spec
    return acct


@_edits_config
def remove_account(name: str, provider: str | None = None) -> Account:
    """Unregister an account (its login files stay on disk) and keep `scan` from re-adding it."""
    accounts = load_accounts()
    try:
        acct = find_account(accounts, name, provider)
    except KeyError as e:
        raise ActionError(e.args[0]) from None
    accounts.remove(acct)
    save_accounts(accounts)
    removed = [r for r in load_removed() if r.provider != acct.provider
               or (r.name != acct.name and _resolved(r.home_path) != _resolved(acct.home_path))]
    removed.append(acct)
    save_removed(removed)
    return acct


@_edits_config
def rename_account(old: str, new: str, provider: str | None = None, auto: bool = False) -> Account:
    """Change an account's display name. Its login dir and browser binding stay the same."""
    new = new.strip()
    try:
        validate_name(new)
    except ValueError as e:
        raise ActionError(str(e)) from None
    accounts = load_accounts()
    try:
        acct = find_account(accounts, old, provider)
    except KeyError as e:
        raise ActionError(e.args[0]) from None
    if new == acct.name and acct.auto_name == auto:
        return acct
    if new != acct.name and name_taken(accounts, acct.provider, new):
        raise ActionError(f"{acct.provider} account {new!r} already exists")
    acct.name = new
    acct.auto_name = auto  # a hand-picked name sticks; auto names keep following the email
    save_accounts(accounts)
    return acct


def _looks_auto(a: Account) -> bool:
    """For configs written before `auto_name` existed: was this name generated by us?"""
    p = a.provider
    if re.fullmatch(rf"{p}(-default)?(-\d+)?", a.name) or a.name.startswith(p + "-"):
        return True
    email = a.note if "@" in a.note else ""
    return bool(email) and a.name in (email, email.split("@")[0])


@_edits_config
def adopt_email_names() -> list[tuple[str, str, str]]:
    """Rename accounts whose name is still automatic to their login email.

    Returns [(provider, old, new)] so callers (the monitor) can carry state over.
    """
    from .login import login_mismatch
    from .providers import identity

    accounts = load_accounts()
    changed, dirty = [], False
    for a in accounts:
        auto = a.auto_name if a.auto_name is not None else _looks_auto(a)
        if a.auto_name is None:
            a.auto_name, dirty = auto, True
        if not auto:
            continue
        email = identity(a) or (a.note if "@" in a.note else None)
        if not email or a.name == email or login_mismatch(a, email):
            continue
        try:
            validate_name(email)
        except ValueError:
            continue
        if name_taken(accounts, a.provider, email):
            continue  # another account of this provider already uses that email as its name
        changed.append((a.provider, a.name, email))
        a.name, dirty = email, True
    if dirty:
        save_accounts(accounts)
    return changed


@_edits_config
def restore_account(name: str, provider: str | None = None) -> Account:
    removed = load_removed()
    provider, name = split_ref(name, provider)
    match = [r for r in removed if r.name == name and (provider is None or r.provider == provider)]
    if not match:
        raise ActionError(f"no removed account named {name!r} (see `removed`)")
    acct = match[0]
    accounts = load_accounts()
    if any(_resolved(a.home_path) == _resolved(acct.home_path) and a.provider == acct.provider for a in accounts):
        save_removed([r for r in removed if r is not acct])
        raise ActionError(f"{acct.name} is already registered (as another name)")
    if name_taken(accounts, acct.provider, acct.name):
        raise ActionError(f"{acct.provider} account {acct.name!r} already exists")
    accounts.append(acct)
    save_accounts(accounts)
    save_removed([r for r in removed if r is not acct])
    return acct


@_edits_config
def scan(register: bool = True, include_removed: bool = False) -> tuple[list[tuple[Account, "Found"]], list["Found"]]:
    """Discover account dirs on this machine; register the new ones.

    Accounts the user removed are skipped unless include_removed. So is a second dir
    logged in to an email an account already goes by (backups, old copies): one card per login.
    Returns (newly added, already registered or removed).
    """
    from .discover import discover, suggest_name
    from .login import expected_email
    from .providers import identity

    accounts = load_accounts()
    removed = load_removed()
    known = {(a.provider, _resolved(a.home_path)) for a in accounts}
    if not include_removed:
        known |= {(a.provider, _resolved(a.home_path)) for a in removed}
    taken = {(a.provider, a.name) for a in accounts}
    # One card per login: skip a dir whose email an account already has a login for (a backup,
    # an old copy) or that the user removed. An account without a login doesn't hide one.
    emails = {(a.provider, e.lower()) for a in accounts if has_credentials(a)
              for e in [expected_email(a) or identity(a)] if e}
    if not include_removed:
        emails |= {(r.provider, e.lower()) for r in removed for e in [expected_email(r) or identity(r)] if e}
    added, existing, linked = [], [], False
    from .slots import is_active, is_slot, managed

    for f in discover():
        if ((f.provider, _resolved(f.home)) in known or (is_slot(f.provider, f.home) and managed(f.provider))
                or (f.email and (f.provider, f.email.lower()) in emails)):
            # once redline switches the default login, ~/.claude holds whichever account is the default
            existing.append(f)
            continue
        if f.email:
            emails.add((f.provider, f.email.lower()))
            # An account meant for this email but without a login (added from the + panel, say)
            # gets this dir instead of a second card for the same person.
            twin = next((a for a in accounts if a.provider == f.provider and f.logged_in
                         and (expected_email(a) or "").lower() == f.email.lower()
                         and not has_credentials(a) and not is_active(a)), None)
            if twin is not None:
                twin.home, linked = str(f.home), True
                existing.append(f)
                continue
        mine = {n for p, n in taken if p == f.provider}
        name = unique_name(f.email, mine) if f.email else suggest_name(f, mine)
        taken.add((f.provider, name))
        acct = Account(name=name, provider=f.provider, home=str(f.home), note=f.email or "", auto_name=True)
        accounts.append(acct)
        added.append((acct, f))
    if register and (added or linked):
        save_accounts(accounts)
        if include_removed:
            back = {(a.provider, _resolved(a.home_path)) for a, _ in added}
            save_removed([r for r in removed if (r.provider, _resolved(r.home_path)) not in back])
    return added, existing


def _resolved(p: Path) -> str:
    try:
        return str(p.resolve())
    except OSError:
        return str(p)


@_edits_config
def bind(name: str, spec: str, provider: str | None = None) -> str:
    from . import browsers

    accounts = load_accounts()
    try:
        acct = find_account(accounts, name, provider)
    except KeyError as e:
        raise ActionError(e.args[0]) from None
    if spec in ("", "none", "-"):
        acct.browser_profile = ""
        save_accounts(accounts)
        return f"{name}: browser binding cleared (auto-match by email)"
    prof = browsers.find_profile(spec)
    if prof is None:
        raise ActionError(f"no browser profile matches {spec!r}; run `profiles` to list them")
    acct.browser_profile = prof.spec
    save_accounts(accounts)
    return f"{name} -> {prof.spec} “{prof.name}” {prof.email}"


def _renew_value(value: str) -> str:
    """"2026-12-28" or "2026-12-28 14:03[:22]" (local time) -> stored as typed, normalised."""
    from datetime import date, datetime

    v = value.strip().replace("T", " ")
    try:
        if " " in v:
            return datetime.fromisoformat(v).replace(microsecond=0).isoformat()
        return date.fromisoformat(v).isoformat()
    except ValueError:
        raise ActionError(f"not a date: {value!r} (use YYYY-MM-DD or YYYY-MM-DD HH:MM)") from None


@_edits_config
def set_renews(name: str, value: str, provider: str | None = None) -> str:
    """Remember when this subscription renews/ends (a date, or a date and a time)."""
    from datetime import datetime, timezone

    value = (value or "").strip()
    clear = value in ("", "-", "none", "auto")
    if name.startswith("gemini:"):
        provider, name = "gemini", name.split(":", 1)[1]
    if provider == "gemini":  # Gemini logins are not accounts: their dates live in the settings
        from .config import load_settings, save_setting

        dates = dict(load_settings().get("gemini_renews") or {})
        if clear:
            dates.pop(name, None)
        else:
            dates[name] = _renew_value(value)
        save_setting("gemini_renews", dates)
        return f"{name}: " + ("renewal date cleared" if clear else f"renews {dates[name]}")
    accounts = load_accounts()
    try:
        acct = find_account(accounts, name, provider)
    except KeyError as e:
        raise ActionError(e.args[0]) from None
    if clear:
        acct.renews = acct.renews_set = ""
        save_accounts(accounts)
        return f"{acct.name}: renewal date back to what {acct.provider} reports"
    acct.renews = _renew_value(value)
    acct.renews_set = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    save_accounts(accounts)
    return f"{acct.name}: renews {acct.renews}"


def profiles_text() -> str:
    from . import browsers
    from .login import resolve_profile

    profs = browsers.all_profiles()
    if not profs:
        return "no Chrome / Edge / Brave profiles found"
    users: dict[str, list[str]] = {}
    for a in load_accounts():
        p = resolve_profile(a, profs)
        if p:
            users.setdefault(p.spec, []).append(a.name)
    return "\n".join(
        f"{p.spec:<22} {p.name[:18]:<18} {p.email or '(not signed in)':<30} {', '.join(users.get(p.spec, []))}"
        for p in profs
    )


@_edits_config
def import_defaults() -> list[Account]:
    """Register the CLIs' default homes (~/.claude, ~/.codex) if they hold a login."""
    accounts = load_accounts()
    added = []
    for provider in PROVIDERS:
        probe = Account(name=f"{provider}-default", provider=provider, home=DEFAULT_HOMES[provider])
        if any(a.provider == provider and a.home_path == probe.home_path for a in accounts):
            continue
        if any(a.name == probe.name for a in accounts) or not has_credentials(probe):
            continue
        accounts.append(probe)
        added.append(probe)
    save_accounts(accounts)
    return added


def get_account(name: str, provider: str | None = None) -> Account:
    try:
        return find_account(load_accounts(), name, provider)
    except KeyError as e:
        raise ActionError(e.args[0]) from None


# ------------------------------------------------------------ terminals


def _spawn_terminal(argv: list[str], env: dict, title: str, exports: dict | None = None) -> None:
    cwd = str(Path.home())
    if sys.platform == "win32":
        # One string, the way cmd.exe parses it: /S drops only the outer quotes, so a CLI under a
        # path with spaces (Program Files, a user name with a space) still runs. A list would get
        # its /k argument wrapped in backslash-escaped quotes, which cmd.exe can't read.
        cmdline = subprocess.list2cmdline(argv)
        subprocess.Popen(
            f'cmd.exe /S /K "title {title} && {cmdline}"',
            env=env, cwd=cwd, creationflags=subprocess.CREATE_NEW_CONSOLE,
        )
    elif sys.platform == "darwin":
        exp = " ".join(f"export {k}={shlex.quote(v)};" if v is not None else f"unset {k};"
                       for k, v in (exports or {}).items())
        script = f"cd {shlex.quote(cwd)}; {exp} {shlex.join(argv)}"
        apple = f'tell application "Terminal" to do script "{_applescript_escape(script)}"'
        subprocess.Popen(["osascript", "-e", apple, "-e", 'tell application "Terminal" to activate'])
    else:
        for term in (["x-terminal-emulator", "-e"], ["gnome-terminal", "--"], ["konsole", "-e"], ["xterm", "-e"]):
            if shutil.which(term[0]):
                subprocess.Popen([*term, *argv], env=env, cwd=cwd, start_new_session=True)
                break
        else:
            raise ActionError("no terminal emulator found")


def _gemini_terminal(home, title: str) -> None:
    from .clis import cli_env, find_cli
    from .providers import gemini

    exe = find_cli("gemini")
    if exe is None:
        raise ActionError("没找到 gemini 命令（PATH 和常见安装位置都没有）：先运行 npm install -g @google/gemini-cli")
    _spawn_terminal([exe], cli_env(exe, child_env(gemini.env_for(home))), title, gemini.env_for(home))


def _gemini_listed() -> list[str]:
    from .providers import gemini

    return [str(h) for h in gemini.homes()]


def gemini_login(home: str | None = None) -> str:
    """Gemini logins live in the Gemini CLI: open a terminal running `gemini` for this account's dir,
    where its own sign-in (Login with Google, in the browser) runs. redline picks the login up on the
    next sync. Only a dir redline already lists can be named."""
    from pathlib import Path

    from .providers import gemini

    if home and home not in _gemini_listed():
        raise ActionError("这个 Gemini 目录不在列表里")
    target = Path(home) if home else gemini.default_home()
    _gemini_terminal(target, "redline: gemini login")
    return "opened a terminal running gemini: choose Login with Google there (or type /auth)"


@_edits_config
def gemini_add() -> str:
    """One more Gemini account: a dir of its own (the existing logins are not touched), added to the
    list, and a terminal running `gemini` there to sign in with the other Google account."""
    from .clis import find_cli
    from .config import save_setting
    from .providers import gemini

    if find_cli("gemini") is None:  # before anything is created or listed
        raise ActionError("没找到 gemini 命令（PATH 和常见安装位置都没有）：先运行 npm install -g @google/gemini-cli")
    home = gemini.new_home()
    home.mkdir(parents=True, exist_ok=True)
    listed = _gemini_listed()
    save_setting("gemini_homes", listed + [str(home)])
    _gemini_terminal(home, "redline: gemini add")
    return (f"new Gemini account dir {home}: in the terminal choose Login with Google and pick the other "
            "Google account; it shows here after the next sync")


@_edits_config
def gemini_remove(home: str) -> str:
    """Stop showing one Gemini account. Its files stay (the default ~/.gemini is never removed)."""
    from .config import save_setting
    from .providers import gemini

    listed = _gemini_listed()
    if home not in listed:
        raise ActionError("这个 Gemini 目录不在列表里")
    if home == str(gemini.default_home()):
        raise ActionError("Gemini CLI 自己的目录不能移除；退出登录请在 gemini 里运行 /auth")
    save_setting("gemini_homes", [h for h in listed if h != home])
    return f"removed {home} from the list (its login files are kept)"


def open_terminal(acct: Account, argv: list[str] | None = None, extra_env: dict | None = None) -> str:
    """Open a new terminal window running `argv` (default: the provider CLI) as this account."""
    from .clis import cli_env, find_cli
    from .slots import effective

    acct = effective(acct)
    argv = list(argv or [acct.provider])
    acct.home_path.mkdir(parents=True, exist_ok=True)
    exe = find_cli(argv[0])
    if exe is None:
        raise ActionError(f"{argv[0]!r} not found (not on PATH or in the usual install locations)")
    argv[0] = exe
    env = cli_env(exe, child_env({**acct.env(), **(extra_env or {})}))
    _spawn_terminal(argv, env, f"redline: {acct.name}", acct.env())
    return f"opened terminal: {' '.join(argv)} as {acct.name}"


def _applescript_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def launch(name: str, provider: str | None = None) -> str:
    return open_terminal(get_account(name, provider))


def make_default(name: str, provider: str | None = None) -> str:
    """Move this account's login into ~/.claude / ~/.codex (what VS Code and plain CLIs use)."""
    from .models import ProviderError
    from .slots import activate

    acct = get_account(name, provider)
    try:
        msg = activate(acct.key)
    except ProviderError as e:
        raise ActionError(str(e)) from None
    if acct.provider == "claude":
        return msg + " · VS Code: new Claude chats use it (reload the window if one is open)"
    return msg + " · VS Code: reload the window (Ctrl+Shift+P › Reload Window) to switch Codex"


def open_vscode(name: str, folder: str, provider: str | None = None) -> str:
    """New VS Code window on `folder` whose terminals (and Codex) run as this account."""
    from .clis import cli_env, find_cli
    from .slots import effective

    acct = effective(get_account(name, provider))
    path = Path(folder).expanduser()
    if not path.is_dir():
        raise ActionError(f"folder not found: {folder}")
    exe = find_cli("code")
    if exe is None:
        raise ActionError("VS Code (`code`) not found")
    env = cli_env(exe, child_env(acct.env()))
    kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    subprocess.Popen([exe, "-n", str(path)], env=env, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
    return f"VS Code: {path.name} as {acct.name}"


# ------------------------------------------------------------ console dispatch


def dispatch(action: str, args: dict) -> str:
    """Entry point for the console's POST /api/action. Returns a message or raises ActionError."""
    if action == "add":
        acct = add_account(args.get("provider", ""), args.get("name", ""), note=args.get("note", ""))
        hint = "" if has_credentials(acct) else f"; run `login {acct.name}` to sign in"
        return f"added {acct.provider}:{acct.name} -> {acct.home_path}{hint}"
    prov = args.get("provider") or None
    if action == "remove":
        acct = remove_account(args.get("name", ""), prov)
        return f"removed {acct.name} (login files kept; `scan` won't re-add it) -- undo: restore {acct.name}"
    if action == "rename":
        acct = rename_account(args.get("name", ""), args.get("new", ""), prov)
        return f"renamed {args.get('name')} -> {acct.name}"
    if action == "restore":
        acct = restore_account(args.get("name", ""), prov)
        return f"restored {acct.name}"
    if action == "removed":
        rs = load_removed()
        return "\n".join(f"{r.name:<18} {r.provider:<6} {r.note or '':<30} {r.home_path}" for r in rs) or "nothing removed"
    if action in ("import", "scan"):
        added, existing = scan(include_removed=bool(args.get("all")))
        lines = [f"+ {a.name:<18} {a.provider:<6} {f.email or '?':<30} {f.home}" for a, f in added]
        lines.append(f"scan: {len(added)} new, {len(existing)} already registered or removed"
                     + ("" if args.get("all") else "  (`scan all` also brings back removed ones)"))
        return "\n".join(lines)
    if action == "add-profile":
        acct = add_from_profile(args.get("provider", ""), args.get("profile", ""))
        if args.get("log") is None:
            return f"added {acct.name} ({acct.note}); run `login {acct.name}`"
        from .login import start_wake

        start_wake([acct.key], args["log"], force=True, on_done=args.get("on_done"))
        return f"added {acct.name} · logging in with {acct.note}…"
    if action in ("wake", "login"):
        from .login import start_wake

        if args.get("log") is None:
            raise ActionError("wake needs a log sink")
        names = [args["name"]] if action == "login" else args.get("names")
        if names is None and prov:  # this tab only, never every account of both providers
            names = [a.key for a in load_accounts() if a.provider == prov]
        if names is not None and not names:
            return f"no {prov} accounts to wake" if prov else "no accounts to wake"
        try:
            return start_wake(names, args["log"], force=action == "login", on_done=args.get("on_done"), provider=prov)
        except KeyError as e:
            raise ActionError(e.args[0]) from None
    if action == "wake-cancel":
        from .login import cancel_wake

        return cancel_wake()
    if action == "start-countdown":
        from .countdown import CountdownError, start_countdown

        if args.get("log") is None:
            raise ActionError("start-countdown needs a log sink")
        try:
            return start_countdown(args.get("name", ""), args["log"],
                                   on_done=args.get("on_done"), provider=prov or "codex")
        except CountdownError as e:
            raise ActionError(str(e)) from None
    if action == "start-5h":
        from .start5h import StartError, start

        if args.get("log") is None:
            raise ActionError("start-5h needs a log sink")
        try:
            return start(args.get("name", ""), args["log"], on_done=args.get("on_done"), provider=prov or "claude")
        except StartError as e:
            raise ActionError(str(e)) from None
    if action == "web":
        from .login import open_web
        from .browsers import USAGE_URLS

        acct = get_account(args.get("name", ""), prov)
        url = USAGE_URLS.get(acct.provider) if args.get("usage") else args.get("url") or None
        return open_web(acct, url)
    if action == "bind":
        return bind(args.get("name", ""), args.get("profile", ""), prov)
    if action == "profiles":
        return profiles_text()
    if action == "open-log":  # the tray overrides this to open it in Notepad
        from .applog import log_path

        return f"log: {log_path()}"
    if action == "update":  # the tray overrides this with a check-and-install version
        from . import update

        try:
            return update.check()[1]
        except Exception as e:
            raise ActionError(f"update check failed: {e}") from None
    if action == "launch":
        return launch(args.get("name", ""), prov)
    if action in ("use", "default"):
        return make_default(args.get("name", ""), prov)
    if action == "console-connect":
        from .console_signin import start

        if args.get("log") is None:
            raise ActionError("console-connect needs a log sink")
        return start(get_account(args.get("name", ""), prov or "claude"), args["log"], on_done=args.get("on_done"))
    if action == "tokens":
        from . import tokens

        try:
            return tokens.command(str(args.get("arg", "")))
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            raise ActionError(str(e)) from None
    if action == "gemini-login":
        return gemini_login(args.get("home") or None)
    if action == "gemini-add":
        return gemini_add()
    if action == "gemini-remove":
        return gemini_remove(str(args.get("home", "")))
    if action == "renew":
        return set_renews(args.get("name", ""), args.get("date", ""), prov)
    if action == "code":
        return open_vscode(args.get("name", ""), args.get("path", ""), prov)
    if action == "list":
        accts = load_accounts()
        return "\n".join(
            f"{a.name:<16} {a.provider:<6} {'online' if has_credentials(a) else 'no-login':<8} {a.home_path}"
            for a in accts
        ) or "no accounts"
    raise ActionError(f"unknown action {action!r}")
