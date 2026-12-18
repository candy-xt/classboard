"""系统托盘：单击切换悬浮窗，右键（或点击）弹出控制中心面板。"""
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, Qt, Signal
from PySide6.QtGui import QCursor, QIcon, QPixmap
from PySide6.QtWidgets import QSystemTrayIcon

_ICON_PNG = Path(__file__).resolve().parent.parent / "icon.png"


def make_icon(size: int = 64) -> QIcon:
    """应用图标：仓库根目录的 icon.png。"""
    pm = QPixmap(str(_ICON_PNG))
    if pm.isNull():
        return QIcon()
    return QIcon(pm.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation))


_make_icon = make_icon       # 旧名字，别的地方可能还在用


class TrayIcon(QObject):
    toggleRequested = Signal()
    quitRequested = Signal()
    updateRequested = Signal()
    panelRequested = Signal(QPoint)     # 控制中心：位置由托盘点击处决定

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tray = QSystemTrayIcon(make_icon(), parent)
        self.tray.setToolTip("ClassBoard · 随机点名")
        self.tray.setContextMenu(None)      # 菜单自己摆位置，避免超出屏幕
        self.tray.activated.connect(self._on_activated)
        self._ball_visible = True
        self._update_text = "检查更新"

    def _on_activated(self, reason):
        # 和 ClassWidgets 2 一样：点托盘图标就弹控制中心，显隐悬浮窗交给面板里的格子
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.Context,
                      QSystemTrayIcon.DoubleClick):
            self.popup_menu()

    def popup_menu(self):
        self.panelRequested.emit(QCursor.pos())

    # ---- 状态记录（面板弹出时统一读取）----
    def set_ball_visible(self, visible: bool):
        self._ball_visible = bool(visible)

    def ball_visible(self) -> bool:
        return self._ball_visible

    def set_update_state(self, text: str, enabled: bool = True):
        self._update_text = text

    def update_text(self) -> str:
        return self._update_text

    def notify(self, title: str, message: str):
        """气泡提示，不打断当前操作。"""
        self.tray.showMessage(title, message, make_icon(64), 4000)

    def show(self):
        self.tray.show()

    def hide(self):
        self.tray.hide()
