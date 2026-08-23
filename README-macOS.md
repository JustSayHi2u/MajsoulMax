# 雀魂 MAX：macOS 网页版

> 日常启动、更新、配置和排障请优先查看
> [中文使用与配置说明](GUIDE.zh-CN.md)。

这份分支已在 Apple Silicon、macOS 26.5.1、Google Chrome 和 Python 3.12
环境完成本地代理与 HTTPS 转发验证。推荐使用网页版；它不需要修改系统代理，也不需要
安装全局根证书。

## 先说结论

- `mod` 不是普通换图插件。它通过 mitmproxy 解密 HTTPS/WebSocket，按 Liqi protobuf
  协议修改登录、角色、皮肤、装扮、背包等响应。修改只在本机显示。
- `replace` 才是按 URL 替换本地图片、Spine 等资源的功能，目前仍只适合网页版。
- AutoLiqi 是旧客户端的 `version.json -> code.js/liqi.json/lqc.lqbin` 提取器，已经不是
  当前直接依赖。现在的 Unity/WebGL 客户端由 MajsoulData 从 AssetBundle/Lua 中提取协议
  和配置，MajsoulMax 从它的 Release 自动更新 `liqi.desc` 与 `max_data.yaml`。
- 本分支内置的数据版本为 `0.16.257-4.0.45`，协议描述文件的 SHA-256 是
  `8519a832bd1c5aa5a030943b4aba40cb52fa8046bb394989d322b458e0f1870f`。

## 安全预览（默认）

`config/settings.mod.yaml` 默认开启 `preview_only: true`。它的目标是让测试账号
在大厅中预览官方角色、皮肤、装扮、称号和加载图，同时减少写回服务器的
机会：

- 换角色、换皮肤、星标、称号、加载图、装扮保存/切页、传记与奖励请求
  会在本地丢弃，并由 MajsoulMax 直接向客户端返回本地响应；
- 进牌桌时只在本机修改自己的角色、皮肤、称号和装扮，不改其他玩家；
- 不修改出牌、结算、友人房状态和牌谱响应；
- 强制关闭额外表情、旧版昵称/主播/Pro 伪装、便捷提示、服务器前缀和随机角色；
- 可选的 `local_display` 只改服务器发给本机的本人昵称与四麻/三麻段位，
  不参与任何出站请求，其他玩家仍看到真实资料；
- 终局结算使用服务器原始称号、段位、分数和奖励，避免本地伪分数与真实加减分混合
  显示；终局只在入站响应中把人物好感度维持为本地五级满好感，服务器真实角色的
  好感度结算不受影响；
- 新版个人资料统计响应会为本人增加与 `local_display` 对应的本地段位索引，避免本地
  段位在服务器真实统计列表中查不到而导致资料弹窗空白；统计数字仍来自服务器，原始
  统计条目不删除、不改写；
- 称号列表按当前客户端 `issuer` 的 `localizedImg` 资源清单过滤，不展示只有其他区服
  才有图片的赛事称号；若旧配置保存了跨区称号，启动时自动回退为不使用称号；
- 装扮列表同样按当前区服图片资源过滤，移除官方表中明确标记已过期、
  已到 `item_expire` 失效时间、无图标的墓碑条目和跨区
  装扮；同一图片的历届赛事头像框只保留一个稳定版本，旧装扮页若保存了失效 ID，
  会在启动时自动清理；
- MajsoulData Release 标签包含官方 `bundle_hash`；即使协议与 Unity 版本号不变，
  Bundle 单独更新也会生成新的不可混淆数据版本；
- 对局 `broadcastInGame` 中的额外表情（`emo > 9`）会被本地拦截，基础表情保持正常；
- 角色/皮肤/称号/装扮写入、角色培养和可能引用伪背包物品的请求
  统一本地回应，不发服务器；
- 活动角色、活动物品与故事结局等同样可能引用本地伪数据的写入也被禁止；
  新增的麻将社活动角色房间、开局及角色升级请求也只在本地回应；
  如需进行真实培养、背包或活动操作，应关闭专用 Chrome 并使用官方未修改客户端；
- 代理层会兜底拒绝任何出站改写；即使本地处理报错，受保护请求也是
  失败关闭，不会回退成发给服务器；
- `preview_only` 被强制保持开启，上游将本地操作伪装成 `loginBeat` 的旧出站
  路径已从 modern 分支删除；
- 每次协议更新后都会扫描出站 protobuf 字段；若新增 RPC 能携带角色、皮肤、
  装扮、物品或故事 ID 而尚未加入防护，mod 会拒绝启动。
- `helper` 和 `replace` 保持关闭；
- 每次联网启动都会同时核对 MajsoulData Release SHA-256、官方 Unity 版本和
  AssetBundle Hash。任何一项不一致就拒绝启动 mod，等待数据仓库跟进。

这些措施只是减少暴露面，不是反检测，也不能承诺不封号。Yostar 的
[使用条款](https://yo-star.com/en-us/terms_of_use) 明确禁止未授权的 mod/修改工具。
只建议测试号在大厅预览，不进入排位、大会、友人房、直播或充值操作。

### 纯本地昵称与段位

在 `config/settings.mod.yaml` 中修改以下配置，重启后生效；`id: 0` 表示保留
服务器真实显示：

```yaml
local_display:
  nickname: ''
  rank_4p:
    id: 0      # 例如雀豪三星 10403
    score: 0
  rank_3p:
    id: 0      # 例如雀豪三星 20403
    score: 0
```

常用四麻 ID 为 `10303` 雀杰三星、`10401`～`10403` 雀豪一～三星、
`10501`～`10503` 雀圣一～三星；三麻把首位 `1` 改为 `2`。这只改变
大厅登录和牌桌入场时本机看到的本人信息，不改变真实段位、匹配或牌谱。个人资料页和
终局结算始终显示服务器真实称号、段位、总分及本局加减分；人物好感度在本机继续显示
五级满好感，不会把服务器真实好感度写回或覆盖。
离开结算页后，插件会在下一次本人账号刷新中恢复本地看板娘和外观缓存，服务器真实
段位、分数及奖励不变；平时手动查看个人资料不会套用这次返回大厅的恢复逻辑。

## 直接运行

本机环境已经建好，可以直接执行：

```zsh
cd "/Users/raybourne/Documents/娱乐/MajsoulMax"
./scripts/run_macos_web.sh
```

脚本会启动 `127.0.0.1:23410` 本地代理和一个隔离的 Chrome 配置目录，然后打开
`https://game.maj-soul.com/1/`。只有这个专用 Chrome 使用代理，系统代理和日常 Chrome
不会改变；专用 Chrome 内也只有雀魂相关域名会进入本地代理，Google 登录等其他流量保持
直连。PAC 规则由本地代理的 `/majsoulmax.pac` 地址提供，不依赖系统网络设置。游戏期间
请保持启动器所在的终端窗口运行。

Chrome 只对白名单中的 mitmproxy CA 公钥忽略证书错误，启动器不会用风险更大的
`--ignore-certificate-errors`，也不会把根证书写入系统钥匙串。

### 网页版加载速度

`mod` 只拦截 `route-*`/`gateway*`/`lb-*` 网关的 Liqi WebSocket 消息。官方
AssetBundle 、音频和图片直接从官方 CDN 下载，不再经过 Python 代理。首次运行
仍需建立独立 Chrome 缓存，后续启动会更快。只有开启 `replace` 本地素材替换时，
PAC 才会恢复拦截整个资源域名。

结束后关闭专用 Chrome，再执行：

```zsh
./scripts/stop_macos.sh
```

## 从全新副本安装

需要 Python 3.12 或更高版本。执行：

```zsh
./scripts/setup_macos.sh
./scripts/run_macos_web.sh
```

安装器优先使用系统 Python 3.12+，也能识别 Codex 桌面端自带的 Python 3.12。
如果两者都没有，可先执行 `brew install python@3.12`，或安装 python.org 的 macOS 包。

## 自检与日志

```zsh
MAJSOULMAX_OFFLINE=1 .venv/bin/python scripts/doctor.py
tail -f logs/proxy.log
tail -f logs/proxy.log | grep -E 'fetchInfo|fetchCharacterInfo|modify'
```

自检会验证 Python、Chrome、本地 `proto` 包、关键 Liqi 消息类型和 RPC 映射。代理端口
是代理入口，不是网页；在浏览器中直接打开 `http://127.0.0.1:23410/` 出现 502 属于
正常现象。第三条命令只使用 macOS 自带的 `grep`；登录后看到
`method=.lq.Lobby.fetchInfo` 与 `modify` 表示本地角色/皮肤清单已注入。

协议日志默认只记录消息 ID 和方法名，不写请求/响应正文。只有显式设置
`MAJSOULMAX_VERBOSE_PROTOCOL=1` 才会输出完整字段；不要分享包含登录过程的详细日志。

## 更新机制

每次启动会检查自维护的 `JustSayHi2u/MajsoulData` 最新 Release。下载内容会经过 GitHub 提供的
SHA-256 校验、protobuf 描述符解析和配置字段校验，再以原子方式替换，避免半下载文件
破坏启动。还会对比雀魂线上的 Unity `productVersion` 和 `bundle_hash.txt`。
官方更新后如果 MajsoulData 尚未发布匹配快照，启动器会主动触发（本机 GitHub CLI
已登录或配置 Token 时）并等待数据流水线，默认最多 30 分钟、每 45 秒检查一次；匹配
Release 发布后会自动下载、重建清单并继续启动，不需要再次执行命令。每 15 分钟运行的
轻量定时检查负责在无法主动触发时兜底。只有流水线失败或超时才会安全停止。实际图片、
Spine 与音频仍由新版游戏客户端从官方 CDN 获取，不需要放进本仓库。

macOS 与 Windows 启动器默认会给自动更新预留 2100 秒；可用
`MAJSOULMAX_STARTUP_TIMEOUT` 调整，但不建议缩短到 `update_wait_seconds` 以下。

本分支已经将 `MajsoulData` Fork 到 `JustSayHi2u/MajsoulData` 并启用定时工作流，
默认直接使用这份自维护数据。更新器没有锁死账号，排障时仍可临时切换到其他仓库：

```zsh
MAJSOULMAX_DATA_REPOSITORY='Avenshy/MajsoulData' ./scripts/run_macos_web.sh
```

仓库名会进行格式校验；Fork 的 Release 仍必须包含经过校验的 `max_data.yaml` 与
`liqi.desc`。本机相邻的 `MajsoulData` 已可独立读取官方 AssetBundle、解密 Lua、
重建表和协议，GitHub Actions 则负责安装 `protoc`、运行测试并发布 Release。
需要离线启动时：

```zsh
MAJSOULMAX_OFFLINE=1 ./scripts/run_macos_web.sh
```

> 离线模式会跳过最新资源保护；要满足“必须是官方最新资源”时不要使用。

## Steam 说明

这台 Mac 当前没有安装 Steam，所以本分支没有宣称 Steam 客户端已验证。Steam/原生客户端
通常还需要 TUN/进程级分流，且更容易受到客户端证书策略影响。网页版已经覆盖角色、皮肤、
装扮和资源替换链路，是 macOS 上更稳定也更容易回滚的方案。

## 项目与跨平台

这不是另一种可安装的浏览器扩展，而是在原 MajsoulMax 核心上维护的
`codex/macos-modern` 兼容分支。分支名称保留了早期命名，现在也包含 Windows
网页版启动器。主要代码位置：

- `addons.py`：mitmproxy 入口、PAC 与 WebSocket 转发；
- `plugin/mod.py`：角色/皮肤注入和本地预览安全层；
- `plugin/update.py`：协议与官方资源版本校验；
- `liqi_new.py` 和 `proto/`：Liqi protobuf 解析；
- `scripts/run_macos_web.sh`：macOS 专用 Chrome 启动器。
- `scripts/run_windows_web.ps1`：Windows 专用 Chrome 启动器。

Python 核心和更新器跨平台；Windows 启动器会独立创建 Python 环境、定位 Chrome、
计算 mitmproxy CA 的 SPKI 白名单并使用相同 PAC 分流。具体见
[Windows 使用说明](README-Windows.md)。Windows 脚本已经过静态检查和跨平台核心测试，
仍需在真实 Windows 10/11 环境完成最终验证。

## 风险

它修改的是在线游戏客户端收到的数据，不是官方换肤接口。即使其他玩家通常仍看到账号真实
拥有的角色和皮肤，也不代表官方无法检测。请用小号测试，避免在排位、直播或有充值价值的
主账号上冒险；额外表情等明显越权行为尤其不建议开启。
