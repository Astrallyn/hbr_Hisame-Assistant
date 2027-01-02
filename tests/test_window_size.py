"""窗口容差和标准像素映射。所有输入都替换为模拟函数，不操作桌面。"""

from itertools import product
import sys
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

import numpy as np


@skipUnless(sys.platform == "win32", "Win32 窗口适配器")
class WindowSizeTests(TestCase):
    def test_cancel_stale_click_after_positioning_does_not_use_attempt(self):
        from hbr.background import BackgroundWindow
        from hbr.feedback import ClickAttempts
        from hbr.foreground import ForegroundWindow
        from hbr.window import GameWindow

        point = (1078, 90)
        for cls in (GameWindow, BackgroundWindow, ForegroundWindow):
            with self.subTest(cls=cls):
                win = cls.__new__(cls)
                win.check = win.ready = Mock(return_value=(1280, 720))
                win.restore = False
                win.post, win.activate, win.press = Mock(), Mock(), Mock()
                win.prepare_click, win.check_target, win.click_prepared = Mock(), Mock(), Mock()

                def stale():
                    if cls is ForegroundWindow:
                        win.prepare_click.assert_called_once_with(point)
                        self.assertTrue(win.check_target.called)
                    elif cls is BackgroundWindow:
                        win.activate.assert_called_once()
                    return False

                attempts = ClickAttempts()
                with patch("hbr.foreground.sleep"):
                    self.assertFalse(attempts.send(win, point, Mock(), verify=stale))
                self.assertEqual(attempts.sent, 0)
                self.assertTrue(all(c.args[0] == 0x200 for c in win.post.call_args_list))
                win.press.assert_not_called()
                win.click_prepared.assert_not_called()

    def test_pixel_and_click_mapping_match_every_row_and_column(self):
        from hbr.window import SIZE, client_point, compatible_size, normalize_frame

        for width, height in product((1279, 1280, 1281), (719, 720, 721)):
            size = width, height
            with self.subTest(size=size):
                self.assertTrue(compatible_size(size))
                source = np.arange(width * height, dtype=np.float32).reshape(height, width)
                result = normalize_frame(source)
                self.assertEqual(result.shape, SIZE[::-1])
                if size == SIZE:
                    self.assertIs(result, source)
                xs = [client_point((x, 0), size)[0] for x in range(1280)]
                ys = [client_point((0, y), size)[1] for y in range(720)]
                self.assertEqual((xs[0], ys[0]), (0, 0))
                self.assertEqual((xs[-1], ys[-1]), (width - 1, height - 1))
                self.assertLessEqual(max(abs(x - i) for i, x in enumerate(xs)), 1)
                self.assertLessEqual(max(abs(y - i) for i, y in enumerate(ys)), 1)
                np.testing.assert_array_equal(result, source[np.ix_(ys, xs)])

    def test_outside_tolerance_and_coordinate_bounds(self):
        from hbr.window import SIZE, client_point, compatible_size, normalize_frame

        for size in (None, (1278, 720), (1282, 720), (1280, 718), (1280, 722)):
            self.assertFalse(compatible_size(size))
        with self.assertRaisesRegex(ValueError, "1278×720"):
            normalize_frame(np.zeros((720, 1278, 3), np.uint8))
        for xy in ((-1, 2), (1, -1), (1280, 719), (1279, 720)):
            with self.assertRaises(ValueError):
                client_point(xy, SIZE)

    @patch("hbr.window._visible_windows")
    def test_window_filter_and_error_messages(self, visible_windows):
        from hbr.window import GameWindow, windows

        visible_windows.return_value = [(1, "HBR", (1280, 722), False)]
        self.assertEqual(windows(), [])
        with self.assertRaisesRegex(RuntimeError, "1280×722"):
            GameWindow("HBR")
        with self.assertRaisesRegex(RuntimeError, "未找到"):
            GameWindow("Other")
        visible_windows.return_value += [
            (2, "HBR", (1279, 719), False), (3, "HBR", (1281, 721), False),
            (4, "HBR", (1280, 720), True),
        ]
        self.assertEqual(windows(), [(2, "HBR"), (3, "HBR")])
        with self.assertRaisesRegex(RuntimeError, "1279×719.*1281×721.*2 个"):
            GameWindow("HBR")

    def test_front_capture_uses_only_actual_client(self):
        from PIL import Image
        from hbr.window import GameWindow

        win = GameWindow.__new__(GameWindow)
        win.hwnd = 9
        win.check = Mock(return_value=(1279, 719))
        with patch("hbr.window.foreground", return_value=9), \
             patch("hbr.window.to_screen", return_value=True), \
             patch("PIL.ImageGrab.grab", return_value=Image.new("RGB", (1279, 719), "red")) as grab:
            frame = win.visible_frame()
            grab.assert_called_once_with(bbox=(0, 0, 1279, 719), all_screens=True)
            self.assertEqual(frame.shape, (720, 1280, 3))
            self.assertEqual(frame[-1, -1].tolist(), [0, 0, 255])
            win.check.side_effect = [(1279, 719), (1280, 720)]
            with self.assertRaisesRegex(RuntimeError, "1279×719.*1280×720"):
                win.visible_frame()

    @patch("hbr.background.pid_of", return_value=123)
    @patch("hbr.window.pid_of", return_value=123)
    @patch("hbr.window.to_screen", return_value=True)
    def test_background_click_and_scroll(self, *_):
        from hbr.window import GameWindow
        from hbr.background import BackgroundWindow

        for cls in (GameWindow, BackgroundWindow):
            win = cls.__new__(cls)
            win.hwnd, win.pid, win.restore = 9, 123, False
            win.check = Mock(return_value=(1279, 719))
            win.post, win.activate, win.stop = Mock(), Mock(), Mock(return_value=False)
            point = (718 << 16) | 1278
            win.click((1279, 719), hold=0)
            self.assertEqual([c.args[2] for c in win.post.call_args_list], [point] * 3)
            win.post.reset_mock()
            win.scroll((1279, 719), -1)
            self.assertEqual(win.post.call_args.args, (0x20A, 0xff880000, point))

    def test_restore_cursor_uses_same_point_as_window_message(self):
        from hbr.background import BackgroundWindow

        win = BackgroundWindow.__new__(BackgroundWindow)
        win.hwnd, win.restore = 9, True
        win.ready = Mock(return_value=(1281, 721))
        win.press, win.activate = Mock(), Mock()
        with patch("hbr.background.manual_input", return_value=False), \
             patch("hbr.background.target_point", side_effect=lambda hwnd, xy: xy), \
             patch("hbr.background.cursor", side_effect=[(10, 10), (911, 455), (911, 455), (10, 10)]), \
             patch("hbr.background.move") as move:
            win.click((910, 454))
        self.assertEqual([c.args[0] for c in move.call_args_list], [(911, 455), (10, 10)])
        self.assertEqual(win.press.call_args.args[0], (455 << 16) | 911)

    def test_prepared_foreground_click_rechecks_mapped_position(self):
        from hbr.foreground import ForegroundWindow

        win = ForegroundWindow.__new__(ForegroundWindow)
        win.hwnd = 9
        win.ensure_active = Mock(return_value=(1279, 719))

        def cursor(ptr):
            ptr._obj.x, ptr._obj.y = 909, 453
            return True

        with patch("hbr.foreground.to_screen", return_value=True), \
             patch("hbr.foreground.window_at", return_value=9), \
             patch("hbr.foreground.position", side_effect=cursor), \
             patch("hbr.foreground.pressed", return_value=0), \
             patch("hbr.foreground.metric", side_effect=[0, 1920, 0, 1080]), \
             patch("hbr.foreground.mouse_event") as event:
            pt = win.prepare_click((910, 454))
            self.assertEqual((pt.x, pt.y), (909, 453))
            win.check_target((910, 454), pt)
            win.ensure_active.return_value = (1280, 720)
            with self.assertRaisesRegex(RuntimeError, "位置变化"):
                win.click_prepared((910, 454), pt)
            self.assertEqual(event.call_count, 1)
