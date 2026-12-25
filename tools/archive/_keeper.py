import time
import numpy as np, sounddevice as sd
buf = (np.random.default_rng(42).standard_normal(16000*30) * 0.002).astype("float32")
sd.play(buf, 16000, loop=True)
print("[keeper] ON: amp=0.002 (int16 RMS≈38) 30s循环 — 自持到~03:45", flush=True)
time.sleep(36000)
sd.stop()
print("[keeper] 10小时到点 OFF", flush=True)
