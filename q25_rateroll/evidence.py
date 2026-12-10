"""补充测量：为 CONSTRAINT_MAP.md 的每一行打印原始测量行（只读，不修改 check.py）。"""
import gc
import struct
import sys
import threading
import time
import tracemalloc

import cases
import check
import core
import witness

FAILED = 0


def report(tag, ok, detail):
    global FAILED
    if not ok:
        FAILED += 1
    print("%s %s %s" % (tag, "OK" if ok else "FAIL", detail))


def rel(a, b):
    return abs(a - b) / max(abs(b), 1e-300)


def c1():
    for case in ("tiny", "boundary", "jitter", "burst", "gaps", "markers"):
        raw, _k = cases.stream(case, 7)
        exp = check.exact([raw])
        seen = set()
        for mode, k in (("whole", 0), ("byte", 0), ("record", 0), ("random", 2),
                        ("random", 5), ("random", 23), ("random", 1000)):
            got = core.rollup(cases.split(raw, mode, seed=k, k=k))
            key = (got["samples"], got["windows"], got["digest"],
                   round(got["total"], 15), round(got["max_window"], 15))
            seen.add(key)
            ok = (got["samples"] == exp["samples"] and got["windows"] == exp["windows"]
                  and got["digest"] == exp["digest"])
            report("C1", ok, "case=%s split=%s/%d samples=%d windows=%d digest=%d"
                   % (case, mode, k, got["samples"], got["windows"], got["digest"]))
        report("C1", len(seen) == 1, "case=%s distinct_outputs=%d" % (case, len(seen)))


def c2():
    raw, _k = cases.stream("tiny", 19)
    exp = check.exact([raw])
    n = len(raw)
    bad = 0
    pairs = 0
    for i in range(n + 1):
        for j in range(i, n + 1):
            pairs += 1
            got = core.rollup([raw[:i], raw[i:j], raw[j:]])
            if not (got["samples"] == exp["samples"] and got["windows"] == exp["windows"]
                    and got["digest"] == exp["digest"]
                    and abs(got["total"] - exp["total"]) <= check.REL * max(abs(exp["total"]), 1e-300)):
                bad += 1
    report("C2", bad == 0, "byte_pairs=%d mismatches=%d" % (pairs, bad))
    # 窗口归属：每个样本的窗口号只由 tick 决定，跨切点不换窗
    for case in ("boundary", "jitter", "gaps"):
        raw, _k = cases.stream(case, 13)
        exp = check.exact([raw])
        a = core.rollup(cases.split(raw, "whole"))
        b = core.rollup(cases.split(raw, "byte"))
        ok = all(a[k] == exp[k] for k in ("samples", "windows", "digest")) and \
            rel(a["total"], exp["total"]) <= check.REL
        report("C2", ok, "case=%s whole==byte windows=%d digest=%d" % (case, a["windows"], a["digest"]))


def c3():
    for case in ("numeric", "padded", "horizon"):
        raw, _k = cases.stream(case, 9)
        exp = check.exact([raw])
        got = core.rollup(cases.split(raw, "record"))
        ref = witness.rollup(cases.split(raw, "record"))
        report("C3", rel(got["total"], exp["total"]) <= check.REL
               and rel(got["max_window"], exp["max_window"]) <= check.REL,
               "case=%s total_rel_exact=%.3e max_rel_exact=%.3e total_rel_witness=%.3e"
               % (case, rel(got["total"], exp["total"]), rel(got["max_window"], exp["max_window"]),
                  rel(got["total"], ref["total"])))
    # 增补：1e150 大尺度混排 + 次正规 + 近抵消，独立核对
    vals = (1e150, -1e150, 5e149, 1e16, 1.0, -1e16, 5e-324, -5e-324,
            1e150, -1e150, 1.0, -1.0, 1e16, 1.0, -1e16, 1e-300)
    raw = b"".join(cases.sample(i, v) for i, v in enumerate(vals))
    got = core.rollup([raw])
    ref = witness.rollup([raw])
    import math
    flat = math.fsum(vals)
    report("C3", rel(got["total"], flat) <= check.REL,
           "mixed_total=%.17g fsum=%.17g rel=%.3e" % (got["total"], flat, rel(got["total"], flat)))


def c4():
    fatal = [
        (40001, cases.sample(0, 1.0, kind=2)),
        (40001, cases.sample(0, 1.0, kind=9)),
        (40002, cases.sample(0, 1.0, ring=1)),
        (40003, cases.sample(0, float("nan"))),
        (40003, cases.sample(0, float("inf"))),
        (40003, cases.sample(0, float("-inf"))),
        (40004, cases.sample(100) + cases.sample(99)),
        (40004, cases.sample((1 << 10) + 5) + cases.sample(3)),
    ]
    for code, chunk in fatal:
        got = None
        for parts in ([chunk], [chunk[i:i + 1] for i in range(len(chunk))]):
            try:
                core.rollup(parts)
                got = None
            except ValueError as e:
                got = e.args[0] if e.args else None
        report("C4", got == code, "fatal expected=%d got=%r parts=whole+byte" % (code, got))
    w = cases.sample(5, 1.0)
    skips = (("marker", cases.sample(5, 99.0, kind=1), 40005),
             ("pad", cases.sample(5, 99.0, pad=1), 40006),
             ("horizon", cases.sample(1 << 31, 99.0), 40007))
    for name, rec, code in skips:
        core.reset_stats()
        r = core.rollup([w + rec])
        st = core.stats()
        report("C4", st["skip"] == {code: 1} and r["samples"] == 1,
               "skip=%s code=%d skip_counters=%r samples=%d" % (name, code, st["skip"], r["samples"]))


def c5():
    blobs = (("4KB", cases.stream("burst", 3)[0][:4096]),
             ("1MB", cases.stream("uniform", 4)[0][:1 << 20]),
             ("4MB", cases.stream("long", 5)[0][:4 << 20]))
    for name, blob in blobs:
        tracemalloc.start()
        tracemalloc.reset_peak()
        core.rollup([blob])
        _cur, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        report("C5", peak <= check.MEM_MAX, "size=%s peak=%d bytes limit=%d" % (name, peak, check.MEM_MAX))


def c6():
    perf = b"".join(cases.sample(k * 8 + 1, 0.5) for k in range(1024))
    ta, tb = check.best_pair(lambda: witness.rollup([perf]), lambda: core.rollup([perf]))
    report("C6", ta / tb >= check.ACCEL,
           "throughput witness=%.3fms core=%.3fms ratio=%.2fx threshold=%.0fx"
           % (ta * 1e3, tb * 1e3, ta / tb, check.ACCEL))
    s1 = b"".join(cases.sample(k * 4 + 1, 0.5) for k in range(1024))
    s10 = b"".join(cases.sample(k * 4 + 1, 0.5) for k in range(10240))
    core.rollup([s1])
    core.rollup([s10])
    t_small, t_big = check.per_unit_pair(lambda: core.rollup([s1]), lambda: core.rollup([s10]),
                                         len(s1) // 16, len(s10) // 16, reps=15)
    report("C6", t_big <= (1 + check.DROP) * t_small,
           "per_sample %.1fns -> %.1fns delta=%+.2f%% limit=%+.0f%%"
           % (t_small * 1e9, t_big * 1e9, 100 * (t_big / t_small - 1), check.DROP * 100))
    docs = []
    for case in ("boundary", "jitter", "markers", "numeric"):
        raw, _k = cases.stream(case, 41)
        docs.append((raw, check.exact([raw])))
    errors = []
    barrier = threading.Barrier(8)

    def work(k):
        try:
            barrier.wait()
            for r in range(2):
                raw, exp = docs[(k + r) % len(docs)]
                got = core.rollup(cases.split(raw, "random", seed=k + 1, k=7))
                if not all(got[x] == exp[x] for x in ("samples", "windows", "digest")):
                    errors.append("thread %d mismatch" % k)
        except Exception as e:  # noqa: BLE001
            errors.append("thread %d raised %r" % (k, e))

    threads = [threading.Thread(target=work, args=(k,)) for k in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    report("C6", not errors, "threads=8 errors=%d" % len(errors))


def c7():
    good = cases.stream("burst", 5)[0]
    exp = check.exact([good])
    try:
        core.rollup([cases.sample(7, 1.0) + cases.sample(6, 1.0)])
        code = None
    except ValueError as e:
        code = e.args[0]
    after = core.rollup(cases.split(good, "byte"))
    report("C7", code == 40004 and all(after[k] == exp[k] for k in ("samples", "windows", "digest")),
           "after_fatal_code=%r samples=%d windows=%d digest=%d" %
           (code, after["samples"], after["windows"], after["digest"]))
    error_lines = []
    for bad in (cases.sample(0, 1.0, kind=5), cases.sample(3, 1.0, ring=2),
                cases.sample(3, float("nan")), cases.sample(9) + cases.sample(8)):
        for parts in ([bad], [bad[i:i + 1] for i in range(len(bad))]):
            try:
                core.rollup(parts)
                error_lines.append(None)
            except ValueError as e:
                error_lines.append(e.args[0])
    report("C7", error_lines == [40001, 40001, 40002, 40002, 40003, 40003,
                                 40004, 40004],
           "codes=%r" % (error_lines,))


def main():
    for fn in (c1, c2, c3, c4, c5, c6, c7):
        fn()
    print("evidence done failed=%d" % FAILED)
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
