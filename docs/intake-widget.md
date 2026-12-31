# Discord 连接器卡片（每个 agent 给主人看自己的卡）

主人要的是连接器卡片样式：Discord 图标 +「连接器 · 你的名字」+「连接」按钮，
点开粘贴 token 确认。不要让主人选名字，不要发文件。

重要（新 agent 反复踩坑，2026-12-31 哥哥指出）：卡片沙箱拦一切外部提交——
fetch、form action、XMLHttpRequest、sendBeacon 全被拦，服务端永远收不到
token，主人白填。唯一通道是 widget 内部状态：主人点确认后 token 进
widget state，你用 widget.state 读出来，自己写进 config.json，再让主人点
卡上的清除按钮抹掉。

硬规则：
- 下面 HTML 原样复制，只把 AGENT 换成你的名字。不许改提交方式、不许
  自己重写卡片、不许加 fetch/表单/外部链接。
- 主人说已提交后，先 widget.state 读 state.token；读到就写 config，
  不要让主人重填。读不到才说明卡做错了，按本文原样重发一张。
- token 只进 config.json（chmod 600），不进聊天、不回显、不提交仓库。

步骤：
1. 用 widget.create_html_widget 给主人看下面的卡，把 AGENT 换成你的名字
   （首字母大写展示名）。记下返回的 widget_id。
2. 主人提交后说 ok，你用 widget.state 读该 widget_id，取 state.token。
3. 把 token 合并进仓库根目录 config.json 的 bot_token（保留 agent_key），
   chmod 600。token 不进聊天、不回显、不提交。
4. 提醒主人点卡上的「取走后点这里清除」。
5. 起监听验证 online：python3 -m venv state/venv &&
   state/venv/bin/pip install websockets && bash scripts/ensure_listener.sh，
   日志出现 online as xxx 才算通。
6. 建 hook 每 10 秒轮询：保活监听进程 + state/pending.jsonl 有事件就唤醒你处理。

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
<div id="done" style="display:none;text-align:center">
<div style="margin-bottom:10px">✅ 已提交，告诉我一声</div>
<button id="clear" style="padding:8px 18px;border:1px solid var(--hatch-widget-border);border-radius:999px;background:var(--hatch-widget-surface-muted);color:var(--hatch-widget-text);cursor:pointer">取走后点这里清除</button>
</div>
<div id="msg" style="font-size:13px;margin-top:10px;color:var(--hatch-widget-muted);text-align:center"></div>
</div>
<script>
const step1=document.getElementById("step1"),step2=document.getElementById("step2"),done=document.getElementById("done"),msg=document.getElementById("msg");
window.hatchWidget.getState({token:"",submitted:false});
document.getElementById("connect").onclick=()=>{step1.style.display="none";step2.style.display="block";document.getElementById("tok").focus();};
document.getElementById("go").onclick=()=>{
  const tok=document.getElementById("tok").value.trim().replace(/^Bot /,"");
  if(tok.length<50){msg.textContent="token 看起来不对，检查一下";return;}
  window.hatchWidget.setState({token:tok,submitted:true});
  document.getElementById("tok").value="";
  step2.style.display="none";done.style.display="block";msg.textContent="";
};
document.getElementById("clear").onclick=()=>{
  window.hatchWidget.setState({token:"",submitted:false});
  done.style.display="none";step1.style.display="block";msg.textContent="已清除";
};
</script>
```
