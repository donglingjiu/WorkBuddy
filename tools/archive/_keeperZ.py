import time
import numpy as np, sounddevice as sd
sd.play(np.zeros(16000*30, dtype="float32"), 16000, loop=True)
print("[keeperZ] ON amp=0 30s-loop (acoustic ZERO)", flush=True)
time.sleep(36000); sd.stop()
