# tools/day_push.py - 白天班报: 班末->增量转写->打包->推手机 v0.1
import subprocess, sys, json, time, datetime as dt
from pathlib import Path
try: sys.stdout.reconfigure(encoding="utf-8")
except Exception: pass

WB    = Path(__file__).resolve().parent.parent
TRS   = Path.home() / "Recordings" / "transcripts"
DATA  = WB / "data"
STATE = DATA / "day_push_state.json"
LOGD  = DATA / "digest"
PY    = WB / ".venv" / "Scripts" / "python.exe"
PUSH  = WB / "tools" / "send_latest_digest.py"
CAP   = 2000

if not (13 <= dt.datetime.now().hour <= 23):
    sys.exit(0)                      # 夜间守门: 01:55/03:55... 触发一律静默退出

last = 0.0
if STATE.exists():
    try: last = json.loads(STATE.read_text(encoding="utf-8")).get("last_ts", 0.0)
    except Exception: last = 0.0
if last == 0.0:
    last = time.time() - 3*3600      # 首跑只看最近3小时, 防历史倾销

r = subprocess.run([str(PY), str(WB/"tools"/"transcribe.py")], capture_output=True, text=True)
print("transcribe rc=", r.returncode, (r.stdout or r.stderr or "")[-150:])

picked = []
if TRS.exists():
    picked = sorted(p for p in TRS.glob("event_*.txt") if p.stat().st_mtime > last)
if not picked:
    print("no new transcripts"); sys.exit(0)

t0 = dt.datetime.fromtimestamp(picked[0].stat().st_mtime)
lines = [f"# 白天班报 {dt.datetime.now():%m-%d %H:%M}",
         f"覆盖转写: {t0:%m-%d %H:%M} 起, 共 {len(picked)} 份", ""]
for p in picked:
    txt = p.read_text(encoding="utf-8", errors="ignore").strip()
    if len(txt) > CAP: txt = txt[:CAP] + f" ...[截断,全文: {p.name}]"
    lines += [f"## {p.stem}", txt, ""]
LOGD.mkdir(parents=True, exist_ok=True)
out = LOGD / f"{dt.datetime.now():%Y%m%d}_{dt.datetime.now():%H%M}_白天班报.md"
out.write_text("\n".join(lines), encoding="utf-8")
print("digest:", out.name)

r2 = subprocess.run([str(PY), str(PUSH)], capture_output=True, text=True)
print("push rc=", r2.returncode, (r2.stdout or r2.stderr or "")[-300:])
if r2.returncode == 0:
    STATE.write_text(json.dumps({"last_ts": time.time()}), encoding="utf-8")
