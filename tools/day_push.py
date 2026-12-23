# tools/day_push.py - 白天班报 v0.3: pythonw下stdout守卫(修lost sys.stdout) + 模型钉small(夜班同款)
import subprocess, sys, json, time, datetime as dt
from pathlib import Path
WB    = Path(__file__).resolve().parent.parent
DATA  = WB / "data"
LOGF  = DATA / "day_push.log"
try:
    if sys.stdout is None:
        sys.stdout = open(LOGF, "a", encoding="utf-8")
        sys.stderr = sys.stdout
except Exception:
    pass
try: sys.stdout.reconfigure(encoding="utf-8")
except Exception: pass

TRS   = Path.home() / "Recordings" / "transcripts"
STATE = DATA / "day_push_state.json"
LOGD  = DATA / "digest"
PY    = WB / ".venv" / "Scripts" / "python.exe"
CAP   = 2000

if not (13 <= dt.datetime.now().hour <= 23):
    sys.exit(0)

last = 0.0
if STATE.exists():
    try: last = json.loads(STATE.read_text(encoding="utf-8")).get("last_ts", 0.0)
    except Exception: last = 0.0
if last == 0.0:
    last = time.time() - 3*3600

r = subprocess.run([str(PY), str(WB/"tools"/"transcribe.py"), "--model", "small"], capture_output=True, text=True)
print("transcribe rc=", r.returncode, (r.stdout or r.stderr or "")[-150:])

picked = []
if TRS.exists():
    picked = sorted(p for p in TRS.glob("event_*.md") if p.stat().st_mtime > last)
if not picked:
    print("no new transcripts"); sys.exit(0)

t0 = dt.datetime.fromtimestamp(picked[0].stat().st_mtime)
lines = [f"# 白天班报 {dt.datetime.now():%m-%d %H:%M}", f"覆盖转写: {t0:%m-%d %H:%M} 起, 共 {len(picked)} 份", ""]
for p in picked:
    txt = p.read_text(encoding="utf-8", errors="ignore").strip()
    if len(txt) > CAP: txt = txt[:CAP] + f" ...[截断,全文: {p.name}]"
    lines += [f"## {p.stem}", txt, ""]
LOGD.mkdir(parents=True, exist_ok=True)
out = LOGD / f"{dt.datetime.now():%Y%m%d}_{dt.datetime.now():%H%M}_白天班报.md"
out.write_text("\n".join(lines), encoding="utf-8")
STATE.write_text(json.dumps({"last_ts": time.time()}), encoding="utf-8")
print("digest:", out.name, "-> pusher 60秒内投递")
