"""Right-hand panel: edit the selected key (or page button).

Laid out for the common case: name and look at the top, "When pressed" right
below, hold / double-press as optional extras, and everything else folded
away under "More options".
"""

from __future__ import annotations

import os

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu,
                             QPushButton, QScrollArea, QSizePolicy, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from .. import actions as A
from .. import config as C
from .. import render
from .action_editor import ActionEditor, compact_combo
from .common import ColorButton, Section, SwatchRow, hint, icon_for
from .icon_picker import IconPicker

LIVE_LABELS = {
    "none": "Nothing (just the icon and name)",
    "clock": "Clock", "date": "Date", "cpu": "CPU load", "ram": "Memory use", "battery": "Laptop battery",
    "mic": "Microphone muted or not", "volume": "Speaker volume", "nowplaying": "Now playing (music)",
    "command": "Output of a command", "timer": "Timer / stopwatch",
}

POS_LABELS = {"bottom": "Under the icon", "top": "Above the icon", "center": "In the middle (big)",
              "hidden": "Hidden"}


class ClickLabel(QLabel):
    clicked = pyqtSignal()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()


class ExtraAction(QWidget):
    """An optional second action (hold / double-press): a link until it's used."""
    changed = pyqtSignal()

    def __init__(self, host, title: str, add_text: str, note: str, parent=None):
        super().__init__(parent)
        self.action: dict = {"type": "none"}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.add_btn = QPushButton(QIcon.fromTheme("list-add"), add_text)
        self.add_btn.setFlat(True)
        self.add_btn.setStyleSheet("text-align:left; padding:4px 2px;")
        self.add_btn.clicked.connect(self._open)
        lay.addWidget(self.add_btn)
        self.box = QWidget()
        bl = QVBoxLayout(self.box)
        bl.setContentsMargins(0, 6, 0, 0)
        head = QHBoxLayout()
        t = QLabel(f"<b>{title}</b>")
        head.addWidget(t)
        head.addStretch(1)
        rm = QToolButton()
        rm.setIcon(QIcon.fromTheme("edit-delete"))
        rm.setToolTip("Remove this")
        rm.setAutoRaise(True)
        rm.clicked.connect(self._remove)
        head.addWidget(rm)
        bl.addLayout(head)
        self.editor = ActionEditor(host)
        self.editor.changed.connect(self.changed.emit)
        bl.addWidget(self.editor)
        bl.addWidget(hint(note))
        lay.addWidget(self.box)

    def load(self, action: dict) -> None:
        self.action = action
        self.editor.load(action)
        used = action.get("type", "none") != "none"
        self.box.setVisible(used)
        self.add_btn.setVisible(not used)

    def _open(self):
        self.box.show()
        self.add_btn.hide()
        self.editor.type.setFocus()
        self.editor.type.showPopup()

    def _remove(self):
        self.action.clear()
        self.action["type"] = "none"
        self.load(self.action)
        self.changed.emit()


class KeyInspector(QScrollArea):
    changed = pyqtSignal()           # something about the key changed
    openFolder = pyqtSignal(int)     # edit this key's folder
    copyRequested = pyqtSignal()
    pasteRequested = pyqtSignal()
    clearRequested = pyqtSignal()

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self.key: dict | None = None
        self.slot = None
        self._loading = False
        self.setWidgetResizable(True)
        self.setMinimumWidth(380)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setWidget(inner)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(14, 10, 14, 14)
        lay.setSpacing(10)

        # ---- header: preview + name + colour ---------------------------------
        self.where = hint("")
        lay.addWidget(self.where)
        head = QHBoxLayout()
        head.setSpacing(12)
        self.preview = ClickLabel()
        self.preview.setFixedSize(104, 104)
        self.preview.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview.setToolTip("Click to change the icon or picture")
        self.preview.clicked.connect(self._pick_icon)
        head.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignTop)
        hv = QVBoxLayout()
        hv.setSpacing(6)
        self.title = QLabel()            # page buttons only
        f = self.title.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.25)
        self.title.setFont(f)
        hv.addWidget(self.title)
        self.label = QLineEdit()
        self.label.setPlaceholderText("Name on the key")
        self.label.setClearButtonEnabled(True)
        lf = self.label.font()
        lf.setPointSizeF(lf.pointSizeF() * 1.15)
        self.label.setFont(lf)
        self.label.textChanged.connect(lambda v: self._set("label", v))
        hv.addWidget(self.label)
        self.look_row = QWidget()
        lr = QHBoxLayout(self.look_row)
        lr.setContentsMargins(0, 0, 0, 0)
        self.icon_btn = QPushButton("Icon…")
        self.icon_btn.setIconSize(QSize(18, 18))
        self.icon_btn.setToolTip("Choose an icon, emoji or picture")
        self.icon_btn.clicked.connect(self._pick_icon)
        lr.addWidget(self.icon_btn)
        self.bg = ColorButton()
        self.bg.setToolTip("Background colour")
        self.bg.changed.connect(lambda c: self._set("bg", c))
        lr.addWidget(self.bg)
        lr.addStretch(1)
        self.menu_btn = QToolButton()
        self.menu_btn.setIcon(QIcon.fromTheme("overflow-menu", QIcon.fromTheme("application-menu")))
        self.menu_btn.setToolTip("Copy, paste or clear this key")
        self.menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        m = QMenu(self.menu_btn)
        m.addAction(QIcon.fromTheme("edit-copy"), "Copy key", self.copyRequested.emit)
        m.addAction(QIcon.fromTheme("edit-paste"), "Paste key here", self.pasteRequested.emit)
        m.addAction(QIcon.fromTheme("edit-clear"), "Clear key", self.clearRequested.emit)
        self.menu_btn.setMenu(m)
        lr.addWidget(self.menu_btn)
        hv.addWidget(self.look_row)
        self.swatches = SwatchRow()
        self.swatches.picked.connect(lambda c: (self.bg.set_color(c), self._set("bg", c)))
        hv.addWidget(self.swatches)
        hv.addStretch(1)
        head.addLayout(hv, 1)
        lay.addLayout(head)

        # suggestion bar ("Name it Firefox?")
        self.suggest_bar = QFrame()
        self.suggest_bar.setObjectName("suggest")
        self.suggest_bar.setStyleSheet("#suggest{background:rgba(61,174,233,0.16);border-radius:6px;}")
        sb = QHBoxLayout(self.suggest_bar)
        sb.setContentsMargins(10, 6, 6, 6)
        self.suggest_text = QLabel()
        self.suggest_text.setWordWrap(True)
        sb.addWidget(self.suggest_text, 1)
        use = QPushButton("Use it")
        use.clicked.connect(self._apply_suggestion)
        sb.addWidget(use)
        no = QToolButton()
        no.setIcon(QIcon.fromTheme("window-close"))
        no.setAutoRaise(True)
        no.clicked.connect(self.suggest_bar.hide)
        sb.addWidget(no)
        self.suggest_bar.hide()
        self._suggestion: dict = {}
        lay.addWidget(self.suggest_bar)

        self.summary = hint("")
        lay.addWidget(self.summary)

        # ---- behaviour ---------------------------------------------------------
        press = Section("When pressed")
        self.ed_press = ActionEditor(host)
        self.ed_press.changed.connect(self._action_changed)
        self.ed_press.suggest.connect(self._suggest)
        press.body.addWidget(self.ed_press)
        lay.addWidget(press)

        self.ex_hold = ExtraAction(host, "When held", "Do something else when held",
                                   "Runs when you keep the key down for about half a second.")
        self.ex_hold.changed.connect(self._action_changed)
        self.ed_hold = self.ex_hold.editor
        lay.addWidget(self.ex_hold)
        self.ex_double = ExtraAction(host, "When double-pressed", "Do something else on a double-press",
                                     "Two quick presses. The normal press then waits a moment to make sure "
                                     "it isn't a double-press.")
        self.ex_double.changed.connect(self._action_changed)
        self.ed_double = self.ex_double.editor
        lay.addWidget(self.ex_double)

        # ---- more options (collapsed) -------------------------------------
        self.more_btn = QToolButton()
        self.more_btn.setCheckable(True)
        self.more_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.more_btn.setArrowType(Qt.ArrowType.RightArrow)
        self.more_btn.setText("More options")
        self.more_btn.setAutoRaise(True)
        self.more_btn.toggled.connect(self._show_more)
        lay.addWidget(self.more_btn)
        self.more = QWidget()
        ml = QVBoxLayout(self.more)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(10)
        lay.addWidget(self.more)

        # live display
        live = Section("Show live information")
        lf2 = QFormLayout()
        lf2.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.live_type = compact_combo(QComboBox())
        for k in C.LIVE_TYPES:
            self.live_type.addItem(LIVE_LABELS[k], k)
        self.live_type.currentIndexChanged.connect(self._live_type_changed)
        lf2.addRow("Show", self.live_type)
        self.live_fmt = QLineEdit()
        self.live_fmt.textChanged.connect(lambda v: self._set_live("format", v))
        lf2.addRow("Big text", self.live_fmt)
        self.live_sub = QLineEdit()
        self.live_sub.textChanged.connect(lambda v: self._set_live("sub", v))
        lf2.addRow("Small text", self.live_sub)
        self.live_cmd = QLineEdit()
        self.live_cmd.setPlaceholderText("e.g. git -C ~/Projects/app branch --show-current")
        self.live_cmd.textChanged.connect(lambda v: self._set_live("command", v))
        lf2.addRow("Command", self.live_cmd)
        self.live_int = QSpinBox()
        self.live_int.setRange(1, 3600)
        self.live_int.setSuffix(" s")
        self.live_int.valueChanged.connect(lambda v: self._set_live("interval", v))
        lf2.addRow("Every", self.live_int)
        self.live_show = compact_combo(QComboBox())
        self.live_show.addItem("As big text", "big")
        self.live_show.addItem("As the name", "label")
        self.live_show.currentIndexChanged.connect(lambda _: self._set_live("show", self.live_show.currentData()))
        lf2.addRow("Show output", self.live_show)
        self.live_ok = ColorButton(allow_empty=True)
        self.live_ok.changed.connect(lambda c: self._set_live("ok_bg", c))
        self.live_fail = ColorButton(allow_empty=True)
        self.live_fail.changed.connect(lambda c: self._set_live("fail_bg", c))
        w4 = QWidget()
        h4 = QHBoxLayout(w4)
        h4.setContentsMargins(0, 0, 0, 0)
        h4.addWidget(QLabel("success"))
        h4.addWidget(self.live_ok)
        h4.addWidget(QLabel("failure"))
        h4.addWidget(self.live_fail)
        h4.addStretch(1)
        lf2.addRow("Colour on", w4)
        self.live_min = QSpinBox()
        self.live_min.setRange(0, 600)
        self.live_min.setSuffix(" min")
        self.live_min.setSpecialValueText("Stopwatch")
        self.live_min.valueChanged.connect(lambda v: self._set_live("minutes", v))
        lf2.addRow("Length", self.live_min)
        self.live_artist = QCheckBox("Show the artist too")
        self.live_artist.toggled.connect(lambda v: self._set_live("show_artist", v))
        lf2.addRow(self.live_artist)
        self.live_music = QCheckBox("Only music (ignore YouTube videos and other web video)")
        self.live_music.toggled.connect(lambda v: self._set_live("music_only", v))
        lf2.addRow(self.live_music)
        self.live_hint = hint("")
        lf2.addRow(self.live_hint)
        self.live_form = lf2
        live.body.addLayout(lf2)
        ml.addWidget(live)
        self.live_section = live

        # behaviour extras: repeat + toggle
        beh = Section("Behaviour")
        self.repeat = QCheckBox("Repeat while held down (good for volume)")
        self.repeat.toggled.connect(lambda v: self._set("repeat", v))
        beh.body.addWidget(self.repeat)
        self.toggle = QCheckBox("On/off key: looks different while “on”")
        self.toggle.toggled.connect(self._toggle_changed)
        beh.body.addWidget(self.toggle)
        self.toggle_box = QWidget()
        tf = QFormLayout(self.toggle_box)
        tf.setContentsMargins(20, 0, 0, 0)
        self.on_label = QLineEdit()
        self.on_label.setPlaceholderText("same as normal")
        self.on_label.textChanged.connect(lambda v: self._set_on("label", v))
        tf.addRow("Name when on", self.on_label)
        self.on_icon = QPushButton("Choose…")
        self.on_icon.clicked.connect(self._pick_on_icon)
        tf.addRow("Icon when on", self.on_icon)
        self.on_bg = ColorButton(allow_empty=True)
        self.on_bg.changed.connect(lambda c: self._set_on("bg", c))
        tf.addRow("Colour when on", self.on_bg)
        self.off_diff = QCheckBox("Do something different when turning off")
        self.off_diff.toggled.connect(self._off_diff_changed)
        tf.addRow(self.off_diff)
        self.ed_off = ActionEditor(host)
        self.ed_off.changed.connect(self._action_changed)
        tf.addRow(self.ed_off)
        beh.body.addWidget(self.toggle_box)
        ml.addWidget(beh)
        self.beh_section = beh

        # folder
        folder = Section("Folder")
        self.folder_hint = hint("")
        folder.body.addWidget(self.folder_hint)
        fb = QHBoxLayout()
        self.folder_make = QPushButton(QIcon.fromTheme("folder-new"), "Turn into a folder")
        self.folder_make.clicked.connect(self._make_folder)
        self.folder_open = QPushButton(QIcon.fromTheme("folder-open"), "Edit its keys")
        self.folder_open.clicked.connect(lambda: self.openFolder.emit(self.slot))
        self.folder_del = QPushButton(QIcon.fromTheme("edit-delete"), "Remove folder")
        self.folder_del.clicked.connect(self._remove_folder)
        for b in (self.folder_make, self.folder_open, self.folder_del):
            fb.addWidget(b)
        fb.addStretch(1)
        folder.body.addLayout(fb)
        ml.addWidget(folder)
        self.folder_section = folder

        # text and picture
        text = Section("Text and picture")
        tf2 = QFormLayout()
        self.pos = compact_combo(QComboBox())
        for k, v in POS_LABELS.items():
            self.pos.addItem(v, k)
        self.pos.currentIndexChanged.connect(lambda _: self._set("label_pos", self.pos.currentData()))
        tf2.addRow("Name position", self.pos)
        self.fsize = QSpinBox()
        self.fsize.setRange(8, 40)
        self.fsize.setSuffix(" px")
        self.fsize.valueChanged.connect(lambda v: self._set("font_size", v))
        tf2.addRow("Text size", self.fsize)
        self.fg = ColorButton("#ffffff")
        self.fg.changed.connect(lambda c: self._set("fg", c))
        tf2.addRow("Text colour", self.fg)
        self.pic_label = QLabel()
        self.pic_clear = QToolButton()
        self.pic_clear.setIcon(QIcon.fromTheme("edit-clear"))
        self.pic_clear.setToolTip("Remove the picture")
        self.pic_clear.clicked.connect(lambda: self._set("image", ""))
        w3 = QWidget()
        h3 = QHBoxLayout(w3)
        h3.setContentsMargins(0, 0, 0, 0)
        h3.addWidget(self.pic_label, 1)
        h3.addWidget(self.pic_clear)
        tf2.addRow("Picture", w3)
        self.pic_row = w3
        self.text_form = tf2
        text.body.addLayout(tf2)
        ml.addWidget(text)
        self.text_section = text

        # scripting
        adv = Section("For scripts")
        self.kid = QLineEdit()
        self.kid.setPlaceholderText("e.g. build-status")
        self.kid.textChanged.connect(lambda v: self._set("id", v.strip()))
        af = QFormLayout()
        af.addRow("Key ID", self.kid)
        adv.body.addLayout(af)
        adv.body.addWidget(hint("Scripts can change a key with an ID: "
                                "tessera ctl set <id> --label \"Done\" --bg \"#1f7a4d\""))
        ml.addWidget(adv)
        self.adv_section = adv

        lay.addStretch(1)
        self._show_more(False)
        self.setEnabled(False)

    # ------------------------------------------------------------------
    def load(self, key: dict | None, slot, where: str) -> None:
        """key: the key dict, or a page-button dict {press, hold, double} for slot 'left'/'right'."""
        self.key, self.slot = key, slot
        self.setEnabled(key is not None)
        self.suggest_bar.hide()
        if key is None:
            self.where.setText("")
            return
        self._loading = True
        is_button = slot in ("left", "right")
        for w in (self.label, self.look_row, self.swatches, self.more_btn, self.summary):
            w.setVisible(not is_button)
        self.title.setVisible(is_button)
        self.where.setText(where)
        if is_button:
            self.title.setText("Left page button" if slot == "left" else "Right page button")
            self.preview.setPixmap(QIcon.fromTheme("go-previous" if slot == "left" else "go-next").pixmap(64, 64))
            self.more.hide()
        else:
            self.label.setText(key.get("label", ""))
            self._show_icon(key.get("icon", ""))
            self.bg.set_color(key.get("bg", "#1c1d21"))
            self.fg.set_color(key.get("fg", "#ffffff"))
            self.pos.setCurrentIndex(max(0, self.pos.findData(key.get("label_pos", "bottom"))))
            self.fsize.setValue(int(key.get("font_size", 15)))
            self._show_picture()
            self.repeat.setChecked(bool(key.get("repeat")))
            self.toggle.setChecked(bool(key.get("toggle")))
            on = key.setdefault("on", {"label": "", "icon": "", "bg": ""})
            self.on_label.setText(on.get("label", ""))
            self.on_icon.setText(on.get("icon") or "Choose…")
            self.on_icon.setIcon(icon_for(on.get("icon", "")))
            self.on_bg.set_color(on.get("bg", ""))
            off = key.setdefault("press_off", {"type": "none"})
            self.ed_off.load(off)
            self.off_diff.setChecked(off.get("type", "none") != "none")
            self.ed_off.setVisible(self.off_diff.isChecked())
            self.toggle_box.setVisible(self.toggle.isChecked())
            live = key.setdefault("live", {"type": "none"})
            self.live_type.setCurrentIndex(max(0, self.live_type.findData(live.get("type", "none"))))
            self._load_live()
            self.kid.setText(key.get("id", ""))
            self._update_folder()
            self._update_summary()
            # open "More options" when the key already uses one of them
            used = (live.get("type", "none") != "none" or key.get("toggle") or key.get("repeat")
                    or key.get("folder") is not None or key.get("image") or key.get("id"))
            self.more_btn.setChecked(bool(used))
            self._show_more(bool(used))
        self.ed_press.load(key.setdefault("press", {"type": "none"}))
        self.ex_hold.load(key.setdefault("hold", {"type": "none"}))
        self.ex_double.load(key.setdefault("double", {"type": "none"}))
        self._loading = False
        self.update_preview()

    def update_preview(self, face: dict | None = None) -> None:
        if self.key is None or self.slot in ("left", "right"):
            return
        if face is None:
            face = self.host.editor_face(self.key) if hasattr(self.host, "editor_face") else \
                {f: self.key.get(f) for f in ("bg", "fg", "icon", "image", "label", "label_pos", "font_size")}
        self.preview.setPixmap(render.rounded_preview(face, 104, 13))

    def _update_summary(self) -> None:
        if self.key is None:
            return
        live = (self.key.get("live") or {}).get("type", "none")
        bits = []
        if live != "none":
            bits.append(f"Shows: {LIVE_LABELS.get(live, live)}")
        if self.key.get("folder") is not None:
            bits.append("Opens a folder of 9 more keys (double-click it in the grid)")
        if self.key.get("toggle"):
            bits.append("On/off key")
        self.summary.setText(" · ".join(bits))
        self.summary.setVisible(bool(bits))

    def _show_more(self, on: bool) -> None:
        self.more.setVisible(on and self.slot not in ("left", "right"))
        self.more_btn.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)

    def _show_icon(self, name: str) -> None:
        self.icon_btn.setIcon(icon_for(name) if name else QIcon.fromTheme("insert-image"))
        self.icon_btn.setText("Icon…")

    def _show_picture(self) -> None:
        img = (self.key or {}).get("image", "")
        self.text_form.setRowVisible(self.pic_row, bool(img))
        self.pic_label.setText(os.path.basename(img) if img else "")

    # ------------------------------------------------------------------
    def _emit(self):
        if not self._loading:
            self.update_preview()
            self._update_summary()
            self.changed.emit()

    def _set(self, field, value):
        if self._loading or self.key is None:
            return
        self.key[field] = value
        if field == "image":
            self._show_picture()
        self._emit()

    def _set_on(self, field, value):
        if self._loading or self.key is None:
            return
        self.key.setdefault("on", {})[field] = value
        self._emit()

    def _action_changed(self):
        if not self._loading:
            self.update_preview()
            self.changed.emit()

    def _toggle_changed(self, v):
        self.toggle_box.setVisible(v)
        self._set("toggle", v)

    def _off_diff_changed(self, v):
        self.ed_off.setVisible(v)
        if self._loading or self.key is None:
            return
        if not v:
            off = self.key.setdefault("press_off", {"type": "none"})
            off.clear()
            off["type"] = "none"
            self.ed_off.load(off)
            self.changed.emit()

    # ---- suggestions: name the key after the chosen app ----------------------
    def _suggest(self, s: dict):
        if self.key is None or self.slot in ("left", "right"):
            return
        label, icon = (s.get("label") or "")[:24], s.get("icon") or ""
        cur_label, cur_icon = self.key.get("label", ""), self.key.get("icon", "")
        if not label or (label == cur_label and (not icon or icon == cur_icon)):
            return
        if not cur_label and not cur_icon:
            self._suggestion = {"label": label, "icon": icon}
            self._apply_suggestion()
            return
        self._suggestion = {"label": label, "icon": icon}
        self.suggest_text.setText(f"Rename this key to “{label}”" + (" and use its icon?" if icon else "?"))
        self.suggest_bar.show()

    def _apply_suggestion(self):
        s = self._suggestion
        if self.key is None or not s:
            return
        self.key["label"] = s["label"]
        if s.get("icon"):
            self.key["icon"] = s["icon"]
        self._loading = True
        self.label.setText(self.key["label"])
        self._show_icon(self.key.get("icon", ""))
        self._loading = False
        self.suggest_bar.hide()
        self._emit()

    # ---- icons / pictures ----------------------------------------------------
    def _pick_icon(self):
        if self.key is None or self.slot in ("left", "right"):
            return
        d = IconPicker(self.key.get("icon", ""), self)
        if d.exec():
            if d.result_picture:
                self._set("image", d.result_picture)
            else:
                self._set_icon(d.result_icon)

    def _set_icon(self, name):
        self._show_icon(name)
        self._set("icon", name)

    def _pick_on_icon(self):
        d = IconPicker(self.key.get("on", {}).get("icon", ""), self)
        if d.exec():
            self.on_icon.setText(d.result_icon or "Choose…")
            self.on_icon.setIcon(icon_for(d.result_icon))
            self._set_on("icon", d.result_icon)

    # ---- live -------------------------------------------------------------
    def _set_live(self, field, value):
        if self._loading or self.key is None:
            return
        self.key.setdefault("live", {"type": "none"})[field] = value
        self._emit()

    def _live_type_changed(self):
        if self._loading or self.key is None:
            return
        t = self.live_type.currentData()
        defaults = {"clock": {"format": "%H:%M", "sub": "%a %d"}, "date": {"format": "%d", "sub": "%b"},
                    "command": {"command": "", "interval": 10, "show": "big"}, "timer": {"minutes": 25}}
        self.key["live"] = {"type": t, **defaults.get(t, {})}
        if t == "timer" and self.key.get("press", {}).get("type", "none") == "none":
            self.key["press"] = {"type": "timer", "minutes": 25}
            self.ed_press.load(self.key["press"])
        self._load_live()
        self._emit()

    def _load_live(self):
        live = self.key.get("live", {})
        t = live.get("type", "none")
        was = self._loading
        self._loading = True
        rows = {
            "fmt": t in ("clock", "date"), "sub": t in ("clock", "date"), "cmd": t == "command",
            "int": t == "command", "show": t == "command", "colour": t == "command", "min": t == "timer",
            "artist": t == "nowplaying", "music": t == "nowplaying",
        }
        widgets = {"fmt": self.live_fmt, "sub": self.live_sub, "cmd": self.live_cmd, "int": self.live_int,
                   "show": self.live_show, "colour": self.live_ok.parentWidget(), "min": self.live_min,
                   "artist": self.live_artist, "music": self.live_music}
        for k, w in widgets.items():
            self.live_form.setRowVisible(w, rows[k])
        self.live_fmt.setText(live.get("format", ""))
        self.live_sub.setText(live.get("sub", ""))
        self.live_cmd.setText(live.get("command", ""))
        self.live_int.setValue(int(live.get("interval", 10) or 10))
        self.live_show.setCurrentIndex(max(0, self.live_show.findData(live.get("show", "big"))))
        self.live_ok.set_color(live.get("ok_bg", ""))
        self.live_fail.set_color(live.get("fail_bg", ""))
        self.live_min.setValue(int(live.get("minutes", 25) or 0))
        self.live_artist.setChecked(bool(live.get("show_artist")))
        self.live_music.setChecked(bool(live.get("music_only")))
        hints = {
            "clock": "Codes: %H:%M = 14:05, %I:%M %p = 02:05 PM, %a %d = Sat 26.",
            "date": "Codes: %d = day, %b = month, %A = weekday.",
            "command": "Shows the first line the command prints. Exit code 0 counts as success.",
            "mic": "Turns red with “Muted” while the microphone is muted.",
            "volume": "Shows the speaker volume; turns red when muted.",
            "nowplaying": "Follows Spotify, browsers, VLC, Elisa and other players.",
            "timer": "Pressing the key starts and stops it.",
        }
        self.live_hint.setText(hints.get(t, ""))
        self.live_hint.setVisible(bool(hints.get(t)))
        self._loading = was

    # ---- folder -------------------------------------------------------------
    def _update_folder(self):
        has = self.key.get("folder") is not None
        self.folder_make.setVisible(not has)
        self.folder_open.setVisible(has)
        self.folder_del.setVisible(has)
        self.folder_hint.setText("This key opens 9 more keys. Its first key takes you back."
                                 if has else "Put 9 more keys behind this one.")

    def _make_folder(self):
        self.key["folder"] = C.blank_page(self.key.get("label") or "Folder", folder=True)
        if not self.key.get("icon"):
            self.key["icon"] = "folder"
            self._show_icon("folder")
        if self.key.get("press", {}).get("type", "none") == "none":
            self.key["press"] = {"type": "folder"}
            self.ed_press.load(self.key["press"])
        self._update_folder()
        self._emit()

    def _remove_folder(self):
        self.key["folder"] = None
        if self.key.get("press", {}).get("type") == "folder":
            self.key["press"] = {"type": "none"}
            self.ed_press.load(self.key["press"])
        self._update_folder()
        self._emit()


def describe_key(key: dict) -> str:
    """Tooltip text for a key tile."""
    lines = []
    press = key.get("press") or {}
    if press.get("type", "none") != "none":
        lines.append("Press: " + A.describe(press))
    for f, name in (("hold", "Hold"), ("double", "Double-press")):
        a = key.get(f) or {}
        if a.get("type", "none") != "none":
            lines.append(f"{name}: " + A.describe(a))
    if key.get("folder") is not None:
        lines.append("Opens a folder of 9 more keys")
    return "\n".join(lines) or "Does nothing yet. Click to set it up."
