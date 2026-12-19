"""桌面底部常驻悬浮窗（dock）：自定义按钮 + U 盘快捷入口 + 内嵌文件列表。

Windows 下用 SetWindowPos(HWND_BOTTOM) 把它压在桌面层，只在桌面可见；
Linux 下退回 WindowStaysOnBottomHint（是否生效看合成器）。
点文件夹 / U 盘按钮时，列表从 dock 上方直接展开（同黑色半透明风格），
再点一次收起，按钮图标换成向上箭头。
"""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QScroller,
    QVBoxLayout,
    QWidget,
)

from qfluentwidgets import FluentIcon, TransparentPushButton

from core import dock_store
from .touch_guard import TouchClickGuard

BAR_H = 40
ICON_COLOR = "#f2f2f2"
BG = "rgba(20, 20, 24, 0.78)"
PANEL_BG = "rgba(20, 20, 24, 0.92)"
BORDER = "rgba(255, 255, 255, 0.10)"
TEXT = "#f2f2f2"
MUTED = "#a8adb5"
PANEL_W = 340
PANEL_H = 300

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".ico"}
VIDEO_EXT = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".ts"}
AUDIO_EXT = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac"}
ARCHIVE_EXT = {".zip", ".rar", ".7z", ".tar", ".gz"}


def _icon_by_name(name: str) -> FluentIcon:
    return getattr(FluentIcon, name, FluentIcon.FOLDER)


def _file_icon(name: str) -> FluentIcon:
    low = name.lower()
    if "." not in low:
        return FluentIcon.FOLDER
    ext = "." + low.rsplit(".", 1)[-1]
    if ext in IMAGE_EXT:
        return FluentIcon.PHOTO
    if ext in VIDEO_EXT:
        return FluentIcon.MOVIE
    if ext in AUDIO_EXT:
        return FluentIcon.MUSIC
    if ext in ARCHIVE_EXT:
        return FluentIcon.ZIP_FOLDER
    if ext in {".exe", ".bat", ".cmd", ".lnk"}:
        return FluentIcon.APPLICATION
    return FluentIcon.DOCUMENT


def _tinted(icon: FluentIcon, color: str = ICON_COLOR, size: int = 15) -> QIcon:
    pm = icon.icon().pixmap(size, size)
    if pm.isNull():
        return QIcon()
    out = QPixmap(pm.size())
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.drawPixmap(0, 0, pm)
    p.setCompositionMode(QPainter.CompositionMode_SourceIn)
    p.fillRect(out.rect(), QColor(color))
    p.end()
    return QIcon(out)


class DockButton(TransparentPushButton):
    """dock 上的一格：Fluent 透明按钮，图标 + 名称。"""

    def __init__(self, icon: FluentIcon, text: str, parent=None):
        super().__init__(parent)
        self._base_icon = icon
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(28)
        self.setIcon(_tinted(icon))
        self.setIconSize(QSize(15, 15))
        self.setText(text)
        # 追加样式而不是覆盖：qfluentwidgets 的按钮靠自带 QSS 的 hasIcon 规则留图标位，
        # 整个覆盖掉的话 sizeHint 会算坏，图标和文字叠在一起。
        self.setStyleSheet(
            self.styleSheet()
            + f"\nTransparentPushButton {{ color: {TEXT}; font-size: 11px; }}"
            + "TransparentPushButton:hover { background: rgba(255, 255, 255, 0.10); }"
            + "TransparentPushButton:pressed { background: rgba(255, 255, 255, 0.06); }"
        )

    def set_icon(self, icon: FluentIcon):
        self.setIcon(_tinted(icon))

    def reset_icon(self):
        self.setIcon(_tinted(self._base_icon))


class DockWindow(QWidget):
    """屏幕底部常驻的桌面 dock。"""

    configRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnBottomHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self._drives: list[dict] = []
        self._open_path: str | None = None
        self._open_btn: DockButton | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        # ---- 文件列表面板（默认隐藏，从 dock 上方展开）----
        self.panel = QFrame(self)
        self.panel.setObjectName("dockPanel")
        self.panel.setStyleSheet(
            f"#dockPanel {{ background: {PANEL_BG}; border: 1px solid {BORDER};"
            f" border-radius: 10px; }}"
        )
        self.panel.setFixedWidth(PANEL_W)
        p_lay = QVBoxLayout(self.panel)
        p_lay.setContentsMargins(8, 8, 8, 8)
        p_lay.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(6)
        self.btn_up = TransparentPushButton(FluentIcon.UP, "上级", self.panel)
        self.btn_up.setFixedHeight(26)
        self.btn_up.setStyleSheet(
            self.btn_up.styleSheet()
            + f"\nTransparentPushButton {{ color: {TEXT}; font-size: 11px; }}"
            + "TransparentPushButton:hover { background: rgba(255, 255, 255, 0.10); }"
        )
        self.btn_up.clicked.connect(self._go_up)
        self.path_label = QLabel("", self.panel)
        self.path_label.setStyleSheet(f"color: {MUTED}; font-size: 11px;")
        self.path_label.setMaximumWidth(240)
        head.addWidget(self.btn_up)
        head.addWidget(self.path_label, 1)
        p_lay.addLayout(head)

        self.file_list = QListWidget(self.panel)
        self.file_list.setIconSize(QSize(18, 18))
        self.file_list.setUniformItemSizes(True)
        self.file_list.setSpacing(1)
        self.file_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.file_list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.file_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.file_list.setAttribute(Qt.WA_AcceptTouchEvents, True)
        self.file_list.setFixedHeight(PANEL_H)
        self.file_list.setStyleSheet(
            "QListWidget { background: transparent; border: none; outline: none;"
            f" color: {TEXT}; font-size: 12px; }}"
            f"QListWidget::item {{ padding: 6px 8px; border-radius: 6px; color: {TEXT}; }}"
            "QListWidget::item:hover { background: rgba(255, 255, 255, 0.10); }"
            "QListWidget::item:selected { background: rgba(255, 255, 255, 0.14); }"
        )
        # 原生触摸滚动（手指滑动带惯性），不是模拟鼠标拖动
        QScroller.grabGesture(self.file_list.viewport(),
                              QScroller.ScrollerGestureType.TouchGesture)
        self._list_guard = TouchClickGuard(self.file_list.viewport(), self)
        self.file_list.itemClicked.connect(self._on_item_clicked)
        p_lay.addWidget(self.file_list)

        self.panel.hide()
        outer.addWidget(self.panel, 0, Qt.AlignHCenter)

        # ---- dock 条 ----
        self.card = QFrame(self)
        self.card.setObjectName("dockCard")
        self.card.setStyleSheet(
            f"#dockCard {{ background: {BG}; border: 1px solid {BORDER};"
            f" border-radius: 10px; }}"
        )
        self.lay = QHBoxLayout(self.card)
        self.lay.setContentsMargins(6, 4, 6, 4)
        self.lay.setSpacing(2)
        outer.addWidget(self.card, 0, Qt.AlignHCenter)

        self.setMinimumWidth(80)
        self.reload()

        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._poll_drives)
        self._timer.start()

    # -------------------------------------------------------------- 内容
    def reload(self):
        cfg = dock_store.load_dock_cfg()
        self._clear_layout()
        self._open_path = None
        self._open_btn = None
        self.panel.hide()
        for b in cfg["buttons"]:
            icon = _icon_by_name(b.get("icon", "FOLDER"))
            btn = DockButton(icon, b["name"], parent=self.card)
            btn.clicked.connect(lambda _=None, b=b, btn=btn: self._run_button(b, btn))
            self.lay.addWidget(btn)
        self._drives_box = QHBoxLayout()
        self._drives_box.setSpacing(2)
        self.lay.addLayout(self._drives_box)
        self._drives = dock_store.list_removable_drives()
        self._render_drives()
        self._refresh_width()
        self.reposition()

    def _clear_layout(self):
        while self.lay.count():
            item = self.lay.takeAt(0)
            if item.layout():
                sub = item.layout()
                while sub.count():
                    it = sub.takeAt(0)
                    if it.widget():
                        it.widget().deleteLater()
            if item.widget():
                item.widget().deleteLater()

    def _render_drives(self):
        while self._drives_box.count():
            it = self._drives_box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if not self._drives:
            return
        sep = QFrame(self.card)
        sep.setFixedWidth(1)
        sep.setFixedHeight(18)
        sep.setStyleSheet(f"background: {BORDER};")
        self._drives_box.addWidget(sep)
        for d in self._drives:
            btn = DockButton(FluentIcon.FOLDER, d["label"], parent=self.card)
            btn.setToolTip(f"{d['path']}  剩余 {dock_store.fmt_size(d['free'])} / {dock_store.fmt_size(d['total'])}")
            btn.clicked.connect(lambda _=None, d=d, btn=btn: self._toggle_folder(d["path"], btn))
            self._drives_box.addWidget(btn)

    def _refresh_width(self):
        self.card.adjustSize()
        hint = self.card.sizeHint()
        w = max(100, hint.width(), PANEL_W if self.panel.isVisible() else 0)
        self.setFixedSize(w, self.sizeHint().height())

    def reposition(self):
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        self.adjustSize()
        x = area.center().x() - self.width() // 2
        y = area.bottom() - self.height() - 6
        self.move(x, y)
        self._apply_desktop_layer()

    def _apply_desktop_layer(self):
        """Windows：压到 HWND_BOTTOM，只在桌面可见。"""
        if not sys.platform.startswith("win"):
            return
        try:
            import ctypes
            hwnd = int(self.winId())
            HWND_BOTTOM = 1
            SWP_NOSIZE = 0x0001
            SWP_NOMOVE = 0x0002
            SWP_NOACTIVATE = 0x0010
            SWP_SHOWWINDOW = 0x0040
            ctypes.windll.user32.SetWindowPos(
                hwnd, HWND_BOTTOM, 0, 0, 0, 0,
                SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
        except Exception:
            pass

    def showEvent(self, event):
        super().showEvent(event)
        self.reposition()

    # -------------------------------------------------------------- 动作
    def _run_button(self, b: dict, btn: DockButton):
        action, target = b.get("action"), b.get("target", "")
        if not target:
            return
        if action == "url":
            import webbrowser
            webbrowser.open(target)
        elif action == "run":
            dock_store.run_target(target)
        elif os.path.isdir(target):
            self._toggle_folder(target, btn)
        else:
            dock_store.open_path(target)

    # -------------------------------------------------------------- 文件列表
    def _toggle_folder(self, path: str, btn: DockButton):
        if self._open_path == path and not self.panel.isHidden():
            self._close_panel()
            return
        if self._open_btn is not None:
            self._open_btn.reset_icon()
        self._open_path = path
        self._open_btn = btn
        btn.set_icon(FluentIcon.UP)
        self._show_folder(path)

    def _close_panel(self):
        if self._open_btn is not None:
            self._open_btn.reset_icon()
        self._open_path = None
        self._open_btn = None
        self.panel.hide()
        self._refresh_width()
        self.reposition()

    def _show_folder(self, path: str):
        self._open_path = path
        self.path_label.setText(path)
        self.path_label.setToolTip(path)
        self.file_list.clear()
        try:
            entries = sorted(dock_store.iter_dir(path),
                             key=lambda e: (not e["is_dir"], e["name"].lower()))
        except OSError as e:
            self.path_label.setText(f"打不开：{e}")
            entries = []
        for e in entries:
            size = "" if e["is_dir"] else dock_store.fmt_size(e["size"])
            text = f"{e['name']}    {size}" if size else e["name"]
            icon = FluentIcon.FOLDER if e["is_dir"] else _file_icon(e["name"])
            item = QListWidgetItem(_tinted(icon, TEXT, 16), text)
            item.setData(Qt.UserRole, e["path"])
            item.setData(Qt.UserRole + 1, e["is_dir"])
            self.file_list.addItem(item)
        if not entries:
            self.file_list.addItem("（空文件夹）")
        self.btn_up.setEnabled(os.path.dirname(path.rstrip("/\\")) != path.rstrip("/\\"))
        # 内容少的时候别留一大块空，最多 300
        self.file_list.setFixedHeight(min(PANEL_H, max(120, len(entries) * 31 + 12)))
        self.panel.show()
        self._refresh_width()
        self.reposition()

    def _go_up(self):
        if not self._open_path:
            return
        parent = os.path.dirname(self._open_path.rstrip("/\\"))
        if parent and parent != self._open_path:
            self._show_folder(parent)

    def _on_item_clicked(self, item: QListWidgetItem):
        if not self._list_guard.is_tap():
            return
        path = item.data(Qt.UserRole)
        if not path:
            return
        if item.data(Qt.UserRole + 1):
            self._show_folder(path)
        else:
            dock_store.open_path(path)

    # -------------------------------------------------------------- U 盘
    def _poll_drives(self):
        drives = dock_store.list_removable_drives()
        old = {d["path"] for d in self._drives}
        new = {d["path"] for d in drives}
        if new == old and len(drives) == len(self._drives):
            return
        inserted = [d for d in drives if d["path"] not in old]
        self._drives = drives
        self._render_drives()
        if inserted:
            for d in inserted:
                self._flash(f"检测到 U 盘：{d['label']}")
        if self._open_path and self._open_path not in new:
            self._close_panel()
        self._refresh_width()
        self.reposition()

    def _flash(self, text: str):
        self.setWindowOpacity(0.7)
        QTimer.singleShot(180, lambda: self.setWindowOpacity(1.0))
        self.setToolTip(text)

    def closeEvent(self, event):
        self._timer.stop()
        super().closeEvent(event)
