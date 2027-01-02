"""增益卡优先度预设的持久化与编辑流程。"""

from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from hbr import spiral_card_presets as store
from hbr.catalog import write_json

A, B, C, D = 313000107, 313000093, 313000090, 313000008


class PresetStoreTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        patcher = patch.object(store, "PRESETS", Path(temporary.name) / "presets.json")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_round_trip_preserves_levels_and_order(self):
        saved = store.save(" 刷图 ", [[A, B], C])
        self.assertEqual(saved["name"], "刷图")
        self.assertEqual(saved["priority"], [[A, B], [C]])
        self.assertTrue(saved["updated"])
        rows = store.listing()
        self.assertEqual([row["name"] for row in rows], ["刷图"])
        self.assertEqual(rows[0]["priority"], [[A, B], [C]])
        self.assertEqual(store.load("刷图")["priority"], [[A, B], [C]])

    def test_same_name_overwrites_without_duplicate(self):
        store.save("Daily", [A])
        store.save("Another", [B])
        store.save("daily", [[C, D]])
        rows = store.listing()
        self.assertEqual(len(rows), 2)
        self.assertEqual(store.load("DAILY")["priority"], [[C, D]])
        self.assertEqual(store.load("Another")["priority"], [[B]])

    def test_invalid_names_or_priorities_leave_file_untouched(self):
        store.save("保留", [D])
        before = store.PRESETS.read_bytes()
        cases = (
            ("", [A]),
            ("x" * 25, [A]),
            ("空列表", []),
            ("重复", [A, A]),
            ("未知卡", [1]),
            ("错误类型", ["313000107"]),
        )
        for name, priority in cases:
            with self.subTest(name=name, priority=priority):
                with self.assertRaises(ValueError):
                    store.save(name, priority)
        self.assertEqual(store.PRESETS.read_bytes(), before)
        self.assertEqual(store.load("保留")["priority"], [[D]])

    def test_old_flat_priority_is_read_as_top_level(self):
        write_json(
            store.PRESETS,
            {
                "version": store.VERSION,
                "presets": [
                    {"name": "旧预设", "priority": [A], "updated": "2026-12-01T10:00:00"}
                ],
            },
        )
        self.assertEqual(store.load("旧预设")["priority"], [[A]])

    def test_stale_card_preset_can_be_listed_and_deleted_but_not_loaded(self):
        write_json(
            store.PRESETS,
            {
                "version": store.VERSION,
                "presets": [{"name": "失效预设", "priority": [1], "updated": ""}],
            },
        )
        self.assertEqual([row["name"] for row in store.listing()], ["失效预设"])
        with self.assertRaisesRegex(ValueError, "失效"):
            store.load("失效预设")
        self.assertTrue(store.remove("失效预设"))
        self.assertEqual(store.listing(), [])
        self.assertFalse(store.remove("失效预设"))

    def test_bad_file_format_is_not_overwritten(self):
        store.PRESETS.write_text('{"version": 2, "presets": []}', encoding="utf-8")
        before = store.PRESETS.read_bytes()
        for action in (
            lambda: store.listing(),
            lambda: store.save("新预设", [A]),
            lambda: store.remove("不存在"),
        ):
            with self.assertRaisesRegex(ValueError, "格式错误"):
                action()
        self.assertEqual(store.PRESETS.read_bytes(), before)


@skipUnless(sys.platform == "win32", "Windows 清理预设界面操作")
class PresetEditorTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        patcher = patch.object(store, "PRESETS", Path(temporary.name) / "presets.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch("hbr.spiral_cards_ui.messagebox")
        self.messages = patcher.start()
        self.addCleanup(patcher.stop)
        from hbr.spiral_cards_ui import CardEditor

        self.editor = CardEditor.__new__(CardEditor)
        self.editor.priority = [[A, B], [C]]
        self.editor.original = deepcopy(self.editor.priority)
        self.editor.preset_rows = []
        self.editor.preset = Mock()
        self.editor.preset.get.return_value = ""
        self.editor.preset_status = Mock()
        self.editor.refresh_presets = Mock()
        self.editor.refresh_order = Mock()

    def test_save_current_priority_as_named_preset(self):
        with patch("tkinter.simpledialog.askstring", return_value="日常") as ask:
            self.editor.save_preset()
        self.assertEqual(ask.call_args.kwargs["initialvalue"], "")
        self.assertEqual(store.load("日常")["priority"], [[A, B], [C]])
        self.editor.refresh_presets.assert_called_once_with("日常")
        self.assertIn(
            "已保存预设", self.editor.preset_status.config.call_args.kwargs["text"]
        )
        self.messages.showwarning.assert_not_called()

    def test_empty_priority_cannot_be_saved(self):
        self.editor.priority = []
        with patch("tkinter.simpledialog.askstring") as ask:
            self.editor.save_preset()
        ask.assert_not_called()
        self.messages.showwarning.assert_called_once()
        self.assertEqual(store.listing(), [])

    def test_same_name_requires_confirmation_before_overwrite(self):
        store.save("日常", [A])
        self.editor.preset_rows = store.listing()
        self.editor.preset.get.return_value = "日常"
        with patch("tkinter.simpledialog.askstring", return_value="日常"):
            with patch.object(self.messages, "askyesno", return_value=False) as confirm:
                self.editor.save_preset()
            self.assertEqual(store.load("日常")["priority"], [[A]])
            self.assertTrue(confirm.called)
            with patch.object(self.messages, "askyesno", return_value=True):
                self.editor.save_preset()
        self.assertEqual(store.load("日常")["priority"], [[A, B], [C]])

    def test_load_replaces_draft_and_asks_for_apply(self):
        store.save("日常", [[A, B], [C]])
        self.editor.priority = [[D]]
        self.editor.original = [[D]]
        self.editor.preset.get.return_value = "日常"
        self.editor.load_preset()
        self.assertEqual(self.editor.priority, [[A, B], [C]])
        self.editor.refresh_order.assert_called_once_with()
        self.assertIn(
            "应用到任务", self.editor.preset_status.config.call_args.kwargs["text"]
        )
        self.messages.askyesno.assert_not_called()

    def test_load_keeps_draft_when_user_declines_replacement(self):
        store.save("日常", [A])
        self.editor.priority = [[D]]
        self.editor.original = [[C]]
        self.editor.preset.get.return_value = "日常"
        self.messages.askyesno.return_value = False
        self.editor.load_preset()
        self.assertEqual(self.editor.priority, [[D]])
        self.editor.refresh_order.assert_not_called()

    def test_delete_removes_preset_without_changing_current_priority(self):
        store.save("日常", [A])
        self.editor.preset.get.return_value = "日常"
        self.messages.askyesno.return_value = True
        self.editor.delete_preset()
        self.assertEqual(store.listing(), [])
        self.assertEqual(self.editor.priority, [[A, B], [C]])
        self.editor.refresh_presets.assert_called_once_with()
        self.assertIn(
            "已删除", self.editor.preset_status.config.call_args.kwargs["text"]
        )
