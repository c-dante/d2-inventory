import json
import mimetypes
import subprocess
import sys
import time
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from d2_inventory.corrections import save_correction
from d2_inventory.inventory import load_inventory

SOURCE_DIR = Path(__file__).parent
INDEX_PAGE = SOURCE_DIR / "web" / "index.html"
RELOAD_POLL_SECONDS = 1


# Run serve in a child process and restart it whenever the package's Python source changes; a child that fails to start
# is retried on the next change.
def serve_with_reload(captures_dir: Path, port: int) -> None:
    if not captures_dir.is_dir():
        raise SystemExit(f"{captures_dir} does not exist; run `d2-inventory sweep` and `d2-inventory process` first.")
    command = [sys.executable, "-c", "from d2_inventory import main; main()", "serve", str(captures_dir), "--port", str(port), "--no-reload"]
    while True:
        snapshot = _source_mtimes()
        child = subprocess.Popen(command)
        try:
            while _source_mtimes() == snapshot:
                time.sleep(RELOAD_POLL_SECONDS)
        except KeyboardInterrupt:
            child.wait()
            return
        print("source changed, restarting server", flush=True)
        child.terminate()
        child.wait()


def _source_mtimes() -> dict[Path, float]:
    return {path: path.stat().st_mtime for path in SOURCE_DIR.rglob("*.py")}


# Serve a table of every processed capture under captures_dir, with tooltip crops, on localhost.
def serve(captures_dir: Path, port: int) -> None:
    if not captures_dir.is_dir():
        raise SystemExit(f"{captures_dir} does not exist; run `d2-inventory sweep` and `d2-inventory process` first.")
    server = ThreadingHTTPServer(("127.0.0.1", port), partial(InventoryHandler, captures_dir.resolve()))
    print(f"serving {captures_dir}/ at http://127.0.0.1:{port}/ (Ctrl+C to stop)", flush=True)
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

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/api/corrections":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            save_correction(self.captures_dir, str(body["item"]), str(body["raw"]), str(body.get("text", "")))
        except (ValueError, KeyError, TypeError) as error:
            self.send_error(HTTPStatus.BAD_REQUEST, f"expected JSON {{\"item\": tooltip key, \"raw\": raw OCR line, \"text\": fixed text}}: {error}")
            return
        self._send(b"{}", "application/json")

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
