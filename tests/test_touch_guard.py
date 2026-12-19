"""触摸滑动不算点击：TouchClickGuard 与 StudentChip 的判定。"""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QListWidget  # noqa: E402

from ui.config_card import StudentChip  # noqa: E402
from ui.theme import apply_theme  # noqa: E402
from ui.touch_guard import TouchClickGuard  # noqa: E402


def _ev(kind, widget, x, y):
    pos = QPointF(x, y)
    return QMouseEvent(kind, pos, widget.mapToGlobal(pos),
                       Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)


class TestTouchGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_theme()

    def test_swipe_swallows_release(self):
        w = QListWidget()
        w.addItem("a")
        w.addItem("b")
        g = TouchClickGuard(w.viewport())
        vp = w.viewport()
        self.assertFalse(g.eventFilter(vp, _ev(QEvent.MouseButtonPress, vp, 10, 10)))
        self.assertFalse(g.eventFilter(vp, _ev(QEvent.MouseMove, vp, 10, 40)))
        self.assertTrue(g.eventFilter(vp, _ev(QEvent.MouseButtonRelease, vp, 10, 40)))
        self.assertFalse(g.is_tap())

    def test_tap_passes_through(self):
        w = QListWidget()
        w.addItem("a")
        g = TouchClickGuard(w.viewport())
        vp = w.viewport()
        g.eventFilter(vp, _ev(QEvent.MouseButtonPress, vp, 10, 10))
        g.eventFilter(vp, _ev(QEvent.MouseMove, vp, 11, 11))
        self.assertFalse(g.eventFilter(vp, _ev(QEvent.MouseButtonRelease, vp, 11, 11)))
        self.assertTrue(g.is_tap())

    def test_chip_swipe_does_not_toggle(self):
        chip = StudentChip("01", "张三", checked=True)
        fired = []
        chip.toggled.connect(lambda *a: fired.append(a))
        chip.mousePressEvent(_ev(QEvent.MouseButtonPress, chip, 5, 5))
        chip.mouseReleaseEvent(_ev(QEvent.MouseButtonRelease, chip, 5, 60))
        self.assertEqual(fired, [])
        self.assertTrue(chip.is_checked())

    def test_chip_tap_toggles(self):
        chip = StudentChip("01", "张三", checked=True)
        fired = []
        chip.toggled.connect(lambda *a: fired.append(a))
        chip.mousePressEvent(_ev(QEvent.MouseButtonPress, chip, 5, 5))
        chip.mouseReleaseEvent(_ev(QEvent.MouseButtonRelease, chip, 6, 6))
        self.assertEqual(len(fired), 1)
        self.assertFalse(chip.is_checked())


if __name__ == "__main__":
    unittest.main()
