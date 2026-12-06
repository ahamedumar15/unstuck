"""One running copy at a time: a second launch asks the first to show itself, then exits.

A local (named-pipe) socket carries one short message. Nothing leaves the machine.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

SERVER_NAME = "Unstuck.Desktop"
SHOW = b"show"
ACK = b"ok"
# How long a second launch waits for the running copy to confirm. The running copy only reads once its event loop
# runs, which at sign-in (autostart, cold disk) can take several seconds after it started listening.
ACK_TIMEOUT_MS = 15_000


def notify_running_instance(name: str = SERVER_NAME, timeout_ms: int = 500,
                            ack_timeout_ms: int = ACK_TIMEOUT_MS) -> bool:
    """Ask an already-running copy to show itself. Returns False when there is none.

    The connection stays open until the running copy confirms (``ACK``): disconnecting straight after writing lost
    the message when the running copy was still starting. A copy that is running but never confirms still counts
    (True): starting a second copy would be worse than a chat that didn't open."""
    sock = QLocalSocket()
    sock.connectToServer(name)
    if not sock.waitForConnected(timeout_ms):
        return False
    sock.write(SHOW)
    sock.flush()
    sock.waitForBytesWritten(timeout_ms)
    sock.waitForReadyRead(ack_timeout_ms)
    sock.disconnectFromServer()
    return True


class InstanceServer(QObject):
    """Listens for ``show`` from later launches. ``listening`` is False if the name couldn't be taken."""

    show_requested = Signal()

    def __init__(self, name: str = SERVER_NAME, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._handler: Callable[[], None] | None = None
        self._missed = False  # a request came before ``on_show`` set the handler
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

    def on_show(self, handler: Callable[[], None]) -> None:
        """Call ``handler`` for each ``show``, including one that arrived while the app was still starting (it is
        run once, from the event loop, as soon as the handler is set)."""
        self._handler = handler
        if self._missed:
            self._missed = False
            QTimer.singleShot(0, handler)

    def _read(self, sock: QLocalSocket) -> None:
        if bytes(sock.readAll()).strip() == SHOW:
            sock.write(ACK)
            sock.flush()
            if self._handler is not None:
                self._handler()
            else:
                self._missed = True
            self.show_requested.emit()
