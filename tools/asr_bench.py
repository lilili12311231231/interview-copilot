"""离线对比：同一段提问在不同劣化条件下，各模型的识别结果与耗时。

用法：
    python tools/asr_bench.py docs/test-question.wav
    python tools/asr_bench.py docs/test-question.wav --models base,small,medium
"""
from __future__ import annotations

import argparse
import sys
import time
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config as config_mod          # noqa: E402
from app.asr import ASR, ASRResult            # noqa: E402
from app.pipeline import looks_wrong, normalise  # noqa: E402


def read_wav(path: str, target: int = 16000) -> np.ndarray:
    with wave.open(path, "rb") as w:
        sr, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width == 2:
        x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    else:
        x = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if sr != target:
        n = int(round(len(x) * target / sr))
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
    return x


def bandpass(x: np.ndarray, low: float, high: float, sr: int = 16000) -> np.ndarray:
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1 / sr)
    spec[(freqs < low) | (freqs > high)] = 0
    return np.fft.irfft(spec, len(x)).astype(np.float32)


def add_noise(x: np.ndarray, snr_db: float) -> np.ndarray:
    rng = np.random.default_rng(7)
    noise = rng.standard_normal(len(x)).astype(np.float32)
    p_sig = float(np.mean(x ** 2)) or 1e-9
    p_noise = float(np.mean(noise ** 2))
    scale = np.sqrt(p_sig / (10 ** (snr_db / 10)) / p_noise)
    return (x + noise * scale).astype(np.float32)


def variants(x: np.ndarray) -> list[tuple[str, np.ndarray]]:
    quiet = (x * 0.04).astype(np.float32)                     # 对方音量很小
    return [
        ("原声", x),
        ("音量 -28dB", quiet),
        ("噪声 SNR 10dB", add_noise(x, 10)),
        ("电话带宽 300-3400Hz", bandpass(x, 300, 3400)),
        ("小声+噪声+带宽", add_noise(bandpass(quiet, 300, 3400), 8)),
    ]


def main() -> int:
    out_lines: list[str] = []

    def say(text: str = "") -> None:
        print(text)
        out_lines.append(text)

    ap = argparse.ArgumentParser()
    ap.add_argument("wav")
    ap.add_argument("--models", default="base,small,medium")
    ap.add_argument("--no-normalise", action="store_true")
    args = ap.parse_args()

    cfg = config_mod.load()
    models_dir = config_mod.BASE_DIR / "models"
    audio = read_wav(args.wav)
    say(f"音频 {len(audio)/16000:.2f}s ({args.wav})\n")

    for name in args.models.split(","):
        name = name.strip()
        folder = models_dir / f"faster-whisper-{name}"
        if not folder.exists():
            say(f"[{name}] 模型不存在：{folder}")
            continue
        sub = dict(cfg["asr"])
        sub["model"] = str(folder)
        sub["fallback_model"] = ""
        asr = ASR(sub, lambda k, v: None)
        asr.preload()
        while asr.state in ("idle", "loading"):
            time.sleep(0.2)
        say(f"===== {name} =====")
        for label, wave_data in variants(audio):
            feed = wave_data if args.no_normalise else normalise(wave_data)
            t0 = time.time()
            try:
                res: ASRResult = asr.transcribe(feed)
            except Exception as exc:  # noqa: BLE001
                say(f"  {label}: 失败 {exc}")
                continue
            dt = time.time() - t0
            flag = "  ⚠判为不可靠" if looks_wrong(res.text, "zh", cfg["asr"].get("initial_prompt"),
                                                  len(wave_data) / 16000) else ""
            say(f"  {label}  {dt:.2f}s  lp={res.logprob:+.2f}{flag}")
            say(f"    {res.text}")
        say()

    report = config_mod.BASE_DIR / "logs" / "asr-bench.txt"
    report.parent.mkdir(exist_ok=True)
    report.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    say(f"报告已写入：{report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
