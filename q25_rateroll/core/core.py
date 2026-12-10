
"""速率窗口汇总（现象：样本落在窗口边界那一格时时此时彼，长序列跑下来合计缓慢漂移）。

一个样本是 16 字节：[tick u32 LE][种类 u8][保留 u8][填充 u16 LE][取值 f64 LE]；
窗口宽 1024 个 tick，窗口编号为 tick 右移 10 位。
返回 {"samples", "windows", "total", "max_window", "digest"}：计入样本数、
触达窗口数、取值合计、单窗最大合计（没有窗口时取 0.0）、各窗口计数摘要的异或。
错误码：40001 种类码大于 1、40002 保留字节非零、40003 取值含 NaN 或无穷、
40004 tick 小于上一条计入样本的 tick，以上为致命型；40005 种类码为 1 的标记样本、
40006 填充字段非零、40007 tick 不小于 2^31 为跳过型，不抛错也不推进时间线。
同一批样本命中多条时按编号从小到大取第一条；尾部残字节直接丢弃。
"""

_STATS = {"calls": 0, "skip": {}}


def reset_stats():
    _STATS["calls"] = 0
    _STATS["skip"] = {}


def stats():
    """返回本模块计数器：调用次数与跳过型编号各自的条数。"""
    d = dict(_STATS)
    d["skip"] = dict(_STATS["skip"])
    return d


def rollup(chunks):
    """chunks: 可迭代的字节片段（任意切分，每片可为空）。"""
    raise NotImplementedError
