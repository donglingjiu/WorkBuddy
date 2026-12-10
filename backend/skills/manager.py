import re, time
from pathlib import Path
from backend import config as cfg
BUILTIN = Path(__file__).parent / "builtin"
USERDIR = cfg.DATA / "skills"; USERDIR.mkdir(parents=True, exist_ok=True)
def _parse(p: Path):
    text = p.read_text(encoding="utf-8"); meta, body = {}, text
    m = re.match(r"^---\s*\n([\s\S]*?)\n---\s*\n([\s\S]*)$", text)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1); meta[k.strip()] = v.strip()
        body = m.group(2)
    return {"id": p.stem, "name": meta.get("name", p.stem), "trigger": meta.get("trigger", ""),
            "builtin": p.parent == BUILTIN, "prompt": body.strip()}
def list_skills():
    return [_parse(p) for p in sorted(BUILTIN.glob("*.md"))] + [_parse(p) for p in sorted(USERDIR.glob("*.md"))]
def create(name, desc, prompt):
    safe = re.sub(r"[^\w\-]", "_", name)[:40] or ("skill_%d" % int(time.time()))
    (USERDIR / (safe + ".md")).write_text(
        "---\nname: %s\ntrigger: %s\n---\n\n%s\n" % (name, desc, prompt), encoding="utf-8")
    return {"id": safe, "name": name}
def delete(sid):
    p = USERDIR / (sid + ".md")
    if p.exists(): p.unlink(); return True
    return False
def render_for_prompt():
    blocks = ["### 技能: %s (%s)\n触发: %s\n%s" % (s["name"], s["id"], s["trigger"], s["prompt"][:1500])
              for s in list_skills()]
    return "\n\n".join(blocks) if blocks else ""