# -*- coding: utf-8 -*-
"""recorder_vad.py v2.1-mic [小时] \u2014 \u9ea6\u514b\u98ce\u58f0\u63a7\u5f55\u97f3(\u5f55\u97f3\u7b14\u6a21\u5f0f)
\u73af\u5883\u58f0\u8d85\u9600\u503c\u5373\u5f55, \u9759\u97f310s\u6536\u6bb5; pre-roll 2s; <3s\u4e22\u5f03; \u5355\u4e8b\u4ef6>10min\u81ea\u52a8\u5206\u6bb5
\u7528\u6cd5: python tools/recorder_vad.py [小时=0\u65e0\u9650] [T_ON\u8986\u76d6]
"""
import ctypes, json, sys, time, wave
from pathlib import Path
import numpy as np, sounddevice as sd
# --- P3a bootstrap: stdout双保险 (pythonw=None->文件; GBK管道->replace) ---
_LF = Path(__file__).resolve().parent.parent / "data" / "logs" / "vad.log"
_LF.parent.mkdir(parents=True, exist_ok=True)
if sys.stdout is None: sys.stdout = open(_LF, "a", encoding="utf-8", buffering=1)
if sys.stderr is None: sys.stderr = open(_LF, "a", encoding="utf-8", buffering=1)
try:
    sys.stdout.reconfigure(errors="replace"); sys.stderr.reconfigure(errors="replace")
except Exception:
    pass
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
if _k32.CreateMutexW(None, False, "WorkBuddy_vad_mutex") and ctypes.get_last_error() == 183:
    print("[vad] \u5df2\u6709\u5b9e\u4f8b\u5728\u8dd1, \u9000\u51fa"); raise SystemExit(0)
SR, BL, PRE_BL, SILENCE_BL, MAXSEC = 16000, 1600, 20, 100, 600.0
OUT = Path.home() / "Recordings"; META = OUT / "events.jsonl"
ins = [i for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0
       and ("\u9ea6\u514b\u98ce" in d["name"] or "mic" in d["name"].lower()) and "\u626c\u58f0\u5668" not in d["name"]]
if not ins: print("!! \u672a\u627e\u5230\u9ea6\u514b\u98ce"); raise SystemExit(1)
DEV = sd.default.device[0] if sd.default.device[0] in ins else ins[0]
try:
    cal = sd.rec(int(15*SR), samplerate=SR, device=DEV, channels=1, dtype="int16"); sd.wait()
except Exception as e:
    print("!! 16k/1ch\u6253\u5f00\u5931\u8d25(%r)" % e); raise SystemExit(1)
base = float(np.sqrt((cal.astype("float64")**2).mean()))
T_ON = float(sys.argv[2]) if len(sys.argv) > 2 else max(120.0, base*2.2)
T_OFF = T_ON*0.6
print("[vad] dev=%d %s | \u73af\u5883=%.1f -> T_ON=%.0f T_OFF=%.0f" % (DEV, sd.query_devices(DEV)["name"], base, T_ON, T_OFF), flush=True)
G = {"ring": [], "wf": None, "name": None, "ts": None, "sil": 0, "n": 0, "t0": 0.0, "pk": 0.0}
def close():
    w = G["wf"]; dur = time.time()-G["t0"]; w.close(); G["wf"] = None
    p = Path(G["name"])
    if dur < 3.0:
        p.unlink(missing_ok=True); print("[drop] %s %.1fs<3s" % (p.name, dur), flush=True)
    else:
        META.open("a", encoding="utf-8").write(json.dumps({"start": G["ts"], "dur": round(dur,1), "peak_rms": round(G["pk"])}, ensure_ascii=False)+"\n")
        print("[event] %s %.0fs peak=%.0f" % (p.name, dur, G["pk"]), flush=True)
def start(rms):
    G["ts"] = time.strftime("%Y%m%d_%H%M%S"); G["n"] += 1
    p = OUT / ("event_%s.wav" % G["ts"]); G["name"] = str(p)
    w = wave.open(str(p), "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
    for b in G["ring"]: w.writeframes(b.tobytes())
    G["wf"] = w; G["sil"] = 0; G["pk"] = rms; G["t0"] = time.time()
    print("[REC] %s" % p.name, flush=True)
def cb(ind, frames, t, status):
    if ind.ndim > 1: ind = ind.mean(axis=1).astype("int16")
    rms = float(np.sqrt((ind.astype("float64")**2).mean()))
    G["ring"].append(ind.copy()); del G["ring"][:-PRE_BL]
    if G["wf"] is not None and time.time()-G["t0"] > MAXSEC: close()
    if G["wf"] is not None:
        G["wf"].writeframes(ind.tobytes()); G["pk"] = max(G["pk"], rms)
        if rms < T_OFF:
            G["sil"] += 1
            if G["sil"] >= SILENCE_BL: close()
        else: G["sil"] = 0
    elif rms >= T_ON: start(rms)
HOURS = float(sys.argv[1]) if len(sys.argv) > 1 else 0.0
OUT.mkdir(exist_ok=True)
try: ctx = sd.InputStream(device=DEV, samplerate=SR, channels=1, dtype="int16", blocksize=BL, callback=cb)
except Exception:
    ctx = sd.InputStream(device=DEV, samplerate=SR, channels=sd.query_devices(DEV)["max_input_channels"], dtype="int16", blocksize=BL, callback=cb)
with ctx:
    print("[vad] ON \u2014 \u58f0\u63a7\u5f55\u97f3\u4e2d (T_ON=%.0f)" % T_ON, flush=True)
    if HOURS > 0: time.sleep(HOURS*3600)
    else:
        while True: time.sleep(3600)
if G["wf"] is not None: close()
