"""OD 菜单状态容错：目标档位可用时不因高阶按钮瞬时未知而停止。"""

from unittest import TestCase
from unittest.mock import patch

import numpy as np

from hbr.overdrive import (
    AVAILABLE,
    CANCEL,
    CENTERS,
    DISABLED,
    ODMenu,
    UNKNOWN,
    selection_point,
)
from hbr.vision import Detector


class ODReadTests(TestCase):
    def test_target_level_available_with_unknown_higher_levels(self):
        menu = ODMenu((AVAILABLE, AVAILABLE, UNKNOWN))
        self.assertTrue(menu.available(1))
        self.assertTrue(menu.available(2))
        self.assertFalse(menu.available(3))
        with patch("hbr.overdrive.read_menu", return_value=menu):
            self.assertEqual(selection_point(object(), object(), 1), CENTERS[0])
            self.assertEqual(selection_point(object(), object(), 2), CENTERS[1])
            with self.assertRaisesRegex(RuntimeError, "OD3 不可选"):
                selection_point(object(), object(), 3)

    def test_unknown_indicator_does_not_mark_battle_as_blocked(self):
        detector = Detector.__new__(Detector)
        menu = ODMenu((AVAILABLE, AVAILABLE, UNKNOWN))
        with patch("hbr.overdrive.read_menu", return_value=menu):
            screen = detector.scan(np.zeros((720, 1280, 3), dtype=np.uint8), words=[])
        self.assertIsNone(screen.warning)
        self.assertNotIn("blocked", screen.hits)
        self.assertEqual(screen.get("od_menu"), CANCEL)
        self.assertEqual(screen.get("od_cancel"), CANCEL)

    def test_grey_low_level_does_not_make_higher_level_available(self):
        menu = ODMenu((DISABLED, AVAILABLE, AVAILABLE))
        self.assertFalse(menu.available(1))
        self.assertTrue(menu.available(2))
        self.assertFalse(menu.consistent)
