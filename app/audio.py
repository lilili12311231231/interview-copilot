from __future__ import annotations

import queue
import threading
import time
from typing import Callable

import numpy as np

TARGET_SR = 16000


def _raise_thread_priority() -> None:
    """Windows 上把采音线程提到 HIGHEST，避免被 ASR 压住导致丢帧。"""
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.SetThreadPriority(kernel32.GetCurrentThread(), 2)
    except Exception:  # noqa: BLE001
        pass


def resample(x: np.ndarray, sr: int, target: int = TARGET_SR) -> np.ndarray:
    if x.size == 0 or sr == target:
        return np.asarray(x, dtype=np.float32)
    if sr % target == 0:
        factor = sr // target
        n = (x.size // factor) * factor
        if n:
            return x[:n].reshape(-1, factor).mean(axis=1).astype(np.float32)
    n_out = int(round(x.size * target / sr))
    if n_out <= 1:
        return np.zeros(0, dtype=np.float32)
    idx = np.linspace(0.0, x.size - 1, n_out)
    return np.interp(idx, np.arange(x.size), x).astype(np.float32)


class _Segmenter:
    """RMS 门限 + 停顿切句，带预卷（pre-roll），输出 16k 单声道 float32。"""

    def __init__(self, cfg: dict, sr: int):
        self.sr = sr
        self.block_ms = int(cfg.get("block_ms", 200))
        self.silence_ms = int(cfg.get("silence_ms", 650))
        self.min_ms = int(cfg.get("min_segment_ms", 500))
        self.max_ms = int(cfg.get("max_segment_ms", 15000))
        self.preroll_blocks = max(0, int(cfg.get("preroll_ms", 300)) // self.block_ms)
        self.thr = float(cfg.get("rms_threshold", 0.004))
        self.noise = 0.002
        self.voiced = False
        self.buf: list[np.ndarray] = []
        self.buf_ms = 0
        self.silent_ms = 0
        self.pre: list[np.ndarray] = []
        self.last_rms = 0.0

    def feed(self, block: np.ndarray) -> list[np.ndarray]:
        rms = float(np.sqrt(np.mean(block * block))) if block.size else 0.0
        # 噪声底慢慢跟（0.5%），避免说话时把门限一起抬高
        if not self.voiced and rms < max(self.thr, self.noise * 3):
            self.noise = 0.995 * self.noise + 0.005 * rms
        self.last_rms = rms
        voiced = rms > max(self.thr, self.noise * 1.6, 0.010)
        out: list[np.ndarray] = []

        if not self.voiced:
            self.pre.append(block)
            if len(self.pre) > self.preroll_blocks:
                self.pre.pop(0)
            if voiced:
                self.voiced = True
                self.buf = list(self.pre)
                self.buf_ms = len(self.buf) * self.block_ms
                self.silent_ms = 0
                self.pre = []
            return out

        self.buf.append(block)
        self.buf_ms += self.block_ms
        self.silent_ms = 0 if voiced else self.silent_ms + self.block_ms

        if self.silent_ms >= self.silence_ms or self.buf_ms >= self.max_ms:
            seg = self._flush()
            if seg is not None:
                out.append(seg)
        return out

    def _flush(self) -> np.ndarray | None:
        audio = np.concatenate(self.buf) if self.buf else np.zeros(0, dtype=np.float32)
        self.buf = []
        self.buf_ms = 0
        self.silent_ms = 0
        self.voiced = False
        if audio.size < self.sr * self.min_ms / 1000:
            return None
        return resample(audio, self.sr)


class AudioCapture:
    """把系统回环（或麦克风）里的语音切成句，塞进队列。"""

    def __init__(self, cfg: dict, out: "queue.Queue[np.ndarray]",
                 on_status: Callable[[str, str], None]):
        self.cfg = cfg
        self.out = out
        self.on_status = on_status
        self.device_name = ""
        self.error = ""
        self.stalls = 0
        self.level = 0.0
        self.noise_floor = 0.0
        self.last_rms = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="audio", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def describe(self) -> dict:
        return {"device": self.device_name, "error": self.error, "stalls": self.stalls,
                "level": round(self.level, 4), "noise": round(self.noise_floor, 4),
                "rms": round(self.last_rms, 4)}

    # ------------------------------------------------------------------
    def _run(self) -> None:
        _raise_thread_priority()
        try:
            import soundcard as sc
        except Exception as exc:  # noqa: BLE001
            self.error = f"soundcard 不可用：{exc}"
            self.on_status("audio", "error")
            return
        sr = int(self.cfg.get("sample_rate", 48000))
        frames = max(1, int(sr * int(self.cfg.get("block_ms", 200)) / 1000))
        timeout = frames / sr * 3

        # 外层循环：系统默认输出设备变了（插耳机、切换扬声器）就自动重开，
        # 否则会一直採着已经不出声的旧设备。
        while not self._stop.is_set():
            try:
                mic = self._pick_device(sc)
            except Exception as exc:  # noqa: BLE001
                self.error = str(exc)
                self.on_status("audio", "error")
                time.sleep(1.0)
                continue

            name = getattr(mic, "name", str(mic))
            if name != self.device_name:
                self.device_name = name
                self.on_status("audio", "ready")
                self.on_status("audio_device", name)

            seg = _Segmenter(self.cfg, sr)
            try:
                with mic.recorder(samplerate=sr, channels=2) as rec:
                    last = time.perf_counter()
                    next_check = time.perf_counter() + 2.0
                    while not self._stop.is_set():
                        data = rec.record(numframes=frames)
                        now = time.perf_counter()
                        if now - last > timeout:
                            self.stalls += 1
                        last = now
                        if data is None or len(data) == 0:
                            continue
                        mono = data.mean(axis=1) if np.ndim(data) > 1 else data
                        mono = np.asarray(mono, dtype=np.float32)
                        self.level = 0.7 * self.level + 0.3 * float(np.sqrt(np.mean(mono ** 2)))
                        self.noise_floor = seg.noise
                        self.last_rms = seg.last_rms
                        for chunk in seg.feed(mono):
                            try:
                                self.out.put_nowait(chunk)
                            except queue.Full:
                                # 队列满说明识别跟不上，丢最旧的，绝不阻塞采音线程
                                try:
                                    self.out.get_nowait()
                                except queue.Empty:
                                    pass
                                try:
                                    self.out.put_nowait(chunk)
                                except queue.Full:
                                    pass
                        if now > next_check:
                            next_check = now + 2.0
                            if self._default_changed(sc, name):
                                self.on_status("audio", "switching")
                                break
            except Exception as exc:  # noqa: BLE001
                self.error = f"采集中断：{exc}"
                self.on_status("audio", "error")
                time.sleep(1.0)

    def _default_changed(self, sc, current: str) -> bool:
        try:
            return str(sc.default_speaker().name) != current.split(" [")[0]
        except Exception:  # noqa: BLE001
            return False

    def _pick_device(self, sc):
        src = str(self.cfg.get("source", "loopback")).lower()
        want = str(self.cfg.get("device") or "").strip().lower()

        if src == "loopback":
            try:
                speaker = sc.default_speaker()
                loop = sc.get_microphone(id=str(speaker.name), include_loopback=True)
                if not want or want in str(loop.name).lower():
                    return loop
            except Exception:  # noqa: BLE001
                pass
            mics = [m for m in sc.all_microphones(include_loopback=True)
                    if getattr(m, "isloopback", False)]
        else:
            mics = list(sc.all_microphones(include_loopback=False))

        if want:
            for m in mics:
                if want in str(m.name).lower():
                    return m
        if mics:
            return mics[0]
        raise RuntimeError("没有可用的音频设备（检查 source 设置或系统声音设备）")
