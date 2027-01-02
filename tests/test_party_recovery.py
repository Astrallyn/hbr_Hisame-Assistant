"""读队视觉、光标复位与战斗 AUTO 回归，不发送真实输入。"""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

import cv2
import numpy as np


class AvatarTests(TestCase):
    def test_template_and_ambiguous_avatar(self):
        from hbr import party_data as pd, spiral_rewards as sr

        a, b = np.random.default_rng(1).integers(0, 256, (2, 24, 24, 3), dtype=np.uint8)
        avatar = cv2.resize(a[1:-1, 1:-1], (68, 68))
        templates = {"style_A_1": a, "style_B_1": b}
        with patch.object(sr, "templates", return_value=templates), \
             patch.object(pd, "face_names", return_value={"A": "甲", "B": "乙"}):
            self.assertEqual(pd.avatar_character(avatar), "甲")
            templates["style_B_1"] = a
            self.assertIsNone(pd.avatar_character(avatar))

    def test_avatar_first_then_skills_and_keep_last_team_on_conflict(self):
        from hbr import party_data as pd
        from hbr.catalog import read_json, write_json

        db = {c: dict(character=c, name=c + "技能", passive=False) for c in "甲乙丙丁戊己"}
        db["球"] = dict(character="光球", name="光球技能", passive=False)
        avatars = [np.zeros((68, 68, 3), np.uint8)] * 6
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache, active = root / "db.json", root / "current.json"
            write_json(cache, {"skills": db})
            for i in range(1, 7):
                (root / f"scan{i}_default.png").touch()
            # 第一位只有光球技能，第二位头像不确定，需由技能名判断。
            names = [s for role in ("光球", "乙", "丙", "丁", "戊", "己")
                     for s in ("通常攻击", role + "技能")]
            with patch.object(pd, "TEAMS", root), patch.object(pd, "ACTIVE", active), \
                 patch.object(pd, "CACHE", cache), patch.object(pd, "read_image", return_value=avatars[0]), \
                 patch.object(pd, "avatar_character", side_effect=["甲", None, "丙", "丁", "戊", "己", "甲"]), \
                 patch.object(pd, "scan_title", side_effect=names + ["通常攻击", "乙技能"]):
                data = pd.assemble(root, "good", [None] * 6, avatars, [1] * 6)
                self.assertEqual([m["character"] for m in data["members"]], list("甲乙丙丁戊己"))
                with self.assertRaisesRegex(ValueError, "第 1 位 甲"):
                    pd.assemble(root, "bad", [None] * 6, avatars, [1] * 6)
                self.assertEqual(read_json(active)["team"], "good")


@skipUnless(sys.platform == "win32", "Windows 游戏窗口")
class ReadTests(TestCase):
    def test_bright_background(self):
        from hbr.party_pages import scan_focus, template

        f = np.zeros((720, 1280, 3), np.uint8)
        f[161:231, 1225:1249] = 248
        self.assertIsNone(scan_focus(f))
        f[411:453, 48:68] = cv2.resize(template("ring"), (20, 42))
        self.assertEqual(scan_focus(f), 0)
        f[400:470, :300] = 0
        f[290:350, 379:407] = template("ring")
        self.assertEqual(scan_focus(f), 2)

    def test_limiter_is_not_a_skill(self):
        from hbr import party_pages as pp
        from hbr.axis_special import limiter_focused, skill_layout

        first = np.zeros((720, 1280, 3), np.uint8)
        first[151:153, 468:998] = 255
        first[145:160, 461:476] = 255
        first[411:453, 48:68] = cv2.resize(pp.template("ring"), (20, 42))
        self.assertEqual(skill_layout(first), (3, 35))
        self.assertFalse(limiter_focused(first))
        focused = first.copy()
        focused[411:453, 48:68] = 0
        focused[137:139, 1018:1210] = (210, 100, 250)
        self.assertFalse(limiter_focused(focused))
        focused[168:170, 1018:1210] = (210, 100, 250)
        for x in (593, 613, 787, 807):
            with patch.object(pp, "panel_scores", return_value=(0.92, 0.85, x)):
                focus = pp.scan_focus(focused)
            self.assertEqual(focus, pp.LIMITER_FOCUS)
            self.assertEqual(pp.scan_step(first, first, focused, 0, focus), focus)
            self.assertIsNone(pp.scan_step(first, first, focused, 1, focus))
        row = first.copy()
        row[411:453, 48:68] = 0
        row[201:261, 1223:1251] = pp.template("ring")[:, ::-1]
        self.assertEqual(pp.scan_step(first, focused, row, 0, pp.scan_focus(row)), 1)
        focused[144:162, 460:980] = 0
        self.assertFalse(limiter_focused(focused))

    def test_weak_cancel(self):
        from hbr.party_read import panel_confirmed

        # Space 确定、追加回合、七濑七海技能页实测值。
        self.assertTrue(panel_confirmed(0.794, 0.768, 471))
        self.assertFalse(panel_confirmed(0.794, 0.768, 521))
        for score in (0.76, 0.79):
            self.assertTrue(panel_confirmed(0.89, score, 613))
            self.assertFalse(panel_confirmed(0.89, score, 750))
            self.assertFalse(panel_confirmed(0.73, score, 613))
        self.assertFalse(panel_confirmed(0.89, 0.60, 613))
        self.assertTrue(panel_confirmed(0.719, 0.86, 487))

    def test_last_row_weak_default(self):
        from hbr import party_pages as pp

        before = np.zeros((720, 1280, 3), np.uint8)
        after = before.copy()
        for y in (196, 320, 444):
            before[y - 28 : y - 16, 500 : 600 : y // 100 + 2] = 200
        after[:] = before
        for left, right, last, expected in [
            (0.465, 0.46, 0.22, 0),
            (0.46, 0.18, 0.22, None),
            (0.46, 0.46, 0.83, None),
            (0.1, 0.1, 0.85, None),
        ]:

            def ring(f, x, *args, **kwargs):
                return (
                    {58: left, 257: right, 1192: last}[x]
                    if f is after
                    else (0.85 if x == 1192 else 0.1)
                )

            with (
                patch.object(pp, "scan_focus", return_value=3),
                patch.object(pp, "ring_score", ring),
            ):
                self.assertEqual(pp.scan_step(before, before, after, 6, None), expected)

    def test_restore_after_release(self):
        from hbr import background as bg
        from hbr.party_pages import PORTRAIT_HOLD

        win = object.__new__(bg.BackgroundWindow)
        win.hwnd = win.pid = 1
        win.restore = True
        win.ready = Mock(return_value=(1280, 720))
        win.activate = Mock()
        events = []
        win.post = lambda msg, key, pos: events.append((msg, pos))
        origin, target = (50, 50), (302, 590)
        pos = 590 << 16 | 302
        for moved in (False, True):
            events.clear()
            positions = [origin, target, (1, 2) if moved else target, origin]
            with (
                patch.object(bg, "cursor", side_effect=positions),
                patch.object(bg, "target_point", return_value=target),
                patch.object(bg, "move", side_effect=events.append),
                patch.object(bg, "manual_input", return_value=False),
                patch.object(bg, "pid_of", return_value=1),
                patch.object(bg, "sleep", side_effect=events.append),
            ):
                result = win.click(target, hold=PORTRAIT_HOLD)
            self.assertEqual(
                events,
                [target, (bg.WM_LBUTTONDOWN, pos), 0.10, (bg.WM_LBUTTONUP, pos), 0.08]
                + ([] if moved else [origin]),
            )
            self.assertIs(result, bg.SENT_WITH_INTERFERENCE if moved else None)

    def test_auto_direct_on(self):
        from hbr.spiral_combat import Combat
        from hbr.settings import Settings

        driver = SimpleNamespace(
            cfg=Settings(), control=Mock(version=1), window=Mock(), log=Mock()
        )
        combat = Combat(driver, None)
        with patch("hbr.spiral_combat.battle_menu", return_value={}):
            for i in range(4):
                driver.control.elapsed.return_value = i * 0.1
                result = combat.sync_auto(None, 1, i >= 2, "FULL", "测试")
                self.assertEqual(result, i == 3)
        driver.window.click.assert_called_once_with((251, 42), hold=0.1)

    def test_legacy_mob_mode(self):
        from hbr import settings
        from hbr.catalog import write_json

        with (
            TemporaryDirectory() as tmp,
            patch.object(settings, "CONFIG", Path(tmp) / "cfg.json"),
        ):
            write_json(
                settings.CONFIG,
                {"spiral_mob_battle_auto": "FULL", "spiral_mob_auto": "NORMAL"},
            )
            cfg = settings.Settings.load()
            cfg.save()
            cfg = settings.Settings.load()
            self.assertEqual(cfg.spiral_combat["mob"].auto_mode, "FULL")
            self.assertEqual(cfg.spiral_mob_auto, "NORMAL")
            self.assertEqual(cfg.spiral_combat["boss"].auto_mode, "NORMAL")
