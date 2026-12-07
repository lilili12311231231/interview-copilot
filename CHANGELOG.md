# 更新日志（Changelog）

本项目遵循 [语义化版本（Semantic Versioning）](https://semver.org/lang/zh-CN/)。

## [v1.1.0] - 2026-12-07

### 新增（Added）
- **Windows 桌面软件（`副屏面试助手.exe`）**：新增图形控制面板与无黑框启动器（`app/desktop.py` + `assets/app.ico` + `build_exe.bat`），双击即启动后台服务并自动以 Edge 无边框应用窗口打开提词器，退出控制面板时自动关闭后台服务。
- **离线局域网二维码连接**：新增纯 Python 零依赖 QR 码 SVG 生成器（`app/qr.py` + `GET /api/qr`），在 `/net` 页面展示可扫码二维码，全程离线可用、**无需 VPN**，支持在 WiFi 与 Windows 移动热点地址之间一键切换。

### 修复（Fixed）
- **抗 VPN 局域网 IP 检测**：重写 `app/netutil.py`，直接解析 Windows `ipconfig` 网卡名称，优先展示真实物理网卡（`WiFi（WLAN）`、`Windows 移动热点`、`以太网`），自动过滤 VPN 虚拟网卡（如 `US-FREE-*`、`Wintun`、`Clash`、`WireGuard`）和 `VMware/VMnet` 虚拟网卡，解决电脑开着 VPN 时手机地址识别为 `10.2.0.2` 连不上的问题。

## [v1.0.0] - 2026-12-07

### 新增（Added）
- **开箱即用网页配置弹窗（`⚙`）**：首次启动未填 API Key 时自动弹出设置窗口，内置 DeepSeek / 通义千问 / 智谱 GLM / Kimi / OpenAI 预设，支持「测试连通」「保存并立即生效（免重启）」及网页直接粘贴简历/拉取 GitHub 项目卡片。
- **版本号展示**：界面标题、设置弹窗、`/api/info`、WebSocket `hello` 及命令行启动横幅统一展示版本号。
- **手机端副屏体验重构**：适配 OPPO Find X8s+（`412×905` 竖屏 / `905×412` 横屏）与 `393×852` 视口，新增常驻三段回答模式切换（`要点 / 精简 / STAR`）、快捷按钮（`重答 / 重听 / 清屏`）、手机独立字号调节、实时语音转写预览条与下拉历史抽屉（点击任意转写句可直接触发作答）、OLED 深色提词分句排版。
- **持久化模式切换**：后端 `Pipeline.style` 与 WebSocket `set_style` 同步多端，自动作答保持当前所选风格。

### 优化（Changed）
- **语音识别与降噪升级**：`SenseVoiceSmall` 默认锁定 `funasr_language: zh` 并解析 `<|nospeech|>` / `<|BGM|>` / `<|Cough|>` 等原生事件标签，优先走本地缓存秒开；备用 `faster-whisper` 开启 Silero VAD 与 `beam_size=2`，底噪片段耗时从十余秒降至 11ms。
- **音频采集与 VAD**：48kHz→16kHz 改为频域抗混叠重采样，50ms 子帧双门限迟滞 VAD，拒绝单次敲击脉冲误触发，超过软上限遇到换气优先切句。
- **术语纠错与检索打分**：重构中英术语纠错（修复 `ID→PID`、`Modbus→MOS` 等误改，新增 `I方C→I2C`、`看总线→CAN总线`、`电源文波→电源纹波` 等口语规则）；检索过滤口语虚词二元组、支持连字符子词切分及卡片标题/技术栈加权。

### 修复（Fixed）
- 修复切换麦克风或指定设备时每 2 秒无限重开录音的 bug。
- 修复 `SOFT_WORDS` 将“I2C 优点缺点”“为什么选择 CAN”等技术题误路由到 HR 软性分支的 bug。
- 修复热更新 `profile.md` 未重建语义向量、启动预热期丢首句、问题多段拼接重复与乱序、移动端长答案无法滚动、局域网 HTTP 复制地址失效等问题。
- 修复 `llm.py` 超时异常空错误信息及 `selftest.py` 隐藏 LLM 错误的问题。

## [v0.1.0] - 2026-12-01

- 初始内部版本：WASAPI 回环采音 + FunASR / faster-whisper + 本地 BGE 语义检索 + DeepSeek 流式口播 + 桌面/手机副屏网页。
