const $ = s => document.querySelector(s), $$ = s => document.querySelectorAll(s);
let ws = null, mode = "craft", approvalId = null, cmdCard = null, streamEl = null, streamBuf = "", log = [];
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
function handle(ev){
  switch(ev.type){
    case "agent.delta": stream(ev.text); break;
    case "step.begin": flush(); msg("sys", "⚙ 步骤 " + ev.idx + (ev.explanation ? " · " + ev.explanation : "")); break;
    case "cmd.start": cmdCard = addCmd(ev); break;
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
    case "plan.ready": renderPlan(ev.steps); break;
    case "agent.ask": flush(); msg("agent", "❓ " + ev.question); $("#btn-abort").hidden = true; break;
    case "agent.aborted": flush(); msg("agent", "⛔ " + ev.text); $("#btn-abort").hidden = true; break; case "agent.final": flush(); msg("agent", "✅ " + ev.text); $("#btn-abort").hidden = true; break;
    case "agent.error": flush(); msg("agent", "❌ " + ev.message); $("#btn-abort").hidden = true; break;
    case "agent.idle": $("#btn-abort").hidden = true; tree(); break;
    case "skill.saved": msg("sys", "🧩 技能已沉淀: " + ev.name); loadSkills(); break;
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
function esc(s){ return String(s).replace(/</g, "&lt;").replace(/>/g, "&gt;"); }
function addCmd(ev){
  const c = document.createElement("div"); c.className = "cmd-card";
  c.innerHTML = '<div class="cmd-head"><span><span class="cmd-shell">[' + ev.shell + ']</span><code>' + esc(ev.command) + '</code></span><span class="badge run">执行中</span></div><div class="cmd-body"></div>';
  $("#chat").appendChild(c); $("#chat").scrollTop = 1e9; return c;
}
function addLog(t){
  log.unshift(t);
  $("#change-log").innerHTML = log.slice(0, 50).map(l => '<div class="log-item">' + esc(l) + '</div>').join("");
}
$("#modal-approve").onclick = () => { send({cmd:"approve", approval_id: approvalId, approved: true}); $("#modal").hidden = true; };
$("#modal-deny").onclick = () => { send({cmd:"approve", approval_id: approvalId, approved: false}); $("#modal").hidden = true; };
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
  c.querySelector("#pr").onclick = () => { c.remove(); send({cmd:"run_plan", steps: steps}); $("#btn-abort").hidden = false; };
  c.querySelector("#pc").onclick = () => c.remove();
  $("#chat").scrollTop = 1e9;
}
$("#btn-send").onclick = go;
$("#input").addEventListener("keydown", e => { if(e.key === "Enter" && !e.shiftKey){ e.preventDefault(); go(); } });
function go(){
  const m = $("#input").value.trim(), w = $("#workspace-input").value.trim();
  if(!m || !ws || ws.readyState !== 1) return;
  if(!w){ alert("请先填写工作空间路径"); return; }
  msg("user", m); $("#input").value = ""; $("#btn-abort").hidden = false;
  send({cmd:"chat", message: m, workspace: w, model: $("#model-select").value, mode: mode});
}
$("#btn-abort").onclick = () => send({cmd:"abort"});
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
  const l = await fetch("/api/models").then(x => x.json());
  const opts = l.map(m => '<option value="' + m.id + '">' + m.name + (m.configured ? " ✓" : " (未配Key)") + '</option>').join("");
  $("#model-select").innerHTML = opts;
  $("#cfg-model").innerHTML = opts;
  const firstOk = l.find(m => m.configured);
  if(firstOk) $("#model-select").value = firstOk.id;
  if(l.length) $("#model-label").textContent = "模型: " + $("#model-select").selectedOptions[0].textContent;
  updateKeyStatus();
}
function updateKeyStatus(){
  const opt = $("#cfg-model").selectedOptions[0];
  if(opt) $("#key-status").textContent = opt.textContent.indexOf("✓") >= 0 ? "该模型 Key 已配置 ✓" : "该模型尚未配置 Key，粘贴后点保存";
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
  $("#task-list").innerHTML = l.map(t =>
    '<div class="card"><h4>⏰ ' + esc(t.name) + " " + (t.enabled ? "🟢" : "⏸") + '</h4>' +
    '<div class="meta">Cron: ' + esc(t.cron) + " · 空间: " + esc(t.workspace) + '<br>上次: ' + esc(t.last_run || "未运行") + " (" + esc(t.last_status || "-") + ')</div>' +
    '<div class="actions"><button class="ghost" onclick="runTask(\'' + t.id + '\')">立即运行</button>' +
    '<button class="ghost" onclick="togTask(\'' + t.id + '\',' + (!t.enabled) + ')">' + (t.enabled ? "暂停" : "启用") + '</button>' +
    '<button class="danger" onclick="delTask(\'' + t.id + '\')">删除</button></div></div>').join("");
}
$("#btn-task-add").onclick = async () => {
  const ch = [];
  if($("#tk-desktop").checked) ch.push("desktop");
  if($("#tk-wecom").checked) ch.push("wecom");
  if($("#tk-feishu").checked) ch.push("feishu");
  if($("#tk-dingtalk").checked) ch.push("dingtalk");
  await fetch("/api/tasks", {method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({name: $("#tk-name").value, cron: $("#tk-cron").value,
      workspace: $("#tk-ws").value, prompt: $("#tk-prompt").value, push_channel: ch})});
  loadTasks();
};
window.runTask = async id => { await fetch("/api/tasks/" + id + "/run", {method:"POST"}); alert("已触发"); };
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
});
(async function init(){
  $("#workspace-input").value = localStorage.getItem("wb_ws") || "";
  $("#workspace-input").onchange = () => localStorage.setItem("wb_ws", $("#workspace-input").value);
  ["wecom","feishu","dingtalk"].forEach(k => $("#nf-" + k).value = localStorage.getItem("wb_" + k) || "");
  await loadModels(); await tree(); connect();
})();