"""使用国服卡库验证单色结晶替换和一次性卡的发动、储备。"""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np

from hbr.settings import Settings, SPIRAL
from hbr.spiral_cards import (
    boss_swap,
    catalog,
    crystal_bonus,
    discard_slot,
    reserve_discard_slot,
)
from hbr.spiral_field import CONFIRM_TITLE_GUARD, Pickup, assist, still_visible
from hbr.spiral_field_screen import ACTIVE_X, CENTERS, REFRESH_X, Scene
from hbr.vision import Screen


def cards(*numbers):
    return tuple(313000000 + n for n in numbers)


class PickupTests(TestCase):
    def test_discard_unlisted_once_even_with_free_slots(self):
        offer = Scene("cards", cards(91, 92, 93), (False,) * 3)
        for active in ((), cards(8), cards(1, 2, 3, 8)):
            for priority in ([], cards(154)):
                pickup, send = Pickup(), Mock(return_value=True)
                pickup.choose(offer, priority, send, active)
                send.assert_not_called()
                for _ in range(3):
                    pickup.choose(offer, priority, send, active)
                send.assert_called_once()
                self.assertEqual(send.call_args.args[1], (1175, 67))
                self.assertTrue(pickup.abandoned)
                self.assertIsNone(pickup.selected)

    def test_refresh_every_slot_before_selecting_or_discarding(self):
        for last, point in [(96, (1175, 67)), (154, (CENTERS[2], 320))]:
            pickup, send = Pickup(), Mock(return_value=True)
            for i in range(4):
                batch = cards(94, 95, last)[:i] + cards(91, 92, 93)[i:]
                offer = Scene("cards", batch, (False,) * i + (True,) * (3 - i))
                pickup.choose(offer, cards(154), send)
            self.assertEqual([c.args[1] for c in send.call_args_list],
                             [(x, 156) for x in REFRESH_X])
            pickup.choose(offer, cards(154), send)
            self.assertEqual(send.call_args.args[1], point)

    def test_unknown_is_not_an_unlisted_card(self):
        pickup, send = Pickup(), Mock(return_value=True)
        offer = Scene("cards", (*cards(91, 92), None), (False,) * 3)
        for _ in range(6):
            pickup.choose(offer, cards(154), send)
        send.assert_not_called()

    def test_final_activation_retries_while_animation_hides_card_identity(self):
        pickup = Pickup()
        pickup.selected = cards(154)[0]
        pickup.discard_clicks = 2
        scene = Scene("confirm", (None,))
        send = Mock(side_effect=[False, True])
        pickup.confirm(scene, send)
        self.assertFalse(pickup.confirm_sent)
        pickup.confirm(scene, send)
        self.assertTrue(pickup.confirm_sent)
        self.assertTrue(pickup.activation_requested)
        self.assertEqual(send.call_args.args[1], (910, 454))
        self.assertIn("弃置后确认发动 · #154", send.call_args.args[0])
        pickup.confirm(scene, send)
        self.assertEqual(send.call_count, 2)

    def test_final_activation_rejects_a_different_confirmed_card(self):
        pickup = Pickup()
        pickup.selected = cards(154)[0]
        pickup.discard_clicks = 2
        send = Mock(return_value=True)
        with self.assertRaisesRegex(RuntimeError, "不一致"):
            pickup.confirm(Scene("confirm", cards(69)), send)
        send.assert_not_called()

    def test_confirm_guard_ignores_button_animation_but_checks_title(self):
        rng = np.random.default_rng(17)
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        frame[65:103, 480:800] = rng.integers(0, 256, (38, 320, 3), dtype=np.uint8)
        frame[426:479, 822:941] = rng.integers(0, 256, (53, 119, 3), dtype=np.uint8)
        latest = frame.copy()
        latest[426:479, 822:941] = rng.integers(
            0, 256, (53, 119, 3), dtype=np.uint8,
        )
        driver = SimpleNamespace(
            log=Mock(),
            window=Mock(capture=Mock(return_value=latest)),
            control=SimpleNamespace(version=1),
        )
        self.assertTrue(still_visible(driver, 1, frame, CONFIRM_TITLE_GUARD))
        self.assertFalse(still_visible(driver, 1, frame, (822, 426, 941, 479)))


class CrystalTests(TestCase):
    def test_weaker_active_crystal_loses_priority_for_this_replacement(self):
        priority = list(cards(93, 107, 90, 8, 154))
        original = priority.copy()
        for active, slot in ((cards(93, 107, 90, 8), 0), (cards(107, 8, 93, 90), 2)):
            self.assertEqual(discard_slot(priority, active, cards(154)[0]), slot)
            self.assertEqual(boss_swap(priority, active, cards(154)), (0, slot))
        self.assertEqual(priority, original)
        # 强卡已离开、同档、未命中列表时，不得借用这个规则。
        self.assertIsNone(discard_slot(cards(93, 90, 8, 70, 154), cards(93, 90, 8, 70), cards(154)[0]))
        self.assertIsNone(discard_slot(priority, cards(93, 107, 90, 8), cards(19)[0]))
        self.assertIsNone(discard_slot(cards(96, 105, 90, 8, 154), cards(96, 105, 90, 8), cards(154)[0]))

    def test_redundant_crystal_before_unlisted_or_lower_priority_card(self):
        active = cards(106, 92, 8, 90)
        self.assertEqual(discard_slot(cards(92, 106, 154), active, cards(154)[0]), 1)
        # 同色新卡仍先与最强卡比较，不能因已有弱卡而重复发动。
        self.assertIsNone(discard_slot(cards(97, 106, 92), active, cards(97)[0]))

    def test_catalog(self):
        self.assertIsNone(crystal_bonus(cards(90)[0]))
        for start, group, strength in (
            (91, "红蓝黄灰紫", 0), (96, "红蓝黄灰紫红蓝黄灰", 1),
            (105, "红蓝黄灰紫", 1), (110, "红蓝黄灰紫红蓝黄灰", 2),
        ):
            for number, color in enumerate(group, start):
                key, = cards(number)
                self.assertEqual(crystal_bonus(key), (color, strength), catalog()[key].effect)

    def test_stronger_replaces_same_color_even_with_reversed_priority(self):
        for old, new in ((91, 96), (92, 106), (106, 116), (93, 117), (104, 113), (95, 114)):
            with self.subTest(old=old, new=new):
                self.assertEqual(discard_slot(cards(old, new), cards(90, old, 3, 4),
                                              cards(new)[0]), 1)
                self.assertIsNone(discard_slot(cards(old, new), cards(90, new, 3, 4),
                                               cards(old)[0]))

    def test_equal_or_already_stronger_never_displaces_other_cards(self):
        for active in (cards(96, 90, 2, 3), cards(91, 110, 2, 3), cards(105, 90, 2, 3)):
            self.assertIsNone(discard_slot(cards(105, 91, 96, 110), active, cards(105)[0]))
        self.assertIsNone(discard_slot(cards(91), cards(91, 2, 3, 4), cards(110)[0]))

    def test_other_colors_and_all_color_keep_normal_priority(self):
        for old, new in ((90, 91), (110, 90), (110, 92)):
            self.assertEqual(discard_slot(cards(new, old, 1, 2), cards(old, 1, 2, 3),
                                          cards(new)[0]), 3)

    def test_preselect_skips_covered_only_when_full(self):
        offer = Scene("cards", cards(91, 92, 93), (False,) * 3)
        for full, index in ((True, 1), (False, 0)):
            pickup, send = Pickup(), Mock(return_value=True)
            for _ in range(2):
                pickup.choose(offer, cards(91, 92, 110), send, cards(110), full=full)
            self.assertEqual(send.call_args.args[1], (CENTERS[index], 320))

    def test_recheck_actual_slots_at_replace(self):
        priority = [list(cards(91, 110))]
        for old, new in ((91, 110), (110, 91)):
            pickup, send = Pickup(), Mock(return_value=True)
            confirm = Scene("confirm", cards(new))
            pickup.confirm(confirm, send)
            scene = Scene("replace", cards(1, 2, old, 90))
            pickup.replace(scene, priority, send)
            pickup.replace(scene, priority, send)
            pickup.confirm(confirm, send)
            points = [call.args[1] for call in send.call_args_list]
            if old == 91:
                self.assertEqual(points, [(910, 454)] + [(ACTIVE_X[2], 380)] * 2 + [(910, 454)])
            else:
                self.assertEqual(points, [(910, 454), (1210, 100), (360, 454)])


class ReserveReplacementTests(TestCase):
    def test_replace_weakest_only_when_incoming_is_stronger(self):
        reserve = cards(107, 90, 25, 23)
        priority = list(cards(24, 107, 90, 25, 23))
        self.assertEqual(
            reserve_discard_slot(priority, reserve, cards(24)[0]), 3,
        )
        priority = list(cards(107, 90, 25, 23, 24))
        self.assertIsNone(reserve_discard_slot(priority, reserve, cards(24)[0]))
        self.assertIsNone(
            reserve_discard_slot(list(cards(24, 107, 90, 25, 23)), reserve, cards(68)[0])
        )

    def test_equal_priority_requires_superior_card(self):
        reserve = cards(107, 90, 25, 23)
        priority = [
            cards(107)[0], cards(90)[0], cards(25)[0],
            [cards(23)[0], cards(24)[0]],
        ]
        self.assertEqual(
            reserve_discard_slot(priority, reserve, cards(24)[0]), 3,
        )
        self.assertIsNone(reserve_discard_slot(priority, reserve, cards(68)[0]))

    def test_dominated_reserve_card_is_discarded_first_within_same_rank(self):
        reserve = cards(107, 90, 23, 24)
        priority = [
            cards(68)[0], cards(107)[0], cards(90)[0],
            [cards(23)[0], cards(24)[0]],
        ]
        self.assertEqual(
            reserve_discard_slot(priority, reserve, cards(68)[0]), 2,
        )

    def test_pickup_double_clicks_reserve_card_or_declines_new_card(self):
        reserve = cards(107, 90, 25, 23)
        priority = list(cards(24, 107, 90, 25, 23))
        scene = Scene("reserve_replace", reserve, titles=("甲", "乙", "丙", "丁"))
        pickup, send = Pickup(), Mock(return_value=True)
        pickup.selected = cards(24)[0]
        for expected in ("1/2", "2/2"):
            pickup.discard_reserve(scene, priority, send)
            self.assertIn(expected, send.call_args.args[0])
            self.assertEqual(send.call_args.args[1], (ACTIVE_X[3], 380))
        pickup.discard_reserve(scene, priority, send)
        self.assertEqual(send.call_count, 2)

        pickup, send = Pickup(), Mock(return_value=True)
        pickup.selected = cards(24)[0]
        weak = list(cards(107, 90, 25, 23, 24))
        pickup.discard_reserve(scene, weak, send)
        send.assert_called_once()
        self.assertEqual(send.call_args.args[1], (1210, 100))
        self.assertTrue(pickup.reserve_declined)


class SingleUseTests(TestCase):
    def play(self, number, priority, *, reserve=True, active=None, mode="NORMAL", once=False):
        cfg = Settings(mode=SPIRAL, spiral_reserve_single_use=reserve,
                       spiral_card_priority=priority, spiral_mob_auto=mode)
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        frame[::2] = 255
        driver = SimpleNamespace(cfg=cfg, control=Mock(version=1), log=Mock(), window=Mock())
        driver.control.elapsed.return_value = 0
        driver.window.capture.return_value = frame
        confirm = Scene("confirm", cards(number))
        scenes = [confirm]
        if active:
            replace = Scene("replace", active)
            scenes.extend((replace, replace, confirm))
        frames = [(1, frame, Screen([], {})) for _ in scenes]
        with patch("hbr.spiral_field.frames", return_value=frames), \
             patch("hbr.spiral_field.read_scene", side_effect=scenes):
            assist(driver, once=once)
        return [c.args[0] for c in driver.window.click.call_args_list]

    def test_only_listed_single_use_cards_are_released(self):
        priority = [list(cards(18, 19)), *cards(154)]
        for n in (18, 19, 154):
            self.assertEqual(self.play(n, priority), [(360, 454)])
            self.assertEqual(self.play(n, priority, reserve=False), [(910, 454)])
        self.assertEqual(self.play(155, priority, reserve=False), [(360, 454)])
        self.assertEqual(self.play(8, priority), [(910, 454)])

    def test_full_zone_uses_regular_priority_and_can_return_to_reserve(self):
        active = cards(8, 107, 90, 70)
        self.assertEqual(self.play(154, [*active, *cards(154)], reserve=False, active=active),
                         [(910, 454), (1210, 100), (360, 454)])
        self.assertEqual(self.play(154, [*cards(154), *active], reserve=False, active=active),
                         [(910, 454), (ACTIVE_X[3], 380), (ACTIVE_X[3], 380), (910, 454)])

    def test_listed_single_use_replaces_covered_yellow_crystal(self):
        active = cards(8, 93, 107, 90)
        self.assertEqual(self.play(18, [*active, *cards(18)], reserve=False, active=active),
                         [(910, 454), (ACTIVE_X[1], 380), (ACTIVE_X[1], 380), (910, 454)])

    def test_full_auto_does_not_click_but_manual_pickup_uses_setting(self):
        self.assertEqual(self.play(154, cards(154), reserve=False, mode="FULL"), [])
        self.assertEqual(self.play(154, cards(154), reserve=False, mode="FULL", once=True),
                         [(910, 454)])


class ConfirmedCardWaitTests(TestCase):
    def play(self, pages, *, timeout=20, battle_timeout=300):
        cfg = Settings(
            mode=SPIRAL, timeout=timeout, battle_timeout=battle_timeout,
            spiral_card_priority=cards(2),
        )
        now = [0]
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        frame[::2] = 255
        driver = SimpleNamespace(
            cfg=cfg,
            control=SimpleNamespace(
                version=1, wait=lambda *_: None, elapsed=lambda: now[0]
            ),
            log=Mock(),
            window=Mock(),
        )
        driver.window.capture.return_value = frame

        def stream(driver, combat=None):
            for at, _ in pages:
                now[0] = at
                yield 1, frame, Screen([], {})

        scenes = [page for _, page in pages]
        with patch("hbr.spiral_field.frames", side_effect=stream), \
             patch("hbr.spiral_field.read_scene", side_effect=scenes):
            return assist(driver, once=True), driver

    def test_confirmed_card_waits_for_long_battle_transition_without_reclick(self):
        result, driver = self.play([
            (0, Scene("confirm", cards(2))),
            (25, Scene("unknown")),
            (50, Scene("field")),
        ])
        self.assertEqual(result, "增益卡处理完成")
        self.assertEqual(driver.window.click.call_count, 1)
        self.assertEqual(driver.window.click.call_args.args[0], (910, 454))
        self.assertTrue(any(
            "卡片确认已发送" in str(call.args[0]) and "最多等待 300 秒" in str(call.args[0])
            for call in driver.log.call_args_list
        ))

    @patch("hbr.spiral_field.save_card_error")
    def test_confirmed_card_still_stops_after_battle_wait_limit(self, save):
        with self.assertRaisesRegex(RuntimeError, "已确认卡片.*未重复点击"):
            self.play([
                (0, Scene("confirm", cards(2))),
                (301, Scene("unknown")),
            ])
        save.assert_called_once()
