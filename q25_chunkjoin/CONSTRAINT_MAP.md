# 约束核对表：q25_chunkjoin

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 八类两侧形态在四种重新切块下四项输出逐位相同 | `core/core.py` `_consume`（pend 衔接跨片段记录，不残留半条）、`_records`（与切块方式无关的逐条判定） | `check.py` 第一节：8 类形态 × whole/byte/record/random 四种重切 | `cd q25_chunkjoin && python3.12 check.py` → 末行 `OK chunkjoin`（第一节全部通过，未打印 FAIL） |
| C2 | 跨块重复键的重数按两侧条数相乘，与逐对枚举参照一致 | `core/core.py` `join` 聚合段 `p = a * b`（`cnt` 为每键两侧条数） | `check.py` 第三节「跨块重数」：`pairs == 7*4+2`、`peak == 28` | 同上 → `OK chunkjoin`；`python3.12 bench.py` → `case=dup records=70 ... pairs=1200 keys=1 total=169650 peak=1200` |
| C3 | 与只读参照逐项一致，乘积合计相对误差 ≤1e-12（含 1e150 与近抵消） | `core/core.py` `_records` 内二阶补偿求和（和/一阶/二阶补偿）、`join` 内 `math.fsum` 精确合计各键乘积 | `check.py` 第四节（numeric/1e16/近抵消）与第八节 verify；另做 2000 组随机病态取值差分 | `OK chunkjoin`；差分脚本输出 `testable: 1933, failed: 0, ref-inconsistent(跳过): 67, worst rel diff vs 两条参照 = 5.778e-16`；单键 26 万条极端抵消压测 `CANCEL n=262144 core=26214.200000000001 exact=26214.200000000001 rel=0.00e+00` |
| C4 | 七类畸形逐类唯一编号：致命型终止、跳过型整条丢弃并计入跳过计数 | `core/core.py` `_records` 按 40001→40002→40003→40004→40005→40006 顺序判定；`_consume` 末尾 40007 | `check.py` 第五节（六组致命畸形 × 三种切分）、第六节（跳过计数 `{40005:1, 40006:1, 40007:1}`） | `OK chunkjoin`；边界自测 `LIMIT 262145 -> ValueError(40001)`、`LIMIT 262144 ok, pairs=0` |
| C5 | 4 KB / 1 MB / 4 MB 三档新增内存峰值 ≤4 KB 且不随记录数增长 | `core/core.py`：状态仅一个 312 元 `array('d')` + 一个 104 元 `array('i')` + <12 字节 pend，从不拼接大缓冲 | `check.py` 第七节（tracemalloc 峰值 ≤4096） | `OK chunkjoin`；自测（与 check 同法）`MEM(warm) 4KB n=128 peak=3656`、`MEM(warm) 1MB n=43690 peak=3808`、`MEM(warm) 4MB n=174762 peak=3784`；冷态首次调用 `MEM(cold, first call) 4KB tier peak=3776` |
| C6 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍每条耗时上升 ≤10%；8 线程并发一致 | `core/core.py` `_records` 热循环（单次 `struct.unpack_from` + 分支判定，`if e:` 精确加法走快路径） | `check.py` 第八节（交错计时取最小）、第九节（8 线程 Barrier 并发） | `OK chunkjoin`；自测 `ACCEL witness=50.840 ms core=0.849 ms ratio=59.9`、`SCALE small=172.7 ns/rec big=168.5 ns/rec rise=-2.46%`；`python3.12 bench.py` → `bulk records=16384 records_per_s=3451524` |
| C7 | 错误编号精确匹配且坏输入之后仍可继续 | `core/core.py`：`raise ValueError(编号)`（编号在 `e.args[0]`）；跳过计数先存局部 `skip`，`join` 成功才并入 `_STATS`，调用状态全部局部化 | `check.py` 第五节末「坏记录之后复算」、第六节 | `OK chunkjoin`；自测 `fatal code: 40002` → `stats after fatal: {'calls': 1, 'skip': {}}` → `after fatal, join ok: {'pairs': 1, 'keys': 1, 'total': 6.0, 'peak': 1} stats: {'calls': 2, 'skip': {40005: 1, 40006: 1, 40007: 1}}` |

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。
- 验收命令：`cd q25_chunkjoin && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。

## 备注

- witness 为 Python 3.12 marshal 字节码，验收须用 `python3.12 check.py`（本机 `python` 即 3.12.16）。
- 差分测试中「ref-inconsistent」指同一输入上 `check.exact`（fsum）与 witness（Fraction）两条参照
  自身偏差已超 1e-12（乘积溢出 float 或乘积级灾难抵消），任何实现都无法同时满足，不属于可测输入。
