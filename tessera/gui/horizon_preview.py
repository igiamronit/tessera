"""A local, clickable demo. No engine, device or secret is passed in."""

import time

from PyQt6.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from .. import config, device as D, horizon as H, lockscreen as LS, render, study

# Centre the physical windows in the mock enclosure (the LCD extends below them).
TOP = round(D.PANEL/2 - H.ORIGIN.y())


def sample_layout():
    keys = config.starter_profiles()[0]["pages"][0]["keys"]
    keys[0].update(big="10:24", label="Sat 26")
    return H.panel_from_tiles(render.render_face(k) for k in keys)


def keypad(panel):
    """The LCD windows, shown 1:1 with their physical spacing."""
    img = QImage(D.PANEL, D.PANEL, QImage.Format.Format_RGB32)
    img.fill(QColor("#0b0c10"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(0, TOP)
    for i in range(D.KEY_COUNT):
        x, y = D.key_origin(i)
        rect = QRectF(x, y, D.KEY_SIZE, D.KEY_SIZE)
        bevel = QLinearGradient(x, y-10, x, y+D.KEY_SIZE+10)
        bevel.setColorAt(0, QColor("#38393e"))
        bevel.setColorAt(.22, QColor("#1e2025"))
        bevel.setColorAt(1, QColor("#121317"))
        p.setBrush(bevel)
        p.setPen(QPen(QColor("#030405"), 3))
        p.drawRoundedRect(rect.adjusted(-10, -10, 10, 12), 19, 19)
        clip = QPainterPath()
        clip.addRoundedRect(rect, 11, 11)
        p.setClipPath(clip)
        p.drawImage(rect, panel, rect)
        p.setClipping(False)
        p.setPen(QPen(QColor("#09090d"), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(clip)
    p.end()
    return img


class Pad(QLabel):
    tapped = pyqtSignal(int)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            for i in range(D.KEY_COUNT):
                x, y = D.key_origin(i)
                if QRectF(x, y+TOP, D.KEY_SIZE, D.KEY_SIZE).contains(event.position()):
                    self.tapped.emit(i)
                    return
        super().mousePressEvent(event)


class HorizonPreview(QDialog):
    def __init__(self, path, parent=None, style="horizon"):
        super().__init__(parent)
        self.studying = style == "study"
        self.setWindowTitle("Midnight Study preview" if self.studying else "Event Horizon preview")
        self.scene = study.Study(study.wallpaper()) if self.studying else H.EventHorizon(LS.load_wallpaper(path))
        self.layout_image = sample_layout()
        self.demo = []
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.draw)
        self.finished.connect(lambda _: self.timer.stop())
        column = QVBoxLayout(self)
        action = "look around" if self.studying else "add energy"
        column.addWidget(QLabel(f"Click the keys to {action}, or play a simulated sequence."))
        self.pad = Pad()
        self.pad.setFixedSize(D.PANEL, D.PANEL)
        self.pad.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pad.tapped.connect(self.tap)
        column.addWidget(self.pad, alignment=Qt.AlignmentFlag.AlignCenter)
        controls = QHBoxLayout()
        column.addLayout(controls)
        for title, result in (("Play success", "ok"), ("Play failure", "wrong")):
            button = QPushButton(title)
            button.clicked.connect(lambda _, outcome=result: self.play(outcome))
            controls.addWidget(button)
        controls.addStretch()
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        controls.addWidget(close)
        if self.studying:
            self.scene.press(4, 0, "idle", time.monotonic())
        self.draw()

    def tap(self, index):
        self.demo.clear()
        now = time.monotonic()
        fresh = self.scene.result or now-self.scene.last > LS.RESET_AFTER
        self.scene.press(index, 1 if fresh else self.scene.count+1, "progress", now)
        self.draw()

    def play(self, result):
        self.scene = type(self.scene)(self.scene.panel)
        now = time.monotonic()
        self.demo = [(now+dt, i, "progress") for dt, i in
                     ((0, 2), (.31, 7), (.54, 4), (.81, 0), (.97, 5))]
        self.demo.append((now+1.19, 6, result))
        if self.studying and result == "ok":
            self.demo.append((now+1.43, 4, "bye"))
        self.draw()

    def draw(self):
        now = time.monotonic()
        if self.studying and not self.demo and now-self.scene.last >= 3:
            self.scene.press(4, 0, "idle", now)
        while self.demo and self.demo[0][0] <= now:
            when, index, result = self.demo.pop(0)
            self.scene.press(index, self.scene.count+1, result, when)
        panel = self.scene.render(now, self.layout_image)
        self.pad.setPixmap(QPixmap.fromImage(keypad(panel)))
        delay = self.scene.delay(now)
        if self.demo:
            delay = min(delay or 40, max(1, round(1000*(self.demo[0][0]-now))))
        if delay is not None:
            self.timer.start(delay)
        elif self.studying:
            self.timer.start(3000)
