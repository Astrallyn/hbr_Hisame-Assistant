"""梦幻螺旋 BOSS 高级轴：识别、单体/双体约束与运行时覆盖。"""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np

from hbr import axis_store as store
from hbr import settings as settings_module
from hbr.settings import SPIRAL, Settings
from hbr.spiral_bosses import BOSSES, identify_boss
from hbr.spiral_combat import Combat
from hbr.spiral_order import SpiralOrder


def axis(name, *, dual=False):
    members = [dict(slot=i, character="其他", skills=[]) for i in range(1, 7)]
    doc = store.new_axis(dict(members=members))
    row = doc["turns"][0] = store.blank([1, 2, 3])
    for actor in (1, 2, 3):
        store.select_default(row, actor)
    doc.update(name=name, updated="2027-01-02", dual=dual)
    return doc


class BossIdentityTests(TestCase):
    def test_initial_boss_set_and_dual_flags(self):
        self.assertEqual(
            {key: (spec["name"], spec["dual"]) for key, spec in BOSSES.items()},
            {
                "thunder_slug": ("雷霆蛞蝓", False),
                "ivory_spider": ("象牙异蛛", True),
                "sensor_tentacle": ("感应触须", False),
                "right_muscle": ("正之右肌·空无Y", True),
            },
        )

    @patch("hbr.vision.recognize_line")
    def test_identifies_known_names_only_with_confidence(self, read):
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        read.return_value = ("正之右肌空无y", 0.99)
        self.assertEqual(identify_boss(frame), "right_muscle")
        read.return_value = ("象牙异蛛", 0.99)
        self.assertEqual(identify_boss(frame), "ivory_spider")
        read.return_value = ("未知BOSS", 0.99)
        self.assertIsNone(identify_boss(frame))
        read.return_value = ("雷霆蛞蝓", 0.4)
        self.assertIsNone(identify_boss(frame))


class BossOrderTests(TestCase):
    def test_advanced_toggle_and_dual_axis_constraint(self):
        single, dual = axis("单体"), axis("双体", dual=True)
        order = SpiralOrder(
            boss_advanced=False, boss_axes={"thunder_slug": single},
        )
        order.validate({})
        self.assertIsNone(order.boss_axis_for("thunder_slug"))
        order.boss_advanced = True
        self.assertEqual(order.boss_axis_for("thunder_slug"), single)
        order.boss_axes = {"ivory_spider": single}
        with self.assertRaisesRegex(ValueError, "双体"):
            order.validate({})
        order.boss_axes = {"right_muscle": dual}
        order.validate({})
        order.boss_axes = {"unknown": single}
        with self.assertRaisesRegex(ValueError, "未知"):
            order.validate({})

    def test_combat_uses_configured_axis_for_matching_boss(self):
        doc = axis("象牙异蛛专用", dual=True)
        order = SpiralOrder(
            boss_advanced=True, boss_axes={"ivory_spider": doc},
        )
        clock = Mock(version=1, elapsed=Mock(return_value=0))
        driver = SimpleNamespace(
            control=clock, window=Mock(), log=Mock(),
            cfg=Settings(mode=SPIRAL, spiral_order=order),
        )
        battle = Combat(driver, {})
        battle.armed = battle.supply_seen = True
        with patch("hbr.spiral_combat.floor_transition", return_value=None), \
             patch("hbr.spiral_combat.battle_auto", return_value=True), \
             patch("hbr.spiral_combat.identify_boss", return_value="ivory_spider"), \
             patch.object(battle, "sync_auto", return_value=False):
            self.assertTrue(battle.poll(np.zeros((720, 1280, 3), dtype=np.uint8), 1))
        self.assertIs(battle.override, doc)
        self.assertTrue(battle.chosen)
        self.assertTrue(any("象牙异蛛专用" in call.args[0]
                            for call in driver.log.call_args_list))

    def test_boss_axes_round_trip_in_settings(self):
        doc = axis("感应触须专用", dual=False)
        order = SpiralOrder(
            boss_advanced=True, boss_axes={"sensor_tentacle": doc},
        )
        with TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            with patch.object(settings_module, "CONFIG", path):
                Settings(mode=SPIRAL, spiral_order=order).validate({})
                Settings(mode=SPIRAL, spiral_order=order).save()
                loaded = Settings.load()
        self.assertTrue(loaded.spiral_order.boss_advanced)
        self.assertEqual(
            loaded.spiral_order.boss_axes["sensor_tentacle"]["name"],
            "感应触须专用",
        )
