"""任务进场的节奏控制。仅跨相邻的导航操作共享已核对的画面。"""

from dataclasses import dataclass
from time import monotonic
import numpy as np
from .vision import Screen
from .skirmish import DESTINATIONS as SKIRMISH_DESTINATIONS

ENTRY_KEYS = frozenset(
    (
        *SKIRMISH_DESTINATIONS,
        "home",
        "orb_menu",
        "boss",
        "orb",
        "orb_left",
        "orb_right",
        "challenge",
        "ok",
        "item",
        "maximize",
        "increase",
        "decrease",
        "deploy",
    )
)
POLL_SECONDS = 0.10
MAX_AGE = 0.60


def after_click(key):
    if key in (
        "increase",
        "decrease",
        "maximize",
        "item",
        "difficulty_min",
        "ticket_max",
        "skip_toggle",
    ):
        return 0.18
    if key in ("challenge", "ok", "deploy", "ticket_ok", "drill_start", "drill_deploy"):
        return 0.40
    return 0.32


@dataclass(frozen=True)
class EntryFrame:
    version: int
    captured: np.ndarray
    screen: Screen
    scanned_at: float

    @classmethod
    def remember(cls, version, frame, screen):
        if isinstance(frame, np.ndarray):
            return cls(version, frame.copy(), screen, monotonic())
        return None

    def current(self, version):
        return self.version == version and monotonic() - self.scanned_at <= MAX_AGE

    def unchanged(self, version, frame):
        return self.current(version) and np.array_equal(self.captured, frame)
