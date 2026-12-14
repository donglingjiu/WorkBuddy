"""微信 iLink Bot 官方协议客户端 v3 (ClawBot 通道)
协议依据: 腾讯官方 docs/protocol_zh_CN.md + @tencent-weixin/openclaw-weixin@2.4.6
逆向文档 + Python 复刻记录(2026-08-19 核对) 三源交叉印证

v3 (2026-12-11) 关键变更:
- [版本对齐] iLink-App-ClientVersion 132102(=2.4.6, 编码 major<<16|minor<<8|patch);
  base_info: channel_version "2.4.6" + bot_agent (v2 误发 legacy 标识 "1.0.3")
- [notifystart] 轮询启动前 best-effort POST /ilink/bot/msg/notifystart (2.x 流程)
- [自适应信封] ret/errcode/code 三键探测 + data 包裹解包:
    ret=0 显式空响应 = 长轮询正常超时退出(0.2s 立即重试)
    ret 缺失/200 且无业务键 = 未知信封 → 全量捕获(日志+采样文件) + 5s 节流
- [诊断] probe(): 单次 getupdates 全量探测(HTTP状态/最终URL/响应头/正文600字符/JSON键)
    经 /api/connectors/ilink/probe 暴露, 前端一键触发
- [观测] state() 暴露 last_resp_head; 前3次+每次异常响应打印响应头
"""
import base64, hashlib, io, json, os, random, re as _re, threading, time, uuid as _uuid
import httpx
from backend import config as cfg

BASE = "https://ilinkai.weixin.qq.com"
STORE = cfg.DATA / "ilink.json"
SAMPLES = cfg.DATA / "ilink_resp_samples.txt"
VERSION = "2.4.6"                      # channel_version, 对齐官方 2.4.6
CLIENT_VER = "132102"                  # (2<<16)|(4<<8)|6
BOT_AGENT = "WorkBuddy/1.5.0"
_LOCK = threading.RLock()
_STARTED = False
_NOTIFIED = False
STOP = False
_CLIENT = httpx.Client()               # 持久连接 + cookie 连续性
_DIAG = {"poll_count": 0, "msg_count": 0, "err_count": 0, "last_poll_at": "",
         "last_status": "", "last_ret": "", "last_error": "", "last_resp_head": ""}

def _log(m):
    print("[ilink %s] %s" % (time.strftime("%m-%d %H:%M:%S"), m), flush=True)

def _base_info():
    return {"channel_version": VERSION, "bot_agent": BOT_AGENT}

def _hdrs(auth=True):
    uin = base64.b64encode(str(random.randint(0, 2**32 - 1)).encode()).decode()
    h = {"Content-Type": "application/json",
         "AuthorizationType": "ilink_bot_token",
         "iLink-App-Id": "bot",
         "iLink-App-ClientVersion": CLIENT_VER,
         "X-WECHAT-UIN": uin}
    if auth:
        tok = _cred().get("bot_token", "")
        if tok: h["Authorization"] = "Bearer " + tok
    return h

def _cred():
    try: return json.loads(STORE.read_text(encoding="utf-8"))
    except Exception: return {}

def _save_cred(d):
    with _LOCK:
        STORE.parent.mkdir(parents=True, exist_ok=True)
        STORE.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")

def _base_url():
    return (_cred().get("baseurl") or BASE).rstrip("/")

def _parse_ret(d):
    if not isinstance(d, dict): return "nonjson", [], ""
    ret = None
    for k in ("ret", "errcode", "code"):
        if k in d: ret = d[k]; break
    if isinstance(ret, str):
        try: ret = int(ret)
        except Exception: pass
    data = d.get("data") if isinstance(d.get("data"), dict) else d
    msgs = data.get("msgs") or data.get("messages") or data.get("msg_list") or []
    cur = data.get("get_updates_buf") or data.get("cursor") or ""
    return ret, msgs, cur

def _sample(head):
    try:
        key = head[:60]
        if not hasattr(_sample, "_seen"): _sample._seen = set()
        if key in _sample._seen: return
        _sample._seen.add(key)
        SAMPLES.parent.mkdir(parents=True, exist_ok=True)
        with open(SAMPLES, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (time.strftime("%m-%d %H:%M:%S"), head[:400]))
    except Exception: pass

def state():
    c = _cred()
    return {"bound": bool(c.get("bot_token")), "expired": bool(c.get("expired")),
            "bot_id": c.get("ilink_bot_id", ""), "bound_at": c.get("bound_at", ""),
            "last_msg_at": (c.get("last_ctx") or {}).get("ts", ""),
            "has_ctx": bool((c.get("last_ctx") or {}).get("context_token")),
            "quota": {"used": (c.get("_quota_count") or 0), "cap": QUOTA_CAP},
            "diag": {k: _DIAG.get(k) for k in
                     ("poll_count", "msg_count", "err_count", "last_poll_at",
                      "last_status", "last_ret", "last_error", "last_resp_head")}}

# ---------- 扫码登录 ----------
def qrcode_new():
    r = _CLIENT.get(_base_url() + "/ilink/bot/get_bot_qrcode",
                    params={"bot_type": 3}, headers=_hdrs(auth=False), timeout=15)
    r.raise_for_status()
    d = r.json()
    token = d.get("qrcode", "")
    payload = d.get("qrcode_img_content", "")
    _log("取码: qrcode=%s... img=%s..." % (str(token)[:12], str(payload)[:40]))
    if not token or not payload:
        raise RuntimeError("iLink 返回异常: " + json.dumps(d, ensure_ascii=False)[:200])
    if payload.startswith("data:image") or payload.startswith("iVBOR"):
        return {"qrcode": token, "qr_png": payload.split(",")[-1]}
    import qrcode
    img = qrcode.make(payload)
    buf = io.BytesIO(); img.save(buf, format="PNG")
    return {"qrcode": token, "qr_png": base64.b64encode(buf.getvalue()).decode()}

def qrcode_poll(token):
    r = _CLIENT.get(_base_url() + "/ilink/bot/get_qrcode_status",
                    params={"qrcode": token}, headers=_hdrs(auth=False), timeout=40)
    r.raise_for_status()
    d = r.json()
    st = d.get("status", "wait")
    if st != "wait": _log("扫码状态: %s" % st)
    if st == "confirmed":
        c = _cred()
        c.update({"bot_token": d.get("bot_token", ""),
                  "ilink_bot_id": d.get("ilink_bot_id", ""),
                  "ilink_user_id": d.get("ilink_user_id", ""),
                  "baseurl": d.get("baseurl") or BASE,
                  "bound_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                  "expired": False})
        c.pop("last_ctx", None); c.pop("cursor", None)
        _save_cred(c)
        global _NOTIFIED
        _NOTIFIED = False
        _log("绑定成功: bot=%s" % c["ilink_bot_id"])
    return {"status": st}

def unbind():
    global _NOTIFIED
    with _LOCK: _save_cred({})
    _NOTIFIED = False
    _log("已解绑, 凭据文件已清空")
    return {"ok": True}

# ---------- 单次全量探测(诊断入口) ----------
def probe():
    c = _cred()
    if not c.get("bot_token"): return {"error": "未绑定"}
    body = {"get_updates_buf": c.get("cursor", ""), "base_info": _base_info()}
    try:
        r = _CLIENT.post(_base_url() + "/ilink/bot/getupdates",
                         json=body, headers=_hdrs(), timeout=45)
        try:
            d = r.json(); parsed = True
        except Exception:
            d = None; parsed = False
        ret, msgs, cur = _parse_ret(d if isinstance(d, dict) else {})
        return {"http_status": r.status_code, "final_url": str(r.url),
                "content_type": r.headers.get("content-type", ""),
                "json_parsed": parsed,
                "json_keys": list(d.keys()) if isinstance(d, dict) else None,
                "ret": ret, "msgs_len": len(msgs) if msgs else 0,
                "cursor_present": bool(cur),
                "body_head": (r.text or "")[:600],
                "req_headers_sent": {k: v for k, v in _hdrs().items() if k != "Authorization"}}
    except Exception as e:
        return {"error": repr(e)[:250]}

# ---------- 发消息 ----------
def send_text(text):
    c = _cred()
    if not c.get("bot_token"):
        return {"ok": False, "detail": "未绑定, 请先扫码绑定"}
    if c.get("expired"):
        return {"ok": False, "detail": "会话已过期(-14), 请重新扫码绑定"}
    ctx = c.get("last_ctx") or {}
    ctok = ctx.get("context_token", "")
    if not ctok:
        return {"ok": False, "detail": "iLink 协议要求先收到用户消息才能回复 —— 请在微信里给 bot 发一条消息(如 ping)激活"}
    body = {"msg": {"from_user_id": "",
                    "to_user_id": ctx.get("from_user_id", ""),
                    "client_id": _uuid.uuid4().hex,
                    "message_type": 2, "message_state": 2,
                    "context_token": ctok,
                    "item_list": [{"type": 1, "text_item": {"text": str(text)[:1800]}}]},
            "base_info": _base_info()}
    try:
        r = _CLIENT.post(_base_url() + "/ilink/bot/sendmessage",
                         json=body, headers=_hdrs(), timeout=20)
        try: d = r.json()
        except Exception: d = {}
        ret = d.get("ret", d.get("errcode", d.get("code", r.status_code)))
        _log("send_text → HTTP %s ret=%s %s" % (r.status_code, ret, json.dumps(d, ensure_ascii=False)[:120]))
        if ret == -14:
            with _LOCK:
                c = _cred(); c["expired"] = True; _save_cred(c)
            return {"ok": False, "detail": "会话过期(-14), 请重新扫码绑定"}
        mid = d.get("message_id") if isinstance(d, dict) else None
        if ret == 0 or mid:
            _quota_tick()
            return {"ok": True, "detail": "已发送 id=%s" % (mid or "")}
        if ret == -2:
            return {"ok": False, "detail": "ret=-2 多为 context_token 失效 —— 请在微信里重新发一条消息激活后再试"}
        return {"ok": False, "detail": "ret=%s %s" % (ret, json.dumps(d, ensure_ascii=False)[:150])}
    except Exception as e:
        _log("send_text 异常: %r" % e)
        return {"ok": False, "detail": str(e)[:180]}

# ---------- 收消息 ----------
def _handle_msg(m):
    body = m.get("msg") if isinstance(m.get("msg"), dict) else m
    text = ""
    for it in (body.get("item_list") or body.get("items") or []):
        ti = it.get("text_item") or {}
        text = ti.get("text") or it.get("text") or it.get("content") or ""
        if text: break
    frm = body.get("from_user_id") or body.get("fromuserid") or body.get("sender_id") or ""
    ctok = body.get("context_token") or body.get("contexttoken") or m.get("context_token") or m.get("contexttoken") or ""
    _log("收到消息: from=%s text=%r ctx=%s" % (frm, text[:40], "有" if ctok else "无"))
    with _LOCK:
        c = _cred()
        c["last_ctx"] = {"context_token": ctok, "from_user_id": frm,
                         "ts": time.strftime("%m-%d %H:%M:%S")}
        c["expired"] = False
        _save_cred(c)
    if not text:
        try:
            from pathlib import Path as _P
            _lp = _P(__file__).resolve().parents[2] / "logs"
            _lp.mkdir(exist_ok=True)
            (_lp / "last_message.json").write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
            _log("完整消息已落盘 logs/last_message.json")
        except Exception as _e:
            _log("消息落盘失败: %s" % _e)
        _log("消息文本提取为空, 完整结构: %s" % json.dumps(m, ensure_ascii=False)[:400])
        return
    _dispatch(text)

def _notify_start():
    try:
        r = _CLIENT.post(_base_url() + "/ilink/bot/msg/notifystart",
                         json={"base_info": _base_info()}, headers=_hdrs(), timeout=10)
        _log("notifystart → HTTP %s %s" % (r.status_code, (r.text or "")[:100]))
    except Exception as e:
        _log("notifystart 异常(忽略): %r" % e)

def _poll_loop():
    global _NOTIFIED
    _log("守护线程启动, 等待绑定凭据...")
    consec_fail = 0
    timeout_s = 40.0
    announced = False
    head_logs = 0
    while not STOP:
        c = _cred()
        if not c.get("bot_token"):
            announced = False; time.sleep(15); continue
        if not _NOTIFIED:
            _notify_start(); _NOTIFIED = True
        cursor = c.get("cursor", "")
        if not announced:
            _log("开始轮询: 游标长度=%d base=%s ver=%s/%s" % (len(cursor), _base_url(), VERSION, CLIENT_VER))
            announced = True
        body = {"get_updates_buf": cursor, "base_info": _base_info()}
        try:
            r = _CLIENT.post(_base_url() + "/ilink/bot/getupdates",
                             json=body, headers=_hdrs(), timeout=timeout_s)
            try: d = r.json()
            except Exception: d = {}
            raw_head = json.dumps(d, ensure_ascii=False)[:300] if d else (r.text or "")[:300]
            _DIAG["last_resp_head"] = raw_head
            ret, msgs, new_cursor = _parse_ret(d)
            _DIAG["poll_count"] += 1
            _DIAG["last_poll_at"] = time.strftime("%H:%M:%S")
            _DIAG["last_status"] = r.status_code
            _DIAG["last_ret"] = ret
            lpt = d.get("longpolling_timeout_ms") if isinstance(d, dict) else None
            if isinstance(lpt, (int, float)) and lpt > 3000:
                timeout_s = lpt / 1000.0 + 10.0
            if r.status_code != 200:
                consec_fail += 1; _DIAG["err_count"] += 1
                _DIAG["last_error"] = "HTTP %s" % r.status_code
                _log("getupdates HTTP %s body=%s" % (r.status_code, raw_head))
                _sample(raw_head)
                time.sleep(30 if consec_fail >= 3 else 2); continue
            if ret == -14:
                with _LOCK:
                    c2 = _cred(); c2["expired"] = True; _save_cred(c2)
                _DIAG["last_error"] = "session expired (-14)"
                _log("会话过期(-14), 已标记 —— 请重新扫码")
                time.sleep(60); continue
            if ret not in (0, None, 200):
                consec_fail += 1; _DIAG["err_count"] += 1
                _DIAG["last_error"] = "ret=%s" % ret
                _log("getupdates ret=%s body=%s" % (ret, raw_head))
                _sample(raw_head)
                time.sleep(30 if consec_fail >= 3 else 2); continue
            consec_fail = 0
            if _DIAG.get("last_error"):
                _log("轮询恢复正常"); _DIAG["last_error"] = ""
            if new_cursor and new_cursor != cursor:
                with _LOCK:
                    c2 = _cred(); c2["cursor"] = new_cursor; _save_cred(c2)
            if msgs:
                _DIAG["msg_count"] += len(msgs)
                _log("收到 %d 条消息" % len(msgs))
                for m in msgs:
                    try: _handle_msg(m)
                    except Exception as e: _log("处理消息异常: %r" % e)
                time.sleep(0.2); continue
            if ret is None or ret == 0:
                time.sleep(0.2)          # 官方定义: 长轮询超时空响应 = 正常
                continue
            # ret 缺失或 200 且无业务键 → 未知信封, 捕获并节流
            _DIAG["err_count"] += 1
            _DIAG["last_error"] = "未知信封 ret=%r" % ret
            if head_logs < 3 or True:
                head_logs += 1
                _log("未知响应信封(HTTP %s): %s" % (r.status_code, raw_head))
            _sample(raw_head)
            time.sleep(5)
        except Exception as e:
            consec_fail += 1; _DIAG["err_count"] += 1
            _DIAG["last_error"] = repr(e)[:120]
            _log("getupdates 网络异常(第%d次): %r" % (consec_fail, e))
            time.sleep(30 if consec_fail >= 3 else 2)

def start_poll():
    global _STARTED
    if _STARTED: return
    _STARTED = True
    threading.Thread(target=_poll_loop, daemon=True, name="ilink-poll").start()
# ===== v1.6.1 微信指令路由 (对标官方微信助理: 微信发指令 → 本机执行 → 结果回微信) =====
LOCAL = "http://127.0.0.1:8718"
RUN_PATH = "/api/tasks/%s/run"   # 以探针输出为准; 不符改此行即可
_HELP = ("📖 指令清单\n"
         "ping — 通道连通测试\n"
         "任务 — 定时任务清单(带序号)\n"
         "运行 <序号|名称> — 立即运行任务\n"
         "日志 <序号|名称> — 查看任务日志尾部\n"
         "状态 — 系统总览\n"
         "布防 — 看门狗详情\n"
         "布防开 / 布防关 — 启停布防\n"
         "测试布防 — 忽略时间窗手动触发\n测试图片 — 抓拍一张直推微信\n沙箱 <命令> — 沙箱执行(高危需审批)\n审批 — 查看待审批单\n批准/拒绝 <id> — 处理审批单\n"
         "(指令回复也占用推送额度, 约10条/24h)")

def _get(path):
    try:
        r = httpx.get(LOCAL + path, timeout=8)
        if r.status_code == 200:
            try: return r.json()
            except Exception: return None
        return {"_http": r.status_code}
    except Exception as e:
        return {"_error": repr(e)[:100]}

def _post(path, payload=None):
    try:
        r = httpx.post(LOCAL + path, json=(payload or {}), timeout=25)
        try: d = r.json()
        except Exception: d = {}
        if r.status_code == 200 and isinstance(d, dict) and "_http" not in d:
            return d
        return {"_http": r.status_code, "detail": (d.get("detail", "") if isinstance(d, dict) else "")}
    except Exception as e:
        return {"_error": repr(e)[:100]}

def _ok(r):
    return isinstance(r, dict) and "_http" not in r and "_error" not in r

def _err(r):
    if isinstance(r, dict):
        if "_http" in r: return "HTTP %s %s" % (r["_http"], r.get("detail", ""))
        if "_error" in r: return str(r["_error"])
    return json.dumps(r, ensure_ascii=False)[:120]

def _tasks():
    d = _get("/api/tasks")
    if isinstance(d, dict):
        it = d.get("items") or d.get("tasks") or []
        return it if isinstance(it, list) else []
    if isinstance(d, list): return d
    return []

def _tasks_text():
    ts = _tasks()
    if not ts: return "（无任务或读取失败）"
    lines = []
    for i, t in enumerate(ts[:10], 1):
        lines.append("%d. %s [%s] cron=%s" % (i, (t.get("name") or "?")[:24],
            "启用" if t.get("enabled", True) else "暂停", t.get("cron", "?")))
    if len(ts) > 10: lines.append("…共 %d 个" % len(ts))
    return "\n".join(lines)

def _find_task(kw):
    ts = _tasks()
    if not ts: return None, "任务列表为空或读取失败"
    if str(kw).isdigit():
        i = int(kw)
        if 1 <= i <= len(ts): return ts[i - 1], None
        return None, "序号超出范围 1-%d" % len(ts)
    for t in ts:
        if kw and kw in (t.get("name") or ""): return t, None
    return None, "未找到名称含「%s」的任务" % kw

def _sn_text():
    s = _get("/api/sentinel/config") or {}
    c = s.get("config") or {}; rt = s.get("runtime") or {}
    st = "布防中" if rt.get("armed_now") else ("已启用·窗外待命" if c.get("enabled") else "未启用")
    return "🛡️ %s · 窗口 %02d-%02d 点 · 抓拍=%s · 基线%d文件 · 上次触发=%s" % (
        st, c.get("start_hour", 0), c.get("end_hour", 0),
        "开" if c.get("camera") else "关", rt.get("snapshot_files", 0),
        rt.get("last_trigger") or "无")

def _dispatch(text):
    t = (text or "").strip()
    low = t.lower()
    try:
        if low in ("ping", "test"):
            send_text("pong ✓ WorkBuddy 微信通道正常 " + time.strftime("%H:%M:%S")); return
        if t in ("帮助", "菜单", "help"):
            send_text(_HELP); return
        # v1.9.1: 指令模糊化 — 别名表 + 名称动词形态 (对标 TG别名表 / git did-you-mean)
        _m0 = _re.match(r"^(删除任务|删除定时任务|移除任务|删掉任务)\s*(.+)$", t)
        if _m0:
            t = "删任务 " + _m0.group(2).strip()
        _m1 = _re.match(r"^(新建定时任务|创建任务|添加任务|添加定时任务)\s*(.+)$", t)
        if _m1:
            t = "新建任务 " + _m1.group(2).strip()
        _m2 = _re.match(r"^(.+?)\s*(立即执行|立即运行|执行一下|跑一下|运行一下|执行)$", t)
        if _m2 and not _re.match(r"^(任务|运行|日志|沙箱|帮助|菜单|状态|批准)", _m2.group(1).strip()):
            _ft0, _fe0 = _find_task(_m2.group(1).strip())
            if _ft0 is not None:
                t = "运行 " + _m2.group(1).strip()
        # v1.8.4: 前端心智别名 — 任务N 立即运行 → 运行 N
        _ma = _re.match(r"^任务\s*(\d+)\s*立即?运行$", t)
        if _ma:
            t = "运行 " + _ma.group(1)
        if t in ("任务", "任务列表", "tasks"):
            send_text("📋 定时任务:\n" + _tasks_text()); return
        if low in ("状态", "status"):
            s = state(); dg = s.get("diag") or {}
            send_text("WorkBuddy 总览\n通道: 绑定=%s 过期=%s 轮询%d次/异常%d次\n%s\n任务:\n%s" % (
                s["bound"], s["expired"], dg.get("poll_count", 0), dg.get("err_count", 0),
                _sn_text(), _tasks_text())); return
        if t in ("布防",):
            send_text(_sn_text()); return
        if t in ("布防开", "布防开启"):
            r = _post("/api/sentinel/config", {"enabled": True})
            send_text(("✅ 已启用布防\n" + _sn_text()) if _ok(r) else ("布防开启失败: " + _err(r))); return
        if t in ("布防关", "布防关闭"):
            r = _post("/api/sentinel/config", {"enabled": False})
            send_text(("⛔ 已关闭布防\n" + _sn_text()) if _ok(r) else ("布防关闭失败: " + _err(r))); return
        if t.startswith("测试布防"):
            r = _post("/api/sentinel/test")
            if _ok(r) and isinstance(r.get("pushed"), dict):
                p = r["pushed"]; ch = r.get("changes") or {}
                img = r.get("image") or {}
                itx = "未尝试" if not img else ("已直推 ✓" if img.get("ok") else ("失败: %s" % img.get("detail", "")))
                send_text("🧪 测试触发完成\n推送: %s %s\n抓拍: %s\n图片: %s\n变更: +%s ~%s -%s" % (
                    p.get("via"), p.get("detail", ""), r.get("capture") or r.get("capture_err") or "无",
                    itx, ch.get("add", 0), ch.get("mod", 0), ch.get("del", 0)))
            else:
                send_text("测试触发失败: " + _err(r))
            return
        _m = _re.match(r"^(?:运行|run)\s*(.+)$", t, _re.I)
        if _m:
            kw = _m.group(1).strip()
            tk, err = _find_task(kw)
            if err: send_text("❌ " + err); return
            r = _post(RUN_PATH % (tk.get("id") or ""))
            if _ok(r):
                send_text("▶️ 已触发运行: %s\n完成后发「日志 %s」看输出" % (tk.get("name"), kw))
            else:
                send_text("运行请求未成功: %s\n(把此条贴回, 校准 RUN_PATH)" % _err(r))
            return
        _m2 = _re.match(r"^(?:日志|logs)\s*(.*)$", t, _re.I)
        if _m2:
            kw2 = _m2.group(1).strip()
            if not kw2:
                send_text("用法: 日志 <序号|名称>"); return
            tk, err = _find_task(kw2)
            if err: send_text("❌ " + err); return
            d = _get("/api/tasks/%s/logs" % (tk.get("id") or ""))
            body = d
            if isinstance(d, dict):
                body = d.get("logs") or d.get("items") or d.get("output") or d.get("content") or json.dumps(d, ensure_ascii=False)
            send_text("📄 %s 日志尾部:\n%s" % (tk.get("name"), str(body)[-1100:])); return
        _m5 = _re.match(r"^新建任务\s*(.+)$", t, _re.S)
        if _m5:
            _ps = [x.strip() for x in _m5.group(1).split("|")]
            if len(_ps) != 3:
                send_text("用法: 新建任务 名称 | cron | 指令\n示例: 新建任务 早报 | 0 8 * * * | 整理今日日程并发给我\n(cron: 分 时 日 月 周, 如 */10 * * * * = 每10分钟)"); return
            _nm, _cron, _cmd = _ps
            if not _nm or not _cmd:
                send_text("❌ 名称和指令不能为空"); return
            import urllib.request as _ur, urllib.error as _ue
            from backend import config as _cfg
            _wsabs = str(_cfg.DATA / "tasks_ws" / _nm)  # v1.9.1: 绝对路径防代理解字面嵌套
            _body = json.dumps({"name": _nm, "cron": _cron, "workspace": _wsabs, "prompt": _cmd, "push_channel": ["desktop", "wechat"]}).encode("utf-8")
            _req = _ur.Request("http://127.0.0.1:8718/api/tasks", data=_body, headers={"Content-Type": "application/json"}, method="POST")
            try:
                with _ur.urlopen(_req, timeout=10) as _resp:
                    _r = json.loads(_resp.read().decode("utf-8"))
            except _ue.HTTPError as _he:
                try:
                    _d = json.loads(_he.read().decode("utf-8"))
                except Exception:
                    _d = {}
                send_text("❌ 创建失败: %s" % (_d.get("detail") or ("HTTP %s" % _he.code))); return
            except Exception as _e2:
                send_text("❌ 创建失败: %r" % _e2); return
            _tid = _r.get("id") or ""
            _nxt = ""
            try:
                from backend.scheduler import tasks as _tk
                _nn = _tk.next_run(_tid)
                if _nn:
                    _nxt = "\n下次运行: " + _nn.strftime("%m-%d %H:%M")
            except Exception:
                pass
            send_text("✅ 任务已创建 [%s]\n%s | %s%s" % (_tid, _nm, _cron, _nxt)); return
        _m6 = _re.match(r"^删任务\s*(.+)$", t)
        if _m6:
            _tk0, _err = _find_task(_m6.group(1))
            if _err:
                send_text("❌ " + _err); return
            import urllib.request as _ur2
            _req2 = _ur2.Request("http://127.0.0.1:8718/api/tasks/" + (_tk0.get("id") or ""), method="DELETE")
            try:
                with _ur2.urlopen(_req2, timeout=10) as _resp2:
                    _resp2.read()
                send_text("🗑️ 已删除任务: %s (%s)" % (_tk0.get("name"), _tk0.get("id")))
            except Exception as _e3:
                send_text("❌ 删除失败: %r" % _e3)
            return
        if t in ("审批",):
            st = _sb.state(); pend = st.get("pending") or []
            if not pend:
                send_text("📭 当前无待审批命令"); return
            lines = ["📋 待审批 %d 项:" % len(pend)]
            lines += ["[%s] %s (%d分钟前)" % (a["id"], (a.get("cmd") or "")[:60], int((time.time() - a.get("ts", 0)) / 60)) for a in pend[:6]]
            send_text(chr(10).join(lines)); return
        _m3 = _re.match(r"^(批准|拒绝)\s*([0-9a-fA-F]{4,8})$", t)
        if _m3:
            r = _sb.approve(_m3.group(2).lower(), deny=(_m3.group(1) == "拒绝"))
            out = (r.get("output") or "").strip()
            send_text("%s %s\n%s%s" % (_m3.group(1), _m3.group(2), r.get("detail") or "", (chr(10) + "输出: " + out[:900]) if out else "")); return
        _m4 = _re.match(r"^(?:沙箱|sh)\s*(.+)$", t, _re.I)
        if _m4:
            r = _sb.request(_m4.group(1).strip(), src="wechat")
            md = r.get("mode")
            if md == "forbidden":
                send_text("⛔ " + (r.get("detail") or "禁止执行")); return
            if md == "need_approval":
                send_text("⚠️ 高危命令需审批\n审批单 [%s]\n命令: %s\n回复「批准 %s」执行 / 「拒绝 %s」取消(10分钟内有效)" % (r["id"], (r.get("cmd") or "")[:60], r["id"], r["id"])); return
            if r.get("ok"):
                out = (r.get("output") or "").strip()
                send_text("🖥️ 沙箱执行完成(rc=%s)\n%s" % (r.get("rc"), out[:1100] if out else "(无输出)")); return
            send_text("沙箱执行失败: %s" % (r.get("detail") or r.get("output") or "")); return
        if t in ("测试图片",):
            from backend.scheduler import sentinel as _sn
            cp, cerr = _sn.capture()
            if not cp:
                send_text("抓拍失败: %s" % cerr); return
            si = send_image(cp)
            if not si.get("ok"):
                send_text("图片推送失败: %s\n(把终端 [ilink] getuploadurl/CDN/send_image 三行日志贴回校准)" % si.get("detail", ""))
            return
        import difflib as _dl
        _vocab = ["帮助", "菜单", "状态", "测试图片", "任务", "运行", "日志", "沙箱", "批准", "绑定", "解绑", "新建任务", "删任务"]
        _cm = _dl.get_close_matches(t, _vocab, n=1, cutoff=0.6)
        _hint = ("\n您是不是想: " + _cm[0] + " ?") if _cm else ""
        send_text("未识别指令: %s%s\n\n%s" % (t[:40], _hint, _HELP))
    except Exception as e:
        send_text("指令执行异常: %r" % e)
# ===== v1.6.2 图片直推 (协议: dsh-weixin 逆向 2.4.10 + openclaw cdn/upload.ts + TaskStar 实测三源交叉) =====
# 流程: getuploadurl(hex密钥) → AES-128-ECB+PKCS7 加密 → CDN POST → x-encrypted-param → sendmessage(image_item 单item)
# 致命坑1: image_item.media.aes_key = base64(hex字符串), 不是 base64(原始16字节)
# 致命坑2: 媒体必须单独成条 —— 图片与文字同条 sendmessage 会 prepare failed(ret=-2)
CDN_BASE = "https://novac2c.cdn.weixin.qq.com/c2c"

def send_image(path):
    c = _cred()
    if not c.get("bot_token"):
        return {"ok": False, "detail": "未绑定, 请先扫码绑定"}
    if c.get("expired"):
        return {"ok": False, "detail": "会话已过期(-14), 请重新扫码绑定"}
    ctx = c.get("last_ctx") or {}
    to_user = ctx.get("from_user_id", "")
    ctok = ctx.get("context_token", "")
    if not ctok or not to_user:
        return {"ok": False, "detail": "请先在微信里给 bot 发一条消息激活会话"}
    try:
        data = open(path, "rb").read()
    except Exception as e:
        return {"ok": False, "detail": "读取图片失败: %r" % e}
    rawsize = len(data)
    md5hex = hashlib.md5(data).hexdigest()
    aes_raw = os.urandom(16)
    aes_hex = aes_raw.hex()                                  # 32 hex —— getuploadurl 用
    aes_b64 = base64.b64encode(aes_hex.encode()).decode()    # base64(hex) —— image_item.aes_key 用(坑1)
    filekey = os.urandom(16).hex()
    try:
        from Crypto.Cipher import AES
        from Crypto.Util.Padding import pad
        enc = AES.new(aes_raw, AES.MODE_ECB).encrypt(pad(data, 16))
    except Exception as e:
        return {"ok": False, "detail": "缺 pycryptodome: .venv\\Scripts\\pip install pycryptodome (%r)" % e}
    filesize = len(enc)
    try:
        b1 = {"filekey": filekey, "media_type": 1, "to_user_id": to_user,
              "rawsize": rawsize, "rawfilemd5": md5hex, "filesize": filesize,
              "no_need_thumb": True, "aeskey": aes_hex, "base_info": _base_info()}
        r1 = _CLIENT.post(_base_url() + "/ilink/bot/getuploadurl", json=b1, headers=_hdrs(), timeout=15)
        try: d1 = r1.json()
        except Exception: d1 = {}
        _log("getuploadurl → HTTP %s %s" % (r1.status_code, json.dumps(d1, ensure_ascii=False)[:220]))
        dd = d1.get("data") if isinstance(d1.get("data"), dict) else {}
        full = d1.get("upload_full_url") or dd.get("upload_full_url") or ""
        prm = d1.get("upload_param") or dd.get("upload_param") or ""
        ret1 = d1.get("ret", d1.get("errcode", r1.status_code))
        if ret1 not in (0, None, 200) and not (full or prm):
            return {"ok": False, "detail": "getuploadurl ret=%s %s" % (ret1, json.dumps(d1, ensure_ascii=False)[:120])}
        if full: up = full
        elif prm: up = "%s/upload?encrypted_query_param=%s&filekey=%s" % (CDN_BASE, prm, filekey)
        else: return {"ok": False, "detail": "getuploadurl 未返回上传地址: " + json.dumps(d1, ensure_ascii=False)[:120]}
        r2 = _CLIENT.post(up, content=enc,
                          headers={"Content-Type": "application/octet-stream"}, timeout=60)
        dpx = r2.headers.get("x-encrypted-param") or r2.headers.get("X-Encrypted-Param") or ""
        _log("CDN上传 → HTTP %s x-encrypted-param=%s..." % (r2.status_code, dpx[:40]))
        if r2.status_code not in (200, 201):
            return {"ok": False, "detail": "CDN 上传 HTTP %s %s" % (r2.status_code, (r2.text or "")[:100])}
        if not dpx:
            return {"ok": False, "detail": "CDN 未返回 x-encrypted-param(响应头键名需校准, 现有头: %s)" % str(dict(r2.headers))[:200]}
        b3 = {"msg": {"to_user_id": to_user, "client_id": _uuid.uuid4().hex,
                      "message_type": 2, "message_state": 2, "context_token": ctok,
                      "item_list": [{"type": 2, "image_item": {
                          "media": {"encrypt_query_param": dpx, "aes_key": aes_b64, "encrypt_type": 1},
                          "mid_size": filesize}}]},
             "base_info": _base_info()}
        r3 = _CLIENT.post(_base_url() + "/ilink/bot/sendmessage", json=b3, headers=_hdrs(), timeout=20)
        try: d3 = r3.json()
        except Exception: d3 = {}
        ret3 = d3.get("ret", d3.get("errcode", d3.get("code", r3.status_code)))
        mid = d3.get("message_id") if isinstance(d3, dict) else None
        _log("send_image → HTTP %s ret=%s %s" % (r3.status_code, ret3, json.dumps(d3, ensure_ascii=False)[:130]))
        if ret3 == -14:
            with _LOCK:
                c2 = _cred(); c2["expired"] = True; _save_cred(c2)
            return {"ok": False, "detail": "会话过期(-14), 请重新扫码绑定"}
        if ret3 == -2:
            return {"ok": False, "detail": "ret=-2: token 失效或 item 组合不合法(图片必须单独成条)"}
        if ret3 == 0 or mid:
            _quota_tick()
            return {"ok": True, "detail": "图片已直推 id=%s" % (mid or "")}
        return {"ok": False, "detail": "sendmessage ret=%s %s" % (ret3, json.dumps(d3, ensure_ascii=False)[:120])}
    except Exception as e:
        _log("send_image 异常: %r" % e)
        return {"ok": False, "detail": repr(e)[:180]}
# ===== v1.7.0 推送额度观测(不硬拦截): 布防/心跳/指令回复/任务通知共享 10条/24h 池 =====
QUOTA_CAP = 10

def _quota_tick():
    with _LOCK:
        c = _cred()
        today = time.strftime("%Y-%m-%d")
        if c.get("_quota_date") != today:
            c["_quota_date"] = today
            c["_quota_count"] = 0
        c["_quota_count"] = int(c.get("_quota_count") or 0) + 1
        n = c["_quota_count"]
        _save_cred(c)
    _log("推送计数: %d/%d (观测)" % (n, QUOTA_CAP))
    if n == int(QUOTA_CAP * 0.8):
        _warn_quota(n)

def _warn_quota(n):
    try:
        send_text("⚠️ 今日微信推送额度已达 %d/%d —— 布防/心跳/任务通知共享此池, 超发可能被服务端静默丢弃; 夜间布防告警依赖推送, 请留意" % (n, QUOTA_CAP))
        _log("额度预警已发(%d/%d)" % (n, QUOTA_CAP))
    except Exception as e:
        _log("额度预警失败: %r" % e)
# ===== v1.8.0 命令沙箱 + 审批流 (对标官方 5.12: 放行命令进独立沙箱执行) =====
from backend import sandbox as _sb