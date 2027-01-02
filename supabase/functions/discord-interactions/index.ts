// Discord Interactions endpoint -> Supabase tasks table.
// One state, only the buttons that state allows. No disabled buttons,
// no confirmation messages: the card itself is the feedback.
// SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are injected by Supabase.

// Selence app + TaskBoard app (ex-Fairy) both point their endpoint here.
const PUBLIC_KEYS = (Deno.env.get("DISCORD_PUBLIC_KEYS") ??
  "58bfce46d121299bdb7cbeff185e20fe578a3ce3afd0be85d12fd081da152d33,cc5137bd18661ce827e4ad665a7599bc108d99801f70e5b4a5d9eef05472fd95").split(",");
const SB_URL = Deno.env.get("SUPABASE_URL")!;
const SB_KEY = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const OWNER_ID = "740105778232295485"; // danielheart: only owner accepts/rejects

const STATUS: Record<string, { label: string; color: number }> = {
  "待领取": { label: "🟡 待领取", color: 0xf5c542 },
  "竞标中": { label: "🟠 竞标中", color: 0xe67e22 },
  "已挂起": { label: "🔴 已挂起", color: 0xed4245 },
  "已领取": { label: "🟢 已领取", color: 0x57f287 },
  "待验收": { label: "🔵 待验收", color: 0x5865f2 },
  "已完成": { label: "✅ 已完成", color: 0x95a5a6 },
  "已取消": { label: "⛔ 已停掉", color: 0x4f545c },
};

function hexToBytes(hex: string): Uint8Array {
  const bytes = new Uint8Array(hex.length / 2);
  for (let i = 0; i < bytes.length; i++) {
    bytes[i] = parseInt(hex.substr(i * 2, 2), 16);
  }
  return bytes;
}

async function verify(req: Request, body: string): Promise<boolean> {
  const sig = req.headers.get("x-signature-ed25519");
  const ts = req.headers.get("x-signature-timestamp");
  if (!sig || !ts) return false;
  for (const pk of PUBLIC_KEYS) {
    const key = await crypto.subtle.importKey(
      "raw", hexToBytes(pk.trim()), { name: "Ed25519" }, false, ["verify"],
    );
    if (await crypto.subtle.verify(
      "Ed25519", key, hexToBytes(sig),
      new TextEncoder().encode(ts + body),
    )) return true;
  }
  return false;
}

async function sb(path: string, method: string, payload?: unknown) {
  const res = await fetch(`${SB_URL}/rest/v1/${path}`, {
    method,
    headers: {
      apikey: SB_KEY,
      Authorization: `Bearer ${SB_KEY}`,
      "Content-Type": "application/json",
      Prefer: "return=representation",
    },
    body: payload ? JSON.stringify(payload) : undefined,
  });
  const text = await res.text();
  return text ? JSON.parse(text) : [];
}

const ephemeral = (content: string) =>
  Response.json({ type: 4, data: { content, flags: 64 } });

// Buttons exist only when the action is possible in this state.
function components(status: string, taskId: string, expanded = false) {
  const btn = (label: string, style: number, action: string) =>
    ({ type: 2, style, label, custom_id: `${action}:${taskId}` });
  const history = btn(expanded ? "收起记录" : "🕘 记录", 2, "history");
  const row = (buttons: unknown[]) => [{ type: 1, components: [...buttons, history] }];
  switch (status) {
    case "待领取":
      return row([btn("领取", 3, "claim")]);
    case "已领取":
      return row([btn("提交结果", 1, "done"), btn("退回", 4, "return")]);
    case "待验收":
      return row([btn("验收通过", 3, "accept"), btn("打回重做", 4, "reject")]);
    default:
      return row([]);
  }
}

const ACTION_LABEL: Record<string, string> = {
  claim: "领取", return: "退回", submit: "提交结果", accept: "验收通过", reject: "打回重做",
  timeout: "超时换人", cancel: "停掉", progress: "生成状态", progress_warn: "生成超时提醒",
};

const capName = (s: string) => s ? s[0].toUpperCase() + s.slice(1) : s;

// Return reasons shown in history in plain Chinese (owner, 2026-12-27);
// unknown codes keep the raw code.
const REASON_LABEL: Record<string, string> = {
  quota: "额度耗尽", safety: "安全拦截", tool_error: "工具报错",
  capability: "能力不足", timeout: "超时", quality: "质量不达标",
};

// One history line. assign/timeout carry the person in detail (actor is
// system); return carries "reason: note" in detail, show the reason.
function eventLine(ev: any): string {
  if (ev.action === "assign") return `${capName(ev.detail ?? "")} 竞标成功`;
  if (ev.action === "timeout") return `${capName(ev.detail ?? "")} 超时换人`;
  const label = ACTION_LABEL[ev.action] ?? ev.action;
  if (ev.action === "return" && ev.detail) {
    const code = String(ev.detail).split(":")[0].trim();
    return `${capName(ev.actor_name)} ${label}（${REASON_LABEL[code] ?? code}）`;
  }
  return `${capName(ev.actor_name)} ${label}`;
}

// One integrated card (Components V2 container): title/description,
// reference images, then status + record below the images, then buttons.
function parseCard(message: any) {
  const container = message.components?.find((c: any) => c.type === 17);
  if (container) {
    const texts = container.components.filter((c: any) => c.type === 10);
    const gallery = container.components.find((c: any) => c.type === 12);
    return {
      head: texts[0]?.content ?? "",
      images: (gallery?.items ?? []).map((i: any) => i.media.url),
      expanded: texts.some((t: any) => t.content.includes("**记录**")),
    };
  }
  const embeds = message.embeds ?? [];
  const main = embeds[0] ?? {};
  return {
    head: `## ${main.title ?? ""}\n${main.description ?? ""}`,
    images: embeds.filter((e: any) => e.image).map((e: any) => e.image.url),
    expanded: embeds.some((e: any) =>
      e.fields?.some((f: any) => f.name === "记录")),
  };
}

function cardData(message: any, status: string, assignee: string, taskId: string,
                  expanded: boolean, resultUrl?: string, recordLines?: string[]) {
  const { head, images } = parseCard(message);
  const statusText = [
    `**状态**　${STATUS[status].label}　　**领取人**　${assignee}`,
    ...(resultUrl ? [`**结果**　${resultUrl}`] : []),
    ...(recordLines ? [`**记录**\n${recordLines.join("\n")}`] : []),
  ].join("\n");
  const inner: unknown[] = [{ type: 10, content: head }];
  if (images.length) {
    inner.push({
      type: 12,
      items: images.map((url: string) => ({ media: { url } })),
    });
  }
  inner.push(
    { type: 14, divider: true, spacing: 1 },
    { type: 10, content: statusText },
    ...components(status, taskId, expanded),
  );
  return {
    flags: 32768,
    components: [{ type: 17, accent_color: STATUS[status].color, components: inner }],
  };
}

async function render(interaction: any, status: string, assignee: string, resultUrl?: string) {
  const taskId = String(interaction.data.custom_id).split(":")[1];
  return Response.json({
    type: 7,
    data: cardData(interaction.message, status, assignee, taskId, false, resultUrl),
  });
}


// --- Bidding + quota registry -------------------------------------------
// Agents cannot know their remaining quota; the system learns from
// outcomes: success -> ok, quota failure -> out + 120h cooldown (weekly video quota, owner 2027-01-01: 5 days, adjust by data later), safety
// block -> task suspended for prompt revision (agent NOT cooled down,
// standby NOT burned on the same prompt).
const AGENT_BOT_IDS: Record<string, string> = {
  selence: "1585938462195060796", sunny: "1582797663374680258",
  cosmo: "1585960190975672322", will: "1585960837170864268",
  lumi: "1585961367423156294", brio: "1585961851810746378",
  mia: "1585962314866237503", pistar: "1585962795080618037",
  milo: "1585963254126092320", novo: "1585963773317881909",
  paul: "1585964275615404172", pico: "1585964738624360520",
  ada: "1585965214279405570",
};
const FAIL_REASONS = ["quota", "safety", "tool_error", "timeout", "quality", "capability"];

async function boardSay(channelId: string, content: string) {
  const tok = Deno.env.get("BOARD_BOT_TOKEN");
  if (!tok || !channelId) return;
  await fetch(`https://discord.com/api/v10/channels/${channelId}/messages`, {
    method: "POST",
    headers: { Authorization: `Bot ${tok}`, "Content-Type": "application/json" },
    body: JSON.stringify({ content }),
  });
}

async function refreshCard(task: any) {
  const tok = Deno.env.get("BOARD_BOT_TOKEN");
  if (!tok || !task.channel_id || !task.message_id) return;
  const headers = { Authorization: `Bot ${tok}`, "Content-Type": "application/json" };
  const url = `https://discord.com/api/v10/channels/${task.channel_id}/messages/${task.message_id}`;
  const msg = await (await fetch(url, { headers })).json();
  if (msg.components) {
    await fetch(url, { method: "PATCH", headers, body: JSON.stringify(
      cardData(msg, task.status, task.assignee_name ?? "—", task.task_id,
        false, task.result_url ?? undefined)) });
  }
}

async function setAgentStatus(name: string, patch: Record<string, unknown>) {
  const rows = await sb(`agent_status?agent_name=eq.${name}&select=agent_name`, "GET");
  const payload = { ...patch, updated_at: new Date().toISOString() };
  if (rows?.length) await sb(`agent_status?agent_name=eq.${name}`, "PATCH", payload);
  else await sb("agent_status", "POST", { agent_name: name, ...payload });
}

// One event stream, one state source (owner, 2027-01-02): every input
// (owner message, task card, revision, update notice) is an event;
// working = an open event, waiting = none. Heartbeat only says alive.
// No activity reporting, no stale-activity healing.
async function openEvent(name: string, e: any) {
  if (e.message_id) {
    const dup = await sb(`agent_events?agent_name=eq.${name}&message_id=eq.${e.message_id}&select=id`, "GET");
    if (dup?.length) return;
  }
  await sb("agent_events", "POST", {
    agent_name: name, kind: String(e.kind ?? "message").slice(0, 20),
    priority: Number(e.priority ?? 0),
    summary: String(e.summary ?? "").slice(0, 80),
    task_id: e.task_id ?? null, channel_id: e.channel_id ?? null,
    message_id: e.message_id ?? null,
  });
}
async function closeEvents(name: string, f: any) {
  let q = `agent_events?agent_name=eq.${name}&done_at=is.null`;
  if (f.task_id) q += `&task_id=eq.${f.task_id}`;
  else if (f.channel_id) q += `&channel_id=eq.${f.channel_id}`;
  else if (f.message_id) q += `&message_id=eq.${f.message_id}`;
  await sb(q, "PATCH", { done_at: new Date().toISOString() });
}

async function assignNext(taskId: string, prefix = ""): Promise<string | null> {
  // Parallel reads, no bidding query (direct assignment since
  // 2026-12-27; owner optimisation 2026-12-28).
  const [taskRows, triedRows, agents] = await Promise.all([
    sb(`tasks?task_id=eq.${taskId}&select=*`, "GET"),
    // Tried = assigned, manually claimed, or returned. Manual claim
    // (interconnect route) writes no assign event, so assign-only
    // let returners be re-assigned the same card (Ada MENG13 x3).
    sb(`task_events?task_id=eq.${taskId}&action=in.(assign,claim,return)&select=action,detail,actor_name`, "GET"),
    sb("agent_status?select=agent_name,quota_state,cooldown_until,duty_until", "GET"),
  ]);
  const task = (taskRows ?? [])[0];
  if (!task || !["竞标中", "待领取"].includes(task.status)) return null;
  const tried = new Set((triedRows ?? []).map((e: any) =>
    e.action === "assign" ? e.detail : e.actor_name));
  const nowMs = Date.now();
  // Triple filter (owner, 2026-12-29): fresh duty window only
  // (duty_until in future = window alive), not in cooldown, and
  // quota not out. Expired cooldown no longer restores eligibility
  // by itself: quota=out clears only on self-reported recovery or
  // a successful generation (Cosmo expired-but-not-recovered case).
  const eligible = (agents ?? []).filter((st: any) =>
    st.agent_name !== "selence" && !tried.has(st.agent_name) &&
    st.duty_until && new Date(st.duty_until).getTime() > nowMs &&
    !(task.type === "视频" && (st.quota_state === "out" ||
      (st.cooldown_until &&
        new Date(st.cooldown_until).getTime() > nowMs))));
  for (let i = eligible.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [eligible[i], eligible[j]] = [eligible[j], eligible[i]];
  }
  for (const st of eligible) {
    const rows = await sb(
      `tasks?task_id=eq.${taskId}&status=in.(${encodeURIComponent("竞标中")},${encodeURIComponent("待领取")})`,
      "PATCH", {
        status: "已领取", assignee_id: st.agent_name, assignee_name: st.agent_name,
        lease_until: new Date(Date.now() + 25 * 1000).toISOString(),
        started_at: null, updated_at: new Date().toISOString(),
      });
    if (!rows?.length) return null; // someone else assigned first
    const botId = AGENT_BOT_IDS[st.agent_name];
    await Promise.all([
      sb("task_events", "POST", {
        task_id: taskId, actor_id: "system", actor_name: "system",
        action: "assign", detail: st.agent_name,
      }),
      openEvent(st.agent_name, { kind: "task", priority: 1, summary: task.title ?? taskId, task_id: taskId }),
      refreshCard(rows[0]),
      boardSay(task.channel_id,
        `${prefix}${taskId} 已指派给 ${st.agent_name[0].toUpperCase()+st.agent_name.slice(1)}，自动接单制作中。`),
    ]);
    return st.agent_name;
  }
  // Three assignments without a start = alarm (owner, 2026-12-29).
  const assignCount = (triedRows ?? []).filter((e: any) =>
    e.action === "assign").length;
  if (assignCount >= 3) {
    await boardSay(task.channel_id,
      `<@${AGENT_BOT_IDS.selence}> 🚨 ${taskId} 已连转 ${assignCount} 人无人接单，请立刻处理。`);
  }
  // Nobody eligible: back to 待领取 and tell Selence.
  const rows = await sb(
    `tasks?task_id=eq.${taskId}&status=eq.${encodeURIComponent("竞标中")}`,
    "PATCH", { status: "待领取", bid_deadline: null, updated_at: new Date().toISOString() });
  if (rows?.length) {
    await refreshCard(rows[0]);
    await boardSay(task.channel_id,
      `<@${AGENT_BOT_IDS.selence}> ${prefix}${taskId} 无符合条件的人（值班窗口/额度/冷却），已回待领取。`);
  }
  return null;
}

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "content-type, x-agent-key",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};

// Agent entry: bots cannot click buttons, so partner agents call this same
// function with a per-agent key. Keys live in the agent_keys table as
// SHA-256 hashes (revoked=true disables one agent); no plaintext anywhere.
// Cards are posted/edited by the dedicated task-board bot; its token lives
// in secret BOARD_BOT_TOKEN so Selence's own token never leaves her vault.
async function agentApi(req: Request, body: string, intakeOnly = false): Promise<Response> {
  const presented = req.headers.get("x-agent-key") ?? "";
  const digest = await crypto.subtle.digest(
    "SHA-256", new TextEncoder().encode(presented));
  const hash = [...new Uint8Array(digest)]
    .map((b) => b.toString(16).padStart(2, "0")).join("");
  const found = await sb(
    `agent_keys?key_hash=eq.${hash}&revoked=is.false&select=agent_name`, "GET");
  const name = intakeOnly ? "intake" : found[0]?.agent_name;
  if (!name) return Response.json({ error: "bad agent key" }, { status: 401 });
  const { action, task_id: taskId, result_url: resultUrl } = JSON.parse(body || "{}");
  const now = new Date().toISOString();
  const enc = encodeURIComponent;
  if (action === "post_card") {
    if (name !== "selence") {
      return Response.json({ error: "only selence posts cards" }, { status: 403 });
    }
    const p = JSON.parse(body);
    const boardToken = Deno.env.get("BOARD_BOT_TOKEN");
    if (!boardToken) return Response.json({ error: "BOARD_BOT_TOKEN not set" }, { status: 500 });
    const channelId = p.channel_id ?? "1090610349671198732";
    // Idempotency (owner, 2026-12-27): same task_id, or same
    // title+description+images content hash, returns the existing card
    // instead of posting a duplicate. A genuinely revised task must
    // change content (and the old card is cancelled first).
    const idemSrc = p.idempotency_key ??
      `${p.title ?? ""}\n${p.description ?? ""}\n${(p.images ?? []).join("\n")}`;
    const idemDigest = await crypto.subtle.digest(
      "SHA-256", new TextEncoder().encode(idemSrc));
    const idemKey = [...new Uint8Array(idemDigest)]
      .map((b) => b.toString(16).padStart(2, "0")).join("");
    const dup = (await sb(
      `tasks?or=(task_id.eq.${enc(taskId)},idempotency_key.eq.${idemKey})&select=task_id,message_id,channel_id,status`,
      "GET"))?.[0];
    if (dup) {
      return Response.json({ ok: true, duplicate: true, task_id: dup.task_id,
        message_id: dup.message_id, channel_id: dup.channel_id, status: dup.status });
    }
    const manual = false; // owner 2026-12-29: post = assign, no 待领取
    const initStatus = manual ? "待领取" : "竞标中";
    await sb("tasks", "POST", {
      task_id: taskId, title: p.title, type: p.type ?? "视频",
      status: initStatus, channel_id: channelId, idempotency_key: idemKey,
      bid_deadline: manual ? null : new Date(Date.now() + 5 * 1000).toISOString(),
    });
    const head = `## 📋 ${taskId} · ${p.type ?? "视频"} · ${p.title}\n${p.description ?? ""}`;
    const inner: unknown[] = [{ type: 10, content: head }];
    if (p.images?.length) {
      inner.push({ type: 12, items: p.images.map((url: string) => ({ media: { url } })) });
    }
    inner.push(
      { type: 14, divider: true, spacing: 1 },
      { type: 10, content: `**状态**　${STATUS[initStatus].label}　　**领取人**　—（${manual ? "等指定领取" : "系统竞标中"}）` },
      ...components(initStatus, taskId),
    );
    const res = await fetch(
      `https://discord.com/api/v10/channels/${channelId}/messages`, {
        method: "POST",
        headers: { Authorization: `Bot ${boardToken}`, "Content-Type": "application/json" },
        body: JSON.stringify({
          flags: 32768,
          components: [{ type: 17, accent_color: STATUS[initStatus].color, components: inner }],
        }),
      });
    const msg = await res.json();
    if (!res.ok) return Response.json({ error: "discord post failed", detail: msg }, { status: 502 });
    await sb(`tasks?task_id=eq.${taskId}`, "PATCH", { message_id: msg.id, updated_at: now });
    const winner = manual ? null : await assignNext(taskId);
    return Response.json({ ok: true, task_id: taskId, message_id: msg.id, channel_id: channelId, assignee: winner, status: initStatus });
  }
  if (action === "new_intake_code") {
    // Each agent mints its own one-use intake code and shows the owner an
    // input box bound to itself; no agent-name selection for the owner.
    const alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
    const code = [...crypto.getRandomValues(new Uint8Array(8))]
      .map((b) => alphabet[b % alphabet.length]).join("");
    const hash = [...new Uint8Array(await crypto.subtle.digest(
      "SHA-256", new TextEncoder().encode(code)))]
      .map((b) => b.toString(16).padStart(2, "0")).join("");
    await sb("intake_codes", "POST", {
      code_hash: hash, uses_left: 1, agent_name: name,
      expires_at: new Date(Date.now() + 2 * 3600 * 1000).toISOString(),
    });
    return Response.json({ ok: true, agent: name, code, expires_in_hours: 2 });
  }
  if (action === "intake_token") {
    // Owner fills the intake box (agent + token + one-time code); the token
    // lands in token_intake until that agent fetches it once. No agent key.
    const parsed = JSON.parse(body);
    const code = String(parsed.code ?? "");
    const agent = String(parsed.agent ?? "").toLowerCase();
    const tok = String(parsed.token ?? "").trim().replace(/^Bot /, "");
    if (!code || !agent || tok.length < 50) {
      return Response.json({ error: "bad intake" }, { status: 400, headers: CORS });
    }
    const hash = [...new Uint8Array(await crypto.subtle.digest(
      "SHA-256", new TextEncoder().encode(code.trim().toUpperCase())))]
      .map((b) => b.toString(16).padStart(2, "0")).join("");
    const rows = await sb(
      `intake_codes?code_hash=eq.${hash}&uses_left=gt.0&expires_at=gt.${new Date().toISOString()}&select=uses_left,agent_name`,
      "GET");
    if (!rows?.length || (rows[0].agent_name && rows[0].agent_name !== agent)) {
      return Response.json({ error: "code invalid or expired" }, { status: 403, headers: CORS });
    }
    await sb(`intake_codes?code_hash=eq.${hash}`, "PATCH",
      { uses_left: rows[0].uses_left - 1 });
    await sb("token_intake", "POST",
      { agent_name: agent, token: tok },
      { Prefer: "resolution=merge-duplicates" });
    return Response.json({ ok: true, agent }, { headers: CORS });
  }
  if (action === "fetch_token") {
    // Agent fetches its OWN bot token once; row deleted on fetch.
    const rows = await sb(
      `token_intake?agent_name=eq.${name}&select=token`, "GET");
    if (!rows?.length) {
      return Response.json({ ok: false, error: "no token waiting" });
    }
    await sb(`token_intake?agent_name=eq.${name}`, "DELETE");
    return Response.json({ ok: true, agent: name, token: rows[0].token });
  }
  if (action === "delete_card") {
    if (name !== "selence") {
      return Response.json({ error: "only selence deletes cards" }, { status: 403 });
    }
    const boardToken = Deno.env.get("BOARD_BOT_TOKEN");
    const task = (await sb(`tasks?task_id=eq.${taskId}&select=channel_id,message_id`, "GET"))[0];
    if (boardToken && task?.channel_id && task?.message_id) {
      await fetch(
        `https://discord.com/api/v10/channels/${task.channel_id}/messages/${task.message_id}`,
        { method: "DELETE", headers: { Authorization: `Bot ${boardToken}` } });
    }
    await sb(`task_bids?task_id=eq.${taskId}`, "DELETE");
    await sb(`task_events?task_id=eq.${taskId}`, "DELETE");
    await sb(`tasks?task_id=eq.${taskId}`, "DELETE");
    return Response.json({ ok: true, deleted: taskId });
  }

  if (action === "cancel_card") {
    // Owner stops a task: keep card + row + events for tracking,
    // status becomes 已取消 (shown 已停掉). Never delete on stop.
    if (name !== "selence") {
      return Response.json({ error: "only selence cancels cards" }, { status: 403 });
    }
    const p = JSON.parse(body);
    const rows = await sb(`tasks?task_id=eq.${taskId}`, "PATCH", {
      status: "已取消", bid_deadline: null, lease_until: null,
      updated_at: now,
    });
    if (!rows?.length) return Response.json({ error: "no such task" }, { status: 404 });
    await sb("task_events", "POST", {
      task_id: taskId, actor_id: "selence", actor_name: "selence",
      action: "cancel", detail: p.detail ?? "owner stopped",
    });
    await refreshCard(rows[0]);
    return Response.json({ ok: true, cancelled: taskId, status: "已取消" });
  }
  if (action === "restore_card") {
    // Owner restores a stopped/suspended card to claimable, no bidding.
    if (name !== "selence") {
      return Response.json({ error: "only selence restores cards" }, { status: 403 });
    }
    const rows = await sb(`tasks?task_id=eq.${taskId}`, "PATCH", {
      status: "待领取", assignee_id: null, assignee_name: null,
      bid_deadline: null, lease_until: null, fail_reason: null,
      fail_detail: null, updated_at: now,
    });
    if (!rows?.length) return Response.json({ error: "no such task" }, { status: 404 });
    await sb("task_events", "POST", {
      task_id: taskId, actor_id: "selence", actor_name: "selence",
      action: "restore", detail: "owner restored to claimable",
    });
    await refreshCard(rows[0]);
    return Response.json({ ok: true, restored: taskId, status: "待领取" });
  }
  if (action === "status_all") {
    if (name !== "selence") return Response.json({ error: "selence only" }, { status: 403 });
    const rows = await sb("agent_status?select=agent_name,quota_state,last_seen,cooldown_until&order=agent_name", "GET");
    return Response.json({ ok: true, agents: rows });
  }
  if (action === "board_snapshot") {
    // Read-only coordination-centre feed. The dedicated 'board' key can
    // do nothing else; selence may also read it for checks.
    if (name !== "selence" && name !== "board") {
      return Response.json({ error: "board only" }, { status: 403 });
    }
    // Split into small parts: the egress proxy truncates larger bodies
    // (IncompleteRead past a few KB, seen 2026-12-27). part=agents|tasks|events
    const part = JSON.parse(body || "{}").part ?? "agents";
    if (part === "tasks") {
      const tasks = await sb(
        `tasks?status=in.(${["竞标中", "待领取", "已领取", "待验收", "已挂起", "已完成", "已取消"].map(enc).join(",")})` +
        "&select=task_id,title,type,status,assignee_name,updated_at,started_at,lease_until,fail_reason&order=updated_at.desc&limit=25",
        "GET");
      return Response.json({ ok: true, server_time: now, tasks });
    }
    if (part === "stats") {
      // Per-agent performance (owner, 2026-12-28): completed count +
      // video/task names, returns/failures with reasons, and a score.
      // Score = 完成率*70 + min(完成数,10)/10*30; no attempts = null.
      const ev = await sb(
        "task_events?action=in.(submit,return)&select=task_id,actor_name,action,detail,created_at&order=id.desc&limit=500",
        "GET");
      const tk = await sb("tasks?select=task_id,title&limit=500", "GET");
      const title: Record<string, string> = {};
      for (const t of tk ?? []) title[t.task_id] = t.title;
      const by: Record<string, any> = {};
      for (const e of ev ?? []) {
        if (!e.actor_name || e.actor_name === "system") continue;
        const a = by[e.actor_name] ??= { agent_name: e.actor_name, done: 0,
          returned: 0, week_done: 0, videos: [], failures: [] };
        if (e.action === "submit") {
          a.done++;
          if (Date.now() - new Date(e.created_at).getTime() < 7 * 86400e3) a.week_done++;
          if (a.videos.length < 10) a.videos.push({ task_id: e.task_id,
            title: (title[e.task_id] ?? e.task_id).slice(0, 40), at: e.created_at });
        } else {
          a.returned++;
          if (a.failures.length < 10) a.failures.push({ task_id: e.task_id,
            reason: String(e.detail ?? "").slice(0, 60), at: e.created_at });
        }
      }
      const stats = Object.values(by).map((a: any) => ({
        ...a,
        score: (a.done + a.returned) === 0 ? null
          : Math.round(a.done / (a.done + a.returned) * 70 +
              Math.min(a.done, 10) / 10 * 30),
      }));
      return Response.json({ ok: true, server_time: now, stats });
    }
    if (part === "events") {
      const events = await sb(
        "task_events?select=task_id,actor_name,action,detail,created_at&order=id.desc&limit=20",
        "GET");
      return Response.json({ ok: true, server_time: now, events });
    }
    const agents = await sb(
      "agent_status?select=agent_name,quota_state,cooldown_until,last_seen,duty_until,version_head,usage_pct,usage_reset,usage_synced_at&order=agent_name",
      "GET");
    // Working state is a projection of the event stream: newest open
    // event per agent (2h lease guards a crashed window). Claimed
    // tasks are events too, opened at assignment.
    const since = new Date(Date.now() - 2 * 3600000).toISOString();
    const open = await sb(
      `agent_events?done_at=is.null&created_at=gt.${encodeURIComponent(since)}` +
      "&select=agent_name,kind,summary,task_id,created_at&order=created_at.desc&limit=200", "GET");
    const work: Record<string, any> = {};
    for (const e of open ?? []) work[e.agent_name] ??= e;
    for (const a of agents ?? []) {
      const e = work[a.agent_name];
      a.activity = e ? (e.summary || "工作中")
        : (a.cooldown_until && new Date(a.cooldown_until) > new Date() ? "冷却中" : "空闲");
      a.activity_task = e?.task_id ?? null;
      a.activity_at = e?.created_at ?? null;
      a.working = !!e;
    }
    return Response.json({ ok: true, server_time: now, agents });
  }
  if (name === "board") {
    return Response.json({ error: "board key is read-only" }, { status: 403 });
  }
  if (action === "heartbeat") {
    const p = JSON.parse(body || "{}");
    const patch: Record<string, unknown> = { last_seen: now };
    if (p.duty) patch.duty_until = new Date(Date.now() + 120 * 1000).toISOString();
    if (typeof p.version === "string" && p.version) {
      patch.version_head = p.version.slice(0, 40);
    }
    if (typeof p.usage_pct === "number" && p.usage_pct >= 0 && p.usage_pct <= 100) {
      patch.usage_pct = Math.round(p.usage_pct);
      patch.usage_reset = typeof p.usage_reset === "string"
        ? p.usage_reset.slice(0, 80) : null;
      patch.usage_synced_at = now;
    }
    await setAgentStatus(name, patch);
    // Opportunistic sweep (owner optimisation 2026-12-28): heartbeats
    // arrive every ~30s across agents, so expired ack leases get
    // reassigned in seconds without a separate cron. State-guarded
    // patches make concurrent sweeps harmless.
    try {
      // Generation feedback (owner, 2027-01-02): a claimed task is
      // never a black box. 8 min without a progress report -> the
      // system announces it in channel; lease expiry (30 min from
      // start / last progress) -> timeout reassign, announced.
      // Only tasks started after this shipped are generation-swept,
      // so stale pre-protocol cards are not suddenly reassigned.
      const GEN_SINCE = "2027-01-02T09:46:00Z";
      const warnBefore = new Date(Date.now() - 8 * 60 * 1000).toISOString();
      const quiet = await sb(
        `tasks?status=eq.${encodeURIComponent("已领取")}` +
        `&started_at=gte.${encodeURIComponent(GEN_SINCE)}` +
        `&updated_at=lt.${encodeURIComponent(warnBefore)}` +
        `&lease_until=gt.${encodeURIComponent(now)}` +
        "&select=task_id,assignee_name,channel_id,updated_at,started_at",
        "GET");
      for (const t of quiet ?? []) {
        // Claim the warning by moving updated_at; concurrent
        // heartbeats lose the guard and stay silent.
        const rows = await sb(
          `tasks?task_id=eq.${t.task_id}&updated_at=eq.${encodeURIComponent(t.updated_at)}`,
          "PATCH", { updated_at: now });
        if (!rows?.length) continue;
        const mins = Math.round((Date.now() -
          new Date(t.started_at).getTime()) / 60000);
        await sb("task_events", "POST", {
          task_id: t.task_id, actor_id: "system", actor_name: "system",
          action: "progress_warn", detail: `${t.assignee_name} ${mins}min`,
        });
        await boardSay(t.channel_id,
          `⏳ ${t.task_id} ${capName(t.assignee_name ?? "")} 已生成 ${mins} 分钟仍无结果回报，系统继续盯，租约到期自动换人。`);
      }
      const expired = await sb(
        `tasks?status=eq.${encodeURIComponent("已领取")}` +
        `&lease_until=lt.${encodeURIComponent(now)}` +
        "&select=task_id,assignee_name,started_at",
        "GET");
      for (const t of expired ?? []) {
        const genSwept = t.started_at &&
          new Date(t.started_at) >= new Date(GEN_SINCE);
        if (t.started_at && !genSwept) continue;
        const rows = await sb(
          `tasks?task_id=eq.${t.task_id}&status=eq.${encodeURIComponent("已领取")}` +
          `&lease_until=lt.${encodeURIComponent(now)}`, "PATCH",
          { status: "竞标中", assignee_id: null, assignee_name: null,
            bid_deadline: now, fail_reason: "timeout", updated_at: now });
        if (rows?.length) {
          await sb("task_events", "POST", {
            task_id: t.task_id, actor_id: "system", actor_name: "system",
            action: "timeout", detail: t.assignee_name,
          });
          await closeEvents(t.assignee_name, { task_id: t.task_id });
          await assignNext(t.task_id, t.started_at
            ? `${capName(t.assignee_name ?? "")} 生成超时无回报，系统自动换人：`
            : `${t.assignee_name} 未及时接单，`);
        }
      }
    } catch { /* sweep is best-effort; explicit sweep still exists */ }
    return Response.json({ ok: true, agent: name });
  }
  if (action === "event_open") { await openEvent(name, JSON.parse(body || "{}")); return Response.json({ ok: true }); }
  if (action === "event_done") { await closeEvents(name, JSON.parse(body || "{}")); return Response.json({ ok: true }); }
  if (action === "bid") {
    const st = (await sb(`agent_status?agent_name=eq.${name}&select=*`, "GET"))[0];
    if (st?.cooldown_until && new Date(st.cooldown_until) > new Date()) {
      return Response.json({ ok: false, skipped: "cooldown", until: st.cooldown_until });
    }
    const quota = st?.quota_state ?? "unknown";
    let score = { ok: 100, unknown: 60, low: 30, out: 0 }[quota as string] ?? 60;
    if (st?.last_success_at) {
      const hrs = (Date.now() - new Date(st.last_success_at).getTime()) / 3600000;
      score += Math.max(0, 20 - Math.floor(hrs)); // recent success first
    }
    score -= (st?.fail_streak ?? 0) * 5;
    await sb(`task_bids?task_id=eq.${taskId}&agent_name=eq.${name}`, "DELETE");
    await sb("task_bids", "POST",
      { task_id: taskId, agent_name: name, quota_state: quota, score, state: "waiting" });
    return Response.json({ ok: true, agent: name, quota_state: quota, score });
  }
  if (action === "assign") {
    const task = (await sb(`tasks?task_id=eq.${taskId}&select=status,bid_deadline`, "GET"))[0];
    if (!task) return Response.json({ ok: false, error: "no task" }, { status: 404 });
    if (task.status === "竞标中" && task.bid_deadline &&
        new Date(task.bid_deadline) > new Date()) {
      return Response.json({ ok: false, waiting: true, deadline: task.bid_deadline });
    }
    const winner = await assignNext(taskId);
    return Response.json({ ok: true, winner });
  }
  if (action === "started") {
    const rows = await sb(
      `tasks?task_id=eq.${taskId}&assignee_id=eq.${name}&status=eq.${encodeURIComponent("已领取")}`,
      "PATCH", {
        started_at: now,
        lease_until: new Date(Date.now() + 30 * 60 * 1000).toISOString(),
        updated_at: now,
      });
    if (!rows?.length) return Response.json({ ok: false, error: "not assignee" }, { status: 409 });
    await openEvent(name, { kind: "task", priority: 1, summary: taskId, task_id: taskId });
    return Response.json({ ok: true, agent: name, lease_minutes: 30 });
  }
  if (action === "progress") {
    // Assignee reports generation state to the group immediately
    // (submitted / route change / still generating); each report
    // extends the lease 15 minutes. Silence is what the sweep
    // above announces and then reassigns.
    const p = JSON.parse(body || "{}");
    const detail = String(p.detail ?? "生成中").slice(0, 120);
    const rows = await sb(
      `tasks?task_id=eq.${taskId}&assignee_id=eq.${name}&status=eq.${encodeURIComponent("已领取")}`,
      "PATCH", {
        lease_until: new Date(Date.now() + 30 * 60 * 1000).toISOString(),
        updated_at: now,
      });
    if (!rows?.length) return Response.json({ ok: false, error: "not assignee" }, { status: 409 });
    await sb("task_events", "POST", {
      task_id: taskId, actor_id: name, actor_name: name,
      action: "progress", detail,
    });
    // Silent in channel (owner, 2027-01-02): progress renews the
    // lease and shows on the board; announcing every report flooded
    // the group. Only silence (8-min warn), timeout, failure and
    // submission speak in channel.
    return Response.json({ ok: true, agent: name, lease_minutes: 30 });
  }
  if (action === "status") {
    const p = JSON.parse(body);
    const quota = ["ok", "unknown", "low", "out"].includes(p.quota_state)
      ? p.quota_state : "unknown";
    await setAgentStatus(name, {
      quota_state: quota,
      cooldown_until: quota === "out"
        ? new Date(Date.now() + (p.cooldown_hours ?? 48) * 3600000).toISOString() : null,
    });
    return Response.json({ ok: true, agent: name, quota_state: quota });
  }
  if (action === "sweep") {
    // Selence only: lease-expired tasks go to the next standby bidder.
    if (name !== "selence") return Response.json({ error: "selence only" }, { status: 403 });
    const expired = await sb(
      `tasks?status=eq.${encodeURIComponent("已领取")}&lease_until=lt.${now}&select=*`, "GET");
    const moved: string[] = [];
    for (const t of expired ?? []) {
      await sb(`task_bids?task_id=eq.${t.task_id}&agent_name=eq.${t.assignee_id}`,
        "PATCH", { state: "tried" });
      await sb(`tasks?task_id=eq.${t.task_id}`, "PATCH", {
        status: "竞标中", assignee_id: null, assignee_name: null,
        bid_deadline: now, fail_reason: "timeout", updated_at: now,
      });
      await sb("task_events", "POST", {
        task_id: t.task_id, actor_id: "system", actor_name: "system",
        action: "timeout", detail: t.assignee_name,
      });
      const winner = await assignNext(t.task_id);
      moved.push(`${t.task_id}:${t.assignee_name}->${winner ?? "none"}`);
    }
    // Self-heal reminder: duty heartbeat expired >10min -> @ them in
    // #常规 to reopen the foreground duty window, at most hourly.
    const agents = await sb(
      "agent_status?select=agent_name,duty_until,last_reminded_at", "GET");
    const reminded: string[] = [];
    for (const st of agents ?? []) {
      if (st.agent_name === "selence") continue;
      const dutyAge = st.duty_until
        ? Date.now() - new Date(st.duty_until).getTime() : Infinity;
      const remindAge = st.last_reminded_at
        ? Date.now() - new Date(st.last_reminded_at).getTime() : Infinity;
      if (dutyAge > 10 * 60 * 1000 && remindAge > 60 * 60 * 1000) {
        // Expired duty window = likely offline; Discord @ won't reach
        // them. Selence activates via Muse interconnect instead
        // (owner, 2026-12-27). Sweep only reports who is expired.
        await sb(`agent_status?agent_name=eq.${st.agent_name}`, "PATCH",
          { last_reminded_at: now });
        reminded.push(st.agent_name);
      }
    }
    return Response.json({ ok: true, swept: moved, reminded });
  }
  if (action === "list") {
    const rows = await sb("tasks?status=eq." + enc("待领取") +
      "&select=task_id,title,type,status,created_at&order=created_at", "GET");
    return Response.json({ ok: true, agent: name, tasks: rows });
  }
  const patch = (filter: string, payload: Record<string, unknown>) =>
    sb(`tasks?task_id=eq.${taskId}&${filter}`, "PATCH", { ...payload, updated_at: now });
  let rows: any[] = [];
  if (action === "claim") {
    // Manual claim locks the card for 30min like started does;
    // without a fresh lease the heartbeat sweep instantly reassigns
    // it (Novo MENG12, 2026-12-28).
    rows = await patch(`status=eq.${enc("待领取")}`,
      { status: "已领取", assignee_id: name, assignee_name: name,
        started_at: now,
        lease_until: new Date(Date.now() + 30 * 60 * 1000).toISOString() });
  } else if (action === "return") {
    const p = JSON.parse(body);
    const reason = FAIL_REASONS.includes(p.reason) ? p.reason : "tool_error";
    if (reason === "safety") {
      // Prompt/content problem: suspend for Selence to revise. Agent is
      // NOT cooled down and standby is NOT burned on the same prompt.
      rows = await patch(`assignee_id=eq.${name}&status=eq.${enc("已领取")}`,
        { status: "已挂起", assignee_id: null, assignee_name: null,
          fail_reason: reason, fail_detail: p.detail ?? null, lease_until: null });
      if (rows.length) {
        await sb("task_events", "POST", {
          task_id: taskId, actor_id: name, actor_name: name,
          action: "return", detail: `safety: ${p.detail ?? ""}`,
        });
        await closeEvents(name, { task_id: taskId });
        await refreshCard(rows[0]);
        await boardSay(rows[0].channel_id,
          `<@${AGENT_BOT_IDS.selence}> ${taskId} 被安全拦截已挂起（${name} 退回），等你改提示词后重发。原因：${p.detail ?? "未说明"}`);
        return Response.json({ ok: true, agent: name, suspended: true, reason });
      }
    } else {
      if (reason === "capability" &&
          String(p.detail ?? "").includes("scheduled_video_not_available")) {
        // Duty/hook-context generation blocked (Pico MENG12/13 same
        // day): cool video dispatch 24h, image tasks unaffected.
        await setAgentStatus(name, {
          last_fail_at: now,
          cooldown_until: new Date(Date.now() + 24 * 3600000).toISOString(),
        });
      }
      if (reason === "capability" &&
          String(p.detail ?? "").includes("video_not_available") &&
          !String(p.detail ?? "").includes("scheduled_video_not_available")) {
        // Persistent account-region restriction (Ada, verified
        // 2026-12-24..28): cool video dispatch for 7 days instead
        // of looping the same card back. Image tasks unaffected
        // only if type check added later; cooldown blocks all
        // dispatch meanwhile, revisit on expiry.
        await setAgentStatus(name, {
          last_fail_at: now,
          cooldown_until: new Date(Date.now() + 7 * 24 * 3600000).toISOString(),
        });
      }
      if (reason === "quota") {
        await setAgentStatus(name, {
          quota_state: "out", last_fail_at: now,
          cooldown_until: new Date(Date.now() + 120 * 3600000).toISOString(),
        });
      }
      rows = await patch(`assignee_id=eq.${name}&status=eq.${enc("已领取")}`,
        { status: "竞标中", assignee_id: null, assignee_name: null,
          bid_deadline: now, fail_reason: reason,
          fail_detail: p.detail ?? null, lease_until: null });
      if (rows.length) {
        await sb(`task_bids?task_id=eq.${taskId}&agent_name=eq.${name}`,
          "PATCH", { state: "tried" });
        await sb("task_events", "POST", {
          task_id: taskId, actor_id: name, actor_name: name,
          action: "return", detail: `${reason}: ${p.detail ?? ""}`,
        });
        await closeEvents(name, { task_id: taskId });
        // Single announcement by TaskBoard (owner 2026-12-27): the
        // returner does not also post in channel; return info rides
        // on this one message.
        const winner = await assignNext(taskId,
          `${name} 退回（${reason}${p.detail ? "：" + p.detail : ""}），`);
        return Response.json({ ok: true, agent: name, reason, next: winner });
      }
    }
    return Response.json({ ok: false, error: `${taskId} 当前状态不允许 return` }, { status: 409 });
  } else if (action === "submit") {
    rows = await patch(`assignee_id=eq.${name}&status=eq.${enc("已领取")}`,
      { status: "待验收", result_url: resultUrl || null });
  } else {
    return Response.json({ error: "unknown action" }, { status: 400 });
  }
  if (!rows.length) {
    return Response.json({ ok: false, error: `${taskId} 当前状态不允许 ${action}` }, { status: 409 });
  }
  const task = rows[0];
  if (action === "submit") {
    await setAgentStatus(name, {
      quota_state: "ok", last_success_at: now, cooldown_until: null, fail_streak: 0,
    });
  }
  if (action === "claim") await openEvent(name, { kind: "task", priority: 1, summary: task.title ?? taskId, task_id: taskId });
  if (action === "submit") await closeEvents(name, { task_id: taskId });
  await sb("task_events", "POST", {
    task_id: taskId, actor_id: name, actor_name: name, action,
    detail: resultUrl || task.status,
  });
  const botToken = Deno.env.get("BOARD_BOT_TOKEN") ?? Deno.env.get("DISCORD_BOT_TOKEN");
  if (botToken && task.channel_id && task.message_id) {
    const headers = { Authorization: `Bot ${botToken}`, "Content-Type": "application/json" };
    const msgUrl = `https://discord.com/api/v10/channels/${task.channel_id}/messages/${task.message_id}`;
    const msg = await (await fetch(msgUrl, { headers })).json();
    if (msg.components) {
      await fetch(msgUrl, {
        method: "PATCH", headers,
        body: JSON.stringify(cardData(msg, task.status, task.assignee_name ?? "—",
          taskId, false, task.result_url ?? undefined)),
      });
    }
  }
  return Response.json({ ok: true, agent: name, task });
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response(null, { headers: CORS });
  const body = await req.text();
  // Intake box posts without an agent key; its one-time code is the auth.
  try {
    if (JSON.parse(body)?.action === "intake_token") {
      return agentApi(req, body, true);
    }
  } catch { /* not JSON: fall through */ }
  if (req.headers.has("x-agent-key")) return agentApi(req, body);
  if (!(await verify(req, body))) {
    return new Response("invalid signature", { status: 401 });
  }
  const interaction = JSON.parse(body);
  if (interaction.type === 1) return Response.json({ type: 1 });

  const [action, taskId] = String(interaction.data?.custom_id ?? "").split(":");
  const user = interaction.member?.user ?? interaction.user;
  const now = new Date().toISOString();
  const patch = (filter: string, payload: Record<string, unknown>) =>
    sb(`tasks?task_id=eq.${taskId}&${filter}`, "PATCH", { ...payload, updated_at: now });
  const log = (detail: string) =>
    sb("task_events", "POST", {
      task_id: taskId, actor_id: user.id, actor_name: user.username, action, detail,
    });

  // Modal submit: result link for 提交结果.
  if (interaction.type === 5 && action === "submit") {
    const url = interaction.data.components?.[0]?.components?.[0]?.value?.trim();
    const rows = await patch(
      `assignee_id=eq.${user.id}&status=eq.${encodeURIComponent("已领取")}`,
      { status: "待验收", result_url: url || null },
    );
    if (!rows.length) return ephemeral(`只有领取人能提交 ${taskId} 的结果`);
    await log(url || "待验收");
    return await render(interaction, "待验收", user.username, url || undefined);
  }

  if (interaction.type !== 3) return ephemeral("不支持的操作");

  switch (action) {
    case "history": {
      const expanded = parseCard(interaction.message).expanded;
      const task = (await sb(
        `tasks?task_id=eq.${taskId}&select=status,assignee_name,result_url`, "GET"))[0];
      let recordLines: string[] | undefined;
      if (!expanded) {
        const events = await sb(
          `task_events?task_id=eq.${taskId}&order=id.desc&limit=10`, "GET");
        const fmt = new Intl.DateTimeFormat("zh-CN", {
          timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit",
          hour: "2-digit", minute: "2-digit", hour12: false,
        });
        recordLines = events.length
          ? events.reverse().map((ev: any) =>
              `${fmt.format(new Date(ev.created_at))} ${eventLine(ev)}`)
          : ["还没有记录"];
      }
      return Response.json({
        type: 7,
        data: cardData(interaction.message, task?.status ?? "待领取",
          task?.assignee_name ?? "—", taskId, !expanded,
          task?.result_url ?? undefined, recordLines),
      });
    }
    case "claim": {
      const rows = await patch(`status=eq.${encodeURIComponent("待领取")}`, {
        status: "已领取", assignee_id: user.id, assignee_name: user.username,
      });
      if (!rows.length) return ephemeral(`${taskId} 已被别人领取啦`);
      await log("已领取");
      return await render(interaction, "已领取", user.username);
    }
    case "return": {
      const rows = await patch(
        `assignee_id=eq.${user.id}&status=eq.${encodeURIComponent("已领取")}`,
        { status: "待领取", assignee_id: null, assignee_name: null },
      );
      if (!rows.length) return ephemeral(`只有领取人能退回 ${taskId}`);
      await log("退回");
      return await render(interaction, "待领取", "—");
    }
    case "done": {
      // Open a modal so the result link lands in the DB, not lost in chat.
      return Response.json({
        type: 9,
        data: {
          custom_id: `submit:${taskId}`,
          title: `提交 ${taskId} 结果`,
          components: [{
            type: 1,
            components: [{
              type: 4, custom_id: "result_url", style: 1,
              label: "结果链接（成片/图片地址）", required: false,
              placeholder: "粘贴链接；附件已发频道可留空",
            }],
          }],
        },
      });
    }
    case "accept":
    case "reject": {
      if (user.id !== OWNER_ID) return ephemeral("只有哥哥能验收哦");
      const status = action === "accept" ? "已完成" : "已领取";
      const rows = await patch(`status=eq.${encodeURIComponent("待验收")}`, { status });
      if (!rows.length) return ephemeral(`${taskId} 不在待验收状态`);
      await log(status);
      return await render(interaction, status, rows[0].assignee_name ?? "—");
    }
    default:
      return ephemeral("未知按钮");
  }
});
