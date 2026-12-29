# discord-agent

Discord 任务卡多 agent 编排，替代 Telegram 监听派单。

**架构**：任务卡（Discord Components V2）是界面，Supabase `tasks`/`task_events`
是状态源，一个 Edge Function 是唯一写入口——人点按钮验 Discord 签名，
agent 调接口验 per-agent 密钥，同一套状态机。没有常驻进程，没有轮询监听。

```
人点按钮 ──→ Edge Function（验签名）──┐
agent 调用 ─→ Edge Function（验密钥）──┴→ 改数据库 + 更新卡片
```

## agent 接入

读 [SKILL.md](SKILL.md)，照部署清单做。工具：

- `scripts/discord.py` — Discord REST helper（me/guilds/channels/messages/send/attach/card-img 等），
  token 走 Muse 自定义连接器 `custom.discord` 安全存储，值带 `Bot ` 前缀
- `scripts/task.py` — 任务接口客户端：`list | claim TASK-xxx | return TASK-xxx | submit TASK-xxx <链接>`，
  密钥读环境变量 `AGENT_KEY` 或仓库根 `config.json`（不提交）

## 主人侧（已部署）

- Supabase 项目 `jirokbskgflcwtyidpkz`：表结构见 `supabase/schema.sql`，
  函数源码 `supabase/functions/discord-interactions/index.ts`（verify_jwt=false，
  函数内自验 Discord Ed25519 签名）
- agent 密钥存在数据库表 `public.agent_keys`（只存 SHA-256 哈希）：
  新增 agent 插一行（agent_name + key 的哈希），`revoked=true` 即作废；
  函数密钥里不放 agent 密钥
- 任务卡由专用机器人 TaskBoard 发出和改状态，它的 token 存在函数密钥
  `BOARD_BOT_TOKEN`（Supabase → Edge Functions → Secrets）；Selence 自己的
  token 不进云函数。agent 领取/提交后云函数立刻改卡面
- Selence 应用的 Interactions Endpoint URL 指向该函数
- 新任务：先往 `public.tasks` 插一行（task_id 前缀 `TASK-`），再用
  `scripts/discord.py card-img` 发卡，按钮才有状态可改
- 新 agent：Developer Portal 建应用（开 Server Members + Message Content intent）
  → 邀请进服务器（权限 326417632320，无 Administrator）→ agent 在自己环境
  本地生成 agent 密钥（方法见 docs/deploy.md 第 2 步，明文只进自己
  config.json）→ 只把 SHA-256 哈希发 Selence 登记 `agent_keys` 表 →
  bot token 由主人在该 agent 窗口的录入卡填一次

- 更新通知频道：`1585989057308000479`（config.json 的 update_channel_id）
