"""Loopback-only review of public RGB montages and the paired status, with seeking."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import mimetypes
from pathlib import Path
import re
from urllib.parse import urlsplit
from .results import BASE, init_gallery

MEDIA = re.compile(r"media/[A-Za-z0-9_-]{1,48}/[AB]\.(jpg|mp4)")
FILES = {"index.html", "gallery.css", "gallery.js", "reference.jpg", "gallery.json"}


class Viewer(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.serve(False)

    def do_GET(self):
        self.serve(True)

    def serve(self, body):
        name = urlsplit(self.path).path.removeprefix("/") or "index.html"
        if name not in FILES and not MEDIA.fullmatch(name):
            return self.send_error(404)
        path = self.server.root / name
        if path != path.resolve() or not path.is_file():
            return self.send_error(404)
        try:
            with path.open("rb") as stream:
                length = stream.seek(0, 2)
                begin, end = 0, length - 1
                requested = self.headers.get("Range") if name.endswith(".mp4") else None
                if requested:
                    m = re.fullmatch(r"bytes=(\d*)-(\d*)", requested)
                    if not m or not any(m.groups()):
                        return self.send_error(416)
                    first, last = m.groups()
                    if first:
                        begin = int(first)
                        end = min(int(last), end) if last else end
                    else:
                        begin = max(0, length - int(last))
                    if begin > end:
                        return self.send_error(416)
                self.send_response(206 if requested else 200)
                if requested:
                    self.send_header("Content-Range", f"bytes {begin}-{end}/{length}")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Type", mimetypes.guess_type(name)[0] or "application/octet-stream")
                self.send_header("Content-Length", str(end - begin + 1))
                self.end_headers()
                stream.seek(begin)
                while body and stream.tell() <= end:
                    block = stream.read(min(1024 * 256, end - stream.tell() + 1))
                    if not block:
                        break
                    self.wfile.write(block)
        except (BrokenPipeError, ConnectionResetError):
            pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=BASE)
    parser.add_argument("--port", type=int, default=8770)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Viewer) as server:
        server.root = init_gallery(args.base.resolve())
        print(f"http://127.0.0.1:{args.port}", flush=True)
        server.serve_forever()
