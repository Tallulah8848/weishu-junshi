// 试算得快.mjs — 拿真机对局里的局面，新旧两种算法逐个对答案、比速度。node 试算得快.mjs [最多几个局面]
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { build, C, A, TOK, net, lineup } from './军师脑.mjs';
import { forward, fast } from './算得快.mjs';
const HERE = path.dirname(fileURLToPath(import.meta.url)), top = path.join(HERE, '..', '对局', '时间'), most = Number(process.argv[2]) || 150;
if (!fast) { console.log('这台电脑用不了快速算法'); process.exit(1); }
const N = net(path.join(HERE, '..', 'alpha-ark', 'models', 'econ-v0.3.2')), L = [];
for (const d of fs.existsSync(top) ? fs.readdirSync(top) : []) { const f = path.join(top, d, '过程.jsonl'); if (fs.existsSync(f)) for (const x of fs.readFileSync(f, 'utf8').split('\n')) { if (!x.includes('"家底"')) continue; try { L.push(JSON.parse(x)[4]); } catch { /* 没写完的一行 */ } } }
if (!L.length) for (let r = 1; r <= 14; r++) L.push({ 模式: '联机', 回合: r, 策略: '复奏', 资金: 10, 商店等级: Math.min(5, 1 + (r >> 1)), 干员: [], 停用盟约: ['炎', '乌萨斯', '阿戈尔', '叙拉古', '萨尔贡'] });
let n = 0, same = 0, worst = 0, wv = 0, t0 = 0, t1 = 0;
for (const q of L.slice(0, most)) for (const s of [1, 2]) {
  const { m, ps } = build({ ...q, 种子: s, 资金: 12, 商店: [] }); ps.shop.freeRefreshes = 1; try { ps.refresh(); } catch { /* 刷不了 */ }
  const st = { refreshes: 0, buys: 0, sells: 0, steps: 0 }, ctx = C.context(m, ps), c = C.enumerate(m, ps, ctx, 'econ', { frozeThisPrep: false, fielded: new Set(), benched: new Set(), linked: new Set() }), tk = TOK(m, ps, ctx, st, 'econ', lineup(m, ps), c);
  let t = performance.now(); const a = A.forward(N, tk.ti, tk.tf, tk.ptr, c, tk.tp); t0 += performance.now() - t; t = performance.now(); const b = forward(N, tk.ti, tk.tf, tk.ptr, c, tk.tp); t1 += performance.now() - t;
  const top1 = (l) => l.reduce((x, v, i) => (v > l[x] ? i : x), 0); n++; same += top1(a.logits) === top1(b.logits); a.logits.forEach((v, i) => { worst = Math.max(worst, Math.abs(v - b.logits[i])); }); wv = Math.max(wv, Math.abs(a.value - b.value));
}
console.log(`${n} 个局面：选的动作一样 ${same}，打分最多差 ${worst.toExponential(1)}，胜算最多差 ${wv.toExponential(1)}｜原来 ${(t0 / n).toFixed(1)} 毫秒一次，现在 ${(t1 / n).toFixed(2)} 毫秒，快 ${(t0 / t1).toFixed(1)} 倍`);
process.exit(same === n && worst < 1e-2 ? 0 : 1);
