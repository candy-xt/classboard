"""ClassBoard 客户端入口。

流程：读本地名单 → 后台与云端同步（名单+权重）→ 右下角悬浮球
→ 点球开配置卡 → 开始时再拉一次云端名单 → 抽取界面 → 每抽中一人后台上报。
"""
import os
import sys
import threading
import webbrowser
from datetime import datetime
from pathlib import Path

# Linux + Wayland 下，原生 Wayland 客户端既不能自己移动窗口，也没有置顶协议，
# 会导致悬浮球拖不动、压不住别的窗口。这种情况下自动退到 XWayland(xcb)。
# Windows 不受影响；想强制用原生 Wayland 可设 CLASSBOARD_PLATFORM=wayland。
_forced = os.environ.get("CLASSBOARD_PLATFORM")
if _forced:
    os.environ["QT_QPA_PLATFORM"] = _forced
elif sys.platform.startswith("linux") and not os.environ.get("QT_QPA_PLATFORM"):
    if os.environ.get("WAYLAND_DISPLAY") or "wayland" in os.environ.get("XDG_SESSION_TYPE", ""):
        os.environ["QT_QPA_PLATFORM"] = "xcb"

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox

from core import cloud, net, update
from core.config import (
    cloud_enabled,
    load_config,
    load_ui_setting,
    load_window_position,
    save_ui_setting,
    save_window_position,
)
from core.roster import load_roster
from core.session import Session
from ui.config_card import MODE_NO_REPEAT, MODE_REPEAT, ConfigCard
from ui.control_center import ControlCenter
from ui.dock import DockWindow
from ui.dock_config import DockConfigDialog
from ui.draw_window import DrawWindow
from ui.floating import FloatingButton
from ui.theme import apply_theme
from ui.tray import TrayIcon


def _setup_logging():
    """日志落到 ~/.classboard/classboard.log：pythonw 下没有控制台，闪退只能靠它看。"""
    try:
        from core.config import config_dir
        path = config_dir() / "classboard.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if path.exists() and path.stat().st_size > 400_000:
                path.write_bytes(path.read_bytes()[-150_000:])
        except OSError:
            pass
        f = open(path, "a", encoding="utf-8", buffering=1)
        sys.stdout = f
        sys.stderr = f
        import faulthandler
        faulthandler.enable(file=f, all_threads=True)
        import traceback

        def _hook(t, v, tb):
            f.write("\n=== 未捕获异常 ===\n")
            traceback.print_exception(t, v, tb, file=f)
            f.flush()

        sys.excepthook = _hook
        try:
            from PySide6.QtCore import qInstallMessageHandler

            def _qt(mode, ctx, msg):
                f.write(f"[qt] {msg}\n")

            qInstallMessageHandler(_qt)
        except Exception:
            pass
        f.write(f"\n===== ClassBoard 启动 {datetime.now():%Y-%m-%d %H:%M:%S} =====\n")
        return f
    except Exception:
        return None


def _setup_dpi_awareness():
    """Windows 显式声明 DPI 感知：不声明的话系统会把窗口位图拉伸，坐标和图标会对不上。"""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)     # PER_MONITOR_AWARE
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _hide_console_on_windows():
    """Windows 下以 python.exe 启动时会带一个黑框控制台，直接藏掉。"""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)     # SW_HIDE
    except Exception:
        pass


def app_dir() -> Path:
    """名单文件所在目录：打包后是 exe 同目录，开发时是项目目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


class Signals(QObject):
    synced = Signal(list, str, bool)   # 名单(含权重), 来源, 是否允许云端代抽
    reported = Signal(bool)
    updateReady = Signal(str, str)     # 解压后的目录(空=失败), 版本号


class SyncTask(QRunnable):
    """后台拉取云端名单与权重。"""

    def __init__(self, cfg, class_name, students, signals):
        super().__init__()
        self.cfg, self.class_name, self.students = cfg, class_name, students
        self.signals = signals

    def run(self):
        students, source, cloud_draw = cloud.sync_startup(
            self.cfg, self.class_name, self.students)
        self.signals.synced.emit(students, source, cloud_draw)


class PullTask(QRunnable):
    """点击"开始"时再拉一次云端名单。"""

    def __init__(self, cfg, class_name, students, signals):
        super().__init__()
        self.cfg, self.class_name, self.students = cfg, class_name, students
        self.signals = signals

    def run(self):
        students, source, cloud_draw = cloud.resolve_students(
            self.cfg, self.class_name, self.students)
        self.signals.synced.emit(students, source, cloud_draw)


class UpdateTask(QRunnable):
    """后台检查并下载更新包，全程不打扰前台。"""

    def __init__(self, cfg, signals):
        super().__init__()
        self.cfg, self.signals = cfg, signals

    def run(self):
        info = update.check(self.cfg)
        if not info or not info.get("available"):
            self.signals.updateReady.emit("", "")
            return
        work = update.workdir()
        zip_path = work / "ClassBoard.zip"
        if update.download(self.cfg, zip_path) is None:
            self.signals.updateReady.emit("", "")
            return
        try:
            src = update.prepare(zip_path, work)
        except Exception:
            self.signals.updateReady.emit("", "")
            return
        self.signals.updateReady.emit(str(src), str(info.get("version") or ""))


class ReportTask(QRunnable):
    """每抽中一人上报一次（失败不打断点名）。"""

    def __init__(self, cfg, class_name, student, mode, session_id=None):
        super().__init__()
        self.cfg, self.class_name, self.student = cfg, class_name, student
        self.mode, self.session_id = mode, session_id

    def run(self):
        net.report_result(
            self.cfg, self.class_name, self.student, self.mode,
            drawn_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            session_id=self.session_id,
        )


class App(QObject):
    def __init__(self):
        super().__init__()
        self.qapp = QApplication.instance() or QApplication(sys.argv)
        apply_theme()
        try:
            from ui.tray import make_icon
            self.qapp.setWindowIcon(make_icon(64))
        except Exception:
            pass

        # 优先用同目录的真实名单；没有则退回示例名单（方便新克隆直接跑起来）
        roster_path = app_dir() / "students.json"
        if not roster_path.exists():
            roster_path = app_dir() / "students.example.json"
        self.class_name, self.students = load_roster(roster_path)
        self.cfg = load_config()
        self.cloud_on = cloud_enabled(self.cfg, self.class_name)
        self.source = "local"

        self.session: Session = None
        self.draw_window: DrawWindow = None
        self.config_card: ConfigCard = None
        self._dead_cards: list = []
        self.session_active = False
        self.batch_left = 0          # 本轮还要连抽几个
        self.base_duration = 3.0     # 用户设定的单次滚动时长
        self.cloud_draw = False      # 服务端是否允许代抽（每次同步刷新）
        self._update_src = ""        # 已下载好的更新包目录
        self.pool = QThreadPool()
        self.signals = Signals()
        self.signals.synced.connect(self._on_synced)
        self.signals.updateReady.connect(self._on_update_ready)

        self.ball = FloatingButton()
        self.ball.clicked.connect(self._on_ball_clicked)
        self.ball.quitRequested.connect(self.quit)
        self.ball.moved.connect(self._save_ball_position)
        self.ball.show()
        self.ball.move_to_bottom_right()
        if _INSTANCE_SERVER is not None:
            _INSTANCE_SERVER.newConnection.connect(self._on_second_instance)
        # 恢复上次拖到的位置
        saved = load_window_position("ball")
        if saved and not self.ball.restore_position(*saved):
            self.ball.move_to_bottom_right()

        self.tray = TrayIcon()
        self.tray.updateRequested.connect(self._on_update)
        self.tray.toggleRequested.connect(self._toggle_ball)
        self.tray.quitRequested.connect(self.quit)
        self.tray.panelRequested.connect(self._show_center)
        self.tray.show()

        self.center = ControlCenter()
        self.center.drawRequested.connect(self._on_ball_clicked)
        self.center.configRequested.connect(lambda: self._open_config(edit=False))
        self.center.toggleBallRequested.connect(self._toggle_ball)
        self.center.updateRequested.connect(self._on_update)
        self.center.consoleRequested.connect(self._open_console)
        self.center.configDockRequested.connect(self._open_dock_config)
        self.center.quitRequested.connect(self.quit)
        self.tray.set_ball_visible(True)

        self.dock = DockWindow()
        self.dock.show()

        if self.cloud_on:
            self.pool.start(SyncTask(self.cfg, self.class_name, self.students, self.signals))
        else:
            print(f"[ClassBoard] 就绪（{len(self.students)} 人）")

    # ------------------------------------------------------------------
    def _on_synced(self, students, source, cloud_draw=False):
        self.students = students
        self.source = source
        self.cloud_draw = bool(cloud_draw)
        print(f"[ClassBoard] 名单已载入（{len(students)} 人）")

    def _save_ball_position(self, x, y):
        save_window_position("ball", x, y)

    def _on_ball_clicked(self):
        if self.session_active and self.draw_window is not None:
            # 会话还在：恢复抽取界面（原地淡入，不重新居中）
            self.draw_window.show_animated(center=False)
            self.draw_window.raise_()
            self.draw_window.activateWindow()
            return
        self._open_config(edit=False)

    def _dispose_card(self, card):
        """安全销毁：close + deleteLater，并保留 Python 引用到 C++ 对象真正销毁。"""
        if card is None:
            return
        try:
            card.close()
            card.deleteLater()
        except Exception:
            pass
        self._dead_cards.append(card)
        card.destroyed.connect(
            lambda *_: self._dead_cards.remove(card)
            if card in self._dead_cards else None)

    def _open_config(self, edit: bool):
        if self.config_card is not None:
            card, self.config_card = self.config_card, None
            self._dispose_card(card)

        if edit and self.session is not None:
            mode = self.session.mode
            duration = self.base_duration
            excluded = set(self.session.excluded)
            drawn_nos = {s.student_no for s in self.session.drawn}
        else:
            mode = MODE_NO_REPEAT
            duration = self._saved_duration()
            excluded = set()
            drawn_nos = set()

        card = ConfigCard(
            self.class_name, self.students, mode=mode, duration=duration,
            excluded=excluded, drawn_nos=drawn_nos, edit=edit,
        )
        card.started.connect(lambda m, d, ex: self._on_config_confirmed(m, d, ex, edit))
        card.cancelled.connect(self._close_config)
        self.config_card = card
        card.show_animated()

    def _close_config(self):
        card, self.config_card = self.config_card, None
        self._dispose_card(card)

    def _saved_duration(self) -> float:
        """读取上次用过的滚动时长，没有则用默认 3.0 秒。"""
        try:
            value = float(load_ui_setting("duration", 3.0))
        except (TypeError, ValueError):
            value = 3.0
        return min(10.0, max(1.0, value))

    def _on_config_confirmed(self, mode, duration, excluded, edit):
        self._close_config()
        save_ui_setting("duration", round(float(duration), 1))   # 记住这次的选择
        if edit and self.session is not None:
            # 编辑已有会话：保留已抽取记录
            self.session.set_mode(mode)
            self.session.set_duration(duration)
            self.session.set_excluded(excluded)
            self.base_duration = duration
            self.batch_left = 0
            self._refresh_draw_window()
            return
        # 新会话：先从云端拉一次名单
        if self.cloud_on:
            self.pool.start(PullTask(self.cfg, self.class_name, self.students, self.signals))
        self._start_session(mode, duration, excluded)

    def _start_session(self, mode, duration, excluded):
        self.base_duration = duration      # 用户设定的单次时长
        self.batch_left = 0
        self.session = Session(self.class_name, self.students, mode=mode,
                               duration=duration, excluded=excluded)
        if self.draw_window is None:
            self.draw_window = DrawWindow(self.class_name)
            self.draw_window.rollRequested.connect(self._on_roll)
            self.draw_window.drawn.connect(self._on_drawn)
            self.draw_window.finished.connect(self._on_finish)
            self.draw_window.leaveRequested.connect(self._on_leave)
            self.draw_window.editRequested.connect(lambda: self._open_config(edit=True))
        self._refresh_draw_window()
        if self.draw_window.isVisible():
            # 修改配置后确认：窗口本来就在，别重播弹出动画
            self.draw_window.raise_()
        else:
            self.draw_window.show_animated()
        self.draw_window.end_chain()      # 新会话恢复按钮（上一轮可能停在"已抽完"）
        self.session_active = True
        self.ball.set_text("继续点名")

    def _refresh_draw_window(self):
        if self.draw_window is None or self.session is None:
            return
        self.draw_window.set_info(self.session.mode, self.session.duration)
        self.draw_window.set_pool(self.session.remaining)
    # ------------------------------------------------------------------
    def _on_roll(self):
        if self.session is None or self.draw_window is None:
            return
        if not self.session.remaining:
            self._end_batch()
            return
        if self.batch_left <= 0:
            # 新一轮点击：从界面读"抽几人"，并把总时长摊到每个人身上
            want = self.draw_window.requested_count()
            self.batch_left = max(1, min(want, len(self.session.remaining)))
            per = (self.base_duration if self.batch_left <= 1
                   else max(1.2, self.base_duration / self.batch_left))
            self.session.set_duration(per)
            self.draw_window.set_info(self.session.mode, per)
        # 点击瞬间结果已定；上一轮高亮的人此时才从名单里消失
        winner = None
        if self.cloud_draw and self.cloud_on and self.cfg is not None:
            # 云端代抽：服务端返回谁就抽谁，失败自动回退本地
            winner = net.cloud_draw(
                self.cfg, self.class_name, self.session.mode,
                self.session.remaining,
                [s.student_no for s in self.session.drawn],
            )
            if winner is not None:
                self.session.accept(winner)
        if winner is None:
            winner = self.session.draw()
        if winner is None:
            self._end_batch()
            return
        self.draw_window.begin_chain()
        self.draw_window.start_roll(winner, self.session.remaining, self.session.duration)

    def _on_drawn(self, student):
        """卷轴停稳：上报结果。名单保持不动，高亮留在中奖者身上。"""
        if self.cloud_on and self.cfg is not None:
            self.pool.start(ReportTask(
                self.cfg, self.class_name, student, self.session.mode,
                session_id=self.session.session_id))
        self.batch_left -= 1
        if self.batch_left > 0 and self.session.remaining:
            QTimer.singleShot(350, self._on_roll)   # 连抽：稍作停顿接着抽下一个
        else:
            self._end_batch()

    def _end_batch(self):
        self.batch_left = 0
        if self.draw_window is not None:
            self.draw_window.end_chain()
            # 不重复模式把全班抽完了：提示重置，并且不让再点开始
            if self.session is not None and not self.session.remaining:
                self.draw_window.show_exhausted()

    def _on_finish(self):
        """重置并关闭：清空本轮结果，回到初始状态。"""
        self.batch_left = 0
        if self.session is not None:
            self.session.reset()
        if self.draw_window is not None:
            self.draw_window.end_chain()
            self.draw_window.clear_drawn()
            self.draw_window.hide()
        self.session_active = False
        self.ball.set_text("随机点名")

    def _on_leave(self):
        """暂离：保留已抽取和配置，悬浮球变为"继续点名"。"""
        if self.draw_window is not None:
            self.draw_window.hide()
        self.ball.set_text("继续点名")

    # ------------------------------------------------------------------ 更新
    def _on_update(self):
        if self._update_src:
            # 已经下好了，这次点的是"重启完成更新"
            if update.apply_and_restart(self._update_src, update.workdir()):
                self.quit()
            else:
                self.tray.set_update_state("重启完成更新", True)
                self.tray.notify("更新未完成", "无法替换程序文件，请手动解压覆盖。")
            return

        if not (self.cloud_on and self.cfg is not None):
            self.tray.notify("无法检查更新", "当前未连接更新服务。")
            return

        self.tray.set_update_state("检查中…", False)
        self.pool.start(UpdateTask(self.cfg, self.signals))

    def _on_update_ready(self, src, version):
        if not src:
            self.tray.set_update_state("已是最新", False)
            QTimer.singleShot(2500, lambda: self.tray.set_update_state("检查更新", True))
            return
        self._update_src = src
        self.tray.set_update_state("重启完成更新", True)
        self.tray.notify("更新已就绪", f"新版本 {version}，右键托盘选择「重启完成更新」。")

    def _on_second_instance(self):
        """又有人双击了 exe：把悬浮球显示出来，别让人以为没反应。"""
        conn = _INSTANCE_SERVER.nextPendingConnection() if _INSTANCE_SERVER else None
        if conn is not None:
            conn.disconnectFromServer()
            conn.deleteLater()
        self.ball.show()
        self.ball.raise_()
        self.tray.set_ball_visible(True)

    def _toggle_ball(self):
        """托盘菜单 / 单击托盘图标：显示或隐藏悬浮窗。"""
        if self.ball.isVisible():
            self.ball.hide()
            self.tray.set_ball_visible(False)
        else:
            self.ball.show()
            self.ball.raise_()
            self.tray.set_ball_visible(True)

    # -------------------------------------------------------------- 底部 dock
    def _open_dock_config(self):
        dlg = DockConfigDialog(self.dock)
        if dlg.exec():
            self.dock.reload()
            self.dock.show()

    # -------------------------------------------------------------- 控制中心
    def _center_state(self) -> dict:
        server = getattr(self.cfg, "server", "") if self.cfg is not None else ""
        return {
            "class_name": self.class_name,
            "count": len(self.students or []),
            "cloud_on": bool(self.cloud_on),
            "cloud_draw": bool(self.cloud_draw),
            "ball_visible": self.ball.isVisible(),
            "session_active": self.session_active,
            "update_text": self.tray.update_text(),
            "console_url": server if self.cloud_on else "",
        }

    def _show_center(self, pos=None):
        from PySide6.QtCore import QPoint

        self.center.set_state(self._center_state())
        self.center.show_at(pos if pos is not None else None)

    def _open_console(self):
        server = getattr(self.cfg, "server", "") if self.cfg is not None else ""
        if not server:
            self.tray.notify("没有控制台", "当前是本地模式，没有连服务端。")
            return
        webbrowser.open(server.rstrip("/") + "/")

    def quit(self):
        self.tray.hide()
        self.pool.waitForDone(3000)
        self.qapp.quit()


_INSTANCE_KEY = "ClassBoard-SingleInstance"
_INSTANCE_SERVER = None


def acquire_single_instance() -> bool:
    """保证只有一个实例。

    已有实例在跑时，通知它把悬浮球显示出来，本进程返回 False。
    """
    global _INSTANCE_SERVER
    probe = QLocalSocket()
    probe.connectToServer(_INSTANCE_KEY)
    if probe.waitForConnected(300):
        probe.write(b"show")
        probe.waitForBytesWritten(300)
        probe.disconnectFromServer()
        return False

    QLocalServer.removeServer(_INSTANCE_KEY)   # 上次异常退出可能留下名字
    _INSTANCE_SERVER = QLocalServer()
    _INSTANCE_SERVER.listen(_INSTANCE_KEY)
    return True


def main():
    _setup_dpi_awareness()
    _hide_console_on_windows()
    _setup_logging()
    try:
        from PySide6.QtCore import Qt as _Qt
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            _Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    except Exception:
        pass
    qapp = QApplication.instance() or QApplication(sys.argv)
    if not acquire_single_instance():
        QMessageBox.information(
            None, "ClassBoard",
            "ClassBoard 已经在运行了。\n\n右下角托盘里可以找到它。")
        return
    app = App()
    sys.exit(app.qapp.exec())


if __name__ == "__main__":
    main()
