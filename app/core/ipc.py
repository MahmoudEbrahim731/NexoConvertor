"""Single-Instance IPC using Qt6 QLocalServer / QLocalSocket for Windows right-click multi-file launch."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

DEFAULT_IPC_SERVER_NAME = "NexoConvertor_SingleInstance_IPC_v1"


def try_send_to_existing_instance(
    paths: list[Path],
    server_name: str = DEFAULT_IPC_SERVER_NAME,
    timeout_ms: int = 500,
) -> bool:
    """Attempt to forward CLI paths to a running NexoConvertor instance. Returns True if delivered."""
    sock = QLocalSocket()
    sock.connectToServer(server_name)
    if not sock.waitForConnected(timeout_ms):
        return False

    payload = json.dumps({"paths": [str(p) for p in paths]}, ensure_ascii=False).encode("utf-8") + b"\n"
    sock.write(payload)
    sock.flush()
    sock.waitForBytesWritten(timeout_ms)
    sock.waitForReadyRead(timeout_ms)
    sock.disconnectFromServer()
    return True


class SingleInstanceServer(QObject):
    """Listens on a local named pipe and forwards incoming Explorer right-click file paths to MainWindow."""

    files_received = Signal(list)
    activate_requested = Signal()

    def __init__(self, server_name: str = DEFAULT_IPC_SERVER_NAME, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._server_name = server_name
        self._server = QLocalServer(self)
        self._server.newConnection.connect(self._on_new_connection)

    def start(self) -> bool:
        QLocalServer.removeServer(self._server_name)
        return self._server.listen(self._server_name)

    def close(self) -> None:
        if self._server.isListening():
            self._server.close()

    def _on_new_connection(self) -> None:
        while self._server.hasPendingConnections():
            client = self._server.nextPendingConnection()
            if client is None:
                continue
            if client.bytesAvailable() == 0:
                client.waitForReadyRead(400)
            raw = bytes(client.readAll()).decode("utf-8", errors="replace").strip()
            client.write(b"OK\n")
            client.flush()
            client.waitForBytesWritten(300)
            client.disconnectFromServer()
            client.deleteLater()

            paths: list[Path] = []
            if raw:
                try:
                    data = json.loads(raw)
                    for item in data.get("paths", []):
                        if isinstance(item, str) and item.strip():
                            paths.append(Path(item))
                except (json.JSONDecodeError, AttributeError):
                    pass

            if paths:
                self.files_received.emit(paths)
            self.activate_requested.emit()
