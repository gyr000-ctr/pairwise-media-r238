
"""公开检查：不变量 / 精度 / 资源 / 边界 / 性能 / 稳定性，与两条参照同时比对。"""
import math
import struct
import threading
import zlib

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


WINDOW = 1 << 10
_PACK = struct.Struct("<QI").pack
_INF = float("inf")


def exact(chunks):
    """第二条参照：整段摊平后按窗口归集（与只读参照算法不同）。"""
    raw = b"".join(chunks)
    cut = len(raw) - (len(raw) % 16)
    vals = []
    per = {}
    skip = {}
    last = -1
    for o in range(0, cut, 16):
        tick = unpack_u32(raw, o)
        kind = raw[o + 4]
        if kind >= 2:
            raise ValueError(40001)
        if raw[o + 5]:
            raise ValueError(40002)
        val = struct.unpack_from("<d", raw, o + 8)[0]
        if val != val or val in (_INF, -_INF):
            raise ValueError(40003)
        if tick < last:
            raise ValueError(40004)
        if kind:
            skip[40005] = skip.get(40005, 0) + 1
            continue
        pad = raw[o + 6] | (raw[o + 7] << 8)
        if pad:
            skip[40006] = skip.get(40006, 0) + 1
            continue
        if tick >= 0x80000000:
            skip[40007] = skip.get(40007, 0) + 1
            continue
        last = tick
        vals.append(val)
        per.setdefault(tick >> 10, []).append(val)
    total = math.fsum(vals)
    wsum = math.fsum(math.fsum(v) for _w, v in sorted(per.items()))
    abss = math.fsum(abs(v) for v in vals)
    if abs(wsum - total) > REL * max(abss, 1e-300):
        fail("窗口合并不变量不成立：窗口合计 %.17g 与总合计 %.17g" % (wsum, total))
    digest = 0
    for w in per:
        digest ^= zlib.crc32(_PACK(w, len(per[w])))
    best = None
    for w in per:
        x = math.fsum(per[w])
        if best is None or x > best:
            best = x
    return {"samples": len(vals), "windows": len(per), "total": total,
            "max_window": 0.0 if best is None else best,
            "digest": digest & 0xFFFFFFFF, "skip": skip}


def unpack_u32(raw, o):
    return raw[o] | (raw[o + 1] << 8) | (raw[o + 2] << 16) | (raw[o + 3] << 24)


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    for k in ("samples", "windows", "digest"):
        if got.get(k) != exp[k]:
            fail("%s %s=%r 期望 %r" % (tag, k, got.get(k), exp[k]))
    for k in ("total", "max_window"):
        try:
            g = float(got.get(k))
        except (TypeError, ValueError):
            fail("%s %s 不是数值" % (tag, k))
        if abs(g - exp[k]) > REL * max(abs(exp[k]), 1e-300):
            fail("%s %s=%r 期望 %r" % (tag, k, g, exp[k]))


def run(parts):
    pulled = {"n": 0}

    def feed():
        for p in parts:
            pulled["n"] += 1
            yield p

    got = core.rollup(feed())
    if parts and pulled["n"] != len(parts):
        fail("片段消费次数不对")
    return got


def both(raw, parts, tag, checksum=True):
    exp = exact([raw])
    core.reset_stats()
    got = run(parts)
    verify(got, exp, tag + "/整段重算")
    verify(got, witness.rollup(parts), tag + "/只读参照")
    st = core.stats()
    if st.get("skip") != {k: v for k, v in exp["skip"].items() if v}:
        fail("%s 跳过计数 %r 期望 %r" % (tag, st.get("skip"), exp["skip"]))


def main():
    # 一、边界与不变量：六类样本流 × 任意切分（整块 / 逐字节 / 样本对齐 / 随机千组）
    for case in ("tiny", "boundary", "jitter", "burst", "gaps", "markers"):
        raw, _k = cases.stream(case, 7)
        exp = exact([raw])
        for mode, k in (("whole", 0), ("byte", 0), ("record", 0), ("random", 2),
                        ("random", 5), ("random", 23), ("random", 1000)):
            parts = cases.split(raw, mode, seed=k, k=k)
            got = run(parts)
            verify(got, exp, "%s/%s%d" % (case, mode, k))
            verify(got, witness.rollup(cases.split(raw, mode, seed=k, k=k)),
                   "%s/%s%d" % (case, mode, k))

    # 二、窗口归属：同一批样本重复重放与整体重算一致，空窗口不计
    for case in ("boundary", "jitter", "gaps"):
        raw, _k = cases.stream(case, 13)
        exp = exact([raw])
        for _ in range(2):
            verify(run(cases.split(raw, "whole")), exp, case + "/连续")
        verify(run(cases.split(raw, "byte")), exp, case + "/逐字节")

    # 三、任意切分等价：短流枚举全部两个切点
    raw, _k = cases.stream("tiny", 19)
    exp = exact([raw])
    n = len(raw)
    for i in range(n + 1):
        for j in range(i, n + 1):
            verify(run([raw[:i], raw[i:j], raw[j:]]), exp, "切点(%d,%d)" % (i, j))

    # 四、精度：1e150 尺度混排、1e16 近抵消、次正规
    for case in ("numeric", "padded", "horizon"):
        raw, _k = cases.stream(case, 9)
        for mode in ("whole", "byte", "record"):
            both(raw, cases.split(raw, mode), case + "/" + mode)

    # 五、边界与畸形：逐类唯一错误编号，坏流之后仍可继续
    good = cases.stream("burst", 5)[0]
    bad = [
        (40001, cases.sample(0, 1.0, kind=2)),
        (40001, cases.sample(0, 1.0, kind=9)),
        (40002, cases.sample(0, 1.0, ring=1)),
        (40003, cases.sample(0, float("nan"))),
        (40003, cases.sample(0, float("inf"))),
        (40003, cases.sample(0, float("-inf"))),
        (40004, cases.sample(100) + cases.sample(99)),
        (40004, cases.sample((1 << 10) + 5) + cases.sample(3)),
    ]
    for code, chunk in bad:
        for parts in ([chunk], [chunk[i:i + 1] for i in range(len(chunk))]):
            try:
                core.rollup(parts)
                fail("畸形样本 %d 未报错" % code)
            except ValueError as e:
                if not e.args or e.args[0] != code:
                    fail("畸形样本错误码 %r 期望 %d" % (e.args[:1], code))
            except Exception as e:  # noqa: BLE001
                fail("畸形样本抛了 %r 期望 ValueError(%d)" % (type(e).__name__, code))
    verify(run(cases.split(good, "byte")), exact([good]), "坏样本之后复算")

    # 六、尾部截断：任意前缀只丢尾部残字节
    raw, _k = cases.stream("numeric", 21)
    for cut in (0, 1, 8, 15, 16, 17, len(raw) - 1, len(raw)):
        verify(run([raw[:cut]]), exact([raw[:cut]]), "截断%d" % cut)

    # 七、资源：4 KB / 1 MB / 4 MB 三档，新增内存峰值与规模无关
    small = cases.stream("burst", 3)[0][:4096]
    mid = cases.stream("uniform", 4)[0][:1 << 20]
    bulk = cases.stream("long", 5)[0][:4 << 20]
    for name, blob in (("4KB", small), ("1MB", mid), ("4MB", bulk)):
        got, peak = peak_of(lambda: run([blob]))
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
        verify(got, exact([blob]), "资源/" + name)

    # 八、性能：与只读参照比吞吐，且规模放大 10 倍后每样本耗时涨幅 ≤10%
    perf = b"".join(cases.sample(k * 8 + 1, 0.5) for k in range(1024))
    tb, tn = best_pair(lambda: witness.rollup([perf]), lambda: core.rollup([perf]))
    verify(core.rollup([perf]), exact([perf]), "性能档")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.3f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))
    s1 = b"".join(cases.sample(k * 4 + 1, 0.5) for k in range(1024))
    s10 = b"".join(cases.sample(k * 4 + 1, 0.5) for k in range(10240))
    core.rollup([s1])
    core.rollup([s10])
    t_small, t_big = per_unit_pair(lambda: core.rollup([s1]),
                                   lambda: core.rollup([s10]),
                                   len(s1) // 16, len(s10) // 16, reps=15)
    no_drop(t_small, t_big, "每样本")

    # 九、稳定性：8 线程并发结果与单线程一致，并发后复算一致
    docs = []
    for case in ("boundary", "jitter", "markers", "numeric"):
        raw, _k = cases.stream(case, 41)
        docs.append((raw, exact([raw])))
    errors = []
    barrier = threading.Barrier(8)

    def work(k):
        try:
            barrier.wait()
            for r in range(2):
                raw, exp = docs[(k + r) % len(docs)]
                verify(run(cases.split(raw, "random", seed=k + 1, k=7)), exp,
                       "并发%d" % k)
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
    for raw, exp in docs:
        verify(run(cases.split(raw, "record")), exp, "并发后复算")

    # 十、工具链
    import bench
    bench.main()
    print("OK rateroll")
    sys.exit(0)


if __name__ == "__main__":
    main()
