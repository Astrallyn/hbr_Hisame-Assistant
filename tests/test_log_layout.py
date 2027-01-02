"""矮窗口和梦幻螺旋的高设置区不能把界面运行日志挤到不可见。"""

import tkinter as tk
from tkinter import font as tkfont
import sys
from unittest import TestCase, skipUnless


@skipUnless(sys.platform == "win32", "Windows Tk 布局")
class RunLogLayoutTests(TestCase):
    def test_spiral_combat_scrolls_while_log_keeps_readable_height(self):
        from hbr.app import App
        from hbr.settings import SPIRAL

        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.attributes("-alpha", 0.0)
        root.geometry("1080x745+3000+3000")
        app = App(root)
        root.update()
        app.vars["mode"].set(SPIRAL)
        root.update()

        width, height = root.minsize()
        root.geometry(f"{width}x{height}+3000+3000")
        root.update()

        linespace = tkfont.Font(root=root, font=app.console.cget("font")).metrics(
            "linespace"
        )
        self.assertGreaterEqual(app.console.winfo_height(), 4 * linespace)
        self.assertGreater(
            app.combat.card.winfo_height(), app.combat.viewport.winfo_height()
        )
        self.assertLess(app.combat.viewport.yview()[1], 1.0)

        top = app.combat.viewport.yview()[0]
        app.combat.auto_mode.event_generate("<MouseWheel>", delta=-120)
        root.update()
        self.assertGreater(app.combat.viewport.yview()[0], top)

        app.log("回归测试日志")
        root.update()
        text = app.console.get("1.0", "end")
        self.assertIn("已载入国服技能库", text)
        self.assertIn("回归测试日志", text)
