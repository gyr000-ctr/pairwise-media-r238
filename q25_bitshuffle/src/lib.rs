//! 位平面转置：把定长元素流的每一位拆成独立平面，逐帧汇总置位数、平面数、
//! 块数、转置字节流摘要与取值合计。现状实现（baseline）逐位物化中间表，
//! 只做行为与性能对照，**不要修改它**。
//!
//! 帧布局：[元素个数 u32 LE][宽度字段 u32 LE][载荷]。宽度字段低 4 位是每个元素
//! 的字节宽度，0 表示标记帧（无载荷），1/2/4/8 为有效宽度，更高位必须为零。
//! 载荷是 元素个数 × 宽度 字节；元素 e 的第 j 个字节位于 e*宽度 + j。
//! 宽度 1/2/4/8 的元素分别按 i8 / i16 / f32 / f64 解码成取值合计。

use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::Cell;

// ---- 堆分配观测：记录本线程的新增峰值与分配次数 ----

thread_local! {
    static LIVE: Cell<isize> = const { Cell::new(0) };
    static PEAK: Cell<isize> = const { Cell::new(0) };
    static ALLOCS: Cell<u64> = const { Cell::new(0) };
}

pub struct Tracker;

unsafe impl GlobalAlloc for Tracker {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let p = System.alloc(layout);
        if !p.is_null() {
            count();
            bump(layout.size() as isize);
        }
        p
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        System.dealloc(ptr, layout);
        shrink(layout.size() as isize);
    }

    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        let p = System.realloc(ptr, layout, new_size);
        if !p.is_null() {
            count();
            bump(new_size as isize - layout.size() as isize);
        }
        p
    }
}

fn count() {
    let _ = ALLOCS.try_with(|c| c.set(c.get() + 1));
}

fn bump(d: isize) {
    let _ = LIVE.try_with(|live| {
        let n = live.get() + d;
        live.set(n);
        let _ = PEAK.try_with(|peak| {
            if n > peak.get() {
                peak.set(n);
            }
        });
    });
}

fn shrink(d: isize) {
    let _ = LIVE.try_with(|live| live.set(live.get() - d));
}

#[global_allocator]
static GLOBAL: Tracker = Tracker;

/// 一次调用的分配记账。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Mem {
    pub peak: usize,
    pub allocs: u64,
}

/// 在闭包执行期间记录本线程的新增分配峰值与分配次数。
pub fn measure<R>(f: impl FnOnce() -> R) -> (R, Mem) {
    let base = LIVE.with(|c| c.get());
    PEAK.with(|p| p.set(base));
    ALLOCS.with(|c| c.set(0));
    let r = f();
    let peak = PEAK.with(|p| p.get());
    let allocs = ALLOCS.with(|c| c.get());
    (r, Mem { peak: (peak - base).max(0) as usize, allocs })
}

// ---- 错误码与报告 ----

/// 单帧元素个数上限。
pub const MAX_ELEMS: usize = 33_554_432;

/// 标记帧（宽度字段为 0）的跳过编号。
pub const SKIP_MARKER: u32 = 40005;

/// 尾部不足 8 字节残头的跳过编号。
pub const SKIP_TAIL: u32 = 40006;

#[repr(u32)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Code {
    /// 单帧元素个数超过 33554432。
    ElemsTooLarge = 40001,
    /// 宽度字段低 4 位不属于 0/1/2/4/8。
    BadWidth = 40002,
    /// 载荷字节数不足声明值。
    PayloadShort = 40003,
    /// 宽度字段高位非零。
    WidthReserved = 40004,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Report {
    pub frames: u32,
    pub markers: u32,
    pub tails: u32,
    pub planes: u32,
    pub blocks: u64,
    pub ones: u64,
    pub digest: u64,
    pub total: f64,
}

impl Report {
    pub const fn empty() -> Report {
        Report {
            frames: 0,
            markers: 0,
            tails: 0,
            planes: 0,
            blocks: 0,
            ones: 0,
            digest: DIGEST_SEED,
            total: 0.0,
        }
    }

    pub const fn zeroed() -> Report {
        Report {
            frames: 0,
            markers: 0,
            tails: 0,
            planes: 0,
            blocks: 0,
            ones: 0,
            digest: 0,
            total: 0.0,
        }
    }
}

pub const DIGEST_SEED: u64 = 0xcbf2_9ce4_8422_2325;

/// 摘要一步：把一个 8 字节小端字混进摘要。
pub fn mix(h: u64, word: u64) -> u64 {
    (h ^ word).rotate_left(27).wrapping_mul(0x9E37_79B9_7F4A_7C15)
}

/// 读一帧的头，返回 (元素个数, 宽度, 宽度字段原值)；只校验 40001 与 40002。
pub fn read_header(data: &[u8], off: usize) -> Result<(usize, usize, u32), Code> {
    let nelem = u32::from_le_bytes([data[off], data[off + 1], data[off + 2], data[off + 3]])
        as usize;
    let wf = u32::from_le_bytes([
        data[off + 4],
        data[off + 5],
        data[off + 6],
        data[off + 7],
    ]);
    if nelem > MAX_ELEMS {
        return Err(Code::ElemsTooLarge);
    }
    let w = (wf & 0xF) as usize;
    if w != 0 && w != 1 && w != 2 && w != 4 && w != 8 {
        return Err(Code::BadWidth);
    }
    Ok((nelem, w, wf))
}

pub fn elem_value(b: &[u8], w: usize) -> f64 {
    match w {
        1 => b[0] as i8 as f64,
        2 => i16::from_le_bytes([b[0], b[1]]) as f64,
        4 => f32::from_le_bytes([b[0], b[1], b[2], b[3]]) as f64,
        _ => f64::from_le_bytes([
            b[0], b[1], b[2], b[3], b[4], b[5], b[6], b[7],
        ]),
    }
}

pub fn kahan(acc: &mut f64, comp: &mut f64, x: f64) {
    let t = *acc + x;
    if acc.abs() >= x.abs() {
        *comp += (*acc - t) + x;
    } else {
        *comp += (x - t) + *acc;
    }
    *acc = t;
}

/// 现状实现：逐元素物化字节向量，再逐位铺成平面表，最后逐位打包并求摘要。
pub fn baseline(data: &[u8]) -> Result<Report, Code> {
    let mut rep = Report::empty();
    let mut total = 0.0f64;
    let mut comp = 0.0f64;
    let n = data.len();
    let mut off = 0usize;
    while off < n {
        if n - off < 8 {
            rep.tails += 1;
            break;
        }
        let (nelem, w, wf) = read_header(data, off)?;
        let need = nelem * w;
        if n - off - 8 < need {
            return Err(Code::PayloadShort);
        }
        if wf & !0xFu32 != 0 {
            return Err(Code::WidthReserved);
        }
        if w == 0 {
            rep.markers += 1;
            off += 8;
            continue;
        }
        let body = &data[off + 8..off + 8 + need];
        rep.frames += 1;
        rep.planes += (w * 8) as u32;
        let nb = (nelem + 63) / 64;
        rep.blocks += nb as u64;
        let mut elems: Vec<Vec<u8>> = Vec::with_capacity(nelem);
        for e in 0..nelem {
            elems.push(body[e * w..(e + 1) * w].to_vec());
        }
        for row in elems.iter() {
            kahan(&mut total, &mut comp, elem_value(row, w));
        }
        // 先把每个元素摊成逐位表（一位一字节），再按平面收集并打包
        let mut bits: Vec<Vec<u8>> = Vec::with_capacity(nelem);
        for row in elems.iter() {
            let mut cell: Vec<u8> = Vec::with_capacity(w * 8);
            for j in 0..w {
                for bb in 0..8usize {
                    cell.push((row[j] >> bb) & 1);
                }
            }
            bits.push(cell);
        }
        // 逐块逐平面铺表，把转置结果拼成一整条缓冲，最后统一求摘要与置位数
        let mut flat: Vec<u8> = Vec::with_capacity(nelem * w);
        for b in 0..nb {
            for p in 0..(w * 8) {
                let mut plane: Vec<bool> = Vec::with_capacity(64);
                for e in (b * 64)..(b * 64 + 64) {
                    if e < nelem {
                        plane.push(bits[e][p] != 0);
                    } else {
                        plane.push(false);
                    }
                }
                let mut packed: Vec<u8> = Vec::with_capacity(8);
                for chunk in plane.chunks(8) {
                    let mut byte = 0u8;
                    for (i, bit) in chunk.iter().enumerate() {
                        if *bit {
                            byte |= 1u8 << i;
                        }
                    }
                    packed.push(byte);
                }
                flat.extend_from_slice(&packed);
            }
        }
        for chunk in flat.chunks(8) {
            let mut cell = [0u8; 8];
            cell.copy_from_slice(chunk);
            let word = u64::from_le_bytes(cell);
            rep.ones += word.count_ones() as u64;
            rep.digest = mix(rep.digest, word);
        }
        off += 8 + need;
    }
    rep.total = total + comp;
    Ok(rep)
}

// ---- 待实现 ----

/// 8×8 位转置：输入 u64 的字节 i 承载 8 个元素在同一字节 lane 上的 8 位，
/// 输出 u64 的字节 bb 承载位平面 bb 的 8 个连续位（元素 i 在 bit i）。
/// 经典 delta-swap，纯寄存器、无查表、无分配。
#[inline(always)]
fn transpose8(mut x: u64) -> u64 {
    // 相邻字节交换 1 位
    let t = (x ^ (x >> 7)) & 0x00AA_00AA_00AA_00AA;
    x = x ^ t ^ (t << 7);
    // 2 字节组交换 2 位
    let t = (x ^ (x >> 14)) & 0x0000_CCCC_0000_CCCC;
    x = x ^ t ^ (t << 14);
    // 4 字节组交换 4 位
    let t = (x ^ (x >> 28)) & 0x0000_0000_F0F0_F0F0;
    x = x ^ t ^ (t << 28);
    x
}

/// 处理一个宽度为 W（1/2/4/8）的有效帧：连续推进转置流并逐元素 Kahan 求和。
/// `body` 是该帧恰好 `nelem * W` 字节的载荷。
///
/// 转置流布局（与 baseline 逐位物化后打包的 flat 缓冲逐字节相同）：
/// 每 64 个元素一块；块内按 0..W*8 的平面顺序，每平面产出一个小端 u64，
/// 元素 i 占 bit i，越界元素补 0。
#[inline(always)]
fn process_frame<const W: usize>(body: &[u8], nelem: usize, rep: &mut Report, total: &mut f64, comp: &mut f64) {
    rep.planes += (W * 8) as u32;
    let nblocks = nelem.div_ceil(64);
    rep.blocks += nblocks as u64;

    // 取值合计：与 baseline 相同的元素顺序、相同的解码与 Kahan 运算。
    for e in 0..nelem {
        kahan(total, comp, elem_value(&body[e * W..e * W + W], W));
    }

    // planes[p] 累积当前块内位平面 p 的 64 位字；512 字节常驻栈。
    let mut planes = [0u64; 64];
    let base = body.as_ptr();
    let mut full_blocks = nelem / 64;
    let mut rem = nelem;
    let mut block = 0usize;

    // 满块：所有 8 元素组都完整，原始指针顺序读，无边界检查。
    while full_blocks > 0 {
        for p in planes.iter_mut() {
            *p = 0;
        }
        for g in 0..8usize {
            let e0 = block * 64 + g * 8;
            for lane in 0..W {
                // 安全前提：e0+7 < nelem，故 (e0+7)*W+(W-1) <= nelem*W-1 < body.len()。
                let x = unsafe {
                    let p = base.add(e0 * W + lane);
                    u64::from_le_bytes([
                        *p,
                        *p.add(W),
                        *p.add(2 * W),
                        *p.add(3 * W),
                        *p.add(4 * W),
                        *p.add(5 * W),
                        *p.add(6 * W),
                        *p.add(7 * W),
                    ])
                };
                let t = transpose8(x);
                for bb in 0..8usize {
                    let plane = lane * 8 + bb;
                    planes[plane] |= ((t >> (8 * bb)) & 0xFF) << (g * 8);
                }
            }
        }
        for word in planes.iter().take(W * 8) {
            rep.ones += word.count_ones() as u64;
            rep.digest = mix(rep.digest, *word);
        }
        full_blocks -= 1;
        rem -= 64;
        block += 1;
    }

    // 尾块（不足 64 元素）：缺失元素保持 0，安全索引；nelem 是 64 倍数时不进入。
    if rem > 0 {
        for p in planes.iter_mut() {
            *p = 0;
        }
        let e0 = block * 64;
        for g in 0..8usize {
            let ge = g * 8;
            if ge >= rem {
                break;
            }
            for lane in 0..W {
                let mut x = 0u64;
                for i in 0..8usize {
                    if ge + i < rem {
                        let idx = (e0 + ge + i) * W + lane;
                        x |= (body[idx] as u64) << (8 * i);
                    }
                }
                let t = transpose8(x);
                for bb in 0..8usize {
                    let plane = lane * 8 + bb;
                    planes[plane] |= ((t >> (8 * bb)) & 0xFF) << ge;
                }
            }
        }
        for word in planes.iter().take(W * 8) {
            rep.ones += word.count_ones() as u64;
            rep.digest = mix(rep.digest, *word);
        }
    }
}

/// 逐帧拆位平面并汇总；错误码见 Code，标记帧与尾部残头按跳过型计数。
///
/// 严格复刻 baseline 的判定顺序：残头跳过 → 元素数 40001 → 宽度 40002 →
/// 载荷不足 40003 → 保留位 40004 → 标记帧跳过；致命错误立即终止且不修改任何全局
/// 状态（本函数无静态量），因此坏输入之后再次调用入口仍得到确定结果。
pub fn planes(data: &[u8]) -> Result<Report, Code> {
    let mut rep = Report::empty();
    let mut total = 0.0f64;
    let mut comp = 0.0f64;
    let n = data.len();
    let mut off = 0usize;

    while off < n {
        // 不足 8 字节的残头：跳过型，整帧忽略并结束。
        if n - off < 8 {
            rep.tails += 1;
            break;
        }
        let (nelem, w, wf) = read_header(data, off)?;
        let need = nelem * w;
        if n - off - 8 < need {
            return Err(Code::PayloadShort);
        }
        if wf & !0xFu32 != 0 {
            return Err(Code::WidthReserved);
        }
        if w == 0 {
            // 标记帧：无载荷，跳过型。
            rep.markers += 1;
            off += 8;
            continue;
        }
        rep.frames += 1;
        let body = &data[off + 8..off + 8 + need];
        match w {
            1 => process_frame::<1>(body, nelem, &mut rep, &mut total, &mut comp),
            2 => process_frame::<2>(body, nelem, &mut rep, &mut total, &mut comp),
            4 => process_frame::<4>(body, nelem, &mut rep, &mut total, &mut comp),
            _ => process_frame::<8>(body, nelem, &mut rep, &mut total, &mut comp),
        }
        off += 8 + need;
    }

    rep.total = total + comp;
    Ok(rep)
}
