// 陪练.mjs — 在网页复刻版的引擎里开一局四人「终极模拟」，0 号座位交给外面的程序（悬浮窗的脑子）来玩，其余三个是 AI 队友。
// 标准输入每行一个 JSON 命令，标准输出每行一个 JSON 回答。用来考整条线：画面 → 记账 → 建议 → 照做。
//   {"开":{"种子":7,"策略":["复奏","陈"],"模式":"联机"}}     → 第一个要我操作的画面
//   {"做":[步骤…]}                                   → 照做，回新画面（没做成的列在 没做成）
//   {"选":第几张}                                    → 机变拿这张
//   {"站位":[{名,精锐,行,列,朝}…]}                    → 按这个摆
//   {"准备":true}                                    → 点准备，打完这回合，回下一个要我操作的画面；打完整局回 {"结束":{…}}。没发过「站位」就先用游戏自带的一键布阵；带上 照摆:true = 场上怎么摆的就怎么打（真客户端就是这样）
import { existsSync } from 'node:fs';
import { createInterface } from 'node:readline';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';
import { dump, view, relayout, setupOps, C, B, data, PHASE, Match, VirtualScheduler, pickDiy, bandId, DIY, itemId, score, netFor, lineup, blocked, tell, CMD } from './军师脑.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url)), ARK = path.resolve(HERE, '..', 'alpha-ark'), REPO = process.env.SP_REPO;
process.env.UPEVAL_BAND ??= 'band_amiya';
const { defineBotStrategy, LEGACY_BOT } = await import(pathToFileURL(`${REPO}/server/match/botStrategyContract.js`).href);
const { makeAI } = await import(pathToFileURL(path.join(ARK, 'training', 'demo', 'upeval_ai.mjs')).href);
const AI = await makeAI({ REPO, data, cfg: { net: process.env.MATE_NET || ['econ-v0.3.1', 'econ-v0.3.2'].map((n) => path.join(ARK, 'models', n)).find((p) => existsSync(p)).replaceAll('\\', '/'), genPorts: [], coreChoice: 'off', potential: 1, cultivate: { 6: 3, '*': 0 } } });
const MODES = { 单人: 'mode_single_20', 联机: 'mode_multi_abyss' };
const cn = (gd, id) => gd.chess(id)?.name || id, inm = (gd, id) => gd.item(id)?.name || id;

let g = null;
function open(o) {
  if (g) try { g.m.dispose(); } catch { /* 上一局 */ }
  const modeId = MODES[o.模式 || '联机'], solo = !/multi/.test(modeId); g = { wait: null, sum: null, share: {}, o };
  const me = defineBotStrategy({ id: 'me', base: LEGACY_BOT, decide: (m, ps, d) => {
    if (d.kind === 'band') { const want = (o.策略 || ['复奏']).map(bandId).find((b) => b && !m.bandTaken(b, ps.playerId)) || 'band_takecare'; m._applyBand(ps, want, { dedupe: true }); return true; }
    g.wait = d.kind; return true; } });
  const n = solo ? 1 : 4;
  const m = new Match({ roomCode: 'PEILIAN', mode: solo ? 'solo' : 'coop', difficulty: data.config.modes[modeId].difficulty, modeId, seats: Array.from({ length: n }, (_, i) => ({ seat: i, playerId: `p${i}`, name: `p${i}`, isBot: true, connected: true })),
    seed: o.种子 ?? 1, data, log: { info() {}, debug() {}, warn() {}, error() {} }, scheduler: new VirtualScheduler(), botRehearsal: 0, botStrategy: AI.strategy, botStrategySeats: { 0: me }, clientCombat: true, send: () => true, broadcast() {}, onEnd: (s) => { g.sum = s; } });
  g.m = m; g.ps = m.order[0];
  for (const p of m.order.slice(1)) AI.setup(m, p);
  setupOps(m, g.ps);
  const base = m._diyChoice.bind(m);
  m._diyChoice = (p) => { if (p !== g.ps) return base(p);
    const r = pickDiy({ 模式: o.模式 || '联机', 回合: 1, 策略: data.bands[p.bandId]?.name, 停用盟约: (m.disabledBonds || []).map((b) => data.bonds[b].name), 首领: data.bosses[m.bossId]?.name, 目标生命: p.lp, ...(o.可带 ? { 可带: o.可带 } : {}) });
    g.diy = r.带; const picks = {}; for (const w of r.带) { const t = DIY.tiers[w.阶], c = t.cands.find((x) => x.name === w.名), s = t.slots.find((x) => !(x in picks)); if (c && s) picks[s] = c.pick; }
    if (Object.keys(picks).length) p.setDiy(picks, { allowBot: true }); return Object.keys(picks); };
  // 每场首领战各人打掉血池的几成
  m._finishFinal = function (hidden, f) { const k = hidden ? '隐藏' : '首领'; if (!g.share[k] && this.bossPool) { const tot = this.order.reduce((s, p) => s + ((p.stats?.bossDamage || 0) - (p._bd0 || 0)), 0) || 1, pool = this.bossPool.maxHp || 1; g.share[k] = { 我: +(((g.ps.stats?.bossDamage || 0) - (g.ps._bd0 || 0)) / pool).toFixed(3), 占全队: +(((g.ps.stats?.bossDamage || 0) - (g.ps._bd0 || 0)) / tot).toFixed(3), 打掉: +(1 - Math.max(0, this.bossPool.hp) / pool).toFixed(3) }; for (const p of this.order) p._bd0 = p.stats?.bossDamage || 0; } return Match.prototype._finishFinal.call(this, hidden, f); };
  m.start(); return next();
}
function next() {
  const { m, ps } = g; g.wait = null; let k = 0;
  while (!g.wait && !g.sum && ps.alive && k++ < 5e6) if (!m.sched.runNext()) break;
  if (!g.wait) return { 结束: { 过首领: !!(m.hiddenReached || g.sum?.victory), 过隐藏: !!g.sum?.hiddenCleared, 回合: m.round, 我活着: !!ps.alive, 占比: g.share, 生命: ps.lp, 等级: ps.shop.level, 首领: data.bosses[m.bossId]?.name, 自选: g.diy || [], 策略: data.bands[ps.bandId]?.name, 出错: (m.errors || []).slice(0, 3).map((e) => `${e.label}: ${e.message}`.slice(0, 200)) } };
  return look();
}
/** 画面上能看到的东西（真游戏里也看得到的），字段名跟读图的结果一样。 */
function look() {
  const { m, ps } = g, gd = ps.gd || m.gd;
  const same = { 回合: m.round, 首领: data.bosses[m.bossId]?.name, 隐藏首领: m.round >= 15 ? data.bosses[m.hiddenBossId]?.name : null, 地图: gd.stage(m.stageId)?.name || m.stageId, 策略: data.bands[ps.bandId]?.name, 停用盟约: (m.disabledBonds || []).map((b) => data.bonds[b].name), 停用读全: true, 自选: g.diy || [], 镜像: m.round >= 14 && !!ps.mirror };
  if (g.wait === 'card') return { 画面: '机变', ...same, 机变牌: m.sp.cards.map((c) => ({ 名: c.name || (c.kind === 'item' ? inm(gd, c.id) : c.id), 类: c.kind === 'item' ? '装备' : c.kind, 说明: c.kind === 'item' ? '' : c.desc || '', 已拿: !m.spCardAvailable(c) })) };
  if (ps.commandDrafts?.length) return { 画面: '换指令', ...same, 指令牌: ps.commandDrafts[0].cards.map((id) => Object.values(data.bands).find((b) => (b.skills || []).some((x) => x.effectId === id))?.name) };
  const d = dump(m, ps), on = d.干员.filter((u) => u.场上), off = d.干员.filter((u) => !u.场上);
  return { 画面: '休整', ...same, 资金: d.资金, 目标生命: d.目标生命, 商店等级: d.商店等级, 升级费用: d.升级费用, 免费刷新: d.免费刷新, 冻结: d.冻结, 商店: d.奖励 ? [] : d.商店, 商店被挡: !!d.奖励, 奖励: d.奖励?.项 || [], 奖励源: d.奖励?.源 || null, 盟约: d.盟约,
    场上: on.map((u) => ({ ...u, 买于: undefined })), 备战席: off.map((u) => ({ ...u, 买于: undefined })), 名单可信: true, 备战阶: seats().map((p) => (p?.kind === 'chess' ? gd.tierOf(p.id) : p?.kind === 'token' ? ownTier(p) : 0)), 备战真名: seats().map((p) => (p?.kind === 'chess' ? cn(gd, p.id) : p?.kind === 'token' ? '召' + p.id : null)), 场上阶: badges(), 已上场: on.length, 人数上限: ps.deployCap, 装备栏: d.装备栏 };
}
/** 召唤物的主人几阶：它站在备战席上时，头上顶的是主人的阶数牌（真机录像里看到的）。 */
const ownTier = (p) => { const gd = g.ps.gd || g.m.gd, o = C.boardChess(g.ps).map(([, x]) => x).find((x) => x.uid === p.ownerUid); return o ? gd.tierOf(o.id) : 0; };
/** 场上每个人头上的阶数牌；召唤物也顶着主人的阶数（真机如此）。 */
const badges = () => { const { m, ps } = g, gd = ps.gd || m.gd, own = new Map(C.boardChess(ps).map(([, p]) => [p.uid, gd.tierOf(p.id)])); return [...ps.board].flatMap(([k, p]) => { const t = p.kind === 'chess' ? gd.tierOf(p.id) : own.get(p.ownerUid); if (!t) return []; const [r, c] = k.split(',').map(Number); return [{ 阶: t, 行: r, 列: c, 召: p.kind !== 'chess', 真名: p.kind === 'chess' ? cn(gd, p.id) : '召' + p.id, 背: p.dir === 'UP' }]; }); };
/** 备战席 10 格，从左到右：真游戏里第一个来的站最右边，后来的往左排。 */
const seats = () => Array.from({ length: 10 }, (_, i) => g.ps.hand[i] || null);
/** 点开一个人看详情：格 = 备战席左数第几格（0 起），-1 = 场上那些里的第 n 个。 */
function peek(i, n = 0) { const gd = g.ps.gd || g.m.gd, p = i >= 0 ? seats()[i] : C.boardChess(g.ps).map(([, x]) => x)[n]; return p?.kind === 'chess' ? { 类: '干员', 名: cn(gd, p.id), 精锐: !!gd.isGolden(p.id) } : null; }
function find(name, gold, where, wear) {
  const { m, ps } = g, gd = ps.gd || m.gd;
  const l = [...C.boardChess(ps).map(([, p]) => ({ p, on: 1 })), ...[...ps.hand, ...ps.temp].filter((p) => p?.kind === 'chess').map((p) => ({ p, on: 0 }))].filter(({ p }) => cn(gd, p.id) === name && (gold == null || !!gd.isGolden(p.id) === !!gold));
  if (where === '备战') l.sort((a, b) => a.on - b.on); if (where === '场上') l.sort((a, b) => b.on - a.on);
  if (wear) { const w = [...wear].sort().join(), hit = l.find(({ p }) => (p.items || []).map((x) => inm(gd, x.id)).sort().join() === w); if (hit) return hit.p; } return l[0]?.p || null;
}
/** 原版脑子看着真实局面（不经过画面和账本）这一刻会说什么。用来核对军师有没有走样。 */
function truth() {
  const { m, ps } = g, N = netFor(ps.bandId);
  if (g.wait === 'card') {
    const avail = m.sp.cards.map((c, i) => (m.spCardAvailable(c) ? i : -1)).filter((i) => i >= 0);
    const cands = C.enumerate(m, ps, C.context(m, ps), 'card', { cards: m.sp.cards, available: avail, killChance: (k) => { try { return B.bountyKillChance(m, ps, k); } catch { return 0.5; } } });
    const t = cands.length > 1 ? score(N, m, ps, 'card', cands, { refreshes: 0, buys: 0, sells: 0, steps: 0 }, lineup(m, ps)) : { a: 0, p: [1] };
    const c = m.sp.cards[cands[t.a].act.idx]; return { 做: c.name || inm(ps.gd || m.gd, c.id), 把握: +t.p[t.a].toFixed(2) };
  }
  if (g.mem?.r !== m.round) g.mem = { r: m.round, st: { refreshes: 0, buys: 0, sells: 0, steps: 0 }, froze: false, fielded: new Set(), benched: new Set(), linked: new Set() };
  const M = g.mem, phase = ps.offers?.length && !blocked(ps) ? 'offer' : 'econ';
  let cands = C.enumerate(m, ps, C.context(m, ps), phase, { frozeThisPrep: M.froze, fielded: M.fielded, benched: M.benched, linked: M.linked });
  if (phase === 'econ') cands = cands.filter((c) => !(c.act.kind === 'sell' && ps.find(c.act.uid)?.piece?.kind === 'item'));
  const t = score(N, m, ps, phase, cands, M.st, lineup(m, ps)), l = cands.map((c, i) => [t.p[i], c]).sort((a, b) => b[0] - a[0]);
  return { 做: tell(m, ps, l[0][1]).做, 把握: +l[0][0].toFixed(2), 其次: l[1] ? tell(m, ps, l[1][1]).做 : null, 其次把握: l[1] ? +l[1][0].toFixed(2) : 0 };
}
/** 做成一步，真实那边的记忆也跟着走。 */
function walked(s, uid) { const M = g.mem; if (!M) return; M.st.steps++; if (['买', '买装备'].includes(s.类)) M.st.buys++; if (s.类 === '卖') M.st.sells++; if (s.类 === '刷新') M.st.refreshes++; if (s.类 === '冻结') M.froze = true; if (s.类 === '上场') M.fielded.add(uid); if (s.类 === '换下') M.benched.add(uid); if (s.类 === '配对') M.linked.add(uid); }
function doSteps(steps) {
  const { m, ps } = g, gd = ps.gd || m.gd, bad = []; let last = null; const ok = (r) => { last = r; return C.okR(r); };
  for (const s of steps) {
    let done = false, uid = null; last = null;
    try {
      switch (s.类) {
        case '买': case '买装备': { const same = (i) => { const x = ps.shop.slots[i]; return x && !x.sold && (x.kind === 'item' ? inm(gd, x.id) : cn(gd, x.id)) === s.名; }, w = view(ps), i = same(w[s.格 - 1]) ? w[s.格 - 1] : w.find(same); if (i != null) done = ok(ps.buy(i)); break; }      // 前面漏了一步，格子可能挪了：人是看着名字点的
        case '卖': { const p = find(s.名, s.精锐, s.在场 ? '场上' : '备战', s.带); done = !!p && ok(ps.sell(p.uid)); break; }
        case '升级': done = ok(ps.levelUp()); break;
        case '刷新': done = ok(ps.refresh()); break;
        case '冻结': done = ok(ps.freeze()); break;
        case '拿奖励': { const x = ps.offers?.[0]?.slots?.[s.格 - 1]; if (x && !x.sold && (x.kind === 'item' ? inm(gd, x.id) : cn(gd, x.id)) === s.名) done = ok(ps.pickReward(s.格 - 1)); break; }
        case '放弃奖励': ps.offers.shift(); ps.dirty?.(); done = true; break;
        case '上场': { const p = find(s.名, s.精锐, '备战', s.带); uid = p?.uid; done = !!p && C.apply(m, ps, { act: { kind: 'field', uid: p.uid } }); break; }
        case '换下': { const p = find(s.名, s.精锐, '场上', s.带); uid = p?.uid; done = !!p && C.apply(m, ps, { act: { kind: 'bench', uid: p.uid } }); break; }
        case '装备': { const it = [...ps.temp, ...ps.hand].filter((p) => p?.kind === 'item' && inm(gd, p.id) === s.名).sort((a, b) => (!!gd.item(b.id)?.isGolden === !!s.进阶) - (!!gd.item(a.id)?.isGolden === !!s.进阶))[0], p = find(s.给, s.给精锐, '场上', s.给带); done = !!it && !!p && ok(ps.equip(it.uid, p.uid)); break; }
        case '指令': {
          const w = view(ps), is = (x) => x && !x.sold && (x.kind === 'item' ? inm(gd, x.id) : cn(gd, x.id)) === s.给, p = s.对 === '干员' ? find(s.给, s.给精锐, s.在场 ? '场上' : '备战') : null, i = s.对 === '店' ? (is(ps.shop.slots[w[s.格 - 1]]) ? w[s.格 - 1] : ps.shop.slots.findIndex(is)) : -1;
          const t = s.对 === '干员' ? p && { uid: p.uid } : s.对 === '店' ? i >= 0 && { slot: i } : s.对 === '地' ? { row: s.行, col: s.列 } : {}; done = !!t && ok(ps.useCommand(s.编号, t)); break; }
        case '配对': { const a = find(s.名, null, '场上'), b = find(s.给, null, '场上'); uid = a?.uid; done = !!a && !!b && C.apply(m, ps, { act: { kind: 'link', source: a.uid, target: b.uid } }); break; }
        case '结束': done = true; break;
        default: break;
      }
    } catch (e) { s.错 = String(e.message).slice(0, 120); }
    if (done && !['结束', '指令'].includes(s.类)) walked(s, uid);
    if (!done) bad.push({ 类: s.类, 名: s.名, 给: s.给, 错: s.错 || (last ? JSON.stringify(last).slice(0, 160) : '没找到'), 手牌: ps.hand.map((p) => !p ? '空' : p.kind === 'chess' ? cn(gd, p.id) : p.kind === 'item' ? '装备' + inm(gd, p.id) : `${p.kind}:${gd.token?.(p.id)?.name || p.id}`).join(' '), 临时: ps.temp.filter(Boolean).map((p) => p.kind === 'item' ? inm(gd, p.id) : p.kind === 'chess' ? cn(gd, p.id) : p.kind).join(' '), 钱: ps.shop.gold ?? ps.gold });
  }
  return bad;
}
/** 像真客户端那样一下一下地动（考自动代打用）。座 = 备战席左数第几格（0 起），地 = [行, 列]，格 = 店里从左数第几格（0 起）。返回 {成, 错}。 */
function poke(o) {
  const { m, ps } = g, at = (w) => (w?.座 != null ? ps.hand[w.座] : w?.地 ? ps.board.get(`${w.地[0]},${w.地[1]}`) : null); let r = null, uid = null;
  const gear = () => [...ps.temp, ...ps.hand].filter((p) => p?.kind === 'item');
  try {
    switch (o.类) {
      case '买': r = ps.buy(view(ps)[o.格]); break;
      case '升级': r = ps.levelUp(); break;
      case '刷新': r = ps.refresh(); break;
      case '冻结': r = ps.freeze(); break;
      case '奖励': r = ps.pickReward(o.格); break;
      case '卖': { const p = at(o); uid = p?.uid; r = p ? ps.sell(p.uid) : { ok: false, 说: '那儿没人' }; break; }
      case '搬': { const p = at(o.从); uid = p?.uid; r = !p ? { ok: false, 说: '那儿没人' } : o.到.座 != null ? ps.move(p.uid, { area: 'hand', idx: o.到.座 }) : ps.move(p.uid, { area: 'board', row: o.到.地[0], col: o.到.地[1] }, o.朝 || 'RIGHT'); break; }
      case '装备': { const it = gear()[o.第], p = at(o.到); r = it && p?.kind === 'chess' ? ps.equip(it.uid, p.uid) : { ok: false, 说: '没给到人' }; break; }
      case '指令': { const p = o.到 && at(o.到), t = o.店 != null ? { slot: view(ps)[o.店] } : p ? { uid: p.uid } : o.到?.地 ? { row: o.到.地[0], col: o.到.地[1] } : {}; r = ps.command ? ps.useCommand(ps.command.currentEffectId, t) : { ok: false, 说: '没有指令' }; break; }
      default: break;
    }
  } catch (e) { r = { ok: false, 说: String(e.message).slice(0, 160) }; }
  const ok = !!r && C.okR(r); if (ok && o.类 === '搬' && uid != null && g.mem) (o.到.座 != null ? g.mem.benched : g.mem.fielded).add(uid);
  return { 成: ok, 错: ok ? null : JSON.stringify(r).slice(0, 200) };
}
/** 能放人的格子：近战 / 远程各是哪些（拖人的时候画面上变绿的那些）。 */
const greens = (w) => { const { ps } = g, p = w.座 != null ? ps.hand[w.座] : ps.board.get(`${w.地[0]},${w.地[1]}`), l = []; if (p) for (let r = 9; r <= 12; r++) for (let c = 0; c <= 10; c++) try { if (ps._legal(p, r, c)) l.push([r, c]); } catch { /* 不能放 */ } return l; };
function place(plan) {
  const { m, ps } = g, used = new Set(), want = [], gone = []; let miss = 0;
  for (const x of plan) { const p = C.boardChess(ps).map(([, q]) => q).find((q) => !used.has(q.uid) && cn(ps.gd || m.gd, q.id) === x.名 && !!(ps.gd || m.gd).isGolden(q.id) === !!x.精锐); if (p) { used.add(p.uid); want.push([p.uid, x.行, x.列, x.朝 || 'RIGHT']); } else { miss++; const h = find(x.名, !!x.精锐, '备战'); gone.push(`${x.精锐 ? '★' : ''}${x.名} 不在场上（${h ? '在备战席' : '手上没有'}）`); } }
  for (let k = 0; k < 8; k++) { let moved = false; for (const [u, r, c, d] of want) { const loc = ps.find(u); if (!loc || (loc.area === 'board' && loc.key === `${r},${c}` && (loc.piece.dir || 'RIGHT') === d)) continue; try { if (C.okR(ps.move(u, { area: 'board', row: r, col: c }, d))) moved = true; } catch { /* 下一轮再试 */ } } if (!moved) break; }
  const gd = ps.gd || m.gd, off = [...gone];
  for (const [u, r, c, d] of want) { const l = ps.find(u); if (l && l.key === `${r},${c}` && (l.piece.dir || 'RIGHT') === d) continue; let why = null; try { why = ps.move(u, { area: 'board', row: r, col: c }, d); } catch (e) { why = String(e.message); } const x = ps.board.get?.(`${r},${c}`) || ps.board[`${r},${c}`]; off.push(`${cn(gd, l?.piece?.id)}→${r},${c},${d} 现在 ${l?.key},${l?.piece?.dir} 那格 ${x ? (x.kind === 'chess' ? cn(gd, x.id) : x.kind + ':' + x.id) : '空'} ${JSON.stringify(why)?.slice(0, 90)}`); }
  g.offs = off; if (gone.length) off.push('现在场上：' + C.boardChess(ps).map(([, q]) => (gd.isGolden(q.id) ? '★' : '') + cn(gd, q.id)).join('、') + `（上限 ${ps.deployCap}）`); return want.length + miss - want.filter(([u, r, c, d]) => { const l = ps.find(u); return l && l.key === `${r},${c}` && (l.piece.dir || 'RIGHT') === d; }).length;
}
function ready(laid) {
  const { m, ps } = g; if (!laid) relayout(m, ps);
  m.autoPickPersonalChoice?.(ps, 'bot'); ps.autoPickCommands?.(); ps.resolveTemp(); const r = ps.setReady(true); if (!C.okR(r)) { ps.offers = []; ps.setReady(true); } return next();
}

export { open, next, look, doSteps, place, ready, truth };
export const now = () => g;
process.stdout.on('error', () => process.exit(0));
const say = (o) => process.stdout.write(JSON.stringify(o) + '\n'), MAIN = !!process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (MAIN) say({ 就绪: true });
if (MAIN) for await (const line of createInterface({ input: process.stdin })) {
  if (!line.trim()) continue; let q = null;
  try {
    q = JSON.parse(line); let r;
    if (q.开) r = open(q.开);
    else if (q.做) { const bad = doSteps(q.做); r = { ...look(), 没做成: bad }; }
    else if (q.原版) r = truth();
    else if (q.底) { const M = g.mem?.r === g.m.round ? g.mem : null; r = { 底: dump(g.m, g.ps, {}, M ? { fielded: M.fielded, benched: M.benched, linked: M.linked, steps: M.st.steps } : null) }; }
    else if (q.点开 != null) r = { 点开: peek(q.点开, q.第) };
    else if (q.点) { const x = poke(q.点); r = { ...look(), 动: x }; }
    else if (q.绿) r = { 绿: greens(q.绿) };
    else if (q.换 != null) { const d = g.ps.commandDrafts?.[0]; if (d) g.ps.pickCommand(d.id, q.换); r = look(); }
    else if (q.选 != null) { g.m._applyCard(g.ps, q.选); r = next(); }
    else if (q.站位) { g.laid = true; r = { 没摆成: place(q.站位), 哪几个: g.offs }; }
    else if (q.准备) { const l = g.laid || !!q.照摆; g.laid = false; r = ready(l); }
    else r = look();
    say({ ...r, 号: q.号 });
  } catch (e) { say({ 错: String(e?.stack || e).slice(0, 900), 号: q?.号 }); }
}
void PHASE; void itemId;
