# 交接说明（给下一个开发者 / AI Agent）

> 最后更新：2026-12-06
> 项目路径：\`D:\DSH\interview-copilot\`

---

## 1. 这是什么

一个跑在 Windows 本机的**实时面试辅助工具**：采集系统回环音频 → 语音识别 → 判断是否是问题 → 检索个人简历/项目卡片 → 调大模型 → 在网页上给出可以直接念出口的答案。

**关键约束**：全程本地，除了调用用户自己配置的大模型 API，不上传任何数据。

**技术栈**：Python 3.14（兼容 3.10+）/ FastAPI + WebSocket / 原生 JS（无构建）/ FunASR SenseVoice / faster-whisper（备用）/ DeepSeek 或任意 OpenAI 兼容端点 / BGE-small-zh（本地语义检索）。

**规模**：约 2100 行代码，无数据库，无前端框架。

---

## 2. 快速开始

\`\`\`powershell
cd D:\DSH\interview-copilot
python -m app                 # 启动，默认 http://127.0.0.1:8777
python -m app --demo          # 演示模式，不接麦克风/模型
python -m app --beep          # 音频自检：播一声哔，确认回环采集
python -m app --port 8888     # 换端口
\`\`\`

| 命令 | 作用 |
|---|---|
| \`tools/unit_test.py\` | 24 项离线断言（不需要麦克风和模型），**改完必跑** |
| \`tools/selftest.py\` | 5 段 wav 走完整链路，检查识别 + 作答 |
| \`tools/asr_bench.py\` | ASR 速度基准 |
| \`tools/session_report.py\` | 解析 logs/session-*.jsonl 出统计 |
| \`启动面试助手.bat\` / \`停止.bat\` | 用户日常用 |
| \`开放手机访问.bat\` | 加防火墙规则（需管理员），让手机能连 |

---

## 3. 目录与模块职责

\`\`\`
interview-copilot/
├─ app/
│  ├─ __main__.py     CLI 入口：uvicorn 启动、--beep 自检、端口占用检查、打印手机地址
│  ├─ server.py       FastAPI：静态文件、WS 协议、/api/info、/api/net、/net 地址页
│  ├─ pipeline.py     ★核心：主循环、缓冲、ASR、问句判断、防抖、LLM、广播
│  ├─ audio.py        WASAPI 回环采集线程 + VAD 分段器（噪声底自适应、预卷、最大段长）
│  ├─ asr.py          ASR 抽象：funasr / faster-whisper / openai
│  ├─ terms.py        中文同音字 + 英文术语规范化（pyython→Python、BCU→ECU）
│  ├─ profile.py      解析 profile.md、卡片检索打分
│  ├─ embed.py        本地 BGE 语义检索（缺失时静默降级为关键词）
│  ├─ llm.py          OpenAI 兼容流式客户端
│  ├─ config.py       默认配置 + YAML 合并 + 环境变量展开
│  └─ netutil.py      取本机局域网 IP
├─ web/  index.html · app.js · style.css · net.html
├─ tools/             测试与诊断脚本
├─ docs/              自检音频、面试材料
├─ models/            不进 git：bge-small-zh 92MB、faster-whisper-* 最大 1.4GB
├─ logs/              session-*.jsonl（保留 20）、audio/（保留 400 段）
├─ config.yaml        ★含 API Key，已 gitignore
├─ profile.md         ★用户真实简历，已 gitignore
└─ 使用说明.md        面向普通用户（打包用）
\`\`\`

---

## 4. 数据流

\`\`\`
WASAPI 回环（audio.py 线程）
  → 队列 → pipeline._consume
      → 缓冲合并：未说完的句子挂起，6 秒内的下一段拼上
      → ASR（funasr，低置信升级 faster-whisper）
      → 质量闸门 looks_wrong：假名 / 复读 / prompt 回声 / 太短 → 丢弃
      → terms.correct：同音字 + 英文术语
      → looks_like_question
      → 防抖 _fire_question：短问 1.2s、长问 3s，且等到安静
      → ask：检索 → 拼 prompt（soft / bullets / star）→ LLM 流式
      → WS 广播 segment / refs / delta / answer_end
  → 前端渲染
\`\`\`

---

## 5. 关键实现细节（改之前务必读）

1. **问句防抖**：\`_fire_question(delay, gen)\` 用代次 \`_q_gen\` 防止被取消的任务重复作答；等待期间只要还在说话（\`audio.level > 0.012\`）就继续等，最多 8×0.7 秒。
2. **句子拼接**：\`_pending\` 存未说完的句子；\`_last_q_text\` 处理被切在词中间的尾首相接（12 秒窗口）。
3. **缓冲三阈值**：<0.45s 丢、≥0.7s 送 ASR、等不到下一段 0.8s 后强制冲刷——必须一起改。
4. **质量闸门** \`looks_wrong\`：命中就丢、不进转写。改判据前先跑 unit_test 里的 6 个用例。
5. **术语纠正**：中文用 pypinyin + jieba 词边界（\`_cuts_word\` 防「里用→利用」）；英文按编辑距离（3 字母只允许差 1，防 ECU→GCC）。
6. **检索**：关键词分 + 语义分（BGE，权重 1.2×归一化）融合；<150 字的空壳卡不参与。
7. **Prompt 三支**：soft / bullets / star。答案要求第一人称口语、60–100 字、禁箭头和名词堆叠，见 \`pipeline._messages\`。
8. **音频线程**：队列满丢最旧，绝不阻塞采集（put_nowait）。
9. **绑定地址**：\`ui.host\` 默认 0.0.0.0（手机要连）；只给本机用改 127.0.0.1。
10. **模型加载**：funasr 首次 20–30 秒、语义模型后台 18 秒，都不阻塞启动。

---

## 6. 配置（config.yaml）

| 段 | 关键字段 | 说明 |
|---|---|---|
| audio | source / silence_ms / max_segment_ms / preroll_ms | loopback 采系统声音；三个 VAD 阈值互相牵制 |
| asr | provider / model / funasr_language / fallback_model | fallback 为空则 Alt+5 不可用 |
| llm | base_url / api_key / model | 任意 OpenAI 兼容端点 |
| profile | file | 默认 profile.md |
| ui | host / port / auto_answer / answer_style | host=0.0.0.0 才能手机访问 |

---

## 7. 已知问题 / TODO

**功能**

- [ ] 无鉴权：同一局域网内任何人打开 8777 都能看（内网可接受，公网不行）
- [ ] 只有 http，手机拿不到 Wake Lock，只能靠系统「自动锁屏」设置
- [ ] 长问题切在极端位置时仍可能分两段（已缓解，未根治）
- [ ] 卡片超 100 张后建议换向量库（faiss / sqlite-vec）
- [ ] 没有显式多轮会话管理，靠 4 秒窗口 + 上一问拼接
- [ ] PDF 简历自动转卡片只做了一半（profile 子命令）

**工程**

- [ ] 刚建 git，无 CI；回归靠 unit_test + selftest
- [ ] Windows 专属（WASAPI / winsound / bat），未做跨平台
- [ ] logs 轮转按数量，够用但不优雅

---

## 8. 开发约定

1. 改完必跑 \`python tools/unit_test.py\` 和 \`python tools/selftest.py\`。
2. **不要**用「读整个文件再写回」改 \`profile.md\`（>50KB 时读会截断，历史事故：丢过两张卡），要用追加。
3. 不要提交 \`config.yaml\`、\`profile.md\`、\`models/\`、\`logs/\`。
4. 打包产物：\`D:\DSH\面试助手-v1.0.zip\`（占位 Key + 模板简历）。
5. 改 UI 后用 393×852 视口检查手机布局。

---

## 9. 当前状态（2026-12-06）

- 服务默认未运行；启动后监听 0.0.0.0:8777
- 单元测试 24/24，自检 5/5
- 语义检索已启用（models/bge-small-zh 存在）
- 手机端布局与 /net 地址页可用
