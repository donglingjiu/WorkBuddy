"""命令沙箱 + 审批流 (v1.8.0, 对标官方 5.12 「放行命令进独立沙箱执行」)
风险分级: forbidden(禁止清单, 批准也不执行) / high(需审批, TTL 10分钟) / safe(直接执行)
边界: 仅本人设备自用; MVP 请求者=审批人; subprocess timeout/输出截断; cwd=仓库根
注意: _run 为阻塞执行(最长30s), 会短暂占用 ilink 轮询线程 — MVP 接受
"""
import json, os, re, subprocess, threading, time
from pathlib import Path
from backend import config as cfg

STORE = cfg.DATA / "approvals.json"
CWD = Path(__file__).resolve().parents[1]
_LOCK = threading.RLock()
APPROVE_TTL = 600
TIMEOUT = 30
OUT_CAP = 3500
FORBIDDEN_PAT = [r"format\s+\w", r"diskpart", r"shutdown", r"logoff", r"cipher\s+/w",
                 r"vssadmin", r"bcdedit", r"reg\s+delete", r"rd\s+/s", r"rmdir\s+/s",
                 r"del\s+/(f|s|q)", r"remove-item[^|]*-recurse", r"rm\s+-rf", r"mkfs", r"dd\s+if=", r"^format\b"]
HIGH_PAT = [r"^del\s", r"^rd\s", r"^rmdir", r"remove-item", r"^rm\s", r"^reg\s", r"setx",
            r"start-process", r"taskkill", r"attrib\s", r"^move\s", r"^ren\s", r"new-item",
            r"invoke-(web)?request", r"curl\s.*(-o|--output|>)", r"powershell.*-enc",
            r"certutil", r"bitsadmin", r"schtasks", r"net\s+(user|localgroup)", r"sc\s+(delete|config)", r"wmic\s"]

def _log(cmd, r):
    try:
        out = (r.get("output") or "")[:80].replace(chr(10), " | ")
        print("[sandbox %s] rc=%s %s → %s" % (time.strftime("%m-%d %H:%M:%S"), r.get("rc"), cmd[:60], out), flush=True)
    except Exception:
        pass

def _load():
    try: return json.loads(STORE.read_text(encoding="utf-8"))
    except Exception: return {"approvals": []}

def _save(d):
    with _LOCK:
        STORE.parent.mkdir(parents=True, exist_ok=True)
        STORE.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")

def _dec(b):
    if not b: return ""
    for enc in ("utf-8", "gbk"):
        try: return b.decode(enc)
        except Exception: pass
    return b.decode("utf-8", "replace")

def classify(cmd):
    c = (cmd or "").lower()
    for p in FORBIDDEN_PAT:
        if re.search(p, c): return "forbidden", p
    for p in HIGH_PAT:
        if re.search(p, c): return "high", p
    return "safe", None

def _run(cmd):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, timeout=TIMEOUT, cwd=str(CWD))
        out = (_dec(p.stdout) + chr(10) + _dec(p.stderr)).strip()
        return {"rc": p.returncode, "output": out[:OUT_CAP]}
    except subprocess.TimeoutExpired:
        return {"rc": -1, "output": "超时(%ds)已终止" % TIMEOUT}
    except Exception as e:
        return {"rc": -1, "output": repr(e)[:200]}

def request(cmd, src="web"):
    cmd = (cmd or "").strip()
    if not cmd: return {"ok": False, "detail": "命令为空"}
    level, pat = classify(cmd)
    if level == "forbidden":
        return {"ok": False, "mode": "forbidden", "detail": "命中禁止规则 %s (即使批准也不执行)" % pat}
    if level == "safe":
        r = _run(cmd); _log(cmd, r)
        r.update({"ok": True, "mode": "direct"}); return r
    with _LOCK:
        d = _load()
        aid = os.urandom(3).hex()
        d["approvals"] = [a for a in (d.get("approvals") or []) if a.get("status") == "pending"]
        d["approvals"].append({"id": aid, "cmd": cmd, "ts": time.time(), "status": "pending", "src": src})
        _save(d)
    try:
        from backend.connectors import wechat_ilink as il
        s = il.state()
        if s.get("bound") and not s.get("expired"):
            pass  # v1.8.2: 审批卡统一由 handler 发送, 模块级重复推送移除(省额度)
    except Exception:
        pass
    return {"ok": True, "mode": "need_approval", "id": aid, "cmd": cmd}

def approve(aid, deny=False):
    cmd = None
    with _LOCK:
        d = _load()
        for a in d.get("approvals") or []:
            if a.get("id") == aid and a.get("status") == "pending":
                if time.time() - a.get("ts", 0) > APPROVE_TTL:
                    a["status"] = "expired"; _save(d)
                    return {"ok": False, "detail": "审批单已过期(>10分钟), 请重新发起"}
                if deny:
                    a["status"] = "denied"; a["done_ts"] = time.time(); _save(d)
                    return {"ok": True, "detail": "已拒绝"}
                a["status"] = "approved"; a["done_ts"] = time.time(); _save(d)
                cmd = a.get("cmd"); break
        if cmd is None:
            return {"ok": False, "detail": "未找到待审批单 %s" % aid}
    r = _run(cmd); _log(cmd, r)
    r.update({"ok": True, "id": aid, "detail": "已批准并执行"}); return r

def state():
    with _LOCK:
        d = _load()
        now = time.time(); pend = []; hist = []; dirty = False
        for a in d.get("approvals") or []:
            if a.get("status") == "pending" and now - a.get("ts", 0) > APPROVE_TTL:
                a["status"] = "expired"; dirty = True
            (pend if a.get("status") == "pending" else hist).append(a)
        if dirty: _save(d)
        return {"pending": pend[:8], "recent": hist[-5:],
                "rules": {"forbidden": len(FORBIDDEN_PAT), "high": len(HIGH_PAT),
                          "timeout_s": TIMEOUT, "ttl_min": APPROVE_TTL // 60, "cwd": str(CWD)}}