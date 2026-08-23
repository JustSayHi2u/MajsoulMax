# 雀魂 MAX：Windows 网页版

本说明对应 `JustSayHi2u/MajsoulMax` 的 `codex/macos-modern` 分支。虽然分支名称保留了
早期的 macOS 命名，当前 Python 核心与网页启动器同时支持 Windows。

> 本项目通过本地中间人代理修改游戏客户端收到的数据，不是官方换肤接口。
> 安全预览只能减少异常请求，不能保证账号不被处罚。请只使用测试号。

## 环境要求

- 64 位 Windows 10 或 Windows 11；
- Google Chrome；
- Python 3.12 或更高版本，安装时勾选 `Add Python to PATH`；
- PowerShell 5.1 或更高版本。

当前 Windows 启动器不需要 Clash/Mihomo，不修改系统代理，也不向 Windows 证书库
导入根证书。它创建隔离的 Chrome 用户目录，并通过 PAC 只把雀魂 Liqi 网关交给
`127.0.0.1:23410`；官方图片、音频和 AssetBundle 仍由 Chrome 从官方 CDN 直连下载。

## 首次安装

下载或克隆当前维护分支：

```powershell
git clone -b codex/macos-modern https://github.com/JustSayHi2u/MajsoulMax.git
cd MajsoulMax
```

然后双击：

```text
scripts\setup_windows.cmd
```

安装器会创建 `.venv`、安装锁定的依赖并运行离线自检。`.cmd` 只为当前 PowerShell
进程使用 `ExecutionPolicy Bypass` 来运行仓库内脚本，不会修改系统执行策略。

## 启动与停止

双击：

```text
scripts\run_windows_web.cmd
```

启动器会先联网检查自维护的 `JustSayHi2u/MajsoulData` 最新 Release，并核对官方
Unity 版本和 AssetBundle Hash；一致后启动专用 Chrome。第一次会创建独立缓存，加载
速度通常比后续慢。游戏期间保持启动窗口开启。

结束时先关闭专用 Chrome，再双击：

```text
scripts\stop_windows.cmd
```

也可在 PowerShell 中直接执行：

```powershell
.\scripts\setup_windows.ps1
.\scripts\run_windows_web.ps1
.\scripts\stop_windows.ps1
.\scripts\doctor_windows.ps1
```

## 证书与浏览器隔离

mitmproxy 首次启动会在 `%USERPROFILE%\.mitmproxy` 生成本机 CA。启动器只计算该 CA
公钥的 SHA-256 SPKI，并通过 Chrome 的
`--ignore-certificate-errors-spki-list` 参数传给专用 Chrome。它不会使用范围更大的
`--ignore-certificate-errors`，也不会把 CA 安装到 Windows 的“受信任的根证书”中。

专用 Chrome 数据保存在 `.runtime\chrome-profile-windows`。普通 Chrome、Edge、Steam
和其他程序不会使用本项目的 PAC。不要在专用 Chrome 中登录正式账号或访问无关网站。

完成一局返回大厅时，插件会在紧随结算的本人账号刷新中恢复本地看板娘和外观缓存；
服务器真实段位、分数及奖励保持不变，平时手动打开个人资料页也不会触发这次恢复逻辑。

## 更新与官方新资源

游戏更新后正常停止并重新启动即可。联网启动会：

1. 检查 `JustSayHi2u/MajsoulData` 最新 Release；
2. 校验并下载 `max_data.yaml` 与 `liqi.desc`；
3. 对比官方客户端版本和 AssetBundle Hash；
4. 数据不一致时主动触发可用的数据流水线，并最多等待 30 分钟；
5. 匹配 Release 发布后自动继续，只有失败或超时才安全停止。

定时监控每 15 分钟检查一次官方哈希；安装并登录 GitHub CLI 后，启动器还可以立即触发
自维护流水线。启动器本身默认等待代理 2100 秒，可用环境变量
`MAJSOULMAX_STARTUP_TIMEOUT` 调整。不要为绕过刚更新后的等待而关闭
`strict_freshness`。需要离线排障时可运行：

```powershell
.\scripts\run_windows_web.ps1 -Offline
```

离线模式不保证资源为官方最新版本，不适合日常使用。

## 配置、日志与排障

配置与 macOS 共用：

- `config\settings.yaml`：保持 `mod: true`、`helper: false`、`replace: false`；
- `config\settings.mod.yaml`：本地角色、皮肤、称号、装扮、昵称和段位显示；
- `config\max_data.yaml` 与 `proto\liqi.desc`：由更新器维护，不手工修改。

日志位置：

```text
logs\proxy.log
logs\proxy-error.log
```

常见问题：

- 找不到 Python：安装 Python 3.12+，或设置 `MAJSOULMAX_PYTHON` 为 python.exe 完整路径；
- 找不到 Chrome：安装 Chrome，或设置 `MAJSOULMAX_CHROME_BIN` 为 chrome.exe 完整路径；
- 端口占用：运行 `scripts\stop_windows.cmd`，再检查
  `Get-NetTCPConnection -LocalPort 23410`；
- 页面证书错误：关闭全部专用 Chrome 窗口，再重新运行启动器；不要手工安装旧 CA；
- 提示数据过期：等待 MajsoulData Actions 发布匹配版本，不要使用正式号继续测试。

把项目迁移到另一台 Windows 电脑时，复制或重新克隆仓库即可，但不要复制 `.venv`、
`.runtime`、`logs`。如需保留本地选择，只复制自己的 `config\settings*.yaml`，然后重新
运行 `setup_windows.cmd`。

## 当前验证边界

Windows 脚本已接受仓库测试、Python 核心测试和安全参数静态检查，但维护者当前没有可用的
Windows 10/11 实机，因此还不能宣称完成真实浏览器登录验证。首次使用请继续采用测试号；
如果启动失败，保留 `proxy.log` 与 `proxy-error.log` 中不含登录正文的片段用于排障。

Steam 版不在本启动器范围内。Steam 通常需要 Clash/Mihomo TUN、进程分流及单独证书策略，
当前仍不建议启用。
