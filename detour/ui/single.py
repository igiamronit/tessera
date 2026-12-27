"""Single instance: a second launch raises the first window instead of opening another."""

from __future__ import annotations

from PyQt6.QtCore import QObject
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication

NAME = "detour-single-instance"
_server = None


def claim_or_raise(connect: bool = False) -> bool:
    global _server
    sock = QLocalSocket()
    sock.connectToServer(NAME)
    if sock.waitForConnected(300):
        sock.write(b"raise connect" if connect else b"raise")
        sock.flush()
        sock.waitForBytesWritten(300)
        return False
    QLocalServer.removeServer(NAME)
    _server = QLocalServer()
    _server.listen(NAME)

    def on_conn():
        c = _server.nextPendingConnection()
        msg = b""
        if c is not None and c.waitForReadyRead(300):
            msg = bytes(c.readAll())
        for w in QApplication.topLevelWidgets():
            if w.objectName() == "" and hasattr(w, "playground"):
                w.showNormal()
                w.raise_()
                w.activateWindow()
                dev = getattr(w, "device", None)
                if b"connect" in msg and dev is not None and not dev.connected:
                    dev.connect_keypad()
        if c:
            c.disconnectFromServer()
    _server.newConnection.connect(on_conn)
    return True
