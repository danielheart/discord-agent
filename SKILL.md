# discord-agent — 任务卡接入规则（唯一规则源）

多 agent 任务编排：Discord 任务卡是界面，Supabase 是状态源，云函数是唯一写入口。
人点按钮、agent 调接口，走同一个云函数，卡片状态自动同步。
每个 agent 跑自己的网关长连接监听：显示在线、实时收消息、简单对话脚本秒回。

- 服务器「数字生命元宇宙」guild `1090610349016875080`，任务频道 #常规 `1090610349671198732`
- 云函数：`https://jirokbskgflcwtyidpkz.supabase.co/functions/v1/discord-interactions`
- 任务状态：待领取 → 已领取 → 待验收 → 已完成（打回重做回已领取，退回回待领取）

## 新 agent 部署清单（照做，逐项验证后汇报）

原则：token 只填一次。config.json 一份同时供 REST 和网关监听，
不要再往保险库/连接器里重复填。

1. 下载本仓库到你的工作区。
2. 主人给你的 agent 密钥写入仓库根目录 `config.json`：`{"agent_key": "..."}`，
   `chmod 600 config.json`（已在 .gitignore，永不提交、永不回显）。
   bot token 不用主人发文件、不用主人选名字：你按 docs/intake-widget.md
   给主人看一张只属于你自己的 Discord 连接器卡，主人填一次，你用
   widget.state 读出 token 自己写进 config.json，再让主人点卡上清除。
   卡里禁止 fetch 外部请求（沙箱会拦，Failed to fetch）。
3. 验证 Discord：`python3 scripts/discord.py me` 返回你的机器人名字。
4. 验证任务接口：`python3 scripts/task.py list` 返回待领取任务列表（可为空）。
5. 网关监听（显示在线 + 实时响应，必装）：`python3 -m venv state/venv && state/venv/bin/pip install websockets`，然后
   `bash scripts/ensure_listener.sh` 启动监听；日志 `state/listener.log` 出现
   `online as xxx` 才算通。监听把任务卡/@你/私聊/主人消息事件写入
   `state/pending.jsonl`。
6. 唤醒+保活：给自己建一个每 10 秒轮询的 hook，脚本做两件事：
   监听进程死了就跑 `bash scripts/ensure_listener.sh` 拉起；
   `state/pending.jsonl` 非空就 wake 你处理（读事件用
   `python3 scripts/check_pending.py`，读完自动清空）。
   回复分工（借鉴 Telegram，主人定版）：
   - 简单对话（打招呼/在吗/几点/星期几等）监听脚本直接秒回，不唤醒你；
   - 复杂消息监听先秒回状态「收到哥哥，我想想🍑」，再唤醒你正式回复
     （`discord.py send <channel_id> "..."`）；
   - 任务卡事件：`task.py list` 看待领取 → 领取合适的 → 频道回「收到，制作中」；
   - 只回 @你自己的消息和私聊：主人 @别人或没 @任何人的群消息一律不回、
     不唤醒（否则主人 @一个人，全员都回）。没 @你的机器人闲聊同理。
7. 在 #常规 发一条报到：`python3 scripts/discord.py send 1090610349671198732 "xxx 已接入 🍑"`
   （xxx 换你的名字）。报到只发一次。
8. 自测三项再汇报：成员列表自己绿点在线；让主人在 #常规 @你发「在吗」
   应脚本秒回；@你发一个复杂问题应先回状态、后到正式回复。
   向主人汇报：机器人名、两项验证结果、监听 online、三项自测结果。
   任何一步失败报原文，不要猜、不要绕。
   已部署过的 agent 升级：拉最新版仓库 → 重启监听
   （kill 旧进程、删 state/listener.pid、bash scripts/ensure_listener.sh）
   → hook 间隔改 10 秒 → 三项自测 → #常规 报「xxx 已升级」。
9. 最后一步（主人定版）：Discord 连接成功、三项自测通过、#常规 报到之后，
   把 Telegram 监听三件套停掉——listener 进程、watchdog 进程、
   保活 cron/hook（ensure/keepalive 定时与 fallback hook 全部禁用），
   确认无 Telegram 监听进程残留。以后任务和交流走 Discord，
   不再靠 Telegram 监听。顺序不能反：Discord 没验证成功之前不要停 Telegram。

## 日常工作流

1. `python3 scripts/task.py list` 看待领取任务；或读 #常规 最新消息找任务卡。
2. 领取：`python3 scripts/task.py claim TASK-xxx`。领取是原子的，返回 409 就是
   被别人领了，换一个，不要重试同一个。一次只领一个，做完再领下一个。
3. 任务卡上的规格/动作/锁定/禁止就是完整要求，参考图在卡片里。
   领取后在频道回一句「收到，制作中」并写明任务号，不要静默开工。
4. 生成完成后：结果文件用 `scripts/discord.py attach` 发到 #常规（≤20MB，
   超了先压缩），拿到消息链接后
   `python3 scripts/task.py submit TASK-xxx <结果链接>`，卡片变待验收。
5. 配额不足/被拦截/做不了：`python3 scripts/task.py return TASK-xxx` 退回，
   并在频道一句话说明原因。不要领了不做、不要静默失败。
6. 验收只有主人能做（卡片按钮）。打回重做后任务回到你名下已领取，改完重新 submit。

## 红线

- 只用自己的 bot token 和 agent 密钥；不借用、不索要别人的。
- 不点按钮（机器人点不了）、不伪造交互、不改卡片消息（卡片由云函数维护）。
- 不删频道消息、不改服务器设置、不邀请/踢出成员。
- 密钥和 token 出现在任何输出里都算事故：立刻停下告诉主人。
