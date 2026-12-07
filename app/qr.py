"""Minimal offline QR Code (ISO/IEC 18004, Versions 1-5, ECC-L, Byte mode) SVG generator.

Zero external dependencies — works completely offline without VPN or CDN.
Supports UTF-8 strings up to 106 bytes (more than enough for any LAN URL).
"""
from __future__ import annotations

# (version, size, data_codewords, ec_codewords, alignment_centers)
_VERSIONS = [
    (1, 21, 19, 7, ()),
    (2, 25, 34, 10, (6, 18)),
    (3, 29, 55, 15, (6, 22)),
    (4, 33, 80, 20, (6, 26)),
    (5, 37, 108, 26, (6, 30)),
]

# GF(256) with primitive polynomial 0x11d
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        root = _GF_EXP[i]
        nxt = [0] * (len(poly) + 1)
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, root)
        poly = nxt
    return poly


def _rs_encode(data: list[int], ec_count: int) -> list[int]:
    gen = _rs_generator(ec_count)
    res = list(data) + [0] * ec_count
    for i in range(len(data)):
        factor = res[i]
        if factor != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], factor)
    return res[len(data):]


def _format_bits(mask: int) -> int:
    # ECC-L = 0b01
    data = (0b01 << 3) | (mask & 7)
    rem = data << 10
    for i in range(4, -1, -1):
        if (rem >> (i + 10)) & 1:
            rem ^= 0x537 << i
    return ((data << 10) | rem) ^ 0x5412


def _mask_cond(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _penalty(grid: list[list[int]]) -> int:
    n = len(grid)
    score = 0
    # Rule 1: 5+ consecutive same-color modules in row/col
    for r in range(n):
        run = 1
        for c in range(1, n):
            if grid[r][c] == grid[r][c - 1]:
                run += 1
                if run == 5:
                    score += 3
                elif run > 5:
                    score += 1
            else:
                run = 1
    for c in range(n):
        run = 1
        for r in range(1, n):
            if grid[r][c] == grid[r - 1][c]:
                run += 1
                if run == 5:
                    score += 3
                elif run > 5:
                    score += 1
            else:
                run = 1
    # Rule 2: 2x2 same-color blocks
    for r in range(n - 1):
        for c in range(n - 1):
            v = grid[r][c]
            if v == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                score += 3
    # Rule 3: finder-like pattern
    p1 = [1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0]
    p2 = [0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1]
    for r in range(n):
        row = grid[r]
        for c in range(n - 10):
            seg = row[c : c + 11]
            if seg == p1 or seg == p2:
                score += 40
    for c in range(n):
        for r in range(n - 10):
            seg = [grid[r + k][c] for k in range(11)]
            if seg == p1 or seg == p2:
                score += 40
    # Rule 4: dark ratio
    dark = sum(sum(row) for row in grid)
    pct = (dark * 100) // (n * n)
    score += (abs(pct - 50) // 5) * 10
    return score


def encode_matrix(text: str) -> list[list[int]]:
    raw = text.encode("utf-8")
    chosen = None
    for ver, size, data_cw, ec_cw, align in _VERSIONS:
        # 4-bit mode (0100) + 8-bit length + payload + up to 4-bit terminator
        if len(raw) <= data_cw - 2:
            chosen = (ver, size, data_cw, ec_cw, align)
            break
    if chosen is None:
        raise ValueError(f"QR payload too long ({len(raw)} bytes, max 106)")

    ver, n, data_cw, ec_cw, align = chosen

    # Build bit stream
    bits: list[int] = []

    def push(val: int, width: int) -> None:
        for i in range(width - 1, -1, -1):
            bits.append((val >> i) & 1)

    push(0b0100, 4)  # Byte mode
    push(len(raw), 8)
    for b in raw:
        push(b, 8)
    # Terminator (up to 4 zeros)
    cap_bits = data_cw * 8
    for _ in range(min(4, cap_bits - len(bits))):
        bits.append(0)
    # Pad to byte boundary
    while len(bits) % 8 != 0:
        bits.append(0)
    codewords = [
        int("".join(str(b) for b in bits[i : i + 8]), 2)
        for i in range(0, len(bits), 8)
    ]
    # Pad codewords alternating 0xEC, 0x11
    pad = (0xEC, 0x11)
    pi = 0
    while len(codewords) < data_cw:
        codewords.append(pad[pi & 1])
        pi += 1

    ec = _rs_encode(codewords, ec_cw)
    all_cw = codewords + ec
    stream: list[int] = []
    for cw in all_cw:
        for i in range(7, -1, -1):
            stream.append((cw >> i) & 1)

    # Function pattern matrix: -1 = data area, 0/1 = fixed function module
    base = [[-1] * n for _ in range(n)]

    def set_func(r: int, c: int, val: int) -> None:
        if 0 <= r < n and 0 <= c < n:
            base[r][c] = val

    def draw_finder(top: int, left: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if not (0 <= r < n and 0 <= c < n):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    base[r][c] = 0
                elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                    base[r][c] = 1
                else:
                    base[r][c] = 0

    draw_finder(0, 0)
    draw_finder(0, n - 7)
    draw_finder(n - 7, 0)

    # Alignment patterns
    for ar in align:
        for ac in align:
            if (ar == 6 and ac == 6) or (ar == 6 and ac == n - 7) or (ar == n - 7 and ac == 6):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = 1 if (max(abs(dr), abs(dc)) in (0, 2)) else 0
                    base[ar + dr][ac + dc] = val

    # Timing patterns
    for i in range(8, n - 8):
        val = 1 if (i % 2 == 0) else 0
        if base[6][i] == -1:
            base[6][i] = val
        if base[i][6] == -1:
            base[i][6] = val

    # Dark module & reserve format info areas
    base[n - 8][8] = 1
    for i in range(9):
        if base[8][i] == -1:
            base[8][i] = 0
        if base[i][8] == -1:
            base[i][8] = 0
    for i in range(n - 8, n):
        if base[8][i] == -1:
            base[8][i] = 0
        if base[i][8] == -1:
            base[i][8] = 0

    # Place data bits in zigzag columns right-to-left
    data_grid = [[0] * n for _ in range(n)]
    is_data = [[False] * n for _ in range(n)]
    idx = 0
    col = n - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(n - 1, -1, -1) if upward else range(n)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if base[r][c] == -1:
                    is_data[r][c] = True
                    data_grid[r][c] = stream[idx] if idx < len(stream) else 0
                    idx += 1
        col -= 2
        upward = not upward

    # Evaluate all 8 masks and pick lowest penalty
    best_grid = None
    best_score = 10**9
    for mask in range(8):
        g = [[0] * n for _ in range(n)]
        for r in range(n):
            for c in range(n):
                if is_data[r][c]:
                    g[r][c] = data_grid[r][c] ^ (1 if _mask_cond(mask, r, c) else 0)
                else:
                    g[r][c] = base[r][c]
        fmt = _format_bits(mask)
        # Format bits around top-left finder
        coords1 = [
            (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
            (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
        ]
        # Format bits around top-right & bottom-left finders
        coords2 = [
            (n - 1, 8), (n - 2, 8), (n - 3, 8), (n - 4, 8), (n - 5, 8), (n - 6, 8), (n - 7, 8),
            (8, n - 8), (8, n - 7), (8, n - 6), (8, n - 5), (8, n - 4), (8, n - 3), (8, n - 2), (8, n - 1),
        ]
        for bit_idx in range(15):
            bit = (fmt >> (14 - bit_idx)) & 1
            r1, c1 = coords1[bit_idx]
            r2, c2 = coords2[bit_idx]
            g[r1][c1] = bit
            g[r2][c2] = bit
        sc = _penalty(g)
        if sc < best_score:
            best_score = sc
            best_grid = g

    assert best_grid is not None
    return best_grid


def to_svg(text: str, border: int = 3, fg: str = "#0b0f17", bg: str = "#ffffff") -> str:
    mat = encode_matrix(text)
    n = len(mat)
    vb = n + border * 2
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb} {vb}" shape-rendering="crispEdges">',
        f'<rect width="{vb}" height="{vb}" fill="{bg}"/>',
        f'<path fill="{fg}" d="',
    ]
    d: list[str] = []
    for r, row in enumerate(mat):
        y = r + border
        c = 0
        while c < n:
            if row[c]:
                start = c
                while c < n and row[c]:
                    c += 1
                d.append(f"M{start + border},{y}h{c - start}v1h-{c - start}z")
            else:
                c += 1
    parts.append("".join(d))
    parts.append('"/></svg>')
    return "".join(parts)
