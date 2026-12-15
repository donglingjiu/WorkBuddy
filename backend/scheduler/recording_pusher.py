# -*- coding: utf-8 -*-
"""recording_pusher - 录音班次摘要推送 (v1: 每晚一条 send_text, 零模型, 额度1条/晚)
班后静默(QUIET_MINUTES)且出了班窗(18:00-03:00)则汇总推送; 台账防重发; 重启自动补发。
启动: main.py 里 start() (挂载点待接)。
"""
import os, json, time, datetime, threading

RECORD_DIR = os.path.join(os.path.expanduser("~"), "Recordings")
LEDGER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "recorder_push.json")
CHECK_INTERVAL = 60      # 秒
QUIET_MINUTES = 20       # 无新文件达此分钟数视为班次结束
BPS = 32000              # 16k单声道16bit ≈ 32000 字节/秒

def _in_shift(now):
    return now.hour >= 18 or now.hour < 3

def _load():
    d = {"sent": {}}
    try: d = json.load(open(LEDGER, encoding="utf-8"))
    except Exception: pass
    cut = (datetime.datetime.now() - datetime.timedelta(days=8)).isoformat()
    d["sent"] = {k: v for k, v in d.get("sent", {}).items() if str(v) >= cut}
    return d

def _save(d):
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    json.dump(d, open(LEDGER, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

def _scan():
    try: return [f for f in os.listdir(RECORD_DIR) if f.lower().endswith(".wav")]
    except Exception: return []

def _summary(files):
    total = 0
    for f in files:
        try: total += os.path.getsize(os.path.join(RECORD_DIR, f))
        except Exception: pass
    return "录音班次报告: %d 段 / %.1f 小时 / %.2f GB (留存 Recordings, 保留7天)" % (
        len(files), total / BPS / 3600.0, total / 1073741824.0)

def _loop():
    while True:
        try:
            now = datetime.datetime.now()
            pending = [f for f in _scan() if f not in _load()["sent"]]
            if pending and not _in_shift(now):
                newest = max(os.path.getmtime(os.path.join(RECORD_DIR, f)) for f in pending)
                if (time.time() - newest) > QUIET_MINUTES * 60:
                    from backend.connectors import wechat_ilink as W
                    msg = _summary(pending)
                    try:
                        W.send_text(msg)   # send_text 自带 _quota_tick, 额度自动记账
                        d = _load(); ts = now.isoformat(timespec="seconds")
                        d["sent"].update({f: ts for f in pending}); _save(d)
                        print("[pusher] 班报已推: %s" % msg)
                    except Exception as e:
                        print("[pusher] 推送失败, 下轮重试: %r" % e)
        except Exception as e:
            print("[pusher] 循环异常: %r" % e)
        time.sleep(CHECK_INTERVAL)

_started = False
def start():
    global _started
    if _started: return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="recording-push").start()