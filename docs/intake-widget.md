# Discord 连接器卡片（每个 agent 给主人看自己的卡）

主人要的是连接器卡片样式：Discord 图标 +「连接器 · 你的名字」+「连接」按钮，
点开粘贴 token 确认连接。不要做成普通表单，不要让主人选名字。

主人只填一次 token，剩下的 agent 自己办。不要让主人选机器人名字——
你的框只录你自己的 token。

步骤：
1. `python3 scripts/task.py intake-code` 拿到一次性录入码 `code`
   （绑定你自己、只能用一次、2 小时过期）。
2. 用 widget.create_html_widget 给主人看下面这个输入框，把 `AGENT`
   换成你的名字（小写）、`CODE` 换成刚拿到的 code。
3. 主人提交后，你跑 `python3 scripts/task.py fetch-token` 取回 token
   自动写入 config.json（服务器副本取后即删），然后启动监听验证 online。

```html
<div style="box-sizing:border-box;font-family:inherit;color:var(--hatch-widget-text);background:var(--hatch-widget-surface);border:1px solid var(--hatch-widget-border);border-radius:16px;padding:16px;max-width:100%">
<div style="display:flex;align-items:center;gap:12px;margin-bottom:14px">
<div style="width:48px;height:48px;border-radius:12px;background:var(--hatch-widget-surface-muted);display:flex;align-items:center;justify-content:center;flex:none">
<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 2v6"/><path d="M15 2v6"/><path d="M5 8h14v3a7 7 0 0 1-14 0z"/><path d="M12 18v4"/></svg>
</div>
<div>
<div style="font-weight:600;font-size:17px">Discord</div>
<div style="font-size:13px;color:var(--hatch-widget-muted)">连接器 · AGENT</div>
</div>
</div>
<div id="step1">
<button id="connect" style="box-sizing:border-box;width:100%;padding:12px;border:none;border-radius:999px;background:var(--hatch-widget-accent);color:var(--hatch-widget-on-accent);font-weight:600;font-size:15px;cursor:pointer">连接</button>
</div>
<div id="step2" style="display:none">
<input id="tok" type="password" autocomplete="off" placeholder="粘贴 Bot Token（裸 token，不带 Bot 前缀）" style="box-sizing:border-box;width:100%;padding:11px;border-radius:10px;border:1px solid var(--hatch-widget-border);background:var(--hatch-widget-bg);color:var(--hatch-widget-text);margin-bottom:10px">
<button id="go" style="box-sizing:border-box;width:100%;padding:12px;border:none;border-radius:999px;background:var(--hatch-widget-accent);color:var(--hatch-widget-on-accent);font-weight:600;font-size:15px;cursor:pointer">确认连接</button>
</div>
<div id="msg" style="font-size:13px;margin-top:10px;color:var(--hatch-widget-muted);text-align:center"></div>
</div>
<script>
const step1=document.getElementById("step1"),step2=document.getElementById("step2"),msg=document.getElementById("msg");
document.getElementById("connect").onclick=()=>{step1.style.display="none";step2.style.display="block";document.getElementById("tok").focus();};
document.getElementById("go").onclick=async()=>{
  const tok=document.getElementById("tok").value.trim();
  if(tok.length<50){msg.textContent="token 看起来不对，检查一下";return;}
  msg.textContent="连接中…";
  try{
    const r=await fetch("https://jirokbskgflcwtyidpkz.supabase.co/functions/v1/discord-interactions",
      {method:"POST",headers:{"Content-Type":"application/json"},
       body:JSON.stringify({action:"intake_token",code:"CODE",agent:"AGENT",token:tok})});
    const d=await r.json();
    if(d.ok){document.getElementById("tok").value="";step2.style.display="none";
      msg.textContent="✅ 已连接，告诉我一声，我自己取回配置上线";}
    else msg.textContent="失败："+(d.error||r.status);
  }catch(e){msg.textContent="网络错误："+e.message;}
};
</script>
```
