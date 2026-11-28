import json
import mimetypes
import re
import subprocess
import sys
import time
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from d2_inventory.corrections import save_correction
from d2_inventory.inventory import list_scans, load_inventory, load_session
from d2_inventory.scan import ScanBusy, ScanController

SOURCE_DIR = Path(__file__).parent
WEB_DIR = SOURCE_DIR / "web"
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/scan": ("scan.html", "text/html; charset=utf-8"),
    "/scans": ("scans.html", "text/html; charset=utf-8"),
    "/common.js": ("common.js", "text/javascript; charset=utf-8"),
    "/common.css": ("common.css", "text/css; charset=utf-8"),
}
SESSION_NAME = re.compile(r"[\w-]+")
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
    captures_dir = captures_dir.resolve()
    server = ThreadingHTTPServer(("127.0.0.1", port), partial(InventoryHandler, captures_dir, ScanController(captures_dir)))
    print(f"serving {captures_dir}/ at http://127.0.0.1:{port}/ (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


class InventoryHandler(BaseHTTPRequestHandler):
    def __init__(self, captures_dir: Path, scan: ScanController, *args, **kwargs):
        self.captures_dir = captures_dir
        self.scan = scan
        super().__init__(*args, **kwargs)

    def do_GET(self) -> None:
        url = urlparse(self.path)
        path = unquote(url.path)
        if path in ASSETS:
            name, content_type = ASSETS[path]
            self._send((WEB_DIR / name).read_bytes(), content_type)
        elif path == "/api/items":
            self._send_json(load_inventory(self.captures_dir))
        elif path == "/api/scan":
            self._send_json(self.scan.status())
        elif path == "/api/scans":
            self._send_json(list_scans(self.captures_dir))
        elif path == "/api/session":
            session = parse_qs(url.query).get("name", [""])[0]
            if not SESSION_NAME.fullmatch(session):
                self.send_error(HTTPStatus.BAD_REQUEST, "expected ?name=<session folder>, e.g. ?name=20261124-190630")
                return
            self._send_json(load_session(self.captures_dir, session))
        elif path.startswith("/captures/"):
            self._send_capture_file(path.removeprefix("/captures/"))
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if path == "/api/scan/start":
                self.scan.start(str(body.get("character", "")).strip())
            elif path == "/api/scan/stop":
                self.scan.stop()
            elif path == "/api/scan/character":
                self.scan.set_character(str(body["character"]).strip())
            elif path == "/api/scans/delete":
                sessions = [str(name) for name in body["sessions"]]
                invalid = [name for name in sessions if not SESSION_NAME.fullmatch(name)]
                if invalid or not sessions:
                    raise ValueError(f"expected {{\"sessions\": [<session folder>, ...]}}, got {invalid or 'none'}")
                self.scan.delete_sessions(sessions)
            elif path == "/api/corrections":
                save_correction(self.captures_dir, str(body["item"]), str(body["raw"]), str(body.get("text", "")))
            else:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
        except ScanBusy as error:
            self.send_error(HTTPStatus.CONFLICT, str(error))
            return
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            self.send_error(HTTPStatus.BAD_REQUEST, f"bad request body for {path}: {error}")
            return
        self._send_json(self.scan.status() if path.startswith("/api/scan") else {})

    def _send_json(self, data: object) -> None:
        self._send(json.dumps(data).encode(), "application/json")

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
