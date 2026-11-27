import json
import mimetypes
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from d2_inventory.inventory import load_inventory

INDEX_PAGE = Path(__file__).parent / "web" / "index.html"


# Serve a table of every processed capture under captures_dir, with tooltip crops, on localhost.
def serve(captures_dir: Path, port: int) -> None:
    if not captures_dir.is_dir():
        raise SystemExit(f"{captures_dir} does not exist; run `d2-inventory sweep` and `d2-inventory process` first.")
    server = ThreadingHTTPServer(("127.0.0.1", port), partial(InventoryHandler, captures_dir.resolve()))
    print(f"serving {captures_dir}/ at http://127.0.0.1:{port}/ (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


class InventoryHandler(BaseHTTPRequestHandler):
    def __init__(self, captures_dir: Path, *args, **kwargs):
        self.captures_dir = captures_dir
        super().__init__(*args, **kwargs)

    def do_GET(self) -> None:
        path = unquote(urlparse(self.path).path)
        if path == "/":
            self._send(INDEX_PAGE.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/items":
            self._send(json.dumps(load_inventory(self.captures_dir)).encode(), "application/json")
        elif path.startswith("/captures/"):
            self._send_capture_file(path.removeprefix("/captures/"))
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def _send_capture_file(self, relative: str) -> None:
        file = (self.captures_dir / relative).resolve()
        if not file.is_relative_to(self.captures_dir) or not file.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        self._send(file.read_bytes(), mimetypes.guess_type(file.name)[0] or "application/octet-stream")

    def _send(self, body: bytes, content_type: str) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:
        pass
