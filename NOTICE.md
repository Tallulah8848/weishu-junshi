# 来源和许可

## 非官方作品

这是玩家自制的非官方工具，与上海鹰角网络科技有限公司（Hypergryph）、Yostar 及其关联方没有任何关系，未获其授权或认可。《明日方舟》及「卫戍协议」相关的名称、角色、美术、文本和数据，版权归原权利人所有。

## 这个仓库里的东西

| 内容 | 许可 |
|---|---|
| `助手/`、`tools/`、`engine/`、`安装.py`、`start.py`、`打开军师.cmd` 里自己写的代码，`脑子/` 里的统计结果 | GPL-3.0-or-later，见 [LICENSE](LICENSE) |
| `助手/读图_阶数牌.png`、`读图_倒计时.npz`、`读图_伤害榜阶数.npz`（从游戏画面里抠的数字和阶数小样，只用来认画面）、`读图_机变牌.json`、`读图_波次.json`、`技能模组表.md` 里的游戏名称和数值 | 不适用上面的许可，版权归鹰角 |

`脑子/练过的/*.net` 是例外：它们由 alpha-ark 的模型 `econ-v0.3.2`（作者 Archettto，[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)）接着训练得来，改动是用四人终极模拟的对局继续训练，每种策略一份。同样按 CC BY-NC 4.0 使用：要署名，不能商用。

代码直接调用了下面的 GPL-3.0 引擎，所以用同样的许可。

## 不在仓库里、由 `安装.py` 从原处下载的

| 内容 | 来源 | 许可 |
|---|---|---|
| 对局引擎（两个版本：提交 `8c3c6696`、`7c8cb5db`） | [sganggs/Stronghold-Protocol](https://github.com/sganggs/Stronghold-Protocol)，取自分支 [Stardust-minus/Stronghold-Protocol](https://github.com/Stardust-minus/Stronghold-Protocol) | GPL-3.0-or-later；其中的游戏数据版权归鹰角 |
| 训练代码和数据表（提交 `169cec26`） | [Archettto/alpha-ark](https://github.com/Archettto/alpha-ark) | 代码 GPL-3.0-or-later；游戏数据版权归鹰角 |
| 快速引擎 `field.exe` | 本仓库的 [Releases](https://github.com/Tallulah8848/weishu-junshi/releases)，由 GitHub 按 `engine/` 里的源码和上面那个 alpha-ark 提交自动编译 | GPL-3.0-or-later |
| 模型 `econ-v0.3.2`、`placement-v0.2.0` | alpha-ark 的 [v0.3.2 发布页](https://github.com/Archettto/alpha-ark/releases/tag/v0.3.2) | CC BY-NC 4.0：要署名，不能商用 |
| 策略头像、装备图标 | [ArknightsAssets/ArknightsAssets2](https://github.com/ArknightsAssets/ArknightsAssets2) | 版权归鹰角，只在自己电脑上用来认画面 |
| PyTorch、OpenCV、NumPy、ONNX Runtime、RapidOCR、Shapely、Pillow、PySide6 等 | PyPI | 各自的许可；PySide6 / Qt 是 LGPL-3.0 |

`安装.py` 会对引擎做两处小改动，内容都写在它的 `patch()` 里：`server/match/bot.js` 多导出两个函数；`server/sim/content/bosses.js` 里假想敌「胄」的无人机扣血也受单次 30 万的限制。

## 使用限制

仅供学习交流和个人非商业使用，不要拿去卖、收费分发或做收费服务。按「现状」提供，没有任何担保，风险自负。

权利人如果认为这里侵犯了你的权益，请开 issue 联系，会马上处理。
