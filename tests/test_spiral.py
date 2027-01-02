"""离线回归测试，不连接游戏、不发送输入。"""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

import numpy as np

from hbr import axis_store, settings
from hbr.catalog import CACHE, read_json, write_json
from hbr.settings import Settings, SPIRAL
from hbr.spiral_cards import boss_swap, catalog
from hbr.spiral_combat import Combat, battle_menu
from hbr.spiral_field_screen import Scene
from hbr.spiral_reserve import BossSwap, CENTERS
from hbr.spiral_active import ActiveCards
from hbr.spiral_cycle import Trip
from hbr.spiral_field import assist
from hbr.vision import Screen


class AxisTests(TestCase):
    def setUp(self):
        self.db = read_json(CACHE)["skills"]
        members = [dict(slot=i, character="其他", skills=[]) for i in range(1, 7)]
        members[1].update(character="手冢 咲", kishin=True, skills=[
            dict(skill="46041403", index=2, forms=[dict(name="凌空铁锤")])
        ])
        self.doc = axis_store.new_axis(dict(members=members))
        self.row = self.doc["turns"][0] = axis_store.blank([1, 2, 3])
        self.row["kishin"] = 2

    def test_kishin_and_skill(self):
        axis_store.set_move(self.row, 2, "46041403", "凌空铁锤")
        steps = axis_store.executable(self.doc, self.db)
        self.assertEqual(
            [s.kind for s in steps],
            ["ready", "change", "skill", "default", "default", "attack"],
        )
        self.assertIn("鬼神化", steps[1].label)
        self.assertEqual(self.row["changes"], [2])
        self.assertNotIn("kishin", self.row)
        self.assertEqual([s.actor for s in steps[1:3]], [2, 2])
        self.assertEqual([s.actor for s in steps[3:5]], [1, 3])
        self.assertTrue(all("通常攻击" in s.label for s in steps[3:5]))

    def test_every_default_action_is_explicit_before_attack(self):
        self.row.pop("kishin", None)
        self.doc["dual"] = True
        for actor in (1, 2, 3):
            axis_store.select_default(self.row, actor)
        self.row["enemies"] = {"1": 2}
        self.row["limiters"] = {"3": True}
        steps = axis_store.executable(self.doc, self.db)
        self.assertEqual(
            [s.kind for s in steps],
            ["ready", "default", "default", "default", "attack"],
        )
        defaults = steps[1:4]
        self.assertEqual([s.actor for s in defaults], [1, 2, 3])
        self.assertEqual((defaults[0].enemy, defaults[0].limiter), (2, None))
        self.assertEqual((defaults[1].enemy, defaults[1].limiter), (0, None))
        self.assertEqual((defaults[2].enemy, defaults[2].limiter), (0, True))
        self.assertTrue(all("通常攻击" in s.label for s in defaults))

    def test_od_bonus3_extra_skips_idle_members_only(self):
        self.doc["team"]["members"][0].update(character="瑞原 蓝娜", default="通常攻击")
        self.doc["team"]["members"][2].update(character="七濑 七海", default="指挥行动")
        self.row["od"] = "od3/Bonus1"
        for extra in (False, False, True, True):
            row = axis_store.blank([1, 2, 3])
            row["extra"] = extra
            axis_store.set_move(row, 2, name="凌空铁锤")
            self.doc["turns"].append(row)
        # 兼容显式 defaults 列表和无 defaults 的旧轴。
        row["defaults"] = [1, 3]
        steps = axis_store.executable(self.doc, self.db)
        regular = [s for s in steps if "T1 od3/Bonus3" in s.label]
        self.assertEqual([s.actor for s in regular if s.kind == "default"], [1, 3])
        bonus = [s for s in steps if "追加回合 od3/Bonus3" in s.label]
        self.assertEqual([s.kind for s in bonus], ["ready", "skill", "attack"] * 2)
        self.assertIn("瑞原 蓝娜、七濑 七海", bonus[-1].label)
        axis_store.select_default(row, 3, click=True)
        last = axis_store.executable(self.doc, self.db)[-4:]
        self.assertEqual([s.actor for s in last], [0, 2, 3, 0])
        self.assertIn("指挥行动", last[2].label)

    def test_skip_and_force_round_trip(self):
        self.doc.update(name="默认行动测试", dual=True)
        self.row.update(defaults=[1, 3], changes=[2], enemies={}, limiters={"2": False})
        self.row.pop("kishin")
        axis_store.set_move(self.row, 2, name="凌空铁锤")
        self.row["enemies"]["2"] = 1
        axis_store.select_default(self.row, 2, click=False)
        axis_store.select_default(self.row, 3, click=True)
        self.assertTrue(axis_store.use_preselection(self.row, 2))
        self.assertFalse(axis_store.has_controls(self.row, 2))
        with TemporaryDirectory() as folder:
            path = axis_store.save(self.doc, self.db, folder=Path(folder))
            doc = axis_store.decode(read_json(path), None, self.db)
        steps = axis_store.executable(doc, self.db)
        self.assertEqual([(s.kind, s.actor) for s in steps],
                         [("ready", 0), ("default", 1), ("default", 3), ("attack", 0)])
        axis_store.set_move(self.row, 2, name="凌空铁锤")
        self.assertNotIn("2", self.row["default_clicks"])
        axis_store.change_actor(self.doc, 0, 2, 4)
        self.assertNotIn("default_clicks", self.row)

    def test_extra_preserves_controls_and_side_skill(self):
        self.doc["dual"] = True
        row = axis_store.blank([1, 2, 3])
        row.update(extra=True, side_skill=1, limiters={"1": False}, changes=[2], enemies={"3": 2})
        self.doc["turns"].append(row)
        steps = [s for s in axis_store.executable(self.doc, self.db) if "追加回合" in s.label]
        self.assertEqual([s.kind for s in steps],
                         ["ready", "change", "side", "default", "default", "default", "attack"])
        self.assertIs(steps[3].limiter, False)
        self.assertEqual(steps[5].enemy, 2)

    def test_bad_default_clicks_rejected(self):
        for value in ([], {"4": False}, {"1": 1}, {"2": False}):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "默认行动"):
                self.row["default_clicks"] = value
                axis_store.executable(self.doc, self.db)

    def test_kishin_and_default_or_swap(self):
        axis_store.select_default(self.row, 2)
        axis_store.change_actor(self.doc, 0, 1, 3)
        self.assertEqual(axis_store.executable(self.doc, self.db)[1].actor, 2)
        axis_store.change_actor(self.doc, 0, 2, 4)
        self.assertNotIn("kishin", self.row)
        self.assertNotIn(2, self.row["changes"])

    def test_legacy_kishin_and_new_changes_run_once_before_alt(self):
        self.doc["team"]["members"][0]["character"] = "朝仓 可怜"
        self.row.update(form_targets={"1": 2}, changes=[2], side_skill=3)
        axis_store.set_move(self.row, 2, "46041403", "凌空铁锤")
        for _ in range(2):
            steps = axis_store.executable(self.doc, self.db)
            self.assertEqual([s.kind for s in steps],
                             ["ready", "change", "change", "side", "side", "side", "skill",
                              "default", "default", "attack"])
            self.assertEqual([s.actor for s in steps[1:3]], [1, 2])

    def test_wrong_actor(self):
        self.row["kishin"] = 1
        with self.assertRaisesRegex(ValueError, "鬼神化"):
            axis_store.validate(self.doc, self.db)

    @skipUnless(sys.platform == "win32", "Windows 战斗面板")
    def test_button_does_not_advance_row_number(self):
        from hbr.party_pages import scan_step
        from hbr.axis_paging import moved

        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        selected = frame.copy()
        selected[20:92, 500:739, 2] = 255
        with patch("hbr.vision.recognize_line", return_value=("鬼神化", .99)):
            self.assertTrue(moved(frame, selected))
        self.assertEqual(scan_step(frame, frame, selected, 0, -1), -1)
        self.assertEqual(scan_step(frame, selected, frame, 0, 1), 1)
        self.assertIsNone(scan_step(frame, frame, selected, 1, -1))

    @skipUnless(sys.platform == "win32", "Windows 战斗面板")
    def test_kishin_returns_to_command(self):
        from hbr.axis_live import AxisLive

        live = Mock(order=(1, 2, 3, 4, 5, 6), doc=self.doc)
        live.images.names = {2: "手冢 咲"}
        live.images.order.return_value = live.order
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        live.confirm_key = None
        live.open_panel.return_value = live.capture.return_value = frame
        step = axis_store.executable(self.doc, self.db)[1]
        live.step = step
        live.special_click.side_effect = lambda check: AxisLive.special_click(live, check)
        live.tezuka_form.side_effect = lambda *args: AxisLive.tezuka_form(live, *args)
        command = frame.copy()

        def wait(predicate, timeout, identity):
            current = command if live.click.called else frame
            self.assertTrue(predicate(current))
            self.assertIsNotNone(identity(current))
            return current

        live.wait_frame.side_effect = wait
        with patch("hbr.axis_live.panel", return_value=True), \
             patch("hbr.axis_live.manual_command", side_effect=lambda f: f is command), \
             patch("hbr.axis_live.ghost_turns", return_value=0), \
             patch("hbr.axis_special.ghost_turns", return_value=0):
            with self.assertRaisesRegex(RuntimeError, "未点击"):
                AxisLive.change_form(live, step)
            live.click.assert_not_called()
            frame[38:72, 590:700] = 255
            AxisLive.change_form(live, step)
        live.click.assert_called_once()
        self.assertEqual(live.click.call_args.args[0], (645, 57))
        live.panel_key.assert_not_called()
        self.assertEqual(live.wait_frame.call_args.args[1], 8)


class SettingsTests(TestCase):
    def test_upgrade_and_save(self):
        with TemporaryDirectory() as folder, patch.object(settings, "CONFIG", Path(folder) / "settings.json"):
            write_json(settings.CONFIG, dict(mode=SPIRAL, spiral_combat={"mob": {"strategy": "AUTO"}}))
            cfg = Settings.load()
            self.assertFalse(cfg.spiral_boss_swap)
            self.assertTrue(cfg.spiral_reserve_single_use)
            self.assertEqual(cfg.spiral_combat["mob"].auto_mode, "NORMAL")
            cfg.spiral_boss_swap = True
            cfg.spiral_reserve_single_use = False
            cfg.spiral_combat["boss"].auto_mode = "FULL"
            cfg.save()
            cfg = Settings.load().validate({})
            self.assertEqual(cfg.spiral_default("boss").description, "AUTO FULL")
            self.assertTrue(cfg.spiral_boss_swap)
            self.assertFalse(cfg.spiral_reserve_single_use)
            self.assertEqual(cfg.spiral_mob_auto, "NORMAL")
            cfg.spiral_combat["mob"].auto_mode = "OFF"
            with self.assertRaises(ValueError):
                cfg.validate({})


class AutoTests(TestCase):
    def setUp(self):
        self.clock = Mock(version=1)
        self.clock.elapsed.return_value = 0
        self.driver = SimpleNamespace(control=self.clock, window=Mock(), log=Mock(),
                                      cfg=Settings(mode=SPIRAL))
        self.battle = Combat(self.driver, {})
        self.frame = np.zeros((720, 1280, 3), dtype=np.uint8)

    def sync(self, now, active, mode):
        self.clock.elapsed.return_value = now
        return self.battle.sync_auto(self.frame, 1, active, mode, "测试")

    @patch("hbr.spiral_combat.battle_menu")
    def test_off_menu_on(self, menu):
        menu.return_value = {}
        self.assertFalse(self.sync(0, False, "FULL"))
        self.driver.window.click.assert_not_called()
        self.assertFalse(self.sync(.1, False, "FULL"))
        self.assertFalse(self.sync(.3, False, "FULL"))
        menu.return_value = {"NORMAL": (385, 42), "FULL": (500, 42)}
        self.assertFalse(self.sync(1, False, "FULL"))
        self.assertFalse(self.sync(1.1, False, "FULL"))
        self.assertFalse(self.sync(1.2, True, "FULL"))
        self.assertTrue(self.sync(1.3, True, "FULL"))
        # 一帧 OFF 不应把已开好的战斗 AUTO 反向关闭。
        menu.return_value = {}
        self.assertFalse(self.sync(2, False, "FULL"))
        self.assertTrue(self.sync(2.1, True, "FULL"))
        self.battle.returned_to_field()
        self.assertTrue(self.sync(5, True, "FULL"))
        self.assertFalse(self.sync(6, True, "NORMAL"))
        self.assertFalse(self.sync(6.1, True, "NORMAL"))
        self.assertFalse(self.sync(7, False, "NORMAL"))
        self.assertFalse(self.sync(7.1, False, "NORMAL"))
        menu.return_value = {"NORMAL": (385, 42), "FULL": (500, 42)}
        self.assertFalse(self.sync(8, False, "NORMAL"))
        self.assertFalse(self.sync(8.1, False, "NORMAL"))
        self.assertFalse(self.sync(8.2, True, "NORMAL"))
        self.assertTrue(self.sync(8.3, True, "NORMAL"))
        self.assertEqual([c.args[0] for c in self.driver.window.click.call_args_list],
                         [(251, 42), (500, 42), (251, 42), (251, 42), (385, 42)])

    def test_axis_disables_auto(self):
        self.assertFalse(self.sync(0, True, None))
        self.assertFalse(self.sync(.1, False, None))
        self.assertTrue(self.sync(.2, False, None))
        self.driver.window.click.assert_called_once_with((251, 42), hold=.1)

    @patch("hbr.spiral_combat.battle_auto", return_value=False)
    @patch("hbr.spiral_combat.battle_menu", return_value={})
    @patch("hbr.spiral_combat.auto_ready", side_effect=[False, True, False, True, True])
    def test_wait_for_two_ready_frames_before_opening_menu(self, *_):
        self.battle.armed = True
        for now in (0, .1, .2, .3, .4):
            self.driver.window.click.assert_not_called()
            self.clock.elapsed.return_value = now
            self.assertTrue(self.battle.poll(self.frame, 1))
        self.driver.window.click.assert_called_once_with((251, 42), hold=.1)

    def test_only_arm_swap_on_supply(self):
        self.battle.before_boss()
        self.assertIsNone(self.battle.boss_swap)
        self.driver.cfg.spiral_boss_swap = True
        self.battle.before_boss()
        self.assertIsInstance(self.battle.boss_swap, BossSwap)
        self.battle.transition(56, 5)
        self.assertIsNone(self.battle.boss_swap)

    @patch("hbr.spiral_combat.battle_menu")
    def test_pause_cancels_menu_click(self, menu):
        menu.return_value = {"NORMAL": (382, 42), "FULL": (495, 42)}
        self.clock.version = 2
        self.assertFalse(self.sync(1, False, "NORMAL"))
        self.driver.window.click.assert_not_called()

    @patch("hbr.spiral_combat.battle_menu")
    def test_failed_expand_is_bounded(self, menu):
        menu.return_value = {}
        for now in (0, .1, .5, 1, 1.1, 2, 2.5, 2.6, 4.5, 4.7):
            self.assertFalse(self.sync(now, False, "NORMAL"))
        with patch("hbr.spiral_combat.save_auto_error") as diagnostic:
            with self.assertRaisesRegex(RuntimeError, "展开"):
                self.sync(4.8, False, "NORMAL")
            diagnostic.assert_called_once()
        self.assertEqual(self.driver.window.click.call_count, 3)

    @patch("hbr.spiral_combat.recognize_line")
    def test_menu_requires_both_modes(self, read):
        read.side_effect = [("normal", .99), ("full", .99)]
        self.assertEqual(battle_menu(self.frame), {"NORMAL": (382, 42), "FULL": (495, 42)})
        read.side_effect = [("normal", .99), ("full", .32)]
        self.assertFalse(self.sync(0, False, "NORMAL"))
        self.driver.window.click.assert_not_called()


class SwapTests(TestCase):
    def test_drops_only(self):
        active = (313000003, 313000008, 313000090, 313000107)
        reserve = (313000023, 313000069, 313000153, 313000012)
        priority = [[313000107, 313000093], 313000090, 313000008, 313000003, 313000069]
        self.assertEqual(boss_swap(priority, active, reserve), (1, 2))
        self.assertIsNone(boss_swap(priority, reserve, active))

    def test_unknown_and_immediate(self):
        self.assertIsNone(boss_swap([], (None, 313000090), (None, 313000150, 313000093)))
        self.assertEqual(boss_swap([], (None, 313000130), (313000154,)), (0, 1))


class ReserveTests(TestCase):
    def setUp(self):
        self.driver = SimpleNamespace(cfg=Settings(mode=SPIRAL), control=Mock(version=1),
                                      window=Mock(), log=Mock())
        self.driver.control.elapsed.return_value = 0
        self.swap = BossSwap(self.driver, ActiveCards())
        self.active = (313000003, 313000008, 313000090, 313000107)
        self.driver.cfg.spiral_card_priority = [313000107, 313000090, 313000069]
        self.frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.frame[::2] = 255
        self.driver.window.capture.return_value = self.frame

    def show(self, scene, *words):
        return self.swap.handle(scene, self.frame, Screen([(t, (x, y), .99)
                                for t, x, y in words], {}), 1)

    def row(self, cards, reserve=False):
        y = 276 if reserve else 170
        words = [("附加效果卡列表", 640, 81), ("储备", 252, 276 if reserve else 544)]
        if not reserve:
            words.append(("发动中", 245, 170))
        for x, key in zip(CENTERS, cards):
            words.append((catalog()[key].effect, x, y + 260))
        self.show(Scene("unknown"), *words)

    def choose(self):
        self.show(Scene("field", auto="off"))
        self.row(self.active)
        self.row((313000023, 313000069), reserve=True)
        self.assertEqual(self.swap.incoming, 313000069)
        with patch("hbr.spiral_reserve.identify_card", return_value=(313000069, "")):
            self.show(Scene("unknown"), ("库存中", 640, 135), ("弃置", 391, 500), ("发动", 911, 499))
        self.driver.window.click.assert_called_with((910, 500))

    def test_replace_and_confirm(self):
        self.choose()
        for _ in range(3):
            self.show(Scene("replace", self.active))
        self.assertEqual(self.swap.discards, 2)
        self.assertEqual(self.driver.window.click.call_count, 6)
        self.driver.window.click.assert_called_with((784, 380))
        self.row((313000003, 313000008, 313000107, 313000069))
        self.assertEqual(self.swap.count, 1)
        self.assertIn(313000069, self.swap.cards.ids)
        self.assertNotIn(313000090, self.swap.cards.ids)
        self.row((313000093,), reserve=True)
        self.assertTrue(self.show(Scene("field", auto="off")))
        for _ in range(2):
            self.swap.cards.observe(Scene("field", auto="on"), None)
        self.assertIn(313000069, self.swap.cards.ids)

    def test_mismatch_stops_discard(self):
        self.choose()
        self.show(Scene("replace", (None, *self.active[1:])))
        self.assertEqual(self.swap.discards, 0)
        with self.assertRaisesRegex(RuntimeError, "停止弃置"):
            self.show(Scene("replace", tuple(reversed(self.active))))
        self.assertEqual(self.swap.discards, 0)

    def test_no_reserve(self):
        self.show(Scene("field", auto="off"))
        self.show(Scene("unknown"), ("附加效果卡列表", 640, 81), ("发动中", 242, 170),
                  (catalog()[313000107].effect, 302, 430), ("没有储备中的卡片", 630, 607))
        self.driver.window.click.assert_called_with((1150, 81))
        self.assertTrue(self.show(Scene("field", auto="off")))

    def test_verify_last_reserve_when_icon_merges_into_active_heading(self):
        self.swap.stage = "核对发动结果"
        self.swap.count = 1
        self.swap.active = (313000008, 313000003, 313000107, 313000069)
        self.swap.incoming = 313000023
        self.swap.scrolls = 4
        # 实机画面：最后一张储备卡发动后，左侧闪光图标被读成「本」。
        words = [
            ("附加效果卡列表", 641, 81), ("本发动中", 245, 170),
            ("这是已设为发动中的卡片", 980, 169), ("储备", 252, 545),
            ("没有储备中的卡片", 631, 606),
            ("敌方雷属性抗性降低", 301, 429), ("200%", 302, 451),
            ("敌方雷属性抗性降低", 527, 430), ("100%", 527, 451),
            ("暴击率与暴击伤害", 752, 430), ("+100%", 752, 450),
        ]
        # 即便储备区显示为空，也要确认新卡已出现在发动区。
        self.show(Scene("unknown"), *words)
        self.driver.window.click.assert_not_called()
        self.assertEqual(self.swap.count, 1)
        self.show(Scene("unknown"), *words, ("技能攻击力+100%", 977, 440))
        self.driver.window.scroll.assert_not_called()
        self.driver.window.click.assert_called_once_with((1150, 81))
        self.assertEqual(self.swap.count, 2)
        self.assertEqual(self.swap.cards.ids, {313000008, 313000003, 313000069, 313000023})
        self.assertTrue(self.show(Scene("field", auto="off")))

    @patch("hbr.spiral_reserve.recognize_line", return_value=("发动中", .99))
    def test_recheck_heading_without_icon(self, read):
        self.show(Scene("unknown"), ("附加效果卡列表", 641, 81),
                  ("本发动中", 245, 170), ("这是储备中的卡片", 1007, 545),
                  (catalog()[313000107].effect, 302, 430))
        self.assertEqual(read.call_args.args[0].shape, (32, 88, 3))
        self.assertEqual(self.swap.stage, "读取储备卡")
        self.driver.window.click.assert_called_once_with((1121, 614))

    @patch("hbr.spiral_reserve.recognize_line", return_value=("发动中", .70))
    def test_missing_active_heading_at_top_does_not_scroll(self, read):
        words = [("附加效果卡列表", 641, 81), ("储备", 252, 545),
                 ("这是已设为发动中的卡片", 640, 430)]
        for _ in range(2):
            self.show(Scene("unknown"), *words)
        with self.assertRaisesRegex(RuntimeError, "未能识别「发动中」"):
            self.show(Scene("unknown"), *words)
        self.assertEqual(read.call_count, 3)
        self.driver.window.scroll.assert_not_called()
        self.driver.window.click.assert_not_called()

    def test_real_bottom_still_scrolls_back_to_active(self):
        self.swap.stage = "核对发动结果"
        self.show(Scene("unknown"), ("附加效果卡列表", 641, 81),
                  ("这是储备中的卡片", 1008, 277))
        self.driver.window.click.assert_called_once_with((1121, 160))

    def test_resume_after_supply(self):
        for cycle, mode in ((False, "NORMAL"), (True, "FULL")):
            with self.subTest(cycle=cycle, mode=mode):
                d = self.driver
                d.window.click.reset_mock()
                d.cfg.spiral_mob_auto = mode
                d.cfg.spiral_boss_swap = True
                combat = Trip(d, {}, None) if cycle else Combat(d, {})
                off = Scene("field", auto="off")
                scenes = [Scene("supply"), off, Scene("unknown"), off, off,
                          Scene("field", auto="menu"), Scene("field", auto="on")]
                inventory = Screen([("附加效果卡列表", (641, 81), .99),
                                    ("发动中", (245, 170), .99),
                                    ("没有储备中的卡片", (640, 606), .99)], {})
                frames = [(1, self.frame, inventory if i == 2 else Screen([], {}))
                          for i in range(len(scenes))]
                with patch("hbr.spiral_field.frames", return_value=iter(frames)), \
                     patch("hbr.spiral_field.read_scene", side_effect=scenes), \
                     patch("hbr.vision.recognize_line", side_effect=[("autooff", .99)] * 2 + [("autoon", .99)]):
                    assist(d, combat=combat, handle_scene=combat.handle if cycle else None)
                self.assertIsNone(combat.boss_swap)
                self.assertTrue(combat.route_verified)
                points = [call.args[0] for call in d.window.click.call_args_list]
                self.assertEqual(points, [(720, 259), (158, 106), (1150, 81),
                                          (464, 55), (711 if cycle else 596, 55)])
