"""网络小工具：枚举本机局域网 IP（支持开 VPN 时仍优先识别真实 WiFi / 热点 IP）。"""
from __future__ import annotations

import re
import socket
import subprocess
import sys

_VIRTUAL_KEYWORDS = (
    "vmware", "vmnet", "virtualbox", "vbox", "hyper-v", "vethernet", "wsl",
    "loopback", "tunnel", "tun", "tap", "wintun", "wireguard", "tailscale",
    "zerotier", "clash", "mihomo", "sing-box", "v2ray", "vpn", "proton",
    "us-free", "jp-free", "nl-free", "nord", "surfshark", "express",
)
_WIFI_KEYWORDS = ("wlan", "wi-fi", "wifi", "无线", "wireless")
_ETH_KEYWORDS = ("以太网", "ethernet", "本地连接")


def _classify(name: str, ip: str) -> tuple[int, str]:
    """返回 (优先级越小越靠前, 人类可读标签)。"""
    low = (name or "").lower()
    if ip.startswith("192.168.137."):
        return (1, "Windows 移动热点")
    if ip.startswith("192.168.43."):
        return (0, "安卓手机热点")
    if ip.startswith("172.20.10."):
        return (0, "iPhone 热点")
    if any(k in low for k in _VIRTUAL_KEYWORDS) or ip.startswith(("192.168.64.", "192.168.174.", "198.18.")):
        return (9, f"虚拟/VPN（{name}）" if name else "虚拟/VPN 网卡")
    if any(k in low for k in _WIFI_KEYWORDS):
        return (0, f"WiFi（{name}）" if name else "WiFi 局域网")
    if any(k in low for k in _ETH_KEYWORDS):
        return (2, f"有线/热点（{name}）" if name else "有线局域网")
    if ip.startswith("192.168."):
        return (3, "局域网")
    return (5, name or "局域网")


def _windows_ipconfig_adapters() -> list[tuple[str, str]]:
    """通过 Windows ipconfig 快速枚举 (网卡名, IPv4)，避免 VPN 劫持默认路由。"""
    if sys.platform != "win32":
        return []
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        out = subprocess.check_output(
            ["ipconfig"], stderr=subprocess.DEVNULL, timeout=3, creationflags=flags
        )
        text = out.decode("gbk", errors="replace")
    except Exception:  # noqa: BLE001
        return []

    found: list[tuple[str, str]] = []
    cur = ""
    for line in text.splitlines():
        if line and not line[0].isspace() and (line.rstrip().endswith(":") or line.rstrip().endswith("：")):
            # 例如："无线局域网适配器 WLAN:" / "以太网适配器 以太网 2:" / "未知适配器 US-FREE-8-v6:"
            header = line.rstrip().rstrip(":：").strip()
            for prefix in ("无线局域网适配器 ", "以太网适配器 ", "未知适配器 ", "Wireless LAN adapter ", "Ethernet adapter ", "Unknown adapter "):
                if header.startswith(prefix):
                    header = header[len(prefix):].strip()
                    break
            cur = header
            continue
        if "IPv4" in line or "IP Address" in line:
            m = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})", line)
            if m:
                ip = m.group(1)
                if not ip.startswith(("127.", "169.254.", "0.")):
                    found.append((cur, ip))
    return found


def lan_entries() -> list[dict[str, str]]:
    """返回按手机可达概率排序的 [{ip, hint, virtual}] 列表。"""
    by_ip: dict[str, str] = {}
    for name, ip in _windows_ipconfig_adapters():
        by_ip.setdefault(ip, name)

    if not by_ip:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
            sock.close()
            if not ip.startswith(("127.", "169.254.")):
                by_ip.setdefault(ip, "")
        except Exception:  # noqa: BLE001
            pass
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = info[4][0]
                if not ip.startswith(("127.", "169.254.")):
                    by_ip.setdefault(ip, "")
        except Exception:  # noqa: BLE001
            pass

    items = []
    for ip, name in by_ip.items():
        prio, hint = _classify(name, ip)
        items.append((prio, ip, hint, prio >= 9))
    items.sort(key=lambda x: (x[0], not x[1].startswith("192.168."), x[1]))

    # 如果存在真实局域网/WiFi/热点地址，把虚拟/VPN 网卡过滤掉，避免手机误连 VPN 虚拟 IP
    real = [x for x in items if not x[3]]
    chosen = real if real else items
    return [{"ip": ip, "hint": hint} for _, ip, hint, _ in chosen]


def lan_ips() -> list[str]:
    return [item["ip"] for item in lan_entries()]
