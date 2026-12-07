# 副屏面试助手（Interview Copilot） `v1.1.0`

> 完整更新记录见 [CHANGELOG.md](CHANGELOG.md) · 全程本机运行，国内网络直连、**无需开 VPN**，除你配置的模型 API 外不上传任何数据。

面试官在会议里说话 → 本机 WASAPI 回环采音 → 本地语音转写（FunASR SenseVoice / faster-whisper）→ 检索个人简历与项目卡片 → 大模型流式生成口语化答案 → **实时显示在第二块屏幕或手机副屏**。

主屏继续放会议窗口，副屏（电脑副屏 / 手机浏览器）只放提词答案，眼睛扫一下就能接着讲。

![界面](docs/ui.png)

## 30 秒开箱使用（无需手改 YAML，无需 VPN）

需要 Windows 10/11 + Python 3.10+（3.14 实测可用）。

1. **双击软件启动**：双击桌面或项目根目录的 **`副屏面试助手.exe`**（或首次运行 **`build_exe.bat`** 一键打包，也可直接双击 **`启动面试助手.bat`**）。无黑框自动启动后台服务，并以独立应用窗口打开提词界面。
2. **网页填入 API Key**：首次未配置 Key 时会自动弹出 **`⚙ API 与模型设置`** 窗口，一键选择 **DeepSeek / 通义千问 / 智谱 GLM / Kimi / OpenAI** 预设，粘贴你的 API Key，点「测试连通」→「保存并立即生效」（免重启）。国内模型 API（DeepSeek / 通义千问 / 智谱 / Kimi）均直连可用，无需 VPN。
3. **手机扫码连接副屏**：点击控制面板里的 **「手机扫码连接（二维码）」**（或打开 `/net`），用手机直接扫码即可打开提词页（自动过滤 VPN / VMware 虚拟网卡，只显示真实 WiFi 或 Windows 热点地址）。若手机首次连不上，双击 **`开放手机访问.bat`** 放行 8777 端口即可；手机浏览器里点「添加到主屏幕」即可像原生 App 一样一键打开。
4. **导入简历（可选）**：在 `⚙` 设置弹窗底部的「候选人资料快速导入」粘贴简历或填 GitHub 用户名即可，也支持命令行导入 `pdf/docx`。

## 命令行启动

```powershell
cd interview-copilot
python -m pip install -r requirements.txt

# 1) 先看界面（不需要 key、不需要麦克风）
python -m app --demo

# 2) 看有哪些音频设备
python -m app --devices

# 3) 正式跑
python -m app
```

打开 http://127.0.0.1:8777 ，把窗口拖到第二块屏，按 **F11** 全屏（或点右上角「全屏」）。

## 导入简历和 GitHub 项目

两步：把简历文档和 GitHub 账号喂给它，生成 `profile.md`。

```powershell
python -m app profile --resume "C:\Users\你\Desktop\简历.docx" --github 你的GitHub用户名
```

- 简历支持 pdf / docx / md / txt（按段落和表格抽文本）
- GitHub 会取你**自己的**、非 fork 的仓库，按 star 和最近推送排序，前 8 个会把 README 摘要一起抓下来
- 生成的文件就是 `profile.md`，纯文本，可以直接改；改完重启服务就生效（服务运行中改也行，会自动重载）
- 没配 GitHub token 时限流 60 次/小时，`set GITHUB_TOKEN=ghp_xxx` 可以放开

生成出来长这样：

```markdown
## 简历原文
李嘉伟 / 嵌入式开发工程师（机器人方向）/ 武汉晴川学院 …
▍ 基于 CAN 总线的分布式电机控制系统（F407 主站 + F103 从站）
• 500 kbps 主从 CAN 组网，硬件滤波器只收 0x181 …

## 开源项目
### 项目：can-distributed-motor-control  ★0 · C · 2026-11-05
- 链接：https://github.com/…
- 一句话：基于 CAN 总线的分布式电机控制系统
- 技术栈：C
- README 摘要：主站只负责「发目标 + 收状态」，位置闭环在 SERVO42C 内部完成…
```

回答时是**按问题检索**的：简历全文常驻在 system prompt 里，项目清单给个目录，只有和当前问题最相关的 1–2 个项目才会把 README 摘要贴进上下文。所以 20 个项目也不会把窗口撑爆，而且界面上会显示「引用 · 某某项目」，能看出它参考了哪个。

## 配置（config.yaml）

```yaml
audio:
  source: loopback      # loopback=采集系统播放的声音（耳机里也能采到）；microphone=采集麦克风
  device: ""            # 设备名的一部分，留空=默认扬声器的回环设备

asr:
  provider: faster-whisper
  model: small          # tiny/base/small/medium，越大越准也越慢
  language: zh

llm:
  base_url: https://api.deepseek.com/v1
  api_key: "${DEEPSEEK_API_KEY}"     # 也可以直接写 key
  model: deepseek-chat

profile:
  file: profile.md      # 由 python -m app profile 生成
  resume: ""            # profile.md 不存在时的兜底文本
```

任何 OpenAI 兼容端点都能用：DeepSeek、通义千问、Kimi、OpenRouter、Ollama（`base_url: http://127.0.0.1:11434/v1`）。

## 三种用法

| 模式 | 命令 | 说明 |
|---|---|---|
| 演示 | `python -m app --demo` | 内置两轮问答，只用来看界面和交互 |
| 自动 | `python -m app` | 听到问句自动作答（默认） |
| 手动 | 关掉「自动作答」 | 只在输入框里打字提问，副屏当答案生成器 |

自动模式下判断「是不是问句」用的是疑问词 + 问号 + 「讲讲/说说」这类规则（`pipeline.py: looks_like_question`），不够聪明但延迟低；嫌误触发就把自动关掉。

## 副屏怎么放

1. 浏览器窗口拖到第二块屏
2. F11 全屏（或右上角「全屏」按钮）
3. 字号用右上角 `A+` `A-` 调，会记住
4. 只想扫一眼的话，字号 34–40px、答案分条最好读

主屏共享的是「屏幕 1」时，副屏不会出现在共享画面里。但**如果对方要求共享全部显示器，或者用的是会检测多屏的笔试/面试平台，这个方案会暴露**——这点先自己确认清楚。

## 本地识别模型（HuggingFace 下不动就用这个）

faster-whisper 默认从 HuggingFace 拉模型，国内基本拉不动。ModelScope 上有现成的 CTranslate2 版本，实测下载 480MB 只用 10 秒：

```python
# 下载到 models/faster-whisper-small
repo = "pengzhendong/faster-whisper-small"
base = f"https://www.modelscope.cn/api/v1/models/{repo}/repo?Revision=master&FilePath="
# 需要的文件：model.bin / config.json / tokenizer.json / vocabulary.txt
```

然后配置指向本地目录：

```yaml
asr:
  model: models/faster-whisper-small
  language: zh
  initial_prompt: "以下是普通话面试对话，请用简体中文转写。常见术语：CAN 总线、主站、从站、编码器、STM32、FreeRTOS。"
```

`initial_prompt` 有两个作用：把输出压成简体（不然经常蹦繁体字），以及把你的专业术语喂进去（实测能把「基于」纠正回来）。别写太长，会多占几十毫秒。

## 双档识别（快档 + 大模型兜底）

默认用 **SenseVoice**（阿里 FunASR 的中文语音模型）做主力，听不清时切 whisper-medium——按 **Alt+5** 就是「用大模型重听最后一句」，重听完自动用新文本重新作答。

```yaml
asr:
  provider: funasr                      # funasr(SenseVoice) | faster-whisper | openai
  model: iic/SenseVoiceSmall            # 首次启动自动从 ModelScope 下载（896 MB）
  fallback_model: models/faster-whisper-medium
  confidence_threshold: -1.1
```

换引擎的原因是实测差距很大（同一批中文提问，i7-13700H，CPU）：

| 引擎 | 单句识别 | 端到端 | 平均字错率 |
|---|---|---|---|
| whisper-small | 2.1–4.8 s | 5.5–6.7 s | 0.07 |
| **SenseVoice** | **0.22–0.32 s** | **1.2–1.5 s** | **0.06** |

字错率差不多，但速度快 8–10 倍，而且「定时期→定时器」这类错误它直接就能认对。代价是首次启动要加载 torch + 模型，约 15–30 秒（界面显示「识别 加载中」）。

想换回 whisper：把 `provider` 改成 `faster-whisper`、`model` 改成本地目录即可。

实测（i7-13700H，CPU int8）：

| 主力模型 | 单句识别 | 说完→屏幕出字 | 识别质量 |
|---|---|---|---|
| base | 0.77 s | **1.9 s** | 干净语音没问题，嘈杂环境会漏词 |
| small | 2.0 s | **3.0 s** | 更稳，但慢 |
| medium（兜底） | 5.7 s | — | 「简历了」→「简历里」、「机于」→「基于」都能纠正 |

重听会有 4–9 秒的等待（首次还要加载模型），所以别当默认档用。

## 求职意向（薪资、规划、反问）

HR 类问题（期望薪资 / 未来打算 / 你有什么想问我们的）和技术题走的不是同一套模板——技术题给要点，这类题必须给**你的真实数字和规划**，模型编不出来。

在 `profile.md` 里加一段，填自己的：

```markdown
## 求职意向

- 期望薪资：22-26k（嵌入式软件，武汉/合肥）
- 到岗时间：随时，可实习 6 个月
- 城市：武汉 / 合肥
- 职业规划：短期做扎实的嵌入式驱动与总线开发，3 年内独立负责一个模块
- 强项：硬件和固件一人做完，板子能自己调
- 反问清单：团队几个人 / 目前产品用哪套技术栈 / 新人前三个月主要交付什么
```

填了之后，问到薪资会先给「先问区间」再报你的数字；问规划给 3 年路径；问「有什么想问的」直接给 3 个能问出真信息的问题。

没填的话它只会说「按岗位区间谈」，不会瞎编数字。

## 检索：关键词 + 语义

题库有 30 张卡，光靠关键词匹配，换个说法就找不到（问“温度传感器”不该漏掉 NTC 那张卡）。

所以检索做了两层：

1. **关键词层**：中英分词 + 卡片长度归一 + 特殊加权（问“调试/偶发”时优先带排查类卡片）
2. **语义层**：本地 BGE-small-zh（95 MB，ModelScope 下载）把所有卡片编码成向量，问题来的时候算余弦相似度，按 6:4 的比例和关键词分融合

语义模型在后台线程加载（约 18 秒），**没加载好之前自动只用关键词**，不影响启动；模型目录不存在时也会静默降级。

想确认语义检索跑没跑起来：

```
GET http://127.0.0.1:8777/api/info     →  "retrieval": {"semantic": true}
```

## 识别质量：三道防线

现场会议音频比录音难得多（音量小、有回声、带宽被压缩）。除了换模型，代码里加了三道拦截：

1. **音量归一化** —— 每句先看峰值和 RMS，太小就拉上来。Whisper 对音量极其敏感，对方声音小一半，错误率翻倍。
2. **异常判据**（`looks_wrong`）—— 输出里出现假名、大段繁体、复读 prompt（"请用简体中文转写"），或者 2 秒以上的音频只出几个字，就判为不可靠：自动换大模型重听，还不行就丢掉这句，不拿错误文本去问模型。
3. **同音字纠正**（`app/terms.py`）—— 用拼音索引把「机于 / 机鱼」改回「基于」、「分布是」改回「分布式」。词表只收你简历和项目里真实出现过的词，并用 jieba 词典做保护，正常词不动（「机遇」不会被改成「基于」）。

三道防线的效果，可以用自带的对比工具验证：

```powershell
python tools/asr_bench.py docs/test-question.wav --models small,medium
# 报告写到 logs/asr-bench.txt
```

实测（同一句话，五种劣化条件）：

| 条件 | small | medium |
|---|---|---|
| 原声 | 全对 | 全对 |
| 音量 -28 dB | 「机于」→ 纠正回「基于」 | 全对 |
| 噪声 SNR 10 dB | 「简历离」 | 全对 |
| 电话带宽 300–3400 Hz | 「机鱼」→ 纠正回「基于」 | 全对 |
| 小声 + 噪声 + 带宽 | ✗ 复读 prompt，被拦截 | 大体正确 |

base 模型在同条件下会崩成「基于片、总线」「继续点力灵纳的线约线」，所以不做主力。

## 延迟预算

```
采音 → VAD 分句(停顿 650ms) → 识别(本地 small, 1–2s) → 模型首字(300–900ms) → 渲染
```

实测（SenseVoice / DeepSeek / i7-13700H）：

| 环节 | 耗时 |
|---|---|
| 模型加载（仅启动一次） | 15–30 s（torch + 896 MB 模型） |
| 一句话识别（5 秒音频） | **0.22–0.36 s** |
| 模型首字 | 0.6–1.0 s |
| 3–4 行小抄 | 1.2–2.3 s |
| **从对方说完到屏幕上出现字** | **约 1.3–1.6 s** |

瓶颈已经从「识别」挪到「等模型出字」上了：

| 模型 | 中文准确率 | CPU 单句耗时 | 建议 |
|---|---|---|---|
| tiny | 差 | 0.3–0.6s | 只用来试通链路 |
| base | 一般 | 0.6–1s | 笔记本应急 |
| small | 够用 | 1–2s | 默认 |
| medium | 好 | 3–6s | 有 GPU 再上 |

想更快：`compute_type: int8`、`language: zh`（别让它自动检测语言）、`vad_filter` 已经在用。
有 N 卡的话把 `asr.device` 改成 `cuda`、`compute_type` 改成 `float16`，能快 3–5 倍。

## 常见问题

**报 No module named 'soundcard' / 'httpx'**
依赖装在另一个 Python 里了。确认用的是同一个解释器：

```powershell
python -c "import sys; print(sys.executable)"
python -m pip install -r requirements.txt
```

装完再 `python -m app`。如果不想动全局环境（比如机器上还跑着 PlatformIO / 嵌入式工具链），用虚拟环境：

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m app
```

**模型下载很慢 / 卡住**
faster-whisper 首次运行会从 HuggingFace 拉模型，国内网络经常直接超时（我这边实测 `huggingface.co` 和 `hf-mirror.com` 都不通）。三个办法，任选一个：

1) 换镜像后再启动：

```powershell
$env:HF_ENDPOINT="https://hf-mirror.com"
python -m app
```

2) 手动下载 CTranslate2 格式的模型目录，然后让配置指向本地路径：

```yaml
asr:
  model: "D:/models/faster-whisper-small"   # 目录里要有 model.bin / config.json / tokenizer.json
```

3) 直接用云端识别（任意 OpenAI 兼容的 `/audio/transcriptions`）：

```yaml
asr:
  provider: openai
  base_url: https://api.siliconflow.cn/v1     # 或 OpenAI / Groq / DashScope 兼容模式
  api_key: "sk-..."
  model_name: FunAudioLLM/SenseVoiceSmall     # 换成你账号下可用的识别模型
```

云端识别的好处是省掉模型加载和本机 CPU；代价是每句话多一次网络往返，且音频要出本机。

**耳机里能听到面试官，但转写是空的**
`source` 必须是 `loopback`（采集系统播放的声音），不是 `microphone`。蓝牙耳机也走系统播放，一样能采到。

**把面试官的声音采进来了，也把我的声音采进去了**
用 `loopback` 时只采系统播放，不会采你自己的麦。如果切成了 `microphone`，你说的每句话也会被识别——关掉自动作答，或者换回 loopback。

**识别出来全是错字**
中文面试用 `small` 起步；把 `language` 固定成 `zh`；专用词（K8s、QPS）可以在 prompt 里给一两个示例。噪音大就调高 `audio.rms_threshold`。

**答案不像我说的话**
`profile.resume` 里写具体：公司、项目、你负责的部分、数字。模型只会用你给的材料，材料越空答案越像模板。

**同一句话被切成两半**
调大 `audio.silence_ms`（比如 900），代价是每次多等一点。

## 调试工具

```powershell
python tools/asr_bench.py docs/test-question.wav                 # 五种劣化条件下各模型表现
python -m app --devices                                          # 列出音频设备
```

运行日志在 `logs/session-*.jsonl`：每句识别（含耗时、置信度、模型）、每次回答（首字延迟、字数、引用了哪个项目）、每次自动纠正。开了 `asr.save_audio` 还会把每句音频存到 `logs/audio/`，测完可以离线复盘。

## 目录

```
app/
  audio.py     采音 + VAD 分句（soundcard / WASAPI 回环）
  asr.py       faster-whisper 本地识别，或 OpenAI 兼容云端识别
  llm.py       任意 OpenAI 兼容 /chat/completions 流式客户端
  pipeline.py  音频→文字→判断问句→生成→推送
  server.py    FastAPI + WebSocket + 静态页面
  config.py    配置加载（支持 ${ENV} 展开）
web/           副屏界面（原生 JS，无构建）
```

## 关于合规

这套东西本质是在面试中借助外部工具作答。多数公司的招聘条款把这类行为算作弊，被发现通常直接终止流程；录音还涉及知情同意（《个人信息保护法》、部分司法辖区的双方同意录音规定）。

当研究项目、自己做技术验证没问题；真拿去面试，风险自负。
