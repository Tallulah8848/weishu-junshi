// 玩法考.mjs — 量「照你说的玩」有多强：四人终极模拟，两个座位照指定玩法打，另外两个照平时打，同桌比。
// 常驻：标准输入每行 {"种子", "玩法": {…}|null, "策略": [名…], "几座": 1～4}，标准输出每行一局的结果。玩法 = null 就是四个座位都照平时打。
import { createInterface } from 'node:readline';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';
import { data, C, PHASE, Match, VirtualScheduler, bandId, DIY, PLAY, dump } from './军师脑.mjs';
import { NEEDS } from './指令.mjs';
import { prep } from './策略考.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url)), ARK = path.resolve(HERE, '..', 'alpha-ark'), REPO = process.env.SP_REPO;
const { defineBotStrategy } = await import(pathToFileURL(`${REPO}/server/match/botStrategyContract.js`).href);
const { makeAI } = await import(pathToFileURL(path.join(ARK, 'training', 'demo', 'upeval_ai.mjs')).href);
const AI = await makeAI({ REPO, data, cfg: { net: path.join(ARK, 'models', 'econ-v0.3.2').replaceAll('\\', '/'), genPorts: [], coreChoice: 'off', potential: 1, cultivate: { 6: 3, '*': 0 } } });
const quiet = { info() {}, debug() {}, warn() {}, error() {} };

export function game(o) {
  const t0 = Date.now(), log = [[], [], [], []], share = {}, S = o.种子; let sum = null;
  const half = o.几座 ?? 2, mine = (i) => !!o.玩法 && (half >= 4 || (half === 1 ? i === S % 4 : half === 3 ? i !== S % 4 : (i < 2) === (S % 2 === 0)));
  const strat = defineBotStrategy({ id: 'wanfa', base: AI.strategy, prepBegin: (m, ps) => prep(m, ps, log[Number(ps.playerId.slice(1))]) });
  const mode = 'mode_multi_abyss', m = new Match({ roomCode: 'WANFA', mode: 'coop', difficulty: data.config.modes[mode].difficulty, modeId: mode, seats: Array.from({ length: 4 }, (_, i) => ({ seat: i, playerId: `p${i}`, name: `p${i}`, isBot: true, connected: true })),
    seed: S, data, log: quiet, scheduler: new VirtualScheduler(), botRehearsal: 0, botStrategy: strat, clientCombat: true, send: () => true, broadcast() {}, onEnd: (r) => { sum = r; } });
  const seat = (p) => Number(p.playerId.slice(1));
  for (const p of m.order) { AI.setup(m, p); if (mine(seat(p))) p._want = o.玩法; }
  const base = m._applyBand; m._applyBand = function (ps, b, z) { const off = new Set([...(this.disabledBonds || []), ...(this.staticInactiveBonds || [])]); const want = mine(seat(ps)) ? (o.策略 || []).map(bandId).filter(Boolean).find((x) => !off.has(NEEDS[x])) : null; return base.call(this, ps, want || "band_bonus", { ...(z || {}), dedupe: false }); };
  // 自选：玩法里有莫菲丝 / 赤刃明霄陈的就带上，没有的听网络的
  const diy = m._diyChoice.bind(m); m._diyChoice = (p) => { if (!p._want) return diy(p); const names = new Set([...(p._want.必人 || []), ...(p._want.喜欢 || []).map((x) => x[0])]), t = DIY.tiers[5], picks = {}; for (const c of t?.cands || []) if (names.has(c.name)) { const s = t.slots.find((x) => !(x in picks)); if (s) picks[s] = c.pick; } if (!Object.keys(picks).length) return diy(p); p.setDiy(picks, { allowBot: true }); return Object.keys(picks); };
  m._finishFinal = function (hidden, f) { const k = hidden ? '隐藏' : '首领'; if (!share[k] && this.bossPool) share[k] = this.order.map((p) => +(((p.stats?.bossDamage || 0) - (p._bd0 || 0)) / (this.bossPool.maxHp || 1)).toFixed(3)); for (const p of this.order) p._bd0 = p.stats?.bossDamage || 0; return Object.getPrototypeOf(this)._finishFinal.call(this, hidden, f); };
  const seen = m.order.map(() => null), lp = {}, field = m.order.map(() => ({})); m.start(); const out = m.order.map(() => 0), layer = {}; let r = 0, k = 0;
  const snap = (p) => { const gd = p.gd || m.gd; return { 店: p.shop.level, 盟: Object.entries(p.bonds || {}).filter(([, x]) => x?.active).map(([b, x]) => [data.bonds[b]?.name || b, x.count, x.tier, Math.round(p.layers?.[b] || 0)]), 人: C.boardChess(p).map(([, q]) => (gd.isGolden(q.id) ? '★' : '') + (gd.chess(q.id)?.name || q.id)), 备: p.hand.filter((q) => q?.kind === 'chess').map((q) => (gd.isGolden(q.id) ? '★' : '') + (gd.chess(q.id)?.name || q.id)), ...(p._play ? { 凑: PLAY.report(p._play, m, p) } : {}) }; };
  /** 首领战前的整个局面，拿去给站位彩排复核。 */
  const whole = (p) => { const d = dump(m, p); for (const k of ['商店', '奖励', '指令', '悬赏', '待认']) delete d[k]; return { ...d, 模式: '联机', 地图: (p.gd || m.gd).stage(m.stageId)?.name, 首领: data.bosses[m.bossId]?.name, 隐藏首领: data.bosses[m.hiddenBossId]?.name, 策略: data.bands[p.bandId]?.name, 停用盟约: (m.disabledBonds || []).map((b) => data.bonds[b].name), 自选: [...(p._diyRecords?.values?.() || [])].filter((r) => r && !r.isGolden).map((r) => ({ 名: r.name, 阶: r.tier })) }; };
  let last = null;
  while (!sum && k++ < 5e6) {
    if (m.phase === PHASE.PREP && m.round !== r) { r = m.round; m.order.forEach((p, i) => { if (p.alive) out[i] = r; }); layer[r] = m.order.map((p) => p.activatedLayers?.() || 0); lp[r] = m.order.map((p) => (p.alive ? p.lp : 0)); }
    if (m.phase !== PHASE.PREP && last === PHASE.PREP) m.order.forEach((p, i) => { if (!p.alive) return; seen[i] = snap(p); if (m.round >= 14 && o.存) field[i][m.round] = whole(p); });      // 每次开打前记一眼
    last = m.phase; if (!m.sched.runNext()) break;
  }
  const row = { 种子: S, 玩法: o.玩法?.名 ?? null, 座: m.order.map((_, i) => mine(i)), 策略: m.order.map((p) => data.bands[p.bandId]?.name), 停用: (m.disabledBonds || []).map((b) => data.bonds[b].name), 首领: data.bosses[m.bossId]?.name, 回合: m.round, 到: out, 命: lp[r] || null, 命8: lp[8] || null, 过首领: !!(m.hiddenReached || sum?.victory), 过隐藏: !!sum?.hiddenCleared, 占比: share, 层13: layer[13] || layer[12] || null, 末: seen, ...(o.存 ? { 局面: field } : {}), 错: (m.errors || []).slice(0, 3).map((e) => `${e.label}: ${e.message}`.slice(0, 200)), 秒: Math.round((Date.now() - t0) / 1000) };
  try { m.dispose(); } catch { /* 收摊 */ }
  return row;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.stdout.write(JSON.stringify({ 就绪: true }) + '\n');
  for await (const line of createInterface({ input: process.stdin })) { if (!line.trim()) continue; let o = null; try { o = JSON.parse(line); process.stdout.write(JSON.stringify({ ...game(o), 号: o.号 }) + '\n'); } catch (e) { process.stdout.write(JSON.stringify({ 错误: String(e?.stack || e).slice(0, 600), 号: o?.号 }) + '\n'); } }
  process.exit(0);
}
