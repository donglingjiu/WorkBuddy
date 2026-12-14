import fnmatch
import time
import os
import re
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
def next_run(tid):
    try:
        job = scheduler.get_job(tid)
        if job and job.next_run_time:
            return job.next_run_time.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        pass
    return None
def list_tasks():
    out = []
    for t in _load():
        t2 = dict(t)
        t2["model"] = t.get("model") or ""
        _eff = t2["model"] or cfg.default_model()
        t2["model_effective"] = (cfg.models_registry().get(_eff) or {}).get("name", _eff)
        t2["next_run"] = next_run(t["id"])
        out.append(t2)
    return out
def add_task(name, cron, workspace, prompt, push=None, model="", watch_dir="", watch_pattern="*"):
    errors = []
    if not name or not name.strip(): errors.append("任务名不能为空")
    if not prompt or not prompt.strip(): errors.append("任务指令不能为空")
    if not workspace or not workspace.strip(): errors.append("工作空间不能为空")
    if errors: raise ValueError("；".join(errors))
    cron = cron.strip()
    try:
        CronTrigger.from_crontab(cron, timezone="Asia/Shanghai")
    except Exception:
        raise ValueError("Cron 表达式无效: %s （格式: 分 时 日 月 周，示例 */10 * * * * 表示每10分钟）" % cron)
    t = {"id": "task_%d" % int(datetime.now().timestamp()), "name": name.strip(), "cron": cron,
         "workspace": workspace.strip(), "prompt": prompt.strip(),
         "model": (model or "").strip(), "push_channel": push or ["desktop"],
         "watch_dir": (watch_dir or "").strip(),
         "watch_pattern": (watch_pattern or "*").strip() or "*",
         "enabled": True, "last_run": None, "last_status": None, "last_message": None}
    ts = _load(); ts.append(t); _save(ts); _sched(t); return t
def update_task(tid, **kw):
    if "cron" in kw:
        CronTrigger.from_crontab(kw["cron"], timezone="Asia/Shanghai")  # v1.9.0: 更新路径同样校验, 失败抛给调用方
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
    try:
        scheduler.add_job(run_task, CronTrigger.from_crontab(t["cron"], timezone="Asia/Shanghai"),
                          args=[t["id"]], id=t["id"], max_instances=1, coalesce=True)
    except Exception:
        pass
def _strip_sig(line):
    # v1.9.3: 剥离 [agent.final]/[agent.error] 前缀; JSON则提取text
    if not line:
        return line
    for _pfx in ("[agent.final]", "[agent.error]"):
        if line.startswith(_pfx):
            line = line[len(_pfx):].strip()
            break
    try:
        _j = json.loads(line)
        if isinstance(_j, dict) and _j.get("text"):
            return str(_j["text"])
    except Exception:
        pass
    _m = re.search(r'"text"\s*:\s*"((?:[^"\\]|\\.)*)"', line)
    if _m:
        try:
            return json.loads('"' + _m.group(1) + '"')
        except Exception:
            return _m.group(1)
    return line

def _brief(line):
    try:
        d = json.loads(line.split("] ", 1)[1])
        return (d.get("text") or d.get("message") or d.get("summary") or "").replace(chr(92) + "n", chr(10))[:200]
    except Exception:
        try:
            return (_strip_sig(line.split("] ", 1)[1]) or "").replace(chr(92) + "n", chr(10))[:200]
        except Exception:
            return line.replace(chr(92) + "n", chr(10))[:200]
def recent_log(tid, limit=8000):
    try:
        files = sorted(LOG.glob(tid + "_*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    except Exception:
        return "（读取日志目录异常）"
    if not files: return "（暂无运行日志，先点「立即运行」生成一次）"
    return files[0].read_text(encoding="utf-8", errors="replace")[-limit:]
async def run_task(tid, manual=True, via_watch=False):
    from backend.agent.core import AgentSession
    from backend.connectors.notify import push_all
    t = next((x for x in _load() if x["id"] == tid), None)
    if not t: return
    ws = Path(t["workspace"]); ws.mkdir(parents=True, exist_ok=True)
    mid = t.get("model") or cfg.default_model()
    logs = []
    def emit(e, p): logs.append("[%s] %s" % (e, json.dumps(p, ensure_ascii=False)[:1200]))
    s = AgentSession(emit, ws, mid, "craft", interactive=False, sandbox_dir=t.get("sandbox_dir") or "")
    await s.run(t["prompt"])
    aborted = any(l.startswith("[agent.aborted]") for l in logs)
    err = next((l for l in logs if l.startswith("[agent.error]")), None)
    fin = next((l for l in logs if l.startswith("[agent.final]")), None)
    anyfail = any(int(m.group(1)) != 0 for l in logs if l.startswith("[cmd.done]") for m in [re.search(r'"code"\s*:\s*(-?\d+)', l)] if m)
    blocked = any(("[cmd.done]" in l and '"code": -1' in l) for l in logs)
    ok = bool(fin) and not aborted and not blocked and not anyfail
    status = "aborted" if aborted else ("success" if ok else ("blocked" if blocked else ("partial" if anyfail else "check_log")))
    if ok: message = _brief(_strip_sig(fin))
    elif aborted: message = "任务被用户中止"
    elif blocked and fin: message = "完成△ 部分命令被安全策略拦截: " + _brief(_strip_sig(fin))
    elif anyfail and fin: message = "完成△ 部分命令执行失败: " + _brief(_strip_sig(fin))
    elif err: message = "失败: " + _brief(_strip_sig(err))
    else: message = "未捕获完成信号，查看日志"
    f = LOG / ("%s_%s.log" % (tid, datetime.now().strftime("%Y%m%d_%H%M%S")))
    f.write_text("\n".join(logs), encoding="utf-8")
    update_task(tid, last_run=datetime.now().isoformat(timespec="seconds"),
                last_status=status, last_message=message)
    tail = "完成 ✓ %s" % message if ok else ("已被中止" if aborted else message)
    await push_all("WorkBuddy 定时任务【%s】" % t["name"], tail, (t.get("push_channel", ["desktop"]) if not via_watch else [c for c in t.get("push_channel", ["desktop"]) if c != "wechat"]))
def edit_task(tid, **kw):
    ts = _load()
    for t in ts:
        if t["id"] == tid:
            if "cron" in kw:
                cron = (kw["cron"] or "").strip()
                try:
                    CronTrigger.from_crontab(cron, timezone="Asia/Shanghai")
                except Exception:
                    raise ValueError("Cron 表达式无效: %s （格式: 分 时 日 月 周）" % cron)
                kw["cron"] = cron
            for f in ("name", "prompt", "workspace"):
                if f in kw and not (kw[f] or "").strip():
                    raise ValueError("%s 不能为空" % f)
                if f in kw: kw[f] = kw[f].strip()
            t.update(kw); _save(ts); _resched(t); return t
    return None

def runs_history(tid, limit=20):
    try:
        files = sorted(LOG.glob(tid + "_*.log"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
    except Exception:
        return []
    out = []
    for f in files:
        stem = f.stem[len(tid) + 1:] if f.stem.startswith(tid + "_") else f.stem
        try:
            ts = datetime.strptime(stem, "%Y%m%d_%H%M%S").strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            ts = stem
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except Exception:
            lines = []
        aborted = any(l.startswith("[agent.aborted]") for l in lines)
        err = next((l for l in lines if l.startswith("[agent.error]")), None)
        fin = next((l for l in lines if l.startswith("[agent.final]")), None)
        anyfail = any(int(m.group(1)) != 0 for l in lines if l.startswith("[cmd.done]") for m in [re.search(r'"code"\s*:\s*(-?\d+)', l)] if m)
        blocked = any(("[cmd.done]" in l and '"code": -1' in l) for l in lines)
        ok = bool(fin) and not aborted and not blocked and not anyfail
        status = "aborted" if aborted else ("success" if ok else ("blocked" if blocked else ("partial" if anyfail else "check_log")))
        if ok: message = _brief(_strip_sig(fin))
        elif aborted: message = "任务被用户中止"
        elif blocked and fin: message = "完成△ 部分命令被安全策略拦截: " + _brief(_strip_sig(fin))
        elif anyfail and fin: message = "完成△ 部分命令执行失败: " + _brief(_strip_sig(fin))
        elif err: message = "失败: " + _brief(_strip_sig(err))
        else: message = "未捕获完成信号"
        cmds = sum(1 for l in lines if l.startswith("[cmd.done]"))
        out.append({"time": ts, "status": status, "message": message, "cmds": cmds})
    return out

def start():
    scheduler.start()
    for t in _load():
        _sched(t)
    scheduler.add_job(_watch_tick, "interval", seconds=30, id="_watch", max_instances=1, coalesce=True)
    scheduler.add_job(_trash_gc_tick, "interval", hours=1, id="_trashgc", max_instances=1, coalesce=True)
    print("[trash-gc] 净化已注册(每小时: 超龄48h删 + 总量2GB封顶)")
    print("[watch] 任务级监控已注册(30秒节拍, 首扫建基线不触发)")
def shutdown():
    if scheduler.running: scheduler.shutdown(wait=False)

# v1.10.0: 任务级 file-watch 触发器 (30秒轮询 / 90秒写完年龄 / 基线去重 / 运行锁)
_WATCH_BASELINE = {}
_WATCH_INFLIGHT = set()
_WATCH_LAST_FIRE = {}
_WATCH_COOLDOWN_MIN = 60  # watch触发冷静期(分钟): 期内跳过但基线照记, 文件由cron/下次触发集中处理


async def _watch_run(tid):
    try:
        await run_task(tid, False, True)
    except Exception as e:
        print("[watch] run_task", tid, "异常:", e)
    finally:
        _WATCH_INFLIGHT.discard(tid)


async def _watch_tick():
    try:
        for t in _load():
            wd = (t.get("watch_dir") or "").strip()
            if not wd or not t.get("enabled") or not os.path.isdir(wd):
                continue
            pat = (t.get("watch_pattern") or "*").strip() or "*"
            try:
                cur = {n for n in os.listdir(wd) if fnmatch.fnmatch(n, pat) and os.path.isfile(os.path.join(wd, n))}
            except Exception:
                continue
            aged = {n for n in cur if (time.time() - os.path.getmtime(os.path.join(wd, n))) > 90}
            prev = _WATCH_BASELINE.get(t["id"])
            if prev is None:
                _WATCH_BASELINE[t["id"]] = aged
                continue
            new = aged - prev
            _WATCH_BASELINE[t["id"]] = aged
            if new and t["id"] not in _WATCH_INFLIGHT:
                _now = time.time()
                if _now - _WATCH_LAST_FIRE.get(t["id"], 0) < _WATCH_COOLDOWN_MIN * 60:
                    print("[watch]", t.get("name"), "冷静期内, 合并到下次触发")
                    continue
                _WATCH_LAST_FIRE[t["id"]] = _now
                _WATCH_INFLIGHT.add(t["id"])
                print("[watch]", wd, "新文件", len(new), "个 -> 触发任务", t.get("name"))
                asyncio.create_task(_watch_run(t["id"]))
    except Exception as e:
        print("[watch] tick 异常:", e)


# v1.10.1: _trash 自动净化 GC (每小时; 超龄删 + 总量上限从旧删起)
_TRASH_DIR = os.path.join(os.path.expanduser("~"), "_trash")
_TRASH_MAX_AGE_H = 48
_TRASH_MAX_GB = 2.0

def _trash_gc_tick():
    try:
        if not os.path.isdir(_TRASH_DIR):
            return
        now = time.time()
        cap = int(_TRASH_MAX_GB * 1024 * 1024 * 1024)
        entries = []
        total = 0
        for n in os.listdir(_TRASH_DIR):
            fp = os.path.join(_TRASH_DIR, n)
            try:
                if not os.path.isfile(fp):
                    continue
                st = os.stat(fp)
                entries.append((st.st_mtime, st.st_size, fp))
                total += st.st_size
            except Exception:
                continue
        killed = 0
        freed = 0
        for mt, sz, fp in entries:
            if now - mt > _TRASH_MAX_AGE_H * 3600 and os.path.exists(fp):
                try:
                    os.remove(fp); killed += 1; freed += sz; total -= sz
                except Exception:
                    pass
        if total > cap:
            for mt, sz, fp in sorted(entries):
                if total <= cap:
                    break
                if os.path.exists(fp):
                    try:
                        os.remove(fp); killed += 1; freed += sz; total -= sz
                    except Exception:
                        pass
        if killed:
            print("[trash-gc] 清理 %d 个, 释放 %.1f MB, 剩余 %.2f GB" % (killed, freed / 1048576.0, total / 1073741824.0))
    except Exception as e:
        print("[trash-gc] 异常:", e)
