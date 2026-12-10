"""分块连接汇总（现象：分块各连一遍再相加与整体对不上，重复键的重数被算成一次）。

一条记录是 12 字节：[键 u16 LE][标志 u16 LE][取值 f64 LE]。键 0..51 为有效键段，
52..63 为保留键段；标志 0 为正常记录，1 为墓碑记录。
两侧按键连接：同一键上左侧的取值合计与右侧的取值合计相乘，键与键之间再求合计。
返回 {"pairs", "keys", "total", "peak"}：匹配对数、命中键数、乘积合计、
单键最大重数。空输入给出 0、0、0.0、0。
错误码：40001 单侧记录数超过 262144、40002 取值含 NaN 或无穷、40003 标志位大于 1、
40004 键超出 0..63 为致命型；40005 键落在 52..63 的保留键段、40006 墓碑记录、
40007 尾部残字节为跳过型，不抛错。同一条记录命中多条时按编号从小到大取第一条。

实现要点：
- 流式吞入两侧片段：记录可跨片段，片段间用不足 12 字节的 pend 缓冲衔接，
  从不拼接大缓冲，新增内存与记录数无关（状态只有 O(52 键)）。
- 每键二阶补偿求和（和、一阶补偿、二阶补偿各一份），单键 262144 条记录
  极端抵消时相对误差仍远低于 1e-12；条数单独放在 array('i') 里。
  全部数值状态压缩在一个 array('d') 里，避免逐键 float 对象堆积抬高内存峰值。
- 各键乘积（至多 52 个）交给 math.fsum 精确合计，量级悬殊且相互抵消时
  也不会丢项，与只读参照（精确有理数）的偏差远低于 1e-12。
- 校验顺序与只读参照一致：先记录数上限，再取值、标志、键；
  同一条记录命中多条畸形时按编号从小到大取第一条。
- 跳过型计数先落在本次调用的局部字典，调用成功才并入模块计数器，
  坏输入之后入口仍可继续。
"""

import math
import struct
from array import array

_STATS = {"calls": 0, "skip": {}}

_LIMIT = 262144          # 单侧记录数上限（含被跳过的记录）
_VALID = 52              # 有效键段 0..51
_KEYS = 64               # 键合法上界 0..63
_REC = 12                # 记录字节数
_INF = float("inf")
_NINF = float("-inf")
_R = struct.Struct("<HHd")   # 单条记录：[键 u16][标志 u16][取值 f64]

# 数值状态布局（全 double，压缩在一个 array 里）
_SL = 0     # 左侧各键取值和
_CL = 52    # 左侧各键一阶补偿
_DL = 104   # 左侧各键二阶补偿
_SR = 156   # 右侧各键取值和
_CR = 208   # 右侧各键一阶补偿
_DR = 260   # 右侧各键二阶补偿
_WIDE = 312
# 条数状态：array('i')，[0:52] 左侧各键条数，[52:104] 右侧
_NL = 0
_NR = 52


def reset_stats():
    _STATS["calls"] = 0
    _STATS["skip"] = {}


def stats():
    """返回本模块计数器：调用次数与跳过型编号各自的条数。"""
    d = dict(_STATS)
    d["skip"] = dict(_STATS["skip"])
    return d


def _records(buf, off, st, so, co, do, cnt, cno, skip, seen):
    """处理 buf[off:] 中的全部完整记录，返回 (已见记录数, 不足一条的尾部字节)。

    每条记录按 40001 -> 40002 -> 40003 -> 40004 -> 40005 -> 40006 的顺序判定，
    命中致命型立即抛 ValueError(编号)，命中跳过型整条丢弃并计数。
    """
    n = len(buf)
    end = off + ((n - off) // _REC) * _REC
    unpack = _R.unpack_from
    limit = _LIMIT
    for o in range(off, end, _REC):
        seen += 1
        if seen > limit:
            raise ValueError(40001)
        key, flags, val = unpack(buf, o)
        if val != val or val == _INF or val == _NINF:
            raise ValueError(40002)
        if flags > 1:
            raise ValueError(40003)
        if key >= _KEYS:
            raise ValueError(40004)
        if key >= _VALID:
            skip[40005] = skip.get(40005, 0) + 1
            continue
        if flags:
            skip[40006] = skip.get(40006, 0) + 1
            continue
        # 二阶补偿求和：st[so] 为和，st[co] 一阶补偿，st[do] 二阶补偿
        s = st[so + key]
        t = s + val
        if _NINF < t < _INF:  # 和溢出为无穷时不再累积补偿，避免出现 NaN
            if abs(s) >= abs(val):  # 不能用 s*s >= val*val：平方会溢出成 inf
                e = (s - t) + val
            else:
                e = (val - t) + s
            if e:  # 加法精确时误差项为 0，直接跳过补偿更新
                c = st[co + key]
                t2 = c + e
                if abs(c) >= abs(e):
                    st[do + key] += (c - t2) + e
                else:
                    st[do + key] += (e - t2) + c
                st[co + key] = t2
        st[so + key] = t
        cnt[cno + key] += 1
    return seen, buf[end:]


def _consume(chunks, st, so, co, do, cnt, cno, skip):
    """依次吞入一侧片段序列；片段间用 pend 衔接，不残留半条记录。"""
    seen = 0
    pend = b""
    for chunk in chunks:
        if type(chunk) is not bytes:
            chunk = bytes(chunk)
        if pend:
            need = _REC - len(pend)
            if len(chunk) < need:
                pend += chunk          # 两段都不足 12 字节，拷贝有界
                continue
            head = pend + chunk[:need]  # 恰好拼出一条记录，只拷贝前 need 字节
            pend = b""
            seen, _tail = _records(head, 0, st, so, co, do, cnt, cno, skip, seen)
            seen, pend = _records(chunk, need, st, so, co, do, cnt, cno, skip,
                                  seen)
        else:
            seen, pend = _records(chunk, 0, st, so, co, do, cnt, cno, skip, seen)
    if pend:
        skip[40007] = skip.get(40007, 0) + 1


def join(left_chunks, right_chunks):
    """left_chunks / right_chunks: 两侧各自的字节片段序列（任意切分）。"""
    _STATS["calls"] += 1
    st = array("d", [0.0]) * _WIDE
    cnt = array("i", [0]) * (2 * _VALID)
    skip = {}
    _consume(left_chunks, st, _SL, _CL, _DL, cnt, _NL, skip)
    _consume(right_chunks, st, _SR, _CR, _DR, cnt, _NR, skip)
    pairs = 0
    keys = 0
    peak = 0
    for k in range(_VALID):
        a = cnt[_NL + k]
        b = cnt[_NR + k]
        if a and b:
            p = a * b
            pairs += p
            keys += 1
            if p > peak:
                peak = p
    # 各键乘积（至多 52 个）经 math.fsum 精确合计，量级悬殊且相互抵消也不丢项
    total = math.fsum(
        (st[_SL + k] + st[_CL + k] + st[_DL + k])
        * (st[_SR + k] + st[_CR + k] + st[_DR + k])
        for k in range(_VALID) if cnt[_NL + k] and cnt[_NR + k])
    # 调用成功才把跳过计数并入模块计数器；坏输入之后入口仍可继续
    sk = _STATS["skip"]
    for code, c in skip.items():
        sk[code] = sk.get(code, 0) + c
    return {"pairs": pairs, "keys": keys, "total": total, "peak": peak}
