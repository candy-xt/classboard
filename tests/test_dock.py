"""底部 dock 的离屏测试：配置读写、按钮渲染、U 盘条目、预览。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication  # noqa: E402

from core import dock_store  # noqa: E402
from ui.dock import DockButton, DockWindow  # noqa: E402
from ui.dock_config import DockConfigDialog  # noqa: E402
from ui.theme import apply_theme  # noqa: E402


class TestDock(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_theme()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old_home = os.environ.get("CLASSBOARD_HOME")
        os.environ["CLASSBOARD_HOME"] = self.tmp.name
        self._old_drives = dock_store.list_removable_drives
        dock_store.list_removable_drives = lambda: []

    def tearDown(self):
        dock_store.list_removable_drives = self._old_drives
        if self._old_home is None:
            os.environ.pop("CLASSBOARD_HOME", None)
        else:
            os.environ["CLASSBOARD_HOME"] = self._old_home
        self.tmp.cleanup()

    def test_config_roundtrip(self):
        cfg = {"buttons": [
            {"name": "下载", "icon": "DOWNLOAD", "action": "open",
             "target": "/home/fox/Downloads", "preview": True},
        ]}
        dock_store.save_dock_cfg(cfg)
        loaded = dock_store.load_dock_cfg()
        self.assertEqual(loaded["buttons"][0]["name"], "下载")
        self.assertEqual(loaded["buttons"][0]["icon"], "DOWNLOAD")
        self.assertTrue(loaded["buttons"][0]["preview"])

    def test_bad_config_falls_back(self):
        p = dock_store.dock_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("{not json", encoding="utf-8")
        self.assertEqual(dock_store.load_dock_cfg(), {"buttons": []})

    def test_dock_renders_buttons_and_drive(self):
        dock_store.save_dock_cfg({"buttons": [
            {"name": "下载", "icon": "DOWNLOAD", "action": "open",
             "target": "/home/fox/Downloads", "preview": True},
            {"name": "控制台", "icon": "GLOBE", "action": "url",
             "target": "http://example.com", "preview": False},
        ]})
        dock_store.list_removable_drives = lambda: [
            {"path": "/media/USB", "label": "KINGSTON", "total": 100, "free": 50},
        ]
        d = DockWindow()
        self.addCleanup(d.deleteLater)
        labels = [w.text() for w in d.card.findChildren(DockButton)]
        self.assertTrue(any("下载" in t for t in labels), labels)
        self.assertTrue(any("KINGSTON" in t for t in labels), labels)
        self.assertFalse(any("📁" in t for t in labels), labels)
        # dock 上不再有齿轮设置入口（配置挪进快捷面板）
        self.assertNotIn("", labels)

    def test_drive_insert_updates_dock(self):
        d = DockWindow()
        self.addCleanup(d.deleteLater)
        self.assertEqual(len(d._drives), 0)
        dock_store.list_removable_drives = lambda: [
            {"path": "/media/USB", "label": "NEWDISK", "total": 100, "free": 50},
        ]
        d._poll_drives()
        self.assertEqual(len(d._drives), 1)
        self.assertEqual(d._drives[0]["label"], "NEWDISK")

    def test_dir_preview(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, "a.txt").write_text("hello", encoding="utf-8")
            Path(td, "sub").mkdir()
            items = dock_store.list_dir_preview(td)
            self.assertEqual(len(items), 2)
            self.assertTrue(items[0]["is_dir"])          # 文件夹排前面
            self.assertEqual(items[1]["name"], "a.txt")

    def test_config_dialog_add_save(self):
        dlg = DockConfigDialog()
        self.addCleanup(dlg.deleteLater)
        dlg._add()
        self.assertEqual(len(dlg.buttons), 1)
        dlg.ed_name.setText("桌面")
        dlg.ed_target.setText("/home/fox/Desktop")
        dlg._save()
        saved = dock_store.load_dock_cfg()["buttons"]
        self.assertEqual(saved[0]["name"], "桌面")
        self.assertEqual(saved[0]["target"], "/home/fox/Desktop")


if __name__ == "__main__":
    unittest.main()


class TestDockFileList(unittest.TestCase):
    """dock 内嵌文件列表：点开/收起、进入、打开文件。"""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_theme()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "docs").mkdir()
        (root / "docs" / "a.txt").write_text("hi", encoding="utf-8")
        (root / "b.txt").write_text("hello", encoding="utf-8")
        self.root = root
        self._home_tmp = tempfile.TemporaryDirectory()
        self._old_home = os.environ.get("CLASSBOARD_HOME")
        os.environ["CLASSBOARD_HOME"] = self._home_tmp.name
        self._old_drives = dock_store.list_removable_drives
        dock_store.list_removable_drives = lambda: []
        dock_store.save_dock_cfg({"buttons": [
            {"name": "文档", "icon": "FOLDER", "action": "open",
             "target": str(root), "preview": False},
        ]})
        self.dock = DockWindow()
        self.addCleanup(self.dock.deleteLater)

    def tearDown(self):
        dock_store.list_removable_drives = self._old_drives
        if self._old_home is None:
            os.environ.pop("CLASSBOARD_HOME", None)
        else:
            os.environ["CLASSBOARD_HOME"] = self._old_home
        self.tmp.cleanup()
        self._home_tmp.cleanup()

    def _btn(self):
        return self.dock.card.findChildren(DockButton)[0]

    def test_click_opens_panel_and_flips_icon(self):
        btn = self._btn()
        self.assertTrue(self.dock.panel.isHidden())
        btn.click()
        self.assertFalse(self.dock.panel.isHidden())
        self.assertEqual(self.dock._open_btn, btn)
        self.assertEqual(btn._base_icon.name, "FOLDER")
        self.assertEqual(self.dock.file_list.count(), 2)
        self.assertTrue(self.dock.file_list.item(0).text().startswith("docs"))
        # 再点一次收起
        btn.click()
        self.assertTrue(self.dock.panel.isHidden())
        self.assertIsNone(self.dock._open_btn)

    def test_click_folder_enters_and_file_opens(self):
        from unittest import mock

        self._btn().click()
        # 进入 docs
        self.dock._on_item_clicked(self.dock.file_list.item(0))
        self.assertEqual(self.dock._open_path, str(self.root / "docs"))
        self.assertEqual(self.dock.file_list.count(), 1)
        self.assertTrue(self.dock.file_list.item(0).text().startswith("a.txt"))
        # 打开文件
        with mock.patch.object(dock_store, "open_path") as op:
            self.dock._on_item_clicked(self.dock.file_list.item(0))
            op.assert_called_once()
            self.assertTrue(op.call_args[0][0].endswith("a.txt"))

    def test_go_up(self):
        self._btn().click()
        self.dock._on_item_clicked(self.dock.file_list.item(0))
        self.dock._go_up()
        self.assertEqual(self.dock._open_path, str(self.root))

    def test_native_touch_scroller(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QScroller

        self.assertTrue(self.dock.file_list.testAttribute(Qt.WA_AcceptTouchEvents))
        self.assertIsNotNone(QScroller.scroller(self.dock.file_list.viewport()))
