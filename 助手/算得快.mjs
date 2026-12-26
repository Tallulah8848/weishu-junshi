// 算得快.mjs — 神经网络的快速算法：和 alpha-ark 的 training/econ/full/attn/attn.mjs 里 forward 的算式一样，矩阵那几步换成 WebAssembly（一次算四个数），快七八倍。
// 源码在 engine/算得快/src.rs，编好的小程序就是下面那一行。这台电脑跑不了的话自动退回原来的算法。
const WASM = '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';
const NTYPE = 5, TI = 12, TF = 32;

const E = (() => { try { return WASM && process.env.SUANDEKUAI !== '0' ? new WebAssembly.Instance(new WebAssembly.Module(Buffer.from(WASM, 'base64')), {}).exports : null; } catch { return null; } })();
export const fast = !!E;
const mem = E?.memory;
/** 小程序自己占用的内存之后开始放东西。 */
let top = E ? mem.buffer.byteLength : 0;
let F = null;                                              // 整块内存当成一长串小数看
const room = (bytes) => { const need = top + bytes; if (need > mem.buffer.byteLength) mem.grow(Math.ceil((need - mem.buffer.byteLength) / 65536) + 16); if (!F || F.buffer !== mem.buffer) F = new Float32Array(mem.buffer); const p = top; top = (need + 15) & ~15; return p; };
const NETS = new WeakMap();
const f32 = Math.fround;
const h16 = typeof Math.f16round === 'function' ? Math.f16round : (() => {
  const A = new Float32Array(1), U = new Uint32Array(A.buffer);
  return (x) => { if (!Number.isFinite(x) || x === 0) return x; const a = Math.abs(x); if (a >= 65520) return x > 0 ? Infinity : -Infinity; if (a < 6.103515625e-5) { const q = 5.960464477539063e-8; return Math.sign(x) * Math.round(a / q) * q; }
    A[0] = x; const u = U[0], lsb = (u >>> 13) & 1, rest = u & 0x1fff; let v = u & ~0x1fff; if (rest > 0x1000 || (rest === 0x1000 && lsb)) v += 0x2000; U[0] = v >>> 0; return A[0]; };
})();
const symlog = (x) => f32(Math.sign(x) * Math.log1p(Math.abs(x)));

/** 权重搬进小程序的内存，只搬一次。 */
function load(net) {
  let P = NETS.get(net); if (P) return P;
  const put = (a) => { if (!a) return 0; const p = room(a.length * 4); F.set(a, p >> 2); return p; };
  const L = (l) => ({ W: put(l.W), b: put(l.b), i: l.i, o: l.o }), N = (l) => ({ w: put(l.w), b: put(l.b) });
  P = { fproj: L(net.fproj), ln: N(net.ln), v1: L(net.v1), v2: L(net.v2), la: L(net.la), lb: L(net.lb), li: L(net.li), ldyn: L(net.ldyn), q1: L(net.q1), q2: L(net.q2), qln: N(net.qln), xq: L(net.xq), xk: L(net.xk), xv: L(net.xv), xout: L(net.xout), oln: N(net.oln), o1: L(net.o1), o2: L(net.o2),
    layers: net.layers.map((l) => ({ ln1: N(l.ln1), qkv: L(l.qkv), out: L(l.out), ln2: N(l.ln2), f1: L(l.f1), f2: L(l.f2) })) };
  NETS.set(net, P); return P;
}

/** 和 attn.mjs 的 forward 一样的进出：{ logits, value }。 */
export function forward(net, ti, tf, ptr, cands, tp = null) {
  const { d, heads } = net, P = load(net), n = ti.length / TI, K = cands.length, base = top;
  try {
    // 草稿一次要够（中途内存搬家的话，手里的视图就作废了）
    const M = Math.max(n, K, 1), D = net.dynW; room((M * (2 * NTYPE * TF + 40 * d + 2 * (P.layers[0]?.f1.o || 0) + 2 * P.q1.o + 2 * P.o1.o + D + 256) + 8192) * 4); top = base;
    const end = mem.buffer.byteLength, alloc = (k) => { const p = top; top = (top + k * 4 + 15) & ~15; if (top > end) throw new Error('草稿内存不够'); return p; };
    const zero = (p, k) => F.fill(0, p >> 2, (p >> 2) + k);
    const lin = (L, x, y, m) => E.lin(L.W, L.b, x, y, m, L.i, L.o), up4 = (k) => (k + 3) & ~3;
    // 每样东西一行，先换成网络认识的数
    const xp = alloc(n * d), fin = alloc(n * NTYPE * TF); zero(xp, n * d); zero(fin, n * NTYPE * TF);
    const X = xp >> 2, FI = fin >> 2;
    for (let t = 0; t < n; t++) {
      const ty = Math.min(NTYPE - 1, ti[t * TI]), xo = X + t * d;
      for (let k = 0; k < d; k++) F[xo + k] += net.temb[ty * d + k];
      for (let c = 0; c < TI; c++) { const o = net.off[ty][c], v = ti[t * TI + c]; if (o >= 0 && v > 0) { const eo = (o + v) * d; for (let k = 0; k < d; k++) F[xo + k] += net.emb[eo + k]; } }
      for (let k = 0; k < TF; k++) { const v = tf[t * TF + k]; if (v) F[FI + t * NTYPE * TF + ty * TF + k] = symlog(h16(v)); }
    }
    const fp = alloc(n * d); lin(P.fproj, fin, fp, n); for (let k = 0, a = fp >> 2; k < n * d; k++) F[X + k] += F[a + k];
    if (net.pool && tp) for (let t = 0; t < n; t++) { const v = h16(tp[t]), ty = Math.min(NTYPE - 1, ti[t * TI]); if (v) for (let k = 0; k < d; k++) F[X + t * d + k] += v * net.pool[ty * d + k]; }
    const mark = top, sp = alloc(n + 8);
    for (let l = 0; l < P.layers.length; l++) {
      const S = P.layers[l], keep = top, y = alloc(n * d), qkv = alloc(n * 3 * d), q = alloc(n * d), k_ = alloc(n * d), v = alloc(n * d), a = alloc(n * d), b = alloc(n * d);
      E.ln(S.ln1.w, S.ln1.b, xp, y, n, d); lin(S.qkv, y, qkv, n);
      for (let t = 0; t < n; t++) { const r = (qkv >> 2) + t * 3 * d; F.copyWithin((q >> 2) + t * d, r, r + d); F.copyWithin((k_ >> 2) + t * d, r + d, r + 2 * d); F.copyWithin((v >> 2) + t * d, r + 2 * d, r + 3 * d); }
      E.mha(q, k_, v, a, sp, n, n, d, heads); lin(S.out, a, b, n);
      for (let k = 0, w = b >> 2; k < n * d; k++) F[X + k] += F[w + k];
      const z = alloc(n * S.f1.o); E.ln(S.ln2.w, S.ln2.b, xp, y, n, d); lin(S.f1, y, z, n); E.gelu(z, up4(n * S.f1.o)); lin(S.f2, z, b, n);
      for (let k = 0, w = b >> 2; k < n * d; k++) F[X + k] += F[w + k];
      top = keep;
    }
    const h = alloc(n * d), H = h >> 2; E.ln(P.ln.w, P.ln.b, xp, h, n, d);
    // 胜算
    const vin = alloc(2 * d + 4), VI = vin >> 2; zero(vin, 2 * d + 4); F.copyWithin(VI, H, H + d); let nu = 0;
    for (let t = 0; t < n; t++) if (ti[t * TI] === 1) { nu++; for (let k = 0; k < d; k++) F[VI + d + k] += F[H + t * d + k]; }
    if (nu) for (let k = 0; k < d; k++) F[VI + d + k] /= nu; F[VI + 2 * d] = nu / 10;
    const vh = alloc(up4(P.v1.o)), vo = alloc(4); lin(P.v1, vin, vh, 1); E.gelu(vh, up4(P.v1.o)); lin(P.v2, vh, vo, 1); const value = F[vo >> 2];
    if (!K) return { logits: new Float32Array(0), value };
    // 每个能做的动作
    const ea = alloc(K * d), eb = alloc(K * d), ei = alloc(K * d), dy = alloc(K * D); zero(ea, K * d); zero(eb, K * d); zero(ei, K * d);
    const erow = (dst, j, sec, v) => { if (v > 0) F.set(net.emb.subarray((sec + v) * d, (sec + v + 1) * d), (dst >> 2) + j * d); };
    for (let j = 0; j < K; j++) { const c = cands[j]; erow(ea, j, net.chessOff, c.A || 0); erow(eb, j, net.chessOff, c.B || 0); erow(ei, j, net.itemOff, c.I || 0); if (c.dyn.length < D) throw new Error(`候选只带了 ${c.dyn.length} 个特征，网络要 ${D} 个`); for (let k = 0; k < D; k++) { const v = c.dyn[k]; F[(dy >> 2) + j * D + k] = v ? symlog(h16(v)) : 0; } }
    const q0 = alloc(K * d), tb = alloc(K * d), tii = alloc(K * d), td = alloc(K * d); lin(P.la, ea, q0, K); lin(P.lb, eb, tb, K); lin(P.li, ei, tii, K); lin(P.ldyn, dy, td, K);
    const qin = alloc(K * 4 * d), Q = qin >> 2; zero(qin, K * 4 * d);
    for (let j = 0; j < K; j++) {
      const c = cands[j], r = Q + j * 4 * d, o = j * d;
      for (let k = 0; k < d; k++) F[r + k] = F[(q0 >> 2) + o + k] + F[(tb >> 2) + o + k] + F[(tii >> 2) + o + k] + F[(td >> 2) + o + k] + net.ctemb[c.t * d + k] + net.yemb[(c.Y || 0) * d + k];
      for (let s = 0; s < 2; s++) { const p = ptr[j][s]; if (p >= 0) F.copyWithin(r + (1 + s) * d, H + p * d, H + (p + 1) * d); }
      F.copyWithin(r + 3 * d, H, H + d);
    }
    const q1 = alloc(up4(K * P.q1.o)), q2 = alloc(K * d), qq = alloc(K * d); lin(P.q1, qin, q1, K); E.gelu(q1, up4(K * P.q1.o)); lin(P.q2, q1, q2, K); E.ln(P.qln.w, P.qln.b, q2, qq, K, d);
    const xq = alloc(K * d), xk = alloc(n * d), xv = alloc(n * d), xa = alloc(K * d), xo = alloc(K * d); lin(P.xq, qq, xq, K); lin(P.xk, h, xk, n); lin(P.xv, h, xv, n); E.mha(xq, xk, xv, xa, sp, K, n, d, heads); lin(P.xout, xa, xo, K);
    for (let k = 0, a = qq >> 2, b = xo >> 2; k < K * d; k++) F[a + k] += F[b + k];
    const on = alloc(K * d), o1 = alloc(up4(K * P.o1.o)), lo = alloc(up4(K)); E.ln(P.oln.w, P.oln.b, qq, on, K, d); lin(P.o1, on, o1, K); E.gelu(o1, up4(K * P.o1.o)); lin(P.o2, o1, lo, K); void mark;
    return { logits: F.slice(lo >> 2, (lo >> 2) + K), value };
  } finally { top = base; }
}
