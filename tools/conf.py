import sys
from faster_whisper import WhisperModel
m = WhisperModel(sys.argv[2] if len(sys.argv)>2 else "small", device="cpu", compute_type="int8")
segs, info = m.transcribe(sys.argv[1], language="zh", vad_filter=True,
    condition_on_previous_text=False, initial_prompt="以下是普通话的对话。",
    temperature=0.0, no_speech_threshold=0.45)
for s in segs:
    flag = "稳" if s.avg_logprob > -0.5 else ("疑" if s.avg_logprob > -1.0 else "险")
    print(f"[{s.start:05.1f}-{s.end:05.1f}] logprob={s.avg_logprob:+.2f} cr={s.compression_ratio:.1f} {flag} | {s.text}")
