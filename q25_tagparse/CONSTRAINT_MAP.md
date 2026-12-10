# 约束核对表：q25_tagparse

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

实现交付物：`core/core.py`（`parse(chunks)` + `reset_stats()` + `stats()` +
`StreamParser` 实例 API，仅用标准库 `struct`/`zlib`/`threading`）。
`check.py`、`cases.py`、`witness.py`、`bench.py` 均未改动（`git diff` 对这四个文件为 0 行）。

## 逐条核对

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 三种宽度及混排流在整块 / 逐字节 / 两字节 / 随机 1000 组切分下逐项一致 | `core/core.py:328` `parse()` 每次新建 `StreamParser` 跨片连续推进；`core/core.py:145` `feed()` 分派；`core/core.py:181` `_scan()` 连续快路径；`core/core.py:216` `_continue()` 跨片补齐并缓存帧头；`core/core.py:306-312` 按 w 分计 c1/c2/c4 | `check.py:193-203`：`w1/w2/w4/mixed × whole/byte/pairs/random(seed=2,5,23,1000)`，每例同时比对 `exact()` 与 `witness.parse()`；另加独立差分 71926 项断言（公开 12 个 case × 5 种子 × 全模式/定长切分） | `cd q25_tagparse && python check.py` → 退出码 0，末行 `OK tagparse`（连续 3 次 `check_rep1..3.txt` 均 `exit=0 / OK tagparse`；文档命令 `python check.py` 同样 exit=0）。独立套件：`python3 /tmp/tagparse_work/diff_test.py` → `==== 71926 checks, 0 failures ====` / `ALL DIFF TESTS PASSED` |
| C2 | 短流枚举全部两个切点（宽度、填充、长度、取值、标签中间）结果一致 | 切点落在任意字段：`core/core.py:176-179` `_park()` 收残帧；`core/core.py:216-287` `_continue()` 先凑齐 `hs=2w` 头、校验填充/长度，再按 `mtotal` 缓存补齐载荷；任意三片段 `[raw[:i], raw[i:j], raw[j:]]` 走同一状态机 | `check.py:212-218`：`cases.stream("tiny",19)`（59 字节）枚举 `i∈0..59, j∈i..59` 共 630 组两切点；独立套件另造 24 组 ≤160B 随机短流逐一枚举全部 `(i,j)` | `python check.py` → `OK tagparse`（该节无单独打印，失败即 `FAIL 切点(i,j)` 并 `sys.exit(1)`）。独立套件原始行：`[2] 短流枚举全部两切点（24 组随机短流）` / `done`，汇总 `71926 checks, 0 failures` |
| C3 | 与只读参照逐项一致：标签摘要与字节数精确相等，取值之和相对误差 ≤1e-12 | `core/core.py:290-325` `_accept()`：`struct.Struct("<d")` 取取值（`:292`）、`u32` 键（`:296`）、`buf.find(b"\x00",…)` 查零（`:302`）、`tag_bytes += ln-12`（`:314`）、`zlib.crc32(memoryview(tag))` 异或（`:316`）；`value_sum` 按 witness 字节码同款 Neumaier 补偿同序累加（`:318-325`，返回 `total+comp` 见 `:137`） | `check.py:91-139` `exact()`（`math.fsum` 高精度第二参照）；`check.py:142-157` `verify()` 用 `REL=1e-12`（`:18`）；`check.py:174-184` `both()`；`check.py:220-224` numeric/resv；`check.py:202-203`、`:283` 与 `witness.parse` 逐项比对 | `python check.py` → `OK tagparse`。`python bench.py` 原始行：`case=numeric bytes=195 frames=9 staging=0 skip={} ms=0.009 sum=4.9999999999999999e+149 by_width=[3, 3, 3]`（极端尺度/次正规值）。独立差分中我方 `value_sum` 与 witness Neumaier 结果**逐位相等**（`sum bit-exact vs witness` 断言 0 失败），对 `exact` fsum 误差远小于 1e-12 |
| C4 | 尾部残帧按前缀丢弃不报错，已消费字节数与帧计数自报一致 | 残帧停车后 EOF 直接出结果：`core/core.py:202-208`（`frame_end>n` → `_park` 返回，不报错）；`parse()` 结束 `return parser.result()`（`:341`），`stage` 随实例释放。已消费字节：`feed` 中 `self.nbytes += n`（`:149`，空片也计 0），`_publish()` 并入 `_STATS["bytes"]`（`:76-85`）；帧计数 `result()`（`:130-138`）与 `stats()`（`:65-73`）同源 | `check.py:254-256` 对 mixed/21 的 9 个前缀切（含 0、1、2、5、11、13、17、len-1、len）比对 `exact(raw[:cut])`；`check.py:270-271` 断言 `stats()["bytes"]==len(blob)`；`check.py:183-184` 断言自报帧数 | `python3 /tmp/tagparse_work/measure_map.py`（复用 `check.peak_of`/负载）原始行：`C5 4KB: … consumed=724 frames=30`、`C5 1MB: … consumed=1040384 frames=1024`、`C5 4MB: … consumed=4194304 frames=4072`，均与输入长度相等；`python check.py` → `OK tagparse`（截断节失败会打印 `FAIL 截断%d`） |
| C5 | 4 KB / 1 MB / 4 MB 三档新增内存峰值与暂存峰值 ≤4 KB | 帧长上界 `hs(≤8)+ln(≤2048)=2056`（常量 `:22-24`）；暂存 `stage` 只持有当前一帧残字节（`_park :176-179`、`_continue :271-284`），不拷贝整段输入；标签 CRC 用 `memoryview` 零拷贝切片（`:315-316`）；暂存高水位 `_note_stage :170-174` 写入 `staging_peak` 并由 `stats()` 上报 | `check.py:19` `MEM_MAX=4096`；`check.py:73-79` `peak_of()` 用 `tracemalloc` 测单次调用新增峰值；`check.py:258-272` 三档断言 `peak<=4096`、`staging<=4096`、字节数一致并比对结果 | `measure_map.py` 原始行（check 同款 `peak_of`）：`C5 4KB: tracemalloc_new_peak=1084 B staging_peak=0 B`；`C5 1MB: tracemalloc_new_peak=1176 B staging_peak=0 B`；`C5 4MB: tracemalloc_new_peak=1176 B staging_peak=144 B`。附加任意切分（diff_test `[7]`，4 MB）：`4MB/byte: peak=2205 staging=1030`、`4MB/random: peak=2941 staging=1030`、`4MB/pairs: peak=2152 staging=1030`、`4MB/size7: peak=2090 staging=1030`、`200KB/byte-generator: peak=2379 staging=1016`；全部 ≤4096，且暂存不随 4 MB 规模增长（恒 ≤2056） |
| C6 | 吞吐 ≥ 只读参照 20 倍；规模放大 10 倍每字节耗时上升 ≤10%；8 线程并发一致 | 热路径为 C 级索引/`struct.unpack_from`/`zlib.crc32`/`bytes.find`，无逐字节 Python 状态循环：`_scan :181-213`、`_accept :290-325`；每次 `parse` 独立 `StreamParser`（`:335`），无可变共享解析状态，模块计数器仅在结束时加锁发布（`:76-85`、`:339-340`） | `check.py:20` `ACCEL=20.0`、`:21` `DROP=0.10`；`check.py:29-46` `best_pair` 交错计时取最小；`check.py:274-287` 80×(1000B 标签,w2) 负载比 `witness.parse`；`check.py:51-68` `per_unit_pair` + `:288-293` 10 倍规模；`check.py:295-323` Barrier(8) 并发各 2 轮随机切分并 `verify`，`:322-323` 并发后复算 | `measure_map.py` 原始行（直接调用 `check.best_pair(reps=3)` / `check.per_unit_pair(reps=15)` 同款方法）：`C6 ratio: witness_best=30.7708 ms core_best=0.092561 ms ratio=332.4 (gate>=20)`；`C6 scale: small=0.70 ns/byte big=0.69 ns/byte rise=-2.05% (gate<=10%)`。`python bench.py` 原始行：`bulk bytes=1040384 frames=1024 bytes_per_s=1178885364`（约 1.18 GB/s）。`python check.py` → `OK tagparse`（第八/九节任一不达标会 `FAIL 吞吐只有…` / `FAIL 规模放大…` / `FAIL 并发不一致` 并 exit 1）；独立并发：`[9] 八线程并发` → `concurrency wall 0.00s errors=0` |
| C7 | 错误编号精确匹配（六类唯一编号）且坏输入之后入口仍可继续 | 编号常量 `core/core.py:31-36`；`_fail()` 置 `fatal` 并 `raise ValueError(code)`（`:161-163`）；校验按布局顺序即编号升序：宽度 `:186-187`/`:220-225`（40001）→ 填充 `:196-201`/`:257-262`（40002）→ 长度区间 `:203-205`/`:264-266`（40003，`12<=ln<=2048`）→ NaN/±Inf `:292-294`（40004）；跳过型键越界 `:299-301`（40005）、标签含零 `:302-304`（40006）整帧作废继续。每次 `parse` 新建实例（`:335`），致命流不污染后续调用；长驻实例可用 `reset()`（`:111-133`）重新开始 | `check.py:226-251`：10 个公开坏块（覆盖六类，含 `w=3/0/7`、两种非零填充、三档越界长度、NaN/+Inf/−Inf）各按 `[chunk]` 与逐字节两种喂法断言 `ValueError.args[0]==code`，随后 `check.py:251` 好流 byte 复算；独立套件 `diff_test.py [4]` 扩到 13 个坏块 × whole/byte/pairs/random 四种切分 + `StreamParser` 逐字节报错后 `reset()` 续好流 | `python check.py` → `OK tagparse`（错误码不符会 `FAIL 畸形帧错误码 … 期望 …` 并 exit 1）。独立套件原始行：`[4] 畸形矩阵 + 优先级 + 续流` / `done`，汇总 `71926 checks, 0 failures`（含“坏流后函数入口复算”“实例 reset 后续流”全部断言） |

## 约定

- 只允许使用 Python 标准库；本实现仅 `import struct, threading, zlib`（均为标准库），无第三方依赖。
- 验收命令：`cd q25_tagparse && python check.py`（桩必须失败、参考实现必须通过）。
  本交付实测：未实现桩时 `python3 check.py` 在 `check.py:200` 抛 `NotImplementedError`（基线已记录）；
  实现后 `python3 check.py` 与 `python check.py`（Python 3.12.16）均退出码 0 并打印 `OK tagparse`，
  连续重复 3 次结果一致。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。
- 补充差分脚本位于仓库外 `/tmp/tagparse_work/diff_test.py`（不改动仓库任何检查/测试文件），
  复用 `check.exact` 与 `witness.parse` 双参照，共 71926 项断言全部通过；
  测量脚本 `/tmp/tagparse_work/measure_map.py` 直接调用 `check.best_pair`/`check.per_unit_pair`/`check.peak_of`。

## 复现命令与原始输出摘录

```bash
cd /home/gyr/feedback/uid79572/q25_tagparse
python check.py            # 验收（功能+精度+资源+边界+性能+稳定性+bench）
python bench.py            # 指标
python3 /tmp/tagparse_work/diff_test.py   # 仓库外独立双参照差分（可选）
python3 /tmp/tagparse_work/measure_map.py # 用 check 自身计时/内存助手出 C5/C6 数字（可选）
```

`python check.py` 末次运行尾部原始行（`/tmp/tagparse_work/check_final.txt`）：

```text
case=w1 bytes=724 frames=30 staging=0 skip={} ms=0.025 sum=2.0047433096456588 by_width=[30, 0, 0]
case=w2 bytes=784 frames=30 staging=0 skip={} ms=0.022 sum=2.0047433096456588 by_width=[0, 30, 0]
case=w4 bytes=904 frames=30 staging=0 skip={} ms=0.021 sum=2.0047433096456588 by_width=[0, 0, 30]
case=mixed bytes=1260 frames=36 staging=0 skip={} ms=0.023 sum=-1.6227461289017799 by_width=[9, 18, 9]
case=sparse bytes=2114 frames=10 staging=0 skip={} ms=0.019 sum=1.233334542518844 by_width=[4, 3, 3]
case=numeric bytes=195 frames=9 staging=0 skip={} ms=0.009 sum=4.9999999999999999e+149 by_width=[3, 3, 3]
bulk bytes=1040384 frames=1024 bytes_per_s=1390917374
done
OK tagparse
```

`python bench.py` 独立运行原始行（`/tmp/tagparse_work/bench_final.txt`）：

```text
case=w1 bytes=724 frames=30 staging=0 skip={} ms=0.070 sum=2.0047433096456588 by_width=[30, 0, 0]
case=w2 bytes=784 frames=30 staging=0 skip={} ms=0.025 sum=2.0047433096456588 by_width=[0, 30, 0]
case=w4 bytes=904 frames=30 staging=0 skip={} ms=0.023 sum=2.0047433096456588 by_width=[0, 0, 30]
case=mixed bytes=1260 frames=36 staging=0 skip={} ms=0.034 sum=-1.6227461289017799 by_width=[9, 18, 9]
case=sparse bytes=2114 frames=10 staging=0 skip={} ms=0.013 sum=1.233334542518844 by_width=[4, 3, 3]
case=numeric bytes=195 frames=9 staging=0 skip={} ms=0.008 sum=4.9999999999999999e+149 by_width=[3, 3, 3]
bulk bytes=1040384 frames=1024 bytes_per_s=1178885364
done
```
