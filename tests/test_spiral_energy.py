"""螺旋战后掉落、能量提示、返回地图及循环计数的离线回归。"""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import cv2
import numpy as np

from hbr import settings
from hbr.settings import ENERGY_CONTINUE, ENERGY_RETREAT, ENERGY_STOP, Settings, SPIRAL
from hbr.spiral_combat import Combat
from hbr.spiral_cycle import Trip, execute
from hbr.spiral_field import assist
from hbr.spiral_field_screen import battle_settlement, close_cross, expanded_map
from hbr.spiral_rewards import popup
from hbr.spiral_team import SpiralTeam
from hbr.vision import Screen


def screen(*labels):
    return Screen([(text, (x, y), .99) for text, x, y in labels], {})


FACTOR = screen(("获得灵巧因子 Lv.1！", 701, 359), ("点击画面继续", 640, 451))
CRYSTAL = screen(("获得开眼碎晶（打属性）！", 700, 359), ("点击画面继续", 640, 451))
TALENT = screen(("获得了新的潜在天赋", 640, 216), ("雷之救赎(小)", 563, 318))
CONVERSION = screen(("获得了新的潜在天赋", 640, 216), ("×1", 781, 398),
                    ("因已习得该潜在天赋，", 571, 595), ("将转换为道具", 749, 594),
                    ("点击画面继续", 640, 644))
RESULT = screen(("战斗奖励", 111, 33), ("获取讨伐分数", 158, 145), ("获取GP", 129, 248))
SUMMARY = screen(("有色结晶持有情况", 639, 90),
                 ("集齐5个同色的有色结晶，即可获得讨伐分数奖励", 639, 129))
MAP = screen(("梦幻螺旋", 59, 39), ("梦幻螺旋53F", 106, 144))
EMPTY = screen(("能量", 80, 50), ("已将能量用尽", 641, 340), ("OK", 639, 553))
FIELD = screen(("能量", 80, 50), ("持有卡片", 160, 106),
               ("讨伐分数", 997, 204), ("AUTO OFF", 464, 55))


class EnergyTests(TestCase):
    def setUp(self):
        self.cfg = Settings(mode=SPIRAL)
        self.driver = SimpleNamespace(
            cfg=self.cfg, window=Mock(), log=Mock(), control=Mock(version=1)
        )
        self.driver.control.elapsed.return_value = 1
        self.frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.frame[::2] = 255
        self.driver.window.capture.return_value = self.frame

    def play(self, *pages, battle=None):
        battle = battle or Combat(self.driver, {})
        frames = [(1, self.frame, view) for view in pages]
        with patch("hbr.spiral_field.frames", return_value=frames), \
             patch("hbr.vision.recognize_line", return_value=("autooff", .99)):
            return assist(self.driver, combat=battle)

    def points(self):
        return [c.args[0] for c in self.driver.window.click.call_args_list]

    def timed_pages(self, *pages, battle=None):
        """模拟扫描时间及定位期间的画面变化，只记录真正按下的位置。"""
        self.pressed = []

        def click(point, *, verify=None):
            if verify and not verify():
                return False
            self.pressed.append(point)

        def frames():
            for now, view in pages:
                self.driver.control.elapsed.return_value = now
                frame = self.frame.copy()
                if view in (SUMMARY, MAP):
                    x, y = (1078, 90) if view is SUMMARY else (1225, 55)
                    frame[y-25:y+26, x-25:x+26] = 0
                    for dy in (-22, 22):
                        cv2.line(frame, (x-22, y-dy), (x+22, y+dy), (235, 225, 249), 3)
                self.driver.window.capture.return_value = frame
                yield self.driver.control.version, frame, view

        self.driver.window.click.side_effect = click
        with patch("hbr.spiral_field.frames", return_value=frames()), \
             patch("hbr.vision.recognize_line", return_value=("autooff", .99)):
            return assist(self.driver, combat=battle or Combat(self.driver, {}))

    def test_pages_and_default_continue(self):
        self.play(FACTOR, FACTOR, RESULT, RESULT, EMPTY, FIELD)
        self.assertEqual(self.points(), [(640, 451), (640, 450), (640, 553), (464, 55)])

    @patch("hbr.spiral_combat.battle_auto", return_value=None)
    @patch("hbr.spiral_combat.recognize_line", return_value=("autooff", .97))
    def test_dimmed_auto_behind_dialog_does_not_finish_battle(self, *_):
        self.cfg.spiral_route.battles = 1
        trip = Trip(self.driver, {}, None)
        trip.started = 0
        self.assertFalse(trip.poll(self.frame.clip(max=200), 1))
        self.assertEqual(trip.done, 0)
        self.assertFalse(trip.poll(self.frame, 1))
        self.assertEqual(trip.done, 1)

    def test_crystal_summary_before_energy_dialog(self):
        self.cfg.spiral_energy_before = ENERGY_STOP
        result = self.timed_pages((1, RESULT), (2, RESULT), (3, SUMMARY),
                                  (6, SUMMARY), (7, EMPTY), (8, FIELD))
        self.assertIn("停在地图", result)
        self.assertEqual(self.pressed, [(640, 450), (1078, 90), (640, 553)])

    def test_summary_must_still_be_visible(self):
        self.assertIsNone(battle_settlement(SUMMARY.words[:1]))
        self.assertIsNone(battle_settlement(SUMMARY.words[1:]))
        self.assertIsNone(battle_settlement(screen(("有色结晶", 1194, 215)).words))
        self.play(SUMMARY, EMPTY)
        self.assertEqual(self.points(), [(640, 553)])
        self.driver.window.capture.side_effect = [255 - self.frame]
        self.timed_pages((1, SUMMARY), (4, SUMMARY))
        self.assertEqual(self.points(), [(640, 553)])

    def test_auto_dismisses_summary_without_click(self):
        self.timed_pages((1, SUMMARY), (2.9, SUMMARY), (3.5, FIELD))
        self.assertEqual(self.pressed, [(464, 55)])

    def test_fading_cross_at_mouse_down_cancels_click(self):
        def capture():
            latest = self.driver.window.capture.return_value.copy()
            if self.driver.window.capture.call_count == 2:
                latest[64:116, 1052:1104] //= 2  # 标题未变，× 正在消失
            return latest

        self.driver.window.capture.side_effect = capture
        self.timed_pages((1, SUMMARY), (4, SUMMARY), (5, MAP))
        self.assertEqual(self.driver.window.capture.call_count, 2)
        self.assertEqual(self.pressed, [])

    def test_recover_map_only_after_summary_count_fight_once(self):
        trip = Trip(self.driver, {}, None)
        trip.started = 0
        self.timed_pages((1, SUMMARY), (4, SUMMARY), (5, MAP), (6, MAP), (7, FIELD), battle=trip)
        self.assertEqual(self.pressed, [(1078, 90), (1225, 55), (464, 55)])
        self.assertEqual(trip.done, 1)

    def test_unrelated_maps_and_incomplete_labels(self):
        self.assertFalse(expanded_map(MAP.words[:1]))
        self.assertFalse(expanded_map(MAP.words[1:]))
        self.assertFalse(close_cross(self.frame, (1225, 55)))
        self.timed_pages((1, MAP), (2, SUMMARY), (5, SUMMARY), (12, MAP))
        self.assertEqual(self.pressed, [(1078, 90)])
        self.timed_pages((1, SUMMARY), (4, SUMMARY), (5, FIELD), (6, MAP))
        self.assertEqual(self.pressed, [(1078, 90), (464, 55)])

    def test_map_closing_cancelled_when_field_returns_during_ocr(self):
        def capture():
            if self.driver.window.capture.call_count > 2:
                return self.frame
            return self.driver.window.capture.return_value

        self.driver.window.capture.side_effect = capture
        self.timed_pages((1, SUMMARY), (4, SUMMARY), (6, MAP))
        self.assertEqual(self.pressed, [(1078, 90)])

    def test_pause_after_summary_cancels_map_recovery(self):
        def wait(seconds=0):
            if seconds == 0.9:
                self.driver.control.version += 1

        self.driver.control.wait.side_effect = wait
        self.timed_pages((1, SUMMARY), (4, SUMMARY), (5, MAP))
        self.assertEqual(self.pressed, [(1078, 90)])

    def test_crystals_and_blinking_talent_prompt(self):
        self.assertEqual(battle_settlement(CRYSTAL.words), "crystal")
        self.assertIsNone(battle_settlement(CRYSTAL.words[:1]))
        self.assertEqual(popup(TALENT.words), (False, False))
        self.assertIsNone(popup(TALENT.words[:1]))
        self.assertIsNone(popup(screen(("获得了新的潜在天赋", 640, 216),
                                       ("雷之救赎(小)", 563, 442)).words))
        self.play(CRYSTAL, CRYSTAL, TALENT, FACTOR, FACTOR, TALENT, RESULT, RESULT, EMPTY, FIELD)
        self.assertEqual(self.points(), [(640, 451), (640, 600)] * 2
                         + [(640, 450), (640, 553), (464, 55)])

    def test_converted_talent_after_factor(self):
        self.cfg.spiral_energy_before = ENERGY_STOP
        journal = self.driver.journal = Mock(members=("白虎",))
        result = self.play(FACTOR, FACTOR, CONVERSION, RESULT, RESULT, EMPTY, FIELD)
        self.assertIn("停在地图", result)
        self.assertEqual(self.points(), [(640, 451), (640, 644), (640, 450), (640, 553)])
        journal.record.assert_not_called()

    def test_conversion_needs_title_and_conversion_evidence(self):
        merged = screen(("获得了新的潜在天赋", 640, 216),
                        ("因已习得该潜在天赋，将转换为道具", 640, 595))
        for words in (CONVERSION.words, CONVERSION.words[:-1], merged.words,
                      CONVERSION.words[:3] + CONVERSION.words[-1:]):
            self.assertEqual(popup(words), (False, True))
        for words in (CONVERSION.words[1:], CONVERSION.words[:3],
                      CONVERSION.words[:1] + CONVERSION.words[-1:],
                      screen(("获得了新的潜在天赋", 640, 216),
                             ("因已习得该潜在天赋，将转换为道具", 640, 390)).words):
            self.assertIsNone(popup(words))

    def test_conversion_rechecks_red_text_not_shared_title(self):
        next_page = self.frame.copy()
        next_page[575:617, 448:832] = 0
        self.driver.window.capture.return_value = next_page
        self.play(CONVERSION)
        self.assertEqual(self.points(), [])

    def test_repeated_conversions_and_stuck_conversion(self):
        blank = np.zeros_like(self.frame)
        self.driver.window.capture.side_effect = [self.frame, blank, blank] * 5
        self.play(*([CONVERSION] * 5))
        self.assertEqual(self.points(), [(640, 644)] * 5)
        self.driver.window.capture.side_effect = None
        with self.assertRaisesRegex(RuntimeError, "确认潜能提示"):
            self.play(*([CONVERSION] * 4))
        self.assertEqual(self.points(), [(640, 644)] * 8)

    def test_incomplete_talent_does_not_report_factor_timeout(self):
        title = Screen(CONVERSION.words[:1], {})

        def frames(driver, combat):
            for page in (FACTOR, FACTOR, title):
                yield 1, self.frame, page
            driver.control.elapsed.return_value += self.cfg.timeout + 1
            yield 1, self.frame, title

        with patch("hbr.spiral_field.frames", frames):
            with self.assertRaisesRegex(RuntimeError, "检测到潜在天赋"):
                assist(self.driver)
        self.assertEqual(self.points(), [(640, 451)])

    def test_same_rewards_with_exit_animation(self):
        blank = np.zeros_like(self.frame)
        self.driver.window.capture.side_effect = [self.frame, blank, blank] * 9
        self.play(*([CRYSTAL] * 6 + [TALENT] * 4))
        self.assertEqual(self.points(), [(640, 451)] * 5 + [(640, 600)] * 4)

    def test_stuck_reward_is_bounded_and_recorded_once(self):
        journal = self.driver.journal = Mock(members=("白虎",))
        with patch("hbr.spiral_rewards.portrait", return_value="Byakko"):
            with self.assertRaisesRegex(RuntimeError, "确认潜能提示"):
                self.play(*([TALENT] * 4))
        journal.record.assert_called_once_with(("白虎", 331000021, False))
        self.assertEqual(self.points(), [(640, 600)] * 3)
        team = SpiralTeam("测试", ("白虎", "甲", "乙", "丙", "丁", "戊"))
        self.assertEqual(team.record(1, [(1, 331000021)]), ((1, 1, 331000021),))
        self.assertEqual(team.record(1, [(1, 331000021)]), ())

    def test_stuck_crystal_is_bounded(self):
        with self.assertRaisesRegex(RuntimeError, "领取开眼碎晶"):
            self.play(*([CRYSTAL] * 5))
        self.assertEqual(self.points(), [(640, 451)] * 3)

    def test_restore_selected_route_mode(self):
        menu = Screen(FIELD.words + [("NORMAL", (596, 55), .99), ("FULL", (711, 55), .99)], {})
        for mode, x in (("NORMAL", 596), ("FULL", 711)):
            self.driver.window.click.reset_mock()
            self.cfg.spiral_mob_auto = mode
            self.play(EMPTY, FIELD, menu)
            self.assertEqual(self.points(), [(640, 553), (464, 55), (x, 55)])

    def test_skip_transient_rewards_and_unrelated_dialogs(self):
        self.play(FACTOR, RESULT, FIELD)
        self.assertEqual(self.points(), [(464, 55)])
        for view in (
            screen(("能量", 80, 50), ("OK", 639, 553)),
            screen(("已将能量用尽", 641, 340), ("OK", 800, 553)),
            screen(("讨伐分数明细", 915, 140), ("点击画面继续", 1150, 681)),
            screen(("获得灵巧因子 Lv.1！", 701, 359), ("点击画面继续", 640, 600)),
        ):
            self.assertIsNone(battle_settlement(view.words))

    def test_stale_frame_and_pause_cancel_click(self):
        self.driver.window.capture.return_value = 255 - self.frame
        self.play(EMPTY)
        self.driver.window.capture.return_value = self.frame
        self.driver.control.version = 2
        self.play(EMPTY)
        self.assertEqual(self.points(), [])

    def test_retry_limit(self):
        with self.assertRaisesRegex(RuntimeError, "确认能量用尽"):
            self.play(EMPTY, EMPTY, EMPTY, EMPTY)
        self.assertEqual(len(self.points()), 3)

    def test_boss_and_later_battles_use_after_setting(self):
        battle = Combat(self.driver, {})
        battle.before_boss()
        self.assertFalse(battle.boss_seen)
        battle.auto_mode = "NORMAL"
        with patch("hbr.spiral_combat.battle_auto", return_value=True):
            battle.poll(self.frame, 1)
        self.assertTrue(battle.boss_seen)
        battle.transition(56, 2)
        self.assertTrue(battle.boss_seen)
        self.cfg.spiral_energy_before = ENERGY_RETREAT
        self.cfg.spiral_energy_after = ENERGY_STOP
        self.assertIn("停在地图", self.play(EMPTY, FIELD, battle=battle))
        self.assertEqual(self.points(), [(640, 553)])
        with patch("hbr.spiral_entry.retreat") as retreat:
            self.play(EMPTY, FIELD)
            retreat.assert_called_once_with(self.driver)

    def cycle(self, action, progress):
        self.cfg.spiral_route.repeats = 2
        self.cfg.spiral_energy_before = action

        def frames(driver, trip):
            self.assertIsInstance(trip, Trip)
            trip.started = 0
            for view in (EMPTY, FIELD):
                yield 1, self.frame, view
            self.fail("能量处理后未停止当前局")

        with patch("hbr.spiral_cycle.enter"), patch("hbr.spiral_cycle.deploy", return_value=1), \
             patch("hbr.spiral_field.frames", frames), \
             patch("hbr.vision.recognize_line", return_value=("autooff", .99)):
            return execute(self.driver, {}, progress.append)

    @patch("hbr.spiral_cycle.retreat")
    def test_count_only_confirmed_retreats(self, retreat):
        progress = []
        retreat.side_effect = lambda _: self.assertEqual(len(progress), retreat.call_count)
        self.assertIn("已结算 2 局", self.cycle(ENERGY_RETREAT, progress))
        self.assertEqual(progress, [(0, 2, 0), (1, 2, 0), (2, 2, 0)])
        self.assertEqual(retreat.call_count, 2)

    @patch("hbr.spiral_cycle.retreat")
    def test_stop_on_map_does_not_complete_cycle(self, retreat):
        progress = []
        result = self.cycle(ENERGY_STOP, progress)
        self.assertIn("已结算 0 局，本局 1 战", result)
        self.assertEqual(progress, [(0, 2, 0)])
        retreat.assert_not_called()

    @patch("hbr.spiral_cycle.retreat", side_effect=RuntimeError("未返回选层页"))
    def test_failed_retreat_never_advances(self, retreat):
        progress = []
        with self.assertRaisesRegex(RuntimeError, "未返回选层页"):
            self.cycle(ENERGY_RETREAT, progress)
        self.assertEqual(progress, [(0, 2, 0)])
        retreat.assert_called_once_with(self.driver)

    def test_settings_roundtrip(self):
        with TemporaryDirectory() as tmp, patch.object(settings, "CONFIG", Path(tmp) / "test.json"):
            settings.CONFIG.write_text("{}", encoding="utf-8")
            self.assertEqual(Settings.load().spiral_energy_before, ENERGY_CONTINUE)
            self.cfg.spiral_energy_before = ENERGY_STOP
            self.cfg.spiral_energy_after = ENERGY_RETREAT
            self.cfg.save()
            cfg = Settings.load().validate({})
            self.assertEqual((cfg.spiral_energy_before, cfg.spiral_energy_after),
                             (ENERGY_STOP, ENERGY_RETREAT))
            cfg.spiral_energy_before = "未知"
            with self.assertRaisesRegex(ValueError, "能量"):
                cfg.validate({})
