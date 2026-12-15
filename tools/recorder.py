# -*- coding: utf-8 -*-
"""recorder - 定时录音留存 (零模型, 纯机械; v1.12 命令任务类型后可收编为 WorkBuddy 原生任务)
用法:
  python tools/recorder.py --test 5                  # 自检5秒: 打印输入设备与峰值音量
  python tools/recorder.py --minutes 540 --chunk 30  # 录9小时, 每30分钟一个文件
选项: --outdir ~/Recordings  --rate 16000  --keep-days 7 (0=不清GC)
体积: 16k单声道 ≈ 1.9MB/分钟 (540分钟 ≈ 1.0GB/天)
"""
import os, sys, argparse, datetime, wave

def gc_old(outdir, days):
    if days <= 0: return
    now = datetime.datetime.now().timestamp()
    n = 0
    for f in os.listdir(outdir):
        if f.lower().endswith(".wav"):
            p = os.path.join(outdir, f)
            try:
                if now - os.path.getmtime(p) > days * 86400:
                    os.remove(p); n += 1
            except Exception: pass
    if n: print("[gc] 清理超龄录音 %d 个 (> %d 天)" % (n, days))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", type=int, default=0)
    ap.add_argument("--minutes", type=float, default=0)
    ap.add_argument("--chunk", type=float, default=30)
    ap.add_argument("--outdir", default=os.path.join(os.path.expanduser("~"), "Recordings"))
    ap.add_argument("--rate", type=int, default=16000)
    ap.add_argument("--keep-days", type=int, default=7)
    a = ap.parse_args()
    import numpy as np, sounddevice as sd; _LB = next((i for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0 and "电脑扬声器" in d["name"]), None); print("[采集] 绑定: %s" % (("loopback %d %s" % (_LB, sd.query_devices(_LB)["name"])) if _LB is not None else "未找到loopback -> 回落默认输入"), flush=True)

    if a.test:
        print("[test] 输入设备: %s" % sd.query_devices(kind="input")["name"])
        print("[test] 正在监听 %d 秒, 请正常说话..." % a.test)
        rec = sd.rec(int(a.test * a.rate), samplerate=a.rate, channels=1, dtype="int16", device=_LB)
        sd.wait()
        print("[test] 峰值=%d (安静<200; 正常说话应>1000; 恒为0=查Windows隐私麦克风设置)" % int(np.abs(rec).max()))
        sys.exit(0)

    if a.minutes <= 0:
        print(__doc__); sys.exit(1)
    os.makedirs(a.outdir, exist_ok=True)
    gc_old(a.outdir, a.keep_days)
    print("[rec] %s 开始: 共%g分钟, 每%g分钟一个文件 -> %s"
          % (datetime.datetime.now().strftime("%m-%d %H:%M"), a.minutes, a.chunk, a.outdir))
    remain, files = int(a.minutes * 60), []
    while remain > 0:
        secs = min(int(a.chunk * 60), remain); remain -= secs
        path = os.path.join(a.outdir, datetime.datetime.now().strftime("%Y%m%d_%H%M") + "_%dmin.wav" % max(secs // 60, 1))
        rec = sd.rec(int(secs * a.rate), samplerate=a.rate, channels=1, dtype="int16", device=_LB)
        sd.wait()
        with wave.open(path, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(a.rate)
            w.writeframes(rec.tobytes())
        files.append(path)
        print("[rec] %s (%.1f MB)" % (os.path.basename(path), os.path.getsize(path) / 1048576.0))
    print("[rec] 完成: %d 个文件" % len(files))

if __name__ == "__main__":
    main()
