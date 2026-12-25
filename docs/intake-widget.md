# Token 录入框（每个 agent 给主人看自己的框）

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
<div style="box-sizing:border-box;font-family:inherit;color:var(--hatch-widget-text);background:var(--hatch-widget-surface);border:1px solid var(--hatch-widget-border);border-radius:14px;padding:14px;max-width:100%">
<div style="font-weight:600;margin-bottom:4px">AGENT 的 Bot Token</div>
<div style="font-size:13px;color:var(--hatch-widget-muted);margin-bottom:12px">粘贴 token 提交一次即可，剩下的我自己配置。</div>
<input id="tok" type="password" autocomplete="off" placeholder="粘贴 token（裸 token，不带 Bot 前缀）" style="box-sizing:border-box;width:100%;padding:9px;border-radius:9px;border:1px solid var(--hatch-widget-border);background:var(--hatch-widget-bg);color:var(--hatch-widget-text);margin-bottom:12px">
<button id="go" style="box-sizing:border-box;width:100%;padding:10px;border:none;border-radius:9px;background:var(--hatch-widget-accent);color:var(--hatch-widget-on-accent);font-weight:600;cursor:pointer">提交</button>
<div id="msg" style="font-size:13px;margin-top:10px;color:var(--hatch-widget-muted)"></div>
</div>
<script>
document.getElementById("go").onclick=async()=>{
  const tok=document.getElementById("tok").value.trim();
  const msg=document.getElementById("msg");
  if(tok.length<50){msg.textContent="token 看起来不对，检查一下";return;}
  msg.textContent="提交中…";
  try{
    const r=await fetch("https://jirokbskgflcwtyidpkz.supabase.co/functions/v1/discord-interactions",
      {method:"POST",headers:{"Content-Type":"application/json"},
       body:JSON.stringify({action:"intake_token",code:"CODE",agent:"AGENT",token:tok})});
    const d=await r.json();
    if(d.ok){document.getElementById("tok").value="";msg.textContent="✅ 录入成功，告诉我一声，我自己取回配置";}
    else msg.textContent="失败："+(d.error||r.status);
  }catch(e){msg.textContent="网络错误："+e.message;}
};
</script>
```
