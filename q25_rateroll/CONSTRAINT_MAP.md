# 约束核对表：q25_rateroll

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

实现入口：`core/core.py` 的 `rollup(chunks)`（`core/__init__.py` 导出）。
原始测量行由 `python evidence.py` 打印（只读测量，复用 `check.py` 的 `exact` /
`best_pair` / `per_unit_pair` 与阈值，不修改 `check.py`）。

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 四种切法重放下样本数、窗口数、窗口计数摘要逐位相同 | `core/core.py:81-90,124-126`（每窗口结算一次：`close_window` 算 `crc32(pack("<QI", win, cnt))`，与切点无关）；`core/core.py:148-175`（carry 跨片段补齐 16 字节记录，并用 `iter_unpack` 批量解包） | `check.py` 第一节（六类流 × whole/byte/record/random×3）；`evidence.py:c1` | `python evidence.py`：<br>`C1 OK case=markers split=whole/0 samples=300 windows=11 digest=2682920209`<br>`C1 OK case=markers split=byte/0 samples=300 windows=11 digest=2682920209`<br>`C1 OK case=markers split=record/0 samples=300 windows=11 digest=2682920209`<br>`C1 OK case=markers split=random/1000 samples=300 windows=11 digest=2682920209`<br>`C1 OK case=markers distinct_outputs=1` |
| C2 | 边界归属只按 tick 所属窗口判定，短流枚举全部两个切点结果一致 | `core/core.py:122-130`（`w = tick >> _WSHIFT`，唯一判据；无“跨片段补窗”逻辑） | `check.py` 第三节（tiny 全部 `(i,j)` 切点）；`evidence.py:c2` | `python evidence.py`：<br>`C2 OK byte_pairs=1225 mismatches=0`<br>`C2 OK case=boundary whole==byte windows=400 digest=313896942`<br>`C2 OK case=jitter whole==byte windows=201 digest=763193473`<br>`C2 OK case=gaps whole==byte windows=120 digest=3130208369` |
| C3 | 与只读参照逐项一致，取值合计与单窗最大合计相对误差 ≤1e-12 | `core/core.py:48-60`（`_merge_expansion`：Shewchuk 精确展开合并）；`core/core.py:81-90`（窗口结算把整份展开逐项并入总合计，无二次舍入）；`core/core.py:114-145`（窗口内逐样本精确累加：`partials` 保持非重叠非相邻） | `check.py` 第一/四节（`exact` 与 `witness` 双参照）；`evidence.py:c3` | `python evidence.py`：<br>`C3 OK case=numeric total_rel_exact=0.000e+00 max_rel_exact=0.000e+00 total_rel_witness=0.000e+00`<br>`C3 OK case=padded total_rel_exact=0.000e+00 max_rel_exact=0.000e+00 total_rel_witness=0.000e+00`<br>`C3 OK case=horizon total_rel_exact=0.000e+00 max_rel_exact=0.000e+00 total_rel_witness=0.000e+00`<br>`C3 OK mixed_total=4.9999999999999999e+149 fsum=4.9999999999999999e+149 rel=0.000e+00` |
| C4 | 七类畸形逐类唯一编号：致命型终止、跳过型整条丢弃并计入跳过计数 | `core/core.py:95-113`（kind/ring/pad/horizon 位测试 → 按 40001..40007 编号依次判定）；`core/core.py:114-121`（正常样本的 40003、40004 判定） | `check.py` 第五节；`evidence.py:c4` | `python evidence.py`：<br>`C4 OK fatal expected=40001 got=40001 parts=whole+byte`<br>`C4 OK fatal expected=40002 got=40002 parts=whole+byte`<br>`C4 OK fatal expected=40003 got=40003 parts=whole+byte`<br>`C4 OK fatal expected=40004 got=40004 parts=whole+byte`<br>`C4 OK skip=marker code=40005 skip_counters={40005: 1} samples=1`<br>`C4 OK skip=pad code=40006 skip_counters={40006: 1} samples=1`<br>`C4 OK skip=horizon code=40007 skip_counters={40007: 1} samples=1` |
| C5 | 4 KB / 1 MB / 4 MB 三档新增内存峰值 ≤4 KB 且不随规模增长 | `core/core.py:63-80`（状态只有 last/win/cnt/两份展开/digest 标量，无按窗口表）；`core/core.py:148-175`（片段用 `memoryview` 切片，carry ≤15 字节） | `check.py` 第七节（`peak_of` + `tracemalloc`）；`evidence.py:c5` | `python evidence.py`：<br>`C5 OK size=4KB peak=1332 bytes limit=4096`<br>`C5 OK size=1MB peak=1492 bytes limit=4096`<br>`C5 OK size=4MB peak=1492 bytes limit=4096` |
| C6 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍每样本耗时上升 ≤10%；8 线程并发一致 | `core/core.py:148-175`（`struct.Struct.iter_unpack` 原生批量解包 + memoryview 零拷贝切片）；`core/core.py:114-145`（热点循环只做位测试与精确累加，跳过计数才取锁） | `check.py` 第八/九节；`evidence.py:c6` | `python evidence.py`：<br>`C6 OK throughput witness=15.404ms core=0.182ms ratio=84.68x threshold=20x`<br>`C6 OK per_sample 164.0ns -> 163.5ns delta=-0.33% limit=+10%`<br>`C6 OK threads=8 errors=0` |
| C7 | 错误编号精确匹配且坏输入之后仍可继续 | `core/core.py:95-121`（`raise ValueError(<编号>)`，编号即 `args[0]`）；`core/core.py:63-80`（全部状态是 `rollup` 局部变量，异常不残留、不污染模块计数器） | `check.py` 第五节末与第十节；`evidence.py:c7` | `python evidence.py`：<br>`C7 OK after_fatal_code=40004 samples=600 windows=19 digest=390193603`<br>`C7 OK codes=[40001, 40001, 40002, 40002, 40003, 40003, 40004, 40004]` |

验收命令与原始行：

```
$ cd q25_rateroll && python check.py
...
long samples=20000 samples_per_s=3106638
done
OK rateroll
```

```
$ cd q25_rateroll && python bench.py
case=uniform samples=4096 counted=4096 windows=2001 skip={} ms=... total=42.022894187904157 max=4.8208754171255777
...
long samples=20000 samples_per_s=... 
done
```

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。
  （实现只用 `math` / `struct` / `threading` / `zlib`。）
- 验收命令：`cd q25_rateroll && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。
