"""同音字与中英混说术语纠正：把「机于 / 文波 / I方C / 看总线 / DSP3自3」改回真实技术术语。

做法：
1. 先走上下文明确的口语/方言短语规则（I方C→I2C、看总线→CAN总线、电器特性→电气特性等）
2. 英文术语规范化：先保护常见英文词与真实缩写（ID/Modbus/SOH 等），只对高置信拼写偏差做编辑距离纠正
3. 中文同音字：用拼音做唯一索引，保护常用词与跨词边界（「机遇」不会变「基于」，「几个任务」不会变「几个人务」）
"""
from __future__ import annotations

import re
import threading
from typing import Iterable

SEED = [
    "基于", "简历", "嵌入式", "单片机", "微控制器", "编码器", "传感器", "收发器", "驱动器", "稳压器",
    "主站", "从站", "上位机", "下位机", "电机", "驱动", "步进", "步进电机", "闭环", "全向轮", "差速",
    "脉冲", "降额", "导通", "损耗", "滤波", "采样", "采样率", "分辨率", "分压", "分压电阻", "分流电阻",
    "采样电阻", "上拉", "下拉", "上拉电阻", "下拉电阻", "终端电阻", "去耦", "去耦电容", "旁路", "滤波电容",
    "负载电容", "自恢复保险丝", "保险丝", "防反接", "反电动势", "看门狗", "独立看门狗", "窗口看门狗",
    "故障", "故障注入", "确认", "迟滞", "恢复", "锁存", "寄存器", "保持寄存器", "对象字典",
    "中断", "空闲中断", "外部中断", "串口", "总线", "差分", "差分线", "差分阻抗", "特性阻抗", "阻抗",
    "等长", "地平面", "接地", "共地", "共模", "差模", "光耦", "电感", "饱和电流", "直流电阻",
    "肖特基", "续流", "同步整流", "软启动", "锁相环", "压摆率", "米勒平台", "米勒电容", "死区", "死区时间",
    "晶振", "最小系统", "电源", "纹波", "瞬态", "过压", "欠压", "过流", "过温", "短路",
    "焊接", "打样", "贴片", "回流焊", "热风枪", "助焊剂", "虚焊", "连锡", "立碑", "覆铜", "过孔", "丝印",
    "飞针", "原理图", "封装", "万用表", "示波器", "逻辑分析仪", "眼图", "校准", "轮询", "报文", "校验",
    "校验和", "奇偶校验", "帧头", "大端", "小端", "字节序", "波特率", "预分频", "重装载", "占空比",
    "阈值", "分布式", "保护", "集成", "并行", "协议", "拔码", "烧录", "调试", "工控", "采集", "定时器",
    "任务", "优先级", "优先级反转", "调度", "互斥锁", "信号量", "自旋锁", "消息队列", "任务通知",
    "环形缓冲", "缓冲区", "临界区", "状态机", "栈", "栈溢出", "内存", "内存泄漏", "野指针",
    "函数指针", "指针函数", "结构体", "联合体", "位操作", "库仑积分", "开路电压", "热敏电阻",
    "推挽输出", "开漏输出",
]

EN_CANON = {
    # 语言与工具
    "python": "Python", "linux": "Linux", "ubuntu": "Ubuntu", "git": "Git", "gcc": "GCC",
    "makefile": "Makefile", "cmake": "CMake", "gdb": "GDB", "shell": "Shell", "bash": "Bash",
    "keil": "Keil", "mdk": "MDK", "cubemx": "CubeMX", "hal": "HAL", "cmsis": "CMSIS",
    "fatfs": "FATFS", "gerber": "Gerber", "eda": "EDA", "fae": "FAE",
    # 总线与接口
    "i2c": "I2C", "iic": "I2C", "spi": "SPI", "qspi": "QSPI", "uart": "UART", "usart": "USART",
    "can": "CAN", "canopen": "CANopen", "modbus": "Modbus", "rs485": "RS485", "rs232": "RS232",
    "rs422": "RS422", "ttl": "TTL", "usb": "USB", "hdmi": "HDMI", "lvds": "LVDS", "edp": "eDP",
    "fsmc": "FSMC", "sdio": "SDIO", "swd": "SWD", "jtag": "JTAG", "ble": "BLE", "wifi": "WiFi",
    "udp": "UDP", "tcp": "TCP", "http": "HTTP", "mqtt": "MQTT",
    # 外设、芯片与硬件缩写
    "id": "ID", "adc": "ADC", "dac": "DAC", "pwm": "PWM", "gpio": "GPIO", "dma": "DMA",
    "isr": "ISR", "irq": "IRQ", "nvic": "NVIC", "exti": "EXTI", "tim": "TIM",
    "iwdg": "IWDG", "wwdg": "WWDG", "fifo": "FIFO",
    "mos": "MOS", "mosfet": "MOSFET", "pmos": "PMOS", "nmos": "NMOS", "igbt": "IGBT",
    "ldo": "LDO", "dcdc": "DCDC", "buck": "Buck", "boost": "Boost", "pll": "PLL", "vco": "VCO",
    "pfd": "PFD", "gbw": "GBW", "esr": "ESR", "dcr": "DCR",
    "ntc": "NTC", "tvs": "TVS", "esd": "ESD", "emc": "EMC", "emi": "EMI",
    "qfn": "QFN", "sop": "SOP", "bga": "BGA", "bom": "BOM", "drc": "DRC",
    "rtos": "RTOS", "freertos": "FreeRTOS", "stm32": "STM32", "stm32f103": "STM32F103",
    "stm32f407": "STM32F407", "f103": "F103", "f407": "F407", "esp32": "ESP32",
    "esp32s3": "ESP32-S3", "arm": "ARM", "pid": "PID", "pcb": "PCB", "ddr": "DDR",
    "flash": "Flash", "sram": "SRAM", "psram": "PSRAM", "eeprom": "EEPROM",
    "ecu": "ECU", "mcu": "MCU", "cpu": "CPU", "ram": "RAM", "rom": "ROM", "fpu": "FPU", "dsp": "DSP",
    "soc": "SOC", "soh": "SOH", "ocv": "OCV", "bms": "BMS",
    "pdo": "PDO", "sdo": "SDO", "rpdo": "RPDO", "tpdo": "TPDO", "nmt": "NMT",
    "oled": "OLED", "tft": "TFT", "lcd": "LCD", "led": "LED",
    "tja1050": "TJA1050", "sp3485": "SP3485", "ina226": "INA226", "at24c02": "AT24C02",
    "mpu6050": "MPU6050", "ov2640": "OV2640", "servo42c": "SERVO42C",
    "vgs": "Vgs", "vds": "Vds", "vth": "Vth", "cgd": "Cgd", "cgs": "Cgs", "qgd": "Qgd",
    # C 关键字与标准库函数（保护起来，防止被误改成别的词）
    "volatile": "volatile", "static": "static", "const": "const", "extern": "extern",
    "register": "register", "inline": "inline", "typedef": "typedef", "sizeof": "sizeof",
    "struct": "struct", "union": "union", "enum": "enum", "goto": "goto",
    "int": "int", "char": "char", "void": "void", "float": "float", "double": "double",
    "short": "short", "long": "long", "signed": "signed", "unsigned": "unsigned", "bool": "bool",
    "malloc": "malloc", "free": "free", "memcpy": "memcpy", "memset": "memset",
    "strcpy": "strcpy", "strlen": "strlen", "printf": "printf", "sprintf": "sprintf",
    "switch": "switch", "default": "default", "return": "return", "break": "break",
    "continue": "continue", "while": "while", "main": "main",
}

# 明确已知的 3~4 字母硬件缩写误识映射
ACRONYM_FIX = {
    "bcu": "ECU", "dcu": "ECU", "eccu": "ECU",
    "adp": "ADC", "pwn": "PWM", "ld0": "LDO", "i2s": "I2S",
}

# 常见日常英文词：不参与编辑距离模糊匹配，避免 good→goto、just→USB、fire→free
_EN_STOP = {
    "the", "and", "for", "are", "but", "not", "you", "all", "her", "was", "one", "our", "out",
    "day", "get", "gets", "got", "has", "had", "him", "his", "how", "man", "new", "now", "old",
    "see", "two", "way", "who", "did", "its", "let", "put", "say", "she", "too", "use", "used",
    "dad", "mom", "lot", "lots", "job", "car", "fire", "good", "help", "just", "like", "look",
    "make", "makes", "more", "most", "much", "must", "nice", "only", "over", "part", "plan",
    "play", "real", "room", "same", "show", "side", "site", "some", "sort", "stay", "such",
    "sure", "take", "tell", "than", "that", "them", "then", "they", "this", "time", "very",
    "want", "well", "went", "were", "what", "when", "will", "with", "work", "your", "from",
    "have", "into", "know", "back", "been", "call", "called", "come", "does", "down", "even",
    "find", "give", "hand", "head", "high", "home", "keep", "kind", "last", "left", "life",
    "line", "live", "long", "made", "mean", "mind", "move", "name", "need", "next", "open",
    "pass", "said", "seem", "shot", "soon", "stop", "turn", "unit", "units", "wait", "week",
    "year", "yeah", "okay", "sorry", "thank", "thanks", "please", "pretty", "better", "little",
    "still", "where", "thing", "things", "think", "right", "there", "their", "about", "after",
    "again", "never", "other", "going", "would", "could", "should", "maybe", "first", "water",
}

PHONETIC = {
    "派森": "Python", "林纳克斯": "Linux", "里纳克斯": "Linux", "李纳克斯": "Linux",
    "优班图": "Ubuntu", "吉特": "Git", "莫德巴斯": "Modbus", "摩德巴斯": "Modbus",
    "莫斯管": "MOS管", "摩斯管": "MOS管",
}

# 上下文明确的口语中英混说 / 方言近音短语纠正（来自真实面试转写日志）
ORAL_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"(?:iPhone|iphone|[IiFf爱艾二一]\s*方)\s*[Cc]\s*总结", "I2C总线"),
    (r"(?:iPhone|iphone|[IiFf爱艾二一]\s*方)\s*[Cc]", "I2C"),
    (r"[DE1]SP\s*3\s*(?:2\s*[-—]?\s*[Ss]\s*3|[自字之Ss]\s*3)", "ESP32-S3"),
    (r"ESP\s*3\s*[自字之]\s*3", "ESP32-S3"),
    (r"(?<![A-Za-z])[DE1]SP\s*32(?![0-9])", "ESP32"),
    (r"STM\s*3\s*[二两]", "STM32"),
    (r"48\s*五(?=通信|总线)", "485"),
    (r"双\s*(?:EC|BCU|DCU|ECCU)(?![A-Za-z0-9])", "双ECU"),
    (r"(?:按看|看)\s*(?=总线|通信|报文|收发器|控制器|滤波器|过滤器|仲裁|波特率)", "CAN"),
    (r"看的\s*(?=ID|id|仲裁|波特率|报文|优先级|帧|节点|收发器|滤波器|过滤器)", "CAN的"),
    (r"(?<=用)看(?=的|通信|总线|组网|发|收|吗|呢|[，。？?])", "CAN"),
    (r"(?<=选择用|之间用)[Kk](?=[吗呢对吧，。？?\s]|$)", "CAN"),
    (r"(?<=是用)[Kk](?=[吗呢对吧，。？?\s]|$)", "CAN"),
    (r"KID(?=的|仲裁|总线|报文)", "CAN"),
    (r"(?<![A-Za-z])IDID(?![A-Za-z])", "ID"),
    (r"网络型的托付", "网络型的拓扑"),
    (r"网络托付", "网络拓扑"),
    (r"电源托付", "电源拓扑"),
    (r"电路托付", "电路拓扑"),
    (r"托付结构", "拓扑结构"),
    (r"电器特性", "电气特性"),
    (r"电器参数", "电气参数"),
    (r"电器隔离", "电气隔离"),
    (r"共同链(?=跟|和|与)", "共同点"),
    (r"主网方式", "组网方式"),
    (r"主网结构", "组网结构"),
    (r"多传器", "多传感器"),
    (r"传感器举证", "传感器矩阵"),
    (r"(?<=设计|硬件|这个|驱动|保护|采样|滤波|分压|接口|外围|电源|开关)电论", "电路"),
    (r"电论(?=设计|原理|板)", "电路"),
    (r"又信息(?=越高|越低)", "优先级"),
    (r"开门狗", "看门狗"),
    (r"推晚输出", "推挽输出"),
    (r"开楼输出", "开漏输出"),
    (r"设置到多台|设到多台", "设置到多大"),
    (r"吞吐帮(?=用)", "吞吐量"),
)

SPLIT_WORDS = (
    (r"(?<![A-Za-z])type\s*def[A-Za-z]*", "typedef"),
    (r"(?<![A-Za-z])size\s*of[A-Za-z]*", "sizeof"),
    (r"(?<![A-Za-z])externals?(?![A-Za-z])", "extern"),
    (r"(?<![A-Za-z])volatile?(?![A-Za-z])", "volatile"),
    (r"(?<![A-Za-z])free\s*rtos(?![A-Za-z])", "FreeRTOS"),
    (r"(?<![A-Za-z])can\s*open(?![A-Za-z])", "CANopen"),
    (r"(?<![A-Za-z])mod\s*bus(?![A-Za-z])", "Modbus"),
    (r"(?<![A-Za-z])cube\s*mx(?![A-Za-z])", "CubeMX"),
    (r"(?<![A-Za-z])fat\s*fs(?![A-Za-z])", "FATFS"),
)

_TECH_TAILS = set("器率度波环锁断线板流压阻容感码帧栈区表钟源口模管脚态耦焊")

_lock = threading.Lock()
_index: dict[str, set[str]] = {}
_words: set[str] = set()       # 常用词（保护已知正确词，不被同音词覆盖）
_cut_words: set[str] = set()   # 全量词表（用于跨词边界检测）
_ready = False


def _load_words() -> tuple[set[str], set[str]]:
    try:
        import jieba

        jieba.initialize()
        all_w = {w for w, f in jieba.dt.FREQ.items() if (f or 0) >= 2}
        # 只把词频 >= 8 的常用词视为「确定无疑的日常词」，避免「文波」(freq=2) 挡住「纹波」纠错
        common_w = {w for w, f in jieba.dt.FREQ.items() if (f or 0) >= 8}
        return common_w, all_w
    except Exception:  # noqa: BLE001
        return set(), set()


def build(profile_blob: str) -> None:
    """在后台线程里建索引；build 完成前 correct() 直接原样返回。"""
    global _ready
    try:
        from pypinyin import lazy_pinyin

        terms = list(SEED)
        for cand in _candidate_terms(profile_blob):
            if cand not in terms:
                terms.append(cand)

        index: dict[str, set[str]] = {}
        for t in terms:
            index.setdefault("".join(lazy_pinyin(t)), set()).add(t)

        common_w, all_w = _load_words()
        with _lock:
            _index.clear()
            _index.update(index)
            _words.clear()
            _words.update(common_w)
            _cut_words.clear()
            _cut_words.update(all_w)
            _ready = True
    except Exception:  # noqa: BLE001
        pass


def _candidate_terms(text: str) -> Iterable[str]:
    """从资料里捞中文技术词：3~4 字、带明显技术词尾且在资料中至少出现 3 次。"""
    counts: dict[str, int] = {}
    for n in (3, 4):
        for i in range(len(text) - n + 1):
            w = text[i:i + n]
            if w[-1] in _TECH_TAILS and all("\u4e00" <= ch <= "\u9fff" for ch in w):
                counts[w] = counts.get(w, 0) + 1
    return [w for w, c in counts.items() if c >= 3]


def _cuts_word(text: str, start: int, length: int) -> bool:
    """窗口尾部是否切断了一个「往窗口外延伸」的词。

    例：「几个|任务」里取窗口「个任」，「任务」从第 2 个字开始、延伸到窗口外，属于切断；
    而「定时期」里的「时期」正好在窗口内结束，不算切断。
    """
    end = start + length
    lex = _cut_words or _words
    for j in range(start + 1, end):
        for n in (2, 3, 4):
            w = text[j:j + n]
            if len(w) == n and w in lex and j + n > end:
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


def _fix_oral(text: str) -> tuple[str, list[tuple[str, str]]]:
    fixes: list[tuple[str, str]] = []
    for pat, canon in ORAL_PATTERNS:
        def _sub(m, canon=canon):
            got = m.group(0)
            if got != canon:
                fixes.append((got, canon))
            return canon
        text = re.sub(pat, _sub, text)
    return text, fixes


def _fix_english(text: str) -> tuple[str, list[tuple[str, str]]]:
    """英文术语纠错：先合并被拆开的词，再替换音译，最后对明确拼写偏差做保守纠正。"""
    fixes: list[tuple[str, str]] = []
    has_cjk = bool(re.search(r"[\u4e00-\u9fff]", text))

    for pat, canon in SPLIT_WORDS:
        def _sub(m, canon=canon):
            got = m.group(0)
            if got != canon:
                fixes.append((got, canon))
            return canon
        text = re.sub(pat, _sub, text, flags=re.I)

    for zh, en in PHONETIC.items():
        if zh in text:
            text = text.replace(zh, en)
            fixes.append((zh, en))

    def repl(m):
        w = m.group(0)
        low = w.lower()
        if low in ACRONYM_FIX:
            canon = ACRONYM_FIX[low]
            if w != canon:
                fixes.append((w, canon))
            return canon
        if low in EN_CANON:
            if low == "can" and not has_cjk and w != "CAN":
                return w
            canon = EN_CANON[low]
            if w != canon:
                fixes.append((w, canon))
            return canon
        if low in _EN_STOP or len(w) <= 2:
            return w

        if len(w) == 3:
            if not w.isupper():
                return w
            acronyms = [c for c, v in EN_CANON.items() if len(c) == 3 and v.isupper()]
            best = min(acronyms, key=lambda c: _lev(low, c))
            if _lev(low, best) <= 1:
                fixes.append((w, EN_CANON[best]))
                return EN_CANON[best]
            return w

        if len(w) <= 5:
            cands = [c for c in EN_CANON if abs(len(c) - len(low)) <= 1
                     and (w.isupper() or c[0] == low[0])]
            if not cands:
                return w
            best = min(cands, key=lambda c: _lev(low, c))
            if _lev(low, best) <= 1:
                fixes.append((w, EN_CANON[best]))
                return EN_CANON[best]
            return w

        cands = [c for c in EN_CANON if len(c) >= 5 and abs(len(c) - len(low)) <= 2
                 and c[0] == low[0]]
        if not cands:
            return w
        best = min(cands, key=lambda c: _lev(low, c))
        if _lev(low, best) <= 2:
            fixes.append((w, EN_CANON[best]))
            return EN_CANON[best]
        return w

    return re.sub(r"[A-Za-z][A-Za-z0-9]*", repl, text), fixes


def correct(text: str) -> tuple[str, list[tuple[str, str]]]:
    if not text or not _ready:
        return text, []
    from pypinyin import lazy_pinyin

    text, oral_fixes = _fix_oral(text)
    text, en_fixes = _fix_english(text)
    out: list[str] = []
    fixes: list[tuple[str, str]] = list(oral_fixes) + list(en_fixes)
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
            if known or not cands or w in cands or len(cands) > 1:
                continue
            hit = next(iter(cands))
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
