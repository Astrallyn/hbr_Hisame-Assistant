"""战斗轴按技能名定位，使用离线画面，不向游戏发送输入。"""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np

from hbr import axis_store as store
from hbr.axis_live import AxisLive
from hbr.axis_paging import locate
from hbr.axis_plan import AxisStep
from hbr.axis_screen import BattleImages
from hbr.catalog import read_json
from hbr.task_combat import checked_axis


def party():
    members = [dict(slot=i, character=str(i), default="通常攻击", skills=[]) for i in range(1, 7)]
    members[0]["skills"] = [
        dict(index=i, skill=str(i), forms=[dict(name=name)])
        for i, name in enumerate(("甲", "乙", "丙", "丁"), 1)
    ]
    return dict(members=members)


class AxisNames(TestCase):
    def test_old_axis_reordered_team_and_resave(self):
        db = {"1": dict(name="甲", character="1", passive=False, target_type="AllySingle")}
        team = party()
        doc = store.new_axis(team)
        doc["name"] = "旧轴"
        row = doc["turns"][0] = store.blank((1, 2, 3))
        row["moves"] = [dict(actor=1, name="甲", skill="1", target=3, index=1)]
        skills = team["members"][0]["skills"]
        skills.reverse()
        for i, skill in enumerate(skills, 1):
            skill["index"] = i
        with patch("hbr.task_combat.party_data.current", return_value=team):
            for spiral in (True, False):
                snapshot = checked_axis(doc, db, spiral=spiral)
                self.assertTrue(store.same_revision(doc, snapshot, db))
        self.assertIn("skill", row["moves"][0])
        with TemporaryDirectory() as folder:
            saved = read_json(store.save(snapshot, db, folder=Path(folder)))
        self.assertEqual(saved["turns"][0]["moves"], [dict(actor=1, name="甲", target=3)])
        self.assertNotIn("index", saved["team"]["members"][0]["skills"][0])
        step = store.executable(store.decode(saved, None, db), db)[1]
        self.assertEqual((step.name, step.target), ("甲", 3))

    def test_role_or_skill_changed(self):
        original = party()
        team = party()
        team["members"][0]["skills"].pop()
        self.assertFalse(store.same_team(original, team))
        team = party()
        team["members"][0]["character"] = "其他"
        self.assertFalse(store.same_team(original, team))

    def test_ambiguous_and_missing(self):
        person = party()["members"][0]
        person["skills"].append(deepcopy(person["skills"][0]))
        for name in ("甲", "戊"):
            with self.assertRaisesRegex(ValueError, name):
                store.named_skill(person, name)

    def test_alternate_form_in_other_row(self):
        team = party()
        person = team["members"][0]
        item = person["skills"][0]
        item["forms"] = [dict(name=f"同名（{e}）", element=e) for e in "冰雷"]
        reread = deepcopy(team)
        reread["members"][0]["skills"][0]["forms"].reverse()
        self.assertTrue(store.same_team(team, reread))
        images = Mock()
        images.visible_name.side_effect = ["乙", "丙", "同名（冰）"]
        with patch("hbr.axis_paging.skill_layout", return_value=(3, 0)):
            self.assertEqual(locate(images, None, person, store.named_skill(person, "同名（雷）")),
                             (3, "同名（冰）"))


class LiveNames(TestCase):
    def setUp(self):
        self.team = party()
        self.person = self.team["members"][0]
        self.item = self.person["skills"][0]
        rng = np.random.default_rng(9)
        self.images = BattleImages.__new__(BattleImages)
        self.images.elements = {}
        self.images.skills = {
            (1, name): rng.integers(0, 255, (34, 386, 3), dtype=np.uint8)
            for name in "甲乙丙丁"
        }

    def frame(self, order):
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        for (x, y), name in zip(((461, 156), (440, 280), (419, 404)), order):
            frame[y:y+34, x:x+386] = self.images.skills[1, name]
        return frame

    def test_title_templates_in_any_visible_row(self):
        with patch("hbr.axis_screen.title", side_effect=AssertionError("无需 OCR")):
            for order in ("丙甲乙", "丁丙甲", "甲丁乙"):
                self.assertEqual(locate(self.images, self.frame(order), self.person, self.item),
                                 (order.index("甲") + 1, "甲"))
            self.assertIsNone(locate(self.images, self.frame("丁乙丙"), self.person, self.item))

    def test_unreadable_row_does_not_block_later_ocr(self):
        frame = self.frame("丙乙丁")
        with patch("hbr.axis_screen.match", return_value=0.2), patch(
            "hbr.axis_screen.title", side_effect=[ValueError(), "乙", "丁"]
        ):
            # 旧位置即使识别失败也不能按原序号点击。
            self.assertEqual(locate(self.images, frame, self.person, self.person["skills"][3]),
                             (3, "丁"))

    def test_missing_on_short_page(self):
        self.person["skills"] = self.person["skills"][:2]
        with patch("hbr.axis_paging.skill_layout", return_value=(2, 62)), patch(
            "hbr.axis_screen.title", side_effect=ValueError()
        ), self.assertRaisesRegex(RuntimeError, "甲"):
            locate(self.images, self.frame("乙丙丁"), self.person, self.item)

    def driver(self, before, after):
        driver = Mock(doc=dict(team=self.team), order=(1, 2, 3, 4, 5, 6), confirm_key=None)
        driver.cfg = SimpleNamespace(use_mouse=True, input_mode="测试")
        driver.images = self.images
        self.images.order = Mock(return_value=driver.order)
        driver.action_panel.return_value = before
        driver.scroll_skill.return_value = after
        driver.capture.return_value = after
        return driver

    @patch("hbr.axis_live.panel", return_value=True)
    @patch("hbr.axis_live.similarity", return_value=1)
    def test_scroll_and_click_new_line_only(self, *_):
        before, after = self.frame("丙乙丁"), self.frame("乙丁甲")
        driver = self.driver(before, after)
        step = AxisStep("skill", "测试", actor=1, name="甲")
        AxisLive.skill(driver, step)
        driver.scroll_skill.assert_called_once_with(before, "甲")
        self.assertEqual(driver.click_checked.call_args.args[0], (669, 441))
        driver.click_checked.assert_called_once()
        # 点击前标题又变了，即使画面相似也不能继续。
        driver = self.driver(after, before)
        with self.assertRaisesRegex(RuntimeError, "画面已变化"):
            AxisLive.skill(driver, step)
        driver.click_checked.assert_not_called()
