"""专用轴设置不占用战斗顺序页面高度，顺序表格保持完整可读。"""

import sys
import tkinter as tk
from unittest import TestCase, skipUnless


@skipUnless(sys.platform == "win32", "Windows Tk 布局")
class OrderLayoutTests(TestCase):
    def test_special_axes_dialog_does_not_squeeze_order_table(self):
        from hbr.app import App

        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.attributes("-alpha", 0.0)
        root.geometry("1080x745+3000+3000")
        app = App(root)
        root.update()
        app.show(app.spiral_index)
        app.spiral_page.edit_battle("order")
        root.update()

        order = app.spiral_page.battles.order
        order.boss_advanced.set(True)
        order.toggle_boss_advanced()
        width, height = root.minsize()
        root.geometry(f"{width}x{height}+3000+3000")
        root.update()

        tree = order.sequence.tree
        self.assertGreaterEqual(tree.winfo_height(), tree.winfo_reqheight())
        self.assertIs(order.boss_panel.winfo_toplevel(), order.window)
        self.assertEqual(order.window.winfo_ismapped(), 0)
        self.assertIn("BOSS 覆盖", order.special_summary.cget("text"))

        order.window.attributes("-alpha", 0.0)
        order.open_special()
        root.update()
        self.assertEqual(order.window.winfo_ismapped(), 1)
        self.assertGreaterEqual(tree.winfo_height(), tree.winfo_reqheight())
        order.window.withdraw()
