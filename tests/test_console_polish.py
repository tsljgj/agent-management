"""The console card: five speed levels, a compact "used in", no terminal button, a Gemini tab."""

from __future__ import annotations

from test_countdown_ui import run_console_js  # noqa: F401  (the console's JS harness)


def test_gauge_full_scale_is_a_5h_window_in_an_hour_or_a_week_in_12_hours(run_console_js):  # noqa: F811
    run_console_js(r"""
(() => {
  assert.deepEqual(GAUGE_TICKS, [0.2, 0.4, 0.6, 0.8]);
  assert.equal(fullScale("5h"), 100); assert.ok(Math.abs(fullScale("7d") - 100 / 12) < 1e-9);
  const acct = rate => ({...usage("a"), provider: "claude",
    windows: [{name: "5h", used_percent: 30, resets_at: null}, {name: "7d", used_percent: 50, resets_at: null}], rate});
  // 5h at 50 %/h: half of full scale (the 5h window gone in 1 hour) -> high; the label is the time left
  const half = acct({per_hour: 50, window: "5h", full_in: 5040, week: {per_hour: 1, full_in: 180000}, limit: "5h", empty_in: 5040});
  let tag = rateTag(half);
  assert.match(tag, /^<div class="rate high"/);
  assert.match(tag, /<b class="t">1h 24m<\/b>/);
  assert.match(tag, /5h 50%\/h = 50% of full scale \(5h used up in 1 hour\), lasts 1h 24m at this rate/);
  assert.equal((tag.match(/class="sg on"/g) || []).length, 8);   // half of 15 segments
  // fifths of the scale
  const lvl = ph => (rateTag(acct({per_hour: ph, window: "5h", full_in: 3600, limit: "5h", empty_in: 3600})).match(/class="rate (\w+)/) || [])[1];
  assert.deepEqual([5, 25, 45, 65, 85, 100, 300].map(lvl), ["low", "mid", "high", "hot", "burn", "boom", "boom"]);
  // at or past full scale: MAX, needle pinned, the dial breathes; under half an hour left a little quicker
  tag = rateTag(acct({per_hour: 120, window: "5h", full_in: 2400, limit: "5h", empty_in: 2400}));
  assert.match(tag, /^<div class="rate boom l2"/); assert.match(tag, /<b class="t">40m<\/b>/);
  assert.match(rateTag(acct({per_hour: 120, window: "5h", full_in: 1200, limit: "5h", empty_in: 1200})), /^<div class="rate boom l3"/);
  // nothing used lately: idle, unlit
  tag = rateTag(acct({per_hour: 0, window: "5h", week: {per_hour: 0}}));
  assert.match(tag, /^<div class="rate idle"/); assert.match(tag, /<b>idle<\/b>/);
})();
""")


def test_used_in_is_one_line_with_the_rest_behind_a_count(run_console_js):  # noqa: F811
    run_console_js(r"""
(() => {
  const projects = ["/w/api", "/w/web", "/w/infra", "/w/docs", "/w/tools"].map((path, i) =>
    ({path, at: 1000 - i * 600, active: i === 0}));
  const u = {...usage("a"), provider: "claude", plan: "max 20x"};
  DATA = {now: 1000, usages: [u], meta: {accounts: {"claude:a": {projects, profile: {name: "Work"}}}}};
  const html = details(u);
  const used = html.match(/<div class="wide"><span>used in<\/span>[\s\S]*?<\/div><\/div>/)[0];
  assert.equal((used.match(/data-act="code"/g) || []).length, 3);
  assert.match(used, /<b>api<\/b><em class="on">●<\/em>/);
  assert.match(used, /<b>web<\/b><em class="">10m<\/em>/);
  assert.match(used, /<em class="more" title="\/w\/docs\n\/w\/tools">\+2<\/em>/);
  assert.equal((html.match(/used in/g) || []).length, 1);
  // the terminal button is gone; rename and remove stay
  assert.doesNotMatch(html, /data-act="jack"|terminal/);
  assert.match(html, /data-act="rename"/); assert.match(html, /data-act="del"/);
  // a quiet line with the login and Chrome profile; then the plan and what it costs, and when it ends
  assert.match(html, /^<div class="det"><div class="wide dhead"><b title="Chrome Work">Chrome Work<\/b><\/div>/);
  assert.match(html, /<span>plan<\/span><b class="acc" title="max 20x · \$200\/月（公开标价）">Max 20x · \$200 \/ 月<\/b>/);
  assert.match(html, /<span>到期<\/span>/);
  assert.doesNotMatch(html, /5h ↻|7d ↻|<span>limits<\/span>|<span>expect<\/span>/);   // the card already shows these
  assert.doesNotMatch(html, /<span>(chrome|account)<\/span>/);
  // no projects: no row
  DATA.meta.accounts["claude:a"].projects = [];
  assert.doesNotMatch(details(u), /used in/);
})();
""")


def test_gemini_tab_rows_and_details(run_console_js):  # noqa: F811
    run_console_js(r"""
(() => {
  const gem = (name, changes = {}) => ({account: name, provider: "gemini", ok: true, stale: false,
    email: name + "@gmail.com", plan: "ai pro", windows: [
      {name: "pro", used_percent: 40, resets_at: future(6)},
      {name: "flash", used_percent: 5, resets_at: future(6)},
      {name: "flash-lite", used_percent: 0, resets_at: future(6)}],
    extra: {project: "proj-123", models: {"gemini-2.5-pro": "60% left", "gemini-2.5-flash": "95% left"}}, ...changes});
  const claude = {...usage("c"), provider: "claude"};
  // the tab is always there; with no login it says how to sign in and what was checked
  DATA = {fetched_at: 1, now: 1, usages: [claude], meta: {accounts: {}, gemini: {cli: "C:\\npm\\gemini.cmd", client: true,
    homes: [{path: "C:\\Users\\z\\.gemini", exists: true, creds: false, refresh_token: false, auth_type: "gemini-api-key"}]}}};
  TAB = "claude"; render();
  const tab = tabs.find(t => t.dataset.tab === "gemini");
  assert.equal(tab.classList.contains("hide"), false);
  setTab("gemini");
  const empty = elements["#list"].innerHTML;
  assert.match(empty, /没有找到 Gemini 登录/); assert.match(empty, /data-act="gemini-login"/);
  assert.match(empty, /Gemini CLI：C:\\npm\\gemini\.cmd/);
  assert.match(empty, /没有登录文件 oauth_creds\.json/);
  assert.match(empty, /登录方式设成了 gemini-api-key/);
  setTab("claude");
  DATA.usages = [claude, gem("me")]; render();
  assert.equal(tab.classList.contains("hide"), false);
  assert.equal(elements["#ngemini"].textContent, 1);
  // its rows: a meter per model family (pro, flash), the tier, no gauge, no login / wake / credit
  setTab("gemini");
  assert.equal(TAB, "gemini");
  assert.equal(elements["#plus"].classList.contains("hide"), false);   // + adds a Gemini account here
  assert.match(elements["#plus"].title, /add a Gemini account/);
  assert.equal(elements["#wake"].classList.contains("hide"), true);
  const html = elements["#list"].innerHTML;
  assert.match(html, /class="acct gemini/);
  assert.match(html, /<span class="k">pro<\/span>/); assert.match(html, /<span class="k">flash<\/span>/);
  assert.doesNotMatch(html, /flash-lite<\/span>/);
  assert.match(html, /<span class="pr">\$19\.99<\/span> \?<\/div>/);   // what it costs; when it ends is not reported
  assert.doesNotMatch(html, /class="rate|data-act="(login|wake1|console|rename|del|jack)"/);
  const det = details(gem("me"));
  assert.match(det, /me@gmail\.com/); assert.match(det, /AI Pro · \$19\.99 \/ 月/); assert.match(det, /proj-123/);
  assert.match(det, /data-act="renew"/);
  assert.match(det, /gemini-2\.5-pro 60% left · gemini-2\.5-flash 95% left/);
  // a failed read: what to do, in the Gemini CLI; retry, never a login from here
  const bad = row(gem("me", {ok: false, windows: [], error: "access token expired; run `gemini` once to renew it"}), null);
  assert.match(bad, /登录已过期 · 点 登录 运行一次 gemini/);
  assert.match(bad, /data-act="retry"/); assert.match(bad, /data-act="gemini-login"/);
  assert.doesNotMatch(bad, /data-act="(login|wake1)"|⟳ renew/);
  // the whole reason in the details, Google's words included, with what was checked
  const why = "the quota endpoint refused this login (HTTP 403) (PERMISSION_DENIED: Cloud AI Companion API has not been used)";
  const det2 = details(gem("me", {ok: false, windows: [], error: why}));
  assert.match(det2, /PERMISSION_DENIED: Cloud AI Companion API has not been used/);
  assert.match(det2, /<span>checked<\/span>/);
  assert.match(row(gem("me", {ok: false, windows: [], error: why}), null), /额度接口拒绝了这个登录（403）/);
  // claude rows are unchanged by it
  setTab("claude");
  assert.equal(elements["#plus"].classList.contains("hide"), false);
  // plans has Gemini too, by what it costs
  setTab("plans");
  assert.match(elements["#list"].innerHTML, /GEMINI<span>1<\/span>/);
  assert.match(elements["#list"].innerHTML, /data-prov="gemini" data-name="me"[\s\S]*?\$19\.99/);
})();
""")


def test_used_up_accounts_say_when_they_are_back_and_usable_ones_are_marked(run_console_js):  # noqa: F811
    run_console_js(r"""
(() => {
  const cl = (name, windows, changes = {}) => ({...usage(name), provider: "claude", plan: "max 20x", windows, ...changes});
  const full = cl("full", [{name: "5h", used_percent: 20, resets_at: future(2)},
                           {name: "7d", used_percent: 100, resets_at: future(5 * 24 + 11)}]);
  const both = cl("both", [{name: "5h", used_percent: 100, resets_at: future(2)},
                           {name: "7d", used_percent: 100, resets_at: future(30)}]);
  const fine = cl("fine", [{name: "5h", used_percent: 20, resets_at: future(2)},
                           {name: "7d", used_percent: 40, resets_at: future(50)}]);
  DATA = {now: 1, usages: [full, both, fine], meta: {accounts: {}}};
  // used up: the row keeps both bars, a full red one with MAX, and its name is dimmed;
  // the window it waits on has its countdown brighter, and it ticks like the others
  const r = row(full, null);
  assert.match(r, /class="acct[^"]* blocked/);
  assert.match(r, /class="m max gate"[^>]*><span class="k">7d<\/span><div class="bar"><\/div><span class="v">MAX<\/span><span class="t" data-reset="[^"]+">↻ 5d 1\dh</);
  assert.match(r, /<div class="m"[^>]*><span class="k">5h<\/span>/);
  assert.doesNotMatch(r, /used up · back in|class="back"/);
  // both full: two red bars, the later reset is the one it waits on
  const rb = row(both, null);
  assert.equal((rb.match(/class="m max/g) || []).length, 2);
  assert.match(rb, /class="m max"[^>]*><span class="k">5h</);
  assert.match(rb, /class="m max gate"[^>]*><span class="k">7d</);
  // usable now: marked, and not blocked
  const ok = row(fine, null);
  assert.match(ok, /class="acct[^"]* ready/); assert.doesNotMatch(ok, /blocked|class="back"/);
  // the 7d reset in the details is no longer red; the other limits by their readable names
  const named = cl("n", [{name: "5h", used_percent: 10, resets_at: future(2)},
    {name: "7d", used_percent: 50, resets_at: future(50)},
    {name: "weekly weekly_all", used_percent: 50.4, resets_at: future(50)},
    {name: "weekly Fable", used_percent: 100, resets_at: future(50)}]);
  const card = row(named, null);
  // Fable goes into the 7d bar: no line of its own, no 5h; its usage a band, its cap a tick at half the week
  assert.doesNotMatch(card, /class="mx"|<span class="k">Fable/);
  const week = card.match(/<div class="m"[^>]*><span class="k">7d<\/span>[\s\S]*?<\/span><\/div>/)[0];
  assert.match(week, /<s class="mb full" style="width:50\.0%"><\/s><u class="mc full" style="left:50\.0%"><\/u>/);
  assert.match(week, /<em class="mt full">Fable MAX<\/em>/);
  assert.match(week, /its own cap is 50% of the week/);
  assert.doesNotMatch(card.match(/<span class="k">5h<\/span>[\s\S]*?<\/div>/)[0], /Fable/);
  named.windows[3].used_percent = 40;                                                  // 40% of Fable = 20% of the week
  assert.match(row(named, null), /<s class="mb" style="width:20\.0%"><\/s>[\s\S]*?<em class="mt">Fable 40%<\/em>/);
  assert.doesNotMatch(card, /All models/);                                             // the all-models copy of 7d is left out
  assert.equal(niceName("weekly weekly_all"), "7d all models");
  assert.equal(niceName("weekly Fable"), "7d Fable");
  assert.equal(niceName("seven_day_opus"), "seven day opus");
  // a weekly-all limit that differs from 7d stays, by its name
  named.windows[2].used_percent = 80;
  assert.match(row(named, null), /<em class="mt">All models 80%<\/em>/);
  // a codex account with a spent primary window is blocked too; gemini never is
  const cx = {...usage("cx"), provider: "codex", windows: [{name: "primary", used_percent: 100, resets_at: future(3)}]};
  assert.ok(blockedOf(cx));
  assert.equal(blockedOf({...cx, provider: "gemini"}), null);
  // an estimated renewal is never in alarm colours
  const est = renewTag({...cl("e", []), extra: {}, plan: "pro"});
  assert.doesNotMatch(est || "", /class="sub (soon|urgent|high|mid)/);
})();
""")


def test_the_whole_header_moves_the_window_but_never_from_a_button(run_console_js):  # noqa: F811
    from pathlib import Path

    html = (Path(__file__).parents[1] / "src" / "redline" / "assets" / "console.html").read_text(encoding="utf-8")
    head = html.split("<header", 1)[1].split("</header>", 1)[0]
    assert head.startswith(' id="top" class="pywebview-drag-region">')   # the whole bar
    assert head.count("pywebview-drag-region") == 1
    assert "move_to" not in html                                           # pywebview's own drag, no hand-rolled one
    run_console_js(r"""
(() => {
  const h = elements["header"], down = h.listeners.mousedown[0];
  let stopped = 0;
  const ev = target => ({target, stopPropagation() { stopped++; }});
  down(ev({closest: sel => /button/.test(sel) ? {} : null}));   // a press on a tab or a button: not passed on
  assert.equal(stopped, 1);
  down(ev({closest: () => null}));                              // the bar itself: pywebview drags
  assert.equal(stopped, 1);
})();
""")


def test_height_follows_the_content_downward_and_stops_at_the_screen_bottom(run_console_js):  # noqa: F811
    run_console_js(r"""
(async () => {
  const fits = [];
  let release;
  window.pywebview = {api: {fit: (w, h) => { fits.push([w, h]); return new Promise(r => { release = r; }); }}};
  window.screen = {availTop: 0, availHeight: 1040}; window.screenY = 100;
  const settle = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
  elements["#list"].children = [{offsetHeight: 300}, {offsetHeight: 300}];
  fitHeight();
  // one call, straight to the height the content wants, at the width as it is
  assert.deepEqual(fits, [[520, 602]]);
  // while it runs, more changes wait for it and then send only the latest
  elements["#list"].children.push({offsetHeight: 200});
  fitHeight(); fitHeight();
  assert.equal(fits.length, 1);
  innerHeight = 602; release(); await settle();
  assert.deepEqual(fits.at(-1), [520, 802]);
  innerHeight = 802; release(); await settle();
  assert.equal(fits.length, 2);
  // nothing changed: no call at all
  fitHeight(); await settle();
  assert.equal(fits.length, 2);
  // an opened account would run past the bottom of the screen: it stops there and the list scrolls
  elements["#list"].children.push({offsetHeight: 600});
  fitHeight(); await settle();
  assert.deepEqual(fits.at(-1), [520, 1040 - 100 - 8]);
})();
""")


def test_a_height_set_by_hand_stays_and_a_width_set_by_hand_keeps_the_fit(run_console_js):  # noqa: F811
    run_console_js(r"""
(async () => {
  const calls = [];
  window.pywebview = {api: {
    fit: async (w, h) => { calls.push(["fit", w, h]); },
    resize: async (w, h, e) => { calls.push(["resize", w, h, e]); },
    save_size: (w, h, byHeight) => { calls.push(["save", w, h, byHeight]); },
  }};
  window.addEventListener = () => {}; window.removeEventListener = () => {};
  const settle = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
  const edge = e => edges.find(x => x.dataset.e === e);
  const drag = async (e, dx, dy) => {
    const h = edge(e);
    h.listeners.pointerdown[0]({button: 0, pointerId: 1, screenX: 500, screenY: 500, preventDefault() {}});
    // no fit while an edge is being dragged
    const before = calls.length;
    elements["#list"].children = [{offsetHeight: 900}];
    fitHeight(); await settle();
    assert.equal(calls.length, before);
    h.listeners.pointermove[0]({buttons: 1, screenX: 500 + dx, screenY: 500 + dy});
    await settle();
    h.listeners.pointerup[0]();
    // let go: nothing follows the mouse any more
    assert.equal((h.listeners.pointermove || []).length, 0);
  };
  // the right edge: the width is yours, the height still follows the content
  await drag("e", 80, 0);
  assert.deepEqual(calls.at(-1), ["save", 600, 700, false]);
  innerWidth = 600;
  fitHeight(); await settle();
  assert.deepEqual(calls.at(-1), ["fit", 600, 902]);
  // the bottom edge: the height is yours, and the content no longer changes it
  innerHeight = 902;
  await drag("s", 0, -200);
  assert.deepEqual(calls.at(-1), ["save", 600, 702, true]);
  calls.length = 0; innerHeight = 702;
  elements["#list"].children.push({offsetHeight: 300});
  fitHeight(); await settle();
  assert.deepEqual(calls, []);
})();
""")


def test_an_edge_drag_ends_when_the_mouse_is_already_up(run_console_js):  # noqa: F811
    run_console_js(r"""
(async () => {
  const calls = [];
  window.pywebview = {api: {resize: async (...a) => { calls.push(a); }, save_size: () => calls.push("save")}};
  window.addEventListener = () => {}; window.removeEventListener = () => {};
  const h = edges.find(x => x.dataset.e === "se");
  h.listeners.pointerdown[0]({button: 0, pointerId: 1, screenX: 500, screenY: 500, preventDefault() {}});
  // the up was lost (the window moved under the mouse): the next move sees no button and stops
  h.listeners.pointermove[0]({buttons: 0, screenX: 700, screenY: 700});
  await Promise.resolve();
  assert.deepEqual(calls, ["save"]);
  assert.equal((h.listeners.pointermove || []).length, 0);
  // losing the capture ends it the same way
  h.listeners.pointerdown[0]({button: 0, pointerId: 2, screenX: 500, screenY: 500, preventDefault() {}});
  h.listeners.lostpointercapture[0]();
  assert.equal((h.listeners.pointermove || []).length, 0);
  assert.equal(calls.filter(c => c === "save").length, 2);
})();
""")


def test_the_limit_that_runs_out_first_drives_the_gauge_and_a_used_up_limit_sits_still(run_console_js):  # noqa: F811
    run_console_js(r"""
(() => {
  const base = {...usage("a"), provider: "claude",
    windows: [{name: "5h", used_percent: 10, resets_at: null}, {name: "7d", used_percent: 95, resets_at: null}]};
  // the 5h window is quiet, but only 5% of the week is left: the week decides, against 12 hours for a whole week
  const u = {...base, rate: {per_hour: 5, window: "5h", full_in: 64800,
    week: {per_hour: 2.5, full_in: 7200}, limit: "7d", empty_in: 7200}};
  const tag = rateTag(u);
  assert.match(tag, /^<div class="rate mid"/);            // 2.5 %/h of 8.33 %/h = 30%
  assert.match(tag, /<b class="t">2h 00m<\/b>/);
  assert.match(tag, /7d 2\.5%\/h = 30% of full scale \(the whole 7d used up in 12 hours\)/);
  assert.match(tag, / · 5h 5%\/h = 5% of full scale/);   // the other window, in the tip
  // a week going at 9 %/h is past full scale: MAX
  assert.match(rateTag({...u, rate: {...u.rate, week: {per_hour: 9, full_in: 2000}, empty_in: 2000}}), /^<div class="rate boom/);
  // a limit already used up: nothing left to watch, so a still, unlit dial and OUT
  const dead = {...base, windows: [{name: "5h", used_percent: 100, resets_at: future(1)}, {name: "7d", used_percent: 60, resets_at: null}],
    rate: {per_hour: 200, window: "5h", week: {per_hour: 9}}};
  const d = rateTag(dead);
  assert.match(d, /^<div class="rate dead"/);
  assert.match(d, /<b>OUT<\/b>/);
  assert.ok(!/class="sg on"|class="spk"|smk/.test(d), d);
  assert.match(d, /5h at MAX, resets in/);
  // the API's 100% reads 99%, still usable: no MAX, no OUT
  const cap = {...base, windows: [{name: "5h", used_percent: 99.9, resets_at: future(1)}, {name: "7d", used_percent: 60, resets_at: null}]};
  assert.equal(blockedOf(cap), null);
  assert.match(row(cap, null), /<span class="v">99%<\/span>/);
  assert.match(row(cap, null), /has not been refused since this window began: usually still usable/);
})();
""")


def test_no_subscription_is_shown_as_such_not_as_a_login(run_console_js):  # noqa: F811
    run_console_js(r"""
(() => {
  const free = {...usage("f"), provider: "claude", ok: false, plan: "free", windows: [], email: "f@x.com",
    error: "Claude Code is not included in this plan; the usage endpoint says OAuth is not allowed for this organization (subscribe to Pro or Max to use it)"};
  DATA = {now: 1, usages: [free], meta: {accounts: {}}};
  const r = row(free, null);
  assert.match(r, /未订阅 · 没有 Claude Code 额度/);
  assert.doesNotMatch(r, /data-act="login"|login ›/);
  assert.equal(needsLogin(free), false); assert.equal(reauth(free), false);
  assert.match(r, /<div class="plan" title="Free：没有订阅">\$0<\/div>/);
  assert.match(details(free), /f@x\.com/);
  assert.match(details(free), /没有订阅/);
})();
""")


def test_the_end_of_a_subscription_is_shown_to_the_second_and_an_estimate_says_so(run_console_js):  # noqa: F811
    run_console_js(r"""
(() => {
  const at = new Date(); at.setHours(12, 2, 3, 0); at.setDate(at.getDate() + 5);   // noon in 5 days, whatever the hour now
  const cx = {...usage("c"), provider: "codex", plan: "plus", renews_at: at.toISOString(), renews_kind: "end"};
  DATA = {now: 1, usages: [cx], meta: {accounts: {}}};
  let det = details(cx);
  assert.match(det, /<span>到期<\/span>/);
  assert.ok(det.includes(esc(exactTime(at))), det);              // the moment itself, seconds included
  assert.match(exactTime(at), /:\d\d:\d\d/);
  assert.match(det, /Codex 报告/);
  assert.match(renewTag(cx), /<span class="pr">\$20<\/span> 5d/);
  // Claude only says when it began: rolled forward that is a guess, said as such, never a day count
  const cl = {...usage("k"), provider: "claude", plan: "max 5x", renews_at: "2025-03-12T09:00:00+00:00", renews_kind: "start"};
  det = details(cl);
  assert.match(det, /<span>到期<\/span>/); assert.match(det, /未知 · 按订阅开始的时刻推算是 .*，不可靠/);
  assert.match(renewTag(cl), /\$100<\/span> \?<\/div>/);
  // a time you set wins, to the minute
  DATA.meta.accounts["claude:k"] = {renews: "2099-01-02T14:03:00"};
  assert.match(details(cl), /你设置的/);
  assert.ok(details(cl).includes(esc(exactTime(new Date("2099-01-02T14:03:00")))));
  // a plan whose tier can't be told apart says so
  assert.equal(priceOf({...cl, plan: "max"}).text, "$?");
  assert.equal(priceOf({...cl, plan: "max 20x"}).text, "$200");
})();
""")


def test_seen_on_the_21st_an_account_ending_on_the_24th_has_3_days_left(run_console_js):  # noqa: F811
    run_console_js(r"""
(() => {
  // local dates relative to today, as on the user's machine: "today" is the 21st, the end the 24th
  const local = n => { const d = new Date(); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() + n); return d; };
  const ymd = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const cl = changes => ({...usage("k"), provider: "claude", plan: "max 20x", ...changes});
  DATA = {now: 1, usages: [], meta: {accounts: {}}};
  // the subscription began on a 21st, but it is billed on the 24th now (an upgrade moved the day):
  // the old way rolled the 21st forward and said "0 days"; that guess is no longer shown as days
  const began = new Date(local(0)); began.setMonth(began.getMonth() - 2); began.setHours(15, 0, 0, 0);
  const guess = cl({renews_at: began.toISOString(), renews_kind: "start"});
  assert.ok(renewOf(guess).weak);
  assert.doesNotMatch(renewTag(guess), /0d|~/);
  assert.match(renewTag(guess), /\$200<\/span> \?/);
  // the billing page's own date (a date with no time) is that day here: 3 days, not 2 or 0
  const billed = cl({renews_at: ymd(local(3)), renews_kind: "end"});
  assert.equal(renewParts(renewOf(billed)).days, 3);
  assert.match(renewTag(billed), /\$200<\/span> 3d</);
  // a time from the API on the 24th, and a date you set for the 24th: 3 days too
  const exact = cl({renews_at: new Date(local(3).getTime() + 14 * 3600e3).toISOString(), renews_kind: "end"});
  assert.equal(renewParts(renewOf(exact)).days, 3);
  DATA.meta.accounts["claude:k"] = {renews: ymd(local(3))};
  assert.equal(renewParts(renewOf(guess)).days, 3);
  assert.match(renewTag(guess), /3d</);
  // in Plans a guess reads "? 未知" and sorts after every known date
  DATA.meta.accounts = {};
  assert.match(planRow(guess), /"dt "[^>]*>\? 未知</);
  assert.ok(renewTime(guess) > renewTime(billed));
})();
""")


def test_a_subscription_redline_saw_begin_dates_the_renewal_and_wins_over_an_older_date_you_set(run_console_js):  # noqa: F811
    run_console_js(r"""
(() => {
  const local = n => { const d = new Date(); d.setHours(14, 0, 0, 0); d.setDate(d.getDate() + n); return d; };
  const monthAgo = n => { const d = local(n); d.setMonth(d.getMonth() - 1); return d; };
  const iso = d => d.toISOString();
  const cl = changes => ({...usage("k"), provider: "claude", plan: "max 20x", ...changes});
  DATA = {now: 1, usages: [], meta: {accounts: {}}};
  // redline saw it Free, then paid two minutes later, a month ago less 3 days: renews in 3 days, a real count
  const to = monthAgo(3), from = new Date(to.getTime() - 120e3);
  const seen = cl({renews_at: iso(to), renews_kind: "detected", extra: {sub_seen: {from: iso(from), to: iso(to), plan: "max 20x"}}});
  let r = renewOf(seen);
  assert.ok(!r.est && !r.weak && !r.from);
  assert.match(renewTag(seen), /\$200<\/span> 3d</);
  assert.match(renewSource(seen, r), /订阅开始于 约 .*redline 最后一次看到它是 Free、第一次看到它是付费/);
  // redline was off in between (2 days): a range, said as one
  const wide = cl({renews_at: iso(to), renews_kind: "detected", extra: {sub_seen: {from: iso(monthAgo(1)), to: iso(to), plan: "max 20x"}}});
  r = renewOf(wide);
  assert.ok(r.est && r.from);
  assert.match(renewTag(wide), /\$200<\/span> ~1-3d</);
  assert.match(details(wide), /之间（估算）/);
  // switched tier since: the day may have moved, so it is an estimate
  const tier = cl({renews_at: iso(to), renews_kind: "detected", extra: {sub_seen: {from: iso(from), to: iso(to), plan: "pro",
    tier_change: {from: iso(local(-1)), to: iso(local(-1)), was: "pro", now: "max 20x"}}}});
  assert.ok(renewOf(tier).est);
  assert.match(renewTag(tier), /~3d/); assert.match(renewSource(tier, renewOf(tier)), /换档会不会改账单日不清楚/);
  // a date you set before redline saw the new subscription begin: the newer start wins
  DATA.meta.accounts["claude:k"] = {renews: "2099-01-01", renews_set: iso(new Date(from.getTime() - 864e5))};
  assert.ok(!renewOf(seen).set && renewOf(seen).superseded);
  assert.match(renewSource(seen, renewOf(seen)), /比你之前手填的日期新/);
  // ...a date you set after it, or one with no record of when (older versions), is kept only without a newer start
  DATA.meta.accounts["claude:k"] = {renews: "2099-01-01", renews_set: iso(new Date())};
  assert.ok(renewOf(seen).set);
  // claude.ai billing beats everything
  const billed = {...seen, renews_at: iso(local(5)), renews_kind: "billing"};
  assert.equal(renewOf(billed).src, "billing");
  assert.match(renewTag(billed), /5d/);
})();
""")


def test_every_gemini_account_has_its_own_folder_login_and_remove(run_console_js):  # noqa: F811
    run_console_js(r"""
(() => {
  const gem = (name, dir) => ({account: name, provider: "gemini", ok: true, stale: false, email: name + "@gmail.com",
    plan: "ai pro", windows: [{name: "pro", used_percent: 10, resets_at: future(6)}], extra: {dir}});
  DATA = {fetched_at: 1, now: 1, usages: [], meta: {accounts: {}}};
  const main = details(gem("me", {path: "C:\\Users\\z\\.gemini", default: true}));
  assert.match(main, /data-act="gemini-login" data-home="C:\\Users\\z\\.gemini"/);
  assert.doesNotMatch(main, /gemini-remove/);                    // the CLI's own folder stays
  assert.match(main, /Gemini CLI 自己的目录/);
  const other = details(gem("work", {path: "C:\\Users\\z\\.redline\\gemini\\2\\.gemini", default: false}));
  assert.match(other, /data-act="gemini-remove" data-home="C:\\Users\\z\\.redline\\gemini\\2\\.gemini"/);
  // a failed one signs in again in its own folder
  const bad = row({...gem("work", {path: "D:\\g2\\.gemini"}), ok: false, windows: [], error: "not logged in"}, null);
  assert.match(bad, /data-act="gemini-login" data-home="D:\\g2\\.gemini"/);
})();
""")
