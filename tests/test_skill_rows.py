"""用合成面板检查居中的短技能列表，不访问游戏或本地队伍。"""

import sys
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

import numpy as np


@skipUnless(sys.platform == "win32", "Windows 战斗面板")
class SkillRowsTests(TestCase):
    def make_panel(self, centers, focus=0):
        from hbr.party_read import template

        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        for i, y in enumerate(centers):
            x = (467, 446, 425)[i]
            frame[y - 51:y - 49, 470:1150] = 205
            frame[y + 49:y + 51, 470:1150] = 205
            frame[y - 33:y - 13, x:x + 80:3 + i] = 255
        ring = template("ring")
        if focus:
            x = (1237, 1215, 1192)[focus - 1]
            y = centers[focus - 1]
            frame[y - 30:y + 30, x - 14:x + 14] = ring[:, ::-1]
        else:
            frame[402:462, 44:72] = ring
        return frame

    def test_read_until_default(self):
        from hbr.axis_special import skill_layout
        from hbr.party_pages import scan_focus, scan_step, title_strip

        for centers in ((320,), (258, 382), (196, 320, 444)):
            with self.subTest(centers=centers):
                first = before = self.make_panel(centers)
                rows = range(1, skill_layout(first)[0] + 1)
                self.assertEqual(len(rows), len(centers))
                self.assertEqual(scan_focus(first), 0)
                for i, line in enumerate(rows, 1):
                    current = self.make_panel(centers, i)
                    focus = scan_focus(current)
                    self.assertEqual(focus, i)
                    self.assertEqual(scan_step(first, before, current, i - 1, focus), i)
                    self.assertGreater(title_strip(current, line)[:, :96].std(), 18)
                    before = current
                self.assertEqual(scan_step(first, before, first, len(rows), 0), 0)

    def test_partial_or_missing_highlight_is_not_the_end(self):
        from hbr.party_pages import scan_step

        first = self.make_panel((258, 382))
        one = self.make_panel((258, 382), 1)
        self.assertIsNone(scan_step(first, one, first, 1, 0))
        self.assertIsNone(scan_step(first, first, first, 0, None))

    def test_scrolling_fourth_skill_keeps_three_rows(self):
        from hbr.axis_special import skill_layout
        from hbr.party_pages import scan_step, title_strip

        centers = (196, 320, 444)
        first = self.make_panel(centers)
        rows = range(1, skill_layout(first)[0] + 1)
        self.assertEqual(tuple(rows), (1, 2, 3))
        before = self.make_panel(centers, 3)
        after = before.copy()
        for new, old in zip(rows, rows[1:]):
            title_strip(after, new)[:] = title_strip(before, old)
        title_strip(after, rows[-1])[:] = title_strip(before, rows[0])
        self.assertEqual(scan_step(first, before, after, 3, 3), 3)
        self.assertEqual(scan_step(first, after, first, 4, 0), 0)

    def test_switch_icon_uses_shifted_row(self):
        from hbr.axis_special import skill_layout
        from hbr.party_pages import switch_icon
        from hbr.party_read import template

        icon = template("switch")
        for centers, x, y in (((320,), 1227, 321), ((258, 382), 1205, 383)):
            frame = self.make_panel(centers)
            frame[y - 18:y + 18, x - 18:x + 18] = icon
            score, point = switch_icon(frame, skill_layout(frame)[0], icon)
            self.assertGreater(score, .81)
            self.assertEqual(point, (x, y))

    def test_axis_clicks_the_verified_skill(self):
        from hbr.axis_live import AxisLive
        from hbr.axis_screen import BattleImages

        for centers, point in (((320,), (710, 318)), ((258, 382), (690, 379))):
            with self.subTest(centers=centers):
                frame = self.make_panel(centers)
                live = Mock(order=(1, 2, 3, 4, 5, 6), confirm_key=None)
                live.action_panel.return_value = live.capture.return_value = frame
                live.images = Mock(spec=BattleImages)
                live.images.order.return_value = live.order
                live.images.visible_name.side_effect = lambda f, a, line, names, **kw: str(line)
                skills = [
                    dict(index=i, skill=str(i), forms=[dict(name=str(i))])
                    for i in range(1, len(centers) + 1)
                ]
                live.doc = dict(team=dict(members=[dict(slot=1, character="测试", skills=skills)]))
                name = str(len(centers))
                step = SimpleNamespace(front=(1, 2, 3), actor=1, skill=name,
                                       name=name, target=None, enemy=None)
                with patch("hbr.axis_live.panel", return_value=True):
                    AxisLive.skill(live, step)
                    clicked, verify = live.click_checked.call_args.args
                    self.assertEqual(clicked, point)
                    self.assertTrue(verify(frame))
                    self.assertFalse(verify(frame // 2))
                live.scroll_skill.assert_not_called()
