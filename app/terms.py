"""同音字纠正：把「机于 / 机鱼 / 分布是」这类识别错误改回你简历里的真实术语。

做法：
1. 术语表 = 你在简历/项目里真的写过的词（不在你资料里的词不参与），加一份嵌入式常用词
2. 用拼音做索引，只有拼音完全一致才替换（机于 → 基于）
3. 用 jieba 词典做保护：本身就是正常词的不动（「机遇」不会被改成「基于」）
"""
from __future__ import annotations

import threading
from typing import Iterable

SEED = [
    "基于", "简历", "编码器", "主站", "从站", "电机", "驱动", "降额", "导通", "损耗",
    "滤波", "采样", "看门狗", "故障", "确认", "迟滞", "恢复", "锁存", "寄存器", "中断",
    "串口", "总线", "差分", "阻抗", "焊接", "打样", "保险丝", "去耦", "校准", "闭环",
    "步进", "脉冲", "分压", "上位机", "轮询", "报文", "校验", "波特率", "晶振", "最小系统",
    "电源", "接地", "覆铜", "过孔", "丝印", "贴片", "回流焊", "万用表", "分布式", "保护",
    "阈值", "占空比", "集成", "并行", "协议", "拔码", "烧录", "调试", "工控", "采集",
    "定时器", "纹波", "瞬态", "任务", "优先级", "调度", "中断", "优先级", "栈", "内存",
    "原理图", "封装", "打样", "贴片", "回流焊", "示波器", "逻辑分析仪", "万用表", "眼图",
    "阻抗", "等长", "地平面", "去耦电容", "旁路", "滤波电容", "上拉", "下拉", "分压电阻",
]

EN_CANON = {
    "python": "Python", "linux": "Linux", "ubuntu": "Ubuntu", "git": "Git", "gcc": "GCC",
    "makefile": "Makefile", "cmake": "CMake", "gdb": "GDB", "shell": "Shell", "bash": "Bash",
    "i2c": "I2C", "iic": "I2C", "spi": "SPI", "uart": "UART", "can": "CAN", "adc": "ADC",
    "dac": "DAC", "pwm": "PWM", "mos": "MOS", "ldo": "LDO", "dcdc": "DCDC", "buck": "Buck",
    "boost": "Boost", "pll": "PLL", "rtos": "RTOS", "freertos": "FreeRTOS", "stm32": "STM32",
    "esp32": "ESP32", "arm": "ARM", "pid": "PID", "pcb": "PCB", "usb": "USB", "hdmi": "HDMI",
    "ddr": "DDR", "gpio": "GPIO", "dma": "DMA", "flash": "Flash", "sram": "SRAM", "eeprom": "EEPROM",
    "ecu": "ECU", "mcu": "MCU", "soc": "SOC", "bms": "BMS", "pcb": "PCB", "spi": "SPI", "i2c": "I2C",
    "uart": "UART", "can": "CAN", "adc": "ADC", "dac": "DAC", "pwm": "PWM", "gpio": "GPIO",
    "volatile": "volatile", "static": "static", "const": "const", "extern": "extern",
    "register": "register", "inline": "inline", "typedef": "typedef", "sizeof": "sizeof",
    "struct": "struct", "union": "union", "enum": "enum", "goto": "goto", "malloc": "malloc",
    "free": "free", "memcpy": "memcpy", "memset": "memset", "strcpy": "strcpy", "strlen": "strlen",
    "printf": "printf", "sprintf": "sprintf", "switch": "switch", "default": "default",
    "return": "return", "break": "break", "continue": "continue", "while": "while",
}
PHONETIC = {"派森": "Python", "林纳克斯": "Linux", "里纳克斯": "Linux", "李纳克斯": "Linux",
            "优班图": "Ubuntu", "吉特": "Git"}

_lock = threading.Lock()
_index: dict[str, set[str]] = {}
_words: set[str] = set()
_ready = False


def _load_words() -> set[str]:
    try:
        import jieba

        jieba.initialize()
        return set(jieba.dt.FREQ)
    except Exception:  # noqa: BLE001
        return set()


def build(profile_blob: str) -> None:
    """在后台线程里建索引；build 完成前 correct() 直接原样返回。"""
    global _ready
    try:
        from pypinyin import lazy_pinyin

        terms = list(SEED)
        # 资料里出现两次以上的中文词也收进来（项目名、器件名之类）
        for cand in _candidate_terms(profile_blob):
            if cand not in terms:
                terms.append(cand)

        index: dict[str, set[str]] = {}
        for t in terms:
            index.setdefault("".join(lazy_pinyin(t)), set()).add(t)

        words = _load_words()
        with _lock:
            _index.clear()
            _index.update(index)
            _words.clear()
            _words.update(words)
            _ready = True
    except Exception:  # noqa: BLE001
        pass


def _candidate_terms(text: str) -> Iterable[str]:
    """从资料里捞中文技术词：2~5 字、在文中至少出现两次。"""
    counts: dict[str, int] = {}
    for n in (2, 3, 4, 5):
        for i in range(len(text) - n + 1):
            w = text[i:i + n]
            if all("\u4e00" <= ch <= "\u9fff" for ch in w):
                counts[w] = counts.get(w, 0) + 1
    import re as _re
    return [w for w, c in counts.items() if c >= 2 and _re.search(r"[A-Za-z0-9]", w)]


def _cuts_word(text: str, start: int, length: int) -> bool:
    """窗口尾部是否切断了一个「往窗口外延伸」的词。

    例：「几个|任务」里取窗口「个任」，「任务」从第 2 个字开始、延伸到窗口外，属于切断；
    而「定时期」里的「时期」正好在窗口内结束，不算切断。
    """
    end = start + length
    for j in range(start + 1, end):
        for n in (2, 3, 4):
            w = text[j:j + n]
            if len(w) == n and w in _words and j + n > end:
                return True
    return False


def _lev(a: str, b: str) -> int:
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


SPLIT_WORDS = (
    (r"\btype\s*def\w*", "typedef"),
    (r"\bsize\s*of\w*", "sizeof"),
    (r"\bexternals?\b", "extern"),
    (r"\bvolatile?\b", "volatile"),
)


def _fix_english(text: str) -> tuple[str, list[tuple[str, str]]]:
    """英文术语纠错：先合并被拆开的词，再替换音译，最后按编辑距离纠正拼写。"""
    import re as _re
    fixes: list[tuple[str, str]] = []
    for pat, canon in SPLIT_WORDS:
        def _sub(m, canon=canon):
            got = m.group(0)
            if got != canon:
                fixes.append((got, canon))
            return canon
        text = _re.sub(pat, _sub, text, flags=_re.I)

    for zh, en in PHONETIC.items():
        if zh in text:
            text = text.replace(zh, en)
            fixes.append((zh, en))

    def repl(m):
        w = m.group(0)
        low = w.lower()
        if low in EN_CANON:
            if w != EN_CANON[low]:
                fixes.append((w, EN_CANON[low]))
            return EN_CANON[low]
        best = min(EN_CANON, key=lambda c: _lev(low, c))
        dist = _lev(low, best)
        if len(w) <= 3:
            limit = 1          # 三字母缩写只允许差一个字母（DCU→ECU），避免 ECU→GCC
        elif len(w) <= 5:
            limit = 2
        else:
            limit = 3
        if dist <= limit and abs(len(low) - len(best)) <= 3:
            fixes.append((w, EN_CANON[best]))
            return EN_CANON[best]
        return w

    return _re.sub(r"[A-Za-z][A-Za-z0-9]*", repl, text), fixes


def correct(text: str) -> tuple[str, list[tuple[str, str]]]:
    if not text or not _ready:
        return text, []
    from pypinyin import lazy_pinyin

    text, en_fixes = _fix_english(text)
    out: list[str] = []
    fixes: list[tuple[str, str]] = list(en_fixes)
    i = 0
    n_text = len(text)
    while i < n_text:
        hit = None
        for n in (5, 4, 3, 2):
            w = text[i:i + n]
            if len(w) < 2 or not all("\u4e00" <= ch <= "\u9fff" for ch in w):
                continue
            # 窗口末尾如果切进了后面的词（「几个|任务」里的「个任」），跳过，
            # 否则会把「几个任务」改成「几个人务」
            if _cuts_word(text, i, n):
                continue
            with _lock:
                cands = _index.get("".join(lazy_pinyin(w)))
                known = w in _words
            if known or not cands or w in cands:
                continue
            hit = sorted(cands)[0]
            break
        if hit:
            fixes.append((text[i:i + len(hit)], hit))
            out.append(hit)
            i += len(hit)
        else:
            out.append(text[i])
            i += 1
    return "".join(out), fixes


def ready() -> bool:
    return _ready
