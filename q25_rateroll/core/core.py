"""速率窗口汇总（现象：样本落在窗口边界那一格时时此时彼，长序列跑下来合计缓慢漂移）。

一个样本是 16 字节：[tick u32 LE][种类 u8][保留 u8][填充 u16 LE][取值 f64 LE]；
窗口宽 1024 个 tick，窗口编号为 tick 右移 10 位。
返回 {"samples", "windows", "total", "max_window", "digest"}：计入样本数、
触达窗口数、取值合计、单窗最大合计（没有窗口时取 0.0）、各窗口计数摘要的异或。
错误码：40001 种类码大于 1、40002 保留字节非零、40003 取值含 NaN 或无穷、
40004 tick 小于上一条计入样本的 tick，以上为致命型；40005 种类码为 1 的标记样本、
40006 填充字段非零、40007 tick 不小于 2^31 为跳过型，不抛错也不推进时间线。
同一批样本命中多条时按编号从小到大取第一条；尾部残字节直接丢弃。

求和用 Shewchuk 精确展开（partials 非重叠、非相邻，和恰为全部输入之和）：
当前窗口一份展开，窗口结算时整份并入总合计的展开。总合计因此是把全部取值按
精确展开相加后的舍入，长序列不漂移，也不随切分方式变化；单窗合计同样精确。
"""

import math
import struct
import threading
import zlib

_REC = struct.Struct("<IBBHd")
_iter_unpack = _REC.iter_unpack
_pack_win = struct.Struct("<QI").pack

_WSHIFT = 10

_STATS = {"calls": 0, "skip": {}}
_STATS_LOCK = threading.Lock()


def reset_stats():
    with _STATS_LOCK:
        _STATS["calls"] = 0
        _STATS["skip"] = {}


def stats():
    """返回本模块计数器：调用次数与跳过型编号各自的条数。"""
    with _STATS_LOCK:
        d = dict(_STATS)
        d["skip"] = dict(_STATS["skip"])
    return d


def _merge_expansion(partials, x):
    """把 x 并入精确展开 partials（Shewchuk，保持非重叠、非相邻）。"""
    i = 0
    for y in partials:
        if abs(x) < abs(y):
            x, y = y, x
        hi = x + y
        lo = y - (hi - x)
        if lo:
            partials[i] = lo
            i += 1
        x = hi
    partials[i:] = [x]


def rollup(chunks):
    """chunks: 可迭代的字节片段（任意切分，每片可为空）。"""
    with _STATS_LOCK:
        _STATS["calls"] += 1
    skip = _STATS["skip"]
    lock = _STATS_LOCK
    abs_ = abs

    last = -1                 # 上一条计入样本的 tick
    win = -1                  # 当前窗口编号
    cnt = 0                   # 当前窗口样本数
    partials = []             # 当前窗口取值的精确展开
    total_parts = []          # 全部计入样本取值的精确展开
    nsamples = 0
    digest = 0
    windows = 0
    maxv = None

    def close_window():
        nonlocal digest, windows, maxv
        digest ^= zlib.crc32(_pack_win(win, cnt))
        windows += 1
        # 逐项并入总合计，等价于把窗口展开整体相加，且不引入任何二次舍入
        for x in partials:
            _merge_expansion(total_parts, x)
        v = math.fsum(partials)
        if maxv is None or v > maxv:
            maxv = v

    def feed(records):
        nonlocal last, win, cnt, nsamples, partials
        for tick, kind, ring, pad, val in records:
            if kind | ring | pad | (tick >> 31):
                # 罕见分支：畸形样本或跳过型样本，严格按编号 40001..40007 判定
                if kind >= 2:
                    raise ValueError(40001)
                if ring:
                    raise ValueError(40002)
                if val - val != 0.0:
                    raise ValueError(40003)
                if tick < last:
                    raise ValueError(40004)
                if kind:
                    with lock:
                        skip[40005] = skip.get(40005, 0) + 1
                    continue
                if pad:
                    with lock:
                        skip[40006] = skip.get(40006, 0) + 1
                    continue
                with lock:
                    skip[40007] = skip.get(40007, 0) + 1
                continue
            # 计入样本：先按编号判致命型（40003 在 40004 之前），再看边界
            if val - val != 0.0:
                raise ValueError(40003)
            if tick < last:
                raise ValueError(40004)
            # 边界归属只按 tick 所属窗口判定
            w = tick >> _WSHIFT
            if w != win:
                if win >= 0:
                    close_window()
                win = w
                cnt = 1
                partials = [val]
            else:
                cnt += 1
                i = 0
                for y in partials:
                    if abs_(val) < abs_(y):
                        x = y
                        y = val
                    else:
                        x = val
                    hi = x + y
                    lo = y - (hi - x)
                    if lo:
                        partials[i] = lo
                        i += 1
                    val = hi
                partials[i:] = [val]
            nsamples += 1
            last = tick

    carry = b""
    for chunk in chunks:
        if not chunk:
            continue
        if not isinstance(chunk, bytes):
            try:
                chunk = memoryview(chunk)
            except TypeError:
                raise TypeError("chunks 元素必须是字节片段") from None
            if chunk.ndim != 1 or chunk.format != "B" or not chunk.c_contiguous:
                chunk = memoryview(bytes(chunk))
        n = len(chunk)
        if carry:
            need = 16 - len(carry)
            if n < need:
                carry += bytes(chunk)
                continue
            feed(_iter_unpack(carry + bytes(chunk[:need])))
            carry = b""
            chunk = chunk[need:]
            n -= need
        rem = n & 15
        if rem:
            rest = chunk[n - rem:]
            carry = bytes(rest)
            chunk = chunk[:n - rem]
        if chunk:
            feed(_iter_unpack(chunk))
    # 不足一个样本的尾部残字节（carry）直接丢弃

    if win >= 0:
        close_window()
    return {
        "samples": nsamples,
        "windows": windows,
        "total": math.fsum(total_parts) if total_parts else 0.0,
        "max_window": 0.0 if maxv is None else maxv,
        "digest": digest & 0xFFFFFFFF,
    }
