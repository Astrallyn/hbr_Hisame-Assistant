"""普通轴库与关底 BOSS 轴库互选，所有写入均在临时目录。"""

from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from hbr import axis_store as store
from hbr.catalog import write_json


class AxisLibraryTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        library = patch.object(store, "LIBRARY", Path(tmp.name))
        library.start()
        self.addCleanup(library.stop)
        members = [dict(slot=i, character="其他", skills=[]) for i in range(1, 7)]
        members[0].update(character="手冢 咲", kishin=True)
        self.doc = store.new_axis(dict(members=members))
        self.doc["turns"] = [dict(store.blank([1, 2, 3]), kishin=1)]
        self.doc.update(name="test 双体", updated="2026-12-31", dual=True)
        self.boss = store.library("boss") / "old.json"
        write_json(self.boss, self.doc)
        write_json(store.library() / "new.json", dict(self.doc, name="test 2", updated="2027-01-01"))
        write_json(store.library("mob") / "mob.json", dict(self.doc, name="小怪", dual=False))
        for kind in (None, "boss"):
            write_json(store.library(kind) / "single.json", dict(self.doc, name="test", dual=False))

    def test_listings_are_sorted_and_scoped(self):
        self.assertEqual([r[1] for r in store.available("boss", dual=True)], ["test 2", "test 双体"])
        self.assertEqual([r[1] for r in store.available("mob", dual=False)], ["小怪"])
        for kind in (None, "boss"):
            rows = store.available(kind)
            self.assertEqual(len(rows), 4)
            self.assertEqual(len({store.record_name(r, kind) for r in rows}), 4)
            self.assertEqual([r[1] for r in store.available(kind, dual=False)], ["test", "test"])

    def test_migration_is_not_a_different_snapshot(self):
        migrated = store.decode(deepcopy(self.doc), None, {})
        self.assertTrue(store.same_revision(self.doc, migrated, {}))
        self.assertIn("kishin", self.doc["turns"][0])
        migrated["turns"][0]["side_skill"] = 2
        self.assertFalse(store.same_revision(self.doc, migrated, {}))

    def test_cannot_overwrite_another_library(self):
        original = self.boss.read_bytes()
        with self.assertRaisesRegex(ValueError, "另存"):
            store.save(self.doc, {}, path=self.boss, folder=store.library())
        copy = store.save(deepcopy(self.doc), {}, folder=store.library())
        self.assertEqual(copy.parent, store.library())
        self.assertEqual(self.boss.read_bytes(), original)

    def test_dual_empty_hint_explains_missing_dual_flag(self):
        from hbr.spiral_order_ui import OrderEditor

        hint = Mock()
        editor = SimpleNamespace(
            special_boxes={
                "dual": SimpleNamespace(docs=[None]),
                "gold": SimpleNamespace(docs=[None, object()]),
            },
            special_hint=hint,
        )
        with patch.object(store, "available", return_value=[1, 2]) as available:
            OrderEditor.update_special_hints(editor)
        available.assert_called_once_with("boss", dual=False)
        text = hint.config.call_args.kwargs["text"]
        self.assertIn("现有 2 条可用 BOSS 轴均未勾选「双体」", text)
        self.assertIn("勾选「双体 · 左 1 / 右 2」后保存", text)
        self.assertNotIn("黄金跳虫", text)

    @skipUnless(sys.platform == "win32", "Windows 编辑器")
    def test_dual_selection_keeps_only_distinct_snapshots(self):
        from hbr.spiral_order_ui import OrderEditor

        snapshot = store.decode(deepcopy(self.doc), None, {})
        box = Mock()
        box.__setitem__ = Mock()
        editor = SimpleNamespace(
            special_boxes={"dual": box}, app=SimpleNamespace(data={"skills": {}}),
            plan=SimpleNamespace(special={"dual": snapshot}),
        )
        OrderEditor.refresh_special(editor, "dual")
        box.__setitem__.assert_called_with("values", ["沿用 BOSS 设置", "【普通】test 2", "test 双体"])
        box.current.assert_called_with(2)
        snapshot["turns"][0]["side_skill"] = 2
        OrderEditor.refresh_special(editor, "dual")
        self.assertEqual(len(box.docs), 4)
        self.assertIs(box.docs[1], snapshot)
        box.current.assert_called_with(1)
