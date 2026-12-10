# 约束核对表：q25_gradacc

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 五种重新切段方式下五项输出彼此一致，作废段整段不计入 | `core/core.py`：`accumulate` 第一趟只保留标量（n/max_abs），第二趟 `_live_values` 全流 fsum，第三趟 `_live_segments` 逐段 `_seg_squared_dev`；跳过型在 `tag` 分支整段 `continue` | `check.py` 第一节（8 类 × 五种切法）、第三节；`evidence.py` C1 | `python evidence.py` → `case=uniform n=4098 五切法互差=0.00e+00 …`；8 类全部 ≤1.29e-16；作废段见 C7 `skip={40006: 2}` |
| C2 | 与只读参照逐项相对误差 ≤1e-12（含 1e±150 尺度、1e16 近抵消与次正规） | `core/core.py`：`total = math.fsum(_live_values(...))`、`math.sumprod` 扩展精度求 Σ(x-mean)² | `check.py` 第四/五节、`both()`；`evidence.py` C2 | `python evidence.py` → `[C2] … vs精确参照=1.45e-16 …`（最大 1.45e-16，阈值 1e-12） |
| C3 | 空输入与零长段返回全零，不报错 | `core/core.py`：`size == 0` 跳过；`n == 0` 时返回全零字典 | `check.py` 第二节；`evidence.py` C3 | `python evidence.py` → `[] -> {'n': 0, 'sum': 0.0, 'mean': 0.0, 'm2': 0.0, 'max_abs': 0.0}` |
| C4 | 4 KB / 1 MB / 4 MB 三档新增内存峰值 ≤4 KB 且不随规模增长 | `core/core.py`：三趟均为生成器逐段推进，段间只留标量，不物化取值、不复制 | `check.py` 第六节（`tracemalloc` 峰值）；`evidence.py` C4 | `python evidence.py` → `values=512 peak=1464`、`values=131072 peak=1464`、`values=524288 peak=1724`（均 < 4096） |
| C5 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍每取值耗时上升 ≤10% | `core/core.py`：整段 `memoryview.cast("d")` 零拷贝 + `math.fsum`/`math.sumprod` C 级内循环 | `check.py` 第七节（`best_pair`/`per_unit_pair`）；`evidence.py` C5 | `python evidence.py` → `吞吐倍数=30.0x`；`每取值 small=70.5 ns big=72.7 ns 涨幅=3.0%` |
| C6 | 8 线程并发结果与单线程逐项一致 | `core/core.py`：状态只在调用栈局部，唯一共享写是 `_STATS` 计数器（`+=` 与 `dict.get` 组合，GIL 下为原子读改写），不影响五项输出 | `check.py` 第八节；`evidence.py` C6 | `python evidence.py` → `threads=8 errors=[] 并发后与单线程逐项相同=True` |
| C7 | 错误编号精确匹配且坏输入之后仍可继续 | `core/core.py`：`accumulate` 第一趟按编号升序逐条 `raise ValueError(code)`（40001→40002→40003→40004→40005→40007），`tag` 分支计 40006 并 `continue` | `check.py` 第五节；`evidence.py` C7 | `python evidence.py` → `want=40001 -> ValueError(40001) MATCH` … `want=40007 -> ValueError(40007) MATCH`；`坏输入后复算: {'n': 3, 'sum': 6.0, …}` |

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。
- 验收命令：`cd q25_gradacc && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。
