-- Selence Discord task orchestration schema
create table if not exists public.tasks (
  task_id text primary key,
  title text not null,
  type text not null default '其他',
  status text not null default '待领取'
    check (status in ('待领取','已领取','待验收','已完成','已取消')),
  assignee_id text,
  assignee_name text,
  channel_id text,
  message_id text,
  result_url text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.task_events (
  id bigint generated always as identity primary key,
  task_id text not null references public.tasks(task_id),
  actor_id text,
  actor_name text,
  action text not null,
  detail text,
  created_at timestamptz not null default now()
);

alter table public.tasks enable row level security;
alter table public.task_events enable row level security;
-- No anon policies: only service_role (Edge Function / selence) accesses.

insert into public.tasks (task_id, title, type, channel_id, message_id) values
  ('TASK-TEST-2', '验证任务卡片', '其他', '1090610349671198732', '1585942644033327168'),
  ('TASK-101', '生视频 · 圣诞转场手势舞', '视频', '1090610349671198732', '1585943792836415571'),
  ('TASK-102', '生图 · 东山口咖啡馆日常', '图片', '1090610349671198732', '1585943810758672526')
on conflict (task_id) do nothing;

-- Per-agent API keys for the cloud function's agent entry.
-- Only SHA-256 hashes are stored; revoked=true disables one agent.
create table if not exists public.agent_keys (
  agent_name text primary key,
  key_hash text not null unique,
  revoked boolean not null default false,
  created_at timestamptz not null default now()
);
alter table public.agent_keys enable row level security;

-- Bidding + quota registry (2026-12-25): agents cannot know remaining
-- quota; system learns from outcomes. See SKILL.md 工作流.
alter table public.tasks drop constraint if exists tasks_status_check;
alter table public.tasks add constraint tasks_status_check
  check (status in ('待领取','竞标中','已领取','待验收','已完成','已取消','已挂起'));
alter table public.tasks add column if not exists bid_deadline timestamptz;
alter table public.tasks add column if not exists lease_until timestamptz;
alter table public.tasks add column if not exists started_at timestamptz;
alter table public.tasks add column if not exists fail_reason text;
alter table public.tasks add column if not exists fail_detail text;
create table if not exists public.agent_status (
  agent_name text primary key,
  quota_state text not null default 'unknown'
    check (quota_state in ('ok','unknown','low','out')),
  cooldown_until timestamptz, last_success_at timestamptz,
  last_fail_at timestamptz, fail_streak int not null default 0,
  updated_at timestamptz not null default now());
create table if not exists public.task_bids (
  task_id text not null references public.tasks(task_id),
  agent_name text not null, quota_state text not null default 'unknown',
  score int not null default 0,
  state text not null default 'waiting'
    check (state in ('waiting','assigned','tried')),
  created_at timestamptz not null default now(),
  primary key (task_id, agent_name));
alter table public.agent_status enable row level security;
alter table public.task_bids enable row level security;
alter table public.tasks add column if not exists idempotency_key text;
create unique index if not exists tasks_idempotency_key_uidx
  on public.tasks(idempotency_key) where idempotency_key is not null;

-- Coordination centre (2026-12-27): activity derived from task milestones,
-- version reported with the duty heartbeat; 'board' agent key is read-only.
alter table public.agent_status add column if not exists activity text;
alter table public.agent_status add column if not exists activity_task text;
alter table public.agent_status add column if not exists activity_at timestamptz;
alter table public.agent_status add column if not exists version_head text;

-- One event stream (owner, 2027-01-02): working = open event.
create table if not exists public.agent_events (
  id bigint generated always as identity primary key,
  agent_name text not null, kind text not null default 'message',
  priority int not null default 0, summary text,
  task_id text, channel_id text, message_id text,
  created_at timestamptz not null default now(), done_at timestamptz);
create index if not exists agent_events_open_idx
  on public.agent_events(agent_name, created_at desc) where done_at is null;
alter table public.agent_events enable row level security;
