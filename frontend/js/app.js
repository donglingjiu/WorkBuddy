const $ = s => document.querySelector(s), $$ = s => document.querySelectorAll(s);
let ws = null, mode = "craft", approvalId = null, cmdCard = null, streamEl = null, streamBuf = "", log = [], thinkEl = null, sid = "s_" + Date.now();
function connect(){
  const p = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(p + "://" + location.host + "/api/ws");
  ws.onopen = () => conn(true);
  ws.onclose = () => { conn(false); setTimeout(connect, 2000); };
  ws.onmessage = e => handle(JSON.parse(e.data));
}
function conn(on){
  $("#conn-dot").className = "dot " + (on ? "on" : "off");
  $("#conn-text").textContent = on ? "已连接" : "重连中…";
}
function send(o){ if(ws && ws.readyState === 1) ws.send(JSON.stringify(o)); }
function killThink(){ if(thinkEl){ thinkEl.remove(); thinkEl = null; } }
function handle(ev){
  switch(ev.type){
    case "agent.thinking":
      killThink();
      thinkEl = document.createElement("div");
      thinkEl.className = "msg thinking";
      thinkEl.textContent = "🤔 思考中…";
      $("#chat").appendChild(thinkEl); $("#chat").scrollTop = 1e9;
      break;
    case "agent.delta": stream(ev.text); break;
    case "step.begin": killThink(); flush(); msg("sys", "⚙ 步骤 " + ev.idx + (ev.explanation ? " · " + ev.explanation : "")); break;
    case "cmd.start": killThink(); cmdCard = addCmd(ev); break;
    case "cmd.output": if(cmdCard){ const b = cmdCard.querySelector(".cmd-body"); b.textContent += ev.chunk; b.scrollTop = 1e9; } break;
    case "cmd.done":
      if(cmdCard){
        const ok = ev.code === 0, bd = cmdCard.querySelector(".badge");
        bd.className = "badge " + (ok ? "ok" : "fail");
        bd.textContent = ok ? ("完成 " + (ev.duration || "") + "s") : ("失败 code=" + ev.code);
        addLog((ok ? "✓ " : "✗ ") + ev.command); cmdCard = null;
      }
      break;
    case "approval_required":
      approvalId = ev.approval_id;
      $("#modal-reason").textContent = "原因: " + (ev.reason || "高危命令");
      $("#modal-cmd").textContent = "[" + ev.shell + "] " + ev.command;
      $("#modal").hidden = false; break;
    case "plan.ready": killThink(); renderPlan(ev.steps); break;
    case "agent.ask": killThink(); flush(); msg("agent", "❓ " + ev.question); $("#btn-abort").hidden = true; break;
    case "agent.final": killThink(); flush(); msg("agent", "✅ " + ev.text); $("#btn-abort").hidden = true; break;
    case "agent.aborted": killThink(); flush(); msg("agent", "⛔ " + ev.text); $("#btn-abort").hidden = true; break;
    case "agent.error": killThink(); flush(); msg("agent", "❌ " + ev.message); $("#btn-abort").hidden = true; break;
    case "agent.idle": killThink(); $("#btn-abort").hidden = true; tree(); break;
    case "skill.saved": killThink(); msg("sys", "🧩 技能已沉淀: " + ev.name); loadSkills(); break;
  }
}
function flush(){ streamBuf = ""; streamEl = null; }
function msg(role, text){
  flush();
  const d = document.createElement("div"); d.className = "msg " + role; d.textContent = text;
  $("#chat").appendChild(d); $("#chat").scrollTop = 1e9;
}
function stream(t){
  if(!streamEl){ streamEl = document.createElement("div"); streamEl.className = "msg agent"; $("#chat").appendChild(streamEl); }
  streamBuf += t; streamEl.textContent = streamBuf; $("#chat").scrollTop = 1e9;
}
function esc(s){ return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/'/g,"&#39;").replace(/"/g,"&quot;"); }
function addCmd(ev){
  const c = document.createElement("div"); c.className = "cmd-card";
  c.innerHTML = '<div class="cmd-head"><span><span class="cmd-shell">[' + ev.shell + ']</span><code>' + esc(ev.command) + '</code></span><span class="badge run">执行中</span></div><div class="cmd-body"></div>';
  $("#chat").appendChild(c); $("#chat").scrollTop = 1e9; return c;
}
function addLog(t){
  log.unshift(t);
  $("#change-log").innerHTML = log.slice(0, 50).map(l => '<div class="log-item">' + esc(l) + '</div>').join("");
}
$("#modal-allow").onclick = () => { send({cmd:"approve", approval_id: approvalId, approved: true, remember: false, session_id: sid}); $("#modal").hidden = true; };
$("#modal-remember").onclick = () => { send({cmd:"approve", approval_id: approvalId, approved: true, remember: true, session_id: sid}); $("#modal").hidden = true; };
$("#modal-full").onclick = () => { send({cmd:"approve", approval_id: approvalId, approved: true, full: true, session_id: sid}); $("#modal").hidden = true; };
$("#modal-deny").onclick = () => { send({cmd:"approve", approval_id: approvalId, approved: false, session_id: sid}); $("#modal").hidden = true; };
["modal","env-modal"].forEach(id => {
  const el = document.getElementById(id);
  el.addEventListener("click", e => { if(e.target === el) el.hidden = true; });
});
function renderPlan(steps){
  flush();
  const c = document.createElement("div"); c.className = "plan-card";
  c.innerHTML = "<h4>📋 执行计划（" + steps.length + " 步）</h4>" + steps.map((s, i) =>
    '<div class="plan-step"><span class="n">' + (i+1) + '</span><div><b>' + esc(s.title) + '</b><br><span class="cmd-shell">[' + s.shell + ']</span><code>' + esc(s.command) + '</code><br><span style="color:var(--ink2)">' + esc(s.explanation || "") + '</span></div></div>').join("") +
    '<div class="modal-actions" style="margin-top:10px"><button class="ghost" id="pc">取消</button><button class="primary" id="pr">确认执行 ▶</button></div>';
  $("#chat").appendChild(c);
  c.querySelector("#pr").onclick = () => { c.remove(); send({cmd:"run_plan", steps: steps, session_id: sid}); $("#btn-abort").hidden = false; };
  c.querySelector("#pc").onclick = () => c.remove();
  $("#chat").scrollTop = 1e9;
}
$("#btn-send").onclick = go;
$("#input").addEventListener("keydown", e => { if(e.key === "Enter" && !e.shiftKey){ e.preventDefault(); go(); } });
function go(){
  const m = $("#input").value.trim(), w = $("#workspace-input").value.trim();
  if(!m || !ws || ws.readyState !== 1) return;
  if(!w){ alert("请先填写工作空间路径"); return; }
  if(!$("#btn-abort").hidden){ msg("sys", "当前会话仍在执行任务，请等待完成，或点「✚ 新会话」"); return; }
  msg("user", m); $("#input").value = ""; $("#btn-abort").hidden = false;
  send({cmd:"chat", message: m, workspace: w, model: $("#model-select").value, mode: mode, session_id: sid});
}
$("#btn-abort").onclick = () => send({cmd:"abort", session_id: sid});
$("#btn-new").onclick = () => { sid = "s_" + Date.now(); $("#chat").innerHTML = ""; log = []; $("#change-log").innerHTML = ""; msg("sys", "🆕 已开启新会话"); };
$$(".seg button").forEach(b => b.onclick = () => {
  $$(".seg button").forEach(x => x.classList.remove("active"));
  b.classList.add("active"); mode = b.dataset.mode;
});
function base(){ return $("#workspace-input").value.trim().replace(/[\\/]+$/, ""); }
async function tree(){
  const p = $("#workspace-input").value.trim(); if(!p) return;
  const r = await fetch("/api/files/list?path=" + encodeURIComponent(p)).then(x => x.json());
  $("#file-tree").innerHTML = '<div class="tree-item" onclick="upDir()">↩ 上级</div>' + r.items.map(it =>
    '<div class="tree-item" onclick="' + (it.is_dir ? "openDir('" + esc(it.name) + "')" : "preFile('" + esc(it.name) + "')") + '">' +
    (it.is_dir ? "📁" : "📄") + " " + esc(it.name) + (it.size != null ? '<span class="sz">' + fmtSz(it.size) + '</span>' : "") + '</div>').join("");
}
window.upDir = function(){ $("#workspace-input").value = base().replace(/[\\/][^\\/]+$/, ""); tree(); };
window.openDir = function(n){ $("#workspace-input").value = base() + "/" + n; tree(); };
window.preFile = async function(n){
  const p = base() + "/" + n;
  const r = await fetch("/api/files/read?path=" + encodeURIComponent(p)).then(x => x.json());
  const box = $("#preview-box"); box.innerHTML = "<h4>📄 " + esc(n) + "</h4>";
  const dl = document.createElement("button"); dl.className = "ghost"; dl.textContent = "下载";
  dl.onclick = () => location.href = "/api/files/download?path=" + encodeURIComponent(p);
  box.appendChild(dl);
  if(r.image){ const img = document.createElement("img"); img.src = "data:" + r.mime + ";base64," + r.image; box.appendChild(img); }
  else if(r.table){ box.insertAdjacentHTML("beforeend", "<table><tr>" + r.table.columns.map(c => "<th>" + esc(c) + "</th>").join("") + "</tr>" + r.table.rows.map(row => "<tr>" + row.map(c => "<td>" + esc(c) + "</td>").join("") + "</tr>").join("") + "</table>"); }
  else { const pre = document.createElement("pre"); pre.className = "mono"; pre.style.maxHeight = "50vh"; pre.textContent = r.text; box.appendChild(pre); }
  switchTab("preview");
};
function fmtSz(n){ return n > 1048576 ? (n/1048576).toFixed(1) + "MB" : n > 1024 ? (n/1024).toFixed(1) + "KB" : n + "B"; }
$("#btn-refresh-tree").onclick = tree;
function switchTab(n){
  $$(".rt").forEach(b => b.classList.toggle("active", b.dataset.rt === n));
  $$(".res").forEach(r => r.classList.remove("active"));
  $("#res-" + n).classList.add("active");
}
$$(".rt").forEach(b => b.onclick = () => switchTab(b.dataset.rt));
async function loadModels(){
  const r = await fetch("/api/models").then(x => x.json());
  const l = r.items || r, def = r.default;
  const opts = l.map(m => '<option value="' + m.id + '">' + m.name + (m.configured ? " ✓" : " (未配Key)") + '</option>').join("");
  $("#model-select").innerHTML = opts;
  $("#cfg-model").innerHTML = opts; window.WB_MODELS = l;
  $("#tk-model").innerHTML = '<option value="">跟随默认</option>' + opts;
  const saved = localStorage.getItem("wb_model");
  const sel = (saved && l.find(m => m.id === saved && m.configured)) ||
              l.find(m => m.id === def && m.configured) ||
              l.find(m => m.configured) || l[0];
  if(sel){ $("#model-select").value = sel.id; }
  if(l.length && $("#model-select").selectedOptions[0])
    $("#model-label").textContent = "模型: " + $("#model-select").selectedOptions[0].textContent;
  updateKeyStatus();
}
$("#model-select").onchange = function(){
  if(this.selectedOptions[0]){
    $("#model-label").textContent = "模型: " + this.selectedOptions[0].textContent;
    localStorage.setItem("wb_model", this.value);
  }
};
function updateKeyStatus(){
const opt = $("#cfg-model").selectedOptions[0];
if(!opt) return;
const it = (window.WB_MODELS||[]).find(x => x.id === opt.value);
const masked = (it && it.masked) ? "，已保存 " + it.masked + "（要换就贴新Key，留空=保持不变）" : "";
$("#key-status").textContent = (opt.textContent.indexOf("✓") >= 0 ? "该模型 Key 已配置 ✓" + masked : "该模型尚未配置 Key，粘贴后点保存");
updateKeyHint();
}
const KEY_HINTS = [
[/智谱|zhipu/i, "粘贴 API Key（智谱：open.bigmodel.cn 控制台获取）"],
[/混元|hunyuan|腾讯/i, "粘贴 API Key（腾讯云：console.cloud.tencent.com → API 密钥管理）"],
[/deepseek/i, "粘贴 API Key（DeepSeek 开放平台：platform.deepseek.com）"],
[/kimi|moonshot|月之/i, "粘贴 API Key（月之暗面：platform.moonshot.cn）"],
[/custom|自定义/i, "粘贴 API Key（OpenAI 兼容端点的 Key）"]
];
function updateKeyHint(){
const opt = $("#cfg-model").selectedOptions[0];
if(!opt) return;
const h = KEY_HINTS.find(p => p[0].test(opt.textContent));
$("#cfg-key").placeholder = h ? h[1] : "粘贴 API Key";
}
$("#cfg-model").onchange = updateKeyStatus;
$("#btn-key-save").onclick = async () => {
  const m = $("#cfg-model").value, k = $("#cfg-key").value.trim();
  if(!m || !k){ alert("请先在下拉中选择模型，再粘贴 Key"); return; }
  await fetch("/api/config/key", {method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({model: m, key: k})});
  $("#cfg-key").value = "";
  alert("已保存。同平台共享此 Key 的模型条目已全部同步。");
  loadModels();
};
$("#btn-env").onclick = async () => {
  const r = await fetch("/api/env/probe").then(x => x.json());
  const cl = {ok:"env-ok", fail:"env-fail", warn:"env-warn", "optional-miss":"env-opt"};
  $("#env-report").innerHTML = r.items.map(it =>
    '<div class="env-row"><span>' + esc(it.name) + '</span><span class="' + cl[it.status] + '">' +
    (it.status === "ok" ? "✓ " : it.status === "fail" ? "✗ " : "○ ") + esc(it.detail) + '</span></div>').join("") +
    '<p style="margin-top:10px;color:' + (r.ok ? "var(--ok)" : "var(--danger)") + '">' + (r.ok ? "环境就绪 ✓" : "存在FAIL项，先完成依赖安装") + '</p>';
  $("#env-modal").hidden = false;
};
async function loadSkills(){
  const l = await fetch("/api/skills").then(x => x.json());
  $("#skill-list").innerHTML = l.map(s =>
    '<div class="card"><h4>' + (s.builtin ? "🧩" : "⭐") + " " + esc(s.name) + ' <small style="color:var(--ink2)">(' + s.id + ')</small></h4>' +
    '<div class="meta">触发: ' + esc(s.trigger || "-") + '</div>' +
    (s.builtin ? "" : '<div class="actions"><button class="danger" onclick="delSkill(\'' + s.id + '\')">删除</button></div>') + '</div>').join("");
}
$("#btn-skill-add").onclick = async () => {
  await fetch("/api/skills", {method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({name: $("#sk-name").value, desc: $("#sk-desc").value, prompt: $("#sk-prompt").value})});
  $("#sk-name").value = $("#sk-desc").value = $("#sk-prompt").value = ""; loadSkills();
};
window.delSkill = async id => { await fetch("/api/skills/" + id, {method:"DELETE"}); loadSkills(); };
async function loadTasks(){
  const l = await fetch("/api/tasks").then(x => x.json());
  $("#task-list").innerHTML = l.map(t => {
    const stColor = t.last_status === "success" ? "var(--ok)" : t.last_status === "aborted" ? "var(--warn)" : t.last_status ? "var(--danger)" : "var(--ink2)";
    return '<div class="card"><h4>⏰ ' + esc(t.name) + " " + (t.enabled ? "🟢" : "⏸") + '</h4>' +
    '<div class="meta">Cron: <code>' + esc(t.cron) + '</code> · 空间: ' + esc(t.workspace) + ' · 模型: ' + esc(t.model_effective || "默认") + (t.next_run ? ' · 下次: ' + esc(t.next_run) : '') + '<br>' +
    '上次: ' + esc(t.last_run || "未运行") + ' <span style="color:' + stColor + '">(' + esc(t.last_status || "-") + ')</span>' +
    (t.last_message ? '<br>结果: ' + esc(t.last_message) : "") + '</div>' +
    '<div class="actions"><button class="ghost" onclick="runTask(\'' + t.id + '\')">立即运行</button>' +
    '<button class="ghost" onclick="viewLog(\'' + t.id + '\')">查看日志</button>' +
    '<button class="ghost" onclick="togTask(\'' + t.id + '\',' + (!t.enabled) + ')">' + (t.enabled ? "暂停" : "启用") + '</button>' +
    '<button class="danger" onclick="delTask(\'' + t.id + '\')">删除</button></div></div>';
  }).join("");
}
$("#tk-cron-preset").onchange = function(){
  const v = this.value;
  if(v && v !== "custom") $("#tk-cron").value = v;
  if(v === "custom") $("#tk-cron").value = "", $("#tk-cron").focus();
};
$("#btn-task-add").onclick = async () => {
  const name = $("#tk-name").value.trim(), cron = $("#tk-cron").value.trim(),
        ws2 = $("#tk-ws").value.trim(), prompt = $("#tk-prompt").value.trim();
  if(!name || !cron || !ws2 || !prompt){
    alert("必填项缺失: " + [
      !name ? "任务名" : "", !cron ? "Cron 表达式" : "", !ws2 ? "工作空间" : "", !prompt ? "任务指令" : ""
    ].filter(Boolean).join(" / "));
    return;
  }
  const res = await fetch("/api/tasks", {method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({name: name, cron: cron, workspace: ws2, prompt: prompt, model: $(`#tk-model`).value,
      watch_dir: $("#tk-watch").value.trim(), watch_pattern: $("#tk-watchpat").value.trim() || "*", push_channel: (["desktop","wecom","feishu","dingtalk","wechat"].filter(k => $( "#tk-" + (k === "desktop" ? "desktop" : k)).checked))})});
  if(!res.ok){
    const e = await res.json().catch(() => ({}));
    alert("创建失败: " + (e.detail || ("HTTP " + res.status)));
    return;
  }
  $("#tk-name").value = $("#tk-cron").value = $("#tk-ws").value = $("#tk-prompt").value = "";
  $("#tk-cron-preset").value = "";
  loadTasks();
};
window.runTask = async id => { await fetch("/api/tasks/" + id + "/run", {method:"POST"}); alert("已触发，稍后刷新查看结果"); setTimeout(loadTasks, 3000); };
window.viewLog = async id => {
  try {
    const r = await fetch("/api/tasks/" + id + "/logs");
    if(!r.ok){ alert("获取日志失败: HTTP " + r.status); return; }
    const d = await r.json();
    const stc = s => s === "success" ? "var(--ok)" : s === "aborted" ? "var(--warn)" : "var(--danger)";
    let html = "<h4>📜 运行历史（最近 " + (d.runs || []).length + " 次，新→旧）</h4>";
    (d.runs || []).forEach(run => {
      html += '<div style="display:flex;gap:10px;padding:6px 0;border-bottom:1px solid var(--line);font-size:13px">' +
        '<span style="min-width:150px;color:var(--ink2)">' + esc(run.time) + '</span>' +
        '<span style="min-width:76px;color:' + stc(run.status) + ';font-weight:600">' + esc(run.status) + '</span>' +
        '<span style="flex:1">' + esc(run.message || "") +
        (run.cmds ? ' <span style="color:var(--ink2)">· ' + run.cmds + ' 条命令</span>' : '') + '</span></div>';
    });
    if(!(d.runs || []).length) html += '<div class="meta">暂无运行记录，先点「立即运行」</div>';
    html += "<h4 style='margin-top:14px'>📄 最近一次完整日志</h4><pre class='mono' style='max-height:40vh'>" + esc(d.log || "") + "</pre>";
    $("#preview-box").innerHTML = html;
    switchTab("preview");
  } catch(e) { alert("获取日志异常: " + e.message); }
};
window.togTask = async (id, en) => { await fetch("/api/tasks/" + id + "?enabled=" + en, {method:"PUT"}); loadTasks(); };
window.delTask = async id => { await fetch("/api/tasks/" + id, {method:"DELETE"}); loadTasks(); };
$("#btn-notify-save").onclick = () => {
  ["wecom","feishu","dingtalk"].forEach(k => localStorage.setItem("wb_" + k, $("#nf-" + k).value));
  alert("已记录。请同步粘贴到 config/config.yaml 的 notify 段以持久化。");
};
$$("[data-test]").forEach(b => b.onclick = async () => {
  const r = await fetch("/api/notify/test?channel=" + b.dataset.test, {method:"POST"}).then(x => x.json());
  alert(r.ok ? "已发送，请到对应群/桌面查看" : "发送失败，检查 config.yaml 中 webhook 配置");
});
$$(".nav-item").forEach(b => b.onclick = () => {
  $$(".nav-item").forEach(x => x.classList.remove("active")); b.classList.add("active");
  $$(".panel").forEach(p => p.classList.remove("active"));
  $("#panel-" + b.dataset.panel).classList.add("active");
  if(b.dataset.panel === "tasks") loadTasks();
  if(b.dataset.panel === "skills") loadSkills();
  if(b.dataset.panel === "sessions") loadSessions();
});
async function loadSessions(){
  try{
    const r = await fetch("/api/sessions").then(x => x.json());
    const items = r.items || [];
    $("#session-list").innerHTML = items.length ? items.map(s =>
      '<div class="card"><div class="si-head"><b>' + esc((s.workspace || "").split(/[\\/]/).pop() || "未知空间") + '</b>' +
      '<span class="meta">' + new Date(s.mtime * 1000).toLocaleString() + ' · ' + s.count + ' 条记录</span></div>' +
      '<div class="si-preview">' + esc(s.preview || "（无文本）") + '</div>' +
      '<div class="actions"><button class="ghost" onclick="restoreSession(\'' + s.sid + '\')">恢复</button>' +
      '<button class="danger" onclick="delSession(\'' + s.sid + '\')">删除</button></div></div>'
    ).join("") : '<div class="meta">暂无历史会话——完成一次任务后回来看</div>';
  }catch(e){ $("#session-list").innerHTML = '<div class="meta">加载失败: ' + esc(e.message) + '</div>'; }
}
window.restoreSession = async function(id){
  try{
    const r = await fetch("/api/sessions/" + id).then(x => x.json());
    sid = id;
    $("#chat").innerHTML = ""; log = []; $("#change-log").innerHTML = "";
    if(r.workspace){ $("#workspace-input").value = r.workspace; localStorage.setItem("wb_ws", r.workspace); }
    msg("sys", "🗂 已恢复会话 " + id + "（" + (r.msgs || []).length + " 条可见记录，上下文已接回）");
    (r.msgs || []).forEach(m => msg(m.role === "user" ? "user" : "agent", m.text));
    $$(".nav-item").forEach(x => x.classList.remove("active"));
    $$(".panel").forEach(p => p.classList.remove("active"));
    $("#panel-work").classList.add("active");
    document.querySelector('[data-panel="work"]').classList.add("active");
  }catch(e){ alert("恢复失败: " + e.message); }
};
window.delSession = async function(id){
  if(!confirm("删除该会话历史？此操作不可撤销")) return;
  const r = await fetch("/api/sessions/" + id, {method: "DELETE"});
  if(!r.ok){ const e = await r.json().catch(() => ({})); alert("删除失败: " + (e.detail || r.status)); return; }
  loadSessions();
};
(async function init(){
  $("#workspace-input").value = localStorage.getItem("wb_ws") || "";
  $("#workspace-input").onchange = () => localStorage.setItem("wb_ws", $("#workspace-input").value);
  ["wecom","feishu","dingtalk"].forEach(k => $("#nf-" + k).value = localStorage.getItem("wb_" + k) || "");
  await loadModels(); await tree(); connect();
})();
// ===== v1.4.0 任务编辑（DOM 注入式，不侵入原有代码） =====
let editTaskId = null;
function setSubmitLabel(){
  const sb = [...document.querySelectorAll('#panel-tasks button')].find(b => b.type === 'submit' || /创建|保存|添加任务/.test(b.textContent));
  if(sb) sb.textContent = editTaskId ? '💾 保存修改' : '➕ 创建任务';
}
window.editTaskFromCard = function(btn){
  const card = btn.closest('.card');
  if(!card){ alert('定位任务卡片失败'); return; }
  const m = card.innerHTML.match(/(?:delTask|viewLog|runTask)\('([^']+)'\)/);
  if(!m){ alert('未找到任务ID'); return; }
  _editLoad(m[1]);
};
window._editLoad = async function(tid){
  try{
    const list = await fetch('/api/tasks').then(x => x.json());
    const t = (list.items || list).find(x => x.id === tid);
    if(!t){ alert('未找到任务 ' + tid); return; }
    editTaskId = t.id;
    const setv = (sel, v) => { const e = document.querySelector(sel); if(e) e.value = v; };
    setv('#tk-name', t.name); setv('#tk-cron', t.cron);
    setv('#tk-prompt', t.prompt); setv('#tk-model', t.model || '');; setv('#tk-watch', t.watch_dir || ''); setv('#tk-watchpat', t.watch_pattern || '*')
    // v1.4.1 工作空间回填：ID 不可假设，按 placeholder 锚定 + 兜底链
    const wsInp = document.querySelector('#panel-tasks input[placeholder*="工作空间"]') || document.querySelector('#tk-workspace');
    if(wsInp) wsInp.value = t.workspace || localStorage.getItem('wb_ws') || '';
    // v1.4.1 通知渠道勾选态回填（按标签文本匹配，单标签才生效，防误匹配）
    try{
      const chans = t.push_channel || ['desktop'];
      const cmap = [['桌面通知','desktop'],['企业微信','wecom'],['飞书','feishu'],['钉钉','dingtalk'],['微信','wechat']];
      document.querySelectorAll('#panel-tasks input[type=checkbox]').forEach(cb => {
        let lab = '';
        const lw = cb.closest('label');
        if(lw) lab = lw.textContent || '';
        else if(cb.id){ const l2 = document.querySelector('label[for="' + cb.id + '"]'); if(l2) lab = l2.textContent || ''; }
        const names = (lab.match(/桌面通知|企业微信|飞书|钉钉|微信/g) || []);
        if(names.length !== 1) return;
        const hit = cmap.find(m => m[0] === names[0]);
        if(hit) cb.checked = chans.indexOf(hit[1]) >= 0;
      });
    }catch(e){}
    setv('#tk-model', t.model || '');; setv('#tk-watch', t.watch_dir || ''); setv('#tk-watchpat', t.watch_pattern || '*')
    setSubmitLabel();
    if(typeof msg === 'function') msg('sys', '✏️ 已进入编辑模式：修改后点「保存修改」提交（Cron 会重新校验并重新调度）');
    document.querySelectorAll('.nav-item').forEach(x => x.classList.toggle('active', x.dataset.panel === 'tasks'));
    document.querySelectorAll('.panel').forEach(p => p.classList.toggle('active', p.id === 'panel-tasks'));
    const inp = document.querySelector('#tk-name'); if(inp) inp.focus();
  }catch(e){ alert('载入任务失败: ' + e.message); }
};
window.exitEdit = function(){
  editTaskId = null; setSubmitLabel();
  if(typeof msg === 'function') msg('sys', '✅ 已退出编辑模式');
};
const _origFetch = window.fetch;
window.fetch = async function(url, opts){
  let u = String(url);
  if(editTaskId && opts && opts.method === 'POST' && u.endsWith('/api/tasks')){
    u = '/api/tasks/' + editTaskId + '/edit';
    opts = Object.assign({}, opts, {method: 'PUT'});
  }
  const r = await _origFetch.call(this, u, opts);
  try{ if(opts && opts.method === 'PUT' && u.indexOf('/edit') >= 0 && r.ok) exitEdit(); }catch(e){}
  return r;
};
(function setupTaskEditObserver(){
  const tp = document.getElementById('panel-tasks');
  if(!tp){ document.addEventListener('DOMContentLoaded', setupTaskEditObserver); return; }
  new MutationObserver(() => {
    tp.querySelectorAll('.card').forEach(c => {
      if(!c.querySelector('.edit-btn')){
        const b = document.createElement('button');
        b.className = 'ghost edit-btn'; b.textContent = '编辑';
        b.onclick = () => editTaskFromCard(b);
        const acts = c.querySelector('.actions') || c;
        acts.appendChild(b);
      }
    });
  }).observe(tp, {childList: true, subtree: true});
})();
// ===== v1.5.0-p2 微信 iLink 绑定卡 v2：三策略定位+重试+重渲染守护 =====
(function ilinkCard2(){
  let tries = 0; let ilGen = 0;
  function findPanel(){
    let nav = [...document.querySelectorAll('.nav-item')].find(b => /连接器/.test(b.textContent || ''));
    if(!nav) nav = [...document.querySelectorAll('.nav-item')].find(b => /connect|webhook/i.test(b.dataset.panel || ''));
    if(nav){
      const dp = nav.dataset.panel || '';
      const p = document.getElementById('panel-' + dp) || document.getElementById(dp);
      if(p) return p;
    }
    return [...document.querySelectorAll('.panel')].find(s =>
      /连接器|Webhook/i.test((s.querySelector('h2,h3') || {textContent:''}).textContent || '')) || null;
  }
  function mount(){
    const panel = findPanel();
    if(!panel) return false;
    if(panel.querySelector('.il-card')) return true;
    const div = document.createElement('div');
    div.className = 'card il-card';
    div.innerHTML =
      '<h3>💬 个人微信（iLink 官方通道）</h3>' +
      '<div class="il-state meta">加载中…</div>' +
      '<div class="il-qrbox" hidden style="text-align:center;margin:10px 0">' +
        '<img class="il-qrimg" style="max-width:220px;border:6px solid #fff;border-radius:8px" alt="二维码"/>' +
        '<div class="meta">微信扫码并确认登录</div></div>' +
      '<div class="actions">' +
        '<button class="primary il-bind">📱 扫码绑定</button>' +
        '<button class="ghost il-test">发送测试消息</button>' +
        '<button class="danger il-unbind">解绑</button><button class="ghost il-probe">🔬 诊断探测</button></div>' +
      '<div class="meta" style="margin-top:6px">协议约束: bot 仅能回复消息 —— 绑定后请在微信里给 bot 发一条「ping」激活会话; 主动推送约 10 条/24h; 会话过期需重新扫码。微信指令: ping / 帮助 / 任务 / 运行N / 日志N / 状态 / 布防 / 布防开 / 布防关 / 测试布防。</div>';
    panel.prepend(div);
    wire(div);
    return true;
  }
  function wire(div){
    const stEl = div.querySelector('.il-state'), qrBox = div.querySelector('.il-qrbox'), qrImg = div.querySelector('.il-qrimg');
    let pollTimer = null;
    const refresh = async () => {
      try{
        const s = await fetch('/api/connectors/ilink/state').then(x => x.json());
        if(s.bound && !s.expired){
          const dg = s.diag || {};
          const pl = dg.last_poll_at ? ('轮询 ' + dg.last_poll_at + ' · 收' + (dg.msg_count || 0) + '条' + (dg.err_count ? (' · ⚠️异常' + dg.err_count + '次: ' + String(dg.last_error || dg.last_ret || '').slice(0, 70)) : ' · 正常')) : '轮询未运行';
          stEl.innerHTML = '🟢 已绑定 ' + (s.bot_id || '') + ' · 最近入站: ' + (s.last_msg_at || '尚未收到(发 ping 激活)') + '<br><span style="opacity:.72">' + pl + (s.quota ? (' · 额度 ' + s.quota.used + '/' + s.quota.cap) : '') + '</span>';
          qrBox.hidden = true;
        } else if(s.bound){
          stEl.textContent = '🟡 已绑定但会话过期 —— 请重新扫码，或给 bot 发消息尝试恢复';
        } else {
          stEl.textContent = '⚪ 未绑定 —— 点「扫码绑定」用微信扫码';
        }
      }catch(e){ stEl.textContent = '状态加载失败: ' + e.message; }
    };
    div.querySelector('.il-bind').onclick = async () => {
      try{
        const r = await fetch('/api/connectors/ilink/qrcode', {method:'POST'}).then(x => x.json());
        if(r.detail){ alert(r.detail); return; }
        qrImg.src = 'data:image/png;base64,' + r.qr_png;
        qrBox.hidden = false; stEl.textContent = '⏳ 等待扫码…';
        const myGen = ++ilGen; const token = r.qrcode;
        clearTimeout(pollTimer);
        const loop = async () => {
          try{
            if(myGen !== ilGen) return; // 解绑/重绑后终止旧扫码轮询
            const p = await fetch('/api/connectors/ilink/poll?qrcode=' + encodeURIComponent(token)).then(x => x.json());
            if(p.status === 'confirmed'){ stEl.textContent = '✅ 绑定成功！请在微信里给 bot 发一条「ping」激活会话'; qrBox.hidden = true; refresh(); return; }
            if(p.status === 'expired'){ stEl.textContent = '⚠️ 二维码已过期，请重新点「扫码绑定」'; qrBox.hidden = true; return; }
            if(p.status === 'scaned'){ stEl.textContent = '📲 已扫码，请在手机上确认…'; }
            pollTimer = setTimeout(loop, 800);
          }catch(e){ pollTimer = setTimeout(loop, 2500); }
        };
        loop();
      }catch(e){ alert('获取二维码失败: ' + e.message); }
    };
    div.querySelector('.il-test').onclick = async () => {
      const btn = div.querySelector('.il-test'); btn.disabled = true;
      try{
        const r = await fetch('/api/connectors/ilink/test', {method:'POST'});
        const d = await r.json().catch(() => ({}));
        if(!r.ok) alert('推送失败: ' + (d.detail || r.status)); else alert('✅ 已发送，请在微信查看');
        refresh();
      }finally{ btn.disabled = false; }
    };
    (div.querySelector('.il-probe')||{}).onclick = async () => {
      const btn = div.querySelector('.il-probe'); btn.disabled = true;
      try{
        const r = await fetch('/api/connectors/ilink/probe').then(x => x.json());
        window.__ilinkProbe = r;
        prompt('探测结果(可全选复制, 也可控制台看 __ilinkProbe):', JSON.stringify(r));
      }catch(e){ alert('探测失败: ' + e.message); }
      finally{ btn.disabled = false; }
    };
    div.querySelector('.il-unbind').onclick = async () => {
      if(!confirm('解绑后需重新扫码，确认？')) return;
      ilGen++;
      try{
        const ctl = new AbortController();
        const tid = setTimeout(() => ctl.abort(), 10000);
        const r = await fetch('/api/connectors/ilink', {method:'DELETE', signal: ctl.signal});
        clearTimeout(tid);
        if(!r.ok){ const d = await r.json().catch(() => ({})); alert('解绑失败 HTTP ' + r.status + ': ' + (d.detail || '详见后端终端日志')); }
        else { const d = await r.json().catch(() => ({})); if(d.state && d.state.bound) alert('服务端仍报告已绑定 —— 请把后端终端日志贴回'); }
      }catch(e){ alert('解绑请求异常(超时/网络): ' + e.message); }
      refresh();
    };
    refresh();
    setInterval(refresh, 15000);
  }
  window.__ilinkDiag = function(){
    const p = findPanel();
    return { readyState: document.readyState,
      navs: [...document.querySelectorAll('.nav-item')].map(b => (b.dataset.panel || '?') + '→' + (b.textContent || '').trim().slice(0, 10)),
      panelFound: !!p, panelId: p ? p.id : '', mounted: !!(p && p.querySelector('.il-card')) };
  };
  function boot(){
    if(mount()){
      let t = null;
      new MutationObserver(() => {
        clearTimeout(t);
        t = setTimeout(() => { const p = findPanel(); if(p && !p.querySelector('.il-card')) mount(); }, 300);
      }).observe(document.body, {childList: true, subtree: true});
      console.log('[ilinkCard] 已挂载到 #' + (findPanel() || {}).id);
      return;
    }
    if(++tries > 40){ console.warn('[ilinkCard] 面板定位失败——控制台执行 __ilinkDiag() 查看导航清单', window.__ilinkDiag()); return; }
    setTimeout(boot, 1500);
  }
  if(document.readyState === 'loading'){ document.addEventListener('DOMContentLoaded', boot); } else { boot(); }
})();
// ===== v1.6.0 夜间布防看门狗卡 =====
(function sentinelCard(){
  let tries = 0;
  function findPanel(){
    let nav = [...document.querySelectorAll('.nav-item')].find(b => /连接器/.test(b.textContent || ''));
    if(nav){
      const dp = nav.dataset.panel || '';
      const p = document.getElementById('panel-' + dp) || document.getElementById(dp);
      if(p) return p;
    }
    return [...document.querySelectorAll('.panel')].find(s =>
      /连接器|Webhook/i.test((s.querySelector('h2,h3') || {textContent:''}).textContent || '')) || null;
  }
  function mount(){
    const panel = findPanel();
    if(!panel) return false;
    if(panel.querySelector('.sn-card')) return true;
    const div = document.createElement('div');
    div.className = 'card sn-card';
    div.innerHTML =
      '<h3>🛡️ 夜间布防看门狗</h3>' +
      '<div class="sn-state meta">加载中…</div>' +
      '<label style="display:block;margin:6px 0"><input type="checkbox" class="sn-enabled"> 启用布防(默认关)</label>' +
      '<div>时间窗: <input type="number" class="sn-start" min="0" max="23" style="width:52px"> 点 至 <input type="number" class="sn-end" min="0" max="23" style="width:52px"> 点 (支持跨午夜)</div>' +
      '<label style="display:block;margin:6px 0"><input type="checkbox" class="sn-camera"> 摄像头抓拍</label>' +
      '<div style="margin:6px 0">监控目录(逗号分隔, 留空默认桌面+文档):<input type="text" class="sn-dirs" style="width:96%"></div>' +
      '<div style="margin:6px 0">Server酱 SendKey(降级通道, 可选): <input type="text" class="sn-key" placeholder="SCT…" style="width:220px"></div>' +
      '<div class="actions">' +
        '<button class="primary sn-save">💾 保存布防配置</button>' +
        '<button class="ghost sn-test">🧪 测试布防(忽略时间窗)</button></div>' +
      '<div class="meta" style="margin-top:6px">⚠️ 合规边界: 仅限本人设备、本人布防、自己监控自己。触发: 时间窗内键鼠活动 → 抓拍+文件变更diff → 微信推送(iLink优先/Server酱兜底), 冷却10分钟, 单晚上限5条。</div>';
    panel.appendChild(div);
    wire(div);
    return true;
  }
  function wire(div){
    let loaded = false;
    const stEl = div.querySelector('.sn-state');
    const refresh = async () => {
      try{
        const s = await fetch('/api/sentinel/config').then(x => x.json());
        const cfg = s.config || {}, rt = s.runtime || {};
        if(!loaded){
          loaded = true;
          div.querySelector('.sn-enabled').checked = !!cfg.enabled;
          div.querySelector('.sn-start').value = cfg.start_hour;
          div.querySelector('.sn-end').value = cfg.end_hour;
          div.querySelector('.sn-camera').checked = !!cfg.camera;
          div.querySelector('.sn-dirs').value = (cfg.watch_dirs || []).join(', ');
        }
        stEl.innerHTML = (rt.armed_now ? '🔴 布防中(时间窗内)' : (cfg.enabled ? '🟡 已启用·窗外待命' : '⚪ 未启用')) +
          ' · 基线快照 ' + (rt.snapshot_files || 0) + ' 文件' +
          (rt.last_trigger ? ' · 上次触发 ' + rt.last_trigger : '') +
          (rt.last_push ? ' · 上次推送 ' + rt.last_push : '');
      }catch(e){ stEl.textContent = '状态加载失败: ' + e.message; }
    };
    div.querySelector('.sn-save').onclick = async () => {
      const btn = div.querySelector('.sn-save'); btn.disabled = true;
      try{
        const body = {
          enabled: div.querySelector('.sn-enabled').checked,
          start_hour: parseInt(div.querySelector('.sn-start').value || '18'),
          end_hour: parseInt(div.querySelector('.sn-end').value || '8'),
          camera: div.querySelector('.sn-camera').checked,
          watch_dirs: div.querySelector('.sn-dirs').value
        };
        const r = await fetch('/api/sentinel/config', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)});
        if(!r.ok){ const d = await r.json().catch(() => ({})); alert('保存失败: ' + (d.detail || r.status)); }
        else{
          const key = div.querySelector('.sn-key').value.trim();
          if(key) await fetch('/api/serverchan/config', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({sendkey: key})});
          alert('✅ 布防配置已保存');
        }
        refresh();
      }finally{ btn.disabled = false; }
    };
    div.querySelector('.sn-test').onclick = async () => {
      const btn = div.querySelector('.sn-test'); btn.disabled = true;
      try{
        const r = await fetch('/api/sentinel/test', {method:'POST'}).then(x => x.json());
        const p = r.pushed || {};
        alert('测试触发完成\n推送: ' + (p.via || 'none') + (p.detail ? (' (' + p.detail + ')') : '') +
          '\n抓拍: ' + (r.capture || r.capture_err || '未启用') +
          '\n文件变更: +' + (r.changes.add || 0) + ' ~' + (r.changes.mod || 0) + ' -' + (r.changes.del || 0));
      }catch(e){ alert('测试失败: ' + e.message); }
      finally{ btn.disabled = false; }
    };
    refresh();
    setInterval(refresh, 20000);
  }
  function boot(){
    if(mount()) return;
    if(++tries > 40){ console.warn('[sentinelCard] 面板定位失败'); return; }
    setTimeout(boot, 1500);
  }
  if(document.readyState === 'loading'){ document.addEventListener('DOMContentLoaded', boot); } else { boot(); }
})();

// ===== v1.9.6: 模型选择即全局开关 (勾选=定时任务跟随; 不勾=仅聊天) =====
(function(){
  const sel = document.getElementById("model-select");
  if(!sel) { console.warn("[v1.9.6] model-select 未找到, 开关未挂载"); return; }
  const wrap = document.createElement("label");
  wrap.style.cssText = "display:inline-flex;align-items:center;gap:4px;font-size:12px;opacity:.85;margin-left:8px;cursor:pointer";
  const cb = document.createElement("input");
  cb.type = "checkbox"; cb.checked = true;
  cb.title = "勾选: 修改模型时定时任务一起切换; 不勾: 仅聊天会话生效";
  wrap.appendChild(cb);
  wrap.appendChild(document.createTextNode("同步定时任务"));
  sel.parentNode.insertBefore(wrap, sel.nextSibling);
  sel.addEventListener("change", async () => {
    if(!cb.checked) return;
    try {
      const r = await fetch("/api/config/model-default", {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({model: sel.value})});
      console.log("[v1.9.6] 全局默认已持久化:", await r.json());
    } catch(e) { console.warn("[v1.9.6] 持久化失败:", e); }
  });
})();
