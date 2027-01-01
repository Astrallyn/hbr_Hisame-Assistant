"""检查 GitHub 的最新正式版本。远程公告正文仅供展示。"""

from dataclasses import dataclass
import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from . import APP_VERSION

LIMIT = 1024 * 1024


def version_number(tag):
    if not isinstance(tag, str) or not re.fullmatch(
        r"[vV]?[0-9]{1,8}(?:\.[0-9]{1,8}){2}", tag
    ):
        raise ValueError("最新正式版的标签格式不正确，请使用 v1.2.3 这样的版本号。")
    return tuple(int(part) for part in tag.lstrip("vV").split("."))


def validate_repo(repo):
    if not repo:
        raise ValueError(
            "尚未设置 GitHub 公告仓库。请在 hbr/__init__.py 中填写 RELEASE_REPO 后重启。"
        )
    if not re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+", repo) or repo.split("/")[
        1
    ] in (".", ".."):
        raise ValueError("请将公告仓库写为 GitHub 用户名/仓库名。")


@dataclass(frozen=True)
class Release:
    repo: str
    tag: str
    title: str
    notes: str
    date: str
    from_manifest: bool = False

    @property
    def newer(self):
        remote, local = version_number(self.tag), version_number(APP_VERSION)
        return remote[0] == local[0] and remote > local

    @property
    def url(self):
        # 固定打开仓库的版本页，不执行或跟随公告中的链接。
        if self.from_manifest:
            return f"https://github.com/{self.repo}#download"
        return f"https://github.com/{self.repo}/releases/tag/{self.tag}"


def parse_release(repo, data, *, from_manifest=False):
    validate_repo(repo)
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        raise ValueError("暂未查到可用的正式版本。")
    tag = data.get("tag_name")
    if version_number(tag)[0] != version_number(APP_VERSION)[0]:
        raise ValueError("暂未找到适用于当前系列的更新公告。")

    def plain(key):
        value = data.get(key)
        return value.replace("\x00", "").strip() if isinstance(value, str) else ""

    return Release(
        repo,
        tag,
        " ".join(plain("name").split())[:150] or tag,
        plain("body") or "此版本未填写更新说明。",
        plain("published_at")[:10],
        from_manifest,
    )


def _read(url):
    request = Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"Feiyu-Assistant/{APP_VERSION}",
        },
    )
    try:
        with urlopen(request, timeout=8) as response:
            if response.geturl() != url:
                raise ValueError("更新信息地址发生变化，请稍后重试。")
            raw = response.read(LIMIT + 1)
    except HTTPError as exc:
        if exc.code == 404:
            raise ValueError(
                "请确认公告仓库已公开，并已发布至少一个正式 Release。"
            ) from exc
        if exc.code in (403, 429):
            raise ValueError("GitHub 暂时限制了访问，请稍后再试。") from exc
        raise ValueError(f"GitHub 返回 HTTP {exc.code}，请稍后再试。") from exc
    except (URLError, OSError) as exc:
        raise ValueError("暂时无法连接 GitHub，请检查网络后重试。") from exc
    if len(raw) > LIMIT:
        raise ValueError("版本信息过大，请直接在 GitHub 查看。")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ValueError("未收到有效的 GitHub 版本信息。") from exc
    return data


def latest(repo):
    validate_repo(repo)
    try:
        return parse_release(
            repo, _read(f"https://api.github.com/repos/{repo}/releases/latest")
        )
    except ValueError as original:
        # GitHub API 限流、未建立 Release 时，仍可展示同仓库内的公告。
        try:
            data = _read(f"https://raw.githubusercontent.com/{repo}/main/release.json")
            return parse_release(repo, data, from_manifest=True)
        except ValueError:
            raise original from None
