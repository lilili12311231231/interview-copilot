from __future__ import annotations

import io
import re
import threading
import wave
from pathlib import Path
from typing import Callable

import numpy as np

from .config import BASE_DIR


class ASRError(RuntimeError):
    pass


def to_wav(audio: np.ndarray, sr: int = 16000) -> bytes:
    pcm = np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0)
    pcm16 = (pcm * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm16.tobytes())
    return buf.getvalue()


class ASRResult:
    __slots__ = ("text", "logprob", "model")

    def __init__(self, text: str, logprob: float = -1.0, model: str = "") -> None:
        self.text = text
        self.logprob = logprob
        self.model = model

    def __repr__(self) -> str:  # pragma: no cover
        return f"ASRResult({self.text!r}, lp={self.logprob:.2f}, {self.model})"


class ASR:
    """本地 faster-whisper（主模型 + 可选大模型），或任意 OpenAI 兼容识别接口。"""

    def __init__(self, cfg: dict, on_status: Callable[[str, str], None]):
        self.cfg = cfg
        self.on_status = on_status
        self.provider = str(cfg.get("provider", "faster-whisper")).lower()
        self.model_name = str(cfg.get("model", "small"))
        self.fallback_name = str(cfg.get("fallback_model") or "")
        self.device = str(cfg.get("device", "cpu"))
        self.compute_type = str(cfg.get("compute_type", "int8"))
        self.cpu_threads = int(cfg.get("cpu_threads") or 0)
        self.language = cfg.get("language") or None
        raw_fl = cfg.get("funasr_language")
        if raw_fl and str(raw_fl).lower() != "auto":
            self.funasr_language = str(raw_fl)
        elif self.language and str(self.language).lower().startswith("zh"):
            self.funasr_language = "zh"
        else:
            self.funasr_language = str(raw_fl or "auto")
        self.initial_prompt = cfg.get("initial_prompt") or None
        self.hotwords = cfg.get("hotwords") or ""
        self.base_url = str(cfg.get("base_url", "")).rstrip("/")
        self.api_key = str(cfg.get("api_key", "")).strip()
        self.cloud_model = str(cfg.get("model_name", "whisper-1"))
        self.state = "idle"
        self.error = ""
        self._funasr = None
        self.fallback_state = "idle"
        self.fallback_error = ""
        self._models: dict[str, object] = {}
        self._lock = threading.Lock()
        self._key_locks: dict[str, threading.Lock] = {
            "main": threading.Lock(),
            "fallback": threading.Lock(),
        }

    @property
    def ready(self) -> bool:
        if self.provider == "openai":
            return True
        return self.state == "ready"

    @property
    def has_fallback(self) -> bool:
        return bool(self.fallback_name) and self.provider != "openai" and self.fallback_state != "error"

    def describe(self) -> dict:
        return {
            "state": self.state,
            "provider": self.provider,
            "model": self.model_name if self.provider != "openai" else self.cloud_model,
            "error": self.error,
            "fallback": self.fallback_name,
            "fallback_state": self.fallback_state,
            "fallback_error": self.fallback_error,
        }

    # ------------------------------------------------------------------
    def preload(self) -> None:
        if self.provider == "funasr":
            threading.Thread(target=self._ensure_funasr, name="asr-load", daemon=True).start()
        elif self.provider != "openai":
            threading.Thread(target=self._ensure, args=("main",), name="asr-load", daemon=True).start()

    def _resolve_funasr_dir(self) -> str:
        p = Path(self.model_name)
        if p.exists():
            return str(p)
        if "/" in self.model_name and not self.model_name.startswith("."):
            safe = self.model_name.replace("/", "--")
            snap = Path.home() / ".cache" / "modelscope" / "models" / safe / "snapshots" / "master"
            if (snap / "model.pt").exists():
                return str(snap)
        return self.model_name

    def _ensure_funasr(self):
        with self._lock:
            if self._funasr is not None:
                return self._funasr
            if self.state == "loading":
                return None
            self.state = "loading"
            self.on_status("asr", "loading")
            try:
                from funasr import AutoModel
                target = self._resolve_funasr_dir()
                try:
                    self._funasr = AutoModel(model=target, device=self.device,
                                             disable_update=True, disable_log=True,
                                             disable_pbar=True)
                except Exception:
                    if target == self.model_name:
                        raise
                    self._funasr = AutoModel(model=self.model_name, device=self.device,
                                             disable_update=True, disable_log=True,
                                             disable_pbar=True)
                self.state = "ready"
                self.error = ""
            except Exception as exc:  # noqa: BLE001
                self.state = "error"
                self.error = f"SenseVoice 加载失败：{exc}"
            self.on_status("asr", self.state)
            return self._funasr

    def _funasr_transcribe(self, audio: np.ndarray) -> ASRResult:
        model = self._funasr or self._ensure_funasr()
        if model is None:
            raise ASRError(self.error or "SenseVoice 尚未就绪")
        res = model.generate(input=np.asarray(audio, dtype=np.float32), cache={},
                             language=self.funasr_language, use_itn=True, batch_size_s=60)
        raw = res[0]["text"] if res else ""
        tags = set(re.findall(r"<\|([^|>]+)\|>", raw))
        text = re.sub(r"<\|[^>]*\|>", "", raw).strip()
        core = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff]+", "", text)
        if not core or "nospeech" in tags:
            return ASRResult("", 0.0, self.model_name)
        non_speech = {"Cough", "Sneeze", "Breath", "Laughter", "Applause", "Cry"}
        if (tags & non_speech) and "Speech" not in tags and len(core) <= 4:
            return ASRResult("", 0.0, self.model_name)
        if ("BGM" in tags or "Event_UNK" in tags or "EMO_UNKNOWN" in tags) \
                and "Speech" not in tags and len(core) <= 2:
            return ASRResult("", 0.0, self.model_name)
        lp = -1.5 if (tags & {"ja", "ko", "yue"}) and self.funasr_language == "zh" else -0.15
        return ASRResult(text, lp, self.model_name)

    def _resolve(self, name: str) -> str:
        if ("/" in name or "\\" in name) and not Path(name).is_absolute():
            return str(BASE_DIR / name)
        return name

    def _ensure(self, key: str):
        cached = self._models.get(key)
        if cached is not None:
            return cached
        lock = self._key_locks.setdefault(key, threading.Lock())
        with lock:
            if key in self._models:
                return self._models[key]
            name = self.model_name if key == "main" else self.fallback_name
            if key == "main":
                self.state = "loading"
                self.on_status("asr", "loading")
            else:
                self.fallback_state = "loading"
            try:
                from faster_whisper import WhisperModel
                kwargs = {}
                if self.cpu_threads > 0:
                    kwargs["cpu_threads"] = self.cpu_threads
                model = WhisperModel(self._resolve(name), device=self.device,
                                     compute_type=self.compute_type, **kwargs)
            except Exception as exc:  # noqa: BLE001
                if key == "main":
                    self.state = "error"
                    self.error = f"模型加载失败：{exc}"
                    self.on_status("asr", self.state)
                else:
                    self.fallback_state = "error"
                    self.fallback_error = f"大模型加载失败：{exc}"
                return None
            self._models[key] = model
            if key == "main":
                self.state = "ready"
                self.error = ""
                self.on_status("asr", self.state)
            else:
                self.fallback_state = "ready"
                self.fallback_error = ""
            return model

    def short_name(self, key: str = "main") -> str:
        name = self.model_name if key == "main" else self.fallback_name
        return Path(name).name or name

    def warm_fallback(self) -> None:
        if self.has_fallback:
            threading.Thread(target=self._ensure, args=("fallback",), name="asr-fallback", daemon=True).start()

    # ------------------------------------------------------------------
    def transcribe(self, audio: np.ndarray, key: str = "main", context: str = "") -> ASRResult:
        if self.provider == "openai":
            return ASRResult(self._cloud(audio), -0.5, self.cloud_model)
        if self.provider == "funasr" and key == "main":
            return self._funasr_transcribe(audio)
        model = self._ensure(key)
        if model is None:
            raise ASRError(self.error or self.fallback_error or "识别模型尚未就绪")
        prompt = (self.initial_prompt or "").strip()[:200]
        arr = np.asarray(audio, dtype=np.float32)
        common_kw = dict(
            language=self.language,
            beam_size=2,
            condition_on_previous_text=False,
            without_timestamps=True,
            initial_prompt=prompt or None,
            max_new_tokens=120,          # 防止在静音/噪声上无限复读
            no_speech_threshold=0.6,
            log_prob_threshold=-1.0,
            no_repeat_ngram_size=4,      # 「啦啦啦啦」这类复读直接禁掉
            repetition_penalty=1.12,
            compression_ratio_threshold=2.4,
            hotwords=self.hotwords or None,
        )
        try:
            segments, _info = model.transcribe(
                arr,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 400, "speech_pad_ms": 250},
                **common_kw,
            )
            texts, probs = [], []
            for seg in segments:
                texts.append(seg.text)
                probs.append(float(getattr(seg, "avg_logprob", -1.0)))
        except Exception:  # noqa: BLE001
            segments, _info = model.transcribe(arr, vad_filter=False, **common_kw)
            texts = [seg.text for seg in segments]
            probs = [float(getattr(seg, "avg_logprob", -1.0)) for seg in segments]
        text = "".join(texts).strip()
        logprob = sum(probs) / len(probs) if probs else 0.0
        return ASRResult(text, logprob, self.model_name if key == "main" else self.fallback_name)

    def _cloud(self, audio: np.ndarray) -> str:
        import httpx

        if not self.api_key:
            raise ASRError("asr.provider=openai 但未配置 asr.api_key")
        files = {"file": ("segment.wav", to_wav(audio), "audio/wav")}
        data = {"model": self.cloud_model}
        if self.language:
            data["language"] = str(self.language)
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(f"{self.base_url}/audio/transcriptions",
                               headers={"Authorization": f"Bearer {self.api_key}"},
                               files=files, data=data)
        if resp.status_code >= 400:
            raise ASRError(f"云端识别失败 {resp.status_code}: {resp.text[:200]}")
        return str(resp.json().get("text", "")).strip()
