"""Start AI Business Ops: the FastAPI backend (API + docs) and a static server for the web UI.

Usage:
    python run.py                    # backend http://localhost:8070, frontend http://localhost:5173
    python run.py --backend-only     # API only (the UI is also served by the backend at :8070)
    python run.py --reload           # auto-reload the backend while developing
"""
from __future__ import annotations

import argparse
import functools
import socket
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend"
sys.path.insert(0, str(ROOT / "backend"))


class _FrontendHandler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".svg": "image/svg+xml"}

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, format: str, *args: Any) -> None:  # keep the console readable
        pass


class _FrontendServer(ThreadingHTTPServer):
    request_queue_size = 128  # browsers open many parallel connections; the default backlog (5) refuses some on Windows
    daemon_threads = True
    allow_reuse_address = sys.platform != "win32"  # on Windows, address reuse would let two servers share one port


def _port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
        except OSError:
            return True
    return False


def serve_frontend(host: str, port: int) -> ThreadingHTTPServer:
    server = _FrontendServer((host, port), functools.partial(_FrontendHandler, directory=str(FRONTEND)))
    threading.Thread(target=server.serve_forever, name="bizops-frontend", daemon=True).start()
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Run AI Business Ops")
    parser.add_argument("--host", default="127.0.0.1", help="Interface to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8070, help="Backend port (default: 8070)")
    parser.add_argument("--frontend-port", type=int, default=5173, help="Frontend port (default: 5173)")
    parser.add_argument("--backend-only", action="store_true", help="Do not start the separate frontend server")
    parser.add_argument("--reload", action="store_true", help="Reload the backend on code changes")
    args = parser.parse_args()

    try:
        import uvicorn
    except ImportError:
        sys.exit("uvicorn is not installed. Run: python -m pip install -r backend/requirements.txt")

    ports = [args.port] + ([] if args.backend_only else [args.frontend_port])
    busy = [port for port in ports if _port_in_use(args.host, port)]
    if busy:
        sys.exit(f"Port {' and '.join(map(str, busy))} already in use - AI Business Ops is probably already running.\n"
                 f"Stop the other copy (Ctrl+C in its terminal), or find it with:  netstat -ano | findstr :{busy[0]}\n"
                 "and end it with:  taskkill /PID <pid> /F")

    shown = "localhost" if args.host in ("127.0.0.1", "0.0.0.0") else args.host
    if not args.backend_only:
        serve_frontend(args.host, args.frontend_port)
        print(f"Frontend:  http://{shown}:{args.frontend_port}")
    print(f"Backend:   http://{shown}:{args.port}   (API docs: http://{shown}:{args.port}/docs)")
    uvicorn.run("app.main:app", host=args.host, port=args.port, reload=args.reload,
                reload_dirs=[str(ROOT / "backend")] if args.reload else None, app_dir=str(ROOT / "backend"))


if __name__ == "__main__":
    main()
