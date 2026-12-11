import asyncio, time, hashlib, hmac, base64, urllib.parse, threading, ctypes
import httpx
from backend import config as cfg
def desktop_notify(title, msg):
    def _pop():
        try: ctypes.windll.user32.MessageBoxW(0, msg, title, 0x40)
        except Exception: pass
    threading.Thread(target=_pop, daemon=True).start()
async def wecom(title, msg):
    url = cfg.get("notify.wecom_webhook")
    if not url: return
    async with httpx.AsyncClient(timeout=10) as c:
        await c.post(url, json={"msgtype": "markdown", "markdown": {"content": "**%s**\n%s" % (title, msg)}})
async def feishu(title, msg):
    url = cfg.get("notify.feishu_webhook")
    if not url: return
    async with httpx.AsyncClient(timeout=10) as c:
        await c.post(url, json={"msg_type": "text", "content": {"text": "%s\n%s" % (title, msg)}})
async def dingtalk(title, msg):
    url = cfg.get("notify.dingtalk_webhook")
    if not url: return
    if "secret=" in url:
        secret = url.split("secret=")[1].split("&")[0]
        ts = str(round(time.time() * 1000))
        sign = base64.b64encode(hmac.new(secret.encode(), ("%s\n%s" % (ts, secret)).encode(), hashlib.sha256).digest()).decode()
        url = url + "&timestamp=" + ts + "&sign=" + urllib.parse.quote_plus(sign)
    async with httpx.AsyncClient(timeout=10) as c:
        await c.post(url, json={"msgtype": "text", "text": {"content": "%s\n%s" % (title, msg)}})
async def push_all(title, msg, channels=None):
    channels = channels or ["desktop"]
    if "desktop" in channels and cfg.get("notify.desktop", True): desktop_notify(title, msg)
    if "wecom" in channels: await wecom(title, msg)
    if "feishu" in channels: await feishu(title, msg)
    if "dingtalk" in channels: await dingtalk(title, msg)
# ===== v1.8.0a wechat 通道包装(签名自适应: 原函数位置参数上限3, 不再假设4参) =====
import asyncio as _aio
import inspect as _insp

_push_all_orig = push_all
_orig_n = len(_insp.signature(_push_all_orig).parameters)

async def push_all(title, msg="", channels=None, event=""):
    _third = channels if channels is not None else event
    if _orig_n >= 3:
        r = await _push_all_orig(title, msg, _third)
    else:
        r = await _push_all_orig(title, msg)
    _ch = channels if channels is not None else ["desktop"]
    if "wechat" in _ch:
        try:
            from backend.connectors import wechat_ilink as _il
            await _aio.to_thread(_il.send_text, ("%s\n%s" % (title, msg)).strip()[:1800])
        except Exception:
            pass
    return r
