import wave, sys, numpy as np
w = wave.open(sys.argv[1]); sr = w.getframerate(); n = w.getnframes()
x = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32)
sec = int(len(x)/sr)
print(f"{sys.argv[1]}  {sec}s sr={sr}")
for i in range(sec):
    s = x[i*sr:(i+1)*sr]
    r = float(np.sqrt((s*s).mean())) if len(s) else 0.0
    print(f"{i:3d}s {r:7.1f} " + "#"*int(r/6))
