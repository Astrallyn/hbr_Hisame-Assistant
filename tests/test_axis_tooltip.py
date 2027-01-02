"""战斗轴设置里的“？”悬停提示，不启动任务或连接游戏。"""

import sys
import tkinter as tk
from unittest import TestCase, skipUnless


@skipUnless(sys.platform == "win32", "Windows Tk 悬停提示")
class AxisTooltipTests(TestCase):
    def test_hint_text_and_hover_visibility(self):
        from hbr.axis_ui import AXIS_GLOBAL_HINT
        from hbr.ui_kit import Tooltip

        self.assertEqual(AXIS_GLOBAL_HINT, "只使用键盘，更加稳定，但需要保持前台")
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        mark = tk.Label(root, text="？")
        mark.pack()
        root.update_idletasks()
        tooltip = Tooltip(mark, AXIS_GLOBAL_HINT)
        self.assertIsNone(tooltip.window)
        for event in ("<Enter>", "<Leave>", "<ButtonPress>", "<Destroy>"):
            self.assertTrue(mark.bind(event))
        tooltip.show()
        self.assertIsNotNone(tooltip.window)
        tip = tooltip.window
        self.assertTrue(tip.winfo_exists())
        self.assertTrue(tip.overrideredirect())
        self.assertEqual(
            tip.winfo_children()[0].cget("text"),
            "只使用键盘，更加稳定，但需要保持前台",
        )
        tooltip.hide()
        self.assertIsNone(tooltip.window)
