import faulthandler, runpy
print("[P21] 前台诊断启动: 盯本窗口; 100/200/300秒会自动打印线程栈dump", flush=True)
faulthandler.dump_traceback_later(100, repeat=True, exit=False)
runpy.run_module("backend.main", run_name="__main__")
