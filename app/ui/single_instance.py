"""One running copy at a time: a second launch asks the first to show itself, then exits.

A local (named-pipe) socket carries one short message. Nothing leaves the machine.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

SERVER_NAME = "Unstuck.Desktop"
SHOW = b"show"


def notify_running_instance(name: str = SERVER_NAME, timeout_ms: int = 500) -> bool:
    """Ask an already-running copy to show itself. Returns False when there is none."""
    sock = QLocalSocket()
    sock.connectToServer(name)
    if not sock.waitForConnected(timeout_ms):
        return False
    sock.write(SHOW)
    sock.flush()
    sock.waitForBytesWritten(timeout_ms)
    sock.disconnectFromServer()
    return True


class InstanceServer(QObject):
    """Listens for ``show`` from later launches. ``listening`` is False if the name couldn't be taken."""

    show_requested = Signal()

    def __init__(self, name: str = SERVER_NAME, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._server = QLocalServer(self)
        QLocalServer.removeServer(name)  # a crashed copy leaves a stale socket behind
        self.listening = self._server.listen(name)
        self._server.newConnection.connect(self._accept)

    def close(self) -> None:
        """Stop listening and drop open connections (call before the event loop is torn down)."""
        self._server.close()
        for sock in self._server.findChildren(QLocalSocket):
            sock.readyRead.disconnect()
            sock.abort()
            sock.deleteLater()

    def _accept(self) -> None:
        while (sock := self._server.nextPendingConnection()) is not None:
            sock.readyRead.connect(lambda s=sock: self._read(s))
            sock.disconnected.connect(sock.deleteLater)
            if sock.bytesAvailable():
                self._read(sock)

    def _read(self, sock: QLocalSocket) -> None:
        if bytes(sock.readAll()).strip() == SHOW:
            self.show_requested.emit()
