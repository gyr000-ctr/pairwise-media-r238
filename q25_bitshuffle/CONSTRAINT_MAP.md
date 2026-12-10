# 约束核对表：q25_bitshuffle

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 1/2/4/8 字节四种元素宽度及混排、空帧、单元素、非 64 对齐尾块与现状实现逐项一致 | `src/lib.rs:406` `planes` → `src/lib.rs:313` `process_frame`（转置 `transpose8` 在 `src/lib.rs:293`） | `single_element_each_width`、`width_matrix_and_alignment`、`mixed_widths_in_one_stream`、`empty_input_and_empty_frame`、`all_ones_and_padding_bits_are_zero` | `cargo test --release --offline -q` → `test result: ok. 13 passed; 0 failed` |
| C2 | 同一份载荷上比现状实现快 20 倍以上 | `src/lib.rs:293` delta-swap 寄存器转置 + `src/lib.rs:331` 满块无边界检查热路径，替代 baseline 的逐位物化 | `speedup_over_baseline`（断言 `ratio >= 20.0`） | `cargo run --release --offline --bin bench -q` → `bitshuffle ratio=31.83x base_ms=10.281 cur_ms=0.323` |
| C3 | 单次调用堆分配次数为 0、分配峰值 0 字节，且不随载荷增长 | `src/lib.rs:324` 仅栈上 `[u64;64]`（512 B），全程无 `Vec`/`Box`/`String` | `zero_heap_allocation`、`size_matrix` | bench 三档均为 `allocs=0 peak=0`：`4KB ... allocs=0 peak=0` / `1MB ... allocs=0 peak=0` / `4MB ... allocs=0 peak=0` |
| C4 | 极大偏置、次正规与近抵消下标量合计与整数精确参照相对误差 ≤1e-12 | `src/lib.rs:319` 复用同 crate `kahan`/`elem_value`，元素序与运算逐拍同 baseline | `total_precision_on_pathological_values`（偏置 2^52、近抵消 1e150、次正规 5e-324、f32 极值、i8 极值） | `cargo test --release --offline -q` → `test result: ok. 13 passed; 0 failed`（`close` 容差 1e-12） |
| C5 | 元素个数超限 / 宽度非法 / 载荷不足 / 保留位非零各返回唯一错误码，不 panic | `src/lib.rs:419` 40001（`read_header`）、40002（`read_header`）、`src/lib.rs:421` 40003、`src/lib.rs:424` 40004 | `error_codes_are_fixed_numbers` | 同命令 → `13 passed`；错误码常量 `40001/40002/40003/40004` 由测试逐项 `assert_eq!` |
| C6 | 标记帧与尾部残头按跳过型计数，坏输入之后入口仍可用 | 残头 `src/lib.rs:415`（`tails+=1` 后 break）、标记帧 `src/lib.rs:427`（`markers+=1`）；函数无静态量，调用间不残留 | `marker_and_tail_are_skipped`、`error_codes_are_fixed_numbers`（末段“坏输入之后同一入口仍可用”） | 同命令 → `13 passed`；跳过编号 `SKIP_MARKER=40005`、`SKIP_TAIL=40006` 由测试断言 |
| C7 | 8 线程并发结果与单线程一致 | `planes` 仅持有局部变量、零全局可变状态，`&[u8]` 只读入参，天然 `Sync` | `concurrent_matches_single`（`std::thread::scope` 8 线程） | 同命令 → `13 passed; 0 failed` |

## 约定

- 只允许使用标准库，不引入第三方 crate，离线构建。
- 验收命令：`cd q25_bitshuffle && cargo test --release --offline -q`。
- 指标只认测试与 `bench` 打印的原始输出，不接受口头结论。
