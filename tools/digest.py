# -*- coding: utf-8 -*-
"""digest.py — 晨报: 班次wav(30min)+事件wav(event_) 聚合摘要"""
# --- P13 bootstrap: GBK管道雷/pythonw雷双拆 (同transcribe的P8a) ---
import sys as _sys
from pathlib import Path as _P
_LOGD = _P(__file__).resolve().parent.parent / "data" / "logs"
_LOGD.mkdir(parents=True, exist_ok=True)
if _sys.stdout is None: _sys.stdout = open(_LOGD / "digest.log", "a", encoding="utf-8", buffering=1)
if _sys.stderr is None: _sys.stderr = open(_LOGD / "digest.log", "a", encoding="utf-8", buffering=1)
try:
    _sys.stdout.reconfigure(errors="replace"); _sys.stderr.reconfigure(errors="replace")
except Exception:
    pass
import json, re, sys, time, wave
from pathlib import Path
import numpy as np
H = float(sys.argv[1]) if len(sys.argv) > 1 else 18.0
HOME = Path.home()
AUD = HOME / "WorkBuddy" / "data" / "audio"; DG = HOME / "WorkBuddy" / "data" / "digest"
REC = HOME / "Recordings"
SHIFT = re.compile(r"\d{8}_\d{4}_30min\.wav$"); EVT = re.compile(r"event_\d{8}_\d{6}\.wav$")
cut = time.time() - H * 3600
shifts = sorted([w for w in AUD.glob("*.wav") if SHIFT.match(w.name) and w.stat().st_mtime >= cut], key=lambda w: w.stat().st_mtime)
events = sorted([w for w in REC.glob("*.wav") if EVT.match(w.name) and w.stat().st_mtime >= cut], key=lambda w: w.stat().st_mtime)
seg = 0; spoken = []
for p in sorted([p for p in (REC / "transcripts").glob("*.md") if p.stat().st_mtime >= cut], key=lambda p: p.name):
    t = p.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"(\d+)\s*段", t) or re.search(r"段数[:：]\s*(\d+)", t)
    n = len(re.findall(r"^\[\d{2}:\d{2}\]", t, re.M)); seg += n
    if n:
        body = [l.strip() for l in t.splitlines() if l.strip() and not l.strip().startswith(("#", "(", "-"))]
        spoken.append("  %s | %d段 | %s" % (p.stem, n, body[0][:44] if body else ""))
span = (shifts[-1].stat().st_mtime - shifts[0].stat().st_mtime) / 60 if len(shifts) > 1 else 0
ok = span >= 0.8 * max(len(shifts), 1) * 30
tot = sum(w.stat().st_size for w in shifts + events)
print("[晨报] 近%.0f小时 | 班次件 %d (跨度%.0f分 %s) | 事件件 %d | 体积 %.2f GB" % (H, len(shifts), span, "✅实时" if ok else "🚨burst", len(events), tot / 1e9))
print("语音: %d 时段有声, 共 %d 段" % (len(spoken), seg))
print("\n".join(spoken) if spoken else "内容: 全夜静默 — 无会议/无通话/无播放")
ev = REC / "events.jsonl"
if ev.exists():
    rows = [json.loads(l) for l in ev.read_text(encoding="utf-8").splitlines() if l.strip()]
    print("事件明细: " + "; ".join("%s %ss peak%s" % (r["start"], r["dur"], r["peak_rms"]) for r in rows[-8:]))
DG.mkdir(parents=True, exist_ok=True)
out = DG / ("digest_%s.md" % time.strftime("%Y%m%d_%H%M"))
out.write_text("[晨报]\n" + ("\n".join(spoken) if spoken else "全夜静默") + "\n", encoding="utf-8")
print("已存:", out)
