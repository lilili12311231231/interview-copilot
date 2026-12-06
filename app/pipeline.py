from __future__ import annotations

import asyncio
import json
import queue
import re
import threading
import time
from pathlib import Path
from typing import Awaitable, Callable

import numpy as np

from . import config as config_mod
from . import profile as profile_mod
from . import terms as terms_mod
from .asr import ASR
from .audio import AudioCapture
from .llm import LLM

Broadcast = Callable[[dict], Awaitable[None]]

QUESTION_TAILS = ("?", "？", "吗", "呢")
QUESTION_WORDS = (
    "什么", "怎么", "为什么", "如何", "是否", "哪", "几", "多少", "能不能", "有没有",
    "会不会", "可不可以", "介绍", "说说", "讲讲", "谈谈", "聊一聊", "举例", "描述",
    "解释", "区别", "看法", "评价", "认为", "了解", "做过", "遇到过", "负责",
)

SOFT_WORDS = ("薪资", "工资", "待遇", "期望", "规划", "打算", "未来", "职业发展", "why", "为什么选择",
              "为什么离职", "缺点", "优点", "压力", "加班", "出差", "反问", "想了解", "想问我们",
              "还有什么问题", "有什么问题", "评价一下自己", "自我介绍")

STYLE_HINT = {
    "normal": "",
    "shorter": "这次要更短：只讲最核心的 2-3 点，40 秒内说完。",
    "formal": "这次稍微正式一点，但仍然是口语，不要书面报告腔。",
    "star": "这次用 STAR 结构（情境-任务-行动-结果）来组织。",
}

DEMO = [
    ("介绍一下你自己吧", "我叫张伟，五年后端开发经验，主要做高并发交易系统。""我在上一家公司负责订单服务，日常是 Python 和 Go 两个栈。""最有代表性的一件事，是把下单链路从 2000 QPS 做到 12000，P99 从 800 毫秒降到 120 毫秒。""我的特点是喜欢先定位瓶颈再动手，不太喜欢堆机器解决问题。"),
    ("你刚才说 QPS 提升了六倍，具体怎么做的？", "分三步。""第一步先做压测和链路埋点，发现 70% 的耗时在数据库的行锁竞争。""第二步把订单表按用户 ID 分片，热点库存改成 Redis 预扣加异步落库。""第三步把同步调用里非核心的积分、消息推送改成消息队列。""三步做完压测到 12000 QPS，P99 是 120 毫秒。"),
]


KANA_RE = re.compile(r"[\u3040-\u30ff]")
TRAD_ONLY = set("負責電路電壓電容個這來說對時會")


def normalise(audio: np.ndarray) -> np.ndarray:
    """把音量拉到合适区间：太小声是识别错误的主要原因。"""
    x = np.asarray(audio, dtype=np.float32)
    if x.size == 0:
        return x
    peak = float(np.max(np.abs(x)))
    rms = float(np.sqrt(np.mean(x * x)))
    if peak < 1e-4:
        return x
    if peak < 0.5:
        gain = min(0.9 / peak, 12.0)
        x = np.clip(x * gain, -1.0, 1.0)
    elif rms < 0.01:
        gain = min(0.05 / max(rms, 1e-4), 12.0)
        x = np.clip(x * gain, -1.0, 1.0)
    return x


PROMPT_ECHO = ("简体中文", "转写", "术语", "面试对话")
_ODD_SCRIPT = re.compile(r"[\u0600-\u06ff\uac00-\ud7af\u0400-\u04ff\u0e00-\u0e7f]")


def looks_wrong(text: str, language: str | None, prompt: str | None = None,
                duration_s: float = 0.0) -> bool:
    """中文场景下最典型的三种翻车：假名/繁体、把 prompt 复读出来、长音频只出几个字。"""
    if not text:
        return False
    if KANA_RE.search(text):
        return True
    if _ODD_SCRIPT.search(text):   # 阿拉伯文/韩文/西里尔/泰文：中文场景下必是幻觉
        return True
    if re.search(r"(.)\1{5,}", text):   # 同一个字连续 6 次以上：复读
        return True
    if len(text) > 6 and len(set(text)) / len(text) < 0.25:   # 字符种类太少：乱码
        return True
    if (language or "zh").startswith("zh"):
        trad = sum(1 for ch in text if ch in TRAD_ONLY)
        if trad >= 3 and trad / max(len(text), 1) > 0.12:
            return True
    if len(text) <= 40 and any(w in text for w in PROMPT_ECHO):
        # Whisper 在听不懂时会复读 initial_prompt
        return True
    if duration_s >= 2.0 and len(text) < 6:
        return True
    return False


def looks_like_question(text: str) -> bool:
    t = (text or "").strip()
    if len(t) < 4:
        return False
    if t.endswith(QUESTION_TAILS):
        return True
    if any(w in t for w in QUESTION_WORDS):
        return True
    if re.search(r"(讲|说|聊|谈)(一|讲|说)?(下|一下)", t):
        return True
    return False


class Pipeline:
    def __init__(self, cfg: dict, broadcast: Broadcast, demo: bool = False):
        self.cfg = cfg
        self.broadcast = broadcast
        self.demo = demo
        self.loop: asyncio.AbstractEventLoop | None = None

        self.audio_q: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=128)
        self.asr = ASR(cfg["asr"], self._status)
        self.llm = LLM(cfg["llm"])
        self.audio = AudioCapture(cfg["audio"], self.audio_q, self._status)

        self.transcript: list[dict] = []
        self.last_question = ""
        self.last_answer = ""
        self.last_refs: list[str] = []
        self._last_q_ts = 0.0
        self._pending = ""        # 上一段没说完的文本
        self._pending_ts = 0.0
        self._pending_q = ""      # 等待一并作答的问题
        self._q_timer: asyncio.Task | None = None
        self._last_q_text = ""    # 上一次完整问题，用于接续判断
        self._last_q_at = 0.0
        self._q_gen = 0           # 问题代次，防止被取消的任务仍触发
        self._asr_warned = False
        self._fallback_warmed = False
        self._recent: list = []          # 最近的 (音频, 文本)，供「重听」升级
        self.confidence_threshold = float(cfg["asr"].get("confidence_threshold", -1.1))
        self.save_audio = bool(cfg["asr"].get("save_audio", False))

        profile_path = Path(cfg.get("profile", {}).get("file") or "profile.md")
        if not profile_path.is_absolute():
            profile_path = config_mod.BASE_DIR / profile_path
        self.profile_path = profile_path
        self.profile = profile_mod.load_profile(profile_path)
        self.profile_mtime = profile_path.stat().st_mtime if profile_path.exists() else 0.0

        log_dir = config_mod.BASE_DIR / "logs"
        log_dir.mkdir(exist_ok=True)
        for old in sorted(log_dir.glob("session-*.jsonl"))[:-20]:
            try:
                old.unlink()
            except OSError:
                pass
        self.log_path = log_dir / time.strftime("session-%Y%m%d-%H%M.jsonl")
        self.audio_dir = log_dir / "audio"
        self._log("start", config=str(cfg.get("_path")), model=cfg["asr"].get("model"))

        self.auto = bool(cfg["ui"].get("auto_answer", True))
        self.state = {
            "audio": "demo" if demo else "starting",
            "asr": "demo" if demo else "idle",
            "llm": "ready" if self.llm.ready else "no-key",
        }
        self._task: asyncio.Task | None = None
        self._answer_task: asyncio.Task | None = None

    # ------------------------------------------------------------------ 状态
    def describe(self) -> dict:
        return {
            "state": dict(self.state),
            "auto": self.auto,
            "demo": self.demo,
            "audio": self.audio.describe(),
            "asr": self.asr.describe(),
            "llm": self.llm.describe(),
            "config": config_mod.public_view(self.cfg),
            "retrieval": self._retrieval_state(),
            "profile": self.profile_view(),
        }

    def _retrieval_state(self) -> dict:
        try:
            from . import embed as embed_mod
            return {"semantic": embed_mod.ready(), "available": embed_mod.available()}
        except Exception:  # noqa: BLE001
            return {"semantic": False, "available": False}

    def profile_view(self) -> dict:
        self._reload_profile()
        return {
            "path": str(self.profile_path),
            "resume_chars": len(self.profile.get("resume") or ""),
            "cards": [c["name"] for c in self.profile.get("cards", [])],
        }

    def _reload_profile(self) -> None:
        try:
            if not self.profile_path.exists():
                return
            mtime = self.profile_path.stat().st_mtime
            if mtime != self.profile_mtime:
                self.profile = profile_mod.load_profile(self.profile_path)
                self.profile_mtime = mtime
                self._emit({"type": "profile", "profile": self.profile_view()})
        except OSError:
            pass

    def _save_audio(self, audio: np.ndarray, ts: float) -> None:
        """把这一句的音频存到 logs/audio/，方便事后复盘。"""
        try:
            import wave
            self.audio_dir.mkdir(exist_ok=True)
            name = time.strftime("seg-%H%M%S", time.localtime(ts)) + "-" + str(int(ts * 1000))[-3:] + ".wav"
            pcm = (np.clip(np.asarray(audio, dtype=np.float32), -1, 1) * 32767).astype(np.int16)
            with wave.open(str(self.audio_dir / name), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes(pcm.tobytes())
            files = sorted(self.audio_dir.glob("seg-*.wav"))
            for old in files[:-400]:
                try:
                    old.unlink()
                except OSError:
                    pass
        except Exception:  # noqa: BLE001
            pass

    def _log(self, ev: str, **fields) -> None:
        try:
            row = {"t": time.strftime("%H:%M:%S"), "ev": ev, **fields}
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def _emit(self, payload: dict) -> None:
        if not self.loop or self.loop.is_closed():
            return
        asyncio.run_coroutine_threadsafe(self.broadcast(payload), self.loop)

    def _status(self, kind: str, value: str) -> None:
        self.state[kind] = value
        if kind in ("audio", "asr", "audio_device"):
            self._log("status", kind=kind, value=value)
        try:
            self._emit({"type": "status", "kind": kind, "value": value, "state": dict(self.state)})
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ 生命周期
    async def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        blob = (self.profile.get("resume") or "") + " " + " ".join(
            (c.get("readme", "") + c.get("desc", "") + c.get("stack", ""))
            for c in self.profile.get("cards", []))
        threading.Thread(target=terms_mod.build, args=(blob,), name="terms", daemon=True).start()
        try:
            from . import embed as embed_mod
            threading.Thread(target=embed_mod.prepare,
                             args=(self.profile.get("cards", []), profile_mod.card_text),
                             name="embed", daemon=True).start()
        except Exception:  # noqa: BLE001
            pass
        await self.broadcast({"type": "hello", **self.describe()})
        if self.demo:
            self._task = asyncio.create_task(self._demo_loop())
            return
        self.asr.preload()
        self.audio.start()
        self._task = asyncio.create_task(self._consume())
        asyncio.create_task(self._level_loop())

    async def _level_loop(self) -> None:
        tick = 0
        while True:
            await asyncio.sleep(2.0)
            tick += 1
            try:
                await self.broadcast({"type": "level", "v": round(self.audio.level, 4),
                                      "stalls": self.audio.stalls})
            except Exception:  # noqa: BLE001
                pass
            if tick % 3 == 0:  # 每 6 秒记一次，用来看"当时到底有没有声音"
                self._log("level", v=round(self.audio.level, 4), rms=round(self.audio.last_rms, 4),
                          noise=round(self.audio.noise_floor, 4), stalls=self.audio.stalls,
                          device=self.audio.device_name)

    async def stop(self) -> None:
        self.audio.stop()
        for task in (self._task, self._answer_task, self._q_timer):
            if task and not task.done():
                task.cancel()

    # ------------------------------------------------------------------ 主循环
    async def _consume(self) -> None:
        self._log("consume_start")
        beat = 0
        buf = np.zeros(0, dtype=np.float32)
        buf_ts = 0.0
        while True:
            try:
                segment = await asyncio.to_thread(self.audio_q.get, True, 0.3)
            except queue.Empty:
                beat += 1
                if beat % 120 == 0:
                    self._log("consume_idle", qsize=self.audio_q.qsize(),
                              stalls=self.audio.stalls)
                # 缓冲里剩下的短句：等不到下一段就自己冲掉，别让它永远卡住
                if buf.size and time.time() - buf_ts > 0.8:
                    ready, buf = buf, np.zeros(0, dtype=np.float32)
                    if ready.size >= 16000 * 0.45:
                        await self._handle_segment(ready)
                continue
            except Exception as exc:  # noqa: BLE001
                self._log("consume_err", msg=str(exc)[:200])
                await asyncio.sleep(0.5)
                continue
            if not self.asr.ready:
                if self.asr.state == "error" and not self._asr_warned:
                    self._asr_warned = True
                    await self.broadcast({"type": "error",
                                          "msg": f"识别模型没起来：{self.asr.error or '未知原因'}"})
                continue
            now = time.time()
            # 连续短句先拼起来，别把「你有没有用过网络分析仪」切成两半
            if buf.size and now - buf_ts < 0.7:
                buf = np.concatenate([buf, segment])
            else:
                if buf.size >= 16000 * 0.45:
                    leftover, buf = buf, np.zeros(0, dtype=np.float32)
                    await self._handle_segment(leftover)
                buf = segment
            buf_ts = now
            if buf.size >= 16000 * 0.7:
                ready, buf = buf, np.zeros(0, dtype=np.float32)
                await self._handle_segment(ready)

    async def _handle_segment(self, segment: np.ndarray) -> None:
        started = time.perf_counter()
        self._log("consume_seg", dur=round(len(segment) / 16000, 2))
        try:
            segment = normalise(segment)
            if self.save_audio:
                self._save_audio(segment, started)
        except Exception as exc:  # noqa: BLE001
            self._log("preprocess_err", msg=f"{type(exc).__name__}: {exc}"[:160])
            return
        context = self.transcript[-1]["text"] if self.transcript else ""
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(self.asr.transcribe, segment, "main", context),
                timeout=20.0)
            text = (result.text or "").strip()
            self._log("asr_raw", chars=len(text), lp=round(result.logprob, 2),
                      head=text[:40])
            model_tag = self.asr.short_name("main")
            duration = len(segment) / 16000
            suspicious = looks_wrong(text, self.asr.language, self.asr.initial_prompt, duration)
            need_better = (result.logprob < self.confidence_threshold or suspicious)
            if text and need_better and len(segment) >= 16000 * 1.2 and self.asr.has_fallback:
                await self.broadcast({"type": "refining", "text": text,
                                      "logprob": round(result.logprob, 2)})
                better = await asyncio.wait_for(
                    asyncio.to_thread(self.asr.transcribe, segment, "fallback", context),
                    timeout=45.0)
                if better.text and (better.logprob >= result.logprob or suspicious):
                    text, model_tag = better.text.strip(), self.asr.short_name("fallback")
            # 无论用哪个模型，最终文本不可信就不进转写、也不去问模型
            if looks_wrong(text, self.asr.language, self.asr.initial_prompt, duration):
                self._log("drop", text=text, reason="unreliable", model=model_tag)
                await self.broadcast({"type": "error",
                                      "msg": "这句没听清，已丢弃（点 Alt+5 可用大模型重听）"})
                return
        except asyncio.TimeoutError:
            self._log("asr_timeout", dur=round(len(segment) / 16000, 2))
            await self.broadcast({"type": "error", "msg": "这句识别超时，已跳过"})
            return
        except Exception as exc:  # noqa: BLE001
            self._log("asr_err", msg=f"{type(exc).__name__}: {exc}"[:200])
            await self.broadcast({"type": "error", "msg": f"识别失败：{exc}"})
            return
        text = (text or "").strip()
        if not text:
            return
        if re.fullmatch(r"[嗯啊哦呃行好对是吧呀嘛。，、？?\s]+", text):
            self._log("filler", text=text)
            return
        text, fixes = terms_mod.correct(text)
        if fixes:
            self._log("fix", fixes=fixes, text=text)

        if not self._fallback_warmed:
            self._fallback_warmed = True
            try:
                self.asr.warm_fallback()   # 后台加载大模型，Alt+5 不用等十几秒
                self._log("warm_fallback")
            except Exception:  # noqa: BLE001
                pass

        # 长问题常被切成几段：上一段没有句末标点就拼起来，别当成两个问题
        now_ts = time.time()
        if self._pending and now_ts - self._pending_ts < 6.0 \
                and not re.search(r"[。！？?!]$", self._pending):
            text = (self._pending + text).strip()
            self._log("merge", text=text[:40])
        self._pending = "" if re.search(r"[。！？?!]$", text) else text
        self._pending_ts = now_ts
        self._recent.append((segment, text))
        if len(self._recent) > 8:
            self._recent.pop(0)
        item = {"text": text, "ts": time.time(), "model": model_tag,
                "asr_ms": int((time.perf_counter() - started) * 1000)}
        self._log("segment", text=text, asr_ms=item["asr_ms"], model=model_tag,
                  logprob=round(result.logprob, 2))
        self.transcript.append(item)
        await self.broadcast({"type": "segment", **item})
        short_frag = len(text.strip("。，、？！?!")) < 6 and not text.endswith(("?", "？", "吗", "呢"))
        stale_q = (self._pending and now_ts - self._pending_ts > 6.0
                   and looks_like_question(self._pending))
        if self.auto and not short_frag and (looks_like_question(text) or stale_q):
            now = time.time()
            merged = text
            if self._last_q_ts and now - self._last_q_ts <= 4.0 and self.last_question:
                merged = (self.last_question + " " + text).strip()[-120:]
            self._last_q_ts = now
            if self._pending_q and now - self._pending_ts < 3.0:
                merged = (self._pending_q + " " + merged).strip()[-160:]
            elif (self._last_q_text and now - self._last_q_at < 12.0
                  and text.strip()[:1] and self._last_q_text.rstrip("。？！?! ")[-1:] == text.strip()[:1]):
                # 上一句被切在词中间（如「管理系」+「系统你能不能」），接起来重问一次
                merged = (self._last_q_text.rstrip("。？！?! ") + text.strip()).strip()[-180:]
                self._log("stitch", text=merged[:40])
            self._last_q_text = merged
            self._last_q_at = now
            self._pending_q = merged
            if self._q_timer and not self._q_timer.done():
                self._q_timer.cancel()
            # 长问题多半还有后半句，多等一会儿；短问题尽快作答
            delay = 3.0 if len(merged) > 40 else 1.2
            self._q_gen += 1
            self._q_timer = asyncio.create_task(self._fire_question(delay, self._q_gen))

    async def _fire_question(self, delay: float, gen: int) -> None:
        try:
            await asyncio.sleep(delay)
            # 对方还在说就别急着答，等他真的停下来，避免把长问题切成两半
            for _ in range(8):
                if self.audio.level < 0.012:
                    break
                await asyncio.sleep(0.7)
        except asyncio.CancelledError:
            return
        if gen != self._q_gen or not self.auto:
            return                      # 已经被更新的问题取代，或者用户关了自动
        q = self._pending_q
        self._pending_q = ""
        if q:
            await self.ask(q)
    async def _demo_loop(self) -> None:
        await asyncio.sleep(1.0)
        while True:
            for question, answer in DEMO:
                item = {"text": question, "ts": time.time(), "asr_ms": 380}
                self.transcript.append(item)
                await self.broadcast({"type": "segment", **item})
                await self.ask(question, demo_answer=answer)
                await asyncio.sleep(14)

    # ------------------------------------------------------------------ 生成
    async def ask(self, question: str, style: str = "normal", demo_answer: str | None = None) -> None:
        question = (question or "").strip()
        if not question:
            return
        self.last_question = question
        refs = profile_mod.select_relevant(self.profile.get("cards", []), question, k=2,
                                           prefer=self.last_refs[:1])
        # 接着上一个项目追问时，只给它一个项目的材料，避免两个项目的细节被混着用
        if refs and self.last_refs and refs[0].get("name") == self.last_refs[0]:
            refs = refs[:1]
        self.last_refs = [c["name"] for c in refs]
        await self.broadcast({"type": "refs", "items": self.last_refs})
        if self._answer_task and not self._answer_task.done():
            self._answer_task.cancel()
            try:
                await self._answer_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        self._answer_task = asyncio.create_task(self._answer(question, style, demo_answer, refs))

    async def _answer(self, question: str, style: str, demo_answer: str | None,
                      refs: list | None = None) -> None:
        self.last_answer = ""
        started = time.perf_counter()
        first_ms: int | None = None
        chars = 0
        await self.broadcast({"type": "answer_start", "question": question, "style": style})
        try:
            stream = self._demo_stream(demo_answer) if demo_answer else \
                self.llm.stream(self._messages(question, style, refs or []))
            async for piece in stream:
                if first_ms is None:
                    first_ms = int((time.perf_counter() - started) * 1000)
                chars += len(piece)
                self.last_answer += piece
                await self.broadcast({"type": "delta", "text": piece})
            total_ms = int((time.perf_counter() - started) * 1000)
            self._log("answer", question=question[:60], first_ms=first_ms, ms=total_ms,
                      chars=chars, refs=self.last_refs)
            await self.broadcast({"type": "answer_end",
                                  "ms": total_ms,
                                  "first_ms": first_ms, "chars": chars})
        except asyncio.CancelledError:
            try:
                await asyncio.shield(self.broadcast({"type": "answer_end", "cancelled": True}))
            except Exception:  # noqa: BLE001
                pass
            raise
        except Exception as exc:  # noqa: BLE001
            self._log("error", msg=str(exc)[:200])
            await self.broadcast({"type": "error", "msg": str(exc)})
            await self.broadcast({"type": "answer_end", "error": True})

    async def _demo_stream(self, text: str):
        for i in range(0, len(text), 4):
            await asyncio.sleep(0.03)
            yield text[i:i + 4]

    # ------------------------------------------------------------------ prompt
    def _messages(self, question: str, style: str, refs: list | None = None) -> list[dict]:
        self._reload_profile()
        profile_cfg = self.cfg.get("profile", {})
        resume = (self.profile.get("resume") or profile_cfg.get("resume") or "").strip() \
            or "（候选人未提供简历，请给出通用但具体的回答）"
        manner = profile_cfg.get("style") or "第一人称、口语化、短句，能直接念出来"
        recent = self._recent_transcript()
        hint = STYLE_HINT.get(style, "")
        cards = self.profile.get("cards") or []
        listing = "\n".join(
            "- " + c["name"] + "：" + (c.get("desc") or "（无描述）")
            + ("（" + c["stack"] + "）" if c.get("stack") else "")
            for c in cards[:10]
        ) or "（无）"
        detail = "\n\n".join(
            "### " + c["name"] + "\n链接：" + (c.get("url") or "-")
            + "\n技术栈：" + (c.get("stack") or "-")
            + "\n说明：" + (c.get("readme") or c.get("desc") or "（无）")
            for c in (refs or [])
        )

        tech_words = ("PCB", "电路", "总线", "寄存器", "代码", "驱动", "中断", "采样", "协议", "布局",
                      "封装", "阻抗", "电源", "bootloader", "任务", "调度")
        target = (self.profile.get("target") or "").strip()
        target_hit = bool(target) and any(w in question for w in
                                          ("视源", "CVTE", "公司", "岗位", "FAE", "技术支持", "为什么选", "为什么来"))
        soft = any(w in question for w in SOFT_WORDS) and not any(
            w.lower() in question.lower() for w in tech_words)
        if soft:
            intent = self.profile.get("intent") or {}
            intent_text = "；".join(f"{k}：{v}" for k, v in intent.items()) or "（未填写）"
            system = (
                "你在给面试中的候选人递一张小抄。这是 HR / 软性问题，不是技术题。\n\n"
                "硬要求：\n"
                "- 3 到 4 行，每行不超过 22 个字\n"
                "- 第一行给态度或结论，后面给具体依据\n"
                "- 不要空话（「我很有责任心」这种一律不许写）\n"
                "- 薪资问题：先写「先问区间」，再给候选人的期望数字；没有数字就写「按岗位区间谈」\n"
                "- 反问类：给 3 个具体问题，要能问出真信息（团队规模、交付节奏、技术栈、晋升标准）\n"
                "- 只用下面「求职意向」里的真实信息，没有的不要编\n"
                "- 只答被问到的那一件事：问加班就只说加班，不许把薪资、地点、到岗时间一起塞进来\n\n"
                f"候选人求职意向：\n{intent_text}\n\n"
                + (f"本次面试的目标公司/岗位资料：\n{target}\n\n" if target_hit else "")
                + f"候选人简历：\n{resume[:1500]}"
            )
            if any(w in question for w in ("优点", "缺点", "性格", "评价自己", "自我评价")):
                system += ("\n\n【必须包含】第一行必须写出「性格热情开朗，喜欢探索前沿技术」，"
                           "这是求职意向里原话；缺点要选真实的并给出改法，不许用「太追求完美」。")
            user = (
                f"问题：{question}\n\n"
                + "直接说，3-4 句，别的话一个字都不要。"
            )
            return [{"role": "system", "content": system}, {"role": "user", "content": user}]

        bullet_style = str(self.cfg.get("ui", {}).get("answer_style", "bullets")) == "bullets"
        if bullet_style:
            system = (
                "你在替面试中的候选人写他要说出口的话。不是笔记，不是要点罗列，\n"
                "是这个人张嘴就能说的一段回答。\n\n"
                "硬要求：\n"
                "- 第一句直接回答：给结论、给数字、给「是/不是」，不要铺垫不要绕\n"
                "- 再用 2 到 3 句支撑，每句只说一个点\n"
                "- 第一人称「我」，口语，句子短\n"
                "- 不许用含糊词：可能、大概、应该、我觉得、基本上\n"
                "- 不许用「首先/其次/此外/综上」，不许名词堆叠\n"
                "- 不许用箭头、斜杠、破折号串流程（A→B→C 这种不算回答）\n"
                "- 同一个信息只说一次，不许换句话再说一遍\n"
                "- 讲流程必须用完整句子：先做了什么、怎么做的、为什么这么做\n"
                "- 总字数 60 到 100 字\n"
                "- 数字和型号只能用简历或项目详情里的，没有就不说\n\n"
                "反例（笔记体，不要）：「PFD 比相位差→电荷泵→环路滤波→VCO」\n"
                "正例（人话）：「PLL 是一个相位负反馈环。PFD 比较参考和反馈的相位差，滤波后控制 VCO，" +
                "输出再除 N 送回去，锁定的时候 fout 等于 N 乘 fref。」\n"
                "反例（含糊）：「这个问题我可能了解一些，大概是跟时钟相关的。」\n"
                "正例（直给）：「8M 到 72M 是 PLL 倍频 9 倍，不是分频。」\n"
                "反例（流程图，不要）：「TIM3 1kHz 触发 ADC+DMA → 中值滤波 → 滑动平均 → 故障矩阵」\n"
                "正例（讲清实现）：「TIM3 每毫秒触发一次，ADC 用 DMA 把两路采样直接搬进内存，不占 CPU；"
                + "拿到一组数先做五点中值把尖峰剔掉，再做八点滑动平均平滑；结果每十毫秒进一次故障矩阵判断。」\n\n"
                f"候选人简历：\n{resume}\n\n"
                f"项目清单：\n{listing}"
            )
            style_extra = ""
            if style == "shorter":
                system += ("\n\n【本次格式要求，覆盖上面所有规定】\n"
                           "只输出 2 句话，总共不超过 40 字。不要第 3 句。")
            elif style == "star":
                system += ("\n\n【本次格式要求，覆盖上面所有格式规定】\n"
                           "只输出 4 行，每行分别以「情境：」「任务：」「行动：」「结果：」开头。")
            user = (
                f"最近对话：{recent}\n\n"
                + (f"相关项目详情（不相关就忽略）：\n{detail}\n\n" if detail else "")
                + (f"目标公司/岗位资料：\n{target}\n\n" if target_hit else "")
                + f"问题：{question}\n\n"
                + (f"{style_extra}\n" if style_extra else "")
                + ("只说 2 句，别的话一个字都不要。" if style == "shorter"
                   else "按 STAR 说 4 句，别的话一个字都不要。" if style == "star"
                   else "直接说，60-100 字，别的话一个字都不要。")
            )
            return [{"role": "system", "content": system}, {"role": "user", "content": user}]

        system = (
            "你是面试实时助手。候选人正在参加一场真实面试，面试官刚问了一个问题。\n"
            "请给出一份「可以直接照着念」的回答。\n\n"
            "要求：\n"
            f"- 中文，{manner}\n"
            "- 先给一句结论，再分 3-5 个要点，总长度 200-300 字（约 60-75 秒口播）\n"
            "- 优先使用候选人简历里的真实经历和数字，不要编造简历里没有的公司或项目\n"
            "- 使用「第一…第二…」或「分三步」这种口语过渡，不要用 markdown 标题和符号\n"
            "- 不要在开头说「好的」「这个问题」「感谢提问」这类废话\n"
            "- 如果问题涉及候选人的开源项目，引用下面「项目详情」里的真实信息（技术点、数据、难点）\n"
            "- 只讲「项目详情」里给出的项目，不要把它和别的项目混在一起；没给项目详情就只依据简历\n"
            f"{hint}\n\n"
            f"候选人简历：\n{resume}\n\n"
            f"候选人的开源项目清单：\n{listing}"
        )
        user = (
            f"最近的对话（转写可能有错字，请自行纠正理解）：\n{recent}\n\n"
            + (f"与问题相关的项目详情（不相关就忽略，不要硬套）：\n{detail}\n\n" if detail else "")
            + f"面试官的问题：{question}\n\n"
            "现在给出回答，只输出回答本身。"
        )
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def _recent_transcript(self, limit: int = 1200) -> str:
        lines = [item["text"] for item in self.transcript[-12:]]
        text = "\n".join(lines)
        return text[-limit:] if len(text) > limit else text

    # ------------------------------------------------------------------ 控制
    def snapshot(self) -> dict:
        return {
            "type": "snapshot",
            "segments": self.transcript[-12:],
            "question": self.last_question,
            "answer": self.last_answer,
            "auto": self.auto,
        }

    async def refine_last(self) -> None:
        if not self._recent:
            await self.broadcast({"type": "error", "msg": "还没有可以重听的句子"})
            return
        if not self.asr.has_fallback:
            await self.broadcast({"type": "error", "msg": "没有配置 asr.fallback_model"})
            return
        audio, old_text = self._recent[-1]
        await self.broadcast({"type": "refining", "text": old_text, "manual": True})
        try:
            better = await asyncio.to_thread(self.asr.transcribe, audio, "fallback")
        except Exception as exc:  # noqa: BLE001
            await self.broadcast({"type": "error", "msg": f"重听失败：{exc}"})
            return
        new_text = (better.text or "").strip()
        if not new_text:
            return
        new_text, fixes = terms_mod.correct(new_text)
        if fixes:
            self._log("fix", fixes=fixes, text=new_text)
        self._recent[-1] = (audio, new_text)
        if self.transcript:
            self.transcript[-1]["text"] = new_text
            self.transcript[-1]["model"] = "medium"
        await self.broadcast({"type": "segment_update", "text": new_text,
                              "ts": time.time(), "model": "medium"})
        if self.auto and looks_like_question(new_text):
            await self.ask(new_text)

    def set_source(self, source: str) -> None:
        source = "microphone" if str(source).startswith("mic") else "loopback"
        if source == self.cfg["audio"].get("source") and self.audio.device_name:
            return
        self.cfg["audio"]["source"] = source
        try:
            self.audio.stop()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.8)
        self.audio = AudioCapture(self.cfg["audio"], self.audio_q, self._status)
        self.audio.start()
        self._log("source", source=source)

    def set_auto(self, value: bool) -> None:
        self.auto = bool(value)

    def clear(self) -> None:
        self.transcript.clear()
