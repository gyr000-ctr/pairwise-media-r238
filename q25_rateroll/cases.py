
"""速率样本流构造（按种子生成；验收侧另有未公开的畸形构造）。

一个样本是 16 字节：[tick u32 LE][种类 u8][保留 u8][填充 u16 LE][取值 f64 LE]。
窗口宽 1024 个 tick，窗口编号为 tick 右移 10 位；样本按 tick 不降序到达。
"""
import random
import struct

WINDOW = 1024 << 10
PUBLIC = ("uniform", "boundary", "jitter", "burst", "gaps", "markers",
          "padded", "horizon", "numeric", "tiny", "long", "empty")


def sample(tick, val=1.0, kind=0, ring=0, pad=0):
    return struct.pack("<IBBHd", tick, kind, ring, pad, val)


def stream(case="uniform", seed=7):
    """返回 (字节串, 计入统计的样本数)。"""
    rnd = random.Random(seed)
    if case == "empty":
        return b"", 0
    parts = []
    if case == "tiny":
        parts = [sample(0, 1.0), sample(1024, -2.5), sample(1024, 0.5)]
        return b"".join(parts), 3
    if case == "boundary":
        for k in range(400):
            parts.append(sample(k * (1 << 10), float(k % 7) - 3.0))
            if k % 9 == 0:
                parts.append(sample(k * (1 << 10), 0.5))
        return b"".join(parts), 445
    if case == "jitter":
        for k in range(1, 201):
            base = k * (1 << 10)
            parts.append(sample(base - 1, rnd.gauss(0.0, 1.0)))
            parts.append(sample(base, rnd.gauss(0.0, 1.0)))
            parts.append(sample(base + 1, rnd.gauss(0.0, 1.0)))
            parts.append(sample(base + 300, rnd.gauss(0.0, 1.0)))
            parts.append(sample(base + 700, rnd.gauss(0.0, 1.0)))
        return b"".join(parts), 1000
    if case == "burst":
        tick = 0
        for i in range(600):
            if i % 40 == 0:
                tick += 1500
            parts.append(sample(tick, rnd.gauss(0.0, 2.0)))
            tick += 1
        return b"".join(parts), 600
    if case == "gaps":
        tick = 0
        for i in range(120):
            tick += (1 + i % 5) * (1 << 10) + i
            parts.append(sample(tick, rnd.uniform(-1.0, 1.0)))
        return b"".join(parts), 120
    if case == "markers":
        tick = 0
        counted = 0
        for i in range(300):
            tick += 37
            parts.append(sample(tick, rnd.uniform(-1.0, 1.0)))
            counted += 1
            if i % 3 == 0:
                parts.append(sample(tick, 99.0, kind=1))
        return b"".join(parts), counted
    if case == "padded":
        tick = 0
        counted = 0
        for i in range(300):
            tick += 41
            if i % 4 == 0:
                parts.append(sample(tick, 5.0, pad=1))
            else:
                parts.append(sample(tick, rnd.uniform(-1.0, 1.0)))
                counted += 1
        return b"".join(parts), counted
    if case == "horizon":
        tick = 0
        for i in range(200):
            tick += 13
            parts.append(sample(tick, rnd.uniform(-1.0, 1.0)))
        parts.append(sample((1 << 31) + 5, 1e9))
        parts.append(sample((1 << 31) + 9, 1e9, kind=1))
        parts.append(sample(tick + 1, 2.0))
        return b"".join(parts), 200
    if case == "numeric":
        vals = (1e150, -1e150, 5e149, 1e16, 1.0, -1e16, 5e-324, -5e-324)
        tick = 0
        for i, v in enumerate(vals):
            tick += 512
            parts.append(sample(tick, v))
        return b"".join(parts), len(vals)
    if case == "long":
        tick = 0
        for i in range(20000):
            tick += 256
            parts.append(sample(tick, rnd.gauss(0.0, 1.0)))
        return b"".join(parts), 20000
    if case == "uniform":
        tick = 0
        for i in range(4096):
            tick += 500
            parts.append(sample(tick, rnd.gauss(0.0, 1.0)))
        return b"".join(parts), 4096
    raise ValueError(case)


def split(data, mode="whole", seed=7, k=2):
    """把字节串切成片段列表（whole / byte / record / random）。"""
    n = len(data)
    if mode == "whole":
        return [data] if n else [b""]
    if mode == "byte":
        return [data[i:i + 1] for i in range(n)] or [b""]
    if mode == "record":
        return [data[i:i + 16] for i in range(0, n, 16)] or [b""]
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
