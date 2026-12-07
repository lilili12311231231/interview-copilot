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
    """带抗混叠低通的重采样（48k/44.1k → 16k），保留 4~7.5kHz 辅音清晰度。"""
    arr = np.asarray(x, dtype=np.float32)
    if arr.size == 0 or sr == target:
        return arr
    n_out = int(round(arr.size * target / sr))
    if n_out <= 1:
        return np.zeros(0, dtype=np.float32)
    spec = np.fft.rfft(arr)
    bins = n_out // 2 + 1
    if bins <= spec.size:
        spec = spec[:bins].copy()
        if bins > 8:
            spec[-4:] *= np.linspace(0.75, 0.0, 4)
    else:
        pad = np.zeros(bins, dtype=spec.dtype)
        pad[:spec.size] = spec
        spec = pad
    out = np.fft.irfft(spec, n=n_out) * (n_out / arr.size)
    return np.clip(out, -1.0, 1.0).astype(np.float32)


class _Segmenter:
    """双门限迟滞 VAD + 停顿切句 + 软上限防切词，带预卷（pre-roll），输出 16k 单声道 float32。"""

    def __init__(self, cfg: dict, sr: int):
        self.sr = sr
        self.block_ms = int(cfg.get("block_ms", 200))
        self.step_ms = 50     # 内部按 50ms 子帧做 VAD，兼顾大块读取稳定与切句精度
        self.step_n = max(1, int(self.sr * self.step_ms / 1000))
        self.silence_ms = int(cfg.get("silence_ms", 650))
        self.min_ms = int(cfg.get("min_segment_ms", 500))
        self.max_ms = int(cfg.get("max_segment_ms", 15000))
        self.soft_max_ms = max(8000, int(self.max_ms * 0.67))
        self.preroll_blocks = max(1, int(cfg.get("preroll_ms", 400)) // self.step_ms)
        self.thr = float(cfg.get("rms_threshold", 0.004))
        self.noise = 0.002
        self.voiced = False
        self.buf: list[np.ndarray] = []
        self.buf_ms = 0
        self.voiced_ms = 0
        self.silent_ms = 0
        self.pre: list[np.ndarray] = []
        self.last_rms = 0.0

    def feed(self, block: np.ndarray) -> list[np.ndarray]:
        if block.size == 0:
            return []
        if block.size < self.step_n * 2:
            ms = max(1, int(round(block.size * 1000 / self.sr)))
            return self._feed_step(block, ms)
        out: list[np.ndarray] = []
        n = block.size
        pos = 0
        while pos < n:
            end = pos + self.step_n
            if n - end < self.step_n // 2:
                end = n
            sub = block[pos:end]
            ms = max(1, int(round(sub.size * 1000 / self.sr)))
            out.extend(self._feed_step(sub, ms))
            pos = end
        return out

    def _feed_step(self, block: np.ndarray, step_ms: int) -> list[np.ndarray]:
        rms = float(np.sqrt(np.mean(block * block))) if block.size else 0.0
        onset_thr = max(self.thr, self.noise * 2.4, 0.0045)
        sustain_thr = max(self.thr * 0.65, self.noise * 1.45, 0.0025)
        # 噪声底在未说话且无突发尖峰时缓慢跟随，避免说话时把门限一起抬高
        if not self.voiced and rms < onset_thr * 1.2:
            self.noise = 0.995 * self.noise + 0.005 * rms
        self.last_rms = rms
        voiced = rms > (sustain_thr if self.voiced else onset_thr)
        out: list[np.ndarray] = []

        if not self.voiced:
            self.pre.append(block)
            if len(self.pre) > self.preroll_blocks:
                self.pre.pop(0)
            if voiced:
                self.voiced = True
                self.buf = list(self.pre)
                self.buf_ms = sum(max(1, int(round(b.size * 1000 / self.sr))) for b in self.buf)
                self.voiced_ms = step_ms
                self.silent_ms = 0
                self.pre = []
            return out

        self.buf.append(block)
        self.buf_ms += step_ms
        if voiced:
            self.voiced_ms += step_ms
            self.silent_ms = 0
        else:
            self.silent_ms += step_ms

        # 超过软上限（约 10s）后遇到短暂换气就切，避免在 15s 硬上限处把词劈成两半
        pause_cut = self.silent_ms >= self.silence_ms
        soft_cut = self.buf_ms >= self.soft_max_ms and self.silent_ms >= 200
        hard_cut = self.buf_ms >= self.max_ms
        if pause_cut or soft_cut or hard_cut:
            overlap_n = max(1, 250 // self.step_ms)
            tail = self.buf[-overlap_n:] if hard_cut and len(self.buf) >= overlap_n else []
            seg = self._flush()
            if tail:
                self.pre = list(tail)
            if seg is not None:
                out.append(seg)
        return out

    def _flush(self) -> np.ndarray | None:
        audio = np.concatenate(self.buf) if self.buf else np.zeros(0, dtype=np.float32)
        voiced_ms = self.voiced_ms
        self.buf = []
        self.buf_ms = 0
        self.voiced_ms = 0
        self.silent_ms = 0
        self.voiced = False
        if audio.size < self.sr * self.min_ms / 1000:
            return None
        # 单次鼠标/键盘敲击触发的短脉冲（有效语音帧不足 250ms）直接丢弃，不送 ASR
        if voiced_ms < min(250, self.min_ms // 2):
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
        t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=1.5)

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
                mic, watched_default = self._pick_device(sc)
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
                        if watched_default and now > next_check:
                            next_check = now + 2.0
                            if self._default_changed(sc, watched_default):
                                self.on_status("audio", "switching")
                                break
            except Exception as exc:  # noqa: BLE001
                self.error = f"采集中断：{exc}"
                self.on_status("audio", "error")
                time.sleep(1.0)

    def _default_changed(self, sc, watched_default: str) -> bool:
        src = str(self.cfg.get("source", "loopback")).lower()
        try:
            if src == "loopback":
                return str(sc.default_speaker().name) != watched_default
            return str(sc.default_microphone().name) != watched_default
        except Exception:  # noqa: BLE001
            return False

    def _pick_device(self, sc):
        src = str(self.cfg.get("source", "loopback")).lower()
        want = str(self.cfg.get("device") or "").strip().lower()

        if src == "loopback":
            try:
                speaker = sc.default_speaker()
                spk_name = str(speaker.name)
                loop = sc.get_microphone(id=spk_name, include_loopback=True)
                if not want or want in str(loop.name).lower():
                    return loop, ("" if want else spk_name)
            except Exception:  # noqa: BLE001
                pass
            mics = [m for m in sc.all_microphones(include_loopback=True)
                    if getattr(m, "isloopback", False)]
        else:
            if not want:
                try:
                    def_mic = sc.default_microphone()
                    return def_mic, str(def_mic.name)
                except Exception:  # noqa: BLE001
                    pass
            mics = list(sc.all_microphones(include_loopback=False))

        if want:
            for m in mics:
                if want in str(m.name).lower():
                    return m, ""
        if mics:
            return mics[0], ""
        raise RuntimeError("没有可用的音频设备（检查 source 设置或系统声音设备）")
