import asyncio, json, re, traceback, time
from pathlib import Path
from backend import config as cfg
from backend.agent import llm, safety
from backend.agent.executor import run_command
from backend.skills import manager as SK
SYS = """你是 WorkBuddy——运行在用户 Windows 电脑上的本地执行型智能体，你通过执行命令完成任务。
- 工作空间(文件操作默认目录，请用相对路径): {workspace}
- shell 可选: powershell | cmd | python；系统为 Windows，命令必须兼容且非交互
- 可用 Python 库: pandas openpyxl matplotlib python-docx python-pptx Pillow httpx
{skill_block}
## 输出协议：每次只输出一个 JSON 对象，不要用 markdown 包裹
{{"thought":"简短思考","action":"command","shell":"powershell","command":"...","explanation":"这条命令做什么"}}
{{"thought":"","action":"finish","summary":"最终交付总结(中文，列出产物文件路径)"}}
{{"thought":"","action":"ask","question":"需要用户补充的问题"}}
{{"thought":"","action":"save_skill","skill_name":"英文id","skill_desc":"中文描述","skill_prompt":"沉淀的可复用指令"}}
## 硬规则
1. 删除仅限工作空间内，用 Remove-Item；绝不删除工作空间外文件。
2. 命令非交互(加 -y / -Force)；一次只做一件事；失败先读输出再修正，最多重试2次。
3. 图表用 matplotlib，先设 plt.rcParams['font.sans-serif']=['Microsoft YaHei']；产物统一存 output/ 目录。
4. Excel用pandas+openpyxl；Word用python-docx；PPT用python-pptx。
5. 面向用户的说明用中文。
6. 路径一律使用正斜杠 / 写（如 output/test.py），禁用反斜杠—— 单反斜杠在JSON协议中会被当成转义符破坏路径；PowerShell完全支持正斜杠。"""
_PATH_ESC = re.compile(r'([A-Za-z0-9_.\-])\\(t|n|r|b|f)([A-Za-z0-9_.\-])')
_INV_ESC = re.compile(r'\\(?!["\\/bfnrtu])')
def extract_json(text):
    m = re.search(r"\{[\s\S]*\}", text)
    if not m: return None
    s = m.group(0)
    s = _PATH_ESC.sub(lambda mo: mo.group(1) + "\\\\" + mo.group(2) + mo.group(3), s)
    s = _INV_ESC.sub(lambda mo: "\\\\", s)
    try: return json.loads(s)
    except Exception:
        try: return json.loads(s.replace("\n","\\n").replace("\t","\\t"))
        except Exception: return None
class AgentSession:
    def __init__(self, emit, workspace, model_id, mode="craft", session_id=None, interactive=True, sandbox_dir=""):
        self.emit = emit; self.workspace = Path(workspace)
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.model_id = model_id; self.mode = mode; self.history = []
        self.steps = 0; self.running = False; self.aborted = False
        self.interactive = interactive
        self.sandbox_dir = Path(sandbox_dir) if sandbox_dir else ""
        self.approvals = {}; self._procs = []
        self.approved_once = set(); self.full_access = False
        self.session_id = session_id or ("s_%d" % int(time.time()*1000))
        self._hist_dir = cfg.DATA / "history"; self._hist_dir.mkdir(parents=True, exist_ok=True)
        _hf = self._hist_dir / (self.session_id + ".json")
        if _hf.exists():
            try:
                _d = json.loads(_hf.read_text(encoding="utf-8"))
                self.history = _d.get("history", [])[-60:]
            except Exception:
                pass
    def _sys(self):
        sk = SK.render_for_prompt()
        sb = ("\n## 已加载技能(按需遵循)\n" + sk) if sk else ""
        sys_text = SYS.format(workspace=str(self.workspace), skill_block=sb)
        try:
            if self.workspace.resolve().name.lower() == "output":
                sys_text = sys_text.replace("产物统一存 output/ 目录",
                    "产物直接存当前目录——工作空间本身已是 output 目录，严禁再创建 output 子目录")
        except Exception:
            pass
        return sys_text
    def _persist(self):
        try:
            (self._hist_dir / (self.session_id + ".json")).write_text(
                json.dumps({"workspace": str(self.workspace), "model": self.model_id,
                            "history": self.history[-60:]}, ensure_ascii=False, indent=1),
                encoding="utf-8")
        except Exception: pass
    async def abort(self):
        self.aborted = True
        for p in list(self._procs):
            try:
                import subprocess as sp
                sp.run(["taskkill", "/F", "/T", "/PID", str(p.pid)],
                       capture_output=True, timeout=10)
            except Exception: pass
        self._procs.clear()
        for aid, entry in list(self.approvals.items()):
            if entry and not entry["fut"].done():
                entry["fut"].set_result(False)
        self.approvals.clear()
        self.emit("agent.aborted", {"text": "任务已被用户中止，正在运行的命令已终止。"})
    async def _execute(self, shell, command):
        v = safety.classify(command, shell)
        if v["risk"] == "blocked":
            self.emit("cmd.done", {"code": -1, "output": "[安全拦截] " + v["reason"], "command": command})
            return "[安全拦截] " + v["reason"]
        w = safety.check_workspace(command, shell, (getattr(self, "sandbox_dir", "") or self.workspace))
        if not w["ok"]:
            r = "[沙盒拦截] %s: %s" % (w["reason"], w["path"])
            self.emit("cmd.done", {"code": -1, "output": r, "command": command}); return r
        _appr = (v["risk"] == "high" and cfg.get("safety.require_approval_high", True)
                and not self.full_access and command not in self.approved_once)
        if _appr and not self.interactive and getattr(self, "sandbox_dir", ""):
            # v1.9.7 任务级沙箱: 命令已按sandbox_dir过边界校验且非blocked, 高危词表放行+审计;
            # BLACKLIST在blocked分支仍拦截, 沙箱目录外的敏感区被紧边界天然排除
            import datetime as _dt, os as _os
            _aud = {"ts": _dt.datetime.now().isoformat(timespec="seconds"),
                    "session": self.session_id, "command": command[:300]}
            try:
                _os.makedirs("data", exist_ok=True)
                with open(_os.path.join("data", "sandbox_audit.jsonl"), "a", encoding="utf-8") as _f:
                    _f.write(json.dumps(_aud, ensure_ascii=False) + chr(10))
            except Exception:
                pass
            _deny = ""
            if re.search(r"\b(remove-item|erase|rd|rmdir|rmtree|unlink|clear-content|truncate|del)\b", command, re.I):
                _deny = "显式删除类命令不在沙箱自动放行范围(防误删双保险)"
            else:
                _sbx = str(getattr(self, "sandbox_dir", "") or "")
                if _sbx:
                    _root = str(Path(_sbx).resolve()).lower().rstrip("\\")
                    for _t in re.findall(r'[a-z]:[\\/][^\s]+', command, re.I):
                        try:
                            _tp = str(Path(_t).resolve()).lower().rstrip("\\")
                        except Exception:
                            continue
                        if not _tp.startswith(_root):
                            _deny = "路径越出沙箱: " + _t
                            break
            if _deny:
                r = "[沙箱拦截] " + _deny + "；定时任务仅可在沙箱目录内移动/创建文件, 删除类操作需人工执行"
                self.emit("cmd.done", {"code": -1, "output": r, "command": command[:200]})
                return r
            _appr = False
        if _appr:
            if not self.interactive:
                r = "[高危命令已自动拒绝] 定时任务无法人工审批；请调整任务指令避开删除/安装类命令，或在网页端手动执行该步骤。"
                self.emit("cmd.done", {"code": -1, "output": r, "command": command})
                return r
            aid = "apr_%d" % self.steps
            fut = asyncio.get_running_loop().create_future()
            self.approvals[aid] = {"fut": fut, "cmd": command}
            self.emit("approval_required", {"approval_id": aid, "command": command,
                                            "shell": shell, "reason": v["reason"]})
            try:
                ok = await asyncio.wait_for(fut, 600)
            except asyncio.TimeoutError:
                ok = False
            finally:
                self.approvals.pop(aid, None)
            if not ok:
                self.emit("cmd.done", {"code": -1, "output": "[用户拒绝执行]", "command": command})
                return "[用户拒绝执行]"
        if self.aborted: return "[任务已中止]"
        self.emit("cmd.start", {"command": command, "shell": shell})
        loop = asyncio.get_running_loop(); to = cfg.get("agent.cmd_timeout", 180)
        holder = []
        res = await loop.run_in_executor(None, lambda: run_command(shell, command, str(self.workspace), to, holder))
        self._procs.clear()
        out = res.output[-4000:] or "(无输出)"
        if res.timed_out: out += "\n[超时%d秒已终止]" % to
        if self.aborted: out += "\n[任务中止]"
        self.emit("cmd.output", {"chunk": out})
        self.emit("cmd.done", {"code": res.code, "duration": res.duration, "command": command})
        return "exit_code=%d\n%s" % (res.code, res.output[-6000:] or "(无输出)")
    def resolve(self, aid, ok, remember=False, full=False):
        if full: self.full_access = True
        entry = self.approvals.get(aid)
        if not entry: return
        if ok and remember: self.approved_once.add(entry["cmd"])
        if not entry["fut"].done(): entry["fut"].set_result(ok)
    async def run(self, text):
        self.running = True; self.aborted = False; self.steps = 0
        try:
            if self.mode == "ask": await self._ask(text)
            elif self.mode == "plan": await self._plan(text)
            else:
                self.history.append({"role": "user", "content": text}); await self._loop()
        except llm.LLMError as e:
            self.emit("agent.error", {"message": str(e)})
        except Exception as e:
            self.emit("agent.error", {"message": "%s\n%s" % (e, traceback.format_exc()[-600:])})
        finally:
            self.running = False; self._persist(); self.emit("agent.idle", {})
    async def _ask(self, text):
        self.history.append({"role": "user", "content": text})
        msgs = [{"role": "system", "content": self._sys()}] + self.history[-20:]
        rep = await llm.chat_stream(msgs, self.model_id, on_delta=lambda p: self.emit("agent.delta", {"text": p}),
                                    cancel_check=lambda: self.aborted)
        if self.aborted: return
        self.history.append({"role": "assistant", "content": rep})
        self.emit("agent.final", {"text": rep})
    async def _plan(self, text):
        self.history.append({"role": "user", "content": text})
        pp = ('为以下任务制定执行计划，只输出JSON：{"thought":"","steps":[{"title":"步骤名","shell":"powershell",'
              '"command":"完整命令","explanation":"说明"}],"summary":"一句话概括"}。任务：' + text)
        msgs = [{"role": "system", "content": self._sys()}] + self.history[-20:-1] + [{"role": "user", "content": pp}]
        raw = await llm.chat_stream(msgs, self.model_id, cancel_check=lambda: self.aborted)
        if self.aborted: return
        p = extract_json(raw) or {}
        self.emit("plan.ready", {"steps": p.get("steps", []), "summary": p.get("summary", "")})
    async def run_plan(self, steps):
        self.mode = "craft"
        self.history.append({"role": "user", "content": "我已确认以下计划，开始执行：\n" + json.dumps(steps, ensure_ascii=False)})
        await self._loop()
    async def _loop(self):
        mx = cfg.get("agent.max_steps", 30); note = ""
        while self.steps < mx and not self.aborted:
            msgs = [{"role": "system", "content": self._sys()}] + self.history[-24:]
            if note: msgs.append({"role": "user", "content": note}); note = ""
            self.emit("agent.thinking", {"step": self.steps + 1})
            raw = await llm.chat_stream(msgs, self.model_id, cancel_check=lambda: self.aborted)
            if self.aborted: return
            o = extract_json(raw); self.history.append({"role": "assistant", "content": raw[:3000]})
            if not o:
                note = "输出不是合法JSON协议，请严格按协议重新输出一个JSON对象。"; continue
            a = o.get("action", "command")
            if a == "finish":
                self.emit("agent.final", {"text": o.get("summary", "任务完成")}); return
            if a == "ask":
                self.emit("agent.ask", {"question": o.get("question", "")}); return
            if a == "save_skill":
                SK.create(o.get("skill_name","skill"), o.get("skill_desc",""), o.get("skill_prompt",""))
                self.emit("skill.saved", {"name": o.get("skill_name")})
                note = "技能已保存。请继续任务或 finish。"; continue
            if not o.get("command"):
                note = "command为空，请重新输出。"; continue
            self.steps += 1
            self.emit("step.begin", {"idx": self.steps, "explanation": o.get("explanation", "")})
            obs = await self._execute(o.get("shell", "powershell"), o["command"])
            self._persist()
            note = "命令执行结果：\n%s\n\n请继续输出下一个JSON；若任务已完成请 finish。" % obs
        if not self.aborted:
            self.emit("agent.final", {"text": "已达最大步数(%d)，任务结束。" % mx})