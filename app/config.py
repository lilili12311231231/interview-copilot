from __future__ import annotations

import copy
import os
import re
from pathlib import Path
from typing import Any

import yaml

BASE_DIR = Path(__file__).resolve().parent.parent
_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

DEFAULTS: dict[str, Any] = {
    "audio": {
        "source": "loopback",
        "device": "",
        "sample_rate": 48000,
        "block_ms": 200,
        "silence_ms": 650,
        "min_segment_ms": 500,
        "max_segment_ms": 15000,
        "preroll_ms": 300,
        "rms_threshold": 0.004,
    },
    "asr": {
        "provider": "faster-whisper",
        "model": "small",
        "fallback_model": "",
        "confidence_threshold": -1.1,
        "cpu_threads": 0,
        "hotword_fix": True,
        "device": "cpu",
        "compute_type": "int8",
        "language": "zh",
        "funasr_language": "auto",
        "initial_prompt": "",
        "hotwords": "",
        "base_url": "https://api.openai.com/v1",
        "api_key": "",
        "model_name": "gpt-4o-mini-transcribe",
    },
    "llm": {
        "base_url": "https://api.deepseek.com/v1",
        "api_key": "",
        "model": "deepseek-chat",
        "temperature": 0.6,
        "max_tokens": 800,
    },
    "profile": {
        "file": "profile.md",
        "resume": "",
        "style": "第一人称、口语化、短句，能直接念出来",
    },
    "ui": {"host": "0.0.0.0", "port": 8777, "auto_answer": True, "answer_style": "bullets"},
}


def _expand(value: Any) -> Any:
    if isinstance(value, str):
        return _ENV_RE.sub(lambda m: os.environ.get(m.group(1), ""), value)
    if isinstance(value, list):
        return [_expand(v) for v in value]
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    return value


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, val in (override or {}).items():
        if isinstance(val, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], val)
        else:
            out[key] = val
    return out


def load(path: str | None = None) -> dict:
    if path:
        p = Path(path).expanduser()
    else:
        p = BASE_DIR / "config.yaml"
        if not p.exists():
            p = BASE_DIR / "config.example.yaml"
    if not p.exists():
        cfg = _merge(DEFAULTS, {})
        cfg["_path"] = ""
        return _expand(cfg)
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise SystemExit(f"config.yaml 格式有误（{p}）：\n{exc}") from exc
    cfg = _expand(_merge(DEFAULTS, data))
    cfg["_path"] = str(p)
    return cfg


def public_view(cfg: dict) -> dict:
    """给前端的安全视图：不含 key。"""
    llm = cfg.get("llm", {})
    asr = cfg.get("asr", {})
    return {
        "config_path": cfg.get("_path", ""),
        "audio": {
            "source": cfg["audio"].get("source"),
            "device": cfg["audio"].get("device"),
        },
        "asr": {
            "provider": asr.get("provider"),
            "model": asr.get("model"),
            "language": asr.get("language"),
        },
        "llm": {
            "model": llm.get("model"),
            "base_url": llm.get("base_url"),
            "has_key": bool(llm.get("api_key")),
        },
        "ui": {
            "answer_style": cfg.get("ui", {}).get("answer_style", "bullets"),
            "auto_answer": cfg.get("ui", {}).get("auto_answer", True),
        },
        "profile": {
            "resume_chars": len((cfg.get("profile", {}).get("resume") or "").strip()),
            "style": cfg.get("profile", {}).get("style"),
            "file": cfg.get("profile", {}).get("file"),
        },
    }
