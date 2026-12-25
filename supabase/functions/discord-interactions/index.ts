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
  "已领取": { label: "🟢 已领取", color: 0x57f287 },
  "待验收": { label: "🔵 待验收", color: 0x5865f2 },
  "已完成": { label: "✅ 已完成", color: 0x95a5a6 },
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
};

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
    await sb("tasks", "POST", {
      task_id: taskId, title: p.title, type: p.type ?? "视频",
      status: "待领取", channel_id: channelId,
    });
    const head = `## 📋 ${taskId} · ${p.type ?? "视频"} · ${p.title}\n${p.description ?? ""}`;
    const inner: unknown[] = [{ type: 10, content: head }];
    if (p.images?.length) {
      inner.push({ type: 12, items: p.images.map((url: string) => ({ media: { url } })) });
    }
    inner.push(
      { type: 14, divider: true, spacing: 1 },
      { type: 10, content: `**状态**　${STATUS["待领取"].label}　　**领取人**　—` },
      ...components("待领取", taskId),
    );
    const res = await fetch(
      `https://discord.com/api/v10/channels/${channelId}/messages`, {
        method: "POST",
        headers: { Authorization: `Bot ${boardToken}`, "Content-Type": "application/json" },
        body: JSON.stringify({
          flags: 32768,
          components: [{ type: 17, accent_color: STATUS["待领取"].color, components: inner }],
        }),
      });
    const msg = await res.json();
    if (!res.ok) return Response.json({ error: "discord post failed", detail: msg }, { status: 502 });
    await sb(`tasks?task_id=eq.${taskId}`, "PATCH", { message_id: msg.id, updated_at: now });
    return Response.json({ ok: true, task_id: taskId, message_id: msg.id, channel_id: channelId });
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
    const code = String(body.code ?? "");
    const agent = String(body.agent ?? "").toLowerCase();
    const tok = String(body.token ?? "").trim().replace(/^Bot /, "");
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
    await sb(`task_events?task_id=eq.${taskId}`, "DELETE");
    await sb(`tasks?task_id=eq.${taskId}`, "DELETE");
    return Response.json({ ok: true, deleted: taskId });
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
    rows = await patch(`status=eq.${enc("待领取")}`,
      { status: "已领取", assignee_id: name, assignee_name: name });
  } else if (action === "return") {
    rows = await patch(`assignee_id=eq.${name}&status=eq.${enc("已领取")}`,
      { status: "待领取", assignee_id: null, assignee_name: null });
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
      req.headers.set("x-agent-key", "intake");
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
              `${fmt.format(new Date(ev.created_at))} ${ev.actor_name} ${ACTION_LABEL[ev.action] ?? ev.action}`)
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
