"""触摸滑动时，把落点那一下的点击吞掉。

QScroller 的原生触摸手势会把手势里的按下/抬起合成为鼠标事件，列表的 itemClicked
或卡片自己的 mouseReleaseEvent 会把它当成一次点击。这个 guard 装在可滚动区域的
viewport 上，记录按下位置，移动超过阈值（或滚动器正在滚）就把 release 吞掉。
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QScroller


class TouchClickGuard(QObject):
    """给可滚动区域加一道「滑动不算点击」的判断。"""

    def __init__(self, viewport, parent=None, threshold: int = 8):
        super().__init__(parent)
        self._viewport = viewport
        self._threshold = threshold
        self._press = None
        self._moved = False
        self._scrolling = False
        self._last_tap = True
        viewport.installEventFilter(self)
        self._scroller = QScroller.scroller(viewport)
        self._scroller.stateChanged.connect(self._on_state)

    def _on_state(self, state):
        self._scrolling = state != QScroller.State.Inactive

    def eventFilter(self, obj, event):
        if obj is self._viewport:
            et = event.type()
            if et == QEvent.MouseButtonPress:
                self._press = event.position().toPoint()
                self._moved = False
            elif et == QEvent.MouseMove and self._press is not None:
                if (event.position().toPoint() - self._press).manhattanLength() > self._threshold:
                    self._moved = True
            elif et == QEvent.MouseButtonRelease:
                moved = self._moved or self._scrolling
                self._press = None
                self._moved = False
                self._last_tap = not moved
                if moved:
                    # 吞掉 release，列表就不会触发 itemClicked
                    return True
        return super().eventFilter(obj, event)

    def is_tap(self) -> bool:
        """刚过去的这次释放算不算一次真正的点击。"""
        return self._last_tap
