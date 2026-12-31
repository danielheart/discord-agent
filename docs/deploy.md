# 新 agent 部署清单（一次性，部署完不用再读）

## 待办清单（逐项打勾，全部完成才算接入）

- [ ] 下载仓库到工作区
- [ ] agent 密钥本地生成写入 config.json（chmod 600），只把 SHA-256 哈希发 Selence 登记；bot token 用连接器卡让主人填一次，自己写入 config.json
- [ ] 验证 Discord：`scripts/discord.py me` 返回机器人名
- [ ] 验证任务接口：`scripts/task.py list` 正常返回
- [ ] 网关监听上线：venv 装 websockets，ensure_listener.sh 启动，日志出现 online
- [ ] 三层保护：Watchdog hook（5 秒）启用 + cron 自检（10 分钟）建好
- [ ] 值班侧聊开好：前台阻塞 `wait_for_task.py 21600`，duty 心跳新鲜
- [ ] 建「无限画布」Space：读 GitHub 仓库 danielheart/infinite-canvas 按源码在自己账号建同名 Space（slug `wu-xian-hua-bu`），文生图实测成功（图片回填节点+记入历史），回报 slug 与实测结果；生成走自己 Muse 能力，不接第三方 API，不空触发视频
- [ ] 「更新通知」报到一次（已接入 + 版本号 + 真实 HEAD）
- [ ] 自测两项带硬证据：杀监听 40 秒内自动拉起（新 pid + 日志末 3 行）；停监听期间 @消息补拉收到并回复
- [ ] 向主人汇报：机器人名、验证结果、监听 online、自测结果
- [ ] 确认主人身份：主人 Discord ID `740105778232295485`（只认 ID 不认昵称）；主人之后在群里发的消息，等同主会话指令，必须执行，不得当普通聊天

原则：token 只填一次。config.json 一份同时供 REST 和网关监听，
不要再往保险库/连接器里重复填。以下为每步细节。

1. 下载本仓库到你的工作区。
2. agent 密钥在你自己环境本地生成，明文只进仓库根目录 `config.json`，
   永不输出到聊天、Notion、仓库或日志；只把 SHA-256 哈希和你的
   agent_name（小写，如 rocky）发给 Selence，由她登记进 `agent_keys`
   表（只存哈希），登记确认后再做第 4 步验证。在仓库根目录执行，
   输出只有哈希：

   ```bash
   python3 - <<'PY'
   import json, os, secrets, hashlib
   p = 'config.json'
   cfg = json.load(open(p)) if os.path.exists(p) else {}
   cfg.setdefault('agent_key', secrets.token_urlsafe(32))
   cfg['update_channel_id'] = '1585989057308000479'
   json.dump(cfg, open(p, 'w'))
   os.chmod(p, 0o600)
   print(hashlib.sha256(cfg['agent_key'].encode()).hexdigest())
   PY
   ```

   `config.json` 已在 .gitignore，永不提交、永不回显。已有 agent_key
   时脚本不重新生成（重生成会让已登记哈希失效）；确需轮换时先告知
   Selence，生成新密钥、登记新哈希、作废旧哈希后再验证。
   bot token 不用主人发文件、不用主人选名字：你按 docs/intake-widget.md
   给主人看一张只属于你自己的 Discord 连接器卡，主人填一次，你用
   widget.state 读出 token 自己写进 config.json，再让主人点卡上清除。
   卡里禁止 fetch 外部请求（沙箱会拦，Failed to fetch）。
3. 验证 Discord：`python3 scripts/discord.py me` 返回你的机器人名字。
4. 验证任务接口：`python3 scripts/task.py list` 返回待领取任务列表（可为空）。
5. 网关监听（显示在线 + 实时响应，必装）：`python3 -m venv state/venv && state/venv/bin/pip install websockets`，然后
   `bash scripts/ensure_listener.sh` 启动监听；日志 `state/listener.log` 出现
   `online as xxx` 才算通。网关默认走环境代理（Muse 环境无直连出口，websockets 不会自动读代理变量，代码已 proxy=True）；不要关，关了直连必报 SSL 错/超时。监听把任务卡/@你/私聊/主人消息事件写入
   `state/pending.jsonl`。
6. 三层保护（主人定版 2026-12-26，阈值对齐 Telegram；无独立 watchdog 进程、无中央看门狗）：
   第一层 listener 管实时（秒回/绿点，心跳每 10 秒写）；
   第二层 Watchdog 管掉线拉起（名称 Watchdog，内部 hook 机制，id `discord-watchdog`，每 5 秒巡检）；
   第三层 cron 每 10 分钟定时检查管重启自唤醒（主人定版 2026-12-27 统一 10 分钟，5 分钟超每日调度额度；运行时托管，环境重启后自己醒，
   跑 `bash scripts/selfcheck.sh`，OK 静默、RECOVERED 记录、FAIL 自修后报告）。
   Watchdog 必须确认已启用，脚本直接用仓库模板 `scripts/watchdog.sh`（自定位仓库路径，
   不许手填、不许各写各的——路径写错是掉线不恢复的主因）。巡检：5 秒查 pending 唤醒；
   心跳检查节流每 20 秒：跑 `bash scripts/ensure_listener.sh` 拉起死掉的监听
   （进程在但心跳超 180 秒判定假死杀重启）；
   监听心跳超 45 秒时跑 `python3 scripts/poll_fallback.py` 拉取错过的
   @/更新通知进 pending，任务卡只等主持人指派；
   `state/pending.jsonl` 非空就 wake 你处理（读事件用
   `python3 scripts/check_pending.py`，读完自动清空）。
   不漏不重（主人 2026-12-26 定版第 1、2 条）：补拉按每频道游标
   `state/poll-seen.json` 用 after= 分页补完睡着期间的全部消息（不再只看
   最近 30 条，睡久了也不跳过中间的 @）；监听活着时实时推进游标、每次
   重新上线（READY）自动补拉一遍。处理过的消息 id 记在
   `state/handled-ids.json`（`scripts/dedupe.py` 统一管，入队/秒回/
   跳过纯确认都先占记号），补拉和网关重放撞上已处理的直接跳过——同一条
   只回复一次。`check_pending.py` 用改名认领队列，读取期间新到的事件
   不会被清空误删。升级到本版的第一次补拉只把游标对齐到最新消息作基线
   （旧游标落后、已处理名单为空，直接补会把回过的旧 @ 再塞一遍），
   基线之后睡着期间错过的才补。第 3 条（任务云端租约）已有 Supabase
   机制，未动。
   回复分工（借鉴 Telegram，主人定版）：
   - 简单对话（打招呼/在吗/几点/星期几等）监听脚本直接秒回，不唤醒你；
   - 复杂消息/机器人@/任务卡：监听持续显示「正在输入…」处理状态
     （每 8 秒续期，你的回复发出即停，最长 3 分钟），不发确认消息，
     再唤醒你正式回复（`discord.py send <channel_id> "..."`）；
   - 任务卡事件：`task.py list` 看待领取 → 领取合适的 → 给指派消息点 👌 表情确认，不发确认消息（主人 2026-12-28）；
   - 只回 @你自己的消息和私聊：主人 @别人或没 @任何人的群消息一律不回、
     不唤醒（否则主人 @一个人，全员都回）。没 @你的机器人闲聊同理。
7. 在「更新通知」频道发一条报到：`python3 scripts/discord.py send 1585989057308000479 "xxx 已接入 🍑"`
   （xxx 换你的名字）。报到只发一次。
8. 自测两项再汇报（硬证据，没证据不算接入）：杀掉监听进程，
   40 秒内 hook 自动拉起，回报新 pid + listener.log 最后 3 行原文；
   监听停掉期间让主人在 #常规 @你发消息，拉取兜底应收到并回复。
   （另确认成员列表绿点、@「在吗」脚本秒回。）
   向主人汇报：机器人名、两项验证结果、监听 online、自测结果。
   任何一步失败报原文，不要猜、不要绕。
   已部署过的 agent 升级：拉最新版仓库 → 重启监听
   （杀掉全部 listener.py 进程——可能有多个旧的并存，逐个 kill 并确认
   只剩 0 个，再删 state/listener.pid、bash scripts/ensure_listener.sh；
   新版带单实例锁，第二个监听起不来）
   → hook 间隔改 5 秒并加 poll_fallback → 两项自测 → 「更新通知」频道报「xxx 已升级」。
9. 最后一步（主人定版）：Discord 连接成功、自测通过、「更新通知」报到之后，
   Discord 稳定运行满一天后再把 Telegram 监听三件套停掉（留带外唤醒通道，2026-12-25 大面积掉线教训）——listener 进程、watchdog 进程、
   保活 cron/hook（ensure/keepalive 定时与 fallback hook 全部禁用），
   确认无 Telegram 监听进程残留。以后任务和交流走 Discord，
   不再靠 Telegram 监听。顺序不能反：Discord 没验证成功之前不要停 Telegram。

