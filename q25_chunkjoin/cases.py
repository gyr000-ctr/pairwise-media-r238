
"""分块连接语料（按种子生成；验收侧另有未公开的畸形构造）。

一条记录是 12 字节：[键 u16 LE][标志 u16 LE][取值 f64 LE]。键 0..51 为有效键段，
52..63 为保留键段；标志 0 为正常记录，1 为墓碑记录。两侧各自按块到达，
块内与块间都可能出现重复键。
"""
import random
import struct

VALID = 52
KEYS = 64
PUBLIC = ("uniform", "skew", "dup", "disjoint", "oneside", "single", "tomb",
          "resv", "numeric", "tail", "bulk", "empty")


def rec(key, val, flags=0):
    return struct.pack("<HHd", key, flags, val)


def blocks(records, seed=7, low=1, high=9):
    """把记录序列切成大小不一的块（块内不保证记录对齐语义，仅按字节拼）。"""
    rnd = random.Random(seed)
    raw = b"".join(records)
    out = []
    i = 0
    while i < len(raw):
        k = rnd.randint(low, high) * 12
        out.append(raw[i:i + k])
        i += k
    return out or [b""]


def pair(case="uniform", seed=7):
    """返回 (左侧块列表, 右侧块列表, 期望的计入记录总数)。"""
    rnd = random.Random(seed)
    if case == "empty":
        return [b""], [b""], 0
    if case == "single":
        return blocks([rec(7, 2.0)]), blocks([rec(7, 3.0)]), 2
    if case == "numeric":
        left = [rec(0, 1e150), rec(1, -1e150), rec(2, 1e16), rec(3, 5e-324)]
        right = [rec(0, 1e150), rec(1, -1e150), rec(2, -1e16), rec(3, 1e300)]
        return blocks(left, seed), blocks(right, seed + 1), 8
    if case == "disjoint":
        left = [rec(i % 20, float(i)) for i in range(200)]
        right = [rec(20 + i % 20, float(i)) for i in range(200)]
        return blocks(left, seed), blocks(right, seed + 1), 400
    if case == "oneside":
        left = [rec(i % VALID, rnd.gauss(0.0, 1.0)) for i in range(300)]
        return blocks(left, seed), [b""], 300
    if case == "tomb":
        left = [rec(i % VALID, float(i % 5)) for i in range(120)]
        left[7] = rec(3, 999.0, flags=1)
        right = [rec(i % VALID, 2.0) for i in range(80)]
        return blocks(left, seed), blocks(right, seed + 1), 200
    if case == "resv":
        left = [rec(i % VALID, 1.5) for i in range(40)]
        left.append(rec(60, 1e9))
        left.append(rec(52, 1e9, flags=1))
        right = [rec(i % VALID, 2.5) for i in range(40)]
        return blocks(left, seed), blocks(right, seed + 1), 80
    if case == "tail":
        left = [rec(i % VALID, 1.25) for i in range(30)] 
        right = [rec(i % VALID, 0.75) for i in range(30)]
        lb = blocks(left, seed)
        rb = blocks(right, seed + 1)
        lb[-1] = lb[-1] + b"\x01\x02\x03"
        rb[-1] = rb[-1] + b"\x04\x05"
        return lb, rb, 60
    if case == "skew":
        left = [rec(0, rnd.gauss(0.0, 1.0)) for _ in range(600)]
        left += [rec(i % VALID, rnd.gauss(0.0, 1.0)) for i in range(200)]
        right = [rec(0, rnd.gauss(0.0, 1.0)) for _ in range(500)]
        right += [rec(i % VALID, rnd.gauss(0.0, 1.0)) for i in range(100)]
        return blocks(left, seed, 3, 21), blocks(right, seed + 1, 3, 21), 1400
    if case == "dup":
        left = [rec(5, float(i)) for i in range(40)]
        right = [rec(5, float(i) * 0.5) for i in range(30)]
        return blocks(left, seed, 2, 4), blocks(right, seed + 1, 2, 4), 70
    if case == "uniform":
        left = [rec(i % VALID, rnd.gauss(0.0, 1.0)) for i in range(400)]
        right = [rec(i % VALID, rnd.gauss(0.0, 1.0)) for i in range(400)]
        return blocks(left, seed), blocks(right, seed + 1), 800
    if case == "bulk":
        left = [rec(i % VALID, rnd.gauss(0.0, 1.0)) for i in range(8192)]
        right = [rec((i * 7) % VALID, rnd.gauss(0.0, 1.0)) for i in range(8192)]
        return blocks(left, seed, 7, 40), blocks(right, seed + 1, 7, 40), 16384
    raise ValueError(case)
