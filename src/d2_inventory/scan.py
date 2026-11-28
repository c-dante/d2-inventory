import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from d2_inventory.inventory import SESSION_FORMAT, known_characters, save_session_settings, session_settings
from d2_inventory.process import capture_paths

STATE_FILE = "scan.json"
LOG_FILE = "scan.log"
LOG_TAIL_LINES = 300
WATCH_SECONDS = 1.0
SWEEP_DONE = "INFO final:"
CLI = [sys.executable, "-c", "from d2_inventory import main; main()"]


class ScanBusy(Exception):
    pass


# Runs a sweep in the background; the sweep reads each item as it captures it. State lives in captures_dir so a restarted
# server picks up a sweep that is still running, and the summary line a sweep logs on a clean stop tells a stopped sweep
# from a failed one.
class ScanController:
    def __init__(self, captures_dir: Path):
        self.captures_dir = captures_dir
        self.lock = threading.Lock()
        self.child: subprocess.Popen | None = None
        if self._state().get("phase") == "scanning":
            self._watch()

    def status(self) -> dict:
        state = self._state()
        session = state.get("session")
        session_dir = self.captures_dir / session if session else None
        captures = capture_paths(session_dir) if session_dir and session_dir.is_dir() else []
        character = session_settings(session_dir).get("character") if session_dir else None
        return {
            "phase": state.get("phase", "idle"),
            "outcome": state.get("outcome"),
            "session": session,
            "character": character if character is not None else state.get("character", ""),
            "characters": known_characters(self.captures_dir),
            "captures": len(captures),
            "log": self._log_text().splitlines()[-LOG_TAIL_LINES:],
        }

    def start(self, character: str) -> None:
        with self.lock:
            if self._state().get("phase") == "scanning":
                raise ScanBusy("a scan is already running; stop it first")
            session = datetime.now().strftime(SESSION_FORMAT)
            (self.captures_dir / LOG_FILE).write_text("")
            arguments = ["sweep", "--session", session, "--captures-dir", str(self.captures_dir), "--character", character]
            with (self.captures_dir / LOG_FILE).open("a") as log:
                self.child = subprocess.Popen(CLI + arguments, stdout=log, stderr=subprocess.STDOUT, env=os.environ | {"PYTHONUNBUFFERED": "1"})
            self._save({"phase": "scanning", "session": session, "pid": self.child.pid, "character": character})
        self._watch()

    # Interrupt the sweep as Ctrl+C would, so it writes and reads its queued captures before exiting.
    def stop(self) -> None:
        state = self._state()
        if state.get("phase") == "scanning" and _alive(state["pid"], self.child):
            os.kill(state["pid"], signal.SIGINT)

    # Set whose personal stash and inventory the current or last scan covers, and remember it for the next scan.
    def set_character(self, character: str) -> None:
        with self.lock:
            state = self._state()
            session_dir = self.captures_dir / state["session"] if state.get("session") else None
            if session_dir and session_dir.is_dir():
                save_session_settings(session_dir, {"character": character})
            self._save(state | {"character": character})

    # Delete whole session folders, refusing the one being scanned; deleting the last scan clears it from the scan page.
    def delete_sessions(self, sessions: list[str]) -> None:
        with self.lock:
            state = self._state()
            if state.get("phase") == "scanning" and state.get("session") in sessions:
                raise ScanBusy(f"scan {state['session']} is still running; stop it before deleting it")
            folders = [self.captures_dir / session for session in sessions]
            missing = [folder.name for folder in folders if not folder.is_dir()]
            if missing:
                raise ValueError(f"no such scan: {', '.join(missing)}")
            for folder in folders:
                shutil.rmtree(folder)
            if state.get("session") in sessions:
                self._save({"phase": "idle", "character": state.get("character", "")})

    def _watch(self) -> None:
        threading.Thread(target=self._follow, daemon=True).start()

    def _follow(self) -> None:
        while True:
            state = self._state()
            if state.get("phase") != "scanning":
                return
            if _alive(state["pid"], self.child):
                time.sleep(WATCH_SECONDS)
                continue
            with self.lock:
                session_dir = self.captures_dir / state["session"]
                if SWEEP_DONE not in self._log_text():
                    outcome = "failed"
                else:
                    outcome = "done" if session_dir.is_dir() and capture_paths(session_dir) else "empty"
                self.child = None
                self._save({"phase": "idle", "session": state["session"], "character": state.get("character", ""), "outcome": outcome})
            return

    def _log_text(self) -> str:
        log = self.captures_dir / LOG_FILE
        return log.read_text(errors="replace") if log.exists() else ""

    def _state(self) -> dict:
        path = self.captures_dir / STATE_FILE
        return json.loads(path.read_text()) if path.exists() else {}

    def _save(self, state: dict) -> None:
        (self.captures_dir / STATE_FILE).write_text(json.dumps(state))


def _alive(pid: int, child: subprocess.Popen | None) -> bool:
    if child is not None and child.pid == pid:
        return child.poll() is None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True
