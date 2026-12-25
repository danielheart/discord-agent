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
