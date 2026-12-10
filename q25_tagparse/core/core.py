
"""标签流的流式解析（现象：按网络分片切开后帧数时多时少，切点落在字段中间还丢事件）。

一帧是 [宽度字节 w][w-1 个零填充][w 字节长度][载荷]；宽度字节取 1/2/4，
表示长度字段的字节宽度。载荷是 [键 u32 LE][取值 f64 LE][标签字节]。
返回 {"frames", "by_width", "tag_bytes", "tag_digest", "value_sum"}：帧数、
三个宽度各自的帧数、标签字节总数、各帧标签字节 crc32 的异或、取值之和。
错误码：40001 宽度字节不属于 1/2/4、40002 填充字节非零、40003 长度小于 12 或
大于 2048、40004 取值含 NaN 或无穷，以上为致命型；40005 键超出 0..1048575、
40006 标签字节含零为跳过型，整帧作废不抛错。同一帧命中多条时按编号从小到大取第一条。
输入结束时不足一帧的尾部字节直接丢弃，不报错。
"""

_STATS = {"bytes": 0, "staging": 0, "frames": 0, "skip": {}}


def reset_stats():
    _STATS["bytes"] = 0
    _STATS["staging"] = 0
    _STATS["frames"] = 0
    _STATS["skip"] = {}


def stats():
    """返回本模块计数器：已消费字节数、暂存峰值字节数、帧数与跳过计数。"""
    d = dict(_STATS)
    d["skip"] = dict(_STATS["skip"])
    return d


def parse(chunks):
    """chunks: 可迭代的字节片段（任意切分，每片可为空）。"""
    raise NotImplementedError
