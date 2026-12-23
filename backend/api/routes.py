import asyncio, json, time
from pathlib import Path
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from backend import config as cfg
from backend.env_probe import probe
from backend.agent.core import AgentSession
from backend.skills import manager as skills
from backend.scheduler import tasks as sch
from backend.connectors.notify import push_all
from backend.connectors import wechat_ilink as il
from backend.connectors import wechat_push as sc
from backend.scheduler import sentinel as sn
from backend import sandbox as sb
router = APIRouter(prefix="/api")
_sessions = {}
_order = []
def _register(s):
    _sessions[s.session_id] = s
    if s.session_id in _order: _order.remove(s.session_id)
    _order.append(s.session_id)
    while len(_sessions) > 30:
        victim = None
        for k in _order:
            so = _sessions.get(k)
            if so and not so.running: victim = k; break
        if not victim: break
        _order.remove(victim); _sessions.pop(victim, None)
class SkillIn(BaseModel):
    name: str; desc: str; prompt: str
class TaskIn(BaseModel):
    name: str; cron: str; workspace: str; prompt: str
    push_channel: list = ["desktop"]
    model: str = ""
    watch_dir: str = ""
    watch_pattern: str = "*"
class KeyIn(BaseModel):
    model: str; key: str
@router.get("/health")
async def health(): return {"status": "ok", "version": "1.11.2"}
@router.get("/env/probe")
async def env_probe(): return probe()
def _mask(s):
    if not s:
        return ""
    return (s[:4] + "****" + s[-4:]) if len(s) > 12 else "已设置"

@router.get("/models")
async def models():
    return {"default": cfg.default_model(),
            "items": [{"id": k, "name": v.get("name"), "configured": bool(cfg.model_api_key(k)), "masked": _mask(cfg.model_api_key(k))}
                      for k, v in cfg.models_registry().items()]}
@router.post("/config/key")
async def set_key(inp: KeyIn):
    cfg.set_model_api_key(inp.model, inp.key)
    env_name = (cfg.models_registry().get(inp.model) or {}).get("key_env", "")
    if env_name:
        for mid, r in cfg.models_registry().items():
            if r.get("key_env") == env_name and mid != inp.model:
                cfg.set_model_api_key(mid, inp.key)
    return {"ok": True}
class ModelDefaultIn(BaseModel):
    model: str

@router.post("/config/model-default")
async def set_model_default(inp: ModelDefaultIn):
    if inp.model not in cfg.models_registry():
        return {"ok": False, "error": "未知模型: %s" % inp.model}
    cfg.set_default_model(inp.model)
    return {"ok": True, "default": inp.model}

@router.websocket("/ws")
async def ws_ep(ws: WebSocket):
    await ws.accept()
    loop = asyncio.get_running_loop()
    def emit(evt, payload):
        async def _send():
            try:
                await ws.send_json({"type": evt, **payload})
            except Exception:
                pass
        try: loop.create_task(_send())
        except RuntimeError: pass
    try:
        while True:
            d = await ws.receive_json(); c = d.get("cmd")
            if c == "chat":
                sid = d.get("session_id") or ("s_%d" % int(time.time()*1000))
                s = _sessions.get(sid)
                if s is not None and s.running and s.aborted:
                    for _ in range(20):
                        await asyncio.sleep(0.25)
                        if not s.running: break
                if s is not None and s.running:
                    s.emit("agent.error", {"message": "当前会话仍有任务在执行，请等待完成，或点「✚ 新会话」后再发送。"})
                    continue
                if s is None:
                    s = AgentSession(emit, d["workspace"], d.get("model", cfg.default_model()),
                                     d.get("mode", "craft"), session_id=sid, interactive=True)
                    _register(s)
                else:
                    s.mode = d.get("mode", s.mode)
                    s.model_id = d.get("model", s.model_id)
                    try:
                        s.workspace = Path(d["workspace"]); s.workspace.mkdir(parents=True, exist_ok=True)
                    except Exception: pass
                loop.create_task(s.run(d["message"]))
            elif c == "run_plan":
                s = _sessions.get(d.get("session_id") or "")
                if s and not s.running: loop.create_task(s.run_plan(d.get("steps", [])))
            elif c == "approve":
                s = _sessions.get(d.get("session_id") or "")
                if s: s.resolve(d["approval_id"], d.get("approved", False), d.get("remember", False), d.get("full", False))
            elif c == "abort":
                s = _sessions.get(d.get("session_id") or "")
                if s: await s.abort()
    except (WebSocketDisconnect, ConnectionResetError, RuntimeError):
        pass
    except Exception:
        pass
@router.get("/sessions")
async def sessions_list():
    hdir = cfg.DATA / "history"
    out = []
    try:
        files = sorted(hdir.glob("s_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:20]
    except Exception:
        files = []
    for f in files:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            hist = d.get("history", [])
            first = next((m.get("content", "") for m in hist if m.get("role") == "user"), "")
            out.append({"sid": f.stem, "workspace": d.get("workspace", ""),
                        "model": d.get("model", ""), "preview": first[:60],
                        "count": len(hist), "mtime": int(f.stat().st_mtime)})
        except Exception:
            continue
    return {"items": out}
@router.get("/sessions/{sid}")
async def session_detail(sid: str):
    f = cfg.DATA / "history" / (sid + ".json")
    if not f.exists():
        raise HTTPException(status_code=404, detail="会话不存在")
    d = json.loads(f.read_text(encoding="utf-8"))
    from backend.agent.core import extract_json
    msgs = []
    for m in d.get("history", []):
        c = m.get("content", "")
        if m.get("role") == "user":
            msgs.append({"role": "user", "text": c})
        else:
            o = extract_json(c)
            if o and o.get("action") == "finish" and o.get("summary"):
                msgs.append({"role": "agent", "text": "✅ " + str(o.get("summary"))})
            elif o and o.get("action") == "ask" and o.get("question"):
                msgs.append({"role": "agent", "text": "❓ " + str(o.get("question"))})
    return {"sid": sid, "workspace": d.get("workspace", ""), "model": d.get("model", ""), "msgs": msgs}
@router.delete("/sessions/{sid}")
async def session_delete(sid: str):
    s = _sessions.get(sid)
    if s and s.running:
        raise HTTPException(status_code=409, detail="会话正在执行任务，请先中止再删除")
    f = cfg.DATA / "history" / (sid + ".json")
    if f.exists(): f.unlink()
    _sessions.pop(sid, None)
    if sid in _order: _order.remove(sid)
    return {"ok": True}
@router.get("/connectors/ilink/state")
async def il_state(): return il.state()
@router.post("/connectors/ilink/qrcode")
async def il_qr():
    try: return il.qrcode_new()
    except Exception as e:
        raise HTTPException(status_code=502, detail="获取二维码失败: " + str(e)[:200])
@router.get("/connectors/ilink/poll")
async def il_poll(qrcode: str):
    try: return il.qrcode_poll(qrcode)
    except Exception as e:
        raise HTTPException(status_code=502, detail="轮询失败: " + str(e)[:200])
@router.post("/connectors/ilink/test")
async def il_test():
    r = il.send_text("WorkBuddy iLink 通道测试 ✓ " + time.strftime("%Y-%m-%d %H:%M:%S"))
    if not r.get("ok"):
        raise HTTPException(status_code=400, detail=r.get("detail", "发送失败"))
    return r
@router.get("/connectors/ilink/probe")
async def il_probe(): return il.probe()

@router.delete("/connectors/ilink")
async def il_unbind():
    r = il.unbind()
    return {"ok": True, "state": il.state()}

@router.get("/sentinel/config")
async def sn_get(): return sn.state()
@router.post("/sentinel/config")
async def sn_set(inp: dict): return sn.update_config(inp)
@router.post("/sentinel/test")
async def sn_test(): return sn.test_trigger()
@router.get("/serverchan/state")
async def sc_state(): return {"configured": sc.configured()}
@router.post("/serverchan/config")
async def sc_set(inp: dict):
    sc.set_key(str(inp.get("sendkey", "")))
    return {"configured": sc.configured()}

@router.get("/sandbox/state")
async def sb_state(): return sb.state()
@router.post("/sandbox/request")
async def sb_request(inp: dict): return sb.request(str(inp.get("cmd", "")), src="web")
@router.post("/sandbox/approve")
async def sb_approve(inp: dict): return sb.approve(str(inp.get("id", "")), deny=bool(inp.get("deny")))

@router.get("/files/list")
async def files_list(path: str = "."):
    root = Path(path)
    if not root.exists() or not root.is_dir(): return {"items": [], "path": str(root)}
    items = []
    try:
        for p in sorted(root.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))[:500]:
            st = p.stat()
            items.append({"name": p.name, "is_dir": p.is_dir(),
                          "size": st.st_size if p.is_file() else None})
    except PermissionError:
        pass
    return {"items": items, "path": str(root)}
@router.get("/files/read")
async def files_read(path: str):
    p = Path(path)
    if not p.exists(): return {"text": "文件不存在"}
    if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"):
        import base64
        return {"image": base64.b64encode(p.read_bytes()).decode(), "mime": "image/" + p.suffix[1:].lower()}
    if p.suffix.lower() in (".xlsx", ".xls"):
        import pandas as pd
        df = pd.read_excel(p, sheet_name=0, nrows=50)
        return {"table": {"columns": list(df.columns), "rows": df.astype(str).values.tolist()}}
    try: return {"text": p.read_text(encoding="utf-8")[:200000]}
    except Exception: return {"text": p.read_text(encoding="gbk", errors="replace")[:200000]}
@router.get("/files/download")
async def files_download(path: str):
    return FileResponse(path, filename=Path(path).name)
@router.get("/skills")
async def get_skills(): return skills.list_skills()
@router.post("/skills")
async def post_skill(inp: SkillIn): return skills.create(inp.name, inp.desc, inp.prompt)
@router.delete("/skills/{sid}")
async def del_skill(sid: str): return {"ok": skills.delete(sid)}
@router.get("/tasks")
async def get_tasks(): return sch.list_tasks()
@router.post("/tasks")
async def add_task(inp: TaskIn):
    try:
        return sch.add_task(inp.name, inp.cron, inp.workspace, inp.prompt, inp.push_channel, inp.model, inp.watch_dir, inp.watch_pattern)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
class TaskEdit(BaseModel):
    name: str; cron: str; workspace: str; prompt: str
    model: str = ""
    watch_dir: str = ""
    watch_pattern: str = "*"
    push_channel: list = ["desktop"]
@router.put("/tasks/{tid}/edit")
async def edit_task_ep(tid: str, inp: TaskEdit):
    try:
        t = sch.edit_task(tid, name=inp.name, cron=inp.cron, workspace=inp.workspace,
                          prompt=inp.prompt, model=inp.model, push_channel=inp.push_channel, watch_dir=inp.watch_dir, watch_pattern=inp.watch_pattern)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if t is None: raise HTTPException(status_code=404, detail="任务不存在")
    return t
@router.get("/tasks/{tid}/logs")
async def task_logs(tid: str):
    return {"log": sch.recent_log(tid), "runs": sch.runs_history(tid)}
@router.put("/tasks/{tid}")
async def toggle_task(tid: str, enabled: bool): return sch.update_task(tid, enabled=enabled)
@router.delete("/tasks/{tid}")
async def del_task(tid: str): sch.delete_task(tid); return {"ok": True}
@router.post("/tasks/{tid}/run")
async def run_task(tid: str):
    asyncio.get_running_loop().create_task(sch.run_task(tid, True)); return {"ok": True}
@router.post("/notify/test")
async def notify_test(channel: str = "desktop"):
    await push_all("WorkBuddy 测试通知", "连接成功 ✓", [channel]); return {"ok": True}

# v1.5.0: 启动 iLink 收消息长轮询守护线程
il.start_poll()

# v1.6.0: 启动布防看门狗守护线程
sn.start()
