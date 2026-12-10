
"""标签流构造（按种子生成；验收侧另有未公开的畸形构造）。

一帧是 [宽度字节 w][w-1 个零填充][w 字节长度][载荷]；宽度字节取 1/2/4，
表示长度字段的字节宽度。载荷是 [键 u32 LE][取值 f64 LE][标签字节]，
长度等于 12 + 标签字节数，取值 12..2048。
"""
import random
import struct

PUBLIC = ("w1", "w2", "w4", "mixed", "sparse", "long", "numeric",
          "tiny", "resv", "bulk", "huge", "empty")


def frame(w, key, val, tag):
    body = struct.pack("<I", key) + struct.pack("<d", val) + bytes(tag)
    assert 12 <= len(body) < (1 << (8 * w))
    return bytes([w]) + b"\x00" * (w - 1) + len(body).to_bytes(w, "little") + body


def stream(case="mixed", seed=7):
    """返回 (字节串, 帧数)。"""
    rnd = random.Random(seed)
    if case == "empty":
        return b"", 0
    parts = []
    if case in ("w1", "w2", "w4"):
        w = int(case[1])
        for i in range(30):
            tag = bytes([0x21 + (i * 11 + j) % 0x5E for j in range(1 + i % 23)])
            parts.append(frame(w, (i * 37) & 0xFFFFF, rnd.gauss(0.0, 1.0), tag))
    elif case == "mixed":
        for i in range(36):
            w = (1, 2, 4, 2)[i % 4]
            tag = bytes([0x21 + (i * 7 + j) % 0x5E for j in range(1 + i % 40)])
            parts.append(frame(w, i * 3, rnd.gauss(0.0, 1.0), tag))
    elif case == "sparse":
        for i in range(10):
            w = (1, 4, 2)[i % 3]
            size = 40 + i * 41
            if w == 1:
                size = min(size, 200)
            tag = bytes([0x21 + (i * 13 + j) % 0x5E for j in range(size)])
            parts.append(frame(w, i, rnd.uniform(-1.0, 1.0), tag))
    elif case == "long":
        for i in range(8):
            w = (4, 2, 4)[i % 3]
            tag = bytes([0x30 + (i + j) % 0x40 for j in range(2036)])
            parts.append(frame(w, i, rnd.uniform(-3.0, 3.0), tag))
    elif case == "numeric":
        vals = (1e150, -1e150, 5e149, 1e16, 1.0, -1e16, 5e-324, -5e-324, 1e-300)
        for i, v in enumerate(vals):
            w = (1, 2, 4)[i % 3]
            tag = bytes([0x41 + i]) * (1 + i)
            parts.append(frame(w, i, v, tag))
    elif case == "tiny":
        for i in range(3):
            parts.append(frame((1, 2, 4)[i], i + 1, 1.5 - i,
                               bytes([0x61 + i]) * (1 + 2 * i)))
    elif case == "resv":
        parts.append(frame(1, 5, 1.0, b"ok"))
        parts.append(frame(1, 1048576, 2.0, b"hi"))
        parts.append(frame(2, 7, 3.0, b"a\x00b"))
        parts.append(frame(4, 4000000, 4.0, b"zz"))
        parts.append(frame(1, 9, 5.0, b"tail"))
    elif case == "bulk":
        for i in range(1024):
            tag = bytes([0x41 + (i + j) % 0x3E for j in range(1000)])
            parts.append(frame(2, i, 0.25, tag))
    elif case == "huge":
        for i in range(4096):
            tag = bytes([0x41 + (i + j) % 0x3E for j in range(1010)])
            parts.append(frame(4, i, 0.25, tag))
    else:
        raise ValueError(case)
    return b"".join(parts), len(parts)


def split(data, mode="whole", seed=7, k=2):
    """把字节串切成片段列表（whole / byte / pairs / random）。"""
    n = len(data)
    if mode == "whole":
        return [data] if n else [b""]
    if mode == "byte":
        return [data[i:i + 1] for i in range(n)] or [b""]
    if mode == "pairs":
        return [data[i:i + 2] for i in range(0, n, 2)] or [b""]
    if mode == "random":
        rnd = random.Random(seed)
        cuts = sorted(rnd.sample(range(1, n), min(k, max(n - 1, 0)))) if n > 1 else []
        out = []
        prev = 0
        for c in cuts:
            out.append(data[prev:c])
            prev = c
        out.append(data[prev:])
        return out
    raise ValueError(mode)
