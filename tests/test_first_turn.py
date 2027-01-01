"""螺旋首回合的手部遮挡、双位数保护和连续帧核对。"""

import sys
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

import numpy as np


@skipUnless(sys.platform == "win32", "Windows 战斗指令页")
class FirstTurnTests(TestCase):
    def setUp(self):
        self.frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.frame[454, 157:160] = 229
        self.frame[455:468, 161:163] = 229
        self.frame[454:461, 172] = 224
        self.control = Mock(version=1)
        self.control.elapsed.return_value = 0

    def test_real_turn_diagnostic(self):
        from pathlib import Path
        import cv2
        from hbr.axis_live import ocr_turn

        # save_turn_failure 拼接两块画面，下半部是回合数字所在的区域。
        path = Path(__file__).parent / "fixtures" / "spiral_turn.png"
        regions = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        frame = np.zeros_like(self.frame)
        frame[415:505, 20:260] = regions[90:]
        self.assertEqual(ocr_turn(frame), 1)

    @patch("hbr.axis_live.recognize_line")
    def test_glove_beside_one(self, read):
        from hbr.axis_live import FirstTurnCheck

        read.side_effect = [
            ("turn1y", .91), ("turn1", .99), ("1", .98),
            ("turn1", .99), ("turn1", .99), ("1", .98),
        ]
        check = FirstTurnCheck()
        self.assertFalse(check.confirm(self.frame, self.control, 1, Mock()))
        self.assertTrue(check.confirm(self.frame, self.control, 1, Mock()))
        self.assertEqual(check.readings, ["T1", "T1"])

    @patch("hbr.axis_live.recognize_line")
    def test_second_digit_or_missing_stroke_disables_tight_crop(self, read):
        from hbr.axis_live import single_turn_one

        second = self.frame.copy()
        second[453:469, 176:178] = 229
        self.assertFalse(single_turn_one(second))
        self.frame[458:464, 161:163] = 0
        self.assertFalse(single_turn_one(self.frame))
        read.assert_not_called()

    @patch("hbr.axis_live.recognize_line")
    def test_short_reads_must_agree(self, read):
        from hbr.axis_live import single_turn_one

        for result in (("1", .80), ("2", .99), ("10", .99)):
            read.side_effect = [("turn1", .99), result]
            self.assertFalse(single_turn_one(self.frame))

    @patch("hbr.axis_live.save_turn_failure")
    @patch("hbr.axis_live.recognize_line")
    def test_two_digit_turn_cannot_start_axis(self, read, save):
        from hbr.axis_live import FirstTurnCheck

        for turn in range(10, 20):
            check = FirstTurnCheck()
            read.side_effect = [(f"turn{turn}", .99), (str(turn), .99)] * 2
            self.assertFalse(check.confirm(self.frame, self.control, 1, Mock()))
            with self.assertRaisesRegex(RuntimeError, f"T{turn}，无法从 T1 开始"):
                check.confirm(self.frame, self.control, 1, Mock())

    @patch("hbr.axis_live.turn_from_crop", return_value=None)
    @patch("hbr.axis_live.ocr_turn", side_effect=[1, None, 1, 1, 1])
    def test_unknown_or_pause_breaks_sequence(self, *_):
        from hbr.axis_live import FirstTurnCheck

        check = FirstTurnCheck()
        for _ in range(3):
            self.assertFalse(check.confirm(self.frame, self.control, 1, Mock()))
        self.control.version = 2
        self.assertFalse(check.confirm(self.frame, self.control, 2, Mock()))
        self.assertTrue(check.confirm(self.frame, self.control, 2, Mock()))
