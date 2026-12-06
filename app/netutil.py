"""网络小工具：拿到本机局域网 IP，给手机访问用。"""
from __future__ import annotations

import socket


def lan_ips() -> list[str]:
    ips: list[str] = []
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))          # 不真的发包，只为拿到出口网卡
        ips.append(sock.getsockname()[0])
        sock.close()
    except Exception:  # noqa: BLE001
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips and not ip.startswith("127."):
                ips.append(ip)
    except Exception:  # noqa: BLE001
        pass
    # 默认路由那块网卡最可能是手机所在的 WiFi，排最前；其余按 192.168 优先
    order = {ip: i for i, ip in enumerate(ips)}
    return sorted(order, key=lambda ip: (order[ip], not ip.startswith("192.168."), ip))
