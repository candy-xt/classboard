"""dock 自定义功能的配置窗口。"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core import dock_store


class DockConfigDialog(QDialog):
    """增删改 dock 上的自定义按钮。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("自定义功能")
        self.resize(640, 420)
        self.buttons = [dict(b) for b in dock_store.load_dock_cfg()["buttons"]]
        self._current = -1

        root = QHBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(12)

        # 左：列表 + 增删
        left = QVBoxLayout()
        left.setSpacing(6)
        self.list = QListWidget(self)
        self.list.currentRowChanged.connect(self._on_select)
        left.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.btn_add = QPushButton("添加", self)
        self.btn_del = QPushButton("删除", self)
        self.btn_up = QPushButton("上移", self)
        self.btn_down = QPushButton("下移", self)
        for b in (self.btn_add, self.btn_del, self.btn_up, self.btn_down):
            row.addWidget(b)
        left.addLayout(row)
        root.addLayout(left, 2)

        # 右：表单
        right = QVBoxLayout()
        right.setSpacing(10)
        form = QFormLayout()
        form.setSpacing(10)
        self.ed_name = QLineEdit(self)
        self.ed_name.textChanged.connect(self._on_edit)
        form.addRow("名称", self.ed_name)

        self.cb_icon = QComboBox(self)
        for name in dock_store.ICON_CHOICES:
            self.cb_icon.addItem(name, name)
        self.cb_icon.currentIndexChanged.connect(self._on_edit)
        form.addRow("图标", self.cb_icon)

        self.cb_action = QComboBox(self)
        for key, label in dock_store.ACTION_TYPES:
            self.cb_action.addItem(label, key)
        self.cb_action.currentIndexChanged.connect(self._on_edit)
        form.addRow("动作", self.cb_action)

        target_row = QHBoxLayout()
        self.ed_target = QLineEdit(self)
        self.ed_target.textChanged.connect(self._on_edit)
        self.btn_browse = QPushButton("浏览…", self)
        self.btn_browse.clicked.connect(self._browse)
        target_row.addWidget(self.ed_target, 1)
        target_row.addWidget(self.btn_browse)
        form.addRow("目标", target_row)

        self.ck_preview = QCheckBox("悬停显示文件夹预览", self)
        self.ck_preview.stateChanged.connect(self._on_edit)
        form.addRow("", self.ck_preview)
        right.addLayout(form)
        right.addStretch(1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        self.btn_cancel = QPushButton("取消", self)
        self.btn_ok = QPushButton("保存", self)
        self.btn_ok.setDefault(True)
        foot.addWidget(self.btn_cancel)
        foot.addWidget(self.btn_ok)
        right.addLayout(foot)
        root.addLayout(right, 3)

        self.btn_add.clicked.connect(self._add)
        self.btn_del.clicked.connect(self._del)
        self.btn_up.clicked.connect(lambda: self._move(-1))
        self.btn_down.clicked.connect(lambda: self._move(1))
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_ok.clicked.connect(self._save)

        self._fill_list()
        if self.buttons:
            self.list.setCurrentRow(0)
        else:
            self._set_form_enabled(False)

    # ------------------------------------------------------------------
    def _fill_list(self):
        self.list.blockSignals(True)
        self.list.clear()
        for b in self.buttons:
            self.list.addItem(b["name"] or "（未命名）")
        self.list.blockSignals(False)

    def _set_form_enabled(self, on: bool):
        for w in (self.ed_name, self.cb_icon, self.cb_action, self.ed_target,
                  self.btn_browse, self.ck_preview):
            w.setEnabled(on)

    def _on_select(self, row: int):
        self._current = row
        if row < 0 or row >= len(self.buttons):
            self._set_form_enabled(False)
            return
        self._set_form_enabled(True)
        b = self.buttons[row]
        self._loading = True
        self.ed_name.setText(b.get("name", ""))
        idx = self.cb_icon.findData(b.get("icon", "FOLDER"))
        self.cb_icon.setCurrentIndex(max(0, idx))
        idx = self.cb_action.findData(b.get("action", "open"))
        self.cb_action.setCurrentIndex(max(0, idx))
        self.ed_target.setText(b.get("target", ""))
        self.ck_preview.setChecked(bool(b.get("preview", True)))
        self._loading = False

    def _on_edit(self, *_):
        if getattr(self, "_loading", False):
            return
        if self._current < 0 or self._current >= len(self.buttons):
            return
        b = self.buttons[self._current]
        b["name"] = self.ed_name.text().strip()
        b["icon"] = self.cb_icon.currentData()
        b["action"] = self.cb_action.currentData()
        b["target"] = self.ed_target.text().strip()
        b["preview"] = self.ck_preview.isChecked()
        item = self.list.item(self._current)
        if item is not None:
            item.setText(b["name"] or "（未命名）")

    def _add(self):
        self.buttons.append({
            "name": "新功能", "icon": "FOLDER", "action": "open",
            "target": "", "preview": True,
        })
        self._fill_list()
        self.list.setCurrentRow(len(self.buttons) - 1)

    def _del(self):
        if self._current < 0:
            return
        self.buttons.pop(self._current)
        self._fill_list()
        if self.buttons:
            self.list.setCurrentRow(min(self._current, len(self.buttons) - 1))
        else:
            self._current = -1
            self._set_form_enabled(False)

    def _move(self, delta: int):
        i = self._current
        j = i + delta
        if i < 0 or j < 0 or j >= len(self.buttons):
            return
        self.buttons[i], self.buttons[j] = self.buttons[j], self.buttons[i]
        self._fill_list()
        self.list.setCurrentRow(j)

    def _browse(self):
        action = self.cb_action.currentData()
        if action == "open":
            path = QFileDialog.getExistingDirectory(self, "选择文件夹")
        else:
            path, _ = QFileDialog.getOpenFileName(self, "选择文件")
        if path:
            self.ed_target.setText(path)

    def _save(self):
        clean = []
        for b in self.buttons:
            if not b.get("name", "").strip():
                continue
            clean.append({
                "name": b["name"].strip(),
                "icon": b.get("icon", "FOLDER"),
                "action": b.get("action", "open"),
                "target": b.get("target", "").strip(),
                "preview": bool(b.get("preview", True)),
            })
        dock_store.save_dock_cfg({"buttons": clean})
        self.accept()
