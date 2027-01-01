"""用干净的 Windows Python 和 source 目录中的公开版生成免安装 ZIP。"""

import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import zipfile

tag = sys.argv[1]
src = Path("source")
if json.loads((src / "release.json").read_bytes())["tag_name"] != tag:
    raise ValueError("公告版本不对应")
out = Path(f"Hisame-Assistant-{tag}")
out.mkdir()
for name in [
    "main.pyw",
    "绯雨小助手.exe",
    "labels.json",
    "release.json",
    "orbs.json",
    "requirements.txt",
    "README.md",
]:
    shutil.copy2(src / name, out)
for mask in [
    "hbr/*.py",
    "hbr/feiyu.ico",
    "templates/od/*.png",
    "templates/party/*.png",
    "data/catalog.json",
    "data/spiral/spiral.json",
    "data/spiral/cn_maps.json",
    "data/spiral/cn_faces.npz",
]:
    for path in src.glob(mask):
        target = out / path.relative_to(src)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)

base = Path(sys.base_prefix)
runtime = out / "runtime"
runtime.mkdir()
for name in [
    "python.exe",
    "pythonw.exe",
    "python3.dll",
    "python313.dll",
    "LICENSE.txt",
]:
    shutil.copy2(base / name, runtime)
for name in [
    "msvcp140.dll",
    "msvcp140_1.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
]:
    path = base / name
    if not path.is_file():
        path = Path(os.environ["SystemRoot"]) / "System32" / name
    shutil.copy2(path, runtime)
for folder in ["Lib", "DLLs", "tcl"]:
    shutil.copytree(
        base / folder,
        runtime / folder,
        ignore=shutil.ignore_patterns(
            "site-packages", "__pycache__", "*.pyc", "*.pdb", "test", "tests", "idlelib"
        ),
    )
(runtime / "python313._pth").write_text(
    ".\nLib\nDLLs\nLib\\site-packages\n..\n", encoding="ascii"
)
packages = runtime / "Lib/site-packages"
subprocess.run(
    [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--no-compile",
        "--only-binary=:all:",
        "--constraint",
        str(Path(__file__).with_name("windows-constraints.txt")),
        "--target",
        str(packages),
        "-r",
        str(out / "requirements.txt"),
    ],
    check=True,
)
# pip 的控制台入口含构建机路径，启动器只用 pythonw.exe。
excluded = packages / "bin"
check = """
import sys, tkinter as tk
from hbr import APP_VERSION
from hbr.app import App
from hbr.spiral_cards import catalog
from hbr.vision import ocr_engine
assert 'v' + APP_VERSION == sys.argv[1]
assert len(catalog()) >= 191
root = tk.Tk()
root.withdraw()
app = App(root)
assert any(item.tag == sys.argv[1] for item in app.updates.history.values())
app.show(app.spiral_index)
root.destroy()
ocr_engine()
"""
subprocess.run(
    [str((runtime / "python.exe").resolve()), "-B", "-c", check, tag],
    cwd=out,
    env=dict(
        os.environ,
        TCL_LIBRARY=str((runtime / "tcl/tcl8.6").resolve()),
        TK_LIBRARY=str((runtime / "tcl/tk8.6").resolve()),
    ),
    check=True,
)
with zipfile.ZipFile(
    f"Hisame-Assistant-{tag}-win-x64.zip", "x", zipfile.ZIP_DEFLATED, compresslevel=4
) as z:
    for path in sorted(out.rglob("*")):
        if (
            path.is_file()
            and not path.is_relative_to(excluded)
            and path.suffix != ".pyc"
        ):
            if path.name in {"settings.json", "appearance.json", "run.log"}:
                raise ValueError("检测到运行配置")
            z.write(path)
runtime_key = runpy.run_path(str(src / "hbr/update_install.py"))["runtime_key"]
key = runtime_key(runtime)
with zipfile.ZipFile(
    f"Hisame-Assistant-{tag}-{key}.hbrupdate", "x", zipfile.ZIP_DEFLATED, compresslevel=4
) as patch:
    for path in sorted(out.rglob("*")):
        if path.is_file() and not path.is_relative_to(runtime) and path.suffix != ".pyc":
            patch.write(path)
print("打包完成", tag)
