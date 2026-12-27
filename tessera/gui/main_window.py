"""Tessera's main window."""

from __future__ import annotations

import json
import os
from collections import OrderedDict

from PyQt6.QtCore import QProcess, Qt, QTimer, QUrl
from PyQt6.QtGui import QAction, QDesktopServices, QIcon, QKeySequence
from PyQt6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QMainWindow,
                             QMenu, QMessageBox, QPushButton, QSizePolicy, QSplitter, QToolButton, QVBoxLayout,
                             QWidget)

from .. import actions as A
from .. import apps as KA
from .. import config as C
from .. import live as L
from .. import paths
from .common import WheelGuard, app_icon, hint, icon_for
from .dialogs import ClaudeDialog, CombosDialog, SettingsDialog
from .grid import PageBar, PageGrid
from .key_inspector import KeyInspector, describe_key
from .profiles import OWN_WINDOW_CLASSES, LayoutDialog, LayoutList, app_name, rule_text


class MainWindow(QMainWindow):
    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.cfg = engine.cfg
        self.setWindowTitle("Tessera · MX Keypad")
        self.setWindowIcon(app_icon())
        self.resize(1220, 820)
        self._wheel_guard = WheelGuard(self)
        QApplication.instance().installEventFilter(self._wheel_guard)
        self.edit_pid = engine.current_profile_id()
        self.edit_page = 0
        self.edit_folder: list[int] = []
        self.sel = 0
        self.key_clipboard = None
        self.recent: OrderedDict = OrderedDict()
        self.undo_stack = [json.dumps(self.cfg)]
        self.undo_pos = 0
        self.tray_hint_shown = False

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(700)
        self._save_timer.timeout.connect(self._save)
        self._snap_timer = QTimer(self)
        self._snap_timer.setSingleShot(True)
        self._snap_timer.setInterval(600)
        self._snap_timer.timeout.connect(self._snapshot)
        self._live_timer = QTimer(self)
        self._live_timer.setInterval(2000)
        self._live_timer.timeout.connect(self._refresh_live_tiles)
        self._live_timer.start()

        self._build_toolbar()
        self._build_ui()
        engine.facesChanged.connect(self._on_faces)
        engine.viewChanged.connect(self._on_view_changed)
        engine.deviceChanged.connect(self._on_device)
        engine.windowSeen.connect(self._on_window_seen)
        self._on_device(engine.dev_state, engine.dev_detail)
        self._on_faces(engine.faces)
        self.refresh_all()

    # ------------------------------------------------------------------
    # layout
    # ------------------------------------------------------------------
    def _build_toolbar(self):
        tb = self.addToolBar("Main")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.act_undo = QAction(QIcon.fromTheme("edit-undo"), "Undo", self)
        self.act_undo.setShortcuts(QKeySequence.StandardKey.Undo)
        self.act_undo.triggered.connect(self.undo)
        self.act_redo = QAction(QIcon.fromTheme("edit-redo"), "Redo", self)
        self.act_redo.setShortcuts(QKeySequence.StandardKey.Redo)
        self.act_redo.triggered.connect(self.redo)
        tb.addAction(self.act_undo)
        tb.addAction(self.act_redo)
        tb.addSeparator()
        tb.addAction(QIcon.fromTheme("configure"), "Settings", self.open_settings)
        tb.addAction(QIcon.fromTheme("object-locked"), "Lock screen", lambda: self.open_settings(tab=1))
        self.apps_btn = QToolButton()
        self.apps_btn.setText("Apps")
        self.apps_btn.setIcon(QIcon.fromTheme("applications-games"))
        self.apps_btn.setToolTip("Keypad apps: Whack-a-mole and DETOUR. They borrow the keys and give them back "
                                 "when you close them.")
        self.apps_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.apps_btn.clicked.connect(self.open_apps)
        tb.addWidget(self.apps_btn)
        more = QToolButton()
        more.setText("More")
        more.setIcon(QIcon.fromTheme("application-menu"))
        more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        m = QMenu(more)
        m.addAction(QIcon.fromTheme("input-keyboard"), "Key combos (press keys together)…", self.open_combos)
        m.addAction(QIcon.fromTheme("dialog-messages"), "Claude Code status key…", self.open_claude)
        m.addSeparator()
        m.addAction(QIcon.fromTheme("document-export"), "Export settings…", self.export_cfg)
        m.addAction(QIcon.fromTheme("document-import"), "Import settings…", self.import_cfg)
        m.addAction(QIcon.fromTheme("document-revert"), "Restore a backup…", self.restore_backup)
        m.addAction(QIcon.fromTheme("view-refresh"), "Reset to the starter layouts…", self.reset_cfg)
        m.addSeparator()
        tr = m.addMenu(QIcon.fromTheme("tools-report-bug"), "Troubleshooting")
        tr.addAction(QIcon.fromTheme("view-refresh"), "Redraw all keys", self.engine.redraw)
        tr.addAction(QIcon.fromTheme("security-high"), "Allow keypad access again…", self.grant_access)
        tr.addAction(QIcon.fromTheme("run-build-install"), "Install / update VS Code helper",
                     self.install_vscode_helper)
        tr.addAction(QIcon.fromTheme("folder-open"), "Open config folder",
                     lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(C.CONFIG_DIR)))
        tr.addAction(QIcon.fromTheme("text-x-log"), "Open log file",
                     lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(paths.LOG_PATH)))
        m.addSeparator()
        m.addAction(QIcon.fromTheme("help-about"), "About Tessera", self.about)
        m.addAction(QIcon.fromTheme("application-exit"), "Quit Tessera", self.quit_requested)
        more.setMenu(m)
        tb.addWidget(more)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)
        self.dev_label = QLabel()
        self.dev_label.setContentsMargins(8, 0, 12, 0)
        tb.addWidget(self.dev_label)

    def _build_ui(self):
        central = QWidget()
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # permission / status banner
        self.banner = QFrame()
        self.banner.setObjectName("banner")
        self.banner.setStyleSheet("#banner{background:#1d5f8f;} #banner QLabel{color:white;}")
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(16, 10, 16, 10)
        self.banner_text = QLabel()
        self.banner_text.setWordWrap(True)
        bl.addWidget(self.banner_text, 1)
        self.banner_btn = QPushButton(QIcon.fromTheme("security-high"), "Allow access…")
        self.banner_btn.clicked.connect(self.grant_access)
        bl.addWidget(self.banner_btn)
        self.banner.hide()
        v.addWidget(self.banner)

        # a keypad app has the keys
        self.lent_banner = QFrame()
        self.lent_banner.setObjectName("lentBanner")
        self.lent_banner.setStyleSheet("#lentBanner{background:#24496b;} #lentBanner QLabel{color:white;}")
        ll = QHBoxLayout(self.lent_banner)
        ll.setContentsMargins(16, 8, 16, 8)
        ll.setSpacing(12)
        self.lent_icon = QLabel()
        self.lent_icon.setFixedSize(32, 32)
        ll.addWidget(self.lent_icon)
        self.lent_text = QLabel()
        self.lent_text.setWordWrap(True)
        ll.addWidget(self.lent_text, 1)
        self.lent_btn = QPushButton()
        self.lent_btn.clicked.connect(lambda: self._lent_app and self.launch_app(self._lent_app.key))
        ll.addWidget(self.lent_btn)
        self._lent_app = None
        self.lent_banner.hide()
        v.addWidget(self.lent_banner)

        split = QSplitter(Qt.Orientation.Horizontal)
        # left: layouts
        self.layouts = LayoutList()
        self.layouts.selected.connect(self._profile_selected)
        self.layouts.request.connect(self._layout_request)
        self.layouts.setMinimumWidth(230)
        split.addWidget(self.layouts)

        # center: header + pages + grid
        center = QWidget()
        cv = QVBoxLayout(center)
        cv.setContentsMargins(18, 12, 18, 10)
        head = QHBoxLayout()
        self.head_icon = QLabel()
        head.addWidget(self.head_icon)
        hv = QVBoxLayout()
        hv.setSpacing(0)
        self.head_title = QLabel()
        f = self.head_title.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.45)
        self.head_title.setFont(f)
        hv.addWidget(self.head_title)
        self.head_rule = QLabel()
        self.head_rule.setTextFormat(Qt.TextFormat.RichText)
        self.head_rule.linkActivated.connect(lambda _: self._layout_request("edit", self.edit_pid))
        hv.addWidget(self.head_rule)
        head.addLayout(hv, 1)
        self.live_chip = QLabel()
        head.addWidget(self.live_chip)
        self.show_btn = QPushButton(QIcon.fromTheme("view-visible"), "Show on keypad")
        self.show_btn.setCheckable(True)
        self.show_btn.setToolTip("Put this layout on the keypad now, whatever app you're in. "
                                 "Click again to go back to automatic.")
        self.show_btn.toggled.connect(self._show_on_keypad)
        head.addWidget(self.show_btn)
        cv.addLayout(head)
        cv.addSpacing(8)
        self.pagebar = PageBar()
        self.pagebar.pageChosen.connect(self._page_chosen)
        self.pagebar.addPage.connect(self._page_add)
        self.pagebar.pageMenu.connect(self._page_menu)
        self.pagebar.renamePage.connect(self._page_rename)
        self.pagebar.leaveFolder.connect(self._leave_folder)
        self.pagebar.movePage.connect(self._page_moved)
        cv.addWidget(self.pagebar)
        cv.addSpacing(8)
        self.grid = PageGrid()
        self.grid.selected.connect(self.select)
        self.grid.activated.connect(self._activated)
        self.grid.dropped.connect(self._dropped)
        self.grid.menuRequested.connect(self._key_menu)
        cv.addWidget(self.grid, 0, Qt.AlignmentFlag.AlignHCenter)
        self.page_hint = hint("")
        self.page_hint.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        cv.addWidget(self.page_hint)
        tip = hint("Click a key to change it  ·  drag to move it (Ctrl+drag copies)  ·  right-click for more")
        tip.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        cv.addWidget(tip)
        cv.addStretch(1)
        split.addWidget(center)

        # right: key editor
        self.inspector = KeyInspector(self)
        self.inspector.changed.connect(self._key_changed)
        self.inspector.openFolder.connect(self._enter_folder)
        self.inspector.copyRequested.connect(lambda: self._key_copy(self.sel))
        self.inspector.pasteRequested.connect(lambda: self._key_paste(self.sel))
        self.inspector.clearRequested.connect(lambda: self._key_clear(self.sel))
        split.addWidget(self.inspector)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        split.setCollapsible(1, False)
        split.setSizes([260, 520, 440])
        v.addWidget(split, 1)
        self.setCentralWidget(central)
        self.view_label = QLabel()
        self.statusBar().addWidget(self.view_label, 1)

    # ------------------------------------------------------------------
    # host API used by child widgets
    # ------------------------------------------------------------------
    def profiles(self):
        return [(p["id"], p["name"]) for p in self.cfg["profiles"]]

    def recent_windows(self):
        return list(reversed(self.recent.items()))[:15]

    def test_action(self, action: dict):
        a = json.loads(json.dumps(action))
        ctx = {"index": self.sel if isinstance(self.sel, int) else None, "uid": "editor/test", "label": "Test"}
        if a.get("type") in ("page", "folder"):
            QMessageBox.information(self, "Try it", "Page and folder actions only work on the keypad itself.")
            return
        self.engine.runner.run(a, ctx)
        self.statusBar().showMessage(f"Ran: {A.describe(a)}", 3000)

    # ------------------------------------------------------------------
    # model helpers
    # ------------------------------------------------------------------
    def edit_profile(self) -> dict:
        for p in self.cfg["profiles"]:
            if p["id"] == self.edit_pid:
                return p
        self.edit_pid = self.cfg["profiles"][0]["id"]
        return self.cfg["profiles"][0]

    def edit_page_obj(self) -> dict:
        prof = self.edit_profile()
        if self.edit_page >= len(prof["pages"]):
            self.edit_page = 0
            self.edit_folder = []
        page = prof["pages"][self.edit_page]
        path = []
        for idx in self.edit_folder:
            k = page["keys"][idx]
            if not k.get("folder"):
                break
            path.append(idx)
            page = k["folder"]
        self.edit_folder = path
        return page

    def editor_face(self, key: dict) -> dict:
        face = {f: key.get(f) for f in ("bg", "fg", "icon", "image", "label", "label_pos", "font_size")}
        if key.get("folder") is not None and not face["icon"] and not face["image"]:
            face["icon"] = "folder"
        live = key.get("live") or {}
        if live.get("type", "none") != "none":
            face.update(L.live_face(live, self.engine.sources, key, None))
        return face

    # ------------------------------------------------------------------
    # refresh
    # ------------------------------------------------------------------
    def refresh_all(self):
        prof = self.edit_profile()
        self.layouts.load(self.cfg["profiles"], self.edit_pid, self.cfg["default_profile"],
                          self.engine.current_profile_id())
        self.edit_page_obj()  # drops folder steps / page indexes that no longer exist
        folder_names = []
        page = prof["pages"][self.edit_page]
        for idx in self.edit_folder:
            k = page["keys"][idx]
            folder_names.append(k.get("label") or f"Key {idx + 1}")
            page = k["folder"]
        self.pagebar.load([p["name"] for p in prof["pages"]], self.edit_page, folder_names)
        self.refresh_header()
        self.refresh_grid()
        self.select(self.sel)
        self._update_undo()

    def refresh_header(self):
        prof = self.edit_profile()
        self.head_icon.setPixmap(icon_for(prof.get("icon") or "input-keyboard", 36).pixmap(36, 36))
        self.head_title.setText(prof["name"])
        rule = rule_text(prof, self.cfg["default_profile"])
        self.head_rule.setText(f"{rule}  ·  <a href='edit'>change</a>")
        on_now = self.engine.current_profile_id() == prof["id"]
        pinned = self.engine.pinned_profile == prof["id"]
        if on_now:
            self.live_chip.setText("<span style='background:#1f7a4d;color:white;'>&nbsp;● On the keypad now&nbsp;</span>")
        else:
            self.live_chip.setText(f"<span style='color:#8a929d'>Keypad shows {self.engine.profile()['name']}</span>")
        self.show_btn.blockSignals(True)
        self.show_btn.setChecked(pinned)
        self.show_btn.setText("Back to automatic" if pinned else "Show on keypad")
        self.show_btn.setVisible(pinned or not on_now)
        self.show_btn.blockSignals(False)
        # where the page buttons lead
        names = [p["name"] for p in prof["pages"]]
        if prof.get("append_default_pages") and prof["id"] != self.cfg["default_profile"]:
            dp = next(p for p in self.cfg["profiles"] if p["id"] == self.cfg["default_profile"])
            names += [dp["name"] + (f": {p['name']}" if len(dp["pages"]) > 1 else "") for p in dp["pages"]]
        bt = prof.get("buttons") or {}
        ops = {((bt.get(s) or {}).get("press") or {}).get("op") for s in ("left", "right")}
        is_main = prof["id"] == self.cfg["default_profile"] or not prof.get("append_default_pages")
        if not is_main and ops == {"main", "app"}:
            dp = next(p for p in self.cfg["profiles"] if p["id"] == self.cfg["default_profile"])
            self.page_hint.setText(f"On the keypad: the page buttons switch between these keys and "
                                   f"your {dp['name']} keys.")
            self.page_hint.show()
        elif len(names) > 1:
            self.page_hint.setText("Page buttons go through: " + "  ›  ".join(names))
            self.page_hint.show()
        else:
            self.page_hint.hide()
        bt = prof.get("buttons") or {}
        self.grid.set_button_texts(self._button_text(bt.get("left")), self._button_text(bt.get("right")))

    def _button_text(self, b) -> str:
        a = (b or {}).get("press") or {}
        if a.get("type") == "page":
            prof = self.edit_profile()
            main = next((p["name"] for p in self.cfg["profiles"] if p["id"] == self.cfg["default_profile"]), "Home")
            is_main = prof["id"] == self.cfg["default_profile"] or not prof.get("append_default_pages")
            several = len(prof["pages"]) > 1
            return {"next": "Next page", "prev": "Previous page", "first": "First page", "back": "Back",
                    "home": "First page", "goto": f"Page {int(a.get('page', 0)) + 1}",
                    "main": ("Next page" if several else "") if is_main else main,
                    "app": ("First page" if several else "") if is_main else prof["name"],
                    }.get(a.get("op"), "Page")
        if a.get("type", "none") == "none":
            return "Nothing"
        return A.describe(a)[:22]

    def refresh_grid(self):
        keys = self.edit_page_obj()["keys"]
        self.grid.set_faces([self.editor_face(k) for k in keys])
        infos = []
        for k in keys:
            badges = []
            if (k.get("hold") or {}).get("type", "none") != "none":
                badges.append("hold")
            if (k.get("double") or {}).get("type", "none") != "none":
                badges.append("2×")
            empty = (not k.get("label") and not k.get("icon") and not k.get("image") and k.get("folder") is None
                     and (k.get("press") or {}).get("type", "none") == "none"
                     and (k.get("live") or {}).get("type", "none") == "none")
            infos.append((describe_key(k), badges, empty))
        self.grid.set_info(infos)

    def _refresh_live_tiles(self):
        if self.isVisible():
            self.refresh_grid()

    def select(self, slot):
        self.sel = slot
        self.grid.set_selection(slot)
        prof = self.edit_profile()
        where = prof["name"]
        if len(prof["pages"]) > 1:
            where += " › " + prof["pages"][self.edit_page]["name"]
        if self.edit_folder:
            where += " › folder"
        if slot in ("left", "right"):
            self.inspector.load(prof["buttons"][slot], slot, where)
        else:
            self.inspector.load(self.edit_page_obj()["keys"][slot], slot, f"Key {slot + 1}  ·  {where}")

    # ------------------------------------------------------------------
    # committing changes
    # ------------------------------------------------------------------
    def commit(self, refresh_profiles: bool = False):
        self.engine.set_config(self.cfg)
        self._save_timer.start()
        self._snap_timer.start()
        if refresh_profiles:
            self.refresh_all()

    def _save(self):
        try:
            C.save(self.cfg)
            self.statusBar().showMessage("Saved", 1500)
        except OSError as e:
            QMessageBox.warning(self, "Tessera", f"Could not save settings: {e}")

    def flush(self):
        if self._save_timer.isActive():
            self._save_timer.stop()
            self._save()

    def _snapshot(self):
        s = json.dumps(self.cfg)
        if s == self.undo_stack[self.undo_pos]:
            return
        del self.undo_stack[self.undo_pos + 1:]
        self.undo_stack.append(s)
        if len(self.undo_stack) > 100:
            self.undo_stack.pop(0)
        self.undo_pos = len(self.undo_stack) - 1
        self._update_undo()

    def _update_undo(self):
        self.act_undo.setEnabled(self.undo_pos > 0 or self._snap_timer.isActive())
        self.act_redo.setEnabled(self.undo_pos < len(self.undo_stack) - 1)

    def _load_cfg(self, cfg: dict):
        cfg = C.normalize_config(cfg)
        self.cfg.clear()
        self.cfg.update(cfg)
        self.engine.set_config(self.cfg)
        self._save_timer.start()
        self.refresh_all()

    def undo(self):
        if self._snap_timer.isActive():
            self._snap_timer.stop()
            self._snapshot()
        if self.undo_pos > 0:
            self.undo_pos -= 1
            self._load_cfg(json.loads(self.undo_stack[self.undo_pos]))

    def redo(self):
        if self.undo_pos < len(self.undo_stack) - 1:
            self.undo_pos += 1
            self._load_cfg(json.loads(self.undo_stack[self.undo_pos]))

    # ------------------------------------------------------------------
    # keys
    # ------------------------------------------------------------------
    def _key_changed(self):
        self.refresh_grid()
        if self.sel in ("left", "right"):
            self.refresh_header()
        self.commit()

    def _activated(self, slot):
        if isinstance(slot, int) and self.edit_page_obj()["keys"][slot].get("folder") is not None:
            self._enter_folder(slot)
        else:
            self.select(slot)

    def _enter_folder(self, slot):
        self.edit_folder.append(slot)
        self.sel = 1
        self.refresh_all()

    def _leave_folder(self):
        if self.edit_folder:
            self.sel = self.edit_folder.pop()
            self.refresh_all()

    def _dropped(self, src, dst, copy):
        keys = self.edit_page_obj()["keys"]
        if copy:
            keys[dst] = C.clone(keys[src])
        else:
            keys[src], keys[dst] = keys[dst], keys[src]
        self.sel = dst
        self.refresh_grid()
        self.select(dst)
        self.commit()

    def _key_menu(self, slot, pos):
        if not isinstance(slot, int):
            return
        self.select(slot)
        key = self.edit_page_obj()["keys"][slot]
        m = QMenu(self)
        m.addAction(QIcon.fromTheme("media-playback-start"), "Try the press action",
                    lambda: self.test_action(key.get("press", {})))
        m.addSeparator()
        m.addAction(QIcon.fromTheme("edit-copy"), "Copy", lambda: self._key_copy(slot))
        pa = m.addAction(QIcon.fromTheme("edit-paste"), "Paste", lambda: self._key_paste(slot))
        pa.setEnabled(self.key_clipboard is not None)
        m.addAction(QIcon.fromTheme("edit-paste-style"), "Paste only the look", lambda: self._key_paste(slot, look=True)) \
            .setEnabled(self.key_clipboard is not None)
        m.addAction(QIcon.fromTheme("edit-clear"), "Clear", lambda: self._key_clear(slot))
        m.addSeparator()
        if key.get("folder") is not None:
            m.addAction(QIcon.fromTheme("folder-open"), "Open folder", lambda: self._enter_folder(slot))
        else:
            m.addAction(QIcon.fromTheme("folder-new"), "Turn into a folder", lambda: (self.inspector._make_folder()))
        send = m.addMenu(QIcon.fromTheme("document-send"), "Copy to another layout")
        for p in self.cfg["profiles"]:
            send.addAction(p["name"], lambda pid=p["id"]: self._key_copy_to(slot, pid))
        m.exec(pos)

    def _key_copy(self, slot):
        if isinstance(slot, int):
            self.key_clipboard = C.clone(self.edit_page_obj()["keys"][slot])
            self.statusBar().showMessage("Key copied", 1500)

    def _key_paste(self, slot, look=False):
        if not isinstance(slot, int) or self.key_clipboard is None:
            return
        keys = self.edit_page_obj()["keys"]
        if look:
            for f in ("label", "icon", "image", "bg", "fg", "label_pos", "font_size"):
                keys[slot][f] = self.key_clipboard.get(f)
        else:
            keys[slot] = C.clone(self.key_clipboard)
        self.refresh_grid()
        self.select(slot)
        self.commit()

    def _key_clear(self, slot):
        if isinstance(slot, int):
            self.edit_page_obj()["keys"][slot] = C.blank_key()
            self.refresh_grid()
            self.select(slot)
            self.commit()

    def _key_copy_to(self, slot, pid):
        key = C.clone(self.edit_page_obj()["keys"][slot])
        for p in self.cfg["profiles"]:
            if p["id"] == pid:
                page = p["pages"][0]
                for i, k in enumerate(page["keys"]):
                    if not k.get("label") and not k.get("icon") and k["press"]["type"] == "none" and not k.get("folder"):
                        page["keys"][i] = key
                        self.statusBar().showMessage(f"Copied to {p['name']}, key {i + 1}", 3000)
                        self.commit()
                        return
                QMessageBox.information(self, "Copy to profile",
                                        f"{p['name']}'s first page is full. Add a page there, or clear a key first.")

    # ------------------------------------------------------------------
    # pages
    # ------------------------------------------------------------------
    def _page_chosen(self, i):
        pages = self.edit_profile()["pages"]
        if not self.edit_folder and 0 <= i < len(pages) and 0 <= self.edit_page < len(pages) \
                and pages[i] is pages[self.edit_page]:
            # Same page, new position (a tab drag in progress): reloading the
            # tab bar here would cancel the drag.
            self.edit_page = i
            return
        self.edit_page = i
        self.edit_folder = []
        self.refresh_all()

    def _page_add(self):
        prof = self.edit_profile()
        prof["pages"].append(C.blank_page(f"Page {len(prof['pages']) + 1}"))
        self.edit_page = len(prof["pages"]) - 1
        self.edit_folder = []
        self.sel = 0
        self.commit()
        self.refresh_all()

    def _page_rename(self, i):
        prof = self.edit_profile()
        name, ok = QInputDialog.getText(self, "Rename page", "Page name:", text=prof["pages"][i]["name"])
        if ok and name.strip():
            prof["pages"][i]["name"] = name.strip()
            self.commit()
            self.refresh_all()

    def _page_menu(self, i, pos):
        if i < 0:
            return
        prof = self.edit_profile()
        m = QMenu(self)
        m.addAction(QIcon.fromTheme("edit-rename"), "Rename…", lambda: self._page_rename(i))
        m.addAction(QIcon.fromTheme("edit-copy"), "Duplicate", lambda: self._page_dup(i))
        d = m.addAction(QIcon.fromTheme("edit-delete"), "Delete", lambda: self._page_delete(i))
        d.setEnabled(len(prof["pages"]) > 1)
        mv = m.addMenu(QIcon.fromTheme("document-send"), "Move to profile")
        for p in self.cfg["profiles"]:
            if p["id"] != prof["id"]:
                mv.addAction(p["name"], lambda pid=p["id"]: self._page_move_to(i, pid))
        m.exec(pos)

    def _page_dup(self, i):
        prof = self.edit_profile()
        page = C.clone(prof["pages"][i])
        page["name"] += " copy"
        prof["pages"].insert(i + 1, page)
        self.edit_page = i + 1
        self.commit()
        self.refresh_all()

    def _page_delete(self, i):
        prof = self.edit_profile()
        if len(prof["pages"]) <= 1:
            return
        if QMessageBox.question(self, "Delete page", f"Delete the page “{prof['pages'][i]['name']}” and its keys?") \
                != QMessageBox.StandardButton.Yes:
            return
        del prof["pages"][i]
        self.edit_page = max(0, min(self.edit_page, len(prof["pages"]) - 1))
        self.edit_folder = []
        self.commit()
        self.refresh_all()

    def _page_move_to(self, i, pid):
        prof = self.edit_profile()
        if len(prof["pages"]) <= 1:
            QMessageBox.information(self, "Move page", "A profile needs at least one page. Duplicate it instead.")
            return
        page = prof["pages"].pop(i)
        for p in self.cfg["profiles"]:
            if p["id"] == pid:
                p["pages"].append(page)
        self.edit_page = 0
        self.commit()
        self.refresh_all()

    def _page_moved(self, a, b):
        pages = self.edit_profile()["pages"]
        editing = pages[self.edit_page] if 0 <= self.edit_page < len(pages) else None
        page = pages.pop(a)
        pages.insert(b, page)
        # tabMoved fires at every step of a drag; the tab bar already shows the
        # new order, so only mirror it in the config (reloading would end the drag).
        if editing is not None:
            self.edit_page = next(i for i, p in enumerate(pages) if p is editing)
        self.commit()

    # ------------------------------------------------------------------
    # profiles
    # ------------------------------------------------------------------
    def _profile_selected(self, pid):
        self.edit_pid = pid
        self.edit_page = 0
        self.edit_folder = []
        self.sel = 0
        self.refresh_all()

    def _profile(self, pid):
        return next((p for p in self.cfg["profiles"] if p["id"] == pid), None)

    def _layout_request(self, what, pid):
        if what == "new":
            return self._layout_new()
        p = self._profile(pid)
        if p is None:
            return
        ps = self.cfg["profiles"]
        if what == "edit":
            d = LayoutDialog(p, pid == self.cfg["default_profile"], self, parent=self)
            if d.exec():
                p.update({k: d.p[k] for k in ("name", "icon", "match", "append_default_pages") if k in d.p})
                self.commit()
                self.refresh_all()
        elif what == "duplicate":
            c = C.clone(p)
            c["id"] = C.new_id("p")
            c["name"] += " copy"
            c["match"] = {"windows": [], "title": ""}
            ps.insert(ps.index(p) + 1, C.normalize_profile(c))
            self.edit_pid = c["id"]
            self.edit_page, self.edit_folder, self.sel = 0, [], 0
            self.commit()
            self.refresh_all()
        elif what in ("up", "down"):
            i = ps.index(p)
            j = i + (-1 if what == "up" else 1)
            if 0 <= j < len(ps):
                ps[i], ps[j] = ps[j], ps[i]
                self.commit()
                self.refresh_all()
        elif what == "default":
            self.cfg["default_profile"] = pid
            self.commit()
            self.refresh_all()
        elif what == "enable":
            p["enabled"] = not p.get("enabled", True)
            self.commit()
            self.refresh_all()
        elif what == "delete":
            if pid == self.cfg["default_profile"] or len(ps) <= 1:
                return
            if QMessageBox.question(self, "Delete layout", f"Delete the layout “{p['name']}” and all its keys?\n"
                                                           "(Undo brings it back.)") \
                    != QMessageBox.StandardButton.Yes:
                return
            self.cfg["profiles"] = [x for x in ps if x["id"] != pid]
            if self.edit_pid == pid:
                self.edit_pid = self.cfg["default_profile"]
                self.edit_page, self.edit_folder, self.sel = 0, [], 0
            self.commit()
            self.refresh_all()

    def _layout_new(self):
        cur = self.edit_profile()
        blank = C.normalize_profile({"name": "", "pages": [C.blank_page("Page 1")],
                                     "match": {"windows": [], "title": ""}})
        d = LayoutDialog(blank, False, self, new=True, copy_from=cur["name"], parent=self)
        if not d.exec():
            return
        p = d.p
        if d.start_with_copy():
            p["pages"] = C.clone(cur["pages"])
            p["buttons"] = C.clone(cur.get("buttons") or p.get("buttons"))
            p["combos"] = C.clone(cur.get("combos") or [])
        p = C.normalize_profile(p)
        # a layout for an app goes first, so it wins over broader ones
        self.cfg["profiles"].insert(0 if p["match"].get("windows") else len(self.cfg["profiles"]), p)
        self.edit_pid = p["id"]
        self.edit_page, self.edit_folder, self.sel = 0, [], 0
        self.commit()
        self.refresh_all()
        self.statusBar().showMessage(f"Made “{p['name']}”. Click a key to set it up.", 6000)

    def _show_on_keypad(self, on: bool):
        self.engine.api_set_profile(self.edit_pid if on else "auto")
        self.refresh_header()

    def _on_window_seen(self, cls, caption, desktop):
        if cls.lower() in OWN_WINDOW_CLASSES:
            return
        self.recent.pop(cls, None)
        self.recent[cls] = caption
        while len(self.recent) > 30:
            self.recent.popitem(last=False)

    def open_combos(self):
        d = CombosDialog(self, self.edit_profile(), self)
        d.exec()
        if d.changed_any:
            self.commit()

    # ------------------------------------------------------------------
    # engine feedback
    # ------------------------------------------------------------------
    def _on_faces(self, faces):
        pass

    def _on_view_changed(self):
        prof = self.engine.profile()
        win = self.engine.window[0]
        if self.engine.pinned_profile:
            why = "you picked it with “Show on keypad”"
        elif prof["id"] == self.cfg["default_profile"]:
            why = "no other layout fits " + (app_name(win) if win else "this window")
        else:
            why = f"you're in {app_name(win)}" if win else rule_text(prof, self.cfg["default_profile"])
        page = self.engine.view_name()
        many = len(self.engine.pages()) > 1 or bool(self.engine.folder_path)
        self.view_label.setText(f"Keypad is showing <b>{prof['name']}</b>" + (f" › {page}" if many else "")
                                + f"  —  {why}")
        if hasattr(self, "layouts"):
            self.layouts.load(self.cfg["profiles"], self.edit_pid, self.cfg["default_profile"],
                              self.engine.current_profile_id())
            self.refresh_header()

    def _on_device(self, state, detail):
        self._on_view_changed()
        uinput_ok = os.access("/dev/uinput", os.W_OK)
        texts = {
            "connected": ("● MX Keypad connected" + (f" · firmware {detail}" if detail else ""), "#2e9e5b"),
            "absent": ("○ MX Keypad not plugged in", "#8a929d"),
            "no_permission": ("● MX Keypad found, needs permission", "#d99a1e"),
            "error": (f"● MX Keypad error: {detail}", "#d9534f"),
            "lent": (f"● {detail or 'Another app'} has the keys", "#3b82c4"),
        }
        t, col = texts.get(state, (state, "#8a929d"))
        self.dev_label.setText(f"<span style='color:{col};font-weight:600'>{t}</span>")
        self._show_lent(detail if state == "lent" else None)
        if state == "no_permission" or not uinput_ok:
            what = []
            if state == "no_permission":
                what.append("talk to the keypad")
            if not uinput_ok:
                what.append("send shortcuts and type text")
            self.banner_text.setText("<b>One-time setup:</b> Tessera needs permission to " + " and to ".join(what) +
                                     ". Click “Allow access” and enter your password once. Nothing else changes.")
            self.banner.show()
        else:
            self.banner.hide()

    def _show_lent(self, name):
        app = KA.by_name(name) if name else None
        self._lent_app = app
        if not name:
            self.lent_banner.hide()
            return
        from PyQt6.QtCore import QSize
        if app is not None:
            self.lent_icon.setPixmap(QIcon(app.icon_path).pixmap(QSize(32, 32), self.devicePixelRatioF()))
        self.lent_icon.setVisible(app is not None)
        self.lent_text.setText(f"<b>{name} is using your keypad.</b> Your layouts come back when you close it "
                               "(or click ◀ Tessera in it). Locking the screen gives the keys back right away.")
        self.lent_btn.setText(f"Show {name}")
        self.lent_btn.setVisible(app is not None)
        self.lent_banner.show()

    def install_vscode_helper(self):
        from .. import vscode as V
        self.statusBar().showMessage("Installing the VS Code helper…")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            msg = V.install_extension()
        except Exception as e:  # noqa: BLE001
            msg = f"Couldn't install the VS Code helper: {e}"
        finally:
            QApplication.restoreOverrideCursor()
        self.statusBar().clearMessage()
        QMessageBox.information(self, "VS Code helper", msg)

    def grant_access(self):
        if not os.path.exists(paths.GRANT_SCRIPT):
            QMessageBox.warning(self, "Tessera", f"Missing {paths.GRANT_SCRIPT}")
            return
        self.banner_btn.setEnabled(False)
        self.banner_text.setText("Waiting for your password…")
        proc = QProcess(self)
        proc.finished.connect(lambda code, _st: self._granted(code, proc))
        proc.start("pkexec", [paths.GRANT_SCRIPT])

    def _granted(self, code, proc):
        self.banner_btn.setEnabled(True)
        out = bytes(proc.readAllStandardError()).decode(errors="replace").strip()
        if code == 0:
            self.statusBar().showMessage("Access granted. Looking for the keypad…", 5000)
            self.engine.runner.keyboard.close()
            QTimer.singleShot(1200, self._after_grant)
        else:
            self._on_device(self.engine.dev_state, self.engine.dev_detail)
            if code not in (126, 127):
                QMessageBox.warning(self, "Tessera", f"Setup did not finish (code {code}).\n{out}")

    def _after_grant(self):
        self.engine._poll_device()
        self._on_device(self.engine.dev_state, self.engine.dev_detail)
        if self.engine.dev_state == "no_permission":
            QMessageBox.information(self, "Tessera", "Permission is set. Unplug the keypad and plug it back in "
                                                     "to finish.")

    # ------------------------------------------------------------------
    # dialogs
    # ------------------------------------------------------------------
    def open_settings(self, tab: int = 0):
        d = SettingsDialog(self.cfg["settings"], self, engine=self.engine)
        d.tabs.setCurrentIndex(tab)
        if d.exec():
            auto = d.autostart.isChecked()
            self.cfg["settings"].update(d.values())
            try:
                paths.set_autostart(auto)
            except OSError as e:
                QMessageBox.warning(self, "Tessera", f"Could not change autostart: {e}")
            self.commit()
        elif d.password_changed or d.sequence_changed:
            # saving the password or the unlock sequence takes effect even if the dialog is cancelled
            for k in ("password_store", "unlock_sequence", "unlock_mode"):
                self.cfg["settings"][k] = d.s.get(k, self.cfg["settings"].get(k))
            self.commit()

    def open_claude(self):
        ClaudeDialog(self.engine, self).exec()

    def export_cfg(self):
        p, _ = QFileDialog.getSaveFileName(self, "Export Tessera settings",
                                           os.path.expanduser("~/tessera-settings.json"), "JSON (*.json)")
        if p:
            C.save(self.cfg, p)
            self.statusBar().showMessage(f"Exported to {p}", 4000)

    def import_cfg(self):
        p, _ = QFileDialog.getOpenFileName(self, "Import Tessera settings", os.path.expanduser("~"), "JSON (*.json)")
        if not p:
            return
        try:
            with open(p) as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Import", f"Could not read {p}: {e}")
            return
        box = QMessageBox(self)
        box.setWindowTitle("Import")
        box.setText("Add the imported profiles to yours, or replace everything?")
        add = box.addButton("Add profiles", QMessageBox.ButtonRole.AcceptRole)
        rep = box.addButton("Replace everything", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        C.backup(self.cfg)
        if box.clickedButton() is rep:
            self._load_cfg(data)
        elif box.clickedButton() is add:
            new = C.normalize_config(data)
            ids = {p["id"] for p in self.cfg["profiles"]}
            for prof in new["profiles"]:
                if prof["id"] in ids:
                    prof["id"] = C.new_id("p")
                self.cfg["profiles"].append(prof)
            self._load_cfg(self.cfg)
        self._snapshot()

    def restore_backup(self):
        p, _ = QFileDialog.getOpenFileName(self, "Restore a backup", C.BACKUP_DIR, "JSON (*.json)")
        if p:
            try:
                with open(p) as f:
                    data = json.load(f)
            except (OSError, ValueError) as e:
                QMessageBox.warning(self, "Restore", f"Could not read {p}: {e}")
                return
            C.backup(self.cfg)
            self._load_cfg(data)
            self._snapshot()

    def reset_cfg(self):
        if QMessageBox.question(self, "Reset", "Replace all profiles with the starter profiles? "
                                               "A backup of your current setup is saved first.") \
                == QMessageBox.StandardButton.Yes:
            C.backup(self.cfg)
            settings = dict(self.cfg["settings"])
            self._load_cfg({"settings": settings})
            self.edit_pid = self.cfg["default_profile"]
            self.refresh_all()
            self._snapshot()

    def about(self):
        QMessageBox.about(self, "About Tessera",
                          "<b>Tessera</b><br>A companion app for the Logitech MX Keypad on KDE Plasma.<br><br>"
                          "Not made by or affiliated with Logitech.<br><br>"
                          f"Settings: {C.CONFIG_PATH}<br>Log: {paths.LOG_PATH}<br><br>"
                          "Protocol knowledge thanks to the open-source projects mx-keypad, maixy and OpenLogi.")

    on_quit = None  # set by the app

    def open_apps(self):
        from .apps_panel import AppsPanel
        panel = AppsPanel(self.engine, self)
        panel.launched.connect(self.launch_app)
        panel.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        panel.popup_under(self.apps_btn)

    def launch_app(self, key):
        app = KA.BY_KEY[key]
        if KA.launch(key):
            busy = self.engine.dev_state == "lent" and self.engine.dev_detail == app.name
            self.statusBar().showMessage(f"Showing {app.name}…" if busy or KA.is_open(app) else
                                         f"Opening {app.name}… it takes the keys in a moment.", 6000)
        else:
            self._app_failed(app.name)

    def _app_failed(self, name):
        QMessageBox.warning(self, "Tessera", f"Couldn't start {name}. See the log (More → Troubleshooting).")

    def quit_requested(self):
        if self.on_quit:
            self.on_quit()

    def closeEvent(self, ev):
        self.flush()
        if getattr(self, "keep_running_in_tray", True):
            ev.ignore()
            self.hide()
            if not self.tray_hint_shown:
                self.tray_hint_shown = True
                self.engine.notice.emit("Tessera is still running",
                                        "The keypad keeps working. Open Tessera again from the tray icon or the app menu.")
        else:
            ev.accept()
