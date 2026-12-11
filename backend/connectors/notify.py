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


# ===== v1.6.4a wechat 通道: 末尾包装原 push_all(不触碰原函数体, 缩进零依赖) =====
import asyncio as _aio

_push_all_orig = push_all

async def push_all(title, msg="", channels=None, event=""):
    r = await _push_all_orig(title, msg, channels, event)
    ch = channels if channels is not None else ["desktop"]
    if "wechat" in ch:
        try:
            from backend.connectors import wechat_ilink as _il
            _text = (title + chr(10) + msg).strip()[:1800]
            await _aio.to_thread(_il.send_text, _text)
        except Exception:
            pass
    return r
