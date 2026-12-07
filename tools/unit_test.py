"""离线单元测试：不需要麦克风和模型，秒级跑完。

    python tools/unit_test.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np

from app import config as config_mod      # noqa: E402
from app import terms                     # noqa: E402
from app.audio import _Segmenter, resample                   # noqa: E402
from app.pipeline import Pipeline, _looks_unfinished, looks_wrong, looks_like_question   # noqa: E402
from app.profile import is_project_card, load_profile, select_relevant        # noqa: E402

passed = failed = 0


def check(name: str, got, want) -> None:
    global passed, failed
    if got == want:
        passed += 1
    else:
        failed += 1
        print(f"FAIL {name}: got={got!r} want={want!r}")


def main() -> int:
    prof = load_profile(ROOT / "profile.md")
    terms.build(prof["resume"] + " " + " ".join(c.get("readme", "") for c in prof["cards"]))

    # 1. 质量判定
    check("正常句", looks_wrong("你简历里那个基于CAN总线的项目", "zh", "以下是普通话", 5.0), False)
    check("复读prompt", looks_wrong("请用简体中文转写。", "zh", "以下是普通话", 5.0), True)
    check("假名", looks_wrong("Beyonetは負責哪些", "zh", "", 5.0), True)
    check("复读", looks_wrong("卡啦啦啦啦啦啦啦啦", "zh", "", 5.0), True)
    check("太短", looks_wrong("好的", "zh", "", 6.0), True)
    check("短但音频短", looks_wrong("负责", "zh", "", 0.8), False)
    check("纯标点噪声", looks_wrong(".", "zh", "", 0.9), True)
    check("英文语气碎片", looks_wrong("The.", "zh", "", 1.0), True)
    check("英文客套幻觉", looks_wrong("Thank you.", "zh", "", 1.1), True)
    check("字幕幻觉", looks_wrong("请不吝点赞 订阅 转发 打赏支持明镜与点点栏目", "zh", "", 5.0), True)
    check("长句夹带prompt", looks_wrong("CAN 总线, 从站, 以下是普通话面试对话，请用简体中文转写。", "zh", "", 5.0), True)
    check("半句带句号待拼", _looks_unfinished("你能不能详细讲一下你在。"), True)
    check("完整句不待拼", _looks_unfinished("请介绍一下你负责的那个电池管理项目。"), False)

    # 2. 问句判定
    check("问号", looks_like_question("你做过什么？"), True)
    check("疑问词", looks_like_question("为什么用 CAN"), True)
    check("讲讲", looks_like_question("讲讲你的项目"), True)
    check("陈述句", looks_like_question("我今天焊了三块板"), False)
    check("太短", looks_like_question("嗯"), False)
    check("试音问候不触发", looks_like_question("喂，你好，可以听见吗？"), False)
    check("面试官介绍职责不误触发", looks_like_question("我们能够独立去负责一些模块。"), False)
    check("第二人称经历触发", looks_like_question("你有了解过485通信。"), True)

    # 3. 同音字与英文纠正
    check("机于", terms.correct("机于 CAN 总线")[0], "基于 CAN 总线")
    check("分布是", terms.correct("分布是架构")[0], "分布式架构")
    check("机遇不动", terms.correct("这是一个机遇")[0], "这是一个机遇")
    check("pyython", terms.correct("用pyython写脚本")[0], "用Python写脚本")
    check("lininux", terms.correct("在lininux上跑")[0], "在Linux上跑")
    check("BCU", terms.correct("双BCU电池管理")[0], "双ECU电池管理")
    check("GCC不动", terms.correct("用GCC编译")[0], "用GCC编译")
    check("type def", terms.correct("type defna")[0], "typedef")
    check("typedef不吞中文", terms.correct("讲一下type def关键字")[0], "讲一下typedef关键字")
    check("文波纠错", terms.correct("电源文波和顺泰响应")[0], "电源纹波和瞬态响应")
    check("I方C纠错", terms.correct("讲一下F方C总结和iphoneC总线的原理")[0], "讲一下I2C总线和I2C总线的原理")
    check("看总线纠错", terms.correct("485跟那个看总线在电器特性和主网方式上的区别")[0], "485跟那个CAN总线在电气特性和组网方式上的区别")
    check("ID不误改PID", terms.correct("IDID越小，看的ID优先级越高")[0], "ID越小，CAN的ID优先级越高")
    check("ESP32S3纠错", terms.correct("说一下你那个DSP3自3的项目")[0], "说一下你那个ESP32-S3的项目")
    check("Modbus不误改MOS", terms.correct("用Modbus和SOH以及PDO通信")[0], "用Modbus和SOH以及PDO通信")
    check("嵌入师纠错", terms.correct("嵌入师软件开发")[0], "嵌入式软件开发")

    # 3b. 抗混叠重采样与迟滞 VAD
    t48 = np.arange(48000, dtype=np.float32) / 48000.0
    sig_1k = 0.5 * np.sin(2 * np.pi * 1000 * t48)
    sig_12k = 0.5 * np.sin(2 * np.pi * 12000 * t48)
    y_1k = resample(sig_1k, 48000, 16000)
    y_12k = resample(sig_12k, 48000, 16000)
    check("重采样保留1kHz", 0.32 < float(np.sqrt(np.mean(y_1k ** 2))) < 0.39, True)
    check("重采样滤除12kHz混叠", float(np.sqrt(np.mean(y_12k ** 2))) < 0.01, True)
    seg = _Segmenter({"block_ms": 250, "silence_ms": 650, "min_segment_ms": 500,
                      "preroll_ms": 300, "rms_threshold": 0.004}, 16000)
    click = np.zeros(4000, dtype=np.float32)
    click[:400] = 0.08  # 仅 25ms 的鼠标点击脉冲
    outs = seg.feed(click) + seg.feed(np.zeros(12000, dtype=np.float32))
    check("单次点击脉冲不触发识别", len(outs), 0)

    # 4. 检索
    have = {c["name"] for c in prof["cards"]}
    for query, expect in (("volatile 用在什么场景", "c-keywords"),
                          ("NTC 是干嘛的", "bms-ntc"),
                          ("全向轮小车的运动学怎么算", "omni-fpv-car"),
                          ("机于CAN总线的分布式电机控制", "can-distributed-motor-control")):
        if expect not in have:      # 换了 profile.md 就没有这些卡，跳过而不是报错
            print(f"skip 检索：没有卡片 {expect}")
            continue
        names = [c["name"] for c in select_relevant(prof["cards"], query, 2)]
        check(f"检索 {expect}", expect in names, True)
    check("空壳卡不参与", all(c["name"] not in ("daliy_learning_notes", "reimagined-disco")
                              for c in select_relevant(prof["cards"], "学习笔记", 3)), True)
    spoken_hw = select_relevant(prof["cards"], "我看你做了好多个板子，在做这个板电路设计的时候，你的设计逻辑是什么？", 2)
    check("口语硬件题不误中客诉卡", all(c["name"] not in ("fae-escalation", "manager-round") for c in spoken_hw), True)

    # 5. Prompt 分支路由与清屏状态
    cfg = config_mod.load()
    async def _noop(_p): pass
    pipe = Pipeline(cfg, _noop, demo=True)
    m_i2c = pipe._messages("讲一下I2C的优点和缺点", "normal", [])[0]["content"]
    m_can = pipe._messages("为什么选择用CAN？", "normal", [])[0]["content"]
    m_hr = pipe._messages("说说你的优点和缺点", "normal", [])[0]["content"]
    check("I2C优缺点不走HR分支", "这不是技术题" not in m_i2c and "性格热情开朗" not in m_i2c, True)
    check("为什么选CAN不走HR分支", "HR / 软性问题" not in m_can, True)
    check("个人优缺点走HR分支", "HR / 软性问题" in m_hr and "性格热情开朗" in m_hr, True)
    if "omni-fpv-car" in have:
        check("项目清单含FPV小车", "omni-fpv-car" in m_i2c and "daliy_learning_notes" not in m_i2c, True)
    check("项目卡识别准确", is_project_card({"name": "omni-fpv-car", "readme": "x" * 200})
          and not is_project_card({"name": "hw-pll", "readme": "x" * 200}), True)
    pipe.last_question = "旧问题"
    pipe.last_answer = "旧回答"
    pipe._pending = "半截话"
    pipe.clear()
    check("清屏彻底重置状态", (pipe.last_question, pipe.last_answer, pipe._pending), ("", "", ""))
    pipe.set_style("star")
    check("模式持久化到snapshot", pipe.snapshot().get("style"), "star")
    m_star = pipe._messages("讲讲你调试最难的问题", "star", [])[0]["content"]
    check("STAR模式指令生效", "情境：" in m_star and "结果：" in m_star, True)

    # 6. 抗 VPN 局域网检测与离线二维码生成
    from app.netutil import _classify
    from app.qr import to_svg
    check("VPN网卡被标记为虚拟", _classify("US-FREE-8-v6", "10.2.0.2")[0], 9)
    check("VMware网卡被标记为虚拟", _classify("VMware Network Adapter VMnet8", "192.168.64.1")[0], 9)
    check("WLAN识别为物理WiFi", _classify("WLAN", "10.59.120.169")[0], 0)
    check("Windows热点识别为物理", _classify("以太网 2", "192.168.137.1")[0], 1)
    svg = to_svg("http://10.59.120.169:8777")
    check("离线QR码生成有效SVG", svg.startswith("<svg") and svg.endswith("</svg>") and "M" in svg, True)

    print(f"\n通过 {passed} 项，失败 {failed} 项")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
