import json, asyncio
from datetime import datetime
from pathlib import Path
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from backend import config as cfg
TF = cfg.DATA / "tasks" / "tasks.json"
LOG = cfg.DATA / "tasks" / "logs"; LOG.mkdir(parents=True, exist_ok=True)
scheduler = AsyncIOScheduler(timezone="Asia/Shanghai")
def _load():
    if TF.exists(): return json.loads(TF.read_text(encoding="utf-8"))
    return []
def _save(ts):
    TF.parent.mkdir(parents=True, exist_ok=True)
    TF.write_text(json.dumps(ts, ensure_ascii=False, indent=2), encoding="utf-8")
def list_tasks(): return _load()
def add_task(name, cron, workspace, prompt, push=None):
    t = {"id": "task_%d" % int(datetime.now().timestamp()), "name": name, "cron": cron,
         "workspace": workspace, "prompt": prompt, "push_channel": push or ["desktop"],
         "enabled": True, "last_run": None, "last_status": None}
    ts = _load(); ts.append(t); _save(ts); _sched(t); return t
def update_task(tid, **kw):
    ts = _load()
    for t in ts:
        if t["id"] == tid:
            t.update(kw); _save(ts); _resched(t); return t
    return None
def delete_task(tid):
    _save([t for t in _load() if t["id"] != tid])
    if scheduler.get_job(tid): scheduler.remove_job(tid)
def _resched(t):
    if scheduler.get_job(t["id"]): scheduler.remove_job(t["id"])
    _sched(t)
def _sched(t):
    if not t.get("enabled"): return
    scheduler.add_job(run_task, CronTrigger.from_crontab(t["cron"], timezone="Asia/Shanghai"),
                      args=[t["id"]], id=t["id"], max_instances=1, coalesce=True)
async def run_task(tid, manual=True):
    from backend.agent.core import AgentSession
    from backend.connectors.notify import push_all
    t = next((x for x in _load() if x["id"] == tid), None)
    if not t: return
    ws = Path(t["workspace"]); ws.mkdir(parents=True, exist_ok=True)
    logs = []
    def emit(e, p): logs.append("[%s] %s" % (e, json.dumps(p, ensure_ascii=False)[:400]))
    s = AgentSession(emit, ws, cfg.default_model(), "craft")
    await s.run(t["prompt"])
    aborted = any(l.startswith("[agent.aborted]") for l in logs)
    ok = any(l.startswith("[agent.final]") for l in logs) and not aborted
    status = "aborted" if aborted else ("success" if ok else "check_log")
    f = LOG / ("%s_%s.log" % (tid, datetime.now().strftime("%Y%m%d_%H%M%S")))
    f.write_text("\n".join(logs), encoding="utf-8")
    update_task(tid, last_run=datetime.now().isoformat(timespec="seconds"), last_status=status)
    tail = "完成 ✓" if ok else ("已被中止" if aborted else "异常结束，查日志: %s" % f)
    await push_all("WorkBuddy 定时任务【%s】" % t["name"], tail, t.get("push_channel", ["desktop"]))
def start(): scheduler.start()
def shutdown():
    if scheduler.running: scheduler.shutdown(wait=False)