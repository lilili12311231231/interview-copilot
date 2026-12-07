"""离线自检：把几段语音直接喂给 Pipeline，检查识别、纠正、作答是否正常。

    python tools/selftest.py            # 跑 docs/selftest 下所有 wav
    python tools/selftest.py a.wav b.wav
"""
from __future__ import annotations

import asyncio
import sys
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import config as config_mod   # noqa: E402
from app import terms as terms_mod     # noqa: E402
from app.pipeline import Pipeline      # noqa: E402


def read_wav(path: Path, target: int = 16000) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        sr, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if sr != target:
        n = int(round(len(x) * target / sr))
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
    return x


async def main(paths: list[Path]) -> int:
    cfg = config_mod.load()
    events: list[dict] = []
    done = asyncio.Event()

    async def broadcast(payload: dict) -> None:
        events.append(payload)
        if payload.get("type") == "answer_end":
            done.set()

    pipe = Pipeline(cfg, broadcast)
    pipe.loop = asyncio.get_running_loop()
    blob = (pipe.profile.get("resume") or "") + " " + " ".join(
        (c.get("readme", "") + c.get("desc", "") + c.get("stack", ""))
        for c in pipe.profile.get("cards", []))
    terms_mod.build(blob)
    pipe.asr.preload()
    while not pipe.asr.ready:
        await asyncio.sleep(0.2)
    consume = asyncio.create_task(pipe._consume())

    rows = []
    fails = 0
    for path in paths:
        audio = read_wav(path)
        events.clear()
        done.clear()
        t0 = time.time()
        pipe.audio_q.put(audio)
        try:
            await asyncio.wait_for(done.wait(), timeout=45)
        except asyncio.TimeoutError:
            pass
        seg = next((e for e in events if e.get("type") == "segment"), None)
        err = next((e for e in events if e.get("type") == "error"), None)
        ans_end = next((e for e in events if e.get("type") == "answer_end"), None)
        ans_len = sum(len(e.get("text", "")) for e in events if e.get("type") == "delta")
        ok = seg is not None
        fails += 0 if ok else 1
        rows.append((path.name, round(len(audio) / 16000, 1), ok, seg, ans_len, ans_end, err,
                     round(time.time() - t0, 1)))

    consume.cancel()
    await pipe.stop()

    if not pipe.llm.ready:
        print("提示：没有配置 llm.api_key，本次只验证「识别」，答案列会显示 0（不影响识别结果）\n")
    print(f"{'文件':<12}{'时长':>6}  {'识别':<4}{'答案':>5}  {'总耗时':>6}  内容")
    print("-" * 96)
    for name, dur, ok, seg, ans_len, ans_end, err, total in rows:
        flag = "OK " if ok else "!! "
        text = (seg or {}).get("text", "")
        if not ok and err:
            text = "错误：" + str(err.get("msg"))[:40]
        elif ok and err and ans_len == 0:
            text = f"{text[:24]} [LLM错: {str(err.get('msg'))[:28]}]"
        asr_ms = (seg or {}).get("asr_ms", 0)
        first_ms = (ans_end or {}).get("first_ms") or 0
        print(f"{flag}{name:<10}{dur:>5}s  {'有' if ok else '无':<4}{ans_len:>5}  {total:>5}s  "
              f"识别{asr_ms}ms 首字{first_ms}ms  {text[:44]}")
    print("-" * 96)
    print(f"{len(rows) - fails}/{len(rows)} 段识别成功")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    args = [Path(a) for a in sys.argv[1:]]
    if not args:
        args = sorted((ROOT / "docs" / "selftest").glob("*.wav"))
    if not args:
        print("没有测试音频")
        raise SystemExit(1)
    raise SystemExit(asyncio.run(main(args)))
