
"""段流构造（按种子生成；验收侧另有未公开的病态构造）。

一个段是 [个数 u32 LE][校验字 u32 LE][个数 个 8 字节本机小端双精度取值]；
校验字非零表示该段已作废，整段不参与统计。零字节段允许并直接忽略。
"""
import array
import os
import random

PUBLIC = ("uniform", "skewed", "many", "single", "ragged", "cancel",
          "subnormal", "huge", "stale", "bulk", "empty")

if os.sys.byteorder != "little":
    raise RuntimeError("本机不是小端")


def seg(vals, tag=0):
    body = array.array("d", vals).tobytes()
    return (len(vals).to_bytes(4, "little") + int(tag).to_bytes(4, "little")
            + body)


def segments(case="uniform", seed=7):
    """返回 (段列表, 参与统计的取值个数)。"""
    rnd = random.Random(seed)
    if case == "empty":
        return [], 0
    if case == "cancel":
        return [seg([1e16, 1.0, -1e16]),
                seg([3.0, 1e16, -1e16, 1e-16]),
                seg([1e16, -1e16, 2.0])], 10
    if case == "subnormal":
        return [seg([5e-324, -5e-324, 1e-322]), seg([-3e-323, 5e-324])], 5
    if case == "huge":
        return [seg([1e150, -1e150, 5e149]),
                seg([-5e149, 1e150, -1e150]),
                seg([3e149, -1e149])], 8
    if case == "stale":
        return [seg([1.5, -2.5]), seg([1e9, 1e9], tag=1), seg([], tag=1),
                seg([0.5]), seg([3.0, -1.0], tag=7)], 4
    if case == "single":
        sizes = [4096]
    elif case == "uniform":
        sizes = [512] * 8
    elif case == "skewed":
        sizes = [1024] * 16
    elif case == "many":
        sizes = [64] * 1024
    elif case == "ragged":
        sizes = [0, 1, 7, 64, 0, 513, 2, 0]
    elif case == "bulk":
        sizes = [8192] * 8
    else:
        raise ValueError(case)
    segs = []
    for size in sizes:
        if case == "uniform":
            vals = [rnd.gauss(0.0, 1.0) for _ in range(size)]
        elif case == "ragged":
            vals = [rnd.uniform(-3.0, 3.0) for _ in range(size)]
        else:
            vals = [rnd.gauss(0.0, 1.0) * 10.0 ** rnd.choice((0, 50, 100, 150, -50))
                    for _ in range(size)]
        if size and rnd.random() < 0.15:
            segs.append(seg([0.0]))
        segs.append(seg(vals))
        if size and rnd.random() < 0.1:
            segs.append(seg(vals[:1], tag=1))
    return segs, sum(sizes)


def ref_segments(case="bulk", seed=12):
    """同一份段（只给 bench 与规模档使用）。"""
    return segments(case, seed)
