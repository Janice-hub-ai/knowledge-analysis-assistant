"""Run the local knowledge assistant: python scripts/start_web.py."""

import argparse
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    import uvicorn

    parser = argparse.ArgumentParser(description="知识问答助手网页与 HTTP API")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true", help="开发时自动重载 Python")
    parser.add_argument("--stop-file", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    # Request recovery assumes one application instance per history database.
    if args.stop_file is None:
        uvicorn.run("src.web.app:app", host="127.0.0.1", port=args.port, reload=args.reload, workers=1)
        return
    server = uvicorn.Server(uvicorn.Config("src.web.app:app", host="127.0.0.1", port=args.port,
        workers=1, access_log=False, timeout_graceful_shutdown=15))

    def watch_stop_request():
        while not server.should_exit:
            if args.stop_file.exists():
                server.should_exit = True
                return
            time.sleep(.5)

    threading.Thread(target=watch_stop_request, daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
