"""Server酱 Turbo 适配器 —— 微信推送降级通道
iLink 会话过期/context_token 失效时兜底; sctapi.ftqq.com, 免费额度 5 条/天
"""
import json
import httpx
from backend import config as cfg

STORE = cfg.DATA / "serverchan.json"

def _key():
    try: return json.loads(STORE.read_text(encoding="utf-8")).get("sendkey", "")
    except Exception: return ""

def configured(): return bool(_key())

def set_key(k):
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps({"sendkey": (k or "").strip()}, ensure_ascii=False), encoding="utf-8")

def send(title, desp=""):
    k = _key()
    if not k: return {"ok": False, "detail": "未配置 Server酱 SendKey"}
    try:
        r = httpx.post("https://sctapi.ftqq.com/%s.send" % k,
                       data={"title": (title or "WorkBuddy")[:32], "desp": (desp or "")[:2800]},
                       timeout=15)
        d = r.json()
        if d.get("code") == 0: return {"ok": True, "detail": "已推送(Server酱)"}
        return {"ok": False, "detail": json.dumps(d, ensure_ascii=False)[:150]}
    except Exception as e:
        return {"ok": False, "detail": str(e)[:150]}