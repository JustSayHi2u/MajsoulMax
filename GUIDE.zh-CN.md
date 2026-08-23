# MajsoulMax 使用与配置说明

这份说明对应 `JustSayHi2u/MajsoulMax` 的 `codex/macos-modern` 分支。当前推荐方案是
macOS 或 Windows 网页版和隔离的专用 Chrome；Steam 方案尚未实机验证。

> 本项目通过本地中间人代理修改游戏客户端收到的数据，不是官方换肤接口。安全预览只能
> 减少异常请求，不能保证账号不被处罚。插件环境只建议登录测试号；正式号应使用完全关闭
> 插件后的官方客户端。

## 一、直接启动和停止

首次安装或换新电脑：

```zsh
git clone -b codex/macos-modern https://github.com/JustSayHi2u/MajsoulMax.git
cd MajsoulMax
./scripts/setup_macos.sh
./scripts/run_macos_web.sh
```

Windows 10/11 首次安装，双击 `scripts\setup_windows.cmd`；之后双击
`scripts\run_windows_web.cmd` 启动，双击 `scripts\stop_windows.cmd` 停止。它只给专用
Chrome 设置 PAC 和 CA 公钥白名单，不改系统代理、不导入 Windows 根证书，也不需要
Clash。完整说明与排障见 [README-Windows.md](README-Windows.md)。

这台 Mac 已经安装完成，平时直接运行：

```zsh
cd "/Users/raybourne/Documents/娱乐/MajsoulMax"
./scripts/run_macos_web.sh
```

启动器会打开一个隔离的专用 Chrome，并让它通过 `127.0.0.1:23410` 本地代理访问
雀魂。日常 Chrome 和系统代理不会被修改。游戏期间请保持启动器终端窗口运行。

结束时先关闭专用 Chrome，再执行：

```zsh
./scripts/stop_macos.sh
```

确认代理已经完全停止：

```zsh
lsof -nP -iTCP:23410 -sTCP:LISTEN
```

最后一条没有输出才表示端口已释放。

## 二、游戏更新后怎么做

正常情况下仍然只需重新启动：

```zsh
./scripts/stop_macos.sh
./scripts/run_macos_web.sh
```

启动时会依次：

1. 检查 `JustSayHi2u/MajsoulData` 最新 Release；
2. 校验并下载新的 `max_data.yaml` 和 `liqi.desc`；
3. 对比官方 Unity `productVersion` 和 AssetBundle Hash；
4. 如果官方更新快于 Release，尝试通过已登录的 GitHub CLI/Token 主动触发数据流水线；
5. 最多等待 30 分钟并自动轮询，拿到匹配 Release 后重建清单并继续启动；
6. 只有流水线失败或等待超时才安全停止，始终不会用旧数据绕过校验。

自维护流水线每 15 分钟做一次轻量哈希检查；只有发现变化时才运行完整提取与审计：

- [MajsoulData Actions](https://github.com/JustSayHi2u/MajsoulData/actions)
- [MajsoulData Releases](https://github.com/JustSayHi2u/MajsoulData/releases)

游戏刚更新时，日志会显示“正在等待自动流水线生成安全数据”，正常情况下无需退出或
再次执行启动命令。不要关闭 `strict_freshness`。新增角色、皮肤、语音通常可以自动
提取；如果官方大改协议、AssetBundle 或加密方式，自动流程会超时并安全停止，此时才
需要人工更新提取代码。

GitHub 可能暂停长期没有仓库活动的定时工作流。如果发现数周没有运行记录，进入 Actions
页面重新启用并手动执行一次 `Data Update`。

## 三、配置文件一览

### `config/settings.yaml`

控制插件模块和自动更新。推荐保持：

```yaml
plugin_enable:
  mod: true
  helper: false
  replace: false
liqi:
  auto_update: true
  strict_freshness: true
  update_wait_seconds: 1800
  update_poll_seconds: 45
  trigger_data_workflow: true
  github_token: ''
```

| 配置 | 作用 | 推荐值 |
| --- | --- | --- |
| `mod` | 本地角色、皮肤、装扮和语音预览 | `true` |
| `helper` | 将牌局发送给麻将助手 | `false` |
| `replace` | 按 URL 替换本地静态资源 | `false` |
| `auto_update` | 启动时检查数据 Release | `true` |
| `strict_freshness` | 数据与官方版本不一致时拒绝启动 | `true` |
| `update_wait_seconds` | 官方热更新后等待安全 Release 的最长时间 | `1800` |
| `update_poll_seconds` | 等待期间检查 Release 的间隔 | `45` |
| `trigger_data_workflow` | 有 GitHub CLI/Token 时主动触发数据流水线 | `true` |
| `github_token` | GitHub API 令牌 | 保持空白 |

不要手动修改 `liqi_version`。它会在资源校验和安装成功后自动更新。

### `config/settings.mod.yaml`

控制本地预览。`codex/macos-modern` 会在每次启动时强制恢复以下安全项：

```yaml
config:
  preview_only: true
  nickname: ''
  emoji: false
  bianjietishi: false
  show_server: false
  verified: 0
  anti_replace_nickname: false
  safe_mode: false
  random_character:
    enabled: false
    pool: []
```

即使手动改成危险值，启动后也会恢复。不要从旧版 MajsoulMax 复制关闭
`preview_only` 的配置。

以下内容可以在游戏界面内选择，插件会保存到本机配置：

| 配置 | 作用 |
| --- | --- |
| `character` | 当前看板角色 |
| `characters` | 每个角色对应的皮肤 |
| `title` | 本机显示称号 |
| `loading_image` | 加载插图列表 |
| `views` / `views_index` | 装扮页内容及当前页 |
| `star_chars` | 本机星标角色 |
| `hidden_characters` | 本机隐藏角色 |

这些选择不会改变服务器真实持有数据。需要进行真实培养、送礼、开箱、领取活动奖励或修改
正式账号资料时，应关闭专用 Chrome 和代理，改用官方客户端。

### 纯本地昵称和段位

本地昵称可在大厅和牌桌显示；本地段位只在服务器已准入的牌桌中显示。
大厅必须保留服务器真实段位，因为客户端用同一字段判断可进入的匹配场：

```yaml
config:
  local_display:
    nickname: ''
    rank_4p:
      id: 0
      score: 0
    rank_3p:
      id: 0
      score: 0
```

`nickname` 留空显示真实昵称，`id: 0` 保留真实段位。常用段位 ID：

| 段位 | 四麻 ID | 三麻 ID |
| --- | --- | --- |
| 初心一～三 | `10101`～`10103` | `20101`～`20103` |
| 雀士一～三 | `10201`～`10203` | `20201`～`20203` |
| 雀杰一～三 | `10301`～`10303` | `20301`～`20303` |
| 雀豪一～三 | `10401`～`10403` | `20401`～`20403` |
| 雀圣一～三 | `10501`～`10503` | `20501`～`20503` |
| 魂天 | `10601` | `20601` |

`score` 是纯本地显示数值，不会改变真实段位积分。它和段位 `id`
都不会写入登录大厅的账号等级字段，因此场次按钮和服务器准入仍以真实段位为准。
终局结算不会应用这些本地值，始终
显示服务器真实称号、段位、总分及本局加减分，避免结算动画前后跳分。终局人物好感度
则只在服务器到本机的响应中保持五级满好感；服务器仍对真实主角色正常结算好感度，
其他奖励字段保持原样。

离开结算页返回大厅时，客户端会重新读取一次本人账号资料。插件只对紧随本局结算的
这一次入站响应恢复本地看板娘、皮肤和外观缓存，同时保留服务器真实段位、分数和奖励；
平时手动打开个人资料页仍显示服务器真实资料，不会再次触发这次大厅恢复逻辑。

新版客户端的本人资料页可能沿用大厅中的本地段位，并按该段位查找统计条目。插件只在
查看本人资料时，为 `local_display` 的四麻/三麻段位增加本地兼容索引；索引中的统计
数字仍复制自服务器真实段位/总计，服务器原始记录保持不变，查看其他玩家的资料也不会
修改。

### 自动生成文件

以下文件由更新器维护，不要手工修改：

- `config/max_data.yaml`：角色、皮肤、装扮、物品和语音等官方 ID；
- `config/title_catalog.json`：与当前数据版本及区服绑定、确认存在图片资源的称号 ID；
- `config/item_catalog.json`：与当前数据版本及区服绑定、确认存在图片资源的装扮 ID，
  用于排除官方明确标记“已过期”的墓碑、已超过 `item_expire` 的限时条目、
  其他区服/缺图残留，并合并视觉相同的历届赛事头像框。文件中的 `excluded`
  保留每种排除原因和 ID，方便复查；
- `proto/liqi.desc`：当前 Liqi protobuf 协议描述符。

需要对官方当前 AssetBundle 做完整复查时，在同级 `MajsoulData` 仓库运行：

```zsh
cd "/Users/raybourne/Documents/娱乐/MajsoulData"
.venv/bin/python scripts/audit_resources.py
```

该审计会检查角色与皮肤的 Bundle 依赖、当前区服称号/装扮/加载图的实际图片、
装扮动画资源、音乐表和角色语音表引用；发现剩余的缺失依赖时以非零状态退出。
`MajsoulData` 的 GitHub Actions 也会在每次更新后自动运行它。

MajsoulData 的新 Release 标签格式为
`文档版本-Unity版本-bundle_hash`。官方只替换 Bundle 而不提升其他版本号时，也会发布
新的数据标签；旧的 `文档版本-Unity版本` 标签仍可被插件读取。

## 四、安全预览的边界

当前分支会在本地处理角色、皮肤、称号、装扮、培养、背包和活动等可能引用伪数据的写入
请求，不把它们发送给服务器；额外对局表情也被禁用和拦截。正常出牌、结算和房间状态包
保持原样。

这仍然不是“免检测”方案：TLS/WebSocket 由本地代理转发，客户端收到的数据也被修改，
官方可能通过未知遥测、规则更新或延迟审核采取措施。测试号运行正常不能证明正式号安全。

推荐账号隔离方式：

- 专用 Chrome 只登录测试号；
- 正式号只登录官方 Steam 或普通未代理浏览器；
- 正式号登录前关闭专用 Chrome、执行 `stop_macos.sh`，并确认 `23410` 没有监听；
- Windows 正式号登录前关闭专用 Chrome、执行 `stop_windows.cmd`，并用
  `Get-NetTCPConnection -LocalPort 23410` 确认没有监听；
- 不在插件环境中排位、比赛、直播、充值或进行真实背包/活动操作；
- 不开启额外表情或旧版服务器伪写功能。

## 五、自检、日志和排障

离线自检不会连接游戏：

```zsh
MAJSOULMAX_OFFLINE=1 .venv/bin/python scripts/doctor.py
```

查看代理日志：

```zsh
tail -f logs/proxy.log
tail -f logs/proxy.log | grep -E 'fetchInfo|fetchCharacterInfo|modify|安全停止'
```

`http://127.0.0.1:23410/` 是代理入口，不是网页，直接打开出现 502 属于正常现象。

默认日志只记录消息 ID、RPC 方法名和是否修改，不记录完整请求正文。不要开启或分享包含
登录过程的详细协议日志；也不要提交 `config/settings*.yaml`、`logs/` 或 `.runtime/`。

常见问题：

- **首次加载较慢**：专用 Chrome 正在建立独立的官方 AssetBundle 缓存，后续会更快；
- **提示线上资源已更新**：等待 MajsoulData Actions 和 Release 跟进，再重新启动；
- **代理启动失败**：先执行 `stop_macos.sh`，再查看 `logs/proxy.log`；
- **角色或皮肤未更新**：确认最新 Release 同时包含 `max_data.yaml` 和 `liqi.desc`；
- **需要官方最新资源**：不要使用 `MAJSOULMAX_OFFLINE=1`。

## 六、项目、备份与恢复

云端仓库：

- [JustSayHi2u/MajsoulMax](https://github.com/JustSayHi2u/MajsoulMax)
- [JustSayHi2u/MajsoulData](https://github.com/JustSayHi2u/MajsoulData)

本地完整备份：

- `雀魂插件备份/MajsoulMax-full-2026-08-21-item-assets.bundle`
- `雀魂插件备份/MajsoulData-full-2026-08-21-item-assets.bundle`

从 bundle 恢复示例：

```zsh
git clone "/Users/raybourne/Documents/娱乐/雀魂插件备份/MajsoulMax-full-2026-08-21-item-assets.bundle" MajsoulMax-restored
```

本地私有配置、日志、Chrome 缓存和登录状态已被 `.gitignore` 排除，不会随 Git 推送。
