"""Single-command launcher: `python -m researchstat.web`."""

from __future__ import annotations

import argparse
import threading
import time
import webbrowser

import uvicorn

from ..branding import get_branding
from .app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Launch the clinical statistics web platform")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")
    parser.add_argument("--open", action="store_true", help="Open browser automatically")
    args = parser.parse_args()

    branding = get_branding()
    url = f"http://{args.host}:{args.port}"
    print("=" * 64)
    print(f"  {branding.app_name}  v{branding.app_version}")
    print(f"  {branding.app_subtitle}")
    print(f"  访问地址: {url}")
    print("  按 Ctrl+C 停止服务")
    print("=" * 64)

    if args.open:
        def _open_browser():
            time.sleep(1.0)
            webbrowser.open(url)
        threading.Thread(target=_open_browser, daemon=True).start()

    app = create_app()
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
