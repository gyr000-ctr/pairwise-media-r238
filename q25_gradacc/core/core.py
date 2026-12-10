
"""多段梯度累积（现象：段切得越细，回吐的均值与偏差平方和离整块一次算出的越远）。

一个段是 [个数 u32 LE][校验字 u32 LE][个数 个 8 字节本机小端双精度取值]；
校验字非零表示该段已作废，整段不参与统计。零字节段允许并直接忽略。
返回 {"n", "sum", "mean", "m2", "max_abs"}：取值个数、取值总和、均值（空输入取
0.0）、相对均值的偏差平方和、绝对值上界（空输入取 0.0）。
错误码：40001 段数超过 65536、40002 段字节数不足 8、40003 载荷字节数不是 8 的
倍数、40004 声明个数与载荷不符、40005 单段取值个数超过 262144、40007 取值含 NaN
或无穷；40006 校验字非零为跳过型，不抛错。同一段命中多条时按编号从小到大取第一条。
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


def accumulate(segments):
    """segments: 段序列（每段为 bytes/bytearray/memoryview）。

    返回 {"n", "sum", "mean", "m2", "max_abs"}；错误码见模块说明。
    """
    raise NotImplementedError
