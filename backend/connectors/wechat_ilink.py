"""微信 iLink Bot 官方协议客户端（ClawBot 通道）
协议来源: 腾讯 2026-03 开放, 域名 ilinkai.weixin.qq.com
依据: @tencent-weixin/openclaw-weixin v1.0.2 源码级逆向 + 多方开发者文档交叉印证

架构要点:
- 扫码登录 → bot_token 持久化(data/ilink.json)
- getupdates 长轮询守护线程: 维持游标, 缓存每条入站消息的 context_token
- send_text 用最近缓存的 context_token 回复 —— iLink 规定 bot 无法凭空
  发起会话, 必须回复入站消息; token 过期(约24h)需用户重新发消息激活
- ret=-14 会话过期 → 标记 expired, 提示重新扫码
"""
import base64, io, json, random, threading, time, uuid as _uuid
import httpx
from backend import config as cfg

BASE = "https://ilinkai.weixin.qq.com"
STORE = cfg.DATA / "ilink.json"
VERSION = "1.0.3"
_LOCK = threading.Lock()
_STARTED = False
STOP = False

def _hdrs(auth=True):
    uin = base64.b64encode(str(random.randint(0, 2**32 - 1)).encode()).decode()
    h = {"Content-Type": "application/json",
         "AuthorizationType": "ilink_bot_token",
         "iLink-App-Id": "bot",
         "iLink-App-ClientVersion": "132100",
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

def state():
    c = _cred()
    return {"bound": bool(c.get("bot_token")), "expired": bool(c.get("expired")),
            "bot_id": c.get("ilink_bot_id", ""), "bound_at": c.get("bound_at", ""),
            "last_msg_at": (c.get("last_ctx") or {}).get("ts", ""),
            "has_ctx": bool((c.get("last_ctx") or {}).get("context_token"))}

# ---------- 扫码登录 ----------
def qrcode_new():
    r = httpx.get(_base_url() + "/ilink/bot/get_bot_qrcode",
                  params={"bot_type": 3}, headers=_hdrs(auth=False), timeout=15)
    r.raise_for_status()
    d = r.json()
    token = d.get("qrcode", "")
    payload = d.get("qrcode_img_content", "")
    if not token or not payload:
        raise RuntimeError("iLink 返回异常: " + json.dumps(d, ensure_ascii=False)[:200])
    # 兼容两种返回形态: 待编码 URL 字符串(主流) / 直接图片 base64(个别版本)
    if payload.startswith("data:image") or payload.startswith("iVBOR"):
        return {"qrcode": token, "qr_png": payload.split(",")[-1]}
    import qrcode
    img = qrcode.make(payload)
    buf = io.BytesIO(); img.save(buf, format="PNG")
    return {"qrcode": token, "qr_png": base64.b64encode(buf.getvalue()).decode()}

def qrcode_poll(token):
    r = httpx.get(_base_url() + "/ilink/bot/get_qrcode_status",
                  params={"qrcode": token}, headers=_hdrs(auth=False), timeout=40)
    r.raise_for_status()
    d = r.json()
    st = d.get("status", "wait")
    if st == "confirmed":
        c = _cred()
        c.update({"bot_token": d.get("bot_token", ""),
                  "ilink_bot_id": d.get("ilink_bot_id", ""),
                  "ilink_user_id": d.get("ilink_user_id", ""),
                  "baseurl": d.get("baseurl") or BASE,
                  "bound_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                  "expired": False})
        c.pop("last_ctx", None)
        _save_cred(c)
    return {"status": st}

def unbind():
    global STOP
    with _LOCK: _save_cred({})
    return {"ok": True}

# ---------- 发消息（回复模式, 必须带 context_token） ----------
def send_text(text):
    c = _cred()
    if not c.get("bot_token"):
        return {"ok": False, "detail": "未绑定, 请先在连接器页扫码绑定"}
    if c.get("expired"):
        return {"ok": False, "detail": "会话已过期(-14), 请重新扫码绑定"}
    ctx = c.get("last_ctx") or {}
    ctok = ctx.get("context_token", "")
    if not ctok:
        return {"ok": False, "detail": "iLink 协议要求先收到用户消息才能回复 —— 请在微信里给 bot 发一条消息(如 ping)激活会话"}
    body = {"msg": {"to_user_id": ctx.get("from_user_id", ""),
                    "client_id": _uuid.uuid4().hex,
                    "message_type": 2, "message_state": 2,
                    "context_token": ctok,
                    "item_list": [{"type": 1, "text_item": {"text": str(text)[:1800]}}]},
            "base_info": {"channel_version": VERSION}}
    try:
        r = httpx.post(_base_url() + "/ilink/bot/sendmessage",
                       json=body, headers=_hdrs(), timeout=20)
        try: d = r.json()
        except Exception: d = {}
        ret = d.get("ret", d.get("errcode", r.status_code))
        if ret == -14 or r.status_code == 401:
            with _LOCK:
                c = _cred(); c["expired"] = True; _save_cred(c)
            return {"ok": False, "detail": "会话过期(-14), 请重新扫码绑定"}
        if ret == 0:
            return {"ok": True, "detail": "已发送"}
        return {"ok": False, "detail": "ret=%s %s" % (ret, json.dumps(d, ensure_ascii=False)[:150])}
    except Exception as e:
        return {"ok": False, "detail": str(e)[:180]}

# ---------- 收消息守护线程 ----------
def _handle_msg(m):
    text = ""
    for it in (m.get("item_list") or []):
        if it.get("type") == 1:
            text = (it.get("text_item") or {}).get("text", ""); break
    with _LOCK:
        c = _cred()
        c["last_ctx"] = {"context_token": m.get("context_token", ""),
                         "from_user_id": m.get("from_user_id", ""),
                         "ts": time.strftime("%m-%d %H:%M:%S")}
        c["expired"] = False
        _save_cred(c)
    if not text: return
    low = text.strip().lower()
    if low in ("ping", "test"):
        send_text("pong ✓ WorkBuddy 微信通道正常 " + time.strftime("%H:%M:%S"))
    elif low in ("状态", "status"):
        s = state()
        send_text("WorkBuddy 状态: 绑定=%s 会话过期=%s 最近入站=%s" % (s["bound"], s["expired"], s["last_msg_at"]))
    else:
        send_text("已收到: %s\n(看门狗通道就绪, 支持关键词: ping / 状态)" % text[:80])

def _poll_loop():
    backoff = 3
    while not STOP:
        c = _cred()
        if not c.get("bot_token"):
            time.sleep(15); continue
        cursor = c.get("cursor", "")
        body = {"get_updates_buf": cursor, "base_info": {"channel_version": VERSION}}
        try:
            r = httpx.post(_base_url() + "/ilink/bot/getupdates",
                           json=body, headers=_hdrs(), timeout=40)
            try: d = r.json()
            except Exception: d = {}
            ret = d.get("ret", d.get("errcode", 0))
            if ret == -14:
                with _LOCK:
                    c = _cred(); c["expired"] = True; _save_cred(c)
                time.sleep(60); continue
            new_cursor = d.get("get_updates_buf", "")
            msgs = d.get("msgs") or []
            if new_cursor or msgs:
                with _LOCK:
                    c = _cred(); c["cursor"] = new_cursor or cursor; _save_cred(c)
            for m in msgs:
                try: _handle_msg(m)
                except Exception: pass
            backoff = 3
        except Exception:
            time.sleep(backoff); backoff = min(backoff * 2, 60)

def start_poll():
    global _STARTED
    if _STARTED: return
    _STARTED = True
    threading.Thread(target=_poll_loop, daemon=True, name="ilink-poll").start()