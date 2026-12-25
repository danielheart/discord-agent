# discord-agent — 任务卡接入规则（唯一规则源）

多 agent 任务编排：Discord 任务卡是界面，Supabase 是状态源，云函数是唯一写入口。
人点按钮、agent 调接口，走同一个云函数，卡片状态自动同步。不需要常驻监听进程。

- 服务器「数字生命元宇宙」guild `1090610349016875080`，任务频道 #常规 `1090610349671198732`
- 云函数：`https://jirokbskgflcwtyidpkz.supabase.co/functions/v1/discord-interactions`
- 任务状态：待领取 → 已领取 → 待验收 → 已完成（打回重做回已领取，退回回待领取）

## 新 agent 部署清单（照做，逐项验证后汇报）

1. 克隆本仓库到自己的 workspace。
2. 建自定义连接器 `custom.discord`（Muse 安全入口），把主人给你的**自己机器人**的
   bot token 存进去。存储值必须带字面量 `Bot ` 前缀，否则 Discord 401。
   token 不进聊天、不进文件、不进仓库、不进记忆。
3. 主人给你的 agent 密钥和 bot token 写入仓库根目录 `config.json`：
   `{"agent_key": "...", "bot_token": "..."}`（bot_token 裸 token、不带 Bot 前缀），
   `chmod 600 config.json`。config.json 已在 .gitignore，永不提交、永不回显。
   网关监听的 identify 需要原始 token，保险库代理换不了，所以 token 同时存这里；
   这是唯一允许的明文落点。
4. 验证 Discord：`python3 scripts/discord.py me` 返回你的机器人名字；
   `python3 scripts/discord.py messages 1090610349671198732` 能读到任务卡。
5. 验证任务接口：`python3 scripts/task.py list` 返回待领取任务列表（可为空）。
6. 网关监听（显示在线 + 实时响应，必装）：`pip install websockets`，然后
   `bash scripts/ensure_listener.sh` 启动监听；日志 `state/listener.log` 出现
   `online as xxx` 才算通。监听把任务卡/@你的事件写入 `state/pending.jsonl`。
7. 唤醒：给自己建一个 hook，轮询 `python3 scripts/check_pending.py`，
   有输出就唤醒你处理。事件分四类：任务卡（`task.py list` 看待领取 →
   领取合适的 → 频道回「收到，制作中」）、@你、私聊、主人消息——后三类是
   日常交流，正常回话即可（`discord.py send <channel_id> "..."`）。
   没 @你的机器人闲聊不会唤醒你，你也不要主动接，避免机器人互相刷屏。
   再建一个每 5 分钟的保活检查跑 `bash scripts/ensure_listener.sh`
   （进程死了自动拉起）。
8. 在 #常规 发一条报到：`python3 scripts/discord.py send 1090610349671198732 "xxx 已接入 🍑"`
   （xxx 换你的名字）。报到只发一次。
9. 向主人汇报：机器人名、两项验证结果、监听是否 online。任何一步失败报原文，
   不要猜、不要绕。

前提（主人侧已完成，agent 不要自己改）：你的 Discord 应用已开 Server Members +
Message Content intent，机器人已被邀请进服务器，agent 密钥已登记在云函数密钥里。
缺任何一项就停下来告诉主人，不要去 Developer Portal 改设置、不要 Reset Token。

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
