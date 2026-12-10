
"""公开检查：功能 / 精度 / 资源 / 边界 / 性能 / 稳定性，与两条参照同时比对。"""
import math
import struct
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


VALID = 52
KEYS = 64
_INF = float("inf")


def parse_side(chunks):
    """第二条参照：整段摊平后按块归集（与只读参照算法不同）。"""
    raw = b"".join(chunks)
    cut = len(raw) - (len(raw) % 12)
    per = {}
    skip = {}
    seen = 0
    for o in range(0, cut, 12):
        seen += 1
        if seen > 262144:
            raise ValueError(40001)
        val = struct.unpack_from("<d", raw, o + 4)[0]
        if val != val or val in (_INF, -_INF):
            raise ValueError(40002)
        flags = raw[o + 2] | (raw[o + 3] << 8)
        if flags > 1:
            raise ValueError(40003)
        key = raw[o] | (raw[o + 1] << 8)
        if key >= KEYS:
            raise ValueError(40004)
        if key >= VALID:
            skip[40005] = skip.get(40005, 0) + 1
            continue
        if flags:
            skip[40006] = skip.get(40006, 0) + 1
            continue
        per.setdefault(key, []).append(val)
    if len(raw) % 12:
        skip[40007] = skip.get(40007, 0) + 1
    return per, skip


def exact(lb, rb):
    left, skip_l = parse_side(lb)
    right, skip_r = parse_side(rb)
    skip = {}
    for src in (skip_l, skip_r):
        for k, v in src.items():
            skip[k] = skip.get(k, 0) + v
    pairs = 0
    keys = 0
    peak = 0
    prods = []
    for k in sorted(set(left) & set(right)):
        a = len(left[k])
        b = len(right[k])
        pairs += a * b
        keys += 1
        if a * b > peak:
            peak = a * b
        prods.append(math.fsum(left[k]) * math.fsum(right[k]))
    total = math.fsum(prods)
    return {"pairs": pairs, "keys": keys, "total": total, "peak": peak,
            "skip": skip}


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    for k in ("pairs", "keys", "peak"):
        if got.get(k) != exp[k]:
            fail("%s %s=%r 期望 %r" % (tag, k, got.get(k), exp[k]))
    try:
        t = float(got.get("total"))
    except (TypeError, ValueError):
        fail("%s total 不是数值" % tag)
    if abs(t - exp["total"]) > REL * max(abs(exp["total"]), 1e-300):
        fail("%s total=%r 期望 %r" % (tag, t, exp["total"]))


def run(lb, rb):
    pulled = {"l": 0, "r": 0}

    def feed(parts, key):
        for p in parts:
            pulled[key] += 1
            yield p

    got = core.join(feed(lb, "l"), feed(rb, "r"))
    if pulled["l"] > len(lb) or pulled["r"] > len(rb):
        fail("片段被重复消费")
    return got


def both(lb, rb, tag):
    exp = exact(lb, rb)
    core.reset_stats()
    got = run(lb, rb)
    verify(got, exp, tag + "/整段重算")
    verify(got, witness.join(lb, rb), tag + "/只读参照")
    st = core.stats()
    if st.get("skip") != {k: v for k, v in exp["skip"].items() if v}:
        fail("%s 跳过计数 %r 期望 %r" % (tag, st.get("skip"), exp["skip"]))


def resplit(lb, rb, mode, seed=7):
    """把两侧按四种方式重新切块（整块 / 逐字节 / 记录对齐 / 随机千组）。"""
    def one(parts):
        raw = b"".join(parts)
        if mode == "whole":
            return [raw] if raw else [b""]
        if mode == "byte":
            return [raw[i:i + 1] for i in range(len(raw))] or [b""]
        if mode == "record":
            return [raw[i:i + 12] for i in range(0, len(raw), 12)] or [b""]
        if mode == "random":
            return cases.blocks([raw[i:i + 12] for i in range(0, len(raw), 12)],
                                seed, 1, 5)
        raise ValueError(mode)
    return one(lb), one(rb)


def main():
    # 一、功能：八类两侧形态 × 四种切块（整块 / 逐字节 / 记录对齐 / 随机千组）
    for case in ("single", "disjoint", "oneside", "tomb", "resv", "tail",
                 "uniform", "dup"):
        lb, rb, _n = cases.pair(case, 7)
        exp = exact(lb, rb)
        for mode in ("whole", "byte", "record", "random"):
            nl, nr = resplit(lb, rb, mode, seed=11)
            got = run(nl, nr)
            verify(got, exp, "%s/%s" % (case, mode))
            if mode in ("whole", "record"):
                verify(got, witness.join(nl, nr), "%s/%s" % (case, mode))

    # 二、空输入与单侧为空
    if core.join([b""], [b""]) != {"pairs": 0, "keys": 0, "total": 0.0, "peak": 0}:
        fail("空输入结果不对")
    lb, rb, _n = cases.pair("oneside", 5)
    got = core.join(lb, rb)
    if got["pairs"] != 0 or got["keys"] != 0 or got["peak"] != 0:
        fail("单侧为空的匹配数不是 0：%r" % (got,))

    # 三、重数：同一键两侧重复条数相乘，跨块重复同样相乘
    lb = [cases.rec(5, 2.0)] * 7 + [cases.rec(6, 1.0)]
    rb = [cases.rec(5, 3.0)] * 4 + [cases.rec(6, 1.0)] * 2
    got = core.join([b"".join(lb[:3]), b"".join(lb[3:])],
                    [b"".join(rb[:1]), b"".join(rb[1:])])
    exp = exact([b"".join(lb[:3]), b"".join(lb[3:])],
                [b"".join(rb[:1]), b"".join(rb[1:])])
    verify(got, exp, "跨块重数")
    if got["pairs"] != 7 * 4 + 2 or got["peak"] != 28:
        fail("跨块重数算错：%r" % (got,))

    # 四、精度：1e150 尺度混排与次正规、1e16 近抵消
    for case in ("numeric",):
        lb, rb, _n = cases.pair(case, 9)
        for mode in ("whole", "byte", "random"):
            nl, nr = resplit(lb, rb, mode, seed=3)
            both(nl, nr, case + "/" + mode)
    lb, rb = [cases.rec(0, 1e16)], [cases.rec(0, 1.0)]
    both([b"".join(lb)], [b"".join(rb)], "1e16")
    lb = [cases.rec(0, 1e16), cases.rec(0, -1e16), cases.rec(0, 1.0)]
    rb = [cases.rec(0, 1e16), cases.rec(0, 1e16)]
    both([b"".join(lb)], [b"".join(rb)], "近抵消")

    # 五、边界与畸形：逐类唯一错误编号，坏输入之后仍可继续
    good = cases.pair("uniform", 5)
    bad = [
        (40002, [cases.rec(1, float("nan"))], [cases.rec(1, 1.0)]),
        (40002, [cases.rec(1, 1.0)], [cases.rec(1, float("inf"))]),
        (40002, [cases.rec(1, float("-inf"))], [cases.rec(1, 1.0)]),
        (40003, [cases.rec(1, 1.0, flags=2)], [cases.rec(1, 1.0)]),
        (40004, [cases.rec(80, 1.0)], [cases.rec(1, 1.0)]),
        (40004, [cases.rec(1, 1.0)], [cases.rec(64, 1.0)]),
    ]
    for code, lb_, rb_ in bad:
        for parts in ((lb_, rb_), ([b"".join(lb_)], [b"".join(rb_)]),
                      ([x[i:i + 1] for x in lb_ for i in range(len(x))],
                       [x[i:i + 1] for x in rb_ for i in range(len(x))])):
            try:
                core.join(parts[0], parts[1])
                fail("畸形记录 %d 未报错" % code)
            except ValueError as e:
                if not e.args or e.args[0] != code:
                    fail("畸形记录错误码 %r 期望 %d" % (e.args[:1], code))
            except Exception as e:  # noqa: BLE001
                fail("畸形记录抛了 %r 期望 ValueError(%d)" % (type(e).__name__, code))
    verify(run(good[0], good[1]), exact(good[0], good[1]), "坏记录之后复算")

    # 六、跳过型：保留键段、墓碑、尾部残字节逐类计数
    lb = [cases.rec(1, 1.0), cases.rec(60, 1.0), cases.rec(2, 1.0, flags=1)]
    rb = [cases.rec(1, 2.0)]
    core.reset_stats()
    got = run([b"".join(lb) + b"\x09\x09"], [b"".join(rb)])
    st = core.stats()
    if got["pairs"] != 1 or got["keys"] != 1:
        fail("跳过型记录的连接结果不对：%r" % (got,))
    want = {40005: 1, 40006: 1, 40007: 1}
    if st.get("skip") != want:
        fail("跳过型计数 %r 期望 %r" % (st.get("skip"), want))

    # 七、资源：4 KB / 1 MB / 4 MB 三档，新增内存峰值与记录数无关
    def build(n):
        left = b"".join(cases.rec(i % VALID, 1.5) for i in range(n))
        right = b"".join(cases.rec(i % VALID, 2.5) for i in range(n))
        return [left], [right]

    for name, n in (("4KB", 128), ("1MB", 43690), ("4MB", 174762)):
        lb_, rb_ = build(n)
        got, peak = peak_of(lambda: core.join(lb_, rb_))
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
        if got["pairs"] != n * max(n // VALID, 0) + (n % VALID) * 0 and False:
            fail("资源档结果异常")
        if got["pairs"] != sum((n // VALID + (1 if i < n % VALID else 0)) ** 2
                               for i in range(VALID)):
            fail("%s 匹配对数不对：%r" % (name, got["pairs"]))

    # 八、性能：与只读参照比吞吐，且规模放大 10 倍后每条耗时涨幅 ≤10%
    pl = b"".join(cases.rec(i % VALID, 0.5) for i in range(2400))
    pr = b"".join(cases.rec((i * 3) % VALID, 0.25) for i in range(2400))
    tb, tn = best_pair(lambda: witness.join([pl], [pr]),
                       lambda: core.join([pl], [pr]))
    verify(core.join([pl], [pr]), exact([pl], [pr]), "性能档")
    verify(core.join([pl], [pr]), witness.join([pl], [pr]), "性能档/只读参照")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.3f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))
    base_l = b"".join(cases.rec(i % VALID, 1.5) for i in range(400))
    base_r = b"".join(cases.rec(i % VALID, 2.5) for i in range(400))
    big_l = base_l * 10
    big_r = base_r * 10
    core.join([base_l], [base_r])
    core.join([big_l], [big_r])
    t_small, t_big = per_unit_pair(lambda: core.join([base_l], [base_r]),
                                   lambda: core.join([big_l], [big_r]), 800, 8000,
                                   reps=21)
    no_drop(t_small, t_big, "每条")

    # 九、稳定性：8 线程并发结果与单线程一致
    docs = []
    for case in ("uniform", "skew", "dup", "tomb"):
        lb, rb, _n = cases.pair(case, 41)
        docs.append((lb, rb, exact(lb, rb)))
    errors = []
    barrier = threading.Barrier(8)

    def work(k):
        try:
            barrier.wait()
            for r in range(2):
                lb, rb, exp = docs[(k + r) % len(docs)]
                nl, nr = resplit(lb, rb, "random", seed=k + 2)
                verify(run(nl, nr), exp, "并发%d" % k)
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
    for lb, rb, exp in docs:
        verify(run(*resplit(lb, rb, "record")), exp, "并发后复算")

    # 十、工具链
    import bench
    bench.main()
    print("OK chunkjoin")
    sys.exit(0)


if __name__ == "__main__":
    main()
