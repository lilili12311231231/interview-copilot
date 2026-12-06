"""把 logs/session-*.jsonl 整理成一份可读的测试报告。

用法：
    python tools/session_report.py            # 最近一次
    python tools/session_report.py <jsonl>
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "logs"


def load(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def main() -> int:
    if len(sys.argv) > 1:
        path = Path(sys.argv[1])
    else:
        files = sorted(LOGS.glob("session-*.jsonl"))
        if not files:
            print("没有找到会话日志")
            return 1
        path = files[-1]

    rows = load(path)
    print(f"报告：{path.name}    共 {len(rows)} 条事件")
    print("=" * 72)

    levels = [r for r in rows if r.get("ev") == "level"]
    segs = [r for r in rows if r.get("ev") == "segment"]
    answers = [r for r in rows if r.get("ev") == "answer"]
    fixes = [r for r in rows if r.get("ev") == "fix"]
    drops = [r for r in rows if r.get("ev") == "drop"]
    errors = [r for r in rows if r.get("ev") == "error"]
    status = [r for r in rows if r.get("ev") == "status"]

    # ---------- 音频 ----------
    print("\n【1】采音")
    if levels:
        vals = [r.get("v") or 0 for r in levels]
        silent = sum(1 for v in vals if v < 0.002)
        print(f"  采样 {len(vals)} 次，其中静音 {silent} 次（{silent/len(vals)*100:.0f}%）")
        print(f"  电平范围 {min(vals):.4f} ~ {max(vals):.4f}")
        stalls = levels[-1].get("stalls")
        print(f"  累计卡顿：{stalls}")
        if silent / len(vals) > 0.8:
            print("  ⚠ 大部分时间是静音：检查会议音量/输出设备")
    else:
        print("  （没有电平记录）")

    devs = [r for r in status if r.get("kind") == "audio_device"]
    if devs:
        print("  设备切换：" + " → ".join(d["value"] for d in devs))

    # ---------- 识别 ----------
    print("\n【2】识别")
    if segs:
        times = [r.get("asr_ms") or 0 for r in segs]
        avg = sum(times) / len(times)
        print(f"  {len(segs)} 句，平均 {avg:.0f} ms，最慢 {max(times)} ms")
        models = Counter(r.get("model") for r in segs)
        print(f"  模型分布：{dict(models)}")
        low = [r for r in segs if (r.get("logprob") or 0) < -0.6]
        if low:
            print(f"  低置信度 {len(low)} 句：")
            for r in low:
                print(f"    [{r['t']}] lp={r['logprob']} {r['text'][:60]}")
        print("\n  逐句：")
        for r in segs:
            flag = f"  lp={r['logprob']}" if r.get("logprob") is not None else ""
            print(f"    [{r['t']}] {r.get('asr_ms')}ms {r.get('model')}{flag}  {r['text']}")
        if not segs:
            print("  （没有识别到任何句子）")

    if fixes:
        print(f"\n  同音字纠正 {len(fixes)} 次：")
        for r in fixes:
            pairs = "、".join(f"{a}→{b}" for a, b in r.get("fixes", []))
            print(f"    [{r['t']}] {pairs}")

    if drops:
        print(f"\n  丢弃 {len(drops)} 句（判为不可靠）：")
        for r in drops:
            print(f"    [{r['t']}] {r.get('text', '')[:60]}")

    # ---------- 回答 ----------
    print("\n【3】回答")
    if answers:
        firsts = [r.get("first_ms") or 0 for r in answers]
        print(f"  {len(answers)} 次，首字平均 {sum(firsts)/len(firsts):.0f} ms，"
              f"最慢 {max(firsts)} ms")
        for r in answers:
            refs = "、".join(r.get("refs") or []) or "-"
            print(f"    [{r['t']}] 首字 {r.get('first_ms')}ms 全文 {r.get('ms')}ms "
                  f"{r.get('chars')}字 引用 {refs}")
            print(f"          Q: {r.get('question', '')[:70]}")

    if errors:
        print("\n【4】错误")
        for r in errors:
            print(f"    [{r['t']}] {r.get('msg', '')[:100]}")

    # ---------- 结论 ----------
    print("\n【5】自动结论")
    if not segs:
        print("  ✗ 一句都没识别出来 → 采音问题（看第一节的静音比例）")
    if segs and fixes and len(fixes) >= len(segs) / 2:
        print("  ⚠ 超过一半句子需要同音字纠正 → 现场音质差，考虑换 medium 或改善拾音")
    if answers and sum(1 for r in answers if (r.get("first_ms") or 0) > 2000) > len(answers) / 2:
        print("  ⚠ 首字延迟普遍超过 2 秒 → 网络或模型侧问题")
    if levels and max((r.get("v") or 0) for r in levels) < 0.002:
        print("  ✗ 全程电平为 0 → 声卡上没有声音（会议静音或输出设备不对）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
