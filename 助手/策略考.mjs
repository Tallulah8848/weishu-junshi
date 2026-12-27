// 策略考.mjs — 把 61 个策略都放进四人终极模拟里实打，给策略排强弱。四个座位各拿一个策略，打法全一样（同一个脑子 + 指令.mjs），比谁打首领多、掉血少。
//   node 策略考.mjs 种子 局数 输出文件 [只考这些策略，逗号隔开]     指令=0 环境变量：不用主动指令（看指令到底有没有帮上忙）
import { existsSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';
import fs from 'node:fs';
import { data, C, B, PHASE, Match, VirtualScheduler, bandId } from './军师脑.mjs';
import { make, NEEDS } from './指令.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url)), ARK = path.resolve(HERE, '..', 'alpha-ark'), REPO = process.env.SP_REPO, USE = process.env.指令 !== '0';
const { defineBotStrategy } = await import(pathToFileURL(`${REPO}/server/match/botStrategyContract.js`).href);
const { makeAI } = await import(pathToFileURL(path.join(ARK, 'training', 'demo', 'upeval_ai.mjs')).href);
const AI = await makeAI({ REPO, data, cfg: { net: ['econ-v0.3.1', 'econ-v0.3.2'].map((n) => path.join(ARK, 'models', n)).find((p) => existsSync(p)).replaceAll('\\', '/'), genPorts: [], coreChoice: 'off', potential: 1, cultivate: { 6: 3, '*': 0 } } });
const CMD = await make({ REPO, C, data, B });
const ok = (f) => { try { return C.okR(f()); } catch { return false; } };
const { score, netFor, lineup, blocked, PLAY } = await import('./军师脑.mjs');

/** 跟 AI 队友一样的休整流程，只是在合适的时候插进指令。 */
export function* prep(m, ps, log) {
  m.botRehearsal = 0; if (!ps.alive || ps.ready) return null; m.autoPickPersonalChoice?.(ps, 'bot');
  ps._play = ps._want ? PLAY.attach(m, ps, ps._want) : null;      // 指定了玩法的座位（玩法考.mjs 用）
  const N = ps._网 || netFor(ps.bandId), st = { refreshes: 0, buys: 0, sells: 0, steps: 0 }, F = new Set(), Bn = new Set(), L = new Set(); let sc = lineup(m, ps), froze = false, fails = 0, n = 0;
  const cmd = (when, o) => { if (!USE) return false; const c = CMD.pick(m, ps, when, o); if (!c) return false; if (c.买 != null) { if (!ok(() => ps.buy(c.买))) return false; log.push(m.round + '买来换层'); return true; } if (!CMD.use(ps, c)) return false; log.push(`${m.round}${when}${c.效果.replace('skill_', '')}`); sc = lineup(m, ps) ?? sc; return true; };
  while (ps.commandDrafts?.length) { const d = ps.commandDrafts[0]; if (!ok(() => ps.pickCommand(d.id, CMD.draft(ps, d.cards)))) break; }
  for (let i = 0; i < 6 && cmd('先'); i++);
  const kept = USE ? Math.min(CMD.save(m, ps), ps.funds) : 0; ps.funds -= kept;
  while (st.steps < 160) {
    if (USE) { const g = CMD.gear(m, ps); if (g && ok(() => ps.equip(g.item, g.target))) { log.push(m.round + '特殊装备'); continue; } }
    const phase = ps.offers?.length && !blocked(ps) ? 'offer' : 'econ', ctx = C.context(m, ps);
    let c = C.enumerate(m, ps, ctx, phase, { frozeThisPrep: froze, fielded: F, benched: Bn, linked: L });
    if (phase === 'econ') c = c.filter((x) => !(x.act.kind === 'sell' && ps.find(x.act.uid)?.piece?.kind === 'item'));
    const a = c[c.length > 1 ? score(N, m, ps, phase, c, st, sc).a : 0], k = a.act.kind; st.steps++;
    if (k === 'end') { const mv = PLAY.next(ps._play, m, ps, { fielded: F, benched: Bn }); if (mv) { if (C.apply(m, ps, { act: mv })) { (mv.kind === 'field' ? F : Bn).add(mv.uid); sc = lineup(m, ps) ?? sc; } continue; } if (n++ < 6 && cmd('不买了')) continue; break; }
    if (k === 'refresh' && cmd('换刷新')) continue;
    if (k === 'sell' && cmd('换卖', { uid: a.act.uid })) { st.sells++; continue; }
    if (k === 'buy' && ps.shop.slots[a.act.idx]?.kind === 'item') cmd('买装备', { 槽: a.act.idx });
    const done = C.apply(m, ps, a);
    if (k === 'skipOffer' || (!done && phase === 'offer')) { ps.offers.shift(); ps.dirty?.(); }
    if (!done) { if (++fails > 12) break; continue; }
    if (k === 'freeze') froze = true; if (k === 'field') F.add(a.act.uid); if (k === 'bench') Bn.add(a.act.uid); if (k === 'link') L.add(a.act.source);
    if (k === 'refresh') st.refreshes++; if (k === 'buy') st.buys++; if (k === 'sell') st.sells++;
    if (['field', 'bench', 'sell', 'equip', 'buy', 'offer'].includes(k)) sc = lineup(m, ps) ?? sc;
    if (['buy', 'offer', 'field', 'level'].includes(k)) for (let i = 0; i < 3 && cmd('先'); i++);
    if (st.steps % 6 === 0) yield;
  }
  ps.funds += kept; yield* layout(m, ps);
  for (let i = 0; i < 4 && cmd('收尾'); i++);
  return null;
}
function* layout(m, ps) {
  const l = C.boardChess(ps).map(([, p]) => p); if (!l.length) return;
  const plan = yield* B.planLayoutSteps(m, ps, l), dir = (u) => (plan?.dirs instanceof Map ? plan.dirs.get(u) : null) ?? 'RIGHT';
  for (const p of [...ps.board.values()]) if (p?.kind === 'token') { const i = C.freeHandIdx(ps); if (i >= 0) ok(() => ps.move(p.uid, { area: 'hand', idx: i })); }
  for (let t = 0; t < 3; t++) { let moved = false; for (const p of l) { const k = plan.get(p.uid), at = ps.find(p.uid); if (!k || !at || (at.area === 'board' && at.key === k && (at.piece.dir || 'RIGHT') === dir(p.uid))) continue; const [r, c] = k.split(',').map(Number); if (ok(() => ps.move(p.uid, { area: 'board', row: r, col: c }, dir(p.uid))) && at.key !== k) moved = true; } if (!moved) break; }
  for (const p of l) { const at = ps.find(p.uid); if (at && at.area !== 'board' && ps.deployCount < ps.deployCap) C.apply(m, ps, { act: { kind: 'field', uid: p.uid } }); }
  C.autoLinks(m, ps);
}
const ALL = Object.keys(data.bands).filter((b) => !(data.bands[b].inactiveModeIds || []).includes('mode_multi_abyss'));
const only = process.argv[5] && !process.argv[5].startsWith('-') ? process.argv[5].split(',').map(bandId).filter(Boolean) : null;
const shuffle = (l, s) => { const a = [...l]; let x = s >>> 0; for (let i = a.length - 1; i > 0; i--) { x = (Math.imul(x ^ (x >>> 15), 2246822507) + 0x9e3779b9) >>> 0; const j = x % (i + 1); [a[i], a[j]] = [a[j], a[i]]; } return a; };

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [seed, n, file] = [Number(process.argv[2] || 1), Number(process.argv[3] || 1), process.argv[4]];
  const queue = []; let turn = 0;
  for (let g = 0; g < n; g++) {
    const t0 = Date.now(), share = {}, S = seed + g; let sum = null; const log = [[], [], [], []];
    const strat = defineBotStrategy({ id: 'kao', base: AI.strategy, prepBegin: (m, ps) => prep(m, ps, log[Number(ps.playerId.slice(1))]) });
    const m = new Match({ roomCode: 'CELUE', mode: 'coop', difficulty: data.config.modes.mode_multi_abyss.difficulty, modeId: 'mode_multi_abyss', seats: Array.from({ length: 4 }, (_, i) => ({ seat: i, playerId: `p${i}`, name: `p${i}`, isBot: true, connected: true })),
      seed: S, data, log: { info() {}, debug() {}, warn() {}, error() {} }, scheduler: new VirtualScheduler(), botRehearsal: 0, botStrategy: strat, clientCombat: true, send: () => true, broadcast() {}, onEnd: (r) => { sum = r; } });
    for (const p of m.order) AI.setup(m, p);
    const base = m._applyBand; m._applyBand = function (ps, b, o) { const off = new Set([...(this.disabledBonds || []), ...(this.staticInactiveBonds || [])]), used = new Set(this.order.map((q) => q.bandId)); if (!queue.length) queue.push(...shuffle(only || ALL, S * 7 + ++turn)); let i = queue.findIndex((x) => !off.has(NEEDS[x]) && !used.has(x)); if (i < 0) { queue.push(...shuffle(only || ALL, S * 7 + ++turn)); i = queue.findIndex((x) => !off.has(NEEDS[x]) && !used.has(x)); } return base.call(this, ps, i < 0 ? b : queue.splice(i, 1)[0], o); };
    m._finishFinal = function (hidden, f) { const k = hidden ? '隐藏' : '首领'; if (!share[k] && this.bossPool) share[k] = this.order.map((p) => +(((p.stats?.bossDamage || 0) - (p._bd0 || 0)) / (this.bossPool.maxHp || 1)).toFixed(3)); for (const p of this.order) p._bd0 = p.stats?.bossDamage || 0; return Object.getPrototypeOf(this)._finishFinal.call(this, hidden, f); };
    m.start(); const out = m.order.map(() => 0), layer = {}; let r = 0, k = 0;
    while (!sum && k++ < 5e6) { if (m.phase === PHASE.PREP && m.round !== r) { r = m.round; m.order.forEach((p, i) => { if (p.alive) out[i] = r; }); layer[r] = m.order.map((p) => p.activatedLayers?.() || 0); } if (!m.sched.runNext()) break; }
    const row = { 种子: S, 策略: m.order.map((p) => data.bands[p.bandId]?.name), 停用: (m.disabledBonds || []).map((b) => data.bonds[b].name), 首领: data.bosses[m.bossId]?.name, 回合: m.round, 到: out, 命: m.order.map((p) => (p.alive ? p.lp : 0)), 过首领: !!(m.hiddenReached || sum?.victory), 过隐藏: !!sum?.hiddenCleared, 占比: share, 层13: layer[13] || layer[12] || null, 用: log.map((l) => l.length), 细: log.map((l) => l.slice(0, 40)), 错: (m.errors || []).slice(0, 3).map((e) => `${e.label}: ${e.message}`.slice(0, 160)), 秒: Math.round((Date.now() - t0) / 1000) };
    if (file) fs.appendFileSync(file, JSON.stringify(row) + '\n'); else console.log(JSON.stringify(row));
    try { m.dispose(); } catch { /* 收摊 */ }
  }
  process.exit(0);
}
