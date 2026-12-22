# REDLINE//

> 管理多个 **Claude Code** / **Codex** 账号：同时查看所有账号的额度，自动找到电脑上已有的登录，一键把所有账号登录上线，并且每个账号的网页都在它自己绑定的 Chrome（Google 账号）里打开。

<p align="center"><img src="docs/console.png" width="400" alt="redline console"></p>

- **托盘常驻**：程序待在 Windows 任务栏的“显示隐藏的图标”里。图标的圆环表示所有账号中最高的 5h 用量，点开是一个极简的赛博风控制台。托盘图标和任务栏按钮都是开关：控制台在前面时点一下收起，再点一下回来。
- **Claude 和 Codex 分开放**：顶部有两个标签 `CLAUDE·4` 和 `CODEX·2`（Alt+1 / Alt+2 切换），每页只显示一种账号，一行一个，显示 5h 和 7d 额度、重置倒计时 `↻02:13`，以及数据几秒前更新。
- **用完就是用完**：额度到 100% 时整条进度条变成纯红，数字显示为 `MAX`，不闪烁。所有百分比一律向下取整（99.6% 显示 `99%`）。接口读数是取整过的，报 100% 时可能是 99% 多、还能用，也可能真的用完了，所以 redline 另找证据：Claude 看本机 Claude Code 的对话记录，这个窗口开始以后 Claude Code 被拒过（记录里的 “You've hit your limit”）就是真的用完了，显示 `MAX`；没被拒过就显示 `99%`、仍算能用。Codex 看接口自己的 `limit_reached`。悬停会说明是哪一种。只在其他电脑或网页上用过、本机没有记录的，仍然只能显示 `99%`。
- **自动发现**：`⌕` 或 `scan` 会找出电脑上所有 Claude 和 Codex 的登录。同一个邮箱只登记一次：备份目录、旧副本不会再变成 `邮箱-2` 这样的重复账号。
- **一键登录**：`⚡` 或 `wake` 作用于当前标签页的所有账号。过期 token 自动刷新；需要登录的账号逐个登录，浏览器在该账号绑定的 Chrome profile 里打开。
- **删掉不要的账号**：鼠标移到一行上，点 `✕`，再点一次 `remove?` 确认。删除只是从 redline 里移除，登录文件保留在磁盘上，`scan` 也不会把它加回来。`restore <name>` 可以撤销，`scan all` 可以把删掉的都找回来。
- **自动更新**：exe 会自己检查 GitHub Releases，有新版本就下载、校验 SHA-256、替换自身并重启，不用再手动下载。
- 核心监控功能零依赖（纯 Python 3.11+ 标准库），支持 Windows、macOS 和 Linux。

## 安装

**Windows（不需要 Python）**：从 [Releases](https://github.com/tsljgj/agent-management/releases/latest) 下载 `redline.exe`，放到一个固定的位置，比如 `%LOCALAPPDATA%\redline\`，然后双击运行。第一次启动会自动 `scan` 一遍。之后的版本会**自动更新**，更新时会弹出通知。

> 自动更新的原理：CI 每次在 `main` 上构建通过，就发布一个 `build-<N>` release，附带 `redline.exe` 和 `.sha256` 文件。`claude/*` 分支的构建只发布为 prerelease，不会被自动安装。exe 在启动后约 45 秒检查一次，之后每 6 小时检查一次。发现新版本后，先下载并校验 SHA-256，再把自己改名为 `redline.exe.old`（Windows 允许给正在运行的 exe 改名），把新文件放到原位置并启动它，最后旧进程退出。托盘菜单里可以关掉 **Auto-update**，也可以点 **Check for updates** 手动检查，控制台里对应的命令是 `update`。注意 exe 不要放在 `Program Files` 这种需要管理员权限才能写入的目录。

**从源码安装**：

```bash
pip install -e ".[tray]"     # 不需要托盘的话，pip install -e . 就够了
redline tray                 # 托盘和控制台（Windows 上用 pythonw -m redline tray 可以不弹出黑窗口）
.\scripts\build_windows.ps1   # 自己打包 dist\redline.exe
```

## 快速上手

```bash
redline scan          # 找出电脑上已有的 Claude / Codex 登录并登记（--dry-run 只看不登记）
redline profiles      # 列出 Chrome / Edge / Brave 的 profile 和各自登录的 Google 邮箱
redline wake          # 所有账号上线：刷新过期 token，其余的逐个登录
redline usage         # 在终端里看所有账号的额度
```

账号和 Chrome profile 的对应关系**默认按邮箱自动匹配**：Claude 或 ChatGPT 账号的邮箱等于某个 profile 登录的 Google 邮箱，就算匹配上。对不上时可以手动绑定：

```bash
redline bind claude-work work@gmail.com     # 按 Google 邮箱绑定
redline bind claude-alt "Profile 3"         # 或者按 profile 目录名或显示名
redline bind claude-alt none                # 取消绑定，恢复自动匹配
redline web claude-work                     # 在该 profile 里打开 claude.ai
```

## 控制台

```
REDLINE//   CLAUDE⁴   CODEX¹                           ⚡1   8s   +
work        5h ━━━━━━──────  42%    7d ━━━━━━━━━──  76%
main        5h ━━━━━━━━━━━━  ↻38m   7d ━━─────────  20%
alt         5h ━───────────   8%    7d ━━━━━───────  44%
lab         login ›  token expired
›
```

- 每个账号一行：名字、5h 和 7d 两条进度，以及写在各自进度条下方的**剩余重置时间**（例如 `↻ 2h 07m`、`↻ 2d 20h`；`idle` 表示这个窗口还没开始计时，旁边的 **▶ 开始** 按钮可以立即开始计时，见下文）。weekly 额度还有 20% 以上没用、且 36 小时内就要重置的账号，时间会用青色标出，提醒你赶紧用掉。
- 名字下方有一个**油表盘**，显示账号当前的使用速率。**满刻度**是能区分的最快速度：5h 窗口是 **1 小时用完整个 5h 额度**（每小时 100%），周额度是 **12 小时用完整周额度**（每小时约 8.3%）。表盘按当前速率占满刻度的比例点亮，五等分对应级别：< 20% `LOW`、< 40% `MID`、< 60% `HIGH`、< 80% `HOT`、满刻度以下 `BURN`，到满刻度及以上是 `MAX`（指针顶住）。旁边不写级别，而是写**按现在的速度还能用多久**（例如 `3h 20m`），没在用时写 `IDLE`。悬停能看到每个窗口的 `%/h`、占满刻度的百分比和能用多久。刚启动的几分钟数据不够，暂时不显示。
- **5h 和周额度一起看**：redline 同时量 5h 窗口最近 30 分钟和 7d 窗口最近 1 小时的速率，哪个限制按现在的速度会先用完，表盘就按哪个算（周额度用 12 小时的满刻度）。
- **动画只留给需要注意的**：`BURN` 的文字慢慢呼吸；到 `MAX` 时表盘慢慢明暗呼吸，剩余时间写在一个色块里，不闪、不抖，剩半小时以内呼吸稍快、带一点光晕。已经用到 MAX 的账号没什么要盯的，表盘静止、暗下去，写 `OUT`。
- 5h 或 7d 额度用完的窗口显示满格红条和 `MAX`，条下面照常是重置倒计时；账号要等的那个窗口（几个都用完时是最晚恢复的那个），倒计时会加粗变亮，名字和油表盘变暗。能用的账号左边有一道绿色细线，最推荐的那个是青色，一眼就能看出现在该用哪个、用完的还要等多久。
- 点一行（任意位置）展开或收起详细信息，展开时有一个短动画，右边的 `›` 会转过来。内容只留常看的：第一行灰色小字是邮箱、工作区和绑定的 Chrome；然后是 **plan**（套餐和月费，例如 `Max 20x · $200 / 月`）、**到期**（精确到秒的本地时间和时区，例如 `2026/12/28 14:03:22 GMT+8 · 还有 7 天`；估算的会写明“估算”和原因，点 ✎ 可以填真实时刻）、API credit（本月没有时整行不显示）；Codex 的 banked resets、weekly 没开始计时之类需要处理的事才会多出一行；最后是最近用过的项目和一排按钮（设为 VS Code 登录、打开网页、连接 Console、改名、删除）。5h/7d 的重置时间不再单列，卡片上就有倒计时，悬停可看具体时间。**used in** 只占一行：最近 3 个项目（`●` 表示正在运行，否则是多久之前），点项目名用这个账号打开 VS Code，其余的收在 `+N` 里，悬停可看完整路径。`⋯` 一次展开全部，Esc 全部收起。终端按钮已从卡片上去掉，需要时仍可输入 `jack <name>`。
- Claude 的**单模型周额度**（Fable）画在 7d 那根进度条里，不单独占一行：Fable 一周最多只能用到整周额度的一半，所以条上 50% 处有一道白色刻线（Fable 的上限），条下方一道白色细线是 Fable 已用的部分（Fable 用了 40% 就画到 20% 处）。刻线和细线都是白色加深色描边，条是绿、黄、红、空还是 MAX 都看得清；Fable 用完时细线变红。倒计时后面写着 `Fable 40%`，悬停可看详细。
- 油表盘右边一直显示**订阅的月费和还剩几天**，例如 **`$200 5d`**：金额按套餐的公开标价（Claude Pro $20、Max 5x $100、Max 20x $200；Codex Plus $20、Pro $200；Gemini AI Pro $19.99、AI Ultra $249.99），分不清档位的写 `$?`。天数一周以外灰色；最后一周和油表盘一样变色，4–7 天绿色，2–3 天黄色，1 天以内红色。按每月续费推算出来的日期（`~5d`）只是正常续费，始终是灰色。悬停可以看到精确到秒的到期时刻和它从哪来。Claude 的 OAuth 接口只报告订阅最早从什么时刻开始。升级、退订后重新订阅都会改账单日，但不会改这个时刻，按它每月推算会错（例如开始日是 21 号、账单日已改成 24 号的账号，21 号那天会算成“还剩 0 天”），所以这种推算不显示成天数，只显示 `$200 ?`，悬停能看到推算值和为什么不可靠。更可靠的来源按优先级是：1）连接过 Console 的账号读 claude.ai 账单里的本期结束时刻（这个接口没有公开文档；只取还没过去的日期，只有日期没有时刻的按本地那一天算）；2）你点 ✎ 填的日期，之后每月自动往后推，但如果 redline 之后又看到这个号重新开始订阅，就改用新的；3）接口报告的到期（Codex）；4）redline 自己看到的订阅开始：它记下每个 Claude 登录的套餐变化（只算 profile 接口当场读到的结果，读取失败、token 过期、接口拒绝、只有本地缓存时都不算 Free），最后一次看到 Free 和第一次看到付费之间就是订阅开始的时刻。redline 一直开着时能精确到几分钟，按每月同一时刻往后推并显示天数；中间 redline 没开时只知道一个区间，显示成 `~2-5d`；之后在付费档之间换过（比如 Pro 换 Max），不确定会不会改账单日，标成估算。一直是付费、redline 从没见过它是 Free 的号，没有这个变化可看，仍然要靠账单页或手填。Free 账号在这一格显示 `$0`。Codex 的 banked resets 也一样：最早一张在一周内到期时，`↺ 3` 后面跟上天数（如 `↺ 3 4d`），颜色规则相同。名字下方的这些标记都放在固定宽度的格子里，不会错位。顶部 **PLANS** 标签页把 Claude、Codex 和 Gemini 分开列出所有订阅的月费和到期日，每组最早到期的排在前面，底部写着每月合计；点 ✎ 或输入 `renew <name> YYYY-MM-DD [HH:MM]` 可以填写真实时刻。
- **API credit**：Claude Max 和 Team 套餐每月附带一笔 API 额度（Max 5x $100，Max 20x $200，当月用不完作废），存在套餐关联的 Claude Console 组织里，Agent SDK 和 Claude API 能用，Claude Code 不能用。展开账号，在底部按钮里点 **$ 连接 Console**，在弹出的窗口里登录一次 Console（`redline console <name>` 打开的是同一个窗口）。之后名字下方显示本月还剩多少，例如 `$199`（向下取整到美元）：剩 30% 以下变黄，10% 以下变红；还剩 20% 以上、3 天内就要到期时变成青色，提醒你赶紧用掉。悬停可以看到余额和到期日，展开后是 `API credit  $199.99 left / $200.00 · ↻ 11-21 27d`（悬停看已用多少）。上个月那笔到期、新的一笔还没到账时不再占位置，名字下方和详情里都不显示。读取失败时继续显示上次的数字并标明“未更新”，2 分钟后重试；Console 前面的防护偶尔会对没有 User-Agent 的请求返回网页形式的 403，这种情况不再被当成登录失效。余额正常时最多每 10 分钟读一次。Console 的登录只保存在本机（`~/.redline/console/`，每个账号的登录窗口也各用一个独立目录），只用来读余额，不会显示，也不写进日志。窗口里登录的如果不是这个账号，redline 会拒绝保存。登录过期后按钮变成 **重新连接**。
- Codex 的 **打开网页** 进入 `chatgpt.com` 聊天首页，**用量** 单独打开额度页，两个入口都会使用该账号绑定的 Chrome profile。不同记录若登录了同一 ChatGPT 账号，详情会标明 **共享额度**，不能把它们当作两份额度。
- Codex Free 等只有一个额度窗口的账号会按接口实际返回的时长显示；没有返回窗口时明确显示“未返回额度窗口”。仪表盘右侧简洁显示额外额度（如 `12.5 cr`）和 **Banked resets** 次数（如 `↺ 3`），悬停可看说明。展开账号可查看每张可用重置券的到期时间（本地时区）和剩余时长，按最早到期排序；终端 `redline usage` 也会逐条列出日期。缺失日期明确显示未知，明细获取失败或接口仅返回部分记录时会提示，不影响已取得的额度和次数，也不会把缺失字段当作 0。
- 如果记录的预期邮箱与实际登录邮箱不同，会显示**登录账号不符**并提供重新登录入口，不把其他账号的额度当作该邮箱的额度。此时需要用预期邮箱重新登录；普通同步不会替你更换登录。
- Codex 的 weekly 会区分 **计时中 / 未开始 / 待确认 / 无周额度**。0% 但有未来重置时刻仍是计时中；旧缓存、查询失败、已过期的重置时间和字段缺失不会直接判为未开始，窗口时长缺失也不会直接判为无周额度。**未开始和待确认**都会进入顶部汇总及标签提醒；weekly 排序把未开始和实时用量为 0% 的待确认账号放在前面。实时查询确认未开始或仍待确认时，托盘会给出对应通知；未解决的状态每 24 小时再次提醒一次，不会每次同步都弹窗。提醒时间会跨重启保存，确认计时已开启后清除；从待确认变成确认未开始会立即提醒。
- 未开始账号 weekly 进度条下方的 `待启动` 旁有一个 **▶ 开始** 按钮，点击后通过官方 Codex SDK 发送一次极短请求，消耗少量订阅额度，再查询用量核验是否出现未来 weekly 重置时刻。状态待确认且用量为 0% 时，`待确认` 旁也有 **▶** 可以尝试；请求完成不等于计时已经确认，详情里的「开启计时」一行显示核验结果。它使用所选账号，不切换默认登录。
- `⇅` 切换排序：**默认（付费账号优先）** → **weekly 最快重置**（还能用的排前面，已用满和需要登录的排最后）→ 5h 剩余最多 → 名字。默认排序把付费账号放在免费或套餐未知的账号前面，同组保持原有顺序；其他排序方式仍按各自规则排列。选择会被记住。
- 额度用完时，整条变成纯红，数字位置显示**什么时候恢复**，比如 `↻38m`。
- 青色的名字表示当前页 5h 剩余额度最多的账号。
- 右上角：
  - `⚡N`：只在有账号需要登录、或 token 已过期时出现，点一下把它们都恢复上线：先续期，续不上的再登录。token 过期的账号仍显示上次的用量（变暗），名字下方有 `⟳ renew`，只恢复这一个；已被登出的显示 `login ›`。手动点的续期不受限流等待期限制，立即尝试。
  - `8s`：距上次同步的时间，悬停可以看到同步时刻和下次同步倒计时，点击立即同步。
  - `⋯`：展开所有行的详细信息，包括邮箱、套餐、5h/7d/opus 各自的具体重置时间、extra usage、绑定的 Chrome profile、同步时间、错误信息和登录目录。只想看某一个账号的话，直接点那一行的空白处。
  - `b5`：当前版本号，点一下就检查更新；有新版本时会变成高亮的 `↑b6`，点击后自动下载、校验、安装并重启。
  - `+`：添加账号。
- `+` 面板里可以：
  - 恢复删掉的账号；
  - 选一个还没用过的 Chrome Google 账号，直接新建、绑定并登录；
  - 扫描本机已有的登录；
  - 或者输入一个名字新建账号。
- 账号默认以**登录邮箱**命名，由 scan、`+` 面板或自动迁移生成的名字都是如此。自动命名会补全登录邮箱；Codex 已指定预期邮箱的记录若登错账号，会保留原名并提示身份不符。同一个邮箱在 Claude 和 Codex 下可以同名；在命令行里有歧义时，用 `claude:邮箱` 或 `codex:邮箱` 指明。
- **◆ use in VS Code** 把账号的登录移进 `~/.claude` / `~/.codex`，VS Code 和直接运行的 `claude` / `codex` 都用它。如果之后在 VS Code 的 Codex / Claude 面板里退出再登录，或者在终端里运行 `codex login`，换进去的是浏览器当时登着的那个账号。redline 每次同步都会核对：发现被换了号，「默认」标记就跟到实际登录的账号上（没登记过的会新建一张），原来那个账号提示需要重新登录，控制台日志里也会报警。切换时不会再把别人的登录存进原账号的目录。账号目录里的登录和它的邮箱对不上时，不能设为默认。被覆盖前可能是唯一一份的登录，会先备份到 `~/.redline/stash/`。
- 改名也可以直接**双击名字**，按 Enter 保存、Esc 取消。改名只改显示名，登录和 Chrome 绑定都不受影响。命令行对应 `rename <旧名> <新名>` 或 `redline mv <旧名> <新名>`。
- 双击 `redline.exe` 总会打开控制台：如果它已经在后台运行，会把现有的窗口叫出来；如果旧进程卡死了（比如早期版本更新失败留下的），会先问你要不要重启它。开机自启时只在托盘里待着，不弹出窗口。
- 窗口可以拖**任意边或角**自由缩放，最小 300×160。拖左右边改的宽度会一直保留；高度默认跟着内容（账号数量、展开的行、日志）自动变化，**顶边不动，只往下长、往下缩**，到屏幕底部为止，再多就在列表里滚动。拖过上下边之后，高度就按你拉的来，不再自动变；输入 `fit` 可以恢复自动高度。整条顶栏都能拖动窗口（logo、标签之间的空隙、空白处），按标签或顶栏按钮不会带动窗口。第一次打开时窗口在屏幕水平居中、略偏下的位置。窄屏会自动变布局：先隐藏 logo，再把每行拆成两行；很矮的时候会隐藏命令行。
- 底部的 `›` 是命令行，给喜欢用键盘的人，所有操作也都有按钮。输入命令时才会展开日志，按 Esc 收起。输入 `help` 可以看全部命令。

托盘右键菜单包括：

- Web ▸ 和 Jack in ▸：按账号选择
- Refresh now
- Scan for accounts
- Wake all
- Auto-refresh expired tokens：开关
- Check for updates
- Auto-update：开关
- Start with Windows：开机自启
- Quit

用量越过 80% 或 95% 时会弹出 Windows 通知。

## Token 总量

```bash
redline tokens                                  # 所有账号一共用了多少 token
redline tokens --json tokens.json               # 另存一份公开摘要
redline tokens --publish tsljgj/tsljgj          # 用 gh 把摘要提交到 GitHub 仓库的 stats/tokens.json
```

控制台里输入 `tokens` 看总数；`tokens publish tsljgj/tsljgj` 立即发布一次，并记住这个仓库，之后托盘每天自动重新发布一次（`tokens off` 停止）。发布需要本机装了 [GitHub CLI](https://cli.github.com) 并且 `gh auth login` 过。

- **数从哪来**：Claude Code 每条回复在 `<账号目录>/projects/**/*.jsonl` 里记着 `usage`，Codex 在 `<账号目录>/sessions/**/rollout-*.jsonl` 里有 `token_count`，Gemini CLI 在 `<gemini 目录>/tmp/<项目>/chats/` 的会话文件里每条回复都有 `tokens`。redline 扫描每个 Claude / Codex 账号的目录（包括删掉的账号，用过的 token 照样算）、默认的 `~/.claude`、`~/.codex`，以及 Gemini 标签页看的那些目录，不发任何网络请求。网页版（claude.ai、chatgpt.com、gemini.google.com）的对话不在本机，算不进来。
- **不重复算**：同一条回复流式写了好几行、`--resume` 把旧消息复制进新文件、备份目录里有同一份记录，都按 `(message.id, requestId)` 只算一次；Codex 按会话里的累计值算增量。
- **总数只增不减**：Claude Code 默认 30 天后删掉旧记录（`cleanupPeriodDays`）。每次扫描都并进本机的账本 `~/.redline/tokens.json`，每一天、每个模型保留见过的最大值，所以旧记录删了也不会让总数变小。账本从第一次运行开始记，之前已经被删掉的记录找不回来。
- **总数包括缓存**：`total` = input + output + cache write + cache read。Claude Code 的大头是 cache read，分项都单独列出。
- **公开摘要里没有**账号名、邮箱、项目路径和对话内容，只有总数、按 provider / 模型的分项、每天的数量和连续使用天数。`--publish` 用本机已登录的 `gh`，redline 自己不保存 GitHub token。

## 一键登录是怎么做的

1. **Token 过期，但有 refresh token**：直接刷新并写回凭据文件，不需要浏览器。刷新前会先拿到和 Claude Code 自己一样的锁（`<配置目录>.lock`），拿到锁后重新读一次文件。如果 CLI 刚好已经刷新过，就不再重复刷新，避免 refresh token 轮换导致 CLI 被登出。
2. **没有登录**：Codex 由 redline 自己完成 ChatGPT 登录，流程和 `codex login` 相同，**不需要安装 Codex CLI**。Claude 在后台运行 `claude auth login --claudeai --email <profile 的邮箱>`，同时设置 `BROWSER=redline`。CLI 要打开浏览器时会调用 redline，redline 再用 `chrome --profile-directory=<该账号的 profile>` 打开授权页。授权完成后回调到 localhost，**不需要复制粘贴任何东西**。
3. 等到凭据文件出现新的 token，再去读登上的邮箱。如果和另一个账号重复，或者和绑定 profile 的邮箱不一致，就报警。然后继续登录下一个账号。

## Claude 5h 一键开始

Claude 的 5h 窗口从第一次请求才开始计时。账号已登录、5h 显示 `idle`、周额度没用完时，5h 进度条下方的 `idle` 旁有一个 **▶ 开始** 按钮；终端里对应 `redline start <name>`。

它用本机安装的 Claude Code，以这个账号的订阅登录（`CLAUDE_CONFIG_DIR` 指向它的登录目录，默认账号不设）在一个临时空目录里跑一次 `claude -p "hi" --model haiku`：不带任何工具、设置、hooks、插件、MCP 和 skills，也不保存会话。子进程不继承 `ANTHROPIC_API_KEY` 等 API key 或 token（只有订阅用量才会开始 5h 计时），也不用 `--bare`（它不认 OAuth 登录）。请求最多等 90 秒，期间持有这个登录目录的锁；同一个登录同时只跑一个。结束后重查用量，出现 5h 重置时间才算成功，提示 `5h 计时已开始` 和倒计时；失败时显示简短原因，比如周额度已用完时 CLI 给出的提示。

## Codex weekly 一键启动

`wake` 用于登录或续期；启动 weekly 需要一次实际的 Codex 请求。官方文档提供 [Codex SDK](https://learn.chatgpt.com/docs/codex-sdk) 和 [额度查询字段](https://learn.chatgpt.com/docs/app-server)，但没有单独的“开启 weekly countdown”开关，也没有保证一次请求后一定立即返回周重置时刻。因此 redline 以查询结果为准，不在本地伪造七天倒计时。

点击按钮需 Node.js 18+ 和 npm。首次使用会将固定版本的 `@openai/codex-sdk` 安装到 `~/.redline/codex-sdk`（设置了 `REDLINE_HOME` 则使用对应目录），后续复用；SDK 自带所需 Codex 运行时。此依赖仅用于这个按钮，日常额度监控仍使用 Python 标准库。

请求在临时空目录和隔离配置中运行，使用所选账号的 ChatGPT 登录，不继承 API key、自定义 provider 或项目配置。提示词只要求回复 `OK`，关闭工具和联网能力，使用只读权限。重复点击及同一 ChatGPT 身份的并发请求会被拦住；请求有超时，完成后只重查额度，不自动重复发送模型请求。登录失效、安装失败或无法确认计时时，会显示可诊断的结果。

> 旧版 Claude Code 没有 `claude auth login`，会退回为打开一个终端执行 `/login`。Codex 在 Windows 和 macOS 上不认 `BROWSER`，所以 redline 会读取它打印的授权链接，在正确的 profile 里打开。但 Codex 自己也会在默认浏览器里再开一个标签页，关掉那个就行。

## 原理

| Provider | 目录环境变量 | 凭据 | 用量接口 |
|---|---|---|---|
| Claude | `CLAUDE_CONFIG_DIR` | `.credentials.json`（macOS 在 Keychain `Claude Code-credentials-<hash>`） | `GET https://api.anthropic.com/api/oauth/usage` |
| Codex | `CODEX_HOME` | `auth.json` | `GET https://chatgpt.com/backend-api/wham/usage` |

这两个接口就是 `claude` 的 `/usage` 和 `codex` 的 `/status` 背后调用的接口，返回的百分比和官方显示的一致。

## 其它命令

```bash
redline usage [names] [--json]     # 终端表格或 JSON
redline watch -n 120               # 每 2 分钟刷新一次
redline serve                      # 在浏览器里打开同一个控制台 http://127.0.0.1:8765
redline add claude work / redline rm exp1 exp2 / redline restore exp1
redline run work -- --resume       # 以 work 账号运行 claude
redline start work                 # 立即开始 work 的 Claude 5h 计时（发一条最短的请求）
redline console work               # 连接 work 的 Claude Console，显示每月 API credit
eval "$(redline env work)"         # 在当前 shell 切换到 work 账号
```

## 工作区（`redline ws`）

一个工作区由一个名字、若干仓库、每个 provider 一个登录目录和一个 VS Code Profile 组成。例如 quant 仓库在 `quant` Profile 里打开，Claude 用 `D:\claude-config-quant` 的登录。目前只读：redline 只看、只报告，不移动任何登录。

```bash
redline ws list                 # 所有工作区：Profile、仓库、各 provider 登录的账号
redline ws status [ws] [--json] # 账号、5h/7d 和漂移；在仓库里运行时只显示当前工作区
redline ws scan [--dry-run]     # 重新发现，报告差异
```

- **发现**：读 `~/.claude/profiles.json`（`claude_profile.py` 的登记表）和 VS Code 的 Profile（`storage.json` 的 Profile 列表与文件夹关联，各 Profile `settings.json` 里的 `claudeCode.environmentVariables` / `terminal.integrated.env.*`）。没设变量的 Profile 归 `default`；`.claude-experiment*` 目录不算工作区。这些文件 redline 只读不写。
- **登记表**：`~/.redline/workspaces.json`，首次使用时自动扫描生成。手动改过的工作区加上 `"user": true`（或者只锁某几项，如 `"user": ["repos"]`），之后 `scan` 不会覆盖，只报告差异。
- **谁登在哪**：Claude 读该目录 `.claude.json` 里的邮箱（默认目录读 `~/.claude.json`），Codex 看哪个账号的登录在那个目录里，然后按邮箱对应到 redline 的账号。不读 token。额度用最近一次同步的缓存，`--fetch` 才会现查。
- **漂移**：工作区目录没有登录；仓库在别的 Profile 里打开（例如 OSWorld 在 Default 里打开）；Profile 里还开着别的文件夹（`+N folders`）；两个工作区登的是同一个账号（共享额度）；Profile 指向别的目录或者不存在。每条都附一行修复命令。
- **控制台**：展开账号可以看到它的登录在哪些工作区；有漂移时，顶部出现一行提示，只显示第一条，其余收在右边的 `+N ▾` 里，点这一行展开全部、再点收起（会记住）；悬停每一条看怎么修。

## 注意

- 控制台只监听 `127.0.0.1`。每次启动会生成随机 token，并校验 Host 头，所以其他网页无法借本地端口去开终端或浏览器。
- Claude 用量接口的限流比较严格，默认每 120 秒同步一次（`-n` 可调），手动刷新至少间隔 15 秒。被限流时继续显示旧数据；接口给了 Retry-After 的，到点之前不再请求这个账号（Free 账号常见，约 20 分钟）。
- Claude 的套餐按 profile 接口的实时结果显示：每 30 分钟重新读一次，手动同步（点 ⟳）时立即重读；本地凭据里的套餐信息变化、或用量接口的结果和缓存的 Free/付费状态对不上时，也会马上重读，所以换订阅后最多一个同步周期就会更新。`.credentials.json` 里的 `subscriptionType` 只记着登录那天的套餐，续期 token 不会更新它；以前 Max 退订变成 Free 后仍显示 Max，升级后仍显示旧套餐。Free 账号显示 `FREE`，默认排序排在付费账号后面。Claude Free 套餐不含 Claude Code，用量接口会拒绝（403 `oauth_not_allowed_for_organization` 或 429）。这时这一行显示“未订阅 · 没有 Claude Code 额度 · 订阅 ↗”，不提示重新登录，也不算进 ⚡，详情照常能看（邮箱、套餐）。用量接口返回其他 403/401 时，redline 先用 profile 接口确认：profile 说是 Free 就显示未订阅；profile 正常就说“额度接口暂时拒绝（登录正常）”，不再误报成要重新登录。Claude Code 本地缓存的是 Free 账号、token 又过期了，也显示未订阅，而不是要求登录。旧套餐时期的用量数字也不再显示。
- Claude 用量接口返回的百分比在 redline 里统一减 1 显示（低于 1% 显示 0%，接口的 100% 显示 99%、仍算能用）。这是一个校准值（`providers/claude.py` 里的 `PERCENT_OFFSET` 和 `AT_CAP`），如果以后对不上可以改。Claude 的 5h/周额度如果以后在接口里带了 reset 券（claude.ai 设置里的 Resets），会像 Codex 一样显示 `↺ N` 和到期时间；目前还没看到接口返回这一项，日志里会记下接口实际返回的字段名（不记数值）。
- **Gemini**：本机有 Gemini CLI 的 Google 登录（`~/.gemini/oauth_creds.json`）时，**GEMINI** 标签页里每个登录一行（标签页一直都在；还没有登录时，页面上有 **登录 Gemini** 按钮，会打开一个终端运行 `gemini`，在里面选 Login with Google，登录完自动出现在这里；页面还会列出查过的地方：找没找到 Gemini CLI、`~/.gemini` 里有没有 `oauth_creds.json`、登录方式是不是 Login with Google），每个登录一行：pro 和 flash 两条额度（同一系列取剩余最少的模型），名字下方显示月费（如 `$19.99`），展开后有邮箱、套餐和月费、到期（Gemini 不报告，可以点 ✎ 自己填）、项目、各模型剩余百分比和重置时间。额度来自 Gemini CLI 自己用的 Code Assist 接口（`loadCodeAssist` / `retrieveUserQuota`），只读不写；access token 过期时用 Gemini CLI 安装包里的 OAuth client 在内存中续期，不写回文件（新版 Gemini CLI 把安装包拆成了 `bundle/chunk-*.js`，以前只找 `gemini.js`，找不到 client 就续期不了，token 一过期 Gemini 就连不上；现在会在这些分块里找）。续期失败时提示在终端运行一次 `gemini`。**多个 Gemini 账号**：在 GEMINI 标签页点右上角 **+**，redline 会给新账号建一个单独的目录（`~/.redline/gemini/2/.gemini`、`3/.gemini`……），并打开一个终端运行 `gemini`，让它把登录存进这个目录（用 `GEMINI_CLI_HOME` 指过去）；在终端里选 Login with Google，浏览器里选另一个 Google 账号，下次同步就会多出一行。原来 `~/.gemini` 里的登录完全不动。每个账号展开后有 **登录 / 重新登录**（在它自己的目录里重新登录）和 **✕ remove**（只从列表里去掉，登录文件保留；Gemini CLI 自己的 `~/.gemini` 不能去掉）。目录列表存在 `config.json` 的 `settings.gemini_homes` 里。`Alt+数字` 按屏幕上标签的顺序切换。 读额度失败时，卡片上写着中文原因，旁边有 retry 和 **登录 ›**；展开后是完整的报错（包括 Google 自己返回的错误信息）和上面那些检查结果，可以直接截图发出来。找 Gemini CLI 时会用和 Claude/Codex 一样的办法：重新读注册表里的 PATH，并查 npm、pnpm、nvm、volta 等常见位置（托盘开机自启时 PATH 可能是旧的）；设置了 `GEMINI_CLI_HOME` 时去它下面的 `.gemini` 找登录。
- 托盘和 `serve` 默认开启 auto-refresh，也就是自动刷新过期 token，可以在托盘菜单里关掉。`redline usage` 默认只读，需要刷新时加 `--refresh-tokens`。
- Claude 的 access token 大约 8 小时过期，redline 会自己续期，没在用的账号也不用重新登录。续期请求要带和 Claude Code 一样的 User-Agent（`axios/…`）：token 接口对 `claude-code/2.1.0` 一律返回 429，早期版本因此一直续期失败。如果真的被限流，redline 会等一段时间再试（遵守 Retry-After，没有就等 30 分钟），期间继续显示这个账号**上次拿到的用量**（重启、自动更新后也会保留）。如果某个窗口的重置时间已经过了，就显示为已重置。
- refresh token 本身大约在登录 30 天后失效（凭据里的 `refreshTokenExpiresAt`），续期不会延长这个期限。到期后只能重新登录一次，这是服务器的规定。
- 存在 macOS Keychain 里的 Claude 凭据不会被改写，需要在该账号下运行一次 `claude` 让它自己刷新。
- 如果 Codex 配置了 `cli_auth_credentials_store = "keyring"`，本工具目前读不到它的 token。
- 旧版 Windows 10 上控制台窗口打不开的话，需要安装 [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)。exe 没有代码签名，SmartScreen 可能会拦截，点“仍要运行”即可。
- 配置保存在 `~/.redline/config.json`（可以用 `REDLINE_HOME` 修改）。旧的 `~/.agentman` 会被自动沿用。

## 类似项目调研（2026-09）

| 项目 | 形态 | 多账号 | Claude | Codex | 说明 |
|---|---|---|---|---|---|
| [steipete/CodexBar](https://github.com/steipete/CodexBar) | macOS 菜单栏 | ✓（token accounts） | ✓ | ✓ | 最成熟，支持几十个 provider，**仅限 macOS** |
| [f-is-h/Usage4Claude](https://github.com/f-is-h/usage4claude) | macOS 菜单栏 | ✓ | ✓ | ✓ | 支持多个 Claude 账号和组织，也支持 Codex |
| [crandrosoff/clauth](https://github.com/crandrosoff/clauth) | CLI / TUI / MCP | ✓ | ✓ | ✗ | 切换 Claude 账号，快到上限时自动切换，**只支持 Claude** |
| [CodeZeno/Claude-Code-Usage-Monitor](https://github.com/CodeZeno/Claude-Code-Usage-Monitor) | Windows 任务栏 | ✓ | ✓ | ✓ | **仅限 Windows** |
| [jens-duttke/usage-monitor-for-claude](https://github.com/jens-duttke/usage-monitor-for-claude) | Windows 托盘 | 每个账号开一个进程 | ✓ | ✗ | |
| [Maciek-roboblog/Claude-Code-Usage-Monitor](https://github.com/Maciek-roboblog/Claude-Code-Usage-Monitor) | 终端 | ✗ | ✓ | ✗ | 通过本地 jsonl 日志估算 token，**不是**官方百分比 |

本项目的定位：**跨平台（包括 Linux 和远程服务器）的 CLI + Web**，同时支持 Claude 和 Codex 的多账号。可以用 JSON 接入其他工具，也可以跑在一台服务器上集中看所有账号。

## 开发

```bash
pip install pytest && python -m pytest -q
```

## Roadmap

- [x] 快到上限时提醒（Windows 通知）
- [ ] 提醒推送到 webhook / Telegram
- [ ] 记录用量历史并画趋势图（SQLite）
- [ ] 自动推荐或切换到剩余额度最多的账号（`redline pick claude`）
- [x] Gemini CLI 额度（只读）
- [ ] 支持 Cursor / Copilot 等更多 provider
