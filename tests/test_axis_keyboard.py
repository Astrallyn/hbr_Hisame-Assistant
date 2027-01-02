"""离线核对战斗轴的按键、画面切换和输入隔离。"""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, call, patch

import cv2
import numpy as np

from hbr.axis_keyboard import portrait_focus, press_key
from hbr.axis_live import ActionTimeout, AxisLive, DirectionNotMoved, manual_command
from hbr.axis_plan import AxisStep
from hbr.feedback import ClickAttempts, MAX_ATTEMPTS, Recover
from hbr.overdrive import AVAILABLE, DISABLED, UNKNOWN, Badge, ODMenu
from hbr.party_read import SLOTS
from hbr.settings import AXIS_INPUTS, SPIRAL, Settings


def focused(slot):
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    cv2.ellipse(frame, SLOTS[slot], (78, 78) if slot < 3 else (63, 63),
                0, 245, 295, (255, 240, 255), 3)
    return frame


class Keys(TestCase):
    @patch("hbr.axis_keyboard.send_scan")
    @patch("hbr.axis_keyboard.pid_of", return_value=7)
    @patch("hbr.axis_keyboard.sleep", side_effect=RuntimeError("中断"))
    def test_background_only_posts_to_window_and_releases(self, sleep, pid, send):
        win = Mock(pid=7, hwnd=123)
        for key, vk, flags in (("Right", 0x27, 0x014D0001), ("3", 0x33, 0x00040001),
                               ("O", 0x4F, 0x00180001), ("Tab", 9, 0x000F0001)):
            win.reset_mock()
            with self.assertRaisesRegex(RuntimeError, "中断"):
                press_key(win, key, background=True)
            self.assertEqual(win.post.call_args_list, [
                call(0x100, vk, flags), call(0x101, vk, flags | 0xC0000000)])
            win.click.assert_not_called()
            win.focus_for_paging.assert_not_called()
        send.assert_not_called()

    @patch("hbr.axis_keyboard.pressed", return_value=0)
    @patch("hbr.axis_keyboard.foreground", return_value=4)
    @patch("hbr.axis_keyboard.send_scan")
    def test_foreground_requires_focus(self, send, foreground, pressed):
        with self.assertRaisesRegex(RuntimeError, "前台"):
            press_key(Mock(hwnd=3), "Space")
        send.assert_not_called()

    def test_shared_input_profile(self):
        self.assertIsNone(Settings().axis_key)
        self.assertEqual(
            AXIS_INPUTS,
            ("跟随输入方式", "前台键盘 · Enter", "前台键盘 · Space"),
        )
        for mode in AXIS_INPUTS[1:]:
            cfg = Settings(mode=SPIRAL, axis_input=mode)
            battle = cfg.for_spiral_battle("mob", {"name": "测试"})
            self.assertEqual(battle.axis_key, mode.split()[-1])
            self.assertTrue(battle.foreground_keys)
            self.assertTrue(battle.keyboard_only)
            self.assertFalse(cfg.keyboard_only)

    def test_legacy_background_keyboard_names_migrate(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory

        for legacy, current in (
            ("后台键盘 · Enter", "前台键盘 · Enter"),
            ("后台键盘 · Space", "前台键盘 · Space"),
        ):
            with self.subTest(legacy=legacy), TemporaryDirectory() as folder:
                path = Path(folder) / "settings.json"
                path.write_text(json.dumps({"axis_input": legacy}), encoding="utf-8")
                with patch("hbr.settings.CONFIG", path):
                    cfg = Settings.load()
                self.assertEqual(cfg.axis_input, current)
                self.assertEqual(cfg.axis_key, legacy.split("·")[-1].strip())
                self.assertTrue(cfg.foreground_keys)

    @patch("hbr.axis_keyboard.pid_of", return_value=7)
    @patch("hbr.axis_keyboard.sleep")
    @patch("hbr.axis_keyboard.foreground", return_value=42)
    @patch("hbr.axis_keyboard.send_scan")
    def test_strict_background_uses_paging_messages_even_when_focused(self, send, fg, sleep, pid):
        win = Mock(hwnd=42, pid=7)
        press_key(win, "Down", background=True)
        self.assertEqual(win.post.call_args_list, [
            call(0x100, 0x28, 0x01500001), call(0x101, 0x28, 0xC1500001)])
        sleep.assert_called_once_with(0.065)
        send.assert_not_called()
        fg.assert_not_called()
        win.focus_for_paging.assert_not_called()

    @patch("hbr.axis_keyboard.pressed", return_value=0)
    @patch("hbr.axis_keyboard.sleep")
    @patch("hbr.axis_keyboard.foreground", return_value=42)
    @patch("hbr.axis_keyboard.send_scan")
    def test_original_restore_mode_keeps_foreground_arrows(self, send, fg, sleep, pressed):
        win = Mock(hwnd=42)
        press_key(win, "Down", background=True, follow_focus=True)
        self.assertEqual(send.call_args_list, [
            call(0x50, False, extended=True), call(0x50, True, extended=True)])
        win.post.assert_not_called()

    def test_top_row_digits_for_all_input_paths(self):
        win = Mock(hwnd=42, pid=7)
        with patch("hbr.axis_keyboard.pid_of", return_value=7), \
             patch("hbr.axis_keyboard.foreground", return_value=42), \
             patch("hbr.axis_keyboard.pressed", return_value=0), \
             patch("hbr.axis_keyboard.sleep"), patch("hbr.axis_keyboard.send_scan") as send:
            for digit, scan in zip("123456", range(0x02, 0x08)):
                press_key(win, digit)
                self.assertEqual(send.call_args_list[-2:], [
                    call(scan, False, extended=False), call(scan, True, extended=False)])
                flags = 1 | (scan << 16)
                press_key(win, digit, background=True)
                self.assertEqual(win.post.call_args_list[-2:], [
                    call(0x100, ord(digit), flags),
                    call(0x101, ord(digit), flags | 0xC0000000)])

    def test_ring(self):
        for slot in range(6):
            self.assertEqual(portrait_focus(focused(slot)), slot)
        self.assertIsNone(portrait_focus(focused(0) | focused(2)))


class AxisKeys(TestCase):
    def setUp(self):
        driver = Mock(cfg=Settings(axis_doc={"team": {}}, axis_input="前台键盘 · Enter"))
        with patch("hbr.axis_live.BattleImages"):
            live = self.live = AxisLive(driver)
        live.version = live.control.version = 1
        live.order = (4, 2, 1, 3, 5, 6)
        live.step = AxisStep("skill", "测试", actor=1)
        live.wait = Mock()
        live.images.order.return_value = live.order
        live.window.click.side_effect = AssertionError("不应点击")
        live.window.prepare_click.side_effect = AssertionError("不应移动光标")
        live.capture = Mock(return_value=focused(2))
        live.command = Mock(return_value=live.capture())
        live.wait_party = Mock(return_value=live.capture())
        live.wait_frame = Mock()
        live.key = Mock()

    def use_keyboard_with_restore_input(self):
        # 全局键盘优先于原输入方式；前台键盘自行处理切回游戏前台。
        self.live.cfg = Settings(
            axis_doc={"team": {}},
            axis_input="前台键盘 · Enter",
            input_mode="后台点击复位",
        )

    def test_keyboard_scroll_retries_down_then_succeeds(self):
        live = self.live
        self.use_keyboard_with_restore_input()
        before, after = focused(0), focused(2)
        live.down = Mock(side_effect=[before, after])
        live.save_paging_failure = Mock()
        with patch("hbr.axis_live.similarity", return_value=1), \
             patch("hbr.axis_live.moved", side_effect=[False, True]):
            self.assertIs(live.scroll_skill(before, "目标"), after)
        self.assertEqual(live.down.call_count, 2)
        live.save_paging_failure.assert_not_called()

    def test_keyboard_scroll_stops_after_three_unconfirmed_downs(self):
        live = self.live
        self.use_keyboard_with_restore_input()
        frame = focused(0)
        live.down = Mock(return_value=frame)
        live.save_paging_failure = Mock()
        with patch("hbr.axis_live.similarity", return_value=1), \
             patch("hbr.axis_live.moved", return_value=False):
            with self.assertRaises(RuntimeError) as caught:
                live.scroll_skill(frame, "目标")
        self.assertNotIsInstance(caught.exception, Recover)
        self.assertIn(f"已发送 {MAX_ATTEMPTS} 次 Down", str(caught.exception))
        self.assertEqual(live.down.call_count, MAX_ATTEMPTS)
        live.save_paging_failure.assert_called_once_with(frame, frame, "目标")

    def test_mouse_restore_paging_keeps_focus_fallback(self):
        live = self.live
        live.confirm_key = None
        live.cfg = Settings(
            axis_doc={"team": {}},
            input_mode="后台点击复位",
        )
        live.window.hwnd = 42
        before, fresh = focused(0), focused(1)
        live.down = Mock(return_value=before)
        live.focus_for_paging = Mock(return_value=fresh)
        live.save_paging_failure = Mock()
        with patch("hbr.axis_live.similarity", return_value=1), \
             patch("hbr.axis_live.moved", side_effect=[False, True]), \
             patch("hbr.axis_live.foreground", return_value=7):
            self.assertIs(live.scroll_skill(before, "目标"), fresh)
        live.down.assert_called_once()
        live.focus_for_paging.assert_called_once_with()
        live.save_paging_failure.assert_not_called()

    def test_keyboard_panel_key_uses_key_method(self):
        live = self.live
        live.version = live.control.version = 1
        with patch("hbr.axis_live.press_key",
                   side_effect=AssertionError("键盘路径必须经 AxisLive.key")):
            live.panel_key()
        live.key.assert_called_once_with("Down")

    def test_missing_keyboard_skill_uses_scroll_path(self):
        live = self.live
        live.doc = {
            "team": {
                "members": [{
                    "slot": 1,
                    "character": "测试",
                    "skills": [
                        {"forms": [{"name": name}]}
                        for name in ("甲", "乙", "丙", "丁")
                    ],
                }]
            }
        }
        frame = focused(2)
        live.action_panel = Mock(return_value=frame)
        live.move_focus = Mock(side_effect=AssertionError("不可见技能应走翻页"))
        live.scroll_skill = Mock(return_value=frame)
        with patch("hbr.axis_live.locate", side_effect=[None, LookupError("结束")]), \
             patch("hbr.axis_live.similarity", return_value=1):
            with self.assertRaisesRegex(LookupError, "结束"):
                live.skill(AxisStep("skill", "测试", actor=1, name="丁"))
        live.scroll_skill.assert_called_once_with(frame, "丁")
        live.move_focus.assert_not_called()

    def test_default_action_opens_panel_before_choosing(self):
        live = self.live
        frame = focused(2)
        step = AxisStep("default", "测试", actor=1, front=live.order[:3])
        live.action_panel = Mock(return_value=frame)
        live.choose_default = Mock()
        live.default_action(step)
        live.action_panel.assert_called_once_with(step)
        live.choose_default.assert_called_once_with(step, frame)

    @patch("hbr.axis_live.manual_command", return_value=True)
    def test_ignored_number_stops_without_resending(self, command):
        live = self.live
        frame = np.random.default_rng(11).integers(0, 256, (720, 1280, 3), dtype=np.uint8)
        live.command.return_value = live.capture.return_value = frame
        with patch("hbr.axis_live.monotonic", return_value=1) as clock:
            live.open_panel(2)
            args = live.wait_party.call_args.kwargs
            retry = args["retry"]
            clock.return_value = 3
            retry(frame)
            retry(frame)
            live.key.assert_called_once_with("3")
            for _ in range(6):
                retry(frame)
            live.key.assert_called_once_with("3")
            self.assertIn("仍在原指令页", str(args["timeout_error"]()))

    def test_command_waits_for_page_and_party_without_turn_ocr(self):
        live = self.live
        del live.command
        frame = focused(2)
        live.wait_party = Mock(return_value=frame)
        with patch("hbr.axis_live.ocr_turn",
                   side_effect=AssertionError("执行战斗轴时不得识别 TURN")), \
             patch("hbr.axis_live.FirstTurnCheck",
                   side_effect=AssertionError("执行战斗轴时不得核对首回合")):
            self.assertIs(AxisLive.command(live, expected=live.order), frame)
        live.wait_party.assert_called_once_with(
            manual_command, live.order, retry=None, timeout=None,
        )

    def test_attack_timeout_stops_without_turn_ocr_or_resend(self):
        live = self.live
        frame = focused(2)
        step = AxisStep("attack", "测试", front=live.order[:3])
        live.command = Mock(return_value=frame)
        live.submit = Mock(side_effect=ActionTimeout("开始行动未确认", can_retry=True))
        with patch("hbr.axis_live.ocr_turn",
                   side_effect=AssertionError("提交超时后不得识别 TURN")):
            with self.assertRaises(ActionTimeout):
                live.attack(step)
        live.command.assert_called_once_with(expected=live.order)
        live.submit.assert_called_once()

    @patch("hbr.axis_live.manual_command", return_value=True)
    def test_no_retry_after_transition_or_party_change(self, command):
        live = self.live
        frame = np.random.default_rng(1).integers(0, 256, (720, 1280, 3), dtype=np.uint8)
        live.command.return_value = live.capture.return_value = frame
        for event in ("panel", "loading", "party", "pause", "turn"):
            live.key.reset_mock()
            live.images.order.return_value = live.order
            live.version = 1
            with patch("hbr.axis_live.monotonic", return_value=1) as clock:
                live.open_panel(2)
                retry = live.wait_party.call_args.kwargs["retry"]
                clock.return_value = 3
                if event == "panel":
                    with patch("hbr.axis_live.panel", return_value=True):
                        live.wait_party.call_args.args[0](focused(0))
                if event == "party":
                    live.images.order.return_value = None
                if event == "pause":
                    live.version += 1
                sample = frame.copy()
                if event == "turn":
                    sample[445:480] = 0
                retry(None if event == "loading" else sample)
                live.images.order.return_value = live.order
                for _ in range(5):
                    retry(frame)
                live.key.assert_called_once_with("3")

    def test_swap(self):
        live = self.live
        def command(*args, expected=None, **kw):
            if expected:
                live.order = expected
        live.wait_party.side_effect = lambda predicate, expected, **kw: (
            command(expected=expected) or live.capture())
        with patch("hbr.axis_live.panel", side_effect=[False, True]), \
             patch("hbr.axis_live.command_page", return_value=True), \
             patch("hbr.axis_live.read_menu", return_value=None):
            live.ready(AxisStep("ready", "测试", front=(4, 2, 6)))
        self.assertEqual(live.key.call_args_list, [call("3"), call("6")])

    def test_ally_from_current_caster_slot(self):
        live = self.live
        for slot, route, key in ((4, [3, 4], "Right"), (0, [1, 0], "Left"), (2, [], "")):
            live.key.reset_mock()
            live.wait_frame.side_effect = [focused(i) for i in route]
            live.aim_ally(focused(2), slot, lambda _: True)
            self.assertEqual(live.key.call_args_list, [call(key)] * len(route))

    def test_background_focus_move_retries_until_changed(self):
        live = self.live
        before, after = focused(0), focused(2)
        for direction in ("Up", "Down"):
            with self.subTest(direction=direction):
                live.key.reset_mock()
                live.wait = Mock()
                live.wait_frame = Mock(side_effect=[
                    DirectionNotMoved("未移动"), before,
                    DirectionNotMoved("未移动"), before, after,
                ])
                with patch("hbr.axis_live.scan_focus", return_value=1), \
                     patch("hbr.axis_live.panel", return_value=True), \
                     patch("hbr.axis_live.similarity", return_value=1), \
                     patch("hbr.axis_live.same_page", return_value=True):
                    self.assertIs(live.move_focus(before, direction), after)
                self.assertEqual(live.key.call_args_list, [call(direction)] * 3)

    def test_background_focus_move_accepts_fresh_change_without_resend(self):
        live = self.live
        before, after = focused(0), focused(2)
        live.wait_frame = Mock(side_effect=[DirectionNotMoved("未移动"), after])
        with patch("hbr.axis_live.scan_focus", side_effect=[1, 2]), \
             patch("hbr.axis_live.panel", return_value=True), \
             patch("hbr.axis_live.similarity", return_value=1):
            self.assertIs(live.move_focus(before, "Down"), after)
        live.key.assert_called_once_with("Down")

    def test_background_focus_move_stops_after_three_unchanged_attempts(self):
        live = self.live
        before = focused(0)
        live.wait_frame = Mock(side_effect=[
            DirectionNotMoved("未移动"), before,
            DirectionNotMoved("未移动"), before,
            DirectionNotMoved("未移动"), before,
        ])
        with patch("hbr.axis_live.scan_focus", return_value=1), \
             patch("hbr.axis_live.panel", return_value=True), \
             patch("hbr.axis_live.similarity", return_value=1), \
             patch("hbr.axis_live.same_page", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "已发送 3 次 Down"):
                live.move_focus(before, "Down")
        self.assertEqual(live.key.call_args_list, [call("Down")] * 3)

    def test_background_ally_move_retries_only_when_focus_stays(self):
        live = self.live
        live.wait_frame = Mock(side_effect=[
            DirectionNotMoved("未移动"), focused(2), focused(3), focused(4),
        ])
        live.aim_ally(focused(2), 4, lambda _: True)
        self.assertEqual(live.key.call_args_list, [call("Right")] * 3)

    def test_background_ally_move_stops_after_three_unchanged_attempts(self):
        live = self.live
        live.wait_frame = Mock(side_effect=[
            DirectionNotMoved("未移动"), focused(2),
            DirectionNotMoved("未移动"), focused(2),
            DirectionNotMoved("未移动"), focused(2),
        ])
        with self.assertRaisesRegex(RuntimeError, "已发送 3 次 Right"):
            live.aim_ally(focused(2), 4, lambda _: True)
        self.assertEqual(live.key.call_args_list, [call("Right")] * 3)

    def test_background_ally_move_does_not_retry_after_unexpected_focus(self):
        live = self.live
        live.wait_frame = Mock(side_effect=[DirectionNotMoved("未移动"), focused(4)])
        with self.assertRaisesRegex(RuntimeError, "不在原位或目标"):
            live.aim_ally(focused(2), 4, lambda _: True)
        live.key.assert_called_once_with("Right")

    def test_od_and_level(self):
        live = self.live
        with patch("hbr.axis_live.command_page", return_value=True), \
             patch("hbr.axis_live.badge", return_value=Badge(2, False)), \
             patch("hbr.axis_live.read_menu", return_value=None):
            live.pre(AxisStep("pre", "前置", level=2))
        menu = ODMenu((AVAILABLE, AVAILABLE, DISABLED))
        with patch("hbr.axis_live.read_menu", return_value=menu), \
             patch("hbr.overdrive.read_menu", return_value=menu):
            live.choose(AxisStep("choose", "选档", level=2))
            with self.assertRaisesRegex(RuntimeError, "不可选"):
                live.choose(AxisStep("choose", "选档", level=3))
        self.assertEqual(live.key.call_args_list, [call("O"), call("2")])

    def test_od_choose_ignores_unknown_higher_slot_for_requested_level(self):
        live = self.live
        menu = ODMenu((AVAILABLE, AVAILABLE, UNKNOWN))
        with patch("hbr.axis_live.read_menu", return_value=menu), \
             patch("hbr.overdrive.read_menu", return_value=menu):
            live.choose(AxisStep("choose", "选档", level=1))
        live.key.assert_called_once_with("1")

    def test_post_od(self):
        live = self.live
        live.control.version = 1
        live.capture.side_effect = [focused(2), focused(2)]
        tracker = SimpleNamespace(update=Mock(return_value=True), attempts=1, queued=False)
        with patch("hbr.axis_live.Reservation", return_value=tracker), \
             patch("hbr.axis_live.command_page", return_value=False), \
             patch("hbr.axis_live.read_menu", side_effect=[None, True]):
            live.reserve(focused(2), 1)
        live.key.assert_called_once_with("O")
        live.window.prepare_click.assert_not_called()

    def test_tab_only_after_focusing_skill_and_space_to_confirm(self):
        live = self.live
        live.confirm_key = "Space"
        live.doc = {"team": {"members": [dict(slot=1, character="测试", skills=[
            dict(forms=[dict(name="技能（冰）"), dict(name="技能（雷）")])])]}}
        before, selected, switched = focused(2), focused(2), focused(2)
        live.action_panel = Mock(return_value=before)
        live.move_focus = Mock(return_value=selected)
        live.images.visible_name.side_effect = lambda f, *a, **kw: (
            "技能（雷）" if f is switched else "技能（冰）")
        live.capture.side_effect = [selected, switched, switched]
        live.wait_frame.return_value = switched
        with patch("hbr.axis_live.panel", return_value=True), \
             patch("hbr.axis_live.template"), patch("hbr.axis_live.usable", return_value=True), \
             patch("hbr.axis_live.scan_focus", side_effect=lambda f: 0 if f is before else 1), \
             patch("hbr.axis_paging.skill_layout", return_value=(1, 124)), \
             patch("hbr.axis_live.switch_icon", return_value=(0.99, (1200, 200))):
            live.skill(AxisStep("skill", "测试", actor=1, name="技能（雷）"))
        live.move_focus.assert_called_once_with(before, "Down")
        self.assertEqual(live.key.call_args_list, [call("Tab"), call("Space")])

    def test_action_and_no_mouse_fallback(self):
        attempts = ClickAttempts()
        with patch("hbr.axis_live.manual_command", return_value=True):
            self.live.start_action(focused(2), attempts)
        self.assertEqual(attempts.sent, 1)
        self.live.key.assert_called_once_with("Enter")
        with self.assertRaisesRegex(RuntimeError, "禁止鼠标"):
            self.live.click((1, 1), attempts)


class KeyboardFocus(TestCase):
    def setUp(self):
        driver = Mock(cfg=Settings(axis_doc={"team": {}}, axis_input="前台键盘 · Enter"))
        with patch("hbr.axis_live.BattleImages"):
            self.live = AxisLive(driver)
        self.live.version = self.live.control.version = 1
        self.live.wait = Mock()
        self.live.window = Mock(hwnd=42, pid=7)

    def test_background_key_uses_foreground_scan_when_game_active(self):
        live = self.live
        with patch("hbr.axis_live.foreground", return_value=42), \
             patch("hbr.axis_live.press_key", return_value="前台扫描码") as press:
            live.key("3")
        live.window.focus_for_paging.assert_not_called()
        press.assert_called_once_with(
            live.window, "3", background=True, follow_focus=True,
        )

    def test_background_key_requests_game_focus_before_sending(self):
        live = self.live
        live.window.focus_for_paging.return_value = True
        with patch("hbr.axis_live.foreground", side_effect=[0, 42, 42]) as active, \
             patch("hbr.axis_live.press_key", return_value="前台扫描码") as press:
            live.key("Enter")
        live.window.focus_for_paging.assert_called_once_with()
        self.assertEqual(active.call_count, 3)
        press.assert_called_once_with(
            live.window, "Enter", background=True, follow_focus=True,
        )
        self.assertTrue(any(
            "已自动切回游戏" in call_.args[0] for call_ in live.log.call_args_list
        ))

    def test_background_key_stops_when_game_cannot_become_active(self):
        live = self.live
        live.window.focus_for_paging.return_value = False
        with patch("hbr.axis_live.foreground", return_value=0), \
             patch("hbr.axis_live.press_key") as press:
            with self.assertRaisesRegex(RuntimeError, "等待游戏前台超时"):
                live.key("Down")
        press.assert_not_called()
        live.window.check.assert_called()

    def test_background_key_waits_for_manual_game_focus(self):
        live = self.live
        live.window.focus_for_paging.return_value = False
        with patch("hbr.axis_live.foreground", side_effect=[0, 0, 0, 42, 42]), \
             patch("hbr.axis_live.press_key", return_value="前台扫描码") as press:
            live.key("3")
        self.assertGreaterEqual(live.wait.call_count, 3)
        self.assertTrue(any(
            "请切回游戏" in call_.args[0] for call_ in live.log.call_args_list
        ))
        press.assert_called_once_with(
            live.window, "3", background=True, follow_focus=True,
        )

    def test_background_key_stops_if_paused_while_focus_changes(self):
        live = self.live

        def focused():
            live.control.version = 2
            return True

        live.window.focus_for_paging.side_effect = focused
        with patch("hbr.axis_live.foreground", side_effect=[0, 42, 42]), \
             patch("hbr.axis_live.press_key") as press:
            with self.assertRaisesRegex(RuntimeError, "切回游戏期间发生暂停"):
                live.key("3")
        press.assert_not_called()
