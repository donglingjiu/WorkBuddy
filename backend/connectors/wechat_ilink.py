"""微信 iLink Bot 官方协议客户端 v2 (ClawBot 通道)
域名: ilinkai.weixin.qq.com (腾讯官方产品, 《微信ClawBot功能使用条款》背书)
协议依据: @tencent-weixin/openclaw-weixin v1.0.3 源码逆向 + 多方实测文档交叉印证

v2 (2026-12-11) 关键变更:
- [死锁修复] threading.Lock → RLock。v1 中 unbind()/_handle_msg()/_poll_loop()
  在持锁状态调用 _save_cred() 二次加锁(非重入锁) → 线程永久冻结:
    * unbind 死锁 → DELETE 端点挂起 → 「解绑无效果」(已实测复现)
    * 首次成功轮询保存游标即死锁 → 收消息线程冻结 → 「ping 永无回复」
- [可观测化] 全链路时间戳日志(终端直出) + _DIAG 运行时诊断(state 端点暴露, UI 展示)
- [协议校准] getupdates=HTTP长轮询(hold~35s,非WebSocket); ret=0空响应=超时正常退出;
  会话过期字段为 errcode:-14; longpolling_timeout_ms 自适应下一轮超时;
  失败退避 2s → 连续3次后 30s (官方 monitor.ts 策略);
  ret=-2 多为 context_token 失效, 需用户重新发消息激活
"""
import base64, io, json, random, threading, time, uuid as _uuid
import httpx
from backend import config as cfg

BASE = "https://ilinkai.weixin.qq.com"
STORE = cfg.DATA / "ilink.json"
VERSION = "1.0.3"
_LOCK = threading.RLock()   # v2: 可重入锁 —— 同线程再次进入不再死锁
_STARTED = False
STOP = False
_DIAG = {"poll_count": 0, "msg_count": 0, "err_count": 0, "last_poll_at": "",
         "last_status": "", "last_ret": "", "last_error": "", "last_resp_head": ""}

def _log(m):
    print("[ilink %s] %s" % (time.strftime("%m-%d %H:%M:%S"), m), flush=True)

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
            "has_ctx": bool((c.get("last_ctx") or {}).get("context_token")),
            "diag": {k: _DIAG.get(k) for k in
                     ("poll_count", "msg_count", "err_count", "last_poll_at",
                      "last_status", "last_ret", "last_error")}}

# ---------- 扫码登录 ----------
def qrcode_new():
    r = httpx.get(_base_url() + "/ilink/bot/get_bot_qrcode",
                  params={"bot_type": 3}, headers=_hdrs(auth=False), timeout=15)
    r.raise_for_status()
    d = r.json()
    token = d.get("qrcode", "")
    payload = d.get("qrcode_img_content", "")
    _log("取码: qrcode=%s... img_content=%s..." % (str(token)[:12], str(payload)[:40]))
    if not token or not payload:
        raise RuntimeError("iLink 返回异常: " + json.dumps(d, ensure_ascii=False)[:200])
    if payload.startswith("data:image") or payload.startswith("iVBOR"):
        return {"qrcode": token, "qr_png": payload.split(",")[-1]}
    import qrcode
    img = qrcode.make(payload)   # qrcode_img_content 是待编码URL字符串(非图片), 需生成PNG
    buf = io.BytesIO(); img.save(buf, format="PNG")
    return {"qrcode": token, "qr_png": base64.b64encode(buf.getvalue()).decode()}

def qrcode_poll(token):
    r = httpx.get(_base_url() + "/ilink/bot/get_qrcode_status",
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
        _log("绑定成功: bot=%s token=%s..." % (c["ilink_bot_id"], str(c["bot_token"])[:16]))
    return {"status": st}

def unbind():
    with _LOCK:                  # RLock: 内部 _save_cred 再入安全, v1 在此死锁
        _save_cred({})
    _log("已解绑, 凭据文件已清空")
    return {"ok": True}

# ---------- 发消息(回复模式: 必须携带最近入站消息的 context_token) ----------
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
    body = {"msg": {"to_user_id": ctx.get("from_user_id", ""),
                    "client_id": _uuid.uuid4().hex,
                    "message_type": 2, "message_state": 2,
                    "context_token": ctok,
                    "item_list": [{"type": 1, "text_item": {"text": str(text)[:1800]}}]},
            "base_info": {"channel_version": VERSION}}
    try:
        r = httpx.post(_base_url() + "/ilink/bot/sendmessage", json=body, headers=_hdrs(), timeout=20)
        try: d = r.json()
        except Exception: d = {}
        ret = d.get("ret", d.get("errcode", r.status_code))
        _log("send_text → HTTP %s ret=%s %s" % (r.status_code, ret, json.dumps(d, ensure_ascii=False)[:120]))
        if ret == -14 or d.get("errcode") == -14:
            with _LOCK:
                c = _cred(); c["expired"] = True; _save_cred(c)
            return {"ok": False, "detail": "会话过期(-14), 请重新扫码绑定"}
        if ret == 0:
            return {"ok": True, "detail": "已发送"}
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
    ctok = body.get("context_token") or body.get("contexttoken") or ""
    _log("收到消息: from=%s text=%r ctx=%s" % (frm, text[:40], "有" if ctok else "无"))
    with _LOCK:                  # RLock: 内部保存再入安全, v1 在此死锁
        c = _cred()
        c["last_ctx"] = {"context_token": ctok, "from_user_id": frm,
                         "ts": time.strftime("%m-%d %H:%M:%S")}
        c["expired"] = False
        _save_cred(c)
    if not text: return
    low = text.strip().lower()
    if low in ("ping", "test"):
        send_text("pong ✓ WorkBuddy 微信通道正常 " + time.strftime("%H:%M:%S"))
    elif low in ("状态", "status"):
        s = state()
        send_text("WorkBuddy: 绑定=%s 过期=%s 轮询%s次/异常%s次 最近入站=%s" %
                  (s["bound"], s["expired"], s["diag"]["poll_count"], s["diag"]["err_count"], s["last_msg_at"]))
    else:
        send_text("已收到: %s\n(看门狗通道就绪, 关键词: ping / 状态)" % text[:80])

def _poll_loop():
    _log("守护线程启动, 等待绑定凭据...")
    consec_fail = 0
    timeout_s = 40.0
    announced = False
    while not STOP:
        c = _cred()
        if not c.get("bot_token"):
            announced = False
            time.sleep(15); continue
        cursor = c.get("cursor", "")
        if not announced:
            _log("开始轮询: 游标长度=%d base=%s" % (len(cursor), _base_url()))
            announced = True
        body = {"get_updates_buf": cursor, "base_info": {"channel_version": VERSION}}
        try:
            r = httpx.post(_base_url() + "/ilink/bot/getupdates", json=body,
                           headers=_hdrs(), timeout=timeout_s)
            try: d = r.json()
            except Exception: d = {}
            ret = d.get("ret", d.get("errcode", r.status_code))
            msgs = d.get("msgs") or []
            new_cursor = d.get("get_updates_buf") or ""
            _DIAG["poll_count"] += 1
            _DIAG["last_poll_at"] = time.strftime("%H:%M:%S")
            _DIAG["last_status"] = r.status_code
            _DIAG["last_ret"] = ret
            lpt = d.get("longpolling_timeout_ms")
            if isinstance(lpt, (int, float)) and lpt > 3000:
                timeout_s = lpt / 1000.0 + 10.0
            if r.status_code == 200 and ret == 0:
                consec_fail = 0
                if _DIAG.get("last_error"): _log("轮询恢复正常")
                _DIAG["last_error"] = ""
                if new_cursor and new_cursor != cursor:
                    with _LOCK:
                        c2 = _cred(); c2["cursor"] = new_cursor; _save_cred(c2)
                if msgs:
                    _DIAG["msg_count"] += len(msgs)
                    _log("收到 %d 条消息" % len(msgs))
                for m in msgs:
                    try: _handle_msg(m)
                    except Exception as e:
                        _log("处理消息异常: %r" % e)
                time.sleep(0.2); continue
            consec_fail += 1
            _DIAG["err_count"] += 1
            head = json.dumps(d, ensure_ascii=False)[:180] if d else (r.text or "")[:180]
            _DIAG["last_error"] = "HTTP %s ret=%s" % (r.status_code, ret)
            _DIAG["last_resp_head"] = head
            _log("getupdates 异常(第%d次): HTTP %s ret=%s body=%s" % (consec_fail, r.status_code, ret, head))
            if ret == -14 or d.get("errcode") == -14:
                with _LOCK:
                    c2 = _cred(); c2["expired"] = True; _save_cred(c2)
                _log("会话过期(-14), 已标记 —— 请重新扫码")
                time.sleep(60); continue
            time.sleep(30 if consec_fail >= 3 else 2)
        except Exception as e:
            consec_fail += 1
            _DIAG["err_count"] += 1
            _DIAG["last_error"] = repr(e)[:120]
            _log("getupdates 网络异常(第%d次): %r" % (consec_fail, e))
            time.sleep(30 if consec_fail >= 3 else 2)

def start_poll():
    global _STARTED
    if _STARTED: return
    _STARTED = True
    threading.Thread(target=_poll_loop, daemon=True, name="ilink-poll").start()