
import time

import cases
import core


def main():
    for case in ("uniform", "skew", "dup", "disjoint", "single", "tomb"):
        lb, rb, n = cases.pair(case, 11)
        core.reset_stats()
        t0 = time.perf_counter()
        got = core.join(lb, rb)
        dt = (time.perf_counter() - t0) * 1e3
        st = core.stats()
        print("case=%s records=%d chunks=%d/%d skip=%r ms=%.3f pairs=%d keys=%d total=%.17g peak=%d"
              % (case, n, len(lb), len(rb), st["skip"], dt, got["pairs"],
                 got["keys"], got["total"], got["peak"]))
    lb, rb, n = cases.pair("bulk", 12)
    best = 0.0
    for _ in range(3):
        t0 = time.perf_counter()
        core.join(lb, rb)
        dt = time.perf_counter() - t0
        rate = n / dt if dt > 0 else 0.0
        if rate > best:
            best = rate
    print("bulk records=%d records_per_s=%.0f" % (n, best))
    print("done")


if __name__ == "__main__":
    main()
