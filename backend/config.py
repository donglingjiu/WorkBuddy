import os, yaml
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
for d in ("skills","tasks","history","tasks/logs"):
    (DATA / d).mkdir(parents=True, exist_ok=True)
_p = ROOT / "config" / "config.yaml"
_cfg = {}
if _p.exists():
    _cfg = yaml.safe_load(_p.read_text(encoding="utf-8")) or {}
_mf = ROOT / "config" / "models.yaml"
_mcache = {"mtime": None, "data": {}}
def _load_models():
    try:
        mt = _mf.stat().st_mtime
        if mt != _mcache["mtime"]:
            _mcache["data"] = yaml.safe_load(_mf.read_text(encoding="utf-8")) or {}
            _mcache["mtime"] = mt
    except Exception:
        pass
    return _mcache["data"]
def get(path, default=None):
    cur = _cfg
    for k in path.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur
def save(path, value):
    keys = path.split("."); cur = _cfg
    for k in keys[:-1]:
        cur = cur.setdefault(k, {})
    cur[keys[-1]] = value
    if not _p.exists(): _p.write_text("", encoding="utf-8")
    _p.write_text(yaml.dump(_cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
def models_registry(): return _load_models().get("models", {})
def default_model(): return _load_models().get("default_model", "hunyuan")
def model_api_key(mid):
    reg = models_registry().get(mid, {})
    v = os.environ.get(reg.get("key_env",""), "")
    if v: return v
    k = (get("api_keys") or {}).get(mid, "")
    if k: return k
    env_name = reg.get("key_env", "")
    if env_name:
        keys = get("api_keys") or {}
        for oid, oreg in models_registry().items():
            if oreg.get("key_env") == env_name and keys.get(oid):
                return keys[oid]
    return ""
def set_model_api_key(mid, key):
    keys = get("api_keys") or {}; keys[mid] = key; save("api_keys", keys)

def set_default_model(mid):
    # v1.9.6: UI模型选择持久化 — 写models.yaml并失效mtime缓存; 任务(model为空)经default_model()自动跟随
    d = _load_models() or {}
    d["default_model"] = mid
    _mf.write_text(yaml.safe_dump(d, allow_unicode=True, sort_keys=False), encoding="utf-8")
    _mcache["mtime"] = None
