"""自定义路线记战只跟随已确认的战斗与结算，不连接游戏。"""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from hbr.app import App
from hbr.settings import Settings, SPIRAL
from hbr.spiral_counter import RouteCounter
from hbr.spiral_cycle import execute
from hbr.spiral_route import Leg, Route


class CounterTests(TestCase):
    def setUp(self):
        self.cfg = Settings(mode=SPIRAL)
        self.cfg.spiral_route = Route(enabled=True, legs=[
            Leg(1, True, 1, "5"), Leg(2, False, 0, "2"),
        ])
        self.counter = RouteCounter(None)
        for field in ("window", "state", "rows", "bar", "summary", "current"):
            setattr(self.counter, field, Mock())
        self.counter.rows.get_children.return_value = ()

    @patch("hbr.spiral_cycle.confirmation", return_value="确认")
    @patch("hbr.app.messagebox.askokcancel")
    def test_only_confirmed_custom_cycle_opens(self, confirm, _):
        app = Mock(control=None, busy=False, confirming=False, data={"skills": {}})
        app.snapshot.return_value = self.cfg
        start = app.spiral_page.counter.start
        confirm.return_value = False
        App.start_spiral(app, "cycle")
        confirm.return_value = True
        App.start_spiral(app, "enter")
        self.cfg.spiral_route.enabled = False
        App.start_spiral(app, "cycle")
        start.assert_not_called()
        self.cfg.spiral_route.enabled = True
        App.start_spiral(app, "cycle")
        start.assert_called_once_with(self.cfg.spiral_route.legs)

    @patch("hbr.spiral_cycle.enter")
    @patch("hbr.spiral_cycle.deploy", side_effect=[5, 2])
    def test_each_battle_once_and_multiplier_ignored(self, *_):
        counter = self.counter
        counter.start(self.cfg.spiral_route.legs)
        driver = SimpleNamespace(cfg=self.cfg, control=Mock(), log=Mock())
        driver.control.elapsed.return_value = 1
        events = []

        def progress(pair):
            events.append(pair)
            counter.update(pair[0], pair[2])

        def assist(driver, skills, combat, handle_scene):
            for n in range(combat.total):
                combat.check_battle(n + 1 == combat.boss)
                combat.started = 0
                combat.field_seen("返回迷宫")
                combat.returned_to_field()

        with patch("hbr.spiral_cycle.assist", assist):
            execute(driver, {}, progress)
        counter.finish()
        self.assertEqual(events, [
            (0, 2, 0), (0, 2, 1), (0, 2, 2), (0, 2, 3),
            (1, 2, 0), (1, 2, 1), (1, 2, 2), (2, 2, 0),
        ])
        self.assertEqual(counter.counts, [3, 2])
        counter.state.config.assert_called_with(text="路线已完成")
        counter.rows.item.assert_any_call("0", values=("第 1 局", "1 / 1", "1 / 1", "1 / 1", "3 / 3"))
        counter.rows.item.assert_any_call("1", values=("第 2 局", "2 / 2", "—", "—", "2 / 2"))

    def test_early_exit_hide_stop_and_new_run(self):
        counter = self.counter
        counter.start(self.cfg.spiral_route.legs)
        counter.update(0, 1)
        counter.update(0, 1)
        counter.update(1, 0)
        counter.set_paused(True)
        counter.window.withdraw()
        counter.set_paused(False)
        counter.update(1, 1)
        counter.show()
        self.assertEqual(counter.counts, [1, 1])
        counter.finish()
        counter.state.config.assert_called_with(text="已停止")
        self.assertFalse(counter.running)
        counter.start([Leg()])
        self.assertEqual(counter.counts, [0])
        self.assertEqual(counter.settled, 0)
