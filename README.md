# 绯雨小助手 · hbr_Hisame-Assistant

炽焰天穹国服脚本，包含自动光球、自动遭遇战刷战斗次数、梦幻螺旋等功能。面向 Windows PC 客户端，游戏客户区使用 1280 × 720。

<a id="download"></a>
## 下载与启动

- [查看更新公告与正式版](https://github.com/Astrallyn/hbr_Hisame-Assistant/releases) · [下载主分支 ZIP](https://github.com/Astrallyn/hbr_Hisame-Assistant/archive/refs/heads/main.zip)
- 下载完整项目，解压到可写目录。安装包含 Tk 的 64 位 Python 3.11–3.13，在项目目录运行 `python -m pip install -r requirements.txt`。
- 双击「绯雨小助手.exe」。它调用本机 Python 读取同目录的源码，单独下载 EXE 无法启动。也可运行 `python -B main.pyw`，或在 PowerShell 用 `.\launcher\build.ps1` 重新编译启动器。
- 默认使用演练模式。首次实机前先检查窗口标题、分辨率、输入方式和消耗道具。F8 开始、F9 暂停或继续、F10 停止，均可在任务控制中修改。实机操作可能消耗资源。

## 功能

| 模块 | 当前支持 |
|---|---|
| 光球周回 | 道具与奖励倍率选择、AUTO 或战斗轴 |
| 遭遇战演习 | 按次数、时长或无限循环，可选 AUTO、战斗轴或全程普攻，统计已刷取战斗次数 |
| 战斗轴 | 读取队伍、编辑与保存、友方目标、追加回合、前置与后置 OD、实机测试 |
| 梦幻螺旋 | 配置开始层数、消耗道具、倍率和增益卡优先级。实机探索暂未接入 |
| 运行设置 | 主题与背景、可取消的定时关机、GitHub 更新公告 |

## 更新与个人数据

启动后自动检查，运行期间每两小时检查一次。检测到新版本时，任务中只显示提示，空闲且助手在前台时展示公告。每个版本自动提醒一次，顶部「检查更新」可随时手动查看。「打开下载页」仅打开浏览器，下载和安装由用户决定。

旧版需手动更新一次。请先停止任务并退出助手，保留原来的 `settings.json`、`appearance.json`、`background.png`、`axes/`、`teams/` 和个人校准文件，再将新版程序文件合并到原目录。请勿直接删除整个旧目录。

### 维护者发布

修改 `hbr/__init__.py` 的 `APP_VERSION` 和 `release.json` 中的版本、标题、正文，例如将版本号 `0.2.1` 配对标签 `v0.2.1`。确认变更和公开文件清单后，将更新提交到 main。发布工作流仅在公告文件变更或手动触发时创建 GitHub Release。也可在 GitHub Releases 页面手动发布对应的正式版本。修改本地代码不会自行上传。

应用读取同一公开仓库的正式版本，GitHub API 暂不可用时尝试读取仓库中的 [公告文件](release.json)。不需要用户输入 GitHub 密码或令牌。

游戏资料来自 [hbr.quest](https://hbr.quest/)。梦幻螺旋卡库来自日服数据，部分效果为整理译文，以实际客户端为准。本项目与游戏官方无隶属关系。
