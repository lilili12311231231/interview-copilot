from __future__ import annotations

import argparse
import importlib.util
import sys

from . import __version__
from . import config as config_mod

REQUIRED = [("fastapi", "fastapi"), ("uvicorn", "uvicorn"), ("httpx", "httpx"),
            ("yaml", "PyYAML"), ("numpy", "numpy")]
OPTIONAL = [("soundcard", "soundcard（采音）"), ("faster_whisper", "faster-whisper（本地识别）"),
            ("pypdf", "pypdf（读 PDF 简历）"), ("docx", "python-docx（读 docx 简历）")]


def check_deps() -> list[str]:
    return [pkg for mod, pkg in REQUIRED if importlib.util.find_spec(mod) is None]


def list_devices() -> int:
    try:
        import soundcard as sc
    except Exception as exc:  # noqa: BLE001
        print(f"soundcard 不可用：{exc}")
        print("先执行：python -m pip install soundcard")
        return 1

    print("== 扬声器（回环采集用这里的输出设备）==")
    for spk in sc.all_speakers():
        print(f"  {spk.name}")
    print()
    print("== 麦克风 / 回环设备 ==")
    for mic in sc.all_microphones(include_loopback=True):
        flag = " [loopback]" if getattr(mic, "isloopback", False) else ""
        print(f"  {mic.name}{flag}")
    print()
    print("把上面任意一个名字的一部分填到 config.yaml 的 audio.device 即可。")
    return 0


def beep_test() -> int:
    """播一声，同时录回环：验证采集链路本身有没有问题。"""
    import math
    import os
    import struct
    import tempfile
    import threading
    import time
    import wave

    import numpy as np
    import soundcard as sc

    sr = 44100
    path = os.path.join(tempfile.gettempdir(), "copilot_beep.wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * i / sr)))
                               for i in range(sr)))
    spk = sc.default_speaker()
    mic = sc.get_microphone(id=str(spk.name), include_loopback=True)
    print(f"默认输出：{spk.name}")

    import winsound

    def play() -> None:
        time.sleep(0.4)
        winsound.PlaySound(path, winsound.SND_FILENAME)

    threading.Thread(target=play, daemon=True).start()
    with mic.recorder(samplerate=48000, channels=2) as rec:
        data = rec.record(numframes=48000 * 2)
    mono = data.mean(axis=1) if data.ndim > 1 else data
    peak = float(np.max(np.abs(mono)))
    print(f"回环自检 peak={peak:.3f}")
    print("采集正常" if peak > 0.05 else "采集异常：没听到自己播的声音，检查输出设备/驱动")
    try:
        os.remove(path)
    except OSError:
        pass
    return 0


def probe_audio(seconds: float = 6.0) -> int:
    """每个回环设备各录一段，告诉你现在声音从哪个设备出来。"""
    try:
        import numpy as np
        import soundcard as sc
    except Exception as exc:  # noqa: BLE001
        print(f"soundcard 不可用：{exc}")
        return 1

    print(f"默认扬声器：{sc.default_speaker().name}")
    print(f"正在逐个录 {seconds:.0f} 秒，请让会议里的人说话……")
    print()
    mics = [m for m in sc.all_microphones(include_loopback=True) if getattr(m, "isloopback", False)]
    best = None
    for mic in mics:
        try:
            with mic.recorder(samplerate=48000, channels=2) as rec:
                data = rec.record(numframes=int(48000 * seconds))
            mono = data.mean(axis=1) if data.ndim > 1 else data
            rms = float(np.sqrt(np.mean(mono ** 2)))
            print(f"  {str(mic.name)[:44]:<46} rms={rms:.5f} {'<== 有声音' if rms > 0.002 else ''}")
            if best is None or rms > best[1]:
                best = (mic.name, rms)
        except Exception as exc:  # noqa: BLE001
            print(f"  {str(mic.name)[:44]:<46} 采集失败 {exc}")
    if best and best[1] > 0.002:
        print()
        print(f"声音在：{best[0]}")
        print(f"把它名字的一部分填到 config.yaml 的 audio.device，比如：{str(best[0])[:20]}")
    else:
        print()
        print("所有设备都是静音。检查：会议是否静音、Windows 音量合成器里腾讯会议的音量、系统输出设备。")
    return 0


def build_profile(argv: list[str]) -> int:
    import os

    from . import __version__
from . import config as config_mod
    from .profile import build_markdown, extract_text, fetch_github

    parser = argparse.ArgumentParser(prog="interview-copilot profile",
                                     description="把简历和 GitHub 开源项目生成候选人资料")
    parser.add_argument("--resume", default=None, help="简历文件：pdf / docx / md / txt")
    parser.add_argument("--github", default=None, help="GitHub 用户名")
    parser.add_argument("--token", default=os.environ.get("GITHUB_TOKEN"),
                        help="GitHub token（可选，走环境变量 GITHUB_TOKEN）")
    parser.add_argument("--top", type=int, default=8, help="取最近更新的前 N 个仓库，默认 8")
    parser.add_argument("--out", default=None, help="输出文件，默认项目目录下 profile.md")
    args = parser.parse_args(argv)

    if not args.resume and not args.github:
        parser.error("至少给一个：--resume 或 --github")

    cfg = config_mod.load()
    out = args.out or str(config_mod.BASE_DIR / (cfg.get("profile", {}).get("file") or "profile.md"))

    resume_text = ""
    if args.resume:
        resume_text = extract_text(args.resume)
        print(f"简历：{args.resume} → {len(resume_text)} 字")

    gh = None
    if args.github:
        print(f"GitHub：拉取 {args.github} 的仓库…")
        gh = fetch_github(args.github, args.token, top=args.top)
        print(f"  → {len(gh['cards'])} 个项目")

    md = build_markdown(resume_text, gh, cfg.get("profile", {}).get("style", ""))
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(md)
    print(f"已写入：{out}")
    print("重启服务（python -m app）后生效；也可以直接编辑这个文件。")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["profile"]:
        return build_profile(argv[1:])

    parser = argparse.ArgumentParser(prog="interview-copilot",
                                     description="副屏面试助手：听面试官提问，在第二块屏给出答案")
    parser.add_argument("--config", default=None, help="配置文件路径，默认 config.yaml")
    parser.add_argument("--port", type=int, default=None, help="端口，默认 8777")
    parser.add_argument("--demo", action="store_true", help="演示模式：不接音频和模型")
    parser.add_argument("--devices", action="store_true", help="列出音频设备后退出")
    parser.add_argument("--probe", action="store_true", help="录 6 秒，找出声音从哪个设备出来")
    parser.add_argument("--beep", action="store_true", help="播一声验证采集链路")
    args = parser.parse_args(argv)

    missing = check_deps()
    if missing:
        print("缺少依赖：" + "、".join(missing))
        print(f"先执行：{sys.executable} -m pip install -r requirements.txt")
        return 1
    absent = [label for mod, label in OPTIONAL if importlib.util.find_spec(mod) is None]
    if absent:
        print("可选的没装（不影响启动）：" + "、".join(absent))

    if args.devices:
        return list_devices()
    if args.probe:
        return probe_audio()
    if args.beep:
        return beep_test()

    cfg = config_mod.load(args.config)
    port = args.port or int(cfg["ui"].get("port", 8777))

    from .server import create_app

    app = create_app(cfg, demo=args.demo)

    print("")
    print(f"  副屏面试助手 v{__version__} 已启动")
    print(f"  主屏：http://127.0.0.1:{port}")
    print("  把浏览器窗口拖到第二块屏，按 F11 全屏即可")
    if not args.demo and not cfg["llm"].get("api_key"):
        print("  ! 还没配置 llm.api_key，答案无法生成（可用 --demo 先看界面）")
    print("")
    print("  Ctrl+C 退出")
    print("")

    import socket

    probe = socket.socket()
    probe.settimeout(0.3)
    busy = probe.connect_ex(("127.0.0.1", port)) == 0
    probe.close()
    if busy:
        print(f"端口 {port} 已经被占用——上一份可能还在跑。")
        print(f"  换个端口：python -m app --port {port + 1}")
        print(f"  或先关掉它：Get-NetTCPConnection -LocalPort {port} | ForEach-Object {{ Stop-Process -Id $_.OwningProcess }}")
        return 1

    import uvicorn

    host = str(cfg["ui"].get("host", "0.0.0.0") or "0.0.0.0")
    if host in ("0.0.0.0", "::"):
        from .netutil import lan_ips
        for ip in lan_ips():
            print(f"  手机/平板：http://{ip}:{port}   （手机和电脑连同一个 WiFi）")
        print("")
    uvicorn.run(app, host=host, port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
