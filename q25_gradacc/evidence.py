"""约束证据采集：逐条打印 CONSTRAINT_MAP 所需的原始数值（不改动 check.py）。

用法：cd q25_gradacc && python evidence.py
"""
import math
import random
import sys
import threading
import time
import tracemalloc

import cases
import core
import witness


def exact(segments):
    """摊平后一次精确蒸馏（check.py 中的第二条只读参照）。"""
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


def flatten(segments):
    vals = []
    for blob in segments:
        if len(blob) == 0 or int.from_bytes(blob[4:8], "little"):
            continue
        vals.extend(memoryview(blob)[8:].cast("d"))
    return vals


def regroup(vals, mode, seed=7):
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


def rel(a, b):
    return abs(a - b) / max(abs(b), 1e-300)


def worst_rel(got, exp):
    return max(rel(float(got[k]), exp[k]) for k in ("sum", "mean", "m2", "max_abs"))


def sized(nvalues, per=131072, seed=3):
    rnd = random.Random(seed)
    segs = []
    left = nvalues
    while left:
        k = min(per, left)
        segs.append(cases.seg([rnd.gauss(0.0, 1.0) for _ in range(k)]))
        left -= k
    return segs


def c1():
    print("[C1] 五种切法彼此一致 + 与两条参照一致（8 类功能矩阵）")
    keys = ("n", "sum", "mean", "m2", "max_abs")
    for case in ("uniform", "skewed", "ragged", "single", "many", "cancel",
                 "subnormal", "huge"):
        segs, _n = cases.segments(case, 7)
        vals = flatten(segs)
        exp = exact(segs)
        ref = witness.accumulate(segs)
        outs = {}
        modes = ("one", "seven", "zeros")
        if len(vals) <= 65536:  # 逐值切法要求段数 ≤65536
            modes = ("one", "per", "seven", "zeros")
        for mode in modes:
            if mode == "zeros" and len(vals) > 30000:
                continue  # 插空段会膨胀段数，超出上限时跳过该切法
            outs[mode] = core.accumulate(regroup(vals, mode))
        for seed in (2, 7, 1000):
            if len(vals) > 65536:
                continue  # 随机千组切法同样受段数上限约束
            outs["random%d" % seed] = core.accumulate(regroup(vals, "random", seed))
        cross = 0.0
        for name, got in outs.items():
            for other in outs.values():
                cross = max(cross, worst_rel(got, other))
        print("  case=%-9s n=%-6d 五切法互差=%.2e  vs摊平参照=%.2e  vs只读参照=%.2e"
              % (case, exp["n"], cross, worst_rel(next(iter(outs.values())), exp),
                 worst_rel(next(iter(outs.values())), ref)))


def c2():
    print("[C2] 与只读参照（Fraction 精确有理）逐项相对误差（含 1e150/近抵消/次正规）")
    for case in ("cancel", "subnormal", "huge", "stale", "skewed"):
        segs, _n = cases.segments(case, 9)
        vals = flatten(segs)
        exp = exact(segs)
        ref = witness.accumulate(segs)
        for mode in ("one", "per", "seven", "zeros"):
            got = core.accumulate(regroup(vals, mode))
            print("  case=%-9s mode=%-5s vs精确参照=%.2e vs摊平=%.2e"
                  % (case, mode, worst_rel(got, ref), worst_rel(got, exp)))


def c3():
    print("[C3] 空输入与零长段")
    for segs in ([], [b"", b""], [b""], [cases.seg([]), cases.seg([])]):
        got = core.accumulate(segs)
        print("  %r -> %r" % (segs, got))


def c4():
    print("[C4] 新增内存峰值（tracemalloc，单次调用）")
    for nvalues in (512, 131072, 524288):
        segs = sized(nvalues, per=131072, seed=nvalues)
        tracemalloc.start()
        tracemalloc.reset_peak()
        got = core.accumulate(segs)
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        print("  values=%-7d n=%-7d peak=%d bytes" % (nvalues, got["n"], peak))


def best(fn, reps):
    best_t = float("inf")
    for _ in range(reps):
        t0 = time.perf_counter()
        fn()
        dt = time.perf_counter() - t0
        if dt < best_t:
            best_t = dt
    return best_t


def c5():
    print("[C5] 吞吐倍数与规模放大后的每取值耗时")
    sp, sn = cases.ref_segments("bulk", 12)
    tb = best(lambda: witness.accumulate(sp), 3)
    tn = best(lambda: core.accumulate(sp), 7)
    print("  bulk values=%d 只读参照=%.2f ms 当前=%.3f ms 吞吐倍数=%.1fx"
          % (sn, tb * 1e3, tn * 1e3, tb / tn))
    small = sized(8192, per=1024, seed=21)
    big = sized(81920, per=1024, seed=22)
    core.accumulate(small)
    core.accumulate(big)
    ps = best(lambda: core.accumulate(small), 15) / 8192
    pb = best(lambda: core.accumulate(big), 15) / 81920
    print("  每取值 small=%.1f ns big=%.1f ns 涨幅=%.1f%%"
          % (ps * 1e9, pb * 1e9, (pb / ps - 1.0) * 100.0))


def c6():
    print("[C6] 8 线程并发")
    docs = []
    for case in ("uniform", "skewed", "cancel", "huge"):
        segs, _n = cases.segments(case, 31)
        docs.append((segs, exact(segs)))
    single = [core.accumulate(segs) for segs, _ in docs]
    barrier = threading.Barrier(8)
    errors = []

    def work(k):
        try:
            barrier.wait()
            for r in range(2):
                segs, _exp = docs[(k + r) % len(docs)]
                core.accumulate(segs)
        except Exception as e:  # noqa: BLE001
            errors.append(repr(e))

    threads = [threading.Thread(target=work, args=(k,)) for k in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    after = [core.accumulate(segs) for segs, _ in docs]
    same = all(after[i] == single[i] for i in range(len(docs)))
    print("  threads=8 errors=%r 并发后与单线程逐项相同=%s" % (errors, same))


def c7():
    print("[C7] 畸形编号与坏输入后继续")
    good = cases.seg([1.0, 2.0, 3.0])
    bad = {
        40001: [b""] * 65537,
        40002: [b"\x00\x00\x00"],
        40003: [cases.seg([1.0]) + b"\x00" * 5],
        40004: [cases.seg([1.0, 2.0])[:8] + cases.seg([1.0])[8:]],
        40005: [(262145).to_bytes(4, "little") + b"\x00" * 4
                + b"\x00" * (262145 * 8)],
        40007: [cases.seg([1.0, float("nan")])],
    }
    for want, segs in bad.items():
        try:
            core.accumulate(segs)
            print("  want=%d -> 未报错" % want)
        except ValueError as e:
            print("  want=%d -> ValueError(%r) %s"
                  % (want, e.args[0], "MATCH" if e.args[0] == want else "MISMATCH"))
    core.reset_stats()
    got = core.accumulate([cases.seg([1.0]), cases.seg([9.0], tag=1),
                           cases.seg([], tag=1), cases.seg([3.0])])
    print("  跳过型: n=%d sum=%r skip=%r" % (got["n"], got["sum"],
                                             core.stats()["skip"]))
    print("  坏输入后复算: %r" % (core.accumulate([good],)))


def main():
    for fn in (c1, c2, c3, c4, c5, c6, c7):
        fn()
    print("OK evidence")


if __name__ == "__main__":
    main()
