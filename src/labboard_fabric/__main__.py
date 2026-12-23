"""CLI entrypoint for launching LabBoard's local terminal/whiteboard visibility GUI."""

from __future__ import annotations

import argparse
import sys
import webbrowser

from labboard_fabric.server import LabBoardMiddleware, create_server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="labboard-ui",
        description="Run LabBoard's local ingestion middleware and visibility whiteboard GUI.",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Local interface to bind (default: 127.0.0.1; keep local for zero data egress).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="TCP port to listen on (default: 8765; use 0 for an ephemeral port).",
    )
    parser.add_argument(
        "--db",
        default=":memory:",
        help="SQLite catalog path (default: ':memory:' for ephemeral local session).",
    )
    parser.add_argument(
        "--load-demo",
        action="store_true",
        help="Preload synthetic multi-site MRI + clinical demo datasets on startup.",
    )
    parser.add_argument(
        "--open-browser",
        action="store_true",
        help="Open the local GUI URL in your default web browser after starting.",
    )
    args = parser.parse_args(argv)

    middleware = LabBoardMiddleware(db_path=args.db)
    if args.load_demo:
        middleware.load_demo_study()

    server = create_server(middleware, host=args.host, port=args.port)
    bound_host, bound_port = server.server_address[:2]
    url = f"http://{bound_host}:{bound_port}/"

    print("============================================================")
    print(" LABBOARD // LOCAL DATA FABRIC & VISIBILITY WHITEBOARD")
    print(f" URL     : {url}")
    print(f" Catalog : {args.db}")
    print(" Privacy : Local-first loopback (zero outbound data egress)")
    print(" Stop    : Ctrl+C")
    print("============================================================")

    if args.open_browser:
        webbrowser.open(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down LabBoard server...")
    finally:
        server.server_close()
        middleware.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
