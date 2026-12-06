"""本地语义检索：用 BGE-small-zh 给项目卡和问题算相似度。

模型放在 models/bge-small-zh，启动时后台加载并编码一次所有卡片；
没加载好或者模型不存在时，调用方回退到关键词匹配。
"""
from __future__ import annotations

import threading
from pathlib import Path

from .config import BASE_DIR

MODEL_DIR = BASE_DIR / "models" / "bge-small-zh"

_lock = threading.Lock()
_ready = False
_names: list[str] = []
_mat = None            # numpy (n_cards, dim)
_tok = None
_model = None


def available() -> bool:
    return (MODEL_DIR / "model.safetensors").exists() or (MODEL_DIR / "pytorch_model.bin").exists()


def prepare(cards: list[dict], text_fn) -> None:
    """后台线程调用：加载模型并把每张卡编码成一个向量。"""
    global _ready, _names, _mat, _tok, _model
    if not available():
        return
    try:
        import numpy as np
        import torch
        from transformers import AutoModel, AutoTokenizer

        tok = AutoTokenizer.from_pretrained(str(MODEL_DIR))
        model = AutoModel.from_pretrained(str(MODEL_DIR))
        model.eval()

        texts = [(c.get("name", "") + " " + text_fn(c))[:400] for c in cards]
        with torch.no_grad():
            batch = tok(texts, padding=True, truncation=True, max_length=256, return_tensors="pt")
            out = model(**batch)
            emb = torch.nn.functional.normalize(out.last_hidden_state[:, 0], dim=-1)
        mat = emb.numpy()

        with _lock:
            _tok, _model = tok, model
            _names, _mat, _ready = [c.get("name", "") for c in cards], mat, True
    except Exception:  # noqa: BLE001
        pass


def similarities(question: str) -> dict[str, float] | None:
    """返回 {卡片名: 余弦相似度}；模型没准备好时返回 None。"""
    if not _ready or _mat is None or _tok is None:
        return None
    try:
        import torch

        with torch.no_grad():
            batch = _tok([question], padding=True, truncation=True, max_length=128, return_tensors="pt")
            out = _model(**batch)
            vec = torch.nn.functional.normalize(out.last_hidden_state[:, 0], dim=-1).numpy()[0]
        sims = _mat @ vec
        with _lock:
            return {name: float(s) for name, s in zip(_names, sims)}
    except Exception:  # noqa: BLE001
        return None


def ready() -> bool:
    return _ready
