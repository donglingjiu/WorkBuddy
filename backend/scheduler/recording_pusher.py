# -*- coding: utf-8 -*-
"""recording_pusher - 录音班次摘要推送 (v1.1)
v1.1: send_text 返回 dict 不抛异常 -> 必须检查 res["ok"] 再记账 (修 v1 静默丢失bug)
      + 失败退避600秒防日志刷屏 + 启动挂载行(重启验证凭证)
"""
import os, json, time, datetime, threading

RECORD_DIR = os.path.join(os.path.expanduser("~"), "Recordings")
LEDGER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "recorder_push.json")
CHECK_INTERVAL = 60
QUIET_MINUTES = int(os.environ.get("PUSHER_QUIET_MIN", "20"))  # 测试钩子
FAIL_BACKOFF = 600
BPS = 32000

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
        backoff = 0
        try:
            now = datetime.datetime.now()
            sent = _load()["sent"]
            pending = [f for f in _scan() if f not in sent]
            if pending and not _in_shift(now):
                newest = max(os.path.getmtime(os.path.join(RECORD_DIR, f)) for f in pending)
                if (time.time() - newest) > QUIET_MINUTES * 60:
                    from backend.connectors import wechat_ilink as W
                    msg = _summary(pending)
                    try:
                        res = W.send_text(msg)
                    except Exception as e:
                        res = {"ok": False, "detail": "异常 %r" % e}
                    if isinstance(res, dict) and res.get("ok"):
                        d = _load(); ts = now.isoformat(timespec="seconds")
                        d["sent"].update({f: ts for f in pending}); _save(d)
                        print("[pusher] 班报已推: %s" % msg)
                    else:
                        det = res.get("detail") if isinstance(res, dict) else repr(res)
                        print("[pusher] 推送未成功(%s), %d秒后重试 — 若提示激活, 请在微信里给bot发条消息" % (det, FAIL_BACKOFF))
                        backoff = FAIL_BACKOFF
        except Exception as e:
            print("[pusher] 循环异常: %r" % e)
        print("[trace] loop-tick", __import__("time").strftime("%H:%M:%S"), flush=True)
        print("[trace] loop-tick", __import__("time").strftime("%H:%M:%S"), flush=True)
        # --- v1.4: digest 晨报推送 (P27加固: utf-8-sig容错读取+毒文件隔离+全路径可见) ---
        try:
            import glob as _g
            _dig = _g.glob(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data", "digest", "*.md"))
            if _dig:
                print("[trace] digest-block-enter glob-count=%d" % len(_dig), flush=True)
                _d = _load()
                _sent = _d.get("digest_sent", {})
                _target = None
                for _cand in sorted(_dig, key=os.path.getmtime, reverse=True):
                    try:
                        _txt = open(_cand, encoding="utf-8-sig").read().strip()
                    except Exception as _re:
                        try:
                            os.rename(_cand, _cand + ".bad")
                        except Exception:
                            pass
                        print("[trace] digest-quarantine %s (%r)" % (os.path.basename(_cand), _re), flush=True)
                        continue
                    if os.path.basename(_cand) in _sent:
                        continue
                    _target = _cand
                    break
                if _target:
                    if len(_txt) > 1800:
                        _txt = _txt[:1800] + "\n…(已截断, 完整版见 data/digest)"
                    _msg = "%s %s\n%s" % (("班报" if "班报" in os.path.basename(_target) else "晨报"), os.path.basename(_target), _txt)
                    from backend.connectors import wechat_ilink as _W
                    try:
                        _res = _W.send_text(_msg)
                    except Exception as _e:
                        _res = {"ok": False, "detail": "异常 %r" % _e}
                    if isinstance(_res, dict) and _res.get("ok"):
                        _d.setdefault("digest_sent", {})[os.path.basename(_target)] = datetime.datetime.now().isoformat(timespec="seconds")
                        _save(_d)
                        print("[pusher] 晨报已推: %s" % os.path.basename(_target), flush=True)
                    else:
                        print("[pusher] 晨报推送未成功(%s), 下轮重试" % (_res.get("detail") if isinstance(_res, dict) else repr(_res)), flush=True)
                else:
                    print("[trace] digest-no-target", flush=True)
            else:
                print("[trace] digest-glob-empty", flush=True)
        except Exception as _e:
            print("[pusher] digest检查异常: %r" % _e, flush=True)
        time.sleep(CHECK_INTERVAL + backoff)

_started = False
def start():
    global _started
    if _started: return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="recording-push").start()
    print("[pusher] 守护线程已挂载 (扫描 %s, 班窗18:00-03:00, 静默%d分钟判收工)" % (RECORD_DIR, QUIET_MINUTES))