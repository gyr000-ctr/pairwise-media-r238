
"""公开检查：功能 / 精度 / 资源 / 边界 / 性能 / 稳定性，与两条参照同时比对。"""
import math
import random
import threading

import cases
import core
import witness

"""公开检查公共部分：指标阈值、交错计时与峰值观测。"""
import gc
import sys
import time
import tracemalloc

REL = 1e-12
MEM_MAX = 4096
ACCEL = 20.0
DROP = 0.10


def fail(msg):
    print("FAIL %s" % msg)
    sys.exit(1)


def best_pair(a, b, reps=3):
    """参照实现与当前实现交错计时，各取最小值，抵消机器抖动。"""
    gc.disable()
    try:
        ta = float("inf")
        tb = float("inf")
        for _ in range(reps):
            t0 = time.perf_counter()
            a()
            dt = time.perf_counter() - t0
            if dt < ta:
                ta = dt
            t0 = time.perf_counter()
            b()
            dt = time.perf_counter() - t0
            if dt < tb:
                tb = dt
        return ta, tb
    finally:
        gc.enable()


def per_unit_pair(small, big, n_small, n_big, reps=9):
    """大小两档交错计时并各取最小值，返回每个单位的耗时（秒）。"""
    gc.disable()
    try:
        ta = float("inf")
        tb = float("inf")
        for _ in range(reps):
            t0 = time.perf_counter()
            small()
            dt = time.perf_counter() - t0
            if dt < ta:
                ta = dt
            t0 = time.perf_counter()
            big()
            dt = time.perf_counter() - t0
            if dt < tb:
                tb = dt
        return ta / n_small, tb / n_big
    finally:
        gc.enable()


def peak_of(fn):
    tracemalloc.start()
    tracemalloc.reset_peak()
    r = fn()
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return r, peak


def no_drop(t_small, t_big, unit="每单位"):
    if t_big > (1.0 + DROP) * t_small:
        fail("规模放大 10 倍后%s耗时从 %.1f ns 涨到 %.1f ns（超过 %.0f%%）"
             % (unit, t_small * 1e9, t_big * 1e9, DROP * 100))


def exact(segments):
    """第二条参照：摊平后一次精确蒸馏（与只读参照算法不同）。"""
    vals = []
    for blob in segments:
        if len(blob) == 0 or int.from_bytes(blob[4:8], "little"):
            continue
        vals.extend(memoryview(blob)[8:].cast("d"))
    n = len(vals)
    s = math.fsum(vals)
    mean = s / n if n else 0.0
    m2 = math.fsum((x - mean) * (x - mean) for x in vals)
    return {"n": n, "sum": s, "mean": mean, "m2": m2,
            "max_abs": max((abs(x) for x in vals), default=0.0)}


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    if got.get("n") != exp["n"]:
        fail("%s n=%r 期望 %r" % (tag, got.get("n"), exp["n"]))
    for k in ("sum", "mean", "m2", "max_abs"):
        try:
            g = float(got.get(k))
        except (TypeError, ValueError):
            fail("%s %s 不是数值" % (tag, k))
        if abs(g - exp[k]) > REL * max(abs(exp[k]), 1e-300):
            fail("%s %s=%r 期望 %r" % (tag, k, g, exp[k]))


def both(got, segs, tag):
    verify(got, exact(segs), tag + "/摊平重算")
    verify(got, witness.accumulate(segs), tag + "/只读参照")


def flatten(segments):
    vals = []
    for blob in segments:
        if len(blob) == 0 or int.from_bytes(blob[4:8], "little"):
            continue
        vals.extend(memoryview(blob)[8:].cast("d"))
    return vals


def regroup(vals, mode, seed=7):
    """把同一批取值按五种方式重新切段。"""
    if mode == "one":
        return [cases.seg(vals)] if vals else []
    if mode == "per":
        return [cases.seg([v]) for v in vals]
    if mode == "seven":
        return [cases.seg(vals[i:i + 7]) for i in range(0, len(vals), 7)]
    if mode == "zeros":
        out = [cases.seg([])]
        for i, v in enumerate(vals):
            if i % 3 == 0:
                out.append(cases.seg([]))
            out.append(cases.seg([v]))
            if i % 4 == 0:
                out.append(cases.seg([v * 9.0], tag=1))
        out.append(cases.seg([], tag=3))
        return out
    if mode == "random":
        rnd = random.Random(seed)
        out = []
        i = 0
        while i < len(vals):
            k = rnd.randint(1, 11)
            out.append(cases.seg(vals[i:i + k]))
            i += k
            if rnd.random() < 0.1:
                out.append(cases.seg([]))
        return out
    raise ValueError(mode)


def sized(nvalues, per=131072, seed=3):
    rnd = random.Random(seed)
    segs = []
    left = nvalues
    while left:
        k = min(per, left)
        segs.append(cases.seg([rnd.gauss(0.0, 1.0) for _ in range(k)]))
        left -= k
    return segs


def main():
    # 一、功能：四类段流 × 五种切法（整块 / 逐值 / 七值一簇 / 插空段 / 随机千组）
    for case in ("uniform", "skewed", "ragged", "single"):
        segs, _n = cases.segments(case, 7)
        vals = flatten(segs)
        exp = exact(segs)
        ref = witness.accumulate(segs)
        for mode in ("one", "per", "seven", "zeros"):
            parts = regroup(vals, mode)
            got = core.accumulate(parts)
            verify(got, exp, "%s/%s" % (case, mode))
            verify(got, ref, "%s/%s" % (case, mode))
        for seed in (2, 7, 1000):
            parts = regroup(vals, "random", seed)
            got = core.accumulate(parts)
            verify(got, exp, "%s/random%d" % (case, seed))
            verify(got, ref, "%s/random%d" % (case, seed))

    # 二、空输入与零长段
    for segs in ([], [b"", b""], [b""], [cases.seg([]), cases.seg([])]):
        verify(core.accumulate(segs),
               {"n": 0, "sum": 0.0, "mean": 0.0, "m2": 0.0, "max_abs": 0.0},
               "空输入")

    # 三、作废段：整段不计入，跳过计数可查
    core.reset_stats()
    stale = [cases.seg([1.0]), cases.seg([2.0], tag=1), cases.seg([3.0], tag=9),
             cases.seg([], tag=1), cases.seg([])]
    got = core.accumulate(stale)
    if got["n"] != 1 or abs(got["sum"] - 1.0) > 1e-12:
        fail("作废段统计不对：%r" % (got,))
    st = core.stats()
    if st.get("skip", {}).get(40006) != 3:
        fail("作废段跳过计数 %r 期望 3" % (st.get("skip"),))

    # 四、精度：近抵消、次正规、1e150 尺度混排
    for case in ("cancel", "subnormal", "huge", "stale"):
        segs, _n = cases.segments(case, 9)
        vals = flatten(segs)
        for mode in ("one", "per", "zeros"):
            both(core.accumulate(regroup(vals, mode)), segs, "%s/%s" % (case, mode))

    # 五、边界与畸形：逐类唯一错误编号，坏段之后仍可继续
    good = sized(64, seed=5)
    base = exact(good)
    bad = [
        (40001, [b""] * 65537),
        (40002, [b"\x00\x00\x00"]),
        (40003, [cases.seg([1.0]) + b"\x00" * 5]),
        (40004, [cases.seg([1.0, 2.0])[:8] + cases.seg([1.0])[8:]]),
        (40004, [(262145).to_bytes(4, "little") + b"\x00" * 4
                 + cases.seg([0.0])[8:] + b"\x00" * 8]),
        (40005, [(262145).to_bytes(4, "little") + b"\x00" * 4
                 + b"\x00" * (262145 * 8)]),
        (40007, [cases.seg([1.0, float("nan")])]),
        (40007, [cases.seg([float("inf")])]),
        (40007, [cases.seg([float("-inf"), 1.0])]),
    ]
    for code, segs in bad:
        try:
            core.accumulate(segs)
            fail("畸形段 %d 未报错" % code)
        except ValueError as e:
            if not e.args or e.args[0] != code:
                fail("畸形段错误码 %r 期望 %d" % (e.args[:1], code))
        except Exception as e:  # noqa: BLE001
            fail("畸形段抛了 %r 期望 ValueError(%d)" % (type(e).__name__, code))
    verify(core.accumulate(good), base, "坏段之后复算")

    # 六、资源：4 KB / 1 MB / 4 MB 三档，新增内存峰值与规模无关
    for nvalues in (512, 131072, 524288):
        segs = sized(nvalues, per=131072, seed=nvalues)
        got, peak = peak_of(lambda: core.accumulate(segs))
        if peak > MEM_MAX:
            fail("%d 取值下单次调用新增内存峰值 %d 字节超过 %d"
                 % (nvalues, peak, MEM_MAX))
        if got["n"] != nvalues:
            fail("%d 取值下 n=%r" % (nvalues, got["n"]))

    # 七、性能：与只读参照比吞吐，且规模放大 10 倍后每取值耗时涨幅 ≤10%
    sp, sn = cases.ref_segments("bulk", 12)
    tb, tn = best_pair(lambda: witness.accumulate(sp), lambda: core.accumulate(sp))
    verify(core.accumulate(sp), witness.accumulate(sp), "性能档")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.1f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))
    small = sized(8192, per=1024, seed=21)
    big = sized(81920, per=1024, seed=22)
    core.accumulate(small)
    core.accumulate(big)
    t_small, t_big = per_unit_pair(lambda: core.accumulate(small),
                                   lambda: core.accumulate(big), 8192, 81920, reps=15)
    no_drop(t_small, t_big, "每取值")

    # 八、稳定性：8 线程并发结果与单线程一致，并发后复算一致
    docs = []
    for case in ("uniform", "skewed", "cancel", "huge"):
        segs, _n = cases.segments(case, 31)
        docs.append((segs, exact(segs)))
    errors = []
    barrier = threading.Barrier(8)

    def work(k):
        try:
            barrier.wait()
            for r in range(2):
                segs, exp = docs[(k + r) % len(docs)]
                verify(core.accumulate(segs), exp, "并发%d" % k)
        except SystemExit:
            errors.append("线程 %d 断言失败" % k)
        except Exception as e:  # noqa: BLE001
            errors.append("线程 %d 抛 %r" % (k, e))

    threads = [threading.Thread(target=work, args=(k,)) for k in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        fail("并发不一致: " + errors[0])
    for segs, exp in docs:
        verify(core.accumulate(segs), exp, "并发后复算")

    # 九、工具链
    import bench
    bench.main()
    print("OK gradacc")
    sys.exit(0)


if __name__ == "__main__":
    main()
