"""标签流的流式解析（现象：按网络分片切开后帧数时多时少，切点落在字段中间还丢事件）。

一帧是 [宽度字节 w][w-1 个零填充][w 字节长度][载荷]；宽度字节取 1/2/4，
表示长度字段的字节宽度。载荷是 [键 u32 LE][取值 f64 LE][标签字节]。
返回 {"frames", "by_width", "tag_bytes", "tag_digest", "value_sum"}：帧数、
三个宽度各自的帧数、标签字节总数、各帧标签字节 crc32 的异或、取值之和。
错误码：40001 宽度字节不属于 1/2/4、40002 填充字节非零、40003 长度小于 12 或
大于 2048、40004 取值含 NaN 或无穷，以上为致命型；40005 键超出 0..1048575、
40006 标签字节含零为跳过型，整帧作废不抛错。同一帧命中多条时按编号从小到大取第一条。
输入结束时不足一帧的尾部字节直接丢弃，不报错。

实现要点
--------
* ``parse(chunks)`` 每次调用新建一个 :class:`StreamParser`，同一实例在所有片段间
  连续推进；跨片段只保留当前这一帧的残字节（帧最长 8 + 2048 = 2056 字节），
  不缓存历史、不复制整段输入，暂存峰值与输入规模无关。
* 帧内扫描全部走 ``bytes``/``bytearray`` 的 C 级索引、``struct.unpack_from`` 与
  ``zlib.crc32``/``find``，没有逐字节 Python 状态循环。
* ``value_sum`` 按只读参照的 Neumaier 补偿求和逐帧同序累加（``total``/``comp``，
  返回 ``total + comp``），与参照逐位一致且满足高精度要求。
"""

import struct
import threading
import zlib

_MIN_LEN = 12
_MAX_LEN = 2048
_MAX_KEY = 1 << 20  # 1048576，键合法区间 0..1048575

ERR_WIDTH = 40001
ERR_PADDING = 40002
ERR_LENGTH = 40003
ERR_VALUE = 40004
ERR_KEY = 40005
ERR_TAG_ZERO = 40006

_FATAL_CODES = (ERR_WIDTH, ERR_PADDING, ERR_LENGTH, ERR_VALUE)

_UNPACK_D = struct.Struct("<d").unpack_from
_UNPACK_I = struct.Struct("<I").unpack_from
_FROM_BYTES = int.from_bytes
_CRC32 = zlib.crc32
_INF = float("inf")
_NINF = float("-inf")
_ZERO = b"\x00"

_STATS = {"bytes": 0, "staging": 0, "frames": 0, "skip": {}}
_STATS_LOCK = threading.Lock()

__all__ = ("parse", "reset_stats", "stats", "StreamParser",
           "ERR_WIDTH", "ERR_PADDING", "ERR_LENGTH", "ERR_VALUE",
           "ERR_KEY", "ERR_TAG_ZERO")


def reset_stats():
    """清空本模块计数器（已消费字节、暂存峰值、帧数、跳过计数）。"""
    with _STATS_LOCK:
        _STATS["bytes"] = 0
        _STATS["staging"] = 0
        _STATS["frames"] = 0
        _STATS["skip"] = {}


def stats():
    """返回本模块计数器：已消费字节数、暂存峰值字节数、帧数与跳过计数。"""
    with _STATS_LOCK:
        return {
            "bytes": _STATS["bytes"],
            "staging": _STATS["staging"],
            "frames": _STATS["frames"],
            "skip": dict(_STATS["skip"]),
        }


def _publish(parser):
    """把一次 parse 的局部计数并入模块计数器（线程安全）。"""
    with _STATS_LOCK:
        _STATS["bytes"] += parser.nbytes
        if parser.staging_peak > _STATS["staging"]:
            _STATS["staging"] = parser.staging_peak
        _STATS["frames"] += parser.frames
        skip = _STATS["skip"]
        for code, count in parser.skip.items():
            skip[code] = skip.get(code, 0) + count


class StreamParser:
    """单条标签流的有状态流式解析器。

    用法::

        p = StreamParser()
        for chunk in chunks:
            p.feed(chunk)      # 任意切分；致命错误抛 ValueError(4000x)
        result = p.result()

    致命错误（40001..40004）终止当前流：``feed`` 之后再次调用会抛出同一编号，
    调用 :meth:`reset` 即可在同一实例上开始新流。跳过型错误（40005/40006）只
    作废当前整帧，解析自动继续。每个 :func:`parse` 调用内部使用独立实例，
    因此多线程并发调用 :func:`parse` 结果互不影响。
    """

    __slots__ = ("frames", "c1", "c2", "c4", "tag_bytes", "digest",
                 "total", "comp", "skip", "nbytes", "staging_peak",
                 "stage", "fatal", "mw", "mh", "mln", "mtotal")

    def __init__(self):
        self.reset()

    def reset(self):
        """复位到一条全新空流的初始状态。"""
        self.frames = 0
        self.c1 = 0
        self.c2 = 0
        self.c4 = 0
        self.tag_bytes = 0
        self.digest = 0
        # Neumaier 补偿求和（与只读参照同序、同分支）。
        self.total = 0.0
        self.comp = 0.0
        self.skip = {}
        self.nbytes = 0
        self.staging_peak = 0
        # 跨片段暂存：只放当前未完成帧的原始字节，长度恒 <= 2056。
        self.stage = bytearray()
        self.fatal = 0
        # 当前暂存帧已解析出的头部信息（mtotal==0 表示头部尚未解析）。
        self.mw = 0
        self.mh = 0
        self.mln = 0
        self.mtotal = 0
        return self

    def result(self):
        """返回当前已接受帧的汇总字典。"""
        return {
            "frames": self.frames,
            "by_width": [self.c1, self.c2, self.c4],
            "tag_bytes": self.tag_bytes,
            "tag_digest": self.digest & 0xFFFFFFFF,
            "value_sum": self.total + self.comp,
        }

    def feed(self, chunk):
        """喂入一个任意大小的字节片段（可为空、可为 bytearray）。"""
        if self.fatal:
            raise ValueError(self.fatal)
        if not isinstance(chunk, (bytes, bytearray)):
            # 其余 bytes-like（如 memoryview / array）统一为 bytes；
            # 验收路径全部传入 bytes，此分支仅为直接调用方的健壮性。
            chunk = bytes(chunk)
        n = len(chunk)
        self.nbytes += n
        if n == 0:
            return self
        stage = self.stage
        if not stage:
            self._scan(chunk, 0)
        else:
            self._continue(chunk, n, stage)
        return self

    # -- 内部状态机 -------------------------------------------------------

    def _fail(self, code):
        self.fatal = code
        raise ValueError(code)

    def _note_stage(self, stage):
        length = len(stage)
        if length > self.staging_peak:
            self.staging_peak = length

    def _park(self, data, start, n):
        """把 data[start:n] 这段未完成帧尾部收进暂存。"""
        self.stage = bytearray(data[start:n])
        self.mtotal = 0  # 新停车帧的头部需在下次 _continue 时重新解析
        self._note_stage(self.stage)

    def _scan(self, data, i):
        """扫描 data[i:] 这段连续区域；帧完整则就地处理，残帧停车。"""
        n = len(data)
        while i < n:
            w = data[i]
            if w != 1 and w != 2 and w != 4:
                self._fail(ERR_WIDTH)
            hs = w + w  # 宽度字节 + (w-1) 填充 + w 长度字节
            header_end = i + hs
            if header_end > n:
                # 头部都未到齐：切点落在宽度/填充/长度字段中间。
                self._park(data, i, n)
                return

            if w == 2:
                if data[i + 1]:
                    self._fail(ERR_PADDING)
            elif w == 4:
                if data[i + 1] or data[i + 2] or data[i + 3]:
                    self._fail(ERR_PADDING)
            # w == 1 时没有填充字节。

            ln = _FROM_BYTES(data[i + w:header_end], "little")
            if ln < _MIN_LEN or ln > _MAX_LEN:
                self._fail(ERR_LENGTH)

            frame_end = header_end + ln
            if frame_end > n:
                # 载荷未到齐：切点落在键/取值/标签中间。
                self._park(data, i, n)
                return

            self._accept(data, header_end, ln, w, frame_end)
            i = frame_end

    def _continue(self, data, n, stage):
        """stage 中已有上一片留下的当前帧前缀，用 data 补齐并处理。"""
        p = 0  # data 中已并入 stage 的字节数

        if self.mtotal:
            # 头部（宽度/填充/长度）已在之前的片段中校验并解析过，
            # 这里只补齐载荷到缓存帧长；逐字节切分也不再重复解析头部。
            total = self.mtotal
            if len(stage) < total:
                need = total - len(stage)
                if need > n:
                    stage.extend(data)
                    self._note_stage(stage)
                    return
                stage.extend(data[:need])
                p = need
                self._note_stage(stage)
            self._accept(stage, self.mh, self.mln, self.mw, total)
            stage.clear()
            self.mtotal = 0
            if p < n:
                # 本片剩余字节是后续完整帧，走连续快路径。
                self._scan(data, p)
            return

        # 头部尚未解析：先凑齐 hs = 2*w 个头部字节。
        w = stage[0]  # 停车时已校验过 w ∈ {1,2,4}
        hs = w + w

        if len(stage) < hs:
            need_header = hs - len(stage)
            if need_header > n:
                stage.extend(data)
                self._note_stage(stage)
                return
            stage.extend(data[:need_header])
            p = need_header
            self._note_stage(stage)
            # 此时头部恰好到齐（need_header == n 时本片也刚好耗尽）。

        if w == 2:
            if stage[1]:
                self._fail(ERR_PADDING)
        elif w == 4:
            if stage[1] or stage[2] or stage[3]:
                self._fail(ERR_PADDING)

        ln = _FROM_BYTES(stage[w:hs], "little")
        if ln < _MIN_LEN or ln > _MAX_LEN:
            self._fail(ERR_LENGTH)

        total = hs + ln
        # 缓存当前帧头信息，后续片段补齐载荷时直接使用。
        self.mw, self.mh, self.mln, self.mtotal = w, hs, ln, total

        if len(stage) < total:
            need_payload = total - len(stage)
            available = n - p
            if need_payload > available:
                stage.extend(data[p:])
                self._note_stage(stage)
                return
            stage.extend(data[p:p + need_payload])
            p += need_payload
            self._note_stage(stage)

        self._accept(stage, hs, ln, w, total)
        stage.clear()
        self.mtotal = 0

        if p < n:
            # 本片剩余字节是后续完整帧，走连续快路径。
            self._scan(data, p)

    def _accept(self, buf, h_end, ln, w, end):
        # h_end 是载荷起点的绝对偏移（帧在 buf 中从 0 或 off 开始时由调用方算好）。
        val = _UNPACK_D(buf, h_end + 4)[0]
        if val != val or val == _INF or val == _NINF:
            self._fail(ERR_VALUE)

        key = _UNPACK_I(buf, h_end)[0]
        tag_start = h_end + 12

        if key >= _MAX_KEY:
            self.skip[ERR_KEY] = self.skip.get(ERR_KEY, 0) + 1
            return
        if buf.find(_ZERO, tag_start, end) >= 0:
            self.skip[ERR_TAG_ZERO] = self.skip.get(ERR_TAG_ZERO, 0) + 1
            return

        self.frames += 1
        if w == 1:
            self.c1 += 1
        elif w == 2:
            self.c2 += 1
        else:
            self.c4 += 1

        self.tag_bytes += ln - _MIN_LEN
        # memoryview 切片零拷贝传给 crc32（标签最长 2036 字节）。
        self.digest ^= _CRC32(memoryview(buf)[tag_start:end])

        # Neumaier 补偿求和，运算顺序与只读参照逐字一致。
        total = self.total
        summed = total + val
        if abs(total) >= abs(val):
            self.comp += (total - summed) + val
        else:
            self.comp += (val - summed) + total
        self.total = summed


def parse(chunks):
    """解析任意可迭代的字节片段流，返回汇总字典。

    chunks 可为列表 / 生成器 / 元组，每片可为空；同一调用内跨片段连续推进，
    跨片段只暂存当前一帧。致命错误抛 ``ValueError(40001..40004)``，
    跳过型帧（40005/40006）整帧作废并继续。输入结束时不足一帧的尾部丢弃。
    """
    parser = StreamParser()
    try:
        for chunk in chunks:
            parser.feed(chunk)
    finally:
        _publish(parser)
    return parser.result()
