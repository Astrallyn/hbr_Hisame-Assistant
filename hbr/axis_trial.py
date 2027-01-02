"""只接管当前战斗。测试不读取已启用的轴，也不进入周回流程。"""

from copy import deepcopy
from time import monotonic
from .feedback import Loading

from .axis_live import EndOfBattle, outcome
from .axis_store import executable
from .flow import END
from .overdrive import read_menu
from .party_read import command_page, panel
from .runner import Live
from .settings import AXIS_INPUTS, Settings


def trial_settings(doc, skills, values):
    try:
        timeout = int(values["battle_timeout"])
    except ValueError:
        raise ValueError("战斗等待时间必须填写整数") from None
    cfg = Settings(
        mode="单场战斗",
        strategy="战斗轴",
        axis_doc=deepcopy(doc),
        axis_input=values.get("axis_input", AXIS_INPUTS[0]),
        battle_timeout=timeout,
        **{
            key: values[key].strip()
            for key in ("title", "input_mode", "start_key", "pause_key", "stop_key")
        },
    )
    return cfg.validate(skills)


def check_battle(driver):
    """只检查当前画面，不等待用户进入另一场战斗。"""
    control = driver.control
    control.wait()
    version = control.version
    loading = Loading(driver.log)
    deadline = monotonic() + driver.cfg.battle_timeout
    count = 0
    while count < 2:
        deadline += control.wait(0.10 if count else 0)
        frame = loading.read(driver.window.capture)
        if frame is None:
            if monotonic() >= deadline:
                raise RuntimeError("等待战斗加载超时，画面持续空白")
            count = 0
            deadline += control.wait(0.25)
            continue
        count += 1
        if not command_page(frame) or panel(frame) or read_menu(frame):
            raise RuntimeError(
                "未检测到可操作的战斗界面。请先进入战斗，关闭 AUTO 和技能或 OD 菜单，"
                "在当前指令页出现「开始行动」后重试。"
            )
    try:
        outcome(driver.detector.scan(frame))
    except EndOfBattle:
        raise RuntimeError("当前战斗已结束，请在下一场战斗的指令页测试。") from None
    control.wait()
    if version != control.version:
        raise RuntimeError("检测时发生暂停，请重新测试战斗轴。")


def run_trial(cfg, skills, control, log, *, window=None, detector=None, spiral_return=None):
    steps = executable(cfg.axis_doc, skills)
    control.wait()
    driver = Live(cfg, skills, control, log, window, detector)
    if spiral_return:
        driver.axis_driver.spiral_return = spiral_return
    check_battle(driver)
    submitted = 0
    for step in steps:
        control.wait()
        log(step.label)
        # 首个 ready 或 pre 会再次核对指令页与六人头像，然后才允许点击。
        if driver.execute(step) in END:
            return f"战斗提前结束，已提交 {submitted} 行，未操作结算界面。"
        if step.kind == "attack":
            submitted += 1
    return f"已提交全部 {submitted} 行行动，测试结束。后续战斗和结算请手动操作。"
