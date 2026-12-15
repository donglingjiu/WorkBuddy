import sys, threading, webbrowser
from pathlib import Path
from contextlib import asynccontextmanager
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
def probe_only():
    from backend.env_probe import probe, print_report
    print_report(probe()); sys.exit(0)
def serve():
    from backend import config as cfg
    import uvicorn
    from fastapi import FastAPI
    from fastapi.staticfiles import StaticFiles
    from fastapi.responses import FileResponse
    from backend.api.routes import router
    @asynccontextmanager
    async def lifespan(app):
        if cfg.get("scheduler.enabled", True):
            from backend.scheduler import tasks as sch
            sch.start()
            from backend.scheduler import recording_pusher as _rpush
            _rpush.start()  # 录音班报守护线程(班后摘要, 1条/晚)
        yield
        from backend.scheduler import tasks as sch2
        try: sch2.shutdown()
        except Exception: pass
    app = FastAPI(title="WorkBuddy", lifespan=lifespan)
    app.include_router(router)
    app.mount("/static", StaticFiles(directory=str(cfg.ROOT / "frontend")), name="static")
    @app.get("/")
    async def index(): return FileResponse(str(cfg.ROOT / "frontend" / "index.html"))
    host = cfg.get("server.host", "127.0.0.1"); port = int(cfg.get("server.port", 8718))
    url = "http://%s:%d" % (host, port)
    threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print("WorkBuddy 服务已启动:", url)
    uvicorn.run(app, host=host, port=port, log_level="warning")
if __name__ == "__main__":
    if "--probe-only" in sys.argv: probe_only()
    else: serve()