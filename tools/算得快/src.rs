// 神经网络里最费时间的四样算术：矩阵乘、归一化、gelu、注意力。编成 WebAssembly（一次算 4 个数），给 助手/算得快.mjs 用。
// 算式和 alpha-ark 的 training/econ/full/attn/attn.mjs 一样（GPL-3.0-or-later），只是换成一次算四个。
//   rustc --target wasm32-unknown-unknown -C opt-level=3 -C target-feature=+simd128 --crate-type cdylib src.rs -o fast.wasm
#![no_std]
use core::arch::wasm32::*;

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! { unreachable() }

#[inline(always)]
unsafe fn hsum(v: v128) -> f32 {
    let a = f32x4_add(v, i32x4_shuffle::<2, 3, 0, 1>(v, v));
    f32x4_extract_lane::<0>(f32x4_add(a, i32x4_shuffle::<1, 0, 3, 2>(a, a)))
}

/// y (n × o) = x (n × i) Wᵀ + b，W 按 [o, i] 一行行存；b 可以是空指针
#[no_mangle]
pub unsafe extern "C" fn lin(w: *const f32, b: *const f32, x: *const f32, y: *mut f32, n: usize, i: usize, o: usize) {
    let i4 = i & !3;
    for r in 0..n {
        let (xr, yr) = (x.add(r * i), y.add(r * o));
        let mut j = 0;
        while j + 4 <= o {                                 // 一次算四个输出
            let (w0, w1, w2, w3) = (w.add(j * i), w.add((j + 1) * i), w.add((j + 2) * i), w.add((j + 3) * i));
            let (mut s0, mut s1, mut s2, mut s3) = (f32x4_splat(0.0), f32x4_splat(0.0), f32x4_splat(0.0), f32x4_splat(0.0));
            let mut k = 0;
            while k < i4 {
                let v = v128_load(xr.add(k) as *const v128);
                s0 = f32x4_add(s0, f32x4_mul(v128_load(w0.add(k) as *const v128), v));
                s1 = f32x4_add(s1, f32x4_mul(v128_load(w1.add(k) as *const v128), v));
                s2 = f32x4_add(s2, f32x4_mul(v128_load(w2.add(k) as *const v128), v));
                s3 = f32x4_add(s3, f32x4_mul(v128_load(w3.add(k) as *const v128), v));
                k += 4;
            }
            let (mut a, mut c, mut d, mut e) = (hsum(s0), hsum(s1), hsum(s2), hsum(s3));
            while k < i { let v = *xr.add(k); a += *w0.add(k) * v; c += *w1.add(k) * v; d += *w2.add(k) * v; e += *w3.add(k) * v; k += 1; }
            if !b.is_null() { a += *b.add(j); c += *b.add(j + 1); d += *b.add(j + 2); e += *b.add(j + 3); }
            *yr.add(j) = a; *yr.add(j + 1) = c; *yr.add(j + 2) = d; *yr.add(j + 3) = e;
            j += 4;
        }
        while j < o {
            let wj = w.add(j * i); let mut s = f32x4_splat(0.0); let mut k = 0;
            while k < i4 { s = f32x4_add(s, f32x4_mul(v128_load(wj.add(k) as *const v128), v128_load(xr.add(k) as *const v128))); k += 4; }
            let mut a = hsum(s); while k < i { a += *wj.add(k) * *xr.add(k); k += 1; }
            if !b.is_null() { a += *b.add(j); }
            *yr.add(j) = a; j += 1;
        }
    }
}

/// 每行减均值、除标准差，再乘 w 加 b（可以原地算）。d 是 4 的倍数
#[no_mangle]
pub unsafe extern "C" fn ln(w: *const f32, b: *const f32, x: *const f32, y: *mut f32, n: usize, d: usize) {
    for r in 0..n {
        let (xr, yr) = (x.add(r * d), y.add(r * d));
        let mut m = f32x4_splat(0.0); let mut k = 0;
        while k < d { m = f32x4_add(m, v128_load(xr.add(k) as *const v128)); k += 4; }
        let mean = f32x4_splat(hsum(m) / d as f32);
        let mut v = f32x4_splat(0.0); k = 0;
        while k < d { let t = f32x4_sub(v128_load(xr.add(k) as *const v128), mean); v = f32x4_add(v, f32x4_mul(t, t)); k += 4; }
        let s = f32x4_div(f32x4_splat(1.0), f32x4_sqrt(f32x4_splat(hsum(v) / d as f32 + 1e-5)));
        k = 0;
        while k < d {
            let t = f32x4_mul(f32x4_sub(v128_load(xr.add(k) as *const v128), mean), s);
            v128_store(yr.add(k) as *mut v128, f32x4_add(f32x4_mul(t, v128_load(w.add(k) as *const v128)), v128_load(b.add(k) as *const v128)));
            k += 4;
        }
    }
}

/// 原地算 gelu：0.5 x (1 + erf(x / √2))，erf 用 Abramowitz–Stegun 7.1.28。n 是 4 的倍数
#[no_mangle]
pub unsafe extern "C" fn gelu(x: *mut f32, n: usize) {
    let c = |v: f32| f32x4_splat(v); let mut k = 0;
    while k < n {
        let v = v128_load(x.add(k) as *const v128);
        let z = f32x4_abs(f32x4_mul(v, c(core::f32::consts::FRAC_1_SQRT_2)));
        let mut p = f32x4_add(c(0.0002765672), f32x4_mul(z, c(0.0000430638)));
        p = f32x4_add(c(0.0001520143), f32x4_mul(z, p));
        p = f32x4_add(c(0.0092705272), f32x4_mul(z, p));
        p = f32x4_add(c(0.0422820123), f32x4_mul(z, p));
        p = f32x4_add(c(0.0705230784), f32x4_mul(z, p));
        p = f32x4_add(c(1.0), f32x4_mul(z, p));
        let p2 = f32x4_mul(p, p); let p4 = f32x4_mul(p2, p2); let p8 = f32x4_mul(p4, p4); let p16 = f32x4_mul(p8, p8);
        let e = f32x4_sub(c(1.0), f32x4_div(c(1.0), p16));
        let sign = v128_and(v, u32x4_splat(0x8000_0000));
        v128_store(x.add(k) as *mut v128, f32x4_mul(f32x4_mul(c(0.5), v), f32x4_add(c(1.0), v128_or(e, sign))));
        k += 4;
    }
}

/// e 的 x 次方，x ≤ 0。四个一起算
#[inline(always)]
unsafe fn exp4(x: v128) -> v128 {
    let c = |v: f32| f32x4_splat(v);
    let x = f32x4_max(x, c(-87.0));
    let n = f32x4_nearest(f32x4_mul(x, c(core::f32::consts::LOG2_E)));
    let r = f32x4_sub(f32x4_sub(x, f32x4_mul(n, c(0.693359375))), f32x4_mul(n, c(-2.12194440e-4)));
    let mut p = f32x4_add(c(1.3981999507e-3), f32x4_mul(r, c(1.9875691500e-4)));
    p = f32x4_add(c(8.3334519073e-3), f32x4_mul(r, p));
    p = f32x4_add(c(4.1665795894e-2), f32x4_mul(r, p));
    p = f32x4_add(c(1.6666665459e-1), f32x4_mul(r, p));
    p = f32x4_add(c(5.0000001201e-1), f32x4_mul(r, p));
    let y = f32x4_add(f32x4_add(c(1.0), r), f32x4_mul(f32x4_mul(r, r), p));
    f32x4_mul(y, i32x4_shl(i32x4_add(i32x4_trunc_sat_f32x4(n), i32x4_splat(127)), 23))
}

/// 多头注意力：q (nq × d) 去看 k、v (nk × d)。s 是 nk + 4 个数的草稿；每个头的宽度是 4 的倍数
#[no_mangle]
pub unsafe extern "C" fn mha(q: *const f32, k: *const f32, v: *const f32, o: *mut f32, s: *mut f32, nq: usize, nk: usize, d: usize, heads: usize) {
    let hd = d / heads; let sc = f32x4_extract_lane::<0>(f32x4_div(f32x4_splat(1.0), f32x4_sqrt(f32x4_splat(hd as f32))));
    for h in 0..heads {
        for i in 0..nq {
            let qo = q.add(i * d + h * hd); let mut mx = f32::NEG_INFINITY;
            for j in 0..nk {
                let ko = k.add(j * d + h * hd); let mut a = f32x4_splat(0.0); let mut t = 0;
                while t < hd { a = f32x4_add(a, f32x4_mul(v128_load(qo.add(t) as *const v128), v128_load(ko.add(t) as *const v128))); t += 4; }
                let e = hsum(a) * sc; *s.add(j) = e; if e > mx { mx = e; }
            }
            for j in nk..(nk + 3) & !3 { *s.add(j) = f32::NEG_INFINITY; }
            let m4 = f32x4_splat(mx); let mut j = 0; let mut z4 = f32x4_splat(0.0);
            while j < nk {
                let raw = v128_load(s.add(j) as *const v128); let e = exp4(f32x4_sub(raw, m4));
                let e = v128_and(e, f32x4_gt(raw, f32x4_splat(f32::NEG_INFINITY)));      // 补齐的那几个不算数
                v128_store(s.add(j) as *mut v128, e); z4 = f32x4_add(z4, e); j += 4;
            }
            let z = 1.0 / hsum(z4); let oo = o.add(i * d + h * hd); let mut t = 0;
            while t < hd {
                let mut a = f32x4_splat(0.0);
                for j in 0..nk { a = f32x4_add(a, f32x4_mul(f32x4_splat(*s.add(j)), v128_load(v.add(j * d + h * hd + t) as *const v128))); }
                v128_store(oo.add(t) as *mut v128, f32x4_mul(a, f32x4_splat(z))); t += 4;
            }
        }
    }
}
