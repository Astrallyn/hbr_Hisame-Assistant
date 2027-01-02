"""潜能数据库的数据筛选、展示文本和行悬停提示。"""

import sys
from types import SimpleNamespace
import tkinter as tk
from tkinter import ttk
from unittest import TestCase, skipUnless
from unittest.mock import patch

from hbr import spiral_latents as store


class LatentDataTests(TestCase):
    def test_all_latents_are_returned_in_rarity_order(self):
        rows = store.search()
        self.assertEqual({row["id"] for row in rows}, set(store.abilities()))
        self.assertTrue(all(row["rank"] in store.RANKS for row in rows))
        self.assertEqual(
            [store.RANKS.index(row["rank"]) for row in rows],
            sorted(store.RANKS.index(row["rank"]) for row in rows),
        )
        self.assertEqual({row["rank"] for row in rows}, set(store.RANKS))

    def test_rank_and_type_filters_cover_every_category(self):
        for rank in store.RANKS:
            with self.subTest(rank=rank):
                rows = store.search(rank=rank)
                self.assertTrue(rows)
                self.assertTrue(all(row["rank"] == rank for row in rows))
        for unique in (True, False):
            with self.subTest(unique=unique):
                rows = store.search(unique=unique)
                self.assertTrue(rows)
                self.assertTrue(all(row["unique"] is unique for row in rows))
        self.assertTrue(
            all(
                row["rank"] == "SSR" and row["unique"]
                for row in store.search(rank="SSR", unique=True)
            )
        )

    def test_query_matches_name_effect_and_character(self):
        row = next(
            row
            for row in store.abilities().values()
            if row["unique"] and row.get("character_cn")
        )
        for query in (row["name"], row["effect_cn"], row["character_cn"]):
            with self.subTest(query=query):
                self.assertIn(row["id"], {item["id"] for item in store.search(query)})

    def test_fallback_latents_remain_visible(self):
        fallback = store.fallback_ids()
        self.assertTrue(fallback)
        self.assertLessEqual(fallback, set(store.abilities()))
        self.assertLessEqual(fallback, {row["id"] for row in store.search()})


class LatentDisplayTests(TestCase):
    def setUp(self):
        from hbr.spiral_latents_ui import LatentBrowser

        self.browser = LatentBrowser.__new__(LatentBrowser)
        self.browser.fallback = store.fallback_ids()

    def test_role_text_keeps_reference_mark(self):
        rows = store.abilities().values()
        common = next(row for row in rows if not row["unique"])
        self.assertEqual(self.browser.owner(common), "通用")
        unique = next(row for row in rows if row["unique"])
        self.assertEqual(self.browser.owner(unique), unique["character_cn"])
        reference = store.abilities()[next(iter(store.fallback_ids()))]
        self.assertIn("（参考）", self.browser.owner(reference))

    def test_tooltip_contains_full_effect_and_reference_note(self):
        row = next(
            row
            for row in store.abilities().values()
            if not row["unique"] and len(row["effect_cn"]) > 10
        )
        self.browser.visible = {str(row["id"]): row}
        self.assertIn(row["effect_cn"], self.browser.describe(str(row["id"])))
        reference = store.abilities()[next(iter(store.fallback_ids()))]
        self.browser.visible = {str(reference["id"]): reference}
        text = self.browser.describe(str(reference["id"]))
        self.assertIn(reference["effect_cn"], text)
        self.assertIn("国服尚未收录", text)

    def test_badge_colors_and_rounded_corners(self):
        from hbr.spiral_latents_ui import badge_image, exclusive_badge_image
        from hbr.ui_kit import px

        colors = {
            "SSR": (250, 237, 211),
            "SR": (238, 234, 253),
            "R": (223, 237, 252),
            "专属": (252, 229, 233),
        }
        images = {
            rank: badge_image(rank) for rank in store.RANKS
        }
        images["专属"] = exclusive_badge_image()
        for label, fill in colors.items():
            with self.subTest(label=label):
                image = images[label]
                self.assertEqual(image.mode, "RGBA")
                self.assertEqual(image.size, (px(52), px(24)))
                self.assertLess(image.getpixel((0, 0))[3], 32)
                self.assertEqual(
                    image.getpixel((max(1, image.width // 10), image.height // 2))[:3],
                    fill,
                )


@skipUnless(sys.platform == "win32", "Windows Tk 悬停提示")
class LatentTooltipTests(TestCase):
    def test_hover_changes_effect_by_row_and_hides_when_leaving(self):
        from hbr.ui_kit import RowTooltip

        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        tree = ttk.Treeview(root, columns=("value",), show="headings")
        tree.pack()
        descriptions = {"1": "火之要领\n\n效果：火属性 +10%", "2": "我的传说\n\n效果：力量 +20"}
        tooltip = RowTooltip(tree, descriptions.get)
        for sequence in ("<Motion>", "<MouseWheel>", "<Leave>", "<ButtonPress>", "<Destroy>"):
            self.assertTrue(tree.bind(sequence))

        with patch.object(tree, "identify_row", return_value="1"):
            tooltip.motion(SimpleNamespace(y=10, x_root=120, y_root=120))
        first = tooltip.window
        self.assertIsNotNone(first)
        self.assertTrue(first.overrideredirect())
        self.assertEqual(first.winfo_children()[0].cget("text"), descriptions["1"])

        with patch.object(tree, "identify_row", return_value="2"):
            tooltip.motion(SimpleNamespace(y=30, x_root=120, y_root=140))
        self.assertIsNotNone(tooltip.window)
        self.assertIsNot(tooltip.window, first)
        self.assertEqual(tooltip.window.winfo_children()[0].cget("text"), descriptions["2"])

        with patch.object(tree, "identify_row", return_value=""):
            tooltip.motion(SimpleNamespace(y=50, x_root=120, y_root=160))
        self.assertIsNone(tooltip.window)

    def test_canvas_hit_test_selects_effect_by_position(self):
        from hbr.ui_kit import RowTooltip

        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        canvas = tk.Canvas(root, height=120)
        canvas.pack()
        descriptions = {"1": "第一项效果", "2": "第二项效果"}
        tooltip = RowTooltip(
            canvas,
            descriptions.get,
            hit_test=lambda event: "1" if event.y < 40 else "2" if event.y < 80 else None,
        )
        tooltip.motion(SimpleNamespace(y=10, x_root=120, y_root=120))
        self.assertEqual(
            tooltip.window.winfo_children()[0].cget("text"), descriptions["1"]
        )
        tooltip.motion(SimpleNamespace(y=50, x_root=120, y_root=160))
        self.assertEqual(
            tooltip.window.winfo_children()[0].cget("text"), descriptions["2"]
        )
        tooltip.motion(SimpleNamespace(y=90, x_root=120, y_root=200))
        self.assertIsNone(tooltip.window)


@skipUnless(sys.platform == "win32", "Windows Tk 潜能数据库")
class LatentBrowserTests(TestCase):
    def test_window_lists_all_latents_and_filters_react(self):
        from hbr.spiral_latents_ui import LatentBrowser
        from hbr.ui_kit import theme

        root = tk.Tk()
        theme(root)
        root.withdraw()
        self.addCleanup(root.destroy)
        browser = LatentBrowser(root)
        browser.withdraw()
        self.addCleanup(browser.destroy)
        self.assertEqual(len(browser.visible_order), len(store.abilities()))
        headings = tuple(
            browser.header.itemcget(item, "text")
            for item in browser.header.find_withtag("heading")
        )
        self.assertEqual(headings, ("稀有度", "潜能", "类型 / 角色", "效果"))
        self.assertEqual(
            len(browser.canvas.find_withtag("rank_badge")), len(store.abilities())
        )
        exclusive = sum(row["unique"] for row in store.abilities().values())
        self.assertEqual(
            len(browser.canvas.find_withtag("exclusive_badge")), exclusive
        )
        self.assertIn("显示", browser.summary.cget("text"))
        longest_effect = max(
            store.abilities().values(), key=lambda row: len(row["effect_cn"])
        )
        effects = [
            browser.canvas.itemcget(item, "text")
            for item in browser.canvas.find_withtag("effect_text")
        ]
        self.assertIn(
            " ".join(longest_effect["effect_cn"].split()),
            effects,
        )
        self.assertEqual(
            browser.row_at(browser.row_height // 2), browser.visible_order[0]
        )
        self.assertIsNone(
            browser.row_at(browser.row_height * len(browser.visible_order))
        )

        browser.query.set("火之要领")
        self.assertEqual(
            len(browser.visible_order), len(store.search("火之要领"))
        )
        self.assertEqual(
            len(browser.canvas.find_withtag("rank_badge")),
            len(store.search("火之要领")),
        )
        browser.query.set("")
        browser.rarity.current(1)
        browser.kind.current(2)
        browser.filter_rows()
        self.assertEqual(
            len(browser.visible_order), len(store.search(rank="SSR", unique=True))
        )
        self.assertEqual(
            len(browser.canvas.find_withtag("exclusive_badge")),
            len(browser.visible_order),
        )
