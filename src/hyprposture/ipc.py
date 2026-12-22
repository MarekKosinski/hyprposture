"""Control socket: one line in (a command), JSON lines out.

Knows nothing about posture or GTK; the daemon plugs in two callables.
"""

from __future__ import annotations

import json
import os
import queue
import socket
import socketserver
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

COMMANDS = (
    "status",
    "calibrate",
    "pause",
    "resume",
    "toggle",
    "settings",
    "stats",
    "stats-window",
    "quit",
)
STREAM = "watch"


class Subscribers:
    """Fan-out of status updates to every connected `watch` client."""

    def __init__(self) -> None:
        self._queues: list[queue.Queue] = []
        self._lock = threading.Lock()

    def __bool__(self) -> bool:
        with self._lock:
            return bool(self._queues)

    def add(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=50)
        with self._lock:
            self._queues.append(q)
        return q

    def remove(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._queues:
                self._queues.remove(q)

    def publish(self, update: dict) -> None:
        with self._lock:
            for q in self._queues:
                try:
                    q.put_nowait(update)
                except queue.Full:
                    pass  # a stalled client misses updates rather than blocking us


class _Handler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        server: Server = self.server  # type: ignore[assignment]
        command = self.rfile.readline().decode(errors="replace").strip()
        try:
            if command == STREAM:
                updates = server.subscribers.add()
                try:
                    self._send(server.handle_command("status"))
                    while True:
                        self._send(updates.get())
                finally:
                    server.subscribers.remove(updates)
            elif command in COMMANDS:
                self._send(server.handle_command(command))
            else:
                self._send({"error": f"unknown command {command!r}"})
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send(self, payload: dict) -> None:
        self.wfile.write(json.dumps(payload).encode() + b"\n")
        self.wfile.flush()


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    """Serves commands on a background thread.

    `handle_command(name) -> dict` is called from connection threads, so it
    must hand off to wherever the state lives.
    """

    daemon_threads = True

    def __init__(self, path: Path, handle_command: Callable[[str], dict]) -> None:
        self.path = path
        self.handle_command = handle_command
        self.subscribers = Subscribers()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        super().__init__(str(path), _Handler)
        os.chmod(path, 0o600)
        threading.Thread(target=self.serve_forever, name="hyprposture-socket", daemon=True).start()

    def close(self) -> None:
        self.shutdown()
        self.server_close()
        self.path.unlink(missing_ok=True)


def ask(path: Path, command: str) -> Iterator[dict]:
    """Send a command to a running server; yield each reply."""
    with socket.socket(socket.AF_UNIX) as conn:
        conn.connect(str(path))
        conn.sendall(command.encode() + b"\n")
        with conn.makefile() as replies:
            for line in replies:
                yield json.loads(line)


def is_served(path: Path) -> bool:
    """Whether something is listening on the socket."""
    try:
        with socket.socket(socket.AF_UNIX) as probe:
            probe.settimeout(1)
            probe.connect(str(path))
        return True
    except OSError:
        return False
