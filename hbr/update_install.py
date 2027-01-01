"""由旧版在独立的 Python 运行目录中启动。只使用标准库，不导入待替换的包。"""

import ctypes
from ctypes import wintypes
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback

WORK_PATTERN = r"\.hisame-update-[a-f0-9]{32}"
START_ENV = "HISAME_UPDATE_START"
PROGRAM = (
    "runtime", "hbr", "main.pyw", "绯雨小助手.exe", "release.json",
    "labels.json", "orbs.json", "requirements.txt", "README.md",
    "data/catalog.json", "data/spiral/cn_maps.json", "data/spiral/cn_faces.npz",
    "data/spiral/spiral.json",
)


def managed(name):
    return (
        name in PROGRAM
        or name.startswith(("runtime/", "hbr/"))
        or re.fullmatch(r"templates/(od|party)/[^/]+\.png", name) is not None
    )


def runtime_key(runtime, check=lambda: None):
    """只要运行库内有一个随包文件不同，就改用完整包。"""
    digest = hashlib.sha256()
    for path in sorted(runtime.rglob("*")):
        check()
        if (not path.is_file() or path.suffix == ".pyc"
                or path.is_relative_to(runtime / "Lib/site-packages/bin")):
            continue
        digest.update(path.relative_to(runtime).as_posix().encode("utf8") + b"\0")
        with path.open("rb") as source:
            digest.update(hashlib.file_digest(source, "sha256").digest())
    return digest.hexdigest()


def install(work, launch):
    """同卷移动。任何替换失败都按相反顺序恢复，保留个人文件和自定义校准。"""
    root = work.parent
    new, backup = work / "new", work / "backup"
    moves = []
    names = list(PROGRAM)
    if (work / "reuse-runtime").is_file():
        names.remove("runtime")
    names.extend(p.relative_to(new).as_posix() for p in (new / "templates").glob("*/*.png"))
    try:
        for name in names:
            dst, src, old = root / name, new / name, backup / name
            if not managed(name) or not src.exists() or dst.resolve() != dst:
                raise ValueError(f"更新目录异常 · {name}")
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                old.parent.mkdir(parents=True, exist_ok=True)
                dst.rename(old)
                moves.append((old, dst))
            src.rename(dst)
            moves.append((dst, src))
        launch(root, work)
    except Exception as exc:
        failures = []
        for src, dst in reversed(moves):
            try:
                src.rename(dst)
            except OSError:
                failures.append(str(src))
        if failures:
            raise RuntimeError(f"部分文件恢复失败，请保留备份并检查 {work}") from exc
        raise RuntimeError(f"已还原旧版。{exc}") from exc


def start_app(root, work):
    runtime = root / "runtime"
    env = dict(os.environ, TCL_LIBRARY=str(runtime / "tcl/tcl8.6"),
               TK_LIBRARY=str(runtime / "tcl/tk8.6"), HISAME_UPDATE_START=work.name)
    for name in ("PYTHONHOME", "PYTHONPATH"):
        env.pop(name, None)
    proc = subprocess.Popen(
        [runtime / "pythonw.exe", "-B", root / "main.pyw"], cwd=root, env=env,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    # 只等待本次启动的应用完成窗口初始化。失败时先释放运行库再回滚。
    deadline = time.monotonic() + 60
    while not (work / "started").exists():
        if proc.poll() is not None:
            raise RuntimeError("新版未能启动，请查看 run.log。")
        if time.monotonic() >= deadline:
            proc.terminate()
            proc.wait(timeout=10)
            raise RuntimeError("新版启动超时。")
        time.sleep(0.15)


def startup_workspace(root):
    name = os.environ.pop(START_ENV, "")
    if re.fullmatch(WORK_PATTERN, name):
        work = root / name
        if work.resolve() == work and (work / "ready").is_file():
            return work


def acknowledge(root, work):
    (work / "started").touch()

    def cleanup(attempt=0):
        # 等独立进程释放 DLL。只清理本次成功安装的目录。
        if (work / "complete").is_file() and work.resolve() == work:
            threading.Thread(
                target=shutil.rmtree, args=(work,), kwargs={"ignore_errors": True}, daemon=True
            ).start()
            return
        if work.exists() and attempt < 12:
            root.after(2500, cleanup, attempt + 1)

    root.after(3000, cleanup)


def run():
    work = Path(__file__).resolve().parent.parent
    if not re.fullmatch(WORK_PATTERN, work.name):
        raise RuntimeError("无效的更新工作目录")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    parent = kernel.OpenProcess(0x00100000, False, int(sys.argv[1]))  # SYNCHRONIZE
    if not parent:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        (work / "ready").touch()
        if sys.stdin.buffer.read(1) != b"1":
            return
        if kernel.WaitForSingleObject(parent, 30000) != 0:
            raise RuntimeError("原进程仍在运行，未替换文件。")
    finally:
        kernel.CloseHandle(parent)
    install(work, start_app)
    (work / "complete").touch()


if __name__ == "__main__":
    try:
        run()
    except Exception as error:
        folder = Path(__file__).resolve().parent.parent
        with (folder / "install.log").open("a", encoding="utf8") as log:
            traceback.print_exc(file=log)
        ctypes.windll.user32.MessageBoxW(
            None, f"{error}\n\n详情见 {folder / 'install.log'}", "绯雨小助手 · 更新失败", 0x10
        )
        sys.exit(1)
