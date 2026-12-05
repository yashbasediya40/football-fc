#!/usr/bin/env python3
"""Local web server for Football FC.

Serves the site so page addresses like /premier-league/table/ work: any address
that isn't a real file gets the app, which then shows the right page.

  python serve.py                 # the source files, http://localhost:8080
  python serve.py --dir dist      # the built site from build.py
  python serve.py --lan           # also reachable from your phone on the same Wi-Fi
"""
import argparse
import http.server
import os
import posixpath
from urllib.parse import urlsplit, unquote

ROOT = os.path.dirname(os.path.abspath(__file__))
# never serve these over the network
BLOCKED_DIRS = ("backups", ".git", ".github", "dist", "__pycache__")
BLOCKED_EXT = (".py", ".bat", ".md", ".yml", ".yaml", ".pyc")


def make_handler(directory, source_mode):
    class Handler(http.server.SimpleHTTPRequestHandler):
        extensions_map = {
            **http.server.SimpleHTTPRequestHandler.extensions_map,
            ".webmanifest": "application/manifest+json",
            ".js": "text/javascript",
            ".svg": "image/svg+xml",
            ".json": "application/json",
            ".xml": "application/xml",
        }

        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=directory, **kwargs)

        def blocked(self, path):
            parts = [p for p in posixpath.normpath(unquote(urlsplit(path).path)).split("/") if p]
            if source_mode and parts and parts[0] in BLOCKED_DIRS:
                return True
            return bool(parts) and (parts[-1].lower().endswith(BLOCKED_EXT) or parts[-1].startswith("."))

        def send_head(self):
            if self.blocked(self.path):
                self.send_error(404)
                return None
            fs_path = self.translate_path(self.path)
            is_file = os.path.isfile(fs_path) or os.path.isfile(os.path.join(fs_path, "index.html"))
            last = posixpath.basename(urlsplit(self.path).path.rstrip("/"))
            if not is_file and "." not in last:
                # a page address (/isl/, /premier-league/hull-city-vs-...-401879234/): hand over the app
                shell = "404.html" if os.path.isfile(os.path.join(directory, "404.html")) else "index.html"
                self.path = "/" + shell
            elif not is_file and source_mode:
                # the browser's preloader can ask for /isl/icons/x.svg before the page sets its root address:
                # answer with the real /icons/x.svg (built pages have a fixed <base>, so they never do this)
                path = urlsplit(self.path).path
                i = path.find("/icons/")
                cand = path[i:] if i >= 0 else "/" + last
                if os.path.isfile(self.translate_path(cand)):
                    self.path = cand
            return super().send_head()

        def end_headers(self):
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            super().end_headers()

        def list_directory(self, path):   # no folder listings
            self.send_error(404)
            return None

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--dir", default=".", help="folder to serve (default: the source files)")
    ap.add_argument("--lan", action="store_true", help="listen on all network interfaces (phones on your Wi-Fi)")
    args = ap.parse_args()
    directory = os.path.abspath(os.path.join(ROOT, args.dir))
    host = "0.0.0.0" if args.lan else "127.0.0.1"
    server = http.server.ThreadingHTTPServer((host, args.port), make_handler(directory, directory == ROOT))
    print(f"Football FC: http://localhost:{args.port}  (serving {directory}{', reachable on your Wi-Fi' if args.lan else ''})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
