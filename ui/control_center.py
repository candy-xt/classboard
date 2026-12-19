"""托盘控制中心：点托盘图标弹出的「快捷面板」。

版式照 Class Widgets 2 的快捷面板：
带标题栏的普通窗口 → logo + 标题 + 右上链接 → 快捷方式方格（固定宽度、左对齐）
→ 当前班级卡片（左侧竖线）→ 分隔线 + 底部圆钮。
窗口失焦自动收起，Esc 也能关。
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from qfluentwidgets import FluentIcon, IconWidget, isDarkTheme

from .theme import BRAND

SHOW_UPDATE = True     # 检查更新：保留
SHOW_CONSOLE = False   # 控制台 / 云端状态：隐藏
PANEL_WIDTH = 375
TILE_W = 109          # (375 - 14*2) / 3 - 6，和 CW2 的 cellWidth 一致
BOX_H = 56            # 图标块高度：cellHeight 84 - 文字行
TILE_H = 78           # 整格高度（图标块 + 文字）


def _colors() -> dict:
    dark = isDarkTheme()
    return {
        "bg": "#272727" if dark else "#f7f7f8",
        "card": "#303030" if dark else "#ffffff",
        "card_border": "#3d3d3d" if dark else "#e8e8ee",
        "card_hover": "#383838" if dark else "#f4f6fb",
        "muted": "#9aa0a6" if dark else "#8a8f98",
        "text": "#f2f2f2" if dark else "#17191c",
        "divider": "#3a3a3a" if dark else "#e2e4e9",
        "icon_bg": "#3a3a3a" if dark else "#f1f4f9",
    }


def tinted_pixmap(icon: FluentIcon, color: str, size: int = 22) -> QPixmap:
    """把 FluentIcon 的单色图标染成指定颜色（保留透明度）。"""
    src: QIcon = icon.icon()
    pm = src.pixmap(size, size)
    if pm.isNull():
        return pm
    out = QPixmap(pm.size())
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.drawPixmap(0, 0, pm)
    p.setCompositionMode(QPainter.CompositionMode_SourceIn)
    p.fillRect(out.rect(), QColor(color))
    p.end()
    return out


class ShortcutTile(QWidget):
    """快捷方式：白底圆角方框（彩色图标居中），文字在框下方。"""

    clicked = Signal()

    def __init__(self, icon: FluentIcon, text: str, color: str = BRAND, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(TILE_W, TILE_H)
        self._color = color
        self._icon = icon

        self.box = QFrame(self)
        self.box.setObjectName("tileBox")
        self.box.setGeometry(0, 0, TILE_W, BOX_H)

        self.icon_label = QLabel(self.box)
        self.icon_label.setGeometry(0, 0, TILE_W, BOX_H)
        self.icon_label.setAlignment(Qt.AlignCenter)
        self.icon_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._paint_icon()

        self.label = QLabel(text, self)
        self.label.setGeometry(0, BOX_H + 4, TILE_W, 18)
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._apply_style()

    def _paint_icon(self):
        self.icon_label.setPixmap(tinted_pixmap(self._icon, self._color, 24))

    def _apply_style(self):
        c = _colors()
        self.setStyleSheet(
            f"#tileBox {{ background: {c['card']}; border: 1px solid {c['card_border']};"
            f" border-radius: 6px; }}"
            f"#tileBox:hover {{ background: {c['card_hover']}; border-color: {self._color}66; }}"
            f"QLabel {{ color: {c['text']}; font-size: 12px; }}"
        )

    def set_text(self, text: str):
        self.label.setText(text)

    def set_icon(self, icon: FluentIcon):
        self._icon = icon
        self._paint_icon()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class _RoundButton(QWidget):
    """底部圆形图标按钮。"""

    clicked = Signal()

    def __init__(self, icon: FluentIcon, tip: str = "", parent=None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(32, 32)
        self.setToolTip(tip)
        self.icon = IconWidget(self)
        self.icon.setIcon(icon)
        self.icon.setFixedSize(16, 16)
        self.icon.move(8, 8)
        self.icon.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._apply_style()

    def _apply_style(self):
        c = _colors()
        self.setStyleSheet(
            f"QWidget {{ background: transparent; border-radius: 16px; }}"
            f"QWidget:hover {{ background: {c['card_hover']}; }}"
        )

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class ControlCenter(QDialog):
    """托盘快捷面板。"""

    drawRequested = Signal()
    configRequested = Signal()
    toggleBallRequested = Signal()
    updateRequested = Signal()
    consoleRequested = Signal()
    configDockRequested = Signal()
    quitRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("快捷面板")
        self.setWindowFlags(
            Qt.Window | Qt.WindowTitleHint | Qt.WindowCloseButtonHint
            | Qt.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(PANEL_WIDTH)
        self._ball_visible = True
        self._console_available = False
        self._session_active = False

        c = _colors()
        self.setStyleSheet(f"QDialog {{ background: {c['bg']}; }}")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 10)
        lay.setSpacing(8)

        # ---- 顶部：logo + 标题 + 右上链接 ----
        header = QHBoxLayout()
        header.setSpacing(9)
        self.logo = QLabel(self)
        self.logo.setFixedSize(32, 32)
        self.title = QLabel("ClassBoard", self)
        header.addWidget(self.logo)
        header.addWidget(self.title)
        header.addStretch(1)
        self.link = QLabel("更新摘要", self)
        self.link.setVisible(SHOW_CONSOLE)
        self.link.setCursor(Qt.PointingHandCursor)
        self.link.mouseReleaseEvent = lambda e: self._on_update()
        header.addWidget(self.link, 0, Qt.AlignVCenter)
        lay.addLayout(header)

        # ---- 快捷方式标题行 ----
        sec = QHBoxLayout()
        sec.setSpacing(6)
        self.section = QLabel("快捷方式", self)
        sec.addWidget(self.section)
        sec.addStretch(1)
        self.btn_edit = _RoundButton(FluentIcon.EDIT, "名单与参数", self)
        self.btn_edit.clicked.connect(self._on_config)
        self.btn_more = _RoundButton(FluentIcon.RIGHT_ARROW, "打开控制台", self)
        self.btn_more.clicked.connect(self._on_console)
        sec.addWidget(self.btn_edit)
        sec.addWidget(self.btn_more)
        lay.addLayout(sec)

        # ---- 方格：固定宽度，左对齐 ----
        grid_host = QWidget(self)
        self.grid = QGridLayout(grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(6)
        self.grid.setVerticalSpacing(6)
        self.grid.setAlignment(Qt.AlignLeft | Qt.AlignTop)

        self.tile_draw = ShortcutTile(FluentIcon.PLAY_SOLID, "开始点名", "#2f7ae5", grid_host)
        self.tile_config = ShortcutTile(FluentIcon.SETTING, "名单与参数", "#7b5cd6", grid_host)
        self.tile_ball = ShortcutTile(FluentIcon.HIDE, "隐藏悬浮窗", "#2b9bb5", grid_host)
        self.tile_update = ShortcutTile(FluentIcon.SYNC, "检查更新", "#2fa84f", grid_host)
        self.tile_console = ShortcutTile(FluentIcon.GLOBE, "打开控制台", "#e8873a", grid_host)
        self.tile_dock = ShortcutTile(FluentIcon.LAYOUT, "底部栏", "#2f7ae5", grid_host)
        self.tile_quit = ShortcutTile(FluentIcon.POWER_BUTTON, "退出", "#d9534f", grid_host)
        for i, tile in enumerate((self.tile_draw, self.tile_config, self.tile_ball,
                                  self.tile_update, self.tile_dock, self.tile_quit,
                                  self.tile_console)):
            self.grid.addWidget(tile, i // 3, i % 3)
        lay.addSpacing(2)
        lay.addWidget(grid_host)

        self.tile_draw.clicked.connect(self._on_draw)
        self.tile_config.clicked.connect(self._on_config)
        self.tile_ball.clicked.connect(self._on_ball)
        self.tile_update.clicked.connect(self._on_update)
        self.tile_dock.clicked.connect(self._on_dock_config)
        self.tile_console.clicked.connect(self._on_console)
        self.tile_quit.clicked.connect(self._on_quit)
        self.tile_console.setVisible(SHOW_CONSOLE)

        # ---- 当前班级 ----
        lay.addSpacing(6)
        self.section_class = QLabel("当前班级", self)
        lay.addWidget(self.section_class)

        self.class_card = QFrame(self)
        self.class_card.setObjectName("classCard")
        self.class_card.setFixedSize(200, 72)
        cc = QHBoxLayout(self.class_card)
        cc.setContentsMargins(12, 0, 12, 0)
        cc.setSpacing(8)
        self.accent = QFrame(self.class_card)
        self.accent.setObjectName("accent")
        self.accent.setFixedSize(3, 31)
        text_box = QVBoxLayout()
        text_box.setContentsMargins(0, 0, 0, 0)
        text_box.setSpacing(2)
        self.class_name = QLabel("—", self.class_card)
        self.subtitle = QLabel("—", self.class_card)
        self.badge = QLabel("—", self.class_card)
        self.badge.setVisible(False)
        text_box.addWidget(self.class_name)
        text_box.addWidget(self.subtitle)
        cc.addWidget(self.accent, 0, Qt.AlignVCenter)
        cc.addLayout(text_box, 1)
        lay.addWidget(self.class_card, 0, Qt.AlignLeft)

        lay.addStretch(1)

        # ---- 底部分隔线 + 圆钮 ----
        self.divider = QFrame(self)
        self.divider.setFixedHeight(1)
        lay.addWidget(self.divider)

        bottom = QHBoxLayout()
        bottom.setSpacing(2)
        self.btn_console = _RoundButton(FluentIcon.GLOBE, "打开控制台", self)
        self.btn_console.clicked.connect(self._on_console)
        self.btn_console.setVisible(SHOW_CONSOLE)
        bottom.addWidget(self.btn_console)
        bottom.addStretch(1)
        self.btn_update = _RoundButton(FluentIcon.SYNC, "检查更新", self)
        self.btn_update.clicked.connect(self._on_update)
        self.btn_update.setVisible(SHOW_UPDATE)
        self.btn_quit = _RoundButton(FluentIcon.POWER_BUTTON, "退出 ClassBoard", self)
        self.btn_quit.clicked.connect(self._on_quit)
        bottom.addWidget(self.btn_update)
        bottom.addWidget(self.btn_quit)
        lay.addLayout(bottom)

        self._retint()
        self._paint_logo()

    # ------------------------------------------------------------------ 外观
    def _paint_logo(self):
        from .tray import make_icon

        self.logo.setPixmap(make_icon(64).pixmap(32, 32))

    def _retint(self):
        c = _colors()
        self.setStyleSheet(f"QDialog {{ background: {c['bg']}; }}")
        self.title.setStyleSheet(
            f"color: {c['text']}; font-size: 20px; font-weight: 700;")
        self.link.setStyleSheet(f"color: {BRAND}; font-size: 13px;")
        for sec in (self.section, self.section_class):
            sec.setStyleSheet(
                f"color: {c['text']}; font-size: 13px; font-weight: 600;")
        self.class_card.setStyleSheet(
            f"#classCard {{ background: {c['card']}; border: 1px solid {c['card_border']};"
            f" border-radius: 6px; }}"
            f"#accent {{ background: {BRAND}; border-radius: 5px; }}"
        )
        self.class_name.setStyleSheet(
            f"color: {c['text']}; font-size: 14px; font-weight: 700;")
        self.subtitle.setStyleSheet(f"color: {c['muted']}; font-size: 12px;")
        self.badge.setStyleSheet(f"color: {c['muted']}; font-size: 11px;")
        self.divider.setStyleSheet(f"background: {c['divider']};")
        for tile in (self.tile_draw, self.tile_config, self.tile_ball,
                     self.tile_update, self.tile_dock, self.tile_console, self.tile_quit):
            tile._apply_style()
        for btn in (self.btn_console, self.btn_update, self.btn_quit,
                    self.btn_more, self.btn_edit):
            btn._apply_style()

    # ------------------------------------------------------------------ 状态
    def set_state(self, info: dict):
        """info 键：class_name, count, cloud_on, cloud_draw, ball_visible,
        session_active, update_text, console_url, version。"""
        self._ball_visible = bool(info.get("ball_visible", True))
        self._console_available = bool(info.get("console_url"))
        self._session_active = bool(info.get("session_active"))

        name = info.get("class_name") or "未载入名单"
        count = info.get("count") or 0
        cloud_on = bool(info.get("cloud_on"))
        cloud_draw = bool(info.get("cloud_draw"))
        self.class_name.setText(name)
        self.subtitle.setText(f"{count} 人")
        self.badge.setVisible(False)

        self.tile_draw.set_text("继续点名" if self._session_active else "开始点名")
        self.tile_ball.set_text("隐藏悬浮窗" if self._ball_visible else "显示悬浮窗")
        self.tile_ball.set_icon(FluentIcon.HIDE if self._ball_visible else FluentIcon.VIEW)
        self.tile_update.set_text(info.get("update_text") or "检查更新")
        show_cloud = SHOW_CONSOLE and self._console_available
        self.link.setVisible(show_cloud)
        self.btn_console.setVisible(show_cloud)
        self.btn_more.setVisible(show_cloud)
        self.tile_console.setVisible(SHOW_CONSOLE)

    # ------------------------------------------------------------------ 动作
    def _close_and(self, signal):
        self.hide()
        signal.emit()

    def _on_draw(self):
        self._close_and(self.drawRequested)

    def _on_config(self):
        self._close_and(self.configRequested)

    def _on_ball(self):
        self.hide()
        self.toggleBallRequested.emit()

    def _on_update(self):
        self.hide()
        self.updateRequested.emit()

    def _on_dock_config(self):
        self._close_and(self.configDockRequested)

    def _on_console(self):
        self.hide()
        self.consoleRequested.emit()

    def _on_quit(self):
        self.hide()
        self.quitRequested.emit()

    # ------------------------------------------------------------------ 位置
    def show_at(self, global_pos: QPoint | None = None):
        """在托盘图标附近弹出，贴边时自动翻到另一侧。"""
        self.adjustSize()
        size = self.sizeHint()
        self.resize(PANEL_WIDTH, size.height())

        pos = global_pos or QCursor.pos()
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        area: QRect = screen.availableGeometry()

        x = pos.x() - size.width() // 2
        y = pos.y() - size.height() - 12
        if y < area.top():                       # 上方放不下，翻到下方
            y = pos.y() + 12
        x = min(max(x, area.left() + 4), area.right() - size.width() - 4)
        y = min(max(y, area.top() + 4), area.bottom() - size.height() - 4)

        self.move(QPoint(x, y))
        self.show()
        self.raise_()
        self.activateWindow()

    # 失焦就收起（点别处等于关掉），和快捷面板的手感一致
    def changeEvent(self, event):
        if event.type() == QEvent.ActivationChange and not self.isActiveWindow():
            if self.isVisible() and not self.rect().contains(self.mapFromGlobal(QCursor.pos())):
                # 延迟到事件循环下一拍再 hide，别在事件处理里直接隐藏窗口
                QTimer.singleShot(0, self._hide_if_inactive)
        super().changeEvent(event)

    def _hide_if_inactive(self):
        try:
            if self.isVisible() and not self.isActiveWindow():
                self.hide()
        except RuntimeError:
            pass

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)
