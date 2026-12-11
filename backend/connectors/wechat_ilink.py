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
import base64, io, json, random, threading, time, uuid as _uuid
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
        _log("消息文本提取为空, 完整结构: %s" % json.dumps(m, ensure_ascii=False)[:400])
        return
    low = text.strip().lower()
    if low in ("ping", "test"):
        send_text("pong ✓ WorkBuddy 微信通道正常 " + time.strftime("%H:%M:%S"))
    elif low in ("状态", "status"):
        s = state()
        send_text("WorkBuddy: 绑定=%s 过期=%s 轮询%s次/异常%s次 最近入站=%s" %
                  (s["bound"], s["expired"], s["diag"]["poll_count"], s["diag"]["err_count"], s["last_msg_at"]))
    else:
        send_text("已收到: %s\n(看门狗通道就绪, 关键词: ping / 状态)" % text[:80])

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