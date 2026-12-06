"""离线单元测试：不需要麦克风和模型，秒级跑完。

    python tools/unit_test.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import terms                     # noqa: E402
from app.pipeline import looks_wrong, looks_like_question   # noqa: E402
from app.profile import load_profile, select_relevant        # noqa: E402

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

    # 2. 问句判定
    check("问号", looks_like_question("你做过什么？"), True)
    check("疑问词", looks_like_question("为什么用 CAN"), True)
    check("讲讲", looks_like_question("讲讲你的项目"), True)
    check("陈述句", looks_like_question("我今天焊了三块板"), False)
    check("太短", looks_like_question("嗯"), False)

    # 3. 同音字与英文纠正
    check("机于", terms.correct("机于 CAN 总线")[0], "基于 CAN 总线")
    check("分布是", terms.correct("分布是架构")[0], "分布式架构")
    check("机遇不动", terms.correct("这是一个机遇")[0], "这是一个机遇")
    check("pyython", terms.correct("用pyython写脚本")[0], "用Python写脚本")
    check("lininux", terms.correct("在lininux上跑")[0], "在Linux上跑")
    check("BCU", terms.correct("双BCU电池管理")[0], "双ECU电池管理")
    check("GCC不动", terms.correct("用GCC编译")[0], "用GCC编译")
    check("type def", terms.correct("type defna")[0], "typedef")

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

    print(f"\n通过 {passed} 项，失败 {failed} 项")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
