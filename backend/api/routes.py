import asyncio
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
router = APIRouter(prefix="/api")
_state = {"session": None}
class SkillIn(BaseModel):
    name: str; desc: str; prompt: str
class TaskIn(BaseModel):
    name: str; cron: str; workspace: str; prompt: str
    push_channel: list = ["desktop"]
class KeyIn(BaseModel):
    model: str; key: str
@router.get("/health")
async def health(): return {"status": "ok", "version": "1.1.1"}
@router.get("/env/probe")
async def env_probe(): return probe()
@router.get("/models")
async def models():
    return {"default": cfg.default_model(),
            "items": [{"id": k, "name": v.get("name"), "configured": bool(cfg.model_api_key(k))}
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
                s = AgentSession(emit, d["workspace"], d.get("model", cfg.default_model()), d.get("mode", "craft"))
                _state["session"] = s
                loop.create_task(s.run(d["message"]))
            elif c == "run_plan":
                s = _state["session"]
                if s: loop.create_task(s.run_plan(d.get("steps", [])))
            elif c == "approve":
                s = _state["session"]
                if s: s.resolve(d["approval_id"], d.get("approved", False), d.get("remember", False), d.get("full", False))
            elif c == "abort":
                s = _state["session"]
                if s: await s.abort()
    except (WebSocketDisconnect, ConnectionResetError, RuntimeError):
        pass
    except Exception:
        pass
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
        return sch.add_task(inp.name, inp.cron, inp.workspace, inp.prompt, inp.push_channel, inp.model)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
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