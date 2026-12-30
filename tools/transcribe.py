# -*- coding: utf-8 -*-
"""transcribe - 录音转写 (faster-whisper, 本地免费)
用法: python tools/transcribe.py [--model small] [--date 20261215] [--lang zh]
输出: ~/Recordings/transcripts/<wav名>.md (带[分:秒]时间戳; 同名已存在=跳过, 幂等)
退出码: 0=OK 2=无待转 3=模型加载失败
"""
# --- P8a bootstrap: GBK管道雷与pythonw雷双拆 (同 vad 的 P3a 方案) ---
import sys as _sys
from pathlib import Path as _P
_LOGD = _P(__file__).resolve().parent.parent / "data" / "logs"
_LOGD.mkdir(parents=True, exist_ok=True)
if _sys.stdout is None: _sys.stdout = open(_LOGD / "transcribe.log", "a", encoding="utf-8", buffering=1)
if _sys.stderr is None: _sys.stderr = open(_LOGD / "transcribe.log", "a", encoding="utf-8", buffering=1)
try:
    _sys.stdout.reconfigure(errors="replace"); _sys.stderr.reconfigure(errors="replace")
except Exception:
    pass

import os
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")  # 国内镜像, 必须在import前
import sys, glob, argparse

REC = os.path.join(os.path.expanduser("~"), "Recordings")
OUT = os.path.join(REC, "transcripts")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=REC)
    ap.add_argument("--model", default="small")   # tiny=冒烟秒转 / small=夜转正选 / medium=慢但准
    ap.add_argument("--date", default=None)
    ap.add_argument("--lang", default="zh")
    a = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    wavs = sorted(glob.glob(os.path.join(a.dir, "*.wav")))
    if a.date:
        wavs = [w for w in wavs if a.date in os.path.basename(w)]
    todo = [w for w in wavs if not os.path.exists(
        os.path.join(OUT, os.path.splitext(os.path.basename(w))[0] + ".md"))]
    if not todo:
        print("无待转文件 (全部已转或目录空)"); return 2

    try:
        from faster_whisper import WhisperModel
    except ImportError as e:
        print("缺库: pip install faster-whisper (%r)" % e); return 3
    print("加载模型 %s (首次会下载, tiny~75MB/small~460MB)..." % a.model)
    model = WhisperModel(a.model, device="cpu", compute_type="int8")

    ok = 0
    for w in todo:
        name = os.path.basename(w)
        md = os.path.join(OUT, os.path.splitext(name)[0] + ".md")
        print("[%s] 转写中..." % name)
        try:
            _rms = 0.0
            try:
                import wave as _wf
                import numpy as _np
                _wv = _wf.open(w, "rb")
                _d = _np.frombuffer(_wv.readframes(_wv.getnframes()), dtype=_np.int16).astype("float64")
                _wv.close()
                _rms = float(_np.sqrt(_np.mean(_d * _d))) if _d.size else 0.0
            except Exception:
                pass
            print("  [音源 RMS=%.1f]%s" % (_rms, "  <- 纯静音(静音/无声播放), loopback录到空气" if _rms < 100 else ("" if _rms < 400 else "  <- 有实际内容")))
            segs_raw, info = model.transcribe(
                w, language=a.lang, vad_filter=True,
                vad_parameters=dict(min_silence_duration_ms=500, speech_pad_ms=200, max_speech_duration_s=28),
                condition_on_previous_text=False,
        initial_prompt='以下是普通话的对话。',
                temperature=0.0,
                no_speech_threshold=0.45,
                compression_ratio_threshold=2.0,
            )
            import re as _re_bad
            _BAD = _re_bad.compile(r"字幕\s*by|Subtitles?\s*by|Amara\.org|请不吝点赞|谢谢观看|感谢观看|字幕制作|索兰娅")
            segs = (s for s in segs_raw if not _BAD.search(s.text))
            lines = ["# %s" % os.path.splitext(name)[0], "",
                     "- 时长: %.1f 分钟 | 模型: %s" % (info.duration / 60.0, a.model), ""]
            for s in segs:
                m, sec = divmod(int(s.start), 60)
                lp=getattr(s,"avg_logprob",0.0); import re as _re; fl="循" if _re.search(r"(.+?)\1\1\1\1\1\1", s.text) else ("稳" if lp>-0.5 else ("疑" if lp>-1.0 else "险"))
lines.append("[%02d:%02d|%s] %s" % (m, sec, fl, s.text.strip()))
            open(md, "w", encoding="utf-8").write("\n".join(lines) + "\n")
            ok += 1
            print("  -> %s (%d 段)%s" % (md, len(lines) - 4, "" if len(lines) > 4 else "  ⚠ 0段语音: 轻语音RMS≈环境底噪(40-70)属正常; 有无人声以段数与稳/疑/险为准"))
        except Exception as e:
            print("  x 失败: %r" % e)
    print("完成: %d/%d 成功, 输出 %s" % (ok, len(todo), OUT))
    return 0

if __name__ == "__main__":
    sys.exit(main())




