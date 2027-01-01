"""公开免安装版更新。只从配置仓库的正式 Release 获取匹配版本的 Windows 包。"""

import hashlib
from http.client import HTTPException
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request
import uuid
import zipfile
from urllib.error import HTTPError, URLError

from . import APP_VERSION, RELEASE_REPO, update_install
from .catalog import ROOT
from .updates import _read, parse_release

MIB = 1024 * 1024
CHUNK = 128 * 1024


class Cancelled(Exception):
    pass


def check(cancel):
    if cancel.is_set():
        raise Cancelled()


def portable(root):
    return bool(
        RELEASE_REPO and not (root / ".git").exists()
        and not (root / "stargazing").exists()
        and all((root / name).is_file() for name in
                ("runtime/python.exe", "runtime/pythonw.exe", "绯雨小助手.exe", "main.pyw"))
    )


class AssetRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if url.scheme != "https" or url.netloc not in {
            "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"
        }:
            raise ValueError("下载地址异常，已停止更新。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def release_assets(tag, report):
    try:
        return _read(f"https://api.github.com/repos/{RELEASE_REPO}/releases/latest")
    except ValueError as exc:
        cause = exc.__cause__
        if isinstance(cause, HTTPError) and cause.code not in (403, 429):
            raise
        if not isinstance(cause, (URLError, OSError)):
            raise
    report(0, "接口暂不可用，正在从发行页获取校验清单…")
    url = f"https://github.com/{RELEASE_REPO}/releases/download/{tag}/update.json"
    try:
        with build_opener(AssetRedirect).open(url, timeout=12) as response:
            raw = response.read(65537)
    except HTTPError as exc:
        if exc.code == 404:
            return None  # 清单在两个安装包上传后才发布
        raise ValueError("暂时无法获取更新清单，请稍后重试。") from exc
    if len(raw) > 65536:
        raise ValueError("更新清单异常。")
    return json.loads(raw)


def find_asset(tag, report, cancel):
    # 公告与安装包由两个工作流发布。只接受 API 返回的同版本文件及其摘要。
    full = f"Hisame-Assistant-{tag}-win-x64.zip"
    report(0, "正在检查本地运行库…")
    key = update_install.runtime_key(ROOT / "runtime", lambda: check(cancel))
    patch = f"Hisame-Assistant-{tag}-{key}.hbrupdate"
    for attempt in range(21):
        check(cancel)
        data = release_assets(tag, report)
        if data is None:
            data = {"tag_name": tag, "assets": []}
        latest = parse_release(RELEASE_REPO, data)
        if latest.tag != tag or not latest.newer:
            raise ValueError("版本已变化，请重新检查更新。")
        assets = {a["name"]: a for a in data.get("assets", []) if a.get("state") == "uploaded"}
        for name in (patch, full):
            item = assets.get(name)
            if not item:
                continue
            url = f"https://github.com/{RELEASE_REPO}/releases/download/{tag}/{name}"
            digest, size = item.get("digest"), item.get("size")
            if (item.get("browser_download_url") != url or type(size) is not int
                    or not 0 < size <= 512 * MIB or not isinstance(digest, str)
                    or not re.fullmatch(r"sha256:[a-f0-9]{64}", digest)):
                raise ValueError("无法验证安装包地址、大小或 SHA-256，已停止更新。")
            return url, size, digest[7:]
        if attempt < 20:
            report(0, f"安装包正在发布，15 秒后自动重试（{attempt+1}/20）…")
            if cancel.wait(15):
                raise Cancelled()
    raise ValueError("安装包尚未上传完成，请稍后重试。")


def download(path, asset, report, cancel):
    url, size, digest = asset
    if shutil.disk_usage(path.parent).free < size + 128 * MIB:
        raise ValueError("磁盘空间不足，请清理后重试。")
    h = hashlib.sha256()
    done = 0
    last = 0
    report(0, "正在连接下载服务器…")
    kind = "轻量更新包" if url.endswith(".hbrupdate") else "完整安装包"
    opener = build_opener(AssetRedirect)
    with path.open("xb") as out:
        for attempt in range(3):
            check(cancel)
            request = Request(url, headers={"User-Agent": f"Hisame-Assistant/{APP_VERSION}"})
            if done:
                request.add_header("Range", f"bytes={done}-")
            try:
                with opener.open(request, timeout=15) as response:
                    if response.status == 200 and done:
                        out.seek(0)
                        out.truncate()
                        done, h = 0, hashlib.sha256()
                    elif response.status == 206:
                        if response.headers.get("Content-Range") != f"bytes {done}-{size-1}/{size}":
                            raise ValueError("服务器续传位置异常。")
                    elif response.status != 200:
                        raise ValueError("未收到完整安装包。")
                    while done < size:
                        check(cancel)
                        part = response.read1(CHUNK)
                        if not part:
                            raise ConnectionError("下载中断")
                        done += len(part)
                        if done > size:
                            raise ValueError("安装包大小异常。")
                        out.write(part)
                        h.update(part)
                        if time.monotonic() - last >= 0.12 or done == size:
                            last = time.monotonic()
                            report(80 * done / size, f"{kind}  {done / MIB:.1f} / {size / MIB:.1f} MB")
                    break
            except (OSError, HTTPException) as exc:
                if attempt == 2:
                    raise ValueError("下载中断，请检查网络与磁盘空间后重试。") from exc
                report(80 * done / size, "下载中断，正在尝试续传…")
                if cancel.wait(2):
                    raise Cancelled() from exc
    report(80, "正在核对文件大小和 SHA-256…")
    if done != size or h.hexdigest() != digest:
        raise ValueError("安装包不完整或校验失败，原版本未更改。")


def extract(path, dest, tag, report, cancel, *, reuse=False):
    prefix = f"Hisame-Assistant-{tag}/"
    with zipfile.ZipFile(path) as archive:
        items = archive.infolist()
        total = sum(item.file_size for item in items)
        if len(items) > 30000 or not 0 < total <= 2 * 1024 * MIB:
            raise ValueError("安装包内容大小异常。")
        if shutil.disk_usage(path.parent).free < total + 128 * MIB:
            raise ValueError("解压空间不足，请清理磁盘后重试。")
        done = 0
        last = 0
        for item in items:
            check(cancel)
            name = item.filename.removeprefix(prefix)
            parts = name.split("/")
            if (name == item.filename or not update_install.managed(name)
                    or (reuse and parts[0] == "runtime")
                    or stat.S_ISLNK(item.external_attr >> 16)
                    or any(not p or p.endswith((" ", ".")) or "\\" in p or ":" in p
                           or os.path.isreserved(p) for p in parts)):
                raise ValueError("安装包包含非程序文件或非法路径。")
            target = dest.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as source, target.open("xb") as out:
                while part := source.read(CHUNK):
                    check(cancel)
                    out.write(part)
                    done += len(part)
                    if time.monotonic() - last >= 0.12:
                        last = time.monotonic()
                        report(80 + 16 * done / total, "正在解压新版程序…")
    for name in (*update_install.PROGRAM, "runtime/pythonw.exe", "runtime/python.exe",
                 "hbr/__init__.py", "hbr/app.py", "hbr/update_install.py",
                 "templates/party/attack.png", "templates/od/cancel.png"):
        if reuse and name.split("/")[0] == "runtime":
            continue
        if not (dest / name).exists():
            raise ValueError(f"安装包缺少 {name}")
    version = (dest / "hbr/__init__.py").read_text(encoding="utf8").splitlines()
    meta = json.loads((dest / "release.json").read_bytes())
    if (meta.get("tag_name") != tag or f'APP_VERSION = "{tag[1:]}"' not in version
            or f'RELEASE_REPO = "{RELEASE_REPO}"' not in version):
        raise ValueError("安装包和公告版本或更新渠道不一致。")


def prepare_worker(work, cancel):
    # 使用当前版本的标准库副本，避免 Windows 锁住待替换的运行库。
    runtime = work.parent / "runtime"
    dest = work / "worker"
    dest.mkdir()
    for src in runtime.iterdir():
        if src.name == "python.exe" or src.suffix.lower() == ".dll":
            shutil.copy2(src, dest / src.name)
    for folder in ("DLLs", "Lib"):
        check(cancel)
        shutil.copytree(runtime / folder, dest / folder,
                        ignore=shutil.ignore_patterns("site-packages", "__pycache__"))
    pth = f"python{sys.version_info.major}{sys.version_info.minor}._pth"
    (dest / pth).write_text(".\nLib\nDLLs\n", encoding="ascii")
    shutil.copyfile(update_install.__file__, dest / "install.py")


def prepare(release, report, cancel):
    if not portable(ROOT) or release.repo != RELEASE_REPO or not release.newer:
        raise ValueError("一键更新仅适用于公开免安装版的较新正式版本。")
    work = ROOT / (".hisame-update-" + uuid.uuid4().hex)
    work.mkdir()
    try:
        report(0, "正在获取安装包信息…")
        asset = find_asset(release.tag, report, cancel)
        path = work / "release.zip"
        download(path, asset, report, cancel)
        reuse = asset[0].endswith(".hbrupdate")
        extract(path, work / "new", release.tag, report, cancel, reuse=reuse)
        if reuse:
            (work / "reuse-runtime").touch()
        path.unlink()
        report(96, "正在准备安装环境…")
        prepare_worker(work, cancel)
        check(cancel)
        return work
    except Exception:
        shutil.rmtree(work, ignore_errors=True)
        raise


def handoff(work):
    worker = work / "worker"
    proc = subprocess.Popen(
        [worker / "python.exe", "-I", "-B", worker / "install.py", str(os.getpid())],
        cwd=worker, stdin=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        deadline = time.monotonic() + 12
        while not (work / "ready").exists():
            if proc.poll() is not None or time.monotonic() >= deadline:
                raise RuntimeError("无法启动更新程序，请检查安全软件或文件权限。")
            time.sleep(0.05)
        proc.stdin.write(b"1")
        proc.stdin.flush()
    finally:
        proc.stdin.close()
