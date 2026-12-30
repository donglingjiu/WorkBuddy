"""夜间布防看门狗 (P1-d) — v1.6.0
场景: 布防时间窗内(默认18:00-08:00, 支持跨午夜)检测到本机键鼠活动
  → 摄像头抓拍 + 监控目录文件快照diff → 微信推送(iLink优先/Server酱兜底)
合规边界: 仅限本人设备、本人布防、自己监控自己; 默认关闭, 显式启用
技术: ctypes GetLastInputInfo(键鼠空闲) / opencv(抓拍) / os.walk快照diff
"""
import ctypes, json, os, threading, time
from pathlib import Path
from backend import config as cfg
from backend.connectors import wechat_ilink as il
from backend.connectors import wechat_push as sc
from backend.connectors.notify import desktop_notify

STORE = cfg.DATA / "sentinel.json"
SNAP = cfg.DATA / "sentinel_snap.json"
CAPDIR = cfg.DATA / "captures"
_LOCK = threading.RLock()
_STARTED = False
DEFAULTS = {"enabled": False, "start_hour": 18, "end_hour": 8, "camera": True,
            "watch_dirs": [], "cooldown_min": 10, "max_per_night": 5}
SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", "$RECYCLE.BIN", "AppData", "Application Data", "Cookies", "Recent", "Cache", "Caches", "Temp"}
MAX_FILES = 8000

def _log(m):
    print("[sentinel %s] %s" % (time.strftime("%m-%d %H:%M:%S"), m), flush=True)

def _cfg():
    try: c = {**DEFAULTS, **json.loads(STORE.read_text(encoding="utf-8"))}
    except Exception: c = dict(DEFAULTS)
    if SNAP.exists():
        try:
            s = json.loads(SNAP.read_text(encoding="utf-8"))
            c["_snap"] = s.get("files") or {}; c["_snap_dirs"] = s.get("dirs") or []
        except Exception:
            c["_snap"] = c.get("_snap") or {}; c["_snap_dirs"] = c.get("_snap_dirs") or []
    c.setdefault("_snap", {}); c.setdefault("_snap_dirs", [])
    return c

def _save(c):
    with _LOCK:
        snap = {"dirs": c.pop("_snap_dirs", []) or [], "files": c.pop("_snap", {}) or {}}
        STORE.parent.mkdir(parents=True, exist_ok=True)
        STORE.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")
        SNAP.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")

def _in_window(c):
    h = time.localtime().tm_hour
    s, e = int(c["start_hour"]) % 24, int(c["end_hour"]) % 24
    if s == e: return False
    return (h >= s and h < e) if s < e else (h >= s or h < e)

class _LII(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

def idle_seconds():
    if os.name != "nt": return None
    try:
        lii = _LII(); lii.cbSize = ctypes.sizeof(_LII)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)): return None
        tick = ctypes.windll.kernel32.GetTickCount64() & 0xFFFFFFFF
        return ((tick - lii.dwTime) & 0xFFFFFFFF) / 1000.0
    except Exception:
        return None

def capture():
    try:
        import cv2
    except Exception:
        return None, "未安装 opencv-python"
    try:
        cam = cv2.VideoCapture(0)
        ok, frame = cam.read()
        cam.release()
        if not ok: return None, "摄像头读取失败(占用/权限/无设备)"
        CAPDIR.mkdir(parents=True, exist_ok=True)
        p = CAPDIR / (time.strftime("%Y%m%d_%H%M%S") + ".jpg")
        cv2.imwrite(str(p), frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
        return str(p), None
    except Exception as e:
        return None, repr(e)[:120]

def snapshot(dirs):
    snap = {}
    for d in dirs or []:
        base = Path(d)
        if not base.is_dir(): continue
        n = 0
        for root, ds, fs in os.walk(base):
            ds[:] = [x for x in ds if x not in SKIP and not x.startswith(".")]
            for f in fs:
                p = os.path.join(root, f)
                try:
                    st = os.stat(p)
                    snap[p] = [int(st.st_mtime), st.st_size]
                except Exception: pass
                n += 1
            if n > MAX_FILES: break
    return snap

def diff(snap, old):
    adds = [p for p in snap if p not in old]
    dels = [p for p in old if p not in snap]
    mods = [p for p in snap if p in old and (snap[p][1] != old[p][1] or abs(snap[p][0] - old[p][0]) > 60)]
    return adds, mods, dels

def _fmt(names, tag, limit=6):
    if not names: return ""
    lines = ["%s %d 项:" % (tag, len(names))]
    lines += ["  " + p[-90:] for p in names[:limit]]
    if len(names) > limit: lines.append("  …等 %d 项" % len(names))
    return "\n".join(lines)

def _push(title, desp):
    r1 = il.send_text((title + "\n" + desp).strip()[:1800])
    if r1.get("ok"): return {"via": "ilink", "detail": r1.get("detail")}
    r2 = sc.send(title[:32], desp[:2800])
    if r2.get("ok"): return {"via": "serverchan", "detail": r2.get("detail")}
    try:
        desktop_notify(title[:80], desp[:800]); return {"via": "desktop", "ilink": r1.get("detail"), "serverchan": r2.get("detail")}
    except Exception:
        return {"via": "none", "ilink": r1.get("detail"), "serverchan": r2.get("detail")}

def trigger(force=False):
    c = _cfg()
    dirs = c.get("watch_dirs") or []
    now = time.strftime("%H:%M:%S")
    idle = idle_seconds()
    snap = snapshot(dirs)
    with _LOCK:
        old = c.get("_snap") or {}
    adds, mods, dels = diff(snap, old)
    baseline = ""
    if not old and snap:
        adds, mods, dels = [], [], []
        baseline = "首次运行: 已建立基线快照(%d 个文件), 本次不计变更\n" % len(snap)
    cap, cerr = (None, None)
    if c.get("camera"):
        cap, cerr = capture()
    _cleanup_captures()
    parts = ["🚨 WorkBuddy 布防触发 %s" % now,
             "键鼠活动: %s" % ("%.0f 秒前有输入" % idle if idle is not None else "未知(非Windows)"),
             "📷 抓拍: %s" % (cap if cap else ("失败: %s" % cerr if c.get("camera") else "未启用"))]
    ch = (_fmt(adds, "➕新增") + "\n" + _fmt(mods, "✏️修改") + "\n" + _fmt(dels, "❌删除")).strip()
    parts.append("📁 文件变更:\n" + baseline + (ch if ch else "无变更"))
    pr = _push(parts[0], "\n".join(parts[1:]))
    img_r = None
    if cap and pr.get("via") == "ilink":
        img_r = il.send_image(cap)
        _log("图片直推: ok=%s %s" % (img_r.get("ok"), img_r.get("detail", "")))
    with _LOCK:
        c2 = _cfg()
        c2["_snap"] = snap
        if force: c2["_last_test"] = now
        _save(c2)
    _log("触发: idle=%s 抓拍=%s 变更 +%d/~%d/-%d → %s" % (
        ("%.0fs" % idle) if idle is not None else "?",
        "OK" if cap else ("失败" if c.get("camera") else "关"),
        len(adds), len(mods), len(dels), pr.get("via")))
    return {"pushed": pr, "capture": cap, "capture_err": cerr, "image": img_r,
            "changes": {"add": len(adds), "mod": len(mods), "del": len(dels)}}

def update_config(inp):
    c = _cfg()
    for k in ("enabled", "camera"):
        if k in inp: c[k] = bool(inp[k])
    for k in ("start_hour", "end_hour"):
        if k in inp:
            try: c[k] = max(0, min(23, int(inp[k])))
            except Exception: pass
    if "max_per_night" in inp:
        try: c["max_per_night"] = max(1, min(20, int(inp["max_per_night"])))
        except Exception: pass
    if "watch_dirs" in inp:
        raw = inp["watch_dirs"]
        if isinstance(raw, str):
            dirs = [x.strip() for x in raw.replace(";", ",").split(",") if x.strip()]
        else:
            dirs = [str(x).strip() for x in raw if str(x).strip()]
        c["watch_dirs"] = dirs
        if dirs and set(dirs) != set(c.get("_snap_dirs") or []):
            c["_snap"] = snapshot(dirs)
            c["_snap_dirs"] = dirs
    if c.get("enabled") and c.get("watch_dirs") and not c.get("_snap"):
        c["_snap"] = snapshot(c["watch_dirs"])
        c["_snap_dirs"] = c["watch_dirs"]
    if c.get("enabled") and not c.get("watch_dirs"):
        home = os.path.expanduser("~")
        c["watch_dirs"] = [d for d in (os.path.join(home, "Desktop"), os.path.join(home, "Documents")) if os.path.isdir(d)]
        if c["watch_dirs"]:
            c["_snap"] = snapshot(c["watch_dirs"])
            c["_snap_dirs"] = c["watch_dirs"]
    _save(c)
    _log("配置更新: enabled=%s 窗口=%02d-%02d时 抓拍=%s 目录=%d 基线=%d文件" % (
        c["enabled"], c["start_hour"], c["end_hour"], c["camera"],
        len(c["watch_dirs"]), len(c.get("_snap") or {})))
    return state()

def state():
    c = _cfg()
    return {"config": {k: c.get(k) for k in ("enabled", "start_hour", "end_hour", "camera",
                                             "watch_dirs", "cooldown_min", "max_per_night")},
            "runtime": {"armed_now": bool(c.get("enabled") and _in_window(c)),
                        "last_trigger": c.get("_last_trigger", ""),
                        "last_push": c.get("_last_push", ""),
                        "last_test": c.get("_last_test", ""),
                        "snapshot_files": len(c.get("_snap") or {})}}

def test_trigger():
    _log("手动测试触发(忽略时间窗)")
    return trigger(force=True)

def _loop():
    _log("守护线程启动(20秒轮询), 默认未布防 — 请在连接器页启用")
    ensure_baseline()
    while True:
        try:
            c = _cfg()
            if c.get("enabled") and c.get("watch_dirs") and _in_window(c):
                today = time.strftime("%Y-%m-%d")
                if c.get("_tonight_date") != today:
                    c["_tonight_date"] = today; c["_tonight_count"] = 0; _save(c)
                idle = idle_seconds()
                last = c.get("_last_trig_ts") or 0
                cooled = time.time() - last >= c["cooldown_min"] * 60
                under_cap = c.get("_tonight_count", 0) < c["max_per_night"]
                if idle is not None and idle < 25 and cooled and under_cap:
                    r = trigger()
                    with _LOCK:
                        c2 = _cfg()
                        c2["_last_trig_ts"] = time.time()
                        c2["_last_trigger"] = time.strftime("%m-%d %H:%M:%S")
                        c2["_tonight_count"] = c2.get("_tonight_count", 0) + 1
                        c2["_last_push"] = "%s via %s" % (time.strftime("%H:%M:%S"), r["pushed"].get("via"))
                        _save(c2)
        except Exception as e:
            _log("轮询异常: %r" % e)
        # v1.6.3 每日心跳: 20:00 检查, 当日无入站则提醒激活(消费1条额度换夜间不失联)
        try:
            _hbc = _cfg()
            if time.localtime().tm_hour == 20 and _hbc.get("_hb_date") != time.strftime("%Y-%m-%d"):
                from backend.connectors import wechat_ilink as _ilx
                _s = _ilx.state()
                if _s.get("bound") and not _s.get("expired") and (_s.get("last_msg_at") or "")[:5] != time.strftime("%m-%d"):
                    _ilx.send_text("🫀 每日心跳提醒: 请回复任意消息(如「1」)激活微信推送通道, 防止 token 24h 过期后布防告警失联")
                _hbc["_hb_date"] = time.strftime("%Y-%m-%d")
                _save(_hbc)
        except Exception as _e:
            _log("心跳异常: %r" % _e)
        time.sleep(20)

def start():
    global _STARTED
    if _STARTED: return
    _STARTED = True
    threading.Thread(target=_loop, daemon=True, name="sentinel").start()
def _cleanup_captures(keep_days=7):
    """v1.6.3: 抓拍留存清理(默认7天), 防 captures 无限膨胀"""
    try:
        if not CAPDIR.is_dir(): return
        cut = time.time() - keep_days * 86400
        n = 0
        for f in CAPDIR.glob("*.jpg"):
            try:
                if f.stat().st_mtime < cut: f.unlink(); n += 1
            except Exception: pass
        if n: _log("清理过期抓拍 %d 张(>%d天)" % (n, keep_days))
    except Exception: pass
# ===== v1.7.0 SKIP 升级后自动重建一次基线(AppData/缓存目录从快照剪枝) =====
SKIP_VER = 2

def ensure_baseline():
    try:
        c = _cfg()
        if c.get("watch_dirs") and c.get("_skip_ver") != SKIP_VER:
            c["_snap"] = snapshot(c["watch_dirs"])
            c["_snap_dirs"] = list(c["watch_dirs"])
            c["_skip_ver"] = SKIP_VER
            _save(c)
            _log("SKIP v%d: 基线已重建(%d文件, AppData/缓存目录已剪枝)" % (SKIP_VER, len(c["_snap"])))
    except Exception as e:
        _log("基线重建异常: %r" % e)
# ===== v1.7.1 修复: KeyError(_snap) —— _save() 会 pop 掉 _snap, 保存后不能再引用 c["_snap"]; 改用局部变量 =====
def ensure_baseline():
    try:
        c = _cfg()
        if c.get("watch_dirs") and c.get("_skip_ver") != SKIP_VER:
            snap = snapshot(c["watch_dirs"])
            c["_snap"] = snap
            c["_snap_dirs"] = list(c["watch_dirs"])
            c["_skip_ver"] = SKIP_VER
            _save(c)
            _log("SKIP v%d: 基线已重建(%d文件, AppData/缓存目录已剪枝)" % (SKIP_VER, len(snap)))
    except Exception as e:
        _log("基线重建异常: %r" % e)