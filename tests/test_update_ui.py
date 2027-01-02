"""启动即提醒；只有勾选已读并关闭，才在下次启动抑制同一版本。"""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch

from hbr.updates import Release
from hbr.ui_kit import theme


class FakeApp:
    def __init__(self, root):
        self.root = root
        self.control = None
        self.busy = False
        self.confirming = False
        self.background_calls = 0

    def background(self, job, success, error=None):
        self.background_calls += 1
        try:
            result = job()
        except Exception as exc:
            if error:
                error(str(exc))
        else:
            success(result)


@skipUnless(sys.platform == "win32", "Windows Tk 更新公告")
class UpdateStartupTests(TestCase):
    def open_with_latest(self, seen=None, temporary=None):
        from hbr.update_ui import UpdateCenter

        if temporary is None:
            temporary = TemporaryDirectory()
            self.addCleanup(temporary.cleanup)
        root = tk.Tk()
        self.addCleanup(root.destroy)
        theme(root)
        root.geometry("800x600+3000+3000")
        root.attributes("-alpha", 0.0)
        root.update()
        frame = tk.Frame(root)
        frame.pack()
        if seen:
            state = Path(temporary.name) / "HisameAssistant" / "notices.json"
            state.parent.mkdir(parents=True)
            state.write_text(
                json.dumps(
                    {
                        "receive_notices": True,
                        "Astrallyn/hbr_Hisame-Assistant": seen,
                        "history:Astrallyn/hbr_Hisame-Assistant": [],
                    }
                ),
                encoding="utf-8",
            )
        release = Release(
            "Astrallyn/hbr_Hisame-Assistant",
            "v1.2.0",
            "绯雨小助手 v1.2.0 · 更新公告",
            "## 更新内容\n\n- 启动后立即显示公告。",
            "2027-01-02",
        )
        app = FakeApp(root)
        self.enterContext(patch("hbr.update_ui.os.getenv", return_value=temporary.name))
        self.enterContext(
            patch("hbr.update_ui.RELEASE_REPO", "Astrallyn/hbr_Hisame-Assistant")
        )
        self.enterContext(patch("hbr.update_ui.APP_VERSION", "1.1.4"))
        self.enterContext(patch("hbr.updates.APP_VERSION", "1.1.4"))
        self.enterContext(patch("hbr.update_ui.latest", return_value=release))
        self.enterContext(patch.object(root, "focus_get", return_value=None))
        center = UpdateCenter(app, frame)
        self.assertEqual(app.background_calls, 0)
        root.update()
        self.assertEqual(app.background_calls, 1)
        root.update()
        return center, root, temporary

    def test_startup_announcement_opens_without_focus_and_starts_unread(self):
        center, _, _ = self.open_with_latest()
        self.assertIsNotNone(center.window)
        self.assertTrue(center.window.winfo_exists())
        self.assertEqual(center.window.winfo_toplevel(), center.window)
        self.assertEqual(center.seen, ())
        self.assertFalse(center.controls.read.get())
        self.assertEqual(str(center.controls.read_box.cget("state")), "normal")
        self.assertIn("已读", center.controls.read_box.cget("text"))

    def test_read_announcement_is_not_shown_again_on_startup(self):
        center, _, _ = self.open_with_latest(seen="v1.2.0")
        self.assertIsNone(center.window)

    def test_new_release_is_shown_after_previous_version_was_read(self):
        center, _, _ = self.open_with_latest(seen="v1.1.4")
        self.assertIsNotNone(center.window)

    def test_checked_read_and_close_persists_for_next_startup(self):
        center, root, temporary = self.open_with_latest()
        center.controls.read.set(True)
        center.controls.dismiss()
        root.update()
        self.assertEqual(center.seen, (1, 2, 0))
        state = json.loads(
            (Path(temporary.name) / "HisameAssistant" / "notices.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(
            state["Astrallyn/hbr_Hisame-Assistant"], "v1.2.0"
        )
        center, _, _ = self.open_with_latest(temporary=temporary)
        self.assertIsNone(center.window)

    def test_unchecked_close_reminds_on_next_startup_and_not_in_same_session(self):
        center, root, temporary = self.open_with_latest()
        self.assertEqual(center.seen, ())
        center.controls.dismiss()
        root.update()
        center.schedule_notice()
        self.assertFalse(center.window.winfo_exists())
        center, _, _ = self.open_with_latest(temporary=temporary)
        self.assertIsNotNone(center.window)

    def test_unchecking_read_on_latest_restores_reminder(self):
        center, root, temporary = self.open_with_latest(seen="v1.2.0")
        self.assertIsNone(center.window)
        center.view()
        root.update()
        self.assertTrue(center.controls.read.get())
        center.controls.read.set(False)
        center.controls.dismiss()
        root.update()
        self.assertLess(center.seen, (1, 2, 0))
        center, _, _ = self.open_with_latest(temporary=temporary)
        self.assertIsNotNone(center.window)


@skipUnless(sys.platform == "win32", "Windows Tk 设置窗口")
class PreferencesTests(TestCase):
    def test_settings_without_release_channel_hides_update_controls(self):
        from hbr.preferences import Preferences

        root = tk.Tk()
        self.addCleanup(root.destroy)
        theme(root)
        root.attributes("-alpha", 0.0)
        top = tk.Frame(root)
        top.pack()
        with patch("hbr.preferences.RELEASE_REPO", ""):
            preferences = Preferences(SimpleNamespace(root=root), top)
            root.update_idletasks()

        def texts(widget):
            for child in widget.winfo_children():
                try:
                    value = child.cget("text")
                except tk.TclError:
                    value = ""
                if value:
                    yield str(value)
                yield from texts(child)

        visible = set(texts(preferences.window))
        self.assertIsNone(preferences.updates)
        for text in ("版本更新", "接收更新公告", "检查更新", "查看公告"):
            self.assertNotIn(text, visible)
        self.assertIn("背景颜色", visible)
        self.assertIn("完成", visible)
