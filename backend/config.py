import os, yaml
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
for d in ("skills","tasks","history","tasks/logs"):
    (DATA / d).mkdir(parents=True, exist_ok=True)
_p = ROOT / "config" / "config.yaml"
_cfg, _models = {}, {}
if _p.exists():
    _cfg = yaml.safe_load(_p.read_text(encoding="utf-8")) or {}
_mp = ROOT / "config" / "models.yaml"
if _mp.exists():
    _models = yaml.safe_load(_mp.read_text(encoding="utf-8")) or {}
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
def models_registry(): return _models.get("models", {})
def default_model(): return _models.get("default_model", "hunyuan")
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