"""多段梯度累积（现象：段切得越细，回吐的均值与偏差平方和离整块一次算出的越远）。

一个段是 [个数 u32 LE][校验字 u32 LE][个数 个 8 字节本机小端双精度取值]；
校验字非零表示该段已作废，整段不参与统计。零字节段允许并直接忽略。
返回 {"n", "sum", "mean", "m2", "max_abs"}：取值个数、取值总和、均值（空输入取
0.0）、相对均值的偏差平方和、绝对值上界（空输入取 0.0）。
错误码：40001 段数超过 65536、40002 段字节数不足 8、40003 载荷字节数不是 8 的
倍数、40004 声明个数与载荷不符、40005 单段取值个数超过 262144、40007 取值含 NaN
或无穷；40006 校验字非零为跳过型，不抛错。同一段命中多条时按编号从小到大取第一条。

实现要点（段间不残留中间量）：
- 每次调用独立完成「校验 + 求和 + 偏差」三趟，段内取值以 memoryview 零拷贝视图
  推进，段间只保留标量（个数、最大绝对值），不复制取值、不保留部分和；
- 总和用 math.fsum（精确舍入）对全部存活取值一次算出，均值 = 总和/个数。fsum
  与求和的切分方式无关，因此整块、逐值、七值一簇等五种切法给出同一个总和；
- 偏差平方和按段用 math.sumprod 的扩展精度求 Σ(x-mean)²（乘积累加不落盘），再
  对每段的标量结果做 fsum，与摊平后重算的参照在 1e-12 相对误差内一致；
- 单段统计（个数、最大绝对值、NaN/无穷校验）只依赖该段自身，不跨段累积，
  因此任意切分粒度下输出逐项一致。
"""
import itertools
import math
import operator

_MAXSEGS = 65536
_LIMIT = 262144

_STATS = {"calls": 0, "skip": {}}


def reset_stats():
    _STATS["calls"] = 0
    _STATS["skip"] = {}


def stats():
    """返回本模块计数器：调用次数与跳过型编号各自的条数。"""
    d = dict(_STATS)
    d["skip"] = dict(_STATS["skip"])
    return d


def _isfinite_all(mv):
    """整段取值均为有限值（NaN 与 ±inf 均判为不合法）。"""
    return all(map(math.isfinite, mv))


def _live_segments(segments):
    """第二/三趟：产出第一趟已确认合法的存活段取值视图（零拷贝）。"""
    for blob in segments:
        size = len(blob)
        if size < 8 or int.from_bytes(blob[4:8], "little"):
            continue
        yield memoryview(blob)[8:].cast("d")


def _live_values(segments):
    """存活段的全部取值，逐段逐值产出，不复制、不物化。"""
    for mv in _live_segments(segments):
        yield from mv


def _seg_squared_dev(mv, mean):
    """单段的 Σ(x-mean)²，用 math.sumprod 的扩展精度一次算完，只回吐标量。"""
    width = len(mv)
    left = map(operator.sub, mv, itertools.repeat(mean, width))
    right = map(operator.sub, mv, itertools.repeat(mean, width))
    return math.sumprod(left, right)


def accumulate(segments):
    """segments: 段序列（每段为 bytes/bytearray/memoryview）。

    返回 {"n", "sum", "mean", "m2", "max_abs"}；错误码见模块说明。
    """
    try:
        nseg = len(segments)
    except TypeError:  # 可迭代但无长度：先物化再按同一规则计数
        segments = tuple(segments)
        nseg = len(segments)
    if nseg > _MAXSEGS:
        raise ValueError(40001)

    _STATS["calls"] += 1

    n = 0
    max_abs = 0.0
    skip = None

    # 第一趟：逐段校验（只保留标量：个数与最大绝对值，段间不残留取值）。
    # 错误编号按从小到大取第一条；校验字非零在 NaN 校验之前判为跳过型，
    # 整段作废（与只读参照的次序一致）。
    for blob in segments:
        size = len(blob)
        if size == 0:
            continue
        if size < 8:
            raise ValueError(40002)
        if (size - 8) % 8:
            raise ValueError(40003)
        cnt = int.from_bytes(blob[:4], "little")
        tag = int.from_bytes(blob[4:8], "little")
        if cnt != (size - 8) // 8:
            raise ValueError(40004)
        if cnt > _LIMIT:
            raise ValueError(40005)
        if tag:
            if skip is None:
                skip = _STATS["skip"]
            skip[40006] = skip.get(40006, 0) + 1
            continue
        if cnt:
            mv = memoryview(blob)[8:].cast("d")
            if not _isfinite_all(mv):
                raise ValueError(40007)
            m = max(map(abs, mv))
            if m > max_abs:
                max_abs = m
            n += cnt

    if n == 0:
        return {"n": 0, "sum": 0.0, "mean": 0.0, "m2": 0.0, "max_abs": 0.0}

    # 第二趟：精确求和（一次 fsum 走遍全部存活取值，与摊平后的参照一致）。
    total = math.fsum(_live_values(segments))
    mean = total / n

    # 第三趟：按段算扩展精度偏差平方和，每段结束只留下一个标量，段间不残留取值。
    m2 = math.fsum(map(_seg_squared_dev, _live_segments(segments),
                       itertools.repeat(mean)))

    return {"n": n, "sum": total, "mean": mean, "m2": m2, "max_abs": max_abs}
