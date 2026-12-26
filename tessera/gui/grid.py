"""The 3x3 key grid editor and the page tabs."""

from __future__ import annotations

from PyQt6.QtCore import QByteArray, QMimeData, QPoint, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QDrag, QFont, QIcon, QPainter, QPen
from PyQt6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                             QTabBar, QToolButton, QVBoxLayout, QWidget)

from .. import render

MIME = "application/x-tessera-key"


class KeyTile(QWidget):
    clicked = pyqtSignal(object)
    doubleClicked = pyqtSignal(object)
    dropped = pyqtSignal(object, object, bool)     # src slot, dst slot, copy
    menuRequested = pyqtSignal(object, QPoint)
    pressed = pyqtSignal(object, bool)             # for the live pad

    def __init__(self, slot, size: int = 112, draggable: bool = True, parent=None):
        super().__init__(parent)
        self.slot = slot
        self.size_px = size
        self.face: dict = {}
        self.pix = None
        self.selected = False
        self.hover = False
        self.draggable = draggable
        self.caption = ""
        self.badges: list[str] = []
        self.empty = False
        self.setFixedSize(QSize(size + 8, size + 8))
        self.setAcceptDrops(draggable)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._press_pos = None

    def set_face(self, face: dict) -> None:
        if face != self.face or self.pix is None:
            self.face = dict(face)
            self.pix = render.rounded_preview(face, self.size_px, max(6, self.size_px // 9))
            self.update()

    def set_info(self, tooltip: str, badges: list[str], empty: bool) -> None:
        self.setToolTip(tooltip)
        if badges != self.badges or empty != self.empty:
            self.badges, self.empty = list(badges), empty
            self.update()

    def set_selected(self, s: bool) -> None:
        if s != self.selected:
            self.selected = s
            self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#0b0b0d"))
        p.drawRoundedRect(r, self.size_px // 7, self.size_px // 7)
        rad = self.size_px // 7
        if self.empty:
            pen = QPen(QColor(255, 255, 255, 70), 1.5, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(6, 6, self.width() - 12, self.height() - 12), rad, rad)
            f = QFont(self.font())
            f.setPixelSize(max(10, self.size_px // 3))
            p.setFont(f)
            p.setPen(QColor(255, 255, 255, 110))
            p.drawText(QRectF(0, 0, self.width(), self.height() - self.size_px // 6),
                       Qt.AlignmentFlag.AlignCenter, "+")
            f.setPixelSize(max(9, self.size_px // 9))
            p.setFont(f)
            p.drawText(QRectF(0, self.height() * 0.55, self.width(), self.height() * 0.3),
                       Qt.AlignmentFlag.AlignCenter, "Set up")
        elif self.pix is not None:
            p.drawPixmap(4, 4, self.pix)
        if self.badges:
            f = QFont(self.font())
            f.setPixelSize(max(9, self.size_px // 10))
            f.setBold(True)
            p.setFont(f)
            x = self.width() - 6
            for b in reversed(self.badges):
                w = p.fontMetrics().horizontalAdvance(b) + 10
                r2 = QRectF(x - w, 6, w, f.pixelSize() + 6)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(0, 0, 0, 170))
                p.drawRoundedRect(r2, 6, 6)
                p.setPen(QColor("#ffffff"))
                p.drawText(r2, Qt.AlignmentFlag.AlignCenter, b)
                x -= w + 3
        if self.selected or self.hover:
            pen = QPen(QColor("#3daee9") if self.selected else QColor(255, 255, 255, 90), 3 if self.selected else 1.5)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(2, 2, self.width() - 4, self.height() - 4), self.size_px // 7, self.size_px // 7)
        p.end()

    def enterEvent(self, e):
        self.hover = True
        self.update()

    def leaveEvent(self, e):
        self.hover = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_pos = e.position().toPoint()
            self.pressed.emit(self.slot, True)
        elif e.button() == Qt.MouseButton.RightButton:
            self.menuRequested.emit(self.slot, e.globalPosition().toPoint())

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.pressed.emit(self.slot, False)
            if self._press_pos is not None:
                self.clicked.emit(self.slot)
            self._press_pos = None

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.doubleClicked.emit(self.slot)

    def mouseMoveEvent(self, e):
        if not self.draggable or self._press_pos is None or not isinstance(self.slot, int):
            return
        if (e.position().toPoint() - self._press_pos).manhattanLength() < 8:
            return
        self._press_pos = None
        drag = QDrag(self)
        md = QMimeData()
        md.setData(MIME, QByteArray(str(self.slot).encode()))
        drag.setMimeData(md)
        if self.pix is not None:
            drag.setPixmap(self.pix.scaled(72, 72, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))
            drag.setHotSpot(QPoint(36, 36))
        drag.exec(Qt.DropAction.MoveAction | Qt.DropAction.CopyAction)

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME) and isinstance(self.slot, int):
            e.acceptProposedAction()
            self.hover = True
            self.update()

    def dragLeaveEvent(self, e):
        self.hover = False
        self.update()

    def dropEvent(self, e):
        self.hover = False
        src = int(bytes(e.mimeData().data(MIME)).decode())
        copy = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if src != self.slot or copy:
            self.dropped.emit(src, self.slot, copy)
        e.acceptProposedAction()


class ButtonTile(QPushButton):
    """A page button in the editor (left / right)."""

    def __init__(self, side: str, parent=None):
        super().__init__(parent)
        self.slot = side
        self.setCheckable(True)
        self.setIcon(QIcon.fromTheme("go-previous" if side == "left" else "go-next"))
        self.setText("Left button" if side == "left" else "Right button")
        self.setToolTip("One of the keypad's two page buttons. Click to change what it does.")
        self.setMinimumHeight(38)
        self.setMinimumWidth(140)


class PageGrid(QWidget):
    """3x3 tiles + the two page buttons, for editing."""
    selected = pyqtSignal(object)
    activated = pyqtSignal(object)
    dropped = pyqtSignal(object, object, bool)
    menuRequested = pyqtSignal(object, QPoint)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        frame = QFrame()
        frame.setObjectName("deviceFrame")
        frame.setStyleSheet("#deviceFrame{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #45464c,"
                            "stop:0.4 #2b2c31,stop:1 #1f2023);border-radius:26px;}")
        g = QGridLayout(frame)
        g.setContentsMargins(20, 20, 20, 16)
        g.setSpacing(10)
        self.tiles: list[KeyTile] = []
        for i in range(9):
            t = KeyTile(i)
            t.clicked.connect(self.selected.emit)
            t.doubleClicked.connect(self.activated.emit)
            t.dropped.connect(self.dropped.emit)
            t.menuRequested.connect(self.menuRequested.emit)
            g.addWidget(t, i // 3, i % 3)
            self.tiles.append(t)
        bl = QHBoxLayout()
        self.btn_left = ButtonTile("left")
        self.btn_right = ButtonTile("right")
        for b in (self.btn_left, self.btn_right):
            b.setStyleSheet("QPushButton{background:#151619;color:#c9ced6;border-radius:10px;padding:6px 10px;}"
                            "QPushButton:checked{border:2px solid #3daee9;}")
            b.clicked.connect(lambda _=False, s=b.slot: self.selected.emit(s))
        bl.addWidget(self.btn_left)
        bl.addStretch(1)
        bl.addWidget(self.btn_right)
        g.addLayout(bl, 3, 0, 1, 3)
        lay.addWidget(frame, 0, Qt.AlignmentFlag.AlignHCenter)

    def set_faces(self, faces: list[dict]) -> None:
        for t, f in zip(self.tiles, faces):
            t.set_face(f)

    def set_info(self, infos: list[tuple]) -> None:
        for t, (tip, badges, empty) in zip(self.tiles, infos):
            t.set_info(tip, badges, empty)

    def set_button_texts(self, left: str, right: str) -> None:
        self.btn_left.setText(("◀  " + left) if left else "◀")
        self.btn_right.setText((right + "  ▶") if right else "▶")
        self.btn_left.setIcon(QIcon())
        self.btn_right.setIcon(QIcon())

    def set_selection(self, slot) -> None:
        for t in self.tiles:
            t.set_selected(t.slot == slot)
        self.btn_left.setChecked(slot == "left")
        self.btn_right.setChecked(slot == "right")


class PageBar(QWidget):
    """Tabs for the profile's pages, plus a folder breadcrumb."""
    pageChosen = pyqtSignal(int)
    addPage = pyqtSignal()
    pageMenu = pyqtSignal(int, QPoint)
    renamePage = pyqtSignal(int)
    leaveFolder = pyqtSignal()
    movePage = pyqtSignal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        lay = QHBoxLayout()
        outer.addLayout(lay)
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.setDrawBase(False)
        self.tabs.setUsesScrollButtons(False)   # no empty strip after the last tab; "+" sits right next to it
        self.tabs.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.tabs.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabs.customContextMenuRequested.connect(
            lambda pos: self.pageMenu.emit(self.tabs.tabAt(pos), self.tabs.mapToGlobal(pos)))
        self.tabs.currentChanged.connect(lambda i: self.pageChosen.emit(i) if not self._loading and i >= 0 else None)
        self.tabs.tabBarDoubleClicked.connect(lambda i: self.renamePage.emit(i) if i >= 0 else None)
        self.tabs.tabMoved.connect(lambda a, b: self.movePage.emit(a, b) if not self._loading else None)
        lay.addWidget(self.tabs)
        add = QToolButton()
        add.setIcon(QIcon.fromTheme("list-add"))
        add.setAutoRaise(True)
        add.setToolTip("Add a page: 9 more keys in this layout, reached with the page buttons")
        add.clicked.connect(self.addPage.emit)
        add.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        lay.addWidget(add)
        lay.addStretch(1)
        self.crumb = QWidget()
        cl = QHBoxLayout(self.crumb)
        cl.setContentsMargins(0, 0, 0, 0)
        back = QPushButton(QIcon.fromTheme("go-previous"), "Back")
        back.clicked.connect(self.leaveFolder.emit)
        cl.addWidget(back)
        self.crumb_label = QLabel()
        cl.addWidget(self.crumb_label)
        cl.addStretch(1)
        self.crumb.hide()
        outer.addWidget(self.crumb)
        self._loading = False

    def load(self, names: list[str], current: int, folder_path_names: list[str]) -> None:
        self._loading = True
        while self.tabs.count():
            self.tabs.removeTab(0)
        for n in names:
            self.tabs.addTab(n)
        self.tabs.setCurrentIndex(current)
        self._loading = False
        if folder_path_names:
            self.crumb_label.setText("Editing folder: " + " › ".join(folder_path_names))
            self.crumb.show()
        else:
            self.crumb.hide()
