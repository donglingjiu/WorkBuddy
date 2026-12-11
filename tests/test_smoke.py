# -*- coding: utf-8 -*-
"""v1.8.3 冒烟: 钉死 v1.8.2 禁止清单加固(绕过路径永不复发) + 沙箱三路径 + wrapper签名"""
from pathlib import Path
import inspect

from backend.sandbox import classify, state

def test_forbidden_format_colon_optional():
    assert classify("format d:")[0] == "forbidden"
def test_forbidden_format_no_colon():
    assert classify("format d")[0] == "forbidden"   # v1.8.2: 聊天吞冒号回归
def test_forbidden_bare_format():
    assert classify("format")[0] == "forbidden"      # v1.8.2: 裸format入禁
def test_forbidden_shutdown():
    assert classify("shutdown /s")[0] == "forbidden"
def test_high_del():
    assert classify("del test123.txt")[0] == "high"
def test_safe_python():
    assert classify("python --version")[0] == "safe"
def test_state_shape():
    st = state()
    assert "pending" in st and "rules" in st
def test_wrapper_signature():
    from backend.connectors import notify
    assert len(inspect.signature(notify.push_all).parameters) == 4  # title,msg,channels,event
def test_version_pinned():
    src = Path("backend/api/routes.py").read_text(encoding="utf-8")
    assert '"version": "1.' in src
