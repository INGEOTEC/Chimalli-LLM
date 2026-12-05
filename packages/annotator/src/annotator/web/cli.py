"""Command-line entry point to start the annotator server.

A single instance serves every project found in --projects-dir (see
`annotator-init` to create one). Usage example:

    annotator-serve --projects-dir ./projects
"""

from __future__ import annotations

import argparse
import threading
import webbrowser

import uvicorn

from .app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Starts the annotator's multi-project server (see annotator-init to create a project)."
    )
    parser.add_argument(
        "--projects-dir", required=True,
        help="Directory holding one subdirectory per project (config.toml/secrets.toml/data.csv/users/)",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Listening host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Listening port (default: 8000)")
    parser.add_argument(
        "--no-browser", action="store_true",
        help="Don't automatically open the browser when the server starts",
    )
    parser.add_argument(
        "--cookie-secure", action="store_true",
        help="Marks the session cookie as Secure (requires HTTPS). Only use behind a TLS reverse proxy.",
    )
    parser.add_argument(
        "--root-path", default="",
        help="Path prefix when served behind a reverse proxy that strips it (e.g. /anotador)",
    )
    args = parser.parse_args()
    root_path = args.root_path.rstrip("/")

    app = create_app(args.projects_dir, cookie_secure=args.cookie_secure)

    url = f"http://{args.host}:{args.port}"
    print(f"Serving projects from {args.projects_dir} -> {url}")
    print("Use 'annotator-links --url <slug>' to get each user's link.")

    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    uvicorn.run(app, host=args.host, port=args.port, root_path=root_path)


if __name__ == "__main__":
    main()
