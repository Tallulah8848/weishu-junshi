// 军师脑.mjs — 把「画面上看到的局面」变成一串建议：买谁、卖谁、升级、刷新、上场、换下、装备给谁、奖励拿哪个、机变选哪张、带不带自选。
//
// 脑子是 alpha-ark 的网络（只读它的文件，在 ../alpha-ark），权重可以换成我们在联机终极里继续练的（../脑子/*.json）。
// 用法：node 军师脑.mjs   常驻。标准输入每行一个 JSON 问题，标准输出每行一个 JSON 回答（先出一行 {"就绪":true}）。
//   {"问":"休整","局面":{…}}            → {步骤:[{做,类,名,…,把握}], 停, 停因, 上场:[…], 胜算, 备选:[…]}
//   {"问":"机变","局面":{…},"牌":[{名,已拿}]} → {选:名字, 排名:[[名字,把握]…]}
//   {"问":"自选","局面":{…}}            → {带:[{阶,名,技能,模组}…]}
//   {"问":"换指令","局面":{…},"牌":[策略名]} → {第几张, 名, 指令}      {"问":"选组","局面":{…},"组":[[盟约…],[盟约…]]} → {第几组, 值}
//   {"问":"记账","局面":{…},"做":[…]}    → {局面:新局面, 没记上:[…]}   （合成、退装备都按游戏规则算）
// 局面的写法见 build()。只算账，不碰游戏。
import { fileURLToPath, pathToFileURL } from 'node:url';
import { createInterface } from 'node:readline';
import path from 'node:path';
import fs from 'node:fs';
import { patchAbyss } from './敌人表.mjs';
import { make as makeCmd } from './指令.mjs';
import { forward as quick, fast } from './算得快.mjs';
import { make as makePlay } from './玩法.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ARK = path.resolve(HERE, '..', 'alpha-ark');
const REPO = path.join(ARK, 'third_party', 'Stronghold-Protocol-dev').replaceAll('\\', '/');
const VERSION = 'act3autochess@V3_1_1';
// 网络训练时用的开关，少一个输入就对不上
const SW = { SP_REPO: REPO, ECON_VERSION: VERSION, ECON_MODE: 'mode_multi_abyss', ECON_MORPHFEAT: '1', ECON_DIY: '1', ECON_DIY_POOL: path.join(ARK, 'data', 'pool', 'diy_pool.json'), ECON_DIY_TIERS: '5',
  ECON_NO_ITEM_SELL: '1', ECON_OFFER_WAIT: '1', SH_ITEM_ROW: '1', ECON_ITEM_DESTROY: '0', ECON_OFFER_FEAT: '1', ECON_MERGE_FEAT: '1', SH_MAP_FEAT: '1', ECON_CMD_CAND: process.env.ECON_CMD_CAND || '0' };
for (const [k, v] of Object.entries(SW)) process.env[k] = v;
if (!process.argv.includes('--version')) process.argv.push('--version', VERSION);
const R = (p) => import(pathToFileURL(`${REPO}/${p}`).href);
const E = (p) => import(pathToFileURL(path.join(ARK, 'training', 'econ', p)).href);

await R('tools/versions/runtime.mjs');
const [{ Match }, { VirtualScheduler }, { getData }, B, W, { SharedPool, bannedChessForBonds }, { frontOf }, { PHASE }, { checkLoadout }, { createRng, deriveSeed }] = await Promise.all([
  R('server/match/Match.js'), R('server/match/scheduler.js'), R('server/data.js'), R('server/match/bot.js'), R('server/match/waves.js'), R('server/match/pool.js'), R('server/sim/dir.js'),
  R('shared/constants.js'), R('shared/protocol.js'), R('server/sim/rng.js')]);
const quiet = { warn() {}, error() {}, info() {}, debug() {} };
export const data = patchAbyss(getData({ log: quiet }));      // 官方 12-23 晚上加难后的敌人数值
// 打分表里没有的人（只有策略会送的“暴躁铁皮”：精锐时伤害全场第三，以前一直被当成 0）。不改 alpha-ark 的文件，它读表的时候替它接上
const 原读 = fs.readFileSync;
fs.readFileSync = function (f, ...a) { const s = 原读.call(this, f, ...a); if (typeof s !== 'string' || !/cycle_dps2\.json$/.test(String(f))) return s; try { const t = JSON.parse(s), x = JSON.parse(原读(path.join(HERE, '..', '脑子', '补打分.json'), 'utf8')); for (const [k, v] of Object.entries(x)) t.ops[k] ??= v; return JSON.stringify(t); } catch { return s; } };
const C = await E('full/cands.mjs');
const A = await E('full/attn/attn.mjs');
const { bountyCard, tacticCard } = await R('server/match/choices.js');
const { makeDiy } = await E('full/diy.mjs');
const { scoreLineup } = await E('score7.mjs'); fs.readFileSync = 原读;
const V = C.vocab(data);
const TOK = await A.makeTokenizer({ REPO, C, V });
const DIY = await makeDiy({ REPO, data });
export const CMD = await makeCmd({ REPO, C, data, B });
export const PLAY = await makePlay({ REPO, ARK: ARK.replaceAll('\\', '/'), data, C, scoreLineup });      // 「照你说的玩」
const LOADOUT = JSON.parse(fs.readFileSync(path.join(ARK, 'data', 'loadout_v3_1_1.json'), 'utf8'));
export { C, A, B, W, V, DIY, TOK, Match, VirtualScheduler, PHASE, frontOf };

// ---------------------------------------------------------------- 名字 ↔ 编号
const T = (x) => (x == null ? '' : String(x).trim());
const byName = { chess: new Map(), item: new Map(), bond: new Map(), band: new Map(), boss: new Map(), stage: new Map() };
for (const [id, c] of Object.entries(data.chess)) if (!c.isHidden) { const k = `${c.name}|${c.isGolden ? 1 : 0}`; if (!byName.chess.has(k)) byName.chess.set(k, c.id || id); }
for (const [id, c] of Object.entries(data.chess)) if (c.isHidden) { const k = `${c.name}|${c.isGolden ? 1 : 0}`; if (!byName.chess.has(k)) byName.chess.set(k, c.id || id); }      // 商店里没有、只有策略会送的（“暴躁铁皮”）：看见了也得认识
for (const [id, c] of Object.entries(data.items)) { const k = `${c.name}|${c.isGolden ? 1 : 0}`; if (!byName.item.has(k)) byName.item.set(k, c.id || id); }
for (const [id, c] of Object.entries(data.bonds)) byName.bond.set(c.name, c.id || id);
for (const [id, c] of Object.entries(data.bands)) byName.band.set(c.name, c.id || id);
for (const [id, c] of Object.entries(data.bosses)) byName.boss.set(c.name, [...(byName.boss.get(c.name) || []), c.id || id]);
for (const [id, c] of Object.entries(data.stages)) if (c.name) byName.stage.set(c.name, c.id || id);
export const bondId = (n) => byName.bond.get(T(n)) || (data.bonds[n] ? n : null);
export const bandId = (n) => byName.band.get(T(n)) || (data.bands[n] ? n : null);
export const itemId = (n, up = false) => (data.items[n] ? n : byName.item.get(`${T(n)}|${up ? 1 : 0}`) || byName.item.get(`${T(n)}|${up ? 0 : 1}`) || null);
export const chessId = (n, gold = false) => (data.chess[n] ? n : byName.chess.get(`${T(n)}|${gold ? 1 : 0}`) || null);
/** 首领名：全名、只写「胄」「昆图斯」「萨米」都认。 */
const plain = (n) => T(n).replace(/^假想敌[:：]?/, '').replace(/[“”"「」\s]/g, '');
const bossId = (n, pool) => { if (data.bosses[n]) return n; const k = plain(n); if (!k) return null;
  const all = Object.entries(data.bosses), l = all.filter(([, b]) => plain(b.name) === k).concat(all.filter(([, b]) => plain(b.name).includes(k) || k.includes(plain(b.name)))).map(([id]) => id);
  return l.find((x) => pool.includes(x)) || l[0] || null; };
const DIR = { 右: 'RIGHT', 左: 'LEFT', 上: 'UP', 下: 'DOWN' };
const MODES = { 单人: 'mode_single_20', 联机: 'mode_multi_abyss' };

// ---------------------------------------------------------------- 局面 → 引擎里停在休整期的一局
/**
 * 局面：{ 模式:'联机'|'单人', 回合, 地图?, 首领?, 隐藏首领?, 策略, 资金, 目标生命, 商店等级, 升级费用?, 免费刷新?, 冻结?, 停用盟约:[名],
 *   商店:[{名, 类:'干员'|'装备', 价?, 已售?, 进阶?}|null …], 奖励?:{项:[{名,类,精锐?,进阶?,已拿?}], 源?}, 场上人数上限?,
 *   干员:[{名, 精锐, 场上, 装备:[{名,进阶}|名], 行?, 列?, 朝?, 买于?, 号?, 挨着?, 上过?, 下过?, 配过?}], 装备栏:[{名,进阶}|名], 盟约:{名:{层数}}, 自选:[{阶,名}],
 *   已买?, 已刷?, 已卖?, 已走?, 悬赏?:[{名,剩}], 待认?:[{类,可能:[名]}] }
 * 号 = 这个人的固定编号（换画面也不变）；记 = 他身上的附加记录（卖价被改过之类）；挨着 = 要挨着哪个号站；上过 / 下过 / 配过 = 这个休整期里刚上场 / 刚换下 / 刚配过对，免得来回折腾。原版网络是带着这些记忆做决定的。
 */
const BORN = Date.now().toString(36); let NO = 0;
const noOf = (p) => (p._no ??= `${BORN}-${++NO}`);
export function build(q) {
  const modeId = MODES[q.模式] || q.模式 || MODES.联机, mode = data.config.modes[modeId], solo = !/multi/.test(modeId);
  const m = new Match({ roomCode: 'JUNSHI', mode: solo ? 'solo' : 'coop', difficulty: mode.difficulty, modeId, seats: (solo ? [0] : [0, 1, 2, 3]).map((i) => ({ seat: i, playerId: `p${i}`, name: `p${i}`, isBot: true, connected: true })),
    seed: q.种子 ?? 20261224, data, log: quiet, scheduler: new VirtualScheduler(), botRehearsal: 0, send: () => true, broadcast() {}, onEnd() {} });
  const ps = m.order[0], gd0 = m.gd, warn = [];
  m.round = Math.max(1, q.回合 || 1); m.phase = PHASE.PREP;
  if (q.地图) { const id = byName.stage.get(T(q.地图)) || (/^m\d+$/.test(q.地图) ? `act3autochess_${q.地图}` : q.地图); if (gd0.stage(id)) { m.stageId = id; m.stage = gd0.stage(id); } else m.mapFeatUnknown = true; } else m.mapFeatUnknown = true;
  const FAP = Object.keys(data.bosses).filter((x) => !['boss_8', 'boss_9', 'boss_10', 'boss_14', 'boss_15', 'boss_16'].includes(x)), HCP = Object.keys(data.bosses).filter((x) => !FAP.includes(x));
  if (q.首领) { const b = bossId(q.首领, FAP); if (b) m.bossId = b; else warn.push(`不认识首领「${q.首领}」`); }
  if (q.隐藏首领) { const b = bossId(q.隐藏首领, HCP); if (b) m.hiddenBossId = b; }
  // 停用的盟约决定卡池里有谁
  // 画面上出现过的人是铁证：他要是「全部盟约都停用、不该出现」，说明停用盟约看错了，把他的核心盟约放开
  let off = (q.停用盟约 || []).map(bondId).filter(Boolean);
  { const seen = [...(q.商店 || []), ...(q.干员 || []), ...(q.奖励?.项 || []), ...(q.见过 || []).map((n) => ({ 名: n }))].map((x) => x && chessId(x.名, false)).filter(Boolean);
    for (const id of seen) { const rec = gd0.chess(id), set = new Set([...off, ...(mode.inactiveBondIds || [])]); if (!rec || rec.isDiy || !gd0.bondsExclude(rec, set)) continue;
      const free = (rec.bonds || []).filter((x) => off.includes(x)), core = free.filter((x) => data.bonds[x]?.isCore); const open = core.length ? core : free; off = off.filter((x) => !open.includes(x));
      if (open.length) warn.push(`有${rec.name}在，说明【${open.map((x) => data.bonds[x].name).join('、')}】没停用`); } }
  m.staticInactiveBonds = [...(mode.inactiveBondIds || [])];
  m.disabledBonds = off.sort(); m.bannedChess = bannedChessForBonds(gd0, m.disabledBonds, m.staticInactiveBonds); m.pool = new SharedPool(gd0, { banned: m.bannedChess });
  if (m.bondChoice) m.bondChoice.picked = 0;
  // 练度按训练时的假设（潜能 1、六星专精 3），技能和模组用固定配置
  setupOps(m, ps);
  ps.bandId = bandId(q.策略) || 'band_bonus';
  if (q.策略 && !bandId(q.策略)) warn.push(`不认识策略「${q.策略}」`);
  // 自选：带进来的那几个
  const picks = {}; const want = q.自选 || [];
  for (const w of want) { const t = DIY.tiers[w.阶 || 5]; const c = t?.cands.find((x) => x.name === T(w.名)); const s = t?.slots.find((x) => !(x in picks)); if (c && s) picks[s] = c.pick; else warn.push(`自选「${w.名}」不在军师认识的名单里`); }
  if (Object.keys(picks).length) { ps.setDiy(picks, { allowBot: true }); }
  m._applyDiyBring(ps, Object.keys(picks));
  const gd = ps.gd || m.gd;
  const diyOf = (n, gold) => { for (const [sid, r] of ps._diyRecords || []) if (r?.name === T(n) && !!r.isGolden === !!gold) return sid; return null; };
  const cid = (n, gold) => diyOf(n, gold) || chessId(n, gold);
  // 资源
  ps.lp = q.目标生命 ?? 25; ps.funds = q.资金 ?? 0; ps.alive = true;
  ps.shop.level = Math.max(1, q.商店等级 || 1); ps.shop.upgradePrice = q.升级费用 ?? gd.upgradeBase(ps.shop.level) ?? 0; ps.shop.freeRefreshes = q.免费刷新 || 0; ps.shop.frozen = !!q.冻结;
  ps.stats.gold = q.已花 || 0; ps.round.refreshes = q.已刷 || 0; ps.round.buys = q.已买 || 0; ps.round.sells = q.已卖 || 0;
  // 干员
  const pieces = [];
  for (const u of q.干员 || []) {
    const id = cid(u.名, u.精锐); if (!id) { warn.push(`不认识干员「${u.名}」`); continue; }
    const p = ps.newPiece('chess', id); p.poolCopies = u.精锐 ? gd.mergeCount(gd.baseIdOf(id)) : 1; p.boughtRound = u.买于 ?? Math.max(1, m.round - 1); p.dir = DIR[u.朝] || u.朝 || 'RIGHT';
    p.items = (u.装备 || []).map((x) => itemId(x.名 ?? x, x.进阶)).filter(Boolean).map((i) => ps.newPiece('item', i));
    p._src = u; p._slot = u.场上 ? null : u.格 ?? null; if (u.号) p._no = u.号; if (u.记) p.meta = { ...(p.meta || {}), ...structuredClone(u.记) }; pieces.push(p);
  }
  m.pool.entries && takeCopies(m, gd, pieces);
  const cap = q.场上人数上限; if (cap) ps.deployCapBonus = cap - gd.deployCap;
  ps.hand = new Array(10).fill(null); ps.temp = new Array(5).fill(null); ps.board = new Map();
  let h = 0; const stow = (p) => { if (h < 10) ps.hand[h++] = p; else ps.temp.push(p); };
  const field = pieces.filter((p) => p._src.场上), bench = pieces.filter((p) => !p._src.场上);
  bench.forEach(stow);
  // 装备栏先占位（装备进 temp 前 5 格）
  (q.装备栏 || []).map((x) => itemId(x.名 ?? x, x.进阶)).filter(Boolean).forEach((id, i) => { const p = ps.newPiece('item', id); if (i < 5) ps.temp[i] = p; else ps.temp.push(p); });
  ps._deployMap = null; ps._deployField = undefined;
  // 有坐标的先按坐标放，其余找空位，再按自带办法排一次
  const lost = [];
  for (const p of field) { const u = p._src, k = `${u.行},${u.列}`; if (u.行 != null && u.列 != null && !ps.board.has(k) && legal(ps, p, u.行, u.列)) ps.board.set(k, p); else lost.push(p); }
  for (const p of lost) { let ok = false; for (let r = 9; r <= 12 && !ok; r++) for (let c = 2; c <= 10 && !ok; c++) if (!ps.board.has(`${r},${c}`) && legal(ps, p, r, c)) { ps.board.set(`${r},${c}`, p); ok = true; } if (!ok) stow(p); }
  // 层数
  ps.layers = {}; for (const [n, x] of Object.entries(q.盟约 || {})) { const b = bondId(n); if (b) ps.layers[b] = Number(x?.层数 ?? x) || 0; }
  markPaid(ps);
  ps.recompute();
  if (lost.length) relayout(m, ps);
  // 召唤物也占备战席的格子（傀影的分身、无人机这类），不算进去会以为还有空位
  if (!q.召唤物已摆) { for (const [, p] of C.boardChess(ps)) try { ps.grantTokensFor(p); } catch { /* 没有召唤物 */ } ps.recompute(); }
  // 配对和本回合的记忆
  const byNo = new Map(pieces.map((p) => [noOf(p), p])), was = { fielded: new Set(), benched: new Set(), linked: new Set() }; ps._econLinks = new Map();
  for (const p of pieces) { const u = p._src, t = u.挨着 && byNo.get(u.挨着); if (u.挨着 && t !== p) ps._econLinks.set(p.uid, t ? t.uid : `没了${p.uid}`); if (u.上过) was.fielded.add(p.uid); if (u.下过) was.benched.add(p.uid); if (u.配过) was.linked.add(p.uid); }
  { const src = new Set([...ps._econLinks.values()]); let k = 0; for (const p of pieces) if (p._src.被挨 && !src.has(p.uid)) ps._econLinks.set(`没了${++k}`, p.uid); while (ps._econLinks.size < (q.配对数 || 0)) ps._econLinks.set(`没了${++k}`, `没了${k}`); }
  // 策略自带的指令：现在是哪一条、用过几次、什么时候能再用
  try {
    CMD.BC.beginCommandPrep(ps); const z = q.指令;
    if (z && ps.command) { if (z.当前 && CMD.BC.skillRows(ps).some((x) => x.effectId === z.当前)) ps.command.currentEffectId = z.当前; for (const [id, r] of Object.entries(z.各 || {})) ps.command.records[id] = { ...r }; freshCmd(m, ps); CMD.BC.beginCommandPrep(ps); }
  } catch { /* 没有指令的策略 */ }
  // 正在进行的悬赏
  for (const x of q.悬赏 || []) if ((x.剩 ?? 1) > 0) ps.bounties.push({ id: `bounty:${m.nextUid()}`, card: cardByName(x.名) || { name: x.名, tier: 1, coin: 0 }, roundsLeft: x.剩 ?? 1 });
  // 商店
  const { chess: nC, item: nI } = gd.shopSlots(ps.shop.level);
  const slots = (q.商店 || []).map((s) => {
    if (!s || !s.名) return null;
    const isItem = s.类 === '装备' || (!s.类 && !cid(s.名, false)); const id = isItem ? itemId(s.名, s.进阶) : cid(s.名, false);
    if (!id) { warn.push(`店里的「${s.名}」不认识`); return null; }
    const base = isItem ? gd.itemPrice(id) : gd.chessPrice(id);
    const slot = { kind: isItem ? 'item' : 'chess', id, basePrice: base, frozen: !!q.冻结 && !s.已售, sold: !!s.已售 };
    if (s.价 != null && !s.已售) { const now = ps.priceOf(slot); if (now !== s.价) slot.basePrice = Math.max(0, base + s.价 - now); }
    return slot;
  });
  const order = shelf(slots), nItem = order.item; ps.shop.slots = order.at.map((i) => slots[i]); ps.shop.layout = { chess: slots.length - nItem, item: nItem };
  ps._view = { at: slots.map((_, i) => order.at.indexOf(i)), chess: slots.length - nItem, goods: ps.shop.slots.slice() };
  void nC; void nI;
  // 奖励几选一
  ps.offers = [];
  if (q.奖励?.项?.length) {
    const sl = q.奖励.项.map((s) => { if (!s?.名) return { kind: 'chess', id: null, price: 0, sold: true }; const isItem = s.类 === '装备' || (!s.类 && !cid(s.名, !!s.精锐)); const id = isItem ? itemId(s.名, s.进阶) : cid(s.名, !!s.精锐); return id ? { kind: isItem ? 'item' : 'chess', id, price: 0, sold: !!s.已拿 } : (warn.push(`奖励里的「${s.名}」不认识`), { kind: 'chess', id: null, price: 0, sold: true }); });
    ps.offers.push({ tier: 1, source: q.奖励.源 || 'merge', label: '', slots: sl, due: 99 });
  }
  // 这一回合的怪（只用来估强度）
  try {
    const rng = createRng(deriveSeed(7, `wave:${m.round}`));
    if (m.round >= m.gd.bossRound) { m.wave = null; const hid = m.gd.hiddenRound && m.round === m.gd.hiddenRound; const pl = solo ? [ps.playerId] : [ps.playerId, m.order[1].playerId]; m.bossPairs = [pl]; m.bossWaves = [{ players: pl, wave: W.buildBossWave(m.gd, rng, m.factions, m.round, { bossId: hid ? m.hiddenBossId : m.bossId, solo }) }]; }
    else m.wave = W.buildNormalWave(m.gd, rng, m.factions, m.round);
  } catch { m.wave = null; }
  ps._deployMap = null; ps.recompute(); ps._play = PLAY.attach(m, ps, q.玩法);
  return { m, ps, warn, was };
}
/** 眼下这条指令要是还没有记录，补一份新的。 */
function freshCmd(m, ps, force = false) { const c = ps.command, row = c && CMD.BC.skillRows(ps).find((x) => x.effectId === c.currentEffectId); if (row && (force || !c.records[row.effectId])) c.records[row.effectId] = { currentCost: row.cost, used: 0, round: m.round, readyRound: 0, totalUsed: 0 }; }
/** 机变牌：名字 → 引擎里的那张牌。 */
const CARDS = Object.values(data.choices?.cards || data.choices || {}).flatMap((x) => (Array.isArray(x) ? x : x && typeof x === 'object' && !x.name ? Object.values(x) : [x]));
const bare = (n) => T(n).replace(/[^\u4e00-\u9fffA-Za-z0-9]/g, '');
/** 两段字有多像：短的那段里有几成的两字词在长的那段里出现过。 */
const alike = (a, b) => { const x = bare(a), y = bare(b); if (x.length < 2 || y.length < 2) return 0; let k = 0; for (let i = 0; i + 2 <= y.length; i++) if (x.includes(y.slice(i, i + 2))) k++; return k / (y.length - 1); };
/** 同名的悬赏有好几种（加的怪不一样），靠牌上的说明分清是哪一种。 */
const cardByName = (n, text = '') => { const l = CARDS.filter((x) => x && bare(x.name) === bare(n)); return l.sort((a, b) => alike(text, b.desc) - alike(text, a.desc))[0] || null; };
/** 「每满多少层给一次」的盟约（远见 / 奇迹给钱，维多利亚给锤子，谢拉格不融冰）：眼下这么多层该给的早给过了。不记上的话，搭好局面它会再发一遍，军师就以为你比实际有钱。 */
const PAID = [['visiShip', 'bondaddon:visi:paid', 'bond_layer_gain_coin'], ['miraShip', 'bondaddon:mira:paid', 'bond_layer_gain_coin'], ['victoriaShip', 'bond:victoria:hammers', 'bond_layer_added_reward_equip'], ['kjeragShip', 'bond:kjerag:ice', 'bond_layer_added_reward_equip']];
function markPaid(ps) { for (const [b, k, key] of PAID) { const x = (data.bonds[b]?.buffs || []).find((y) => y?.key === key), step = Number({ ...(x?.bb || {}), ...(x?.bbStr || {}) }.layer); if (step > 0) ps.counters[k] = Math.floor((ps.layers[b] || 0) / step); } }
function legal(ps, p, r, c) { try { return !!ps._legal(p, r, c); } catch { return false; } }
/** 手上的张数从共享卡池里扣掉（让「还剩多少」对得上）。 */
function takeCopies(m, gd, pieces) { for (const p of pieces) { const e = m.pool.entries.get?.(gd.baseIdOf(p.id)); if (e && Number.isFinite(e.left)) e.left = Math.max(0, e.left - (p.poolCopies || 1)); } }
const RAR = new Map(); for (const r of Object.values(data.chess || {})) if (r && typeof r.charId === 'string' && Number.isInteger(r.rarity)) RAR.set(r.charId, r.rarity);
{ const d = data.backups?.diy?.operators || {}; for (const c of data.backups?.diy?.ownedPool || []) if (!RAR.has(c)) RAR.set(c, d[c]?.rarity ?? null); }
export function setupOps(m, ps) {
  ps.ops = Object.freeze(Object.fromEntries([...RAR.keys()].sort().map((c) => [c, Object.freeze({ potential: 1, cultivate: RAR.get(c) === 6 ? 3 : 0 })])));
  const res = checkLoadout(LOADOUT, (id) => (ps.gd || m.gd).chess(id));
  if (res?.ok) ps.loadout = Object.freeze(Object.fromEntries(Object.entries(res.loadout).map(([id, e]) => [id, Object.freeze({ skill: e.skill, module: e.module ?? null })])));
}
/** 按自带办法把场上的人排一遍（不知道坐标时用；真正的站位另有模块算）。 */
export function relayout(m, ps) {
  const chosen = C.boardChess(ps).map(([, p]) => p); if (!chosen.length) return;
  try {
    const it = B.planLayoutSteps(m, ps, chosen); let n = it.next(); while (!n.done) n = it.next();
    const plan = n.value, dirOf = (u) => (plan?.dirs instanceof Map ? plan.dirs.get(u) : null) ?? 'RIGHT';
    for (let pass = 0; pass < 3; pass++) { let moved = false; for (const p of chosen) { const k = plan.get(p.uid); if (!k) continue; const loc = ps.find(p.uid); if (!loc || (loc.area === 'board' && loc.key === k && (loc.piece.dir || 'RIGHT') === dirOf(p.uid))) continue; const [r, c] = k.split(',').map(Number); if (ok(() => ps.move(p.uid, { area: 'board', row: r, col: c }, dirOf(p.uid))) && loc.key !== k) moved = true; } if (!moved) break; }
  } catch { /* 排不了就维持原样 */ }
}
const ok = (f) => { try { return C.okR(f()); } catch { return false; } };

// ---------------------------------------------------------------- 网络
const NETS = new Map();
export function net(file) { if (!NETS.has(file)) NETS.set(file, A.loadAttn(file)); return NETS.get(file); }
/** 哪种策略用哪套自己练过的权重（文件放在 脑子/ 里）。这张表跟着程序走：旧版本读不到它，就不会拿不认识的权重来用。 */
const CFG = (() => { for (const p of [process.env.JUNSHI_YONG, path.join(HERE, '用哪个.json'), path.join(HERE, '..', '脑子', '用哪个.json')].filter(Boolean)) try { return JSON.parse(fs.readFileSync(p, 'utf8')); } catch { /* 没有就看下一处 */ } return {}; })();
const DEFNET = [process.env.JUNSHI_NET, path.join(ARK, 'models', 'econ-v0.3.2'), path.join(ARK, 'models', 'econ-v0.3.1')].find((p) => p && fs.existsSync(p) && fs.existsSync(p + '.json'));      // v0.3.2：同桌对打 152 桌，首领伤害比 v0.3.1 多一成多
/** 每个策略可以有自己的权重；没有就用通用的，再没有就用公开原版。 */
const own = (f) => { if (!f) return null; const p = path.isAbsolute(f) ? f : path.join(HERE, '..', '脑子', f); return fs.existsSync(p) && fs.existsSync(p + '.json') ? net(p) : null; };
export function netFor(band) { return own(CFG[band] || CFG.通用) || net(DEFNET); }
/** 十家主盟约，和训练引擎 goal.rs 的 CORES 同一个顺序，不许动（写进网络输入的就是第几家）。 */
export const CORES = ['yanShip', 'sargonShip', 'victoriaShip', 'kjeragShip', 'egirShip', 'siracusaShip', 'kazimierzShip', 'ursusShip', 'iberiaShip', 'lethaniaShip'];
/** 这一局点名要玩哪家主盟约（只点了一家才算；这局玩不了的，玩法.mjs 的 attach 已经去掉了）。没点 = -1。 */
export const goalOf = (ps) => { const l = [...(ps._play?.need || [])].filter(([b, n]) => n >= 3 && CORES.includes(b)); return l.length === 1 ? CORES.indexOf(l[0][0]) : -1; };
/** 这个人该用哪套权重：点名了一家、那家又有自己练过的（用哪个.json 的「盟约」一栏，只在联机里练过）就用它，不然按策略。 */
export function netOf(m, ps) { const q = m.mode === 'coop' ? goalOf(ps) : -1; return (q >= 0 && own(CFG.盟约?.[CORES[q]])) || netFor(ps.bandId); }
/** 打法上的偏好（脑子/节奏.json，没有就全听网络的）：升级 = [[第几回合起, 店要到几级], …]。模拟里对比过确实更强才写进去。 */
const PACE = (() => { try { return JSON.parse(fs.readFileSync(process.env.JUNSHI_PACE || path.join(HERE, '..', '脑子', '节奏.json'), 'utf8')); } catch { return {}; } })();
/** 该升级了、又升得起：返回「升级」是第几个候选，否则 -1。 */
const climb = (m, ps, cands) => (ps.shop.level < (PACE.升级 || []).reduce((a, [r, l]) => (m.round >= r ? Math.max(a, l) : a), 0) ? cands.findIndex((c) => c.act.kind === 'level') : -1);
/** 这个人「获得时」一共给哪些盟约加几层。 */
const GAR = new Map((Array.isArray(data.garrisons) ? data.garrisons : Object.values(data.garrisons || {})).map((g) => [g.garrisonId || g.id, g]));
const gain = (gd, ps, id) => {
  const c = gd.chess(id), out = {};
  for (const x of c?.garrisonIds || []) {
    const g = GAR.get(x), k = g?.effectKey, to = String(g?.bbStr?.bond || '').split(',').filter(Boolean); if (!g || (g.eventType && !/GAIN/.test(g.eventType))) continue;
    const [n, l] = k === 'SERVER_ADD_BOND' ? [Number(g.bb?.count) || 0, to] : k === 'SERVER_ADD_BOND_CHESS_ALL' ? [Number(g.bb?.count) || 0, c.bonds || []] : k === 'SERVER_ADD_BOND_METHOD' && g.bbStr?.add_method === 'shoplv' ? [ps.shop.level, to] : k === 'SERVER_ADD_BOND_UPGRADE_LAYER' ? [5, to] : [0, []];
    for (const b of l) out[b] = (out[b] || 0) + n;
  }
  return out;
};
/** 倒转：给「一买就给亮着的盟约叠层」的人加分；层数到手了、又没别的用处的，留着占地方，加分卖掉。PACE.倒转 = { 加, 起 }。 */
function flip(m, ps, cands, logits) {
  const { 加: up = 4, 起: from = 7 } = PACE.倒转; if (m.round < from) return;
  const gd = ps.gd || m.gd, root = (id) => gd.chess(id)?.baseId || id, n = new Map(), live = (b) => !!ps.bonds?.[b]?.active; for (const p of [...ps.board.values(), ...ps.hand, ...ps.temp]) if (p?.kind === 'chess') n.set(root(p.id), (n.get(root(p.id)) || 0) + 1);
  const mul = live('investShip') ? ((ps.layers?.investShip || 0) >= 100 ? 3 : 2) : 1, worth = (id) => Object.entries(gain(gd, ps, id)).reduce((a, [b, k]) => a + (live(b) ? k : 0), 0) * mul;
  cands.forEach((c, i) => {
    const a = c.act;
    if (a.kind === 'buy') { const s = ps.shop.slots[a.idx]; if (s && s.kind !== 'item' && s.id) { const w = worth(s.id); if (w > 0) logits[i] += up * Math.min(3, w / Math.max(1, (ps.priceOf?.(s) ?? 3) - 1) / 2); } }
    else if (a.kind === 'sell') { const l = ps.find(a.uid), p = l?.piece; if (p?.kind === 'chess' && l.area !== 'board' && !gd.isGolden(p.id) && n.get(root(p.id)) < 2 && worth(p.id) > 0) logits[i] += up; }
  });
}
/** 我拿的是哪个策略，写进网络的输入（和训练引擎 tokens.rs 的 BAND_ROWS 同一个顺序，只许往后加）。原版网络里这几行全是 0，写不写结果一样；自己练过的网络靠它按策略变打法。 */
export const BAND_ROWS = ['band_bonus', 'band_amiya', 'band_takecare', 'band_fund', 'band_ioleta', 'band_mech', 'band_weakness', 'band_qalaisa'];
export function score(N, m, ps, phase, cands, st, sc) {
  const ctx = C.context(m, ps), tk = TOK(m, ps, ctx, st, phase, sc, cands), who = BAND_ROWS.indexOf(ps.bandId);
  if (who >= 0 && !tk.ti[11]) tk.ti[11] = 16 + who;
  const goal = goalOf(ps); if (goal >= 0 && !tk.ti[10]) tk.ti[10] = 31 + goal;      // 点名的是哪家：同 tokens.rs，原版网络里这几行是 0，写不写一样
  const { logits, value } = (fast ? quick : A.forward)(N, tk.ti, tk.tf, tk.ptr, cands, tk.tp);
  if (PACE.倒转 && phase === 'econ') flip(m, ps, cands, logits);
  if (ps._play) PLAY.bias(ps._play, m, ps, phase, cands, logits);
  let mx = -Infinity; for (const x of logits) if (x > mx) mx = x;
  let z = 0; const p = Array.from(logits, (x) => { const e = Math.exp(x - mx); z += e; return e; }).map((x) => x / z);
  let a = 0; p.forEach((x, i) => { if (x > p[a]) a = i; });
  const up = phase !== 'econ' ? -1 : ps._play ? PLAY.level(ps._play, m, ps, cands) : climb(m, ps, cands); if (up >= 0) a = up;
  return { a, p, value };
}
export const enemies = (m, ps) => ((m.wave || m.bossGroupOf?.(ps)?.wave)?.spawns || []).reduce((s, x) => s + (x.count || 1), 0);
export const lineup = (m, ps) => { try { return scoreLineup(ps.gd || m.gd, ps, { round: m.round, enemies: enemies(m, ps), bossId: m.bossId, breakdown: false }); } catch { return null; } };
export const blocked = (ps) => { const o = ps.offers?.[0]; if (!o) return false; const open = (o.slots || []).filter((s) => s && !s.sold); return open.length > 0 && open.every((s) => ps.handSlot(s.kind) < 0); };

/** 店铺两种排法。画面：装备在最左边，刚升级多出来的格子还要更靠左；引擎（也是网络练习时一直看到的）：干员在前、装备在最后。
 *  shelf：画面上的一排货 → 引擎里依次放画面的第几格；view：反过来，画面从左到右各是引擎里的第几格。 */
function shelf(l) {
  let k = l.findIndex((s) => s?.kind === 'item');
  if (k < 0) { k = l.findIndex(Boolean) - 1; if (k < 0) k = l.some(Boolean) || !l.length ? -1 : 0; }      // 装备买走了：它原来就在最左边那个空格里
  const gear = l.map((s, i) => i).filter((i) => i === k || l[i]?.kind === 'item');
  const rest = l.map((s, i) => i).filter((i) => !gear.includes(i));
  return { at: [...rest.filter((i) => i > k), ...rest.filter((i) => i < k), ...gear], item: gear.length };
}
export function view(ps) {
  const S = ps.shop.slots, n = S.length, lay = ps.shop.layout || { chess: n, item: 0 }, v = ps._view, same = (a, b) => a === b || (a && b && a.id === b.id && a.kind === b.kind);
  const go = v && ((i) => (i < v.chess ? i : lay.chess + i - v.chess));                                       // 升级以后，装备往后挪了几格
  const at = v && v.goods.length <= n && v.goods.every((s, i) => !s || s.sold || same(s, S[go(i)])) ? v.at.map(go) : [...S.keys()].filter((i) => i >= lay.chess).concat([...S.keys()].filter((i) => i < lay.chess));
  const all = [...[...S.keys()].filter((i) => !at.includes(i)), ...at];
  ps._view = { at: all, chess: lay.chess, goods: S.slice() };
  return all;
}

/** 随机数一被用到，后面的画面就猜不到了：给几条随机流装个计数器。 */
function countRng(m) {
  const n = { k: 0 };
  for (const k of ['rngShop', 'rngMeta', 'rngDraft', 'rngBots', 'rngWaves']) {
    const o = m[k]; if (!o) continue;
    m[k] = new Proxy(o, { get(t, p, r) { const v = Reflect.get(t, p, r); return typeof v === 'function' ? (...a) => { n.k++; if (Array.isArray(a[0])) n.list = a[0].map((x) => x?.id ?? (Array.isArray(x) ? x[0] : x)); return v.apply(t, a); } : v; }, apply(t, th, a) { n.k++; return Reflect.apply(t, th, a); } });
  }
  const roll = m.pool.roll.bind(m.pool); m.pool.roll = (r, o = {}) => { let l = null; try { l = m.pool._eligible(o).map(([id]) => id); } catch { /* 没有名单就算了 */ } const id = roll(r, o); n.list = l; return id; };
  return n;
}
/** 靠运气白送的人和装备，军师猜不中是谁：先不给，记下「会来一个，可能是谁」，等画面上看到再认。只有一种可能的照给。 */
function holdLuck(m, ps, rng) {
  const came = [], gd = ps.gd || m.gd; rng.mark = rng.k;
  for (const [fn, kind] of [['acquireChess', '干员'], ['acquireItem', '装备']]) {
    const real = ps[fn].bind(ps);
    ps[fn] = (id, o = {}) => {
      const l = rng.k > rng.mark && !['buy', 'reward'].includes(o.source) ? [...new Set((rng.list || []).filter((x) => (kind === '干员' ? gd.chess(x) : gd.item(x))))] : null;
      if (!l || (l.length === 1 && l[0] === id)) return real(id, o);
      came.push({ 类: kind, 可能: l.map((x) => (kind === '干员' ? cname(gd, x) : iname(gd, x))).slice(0, 40), ...(kind === '干员' && gd.isGolden(id) ? { 精锐: true } : {}) });
      return null;
    };
  }
  return came;
}
const cname = (gd, id) => gd.chess(id)?.name || id, iname = (gd, id) => gd.item(id)?.name || id;
/** 一步动作 → 给人看的说明 + 给记账用的字段。 */
export function tell(m, ps, c) {
  const gd = ps.gd || m.gd, a = c.act, pc = (uid) => { const l = ps.find(uid); return l ? { 名: l.piece.kind === 'item' ? iname(gd, l.piece.id) : cname(gd, l.piece.id), 精锐: l.piece.kind === 'chess' && gd.isGolden(l.piece.id), 在场: l.area === 'board', 进阶: l.piece.kind === 'item' && !!gd.item(l.piece.id)?.isGolden, 格: l.area === 'hand' || l.area === 'temp' ? l.idx + 1 : null, ...(l.area !== 'board' && l.piece._slot != null ? { 位: l.piece._slot } : {}), ...which(l) } : { 名: '?' }; };
  const wear = (p) => (p.items || []).map((x) => iname(gd, x.id)).sort();
  const which = (l) => { if (l.piece.kind !== 'chess') return {}; const mine = wear(l.piece); const twin = [...C.boardChess(ps).map(([, p]) => p), ...ps.hand, ...ps.temp].filter((p) => p?.kind === 'chess' && p !== l.piece && p.id === l.piece.id && wear(p).join() !== mine.join()); return twin.length ? { 带: mine, 认: mine.length ? `带着${mine.join('、')}的那个` : '没带装备的那个' } : {}; };
  const el = (x) => x.名 + (x.精锐 ? '（精锐）' : '') + (x.进阶 ? '（进阶）' : '') + (x.认 ? `（${x.认}）` : '');
  switch (a.kind) {
    case 'end': return { 类: '结束', 做: '不买了，摆好站位就点准备' };
    case 'skipOffer': return { 类: '放弃奖励', 做: '奖励先不拿' };
    case 'refresh': return { 类: '刷新', 做: ps.shop.freeRefreshes > 0 ? '刷新商店（免费）' : '刷新商店', 价: ps.shop.freeRefreshes > 0 ? 0 : ps.shop.refreshPrice ?? 1 };
    case 'level': return { 类: '升级', 做: `升级商店到 ${ps.shop.level + 1} 级（${Math.max(0, ps.shop.upgradePrice)} 块）`, 价: Math.max(0, ps.shop.upgradePrice) };
    case 'freeze': return { 类: '冻结', 做: '冻结商店，下回合再买' };
    case 'command': return { 类: '指令', 做: '点一下策略指令' };
    case 'buy': { const s = ps.shop.slots[a.idx], it = s.kind === 'item', n = it ? iname(gd, s.id) : cname(gd, s.id); return { 类: it ? '买装备' : '买', 名: n, 进阶: it && !!gd.item(s.id)?.isGolden, 格: view(ps).indexOf(a.idx) + 1, 价: ps.priceOf(s), 做: `买${it ? '装备 ' : ' '}${n}（第 ${view(ps).indexOf(a.idx) + 1} 格，${ps.priceOf(s)} 块）` }; }
    case 'sell': { const x = pc(a.uid); return { 类: '卖', ...x, 做: `卖掉 ${el(x)}${x.在场 ? '（场上）' : ''}` }; }
    case 'field': { const x = pc(a.uid); return { 类: '上场', ...x, 做: `上场 ${el(x)}` }; }
    case 'bench': { const x = pc(a.uid); return { 类: '换下', ...x, 做: `换下 ${el(x)}` }; }
    case 'equip': { const x = pc(a.item), y = pc(a.target); return { 类: '装备', 名: x.名, 进阶: x.进阶, 给: y.名, 给精锐: y.精锐, ...(y.带 ? { 给带: y.带, 给认: y.认 } : {}), 做: `装备 ${el(x)} → ${el(y)}` }; }
    case 'link': { const x = pc(a.source), y = pc(a.target); return { 类: '配对', 名: x.名, 给: y.名, 做: `${x.名} 要挨着 ${y.名} 站` }; }
    case 'offer': { const s = ps.offers[0].slots[a.idx], it = s.kind === 'item', n = it ? iname(gd, s.id) : cname(gd, s.id); return { 类: '拿奖励', 名: n, 是装备: it, 精锐: !it && gd.isGolden(s.id), 进阶: it && !!gd.item(s.id)?.isGolden, 格: a.idx + 1, 做: `奖励拿 ${n}（第 ${a.idx + 1} 个）` }; }
    default: return { 类: a.kind, 做: C.describe(m, ps, c) };
  }
}
const cmdName = (id) => { const b = Object.values(data.bands).find((x) => (x.skills || []).some((y) => y.effectId === id)); return b ? b.effectName || /【([^】]+)】/.exec(b.desc || '')?.[1] || b.name : '策略指令'; };
/** 策略指令 → 给人看的说明 + 要拖到谁身上。 */
function tellCmd(m, ps, c) {
  const gd = ps.gd || m.gd, t = c.目标 || {}, s = { 类: '指令', 名: cmdName(c.编号), 编号: c.编号, 价: c.价 || 0, 对: '无' }, tail = c.价 ? `（${c.价} 块）` : '';
  if (t.uid != null) { const l = ps.find(t.uid), [r, k] = l?.area === 'board' ? l.key.split(',').map(Number) : []; Object.assign(s, { 对: '干员', 给: cname(gd, l.piece.id), 给精锐: !!gd.isGolden(l.piece.id), 在场: l.area === 'board', ...(r ? { 行: r, 列: k } : {}) }); s.做 = `策略指令「${s.名}」拖给 ${s.给精锐 ? '★' : ''}${s.给}${tail}`; }
  else if (t.slot != null) { const x = ps.shop.slots[t.slot]; Object.assign(s, { 对: '店', 格: view(ps).indexOf(t.slot) + 1, 给: x.kind === 'item' ? iname(gd, x.id) : cname(gd, x.id) }); s.做 = `策略指令「${s.名}」拖给店里第 ${s.格} 格的 ${s.给}${tail}`; }
  else if (t.row != null) { Object.assign(s, { 对: '地', 行: t.row, 列: t.col }); s.做 = `策略指令「${s.名}」放到从上数第 ${13 - t.row} 排、左数第 ${t.col - 1} 格${tail}`; }
  else s.做 = `点策略指令「${s.名}」${tail}`;
  return s;
}
/** 用一条指令。会动到店里的货、而且是随机的：那几格先当没看见。返回 { 成, 动店 }。 */
function useCmd(m, ps, c, rng) {
  const was = ps.shop.slots.map((x) => (x && !x.sold ? x.id : null)), n0 = rng.k; if (!CMD.use(ps, c)) return { 成: false };
  let moved = false; if (rng.k > n0) ps.shop.slots = ps.shop.slots.map((x, i) => { if (!x || x.sold || x.id === was[i]) return x; moved = true; return null; });
  return { 成: true, 动店: moved || ps.shop.slots.length !== was.length };
}
/** 引擎里的一局 → 局面 JSON（build 的反过程）。记账就靠它：合成、退装备、扣钱都是引擎按游戏规则算的。 */
export function dump(m, ps, q = {}, mem = null) {
  const gd = ps.gd || m.gd, item = (x) => ({ 名: iname(gd, x.id), 进阶: !!gd.item(x.id)?.isGolden }), near = ps._econLinks || new Map(), aim = new Set(near.values());
  const unit = (p, k) => { const [r, c] = k ? k.split(',').map(Number) : [], t = near.has(p.uid) ? ps.find(near.get(p.uid))?.piece : null;
    return { 名: cname(gd, p.id), 精锐: !!gd.isGolden(p.id), 场上: !!k, 装备: (p.items || []).map(item), ...(k ? { 行: r, 列: c, 朝: p.dir || 'RIGHT' } : {}), 买于: p.boughtRound, 号: noOf(p), ...(!k && p._slot != null ? { 格: p._slot } : {}), ...(p.meta && Object.keys(p.meta).length ? { 记: structuredClone(p.meta) } : {}), ...(near.has(p.uid) ? { 挨着: t ? noOf(t) : '没了' } : {}), ...(aim.has(p.uid) ? { 被挨: true } : {}),
      ...(mem?.fielded?.has(p.uid) ? { 上过: true } : {}), ...(mem?.benched?.has(p.uid) ? { 下过: true } : {}), ...(mem?.linked?.has(p.uid) ? { 配过: true } : {}) }; };
  const o = ps.offers?.[0];
  return { ...Object.fromEntries(['模式', '地图', '首领', '隐藏首领', '策略', '停用盟约', '自选', '冻结过', '见过', '种子', '玩法'].filter((k) => q[k] != null).map((k) => [k, q[k]])),
    回合: m.round, 资金: ps.funds, 目标生命: ps.lp, 商店等级: ps.shop.level, 升级费用: ps.shop.upgradePrice, 免费刷新: ps.shop.freeRefreshes, 冻结: !!ps.shop.frozen,
    商店: view(ps).map((i) => ps.shop.slots[i] || null).map((x) => x && ({ 名: x.kind === 'item' ? iname(gd, x.id) : cname(gd, x.id), 类: x.kind === 'item' ? '装备' : '干员', 价: ps.priceOf(x), 已售: !!x.sold, 进阶: x.kind === 'item' && !!gd.item(x.id)?.isGolden })),
    奖励: o ? { 源: o.source || '', 项: (o.slots || []).map((x) => (x && x.id ? { 名: x.kind === 'item' ? iname(gd, x.id) : cname(gd, x.id), 类: x.kind === 'item' ? '装备' : '干员', 精锐: x.kind !== 'item' && !!gd.isGolden(x.id), 进阶: x.kind === 'item' && !!gd.item(x.id)?.isGolden, 已拿: !!x.sold } : null)) } : null,
    干员: [...C.boardChess(ps).map(([k, p]) => unit(p, k)), ...ps.hand.filter((p) => p?.kind === 'chess').map((p) => unit(p)), ...ps.temp.filter((p) => p?.kind === 'chess').map((p) => unit(p))],
    装备栏: [...ps.temp, ...ps.hand].filter((p) => p?.kind === 'item').map(item),
    盟约: Object.fromEntries(Object.entries(ps.layers || {}).filter(([, n]) => n > 0).map(([b, n]) => [data.bonds[b]?.name || b, { 层数: n, 激活: !!ps.bonds?.[b]?.active }])),
    配对数: near.size, 指令: ps.command ? { 当前: ps.command.currentEffectId, 各: structuredClone(ps.command.records) } : q.指令 ?? null,
    激活: Object.entries(ps.bonds || {}).filter(([, x]) => x?.active).map(([b, x]) => ({ 名: data.bonds[b]?.name || b, 人数: x.count ?? null, 档: x.tier ?? null })),
    已买: ps.round.buys || 0, 已刷: ps.round.refreshes || 0, 已卖: ps.round.sells || 0, 已走: mem?.steps ?? q.已走 ?? 0, 已花: ps.stats.gold || 0, 悬赏: (ps.bounties || []).map((b) => ({ 名: b.card?.name, 剩: b.roundsLeft })), 待认: [...(q.待认 || []), ...(mem?.came || [])] };
}
const snapshot = (m, ps) => ({ 场上: C.boardChess(ps).map(([k, p]) => { const gd = ps.gd || m.gd, [r, c] = k.split(',').map(Number); return { 名: cname(gd, p.id), 精锐: gd.isGolden(p.id), 行: r, 列: c, 朝: p.dir || 'RIGHT', 装备: (p.items || []).map((x) => iname(gd, x.id)) }; }), 备战: ps.hand.filter((p) => p?.kind === 'chess').map((p) => ({ 名: cname(ps.gd || m.gd, p.id), 精锐: (ps.gd || m.gd).isGolden(p.id), 装备: (p.items || []).map((x) => iname(ps.gd || m.gd, x.id)) })), 资金: ps.funds, 商店等级: ps.shop.level });

/** 休整期：一直推到「要看新画面」或「不买了」为止。 */
const crammed = (ps, uid) => { const p = ps.find(uid)?.piece, gd = ps.gd; return !!p && (p.items?.length || 0) >= (typeof gd?.equipSlots === 'function' ? gd.equipSlots(p.id) : 2); };
export function advise(q, { limit = 60, N = null } = {}) {
  const { m, ps, warn, was } = build(q); return advisePs(m, ps, { q, limit, N, warn, was });
}
export function advisePs(m, ps, { q = {}, limit = 60, N = null, warn = [], was = null } = {}) {
  N ??= netOf(m, ps);
  const st = { refreshes: q.已刷 || 0, buys: q.已买 || 0, sells: q.已卖 || 0, steps: q.已走 ?? (q.已刷 || 0) + (q.已买 || 0) + (q.已卖 || 0) };
  const rng = countRng(m), came = holdLuck(m, ps, rng), fielded = was?.fielded || new Set(), benched = was?.benched || new Set(), linked = was?.linked || new Set(), steps = [], mem = { fielded, benched, linked, steps: 0, came };
  const lit = Object.entries(ps.bonds || {}).filter(([, x]) => x?.active).map(([b]) => [data.bonds[b]?.name || b, Math.round(ps.layers?.[b] || 0)]).sort((a, b) => b[1] - a[1]);      // 现在点亮的盟约各有几层
  const bad = new Set(); let froze = !!q.冻结过, sc = lineup(m, ps), stop = null, why = '', value = null, second = [], fails = 0;
  const no = new Set((q.不做 || []).map((x) => [x.类, x.名 ?? '', x.给 ?? ''].join('|')));      // 自动代打试过、做不成的那几步：换别的
  // 策略指令：收尾才用、又要花钱的先把钱留出来；在合适的时机插进步骤里
  const mute = !!q.不用指令; let kept = mute ? 0 : Math.min(CMD.save(m, ps), ps.funds), talked = 0; ps.funds -= kept;
  const shot = () => { ps.funds += kept; const d = dump(m, ps, q, mem); ps.funds -= kept; return d; };
  const cmd = (when, o) => {
    const c = steps.length < limit && !mute ? CMD.pick(m, ps, when, o) : null; if (!c) return false;
    if (when === '收尾') { ps.funds += kept; kept = 0; }
    const n0 = rng.mark = rng.k; rng.list = null; let s;
    if (c.买 != null) { s = { ...tell(m, ps, { act: { kind: 'buy', idx: c.买 } }), 把握: 1 }; if (!C.apply(m, ps, { act: { kind: 'buy', idx: c.买 } })) return false; st.buys++; }
    else { s = { ...tellCmd(m, ps, c), 把握: 1, 时机: when }; const r = useCmd(m, ps, c, rng); if (!r.成) return false; if (r.动店) s.动店 = true; if (when === '换卖') st.sells++; }
    if (rng.k > n0) { s.有随机 = true; stop = '有随机'; why = '用了策略指令，做完再看一眼'; }
    if (ps.offers.length && !stop) { stop = '合成'; why = '会弹出几选一，再看一眼'; }
    s.后 = shot(); steps.push(s); sc = lineup(m, ps) ?? sc; return true;
  };
  for (let i = 0; i < 6 && !stop && cmd('先'); i++);
  while (steps.length < limit && !stop) {
    const it = ps.offers?.length ? null : CMD.gear(m, ps);            // 寻呼模块、信标：装上就换来一个人，网络没练过，替它用
    if (it) {
      const s = { ...tell(m, ps, { act: { kind: 'equip', item: it.item, target: it.target } }), 把握: 1 }, n0 = rng.mark = rng.k; rng.list = null; let done = false; try { done = C.okR(ps.equip(it.item, it.target)); } catch { /* 装不上 */ }
      if (done) { if (rng.k > n0) s.有随机 = true; s.后 = shot(); steps.push(s); stop = ps.offers.length ? '合成' : '有随机'; why = '装上会换来人，做完再看一眼'; break; }
    }
    const phase = ps.offers?.length && !blocked(ps) ? 'offer' : 'econ', ctx = C.context(m, ps);
    let cands = C.enumerate(m, ps, ctx, phase, { frozeThisPrep: froze, fielded, benched, linked });
    if (phase === 'econ') cands = cands.filter((c) => !(c.act.kind === 'sell' && ps.find(c.act.uid)?.piece?.kind === 'item'));
    if (phase === 'econ') cands = cands.filter((c) => c.act.kind !== 'equip' || !crammed(ps, c.act.target));
    if (phase === 'econ') cands = cands.filter((c) => c.act.kind !== 'equip' || tell(m, ps, c).名 !== '投机骰子');      // 装上就把现在的策略换掉：复奏多一次晋升奖励就没了
    if (no.size && phase === 'econ') cands = cands.filter((c) => c.act.kind === 'end' || !((s) => no.has([s.类, s.名 ?? '', s.给 ?? ''].join('|')))(tell(m, ps, c)));
    if (bad.size) cands = cands.filter((c) => ['end', 'skipOffer'].includes(c.act.kind) || !bad.has(JSON.stringify(c.act)));
    const r = score(N, m, ps, phase, cands, st, sc);
    if (value == null) { value = r.value; second = r.p.map((p, i) => [i, p]).sort((a, b) => b[1] - a[1]).slice(1, 4).filter((x) => x[1] >= 0.08).map(([i, p]) => ({ 做: tell(m, ps, cands[i]).做, 把握: +p.toFixed(3) })); }
    const c = cands[r.a], k = c.act.kind, s = { ...tell(m, ps, c), 把握: +r.p[r.a].toFixed(3) };
    st.steps++;
    if (k === 'end') {
      const mv = PLAY.next(ps._play, m, ps, { fielded, benched });
      if (mv) {
        const z = { ...tell(m, ps, { act: mv }), 把握: 1 }, l0 = ps.find(mv.uid); if (mv.kind === 'bench' && l0?.area === 'board') [z.行, z.列] = l0.key.split(',').map(Number);
        if (C.apply(m, ps, { act: mv })) { (mv.kind === 'field' ? fielded : benched).add(mv.uid); const l = ps.find(mv.uid); if (l?.piece) l.piece._slot = null; if (mv.kind === 'field' && l?.area === 'board') { [z.行, z.列] = l.key.split(',').map(Number); z.朝 = l.piece.dir || 'RIGHT'; } mem.steps = st.steps; z.后 = shot(); steps.push(z); sc = lineup(m, ps) ?? sc; }
        continue;
      }
      if (talked++ < 6 && cmd('不买了')) continue; for (let i = 0; i < 4 && !stop && cmd('收尾'); i++); if (stop) break; stop = '结束'; steps.push(s); break; }
    if (k === 'refresh') { if (cmd('换刷新')) continue; steps.push(s); stop = '刷新'; why = '刷新后再看一眼'; break; }
    if (k === 'sell' && cmd('换卖', { uid: c.act.uid })) continue;
    if (k === 'buy' && ps.shop.slots[c.act.idx]?.kind === 'item' && cmd('买装备', { 槽: c.act.idx })) { if (stop) break; Object.assign(s, tell(m, ps, c)); }
    if (k === 'bench' || (k === 'sell' && s.在场)) { const l = ps.find(c.act.uid); if (l?.area === 'board') [s.行, s.列] = l.key.split(',').map(Number); }
    const nOffer = ps.offers.length, n0 = rng.mark = rng.k; rng.list = null; const done = C.apply(m, ps, c);
    if (k === 'skipOffer' || (!done && phase === 'offer')) ps.offers.shift();
    if (!done) { bad.add(JSON.stringify(c.act)); if (++fails > 12) { stop = '卡住'; break; } continue; }
    bad.clear();
    if (k === 'field') fielded.add(c.act.uid); if (k === 'bench') benched.add(c.act.uid); if (k === 'link') linked.add(c.act.source); mem.steps = st.steps;
    if (k === 'field' || k === 'bench') { const l = ps.find(c.act.uid), p = l?.piece; if (p) p._slot = null; if (k === 'field' && l?.area === 'board') { [s.行, s.列] = l.key.split(',').map(Number); s.朝 = p.dir || 'RIGHT'; } }
    if (rng.k > n0 && k !== 'level') s.有随机 = true;
    s.后 = shot(); if (k !== 'link' || !steps.some((x) => x.类 === '配对' && x.名 === s.名)) steps.push(s);
    if (k === 'freeze') froze = true;
    if (k === 'buy') st.buys++; if (k === 'sell') st.sells++;
    if (['field', 'bench', 'sell', 'equip', 'buy', 'offer'].includes(k)) sc = lineup(m, ps) ?? sc;
    if (ps.offers.length > (phase === 'offer' ? nOffer - 1 : nOffer)) { stop = '合成'; why = '合成了精锐，会弹晋升奖励，再看一眼'; break; }
    if (rng.k > n0 && k !== 'level') { stop = '有随机'; why = '这一步会随机给东西，做完再看一眼'; break; }
    if (['buy', 'offer', 'field', 'level'].includes(k)) for (let i = 0; i < 3 && !stop && cmd('先'); i++);
  }
  ps.funds += kept; kept = 0;
  return { 步骤: steps, 停: stop || '步数到头', 停因: why, 胜算: value, 备选: second, 之后: dump(m, ps, q, { ...mem, steps: st.steps }), 提醒: warn, ...(ps._play ? { 玩法: PLAY.report(ps._play, m, ps) } : {}), 层: { 共: lit.reduce((s, x) => s + x[1], 0), 各: lit.slice(0, 8) } };
}

/**
 * 记账：你自己做了这些，局面变成什么样。做: [{类:'买'|'买装备'|'卖'|'拿奖励'|'升级'|'刷新'|'得干员'|'得装备'|'装备'|'上场'|'换下'|'去掉', 名, 精锐?, 进阶?, 给?, 给精锐?}]
 * 「得」是不花钱得到（合成照算）；「去掉」是记错了直接删，不退钱也不退装备。
 */
export function book(q, acts) {
  const { m, ps, warn, was } = build(q), gd = ps.gd || m.gd, fail = []; let walked = q.已走 || 0; const rng = countRng(m), came = holdLuck(m, ps, rng);
  // 找这个人：where = 说好在哪儿的先找那儿；wear = 同名同阶的有好几个时，步骤里写明了是「带着哪几件装备的那个」
  const who = (n, e, where, wear) => {
    const l = [...C.boardChess(ps).map(([, p]) => ({ p, on: 1 })), ...[...ps.hand, ...ps.temp].filter((p) => p?.kind === 'chess').map((p) => ({ p, on: 0 }))].filter(({ p }) => cname(gd, p.id) === T(n) && (e == null || !!gd.isGolden(p.id) === !!e));
    const near = where ? l.filter((x) => x.on === (where === '场上' ? 1 : 0)) : l, pool = near.length ? near : l, w = wear && [...wear].sort().join();
    return ((wear && pool.find(({ p }) => (p.items || []).map((x) => iname(gd, x.id)).sort().join() === w)) || pool[0])?.p || null; };
  const bag = (n, up) => [...ps.temp, ...ps.hand].filter((p) => p?.kind === 'item' && iname(gd, p.id) === T(n) && (up == null || !!gd.item(p.id)?.isGolden === !!up))[0] || null;
  const cid2 = (n, e) => { for (const [sid, r] of ps._diyRecords || []) if (r?.name === T(n) && !!r.isGolden === !!e) return sid; return chessId(n, e); };
  for (const a of acts) {
    rng.mark = rng.k; rng.list = null;
    let done = false; const i = (ps.shop.slots || []).findIndex((x) => x && !x.sold && (x.kind === 'item' ? iname(gd, x.id) : cname(gd, x.id)) === T(a.名) && (x.kind === 'item') === (a.类 === '买装备'));
    switch (a.类) {
      case '买': case '买装备': if (i >= 0) { if (ps.funds < ps.priceOf(ps.shop.slots[i])) ps.funds = ps.priceOf(ps.shop.slots[i]); done = ok(() => ps.buy(i)); } break;
      case '卖': { const p = who(a.名, a.精锐, a.在场 ? '场上' : '备战', a.带); done = !!p && ok(() => ps.sell(p.uid)); break; }
      case '去掉': { const p = who(a.名, a.精锐, '备战'); if (p) { ps._detach(ps.find(p.uid)); ps.recompute(); done = true; } else { const x = bag(a.名, a.进阶); if (x) { ps._detach(ps.find(x.uid)); ps.recompute(); done = true; } } break; }
      case '拿奖励': { const o = ps.offers?.[0], j = (o?.slots || []).findIndex((x) => x && !x.sold && x.id && (x.kind === 'item' ? iname(gd, x.id) : cname(gd, x.id)) === T(a.名)); done = j >= 0 && ok(() => ps.pickReward(j)); break; }
      case '升级': ps.funds = Math.max(ps.funds, ps.shop.upgradePrice); done = ok(() => ps.levelUp()); break;
      case '刷新': if (!(ps.shop.freeRefreshes > 0)) ps.funds = Math.max(ps.funds, gd.refreshPrice ?? 1); if (!ok(() => ps.refresh())) { if (ps.shop.freeRefreshes > 0) ps.shop.freeRefreshes--; else ps.funds = Math.max(0, ps.funds - (gd.refreshPrice ?? 1)); ps.round.refreshes++; } ps.shop.slots = ps.shop.slots.map(() => null); ps.shop.frozen = false; done = true; break;
      case '得干员': { const id = cid2(a.名, a.精锐); done = !!id && !!ps.acquireChess(id, { source: 'grant', silent: true }); break; }
      case '得装备': { const id = itemId(a.名, a.进阶); done = !!id && !!ps.acquireItem(id, { source: 'grant', silent: true, requirePool: false }); break; }
      case '装备': { const x = bag(a.名, a.进阶), p = who(a.给, a.给精锐, null, a.给带); done = !!x && !!p && ok(() => ps.equip(x.uid, p.uid)); break; }
      case '指令': {
        const w = view(ps), at = (x) => x && !x.sold && (x.kind === 'item' ? iname(gd, x.id) : cname(gd, x.id)) === T(a.给), p = a.对 === '干员' ? who(a.给, a.给精锐, a.在场 ? null : '备战') : null, slot = a.对 === '店' ? (at(ps.shop.slots[w[a.格 - 1]]) ? w[a.格 - 1] : ps.shop.slots.findIndex(at)) : -1;
        const t = a.对 === '干员' ? p && { uid: p.uid } : a.对 === '店' ? slot >= 0 && { slot } : a.对 === '地' ? { row: a.行, col: a.列 } : {}; done = !!t && useCmd(m, ps, { 编号: a.编号, 目标: t }, rng).成; break; }
      case '上场': { const p = who(a.名, a.精锐, '备战', a.带); done = !!p && C.apply(m, ps, { act: { kind: 'field', uid: p.uid } }); if (done) { was.fielded.add(p.uid); p._slot = null; } break; }
      case '换下': { const p = who(a.名, a.精锐, '场上', a.带); done = !!p && C.apply(m, ps, { act: { kind: 'bench', uid: p.uid } }); if (done) { was.benched.add(p.uid); p._slot = null; } break; }
      default: break;
    }
    if (!done) fail.push(a); else if (!['得干员', '得装备', '去掉'].includes(a.类)) walked++;
  }
  return { 局面: dump(m, ps, q, { ...was, steps: walked, came }), 没记上: fail, 提醒: warn };
}

const tierOf = (n, diy) => { const id = chessId(n, false); if (id) return data.chess[id].tier; return (diy || []).find((x) => x.名 === n)?.阶 || 5; };
/** 局面 a 和画面 e 差多少。e：{ 换回合, 资金, 商店等级, 商店, 备战阶, 场上阶, 已上场, 装备栏 }，没看清的是 null。 */
function unlike(a, e, fresh, pending = null) {
  const cnt = (l) => l.reduce((m, x) => m.set(x, (m.get(x) || 0) + 1), new Map()), lack = (x, y) => [...x].reduce((s, [k, n]) => s + Math.max(0, n - (y.get(k) || 0)), 0), odd = (x, y) => lack(x, y) + lack(y, x);
  const on = a.干员.filter((u) => u.场上), off = a.干员.filter((u) => !u.场上), tiers = (l) => cnt(l.map((u) => tierOf(u.名, a.自选))); let d = 0;
  if (e.备战阶) d += odd(tiers(off), cnt(e.备战阶.filter(Boolean)));
  if (e.已上场 != null) d += Math.abs(on.length - e.已上场);
  if (e.场上阶) {
    d += 0.5 * lack(tiers(on), cnt(e.场上阶.map((x) => x.阶)));
    const at = new Map(e.场上阶.map((x) => [`${x.行},${x.列}`, x.阶]));
    if (!e.换回合) for (const u of on) if (u.行 != null && u.行 !== 12 && at.get(`${u.行},${u.列}`) !== tierOf(u.名, a.自选)) d += 0.12;      // 说他还在，可那一格不是他：同阶的两个人里分得出是谁走了
  }
  if (e.备名) {                                                       // 认出了脸的：那儿没有这个人就不对；脸是熟的、画面上却没见着，也不大对
    const name = (l, know) => cnt(l.map((u) => u.名).filter((n) => !know || know.includes(n)));
    d += 0.9 * (lack(cnt(e.备名), name(off)) + lack(cnt(e.场名), name(on))) + 0.6 * lack(name(off, e.熟), cnt(e.备名)) + 0.25 * lack(name(on, e.熟), cnt(e.场名));
  }
  if (e.装备栏) {
    d += odd(cnt(a.装备栏.map((x) => x.名)), cnt(e.装备栏.map((x) => x.名).filter(Boolean)));
    for (const n of new Set(e.装备栏.map((x) => x.名).filter(Boolean))) {      // 名字一样、一个进阶一个普通：不是同一件；白得一件进阶的也少见
      const v = e.装备栏.filter((x) => x.名 === n), o = a.装备栏.filter((x) => x.名 === n), up = v.filter((x) => x.进阶 === true).length, dull = v.filter((x) => x.进阶 === false).length, had = o.filter((x) => x.进阶).length;
      d += 0.5 * (Math.max(0, up - had) + Math.max(0, had - (v.length - dull) - Math.max(0, o.length - v.length)));
    }
  }
  if (e.商店等级 && a.商店等级 !== e.商店等级) d += 3;
  if (e.换回合) return d;
  if (e.奖励 != null) {                                              // 几选一还摆着 = 没拿成；账上该有、画面上没有：可能只是还没弹出来
    const names = (o) => (o?.项 || []).filter((x) => x && !x.已拿 && x.名).map((x) => x.名), was = names(pending), mine = names(a.奖励), now = e.奖励名 || [], open = (a.奖励?.项 || []).some((x) => x && !x.已拿);
    const next = was.length && now.length && !now.some((n) => was.includes(n));      // 摆着的是另一批：上一批已经拿了，又合成了一个
    if (next && open && mine.every((n) => was.includes(n))) d += 2; else if (open !== e.奖励) d += e.奖励 ? (next ? 0.5 : 2) : 0.8;
  }
  if (e.资金 != null && a.资金 !== e.资金) d += 1.5 + Math.min(1.5, 0.3 * Math.abs(a.资金 - e.资金));
  if (e.商店) { const goods = (l) => cnt((l || []).filter((x) => x && !x.已售 && x.名).map((x) => x.名)), old = goods(fresh || a.商店), now = goods(e.商店); d += fresh ? (now.size && !lack(now, old) ? 4 : 0) : odd(old, now); }
  return d;
}
/** 对账：计划里可能漏了几步。挨个试「漏了这几步」重新记一遍账，挑和画面最像的那种说法；一样说得通的别的说法也报出来。 */
export function settle(q, steps, eye) {
  const N0 = steps.length, n = eye.做到 == null ? N0 : Math.min(N0, eye.做到 + (eye.半步 === true ? 1 : 0)), rest = Array.from({ length: N0 - n }, (_, i) => n + i);      // 代打根本没碰过的那几步，不用猜
  const all = new Map(), least = () => [...all.values()].sort((a, b) => a.费 - b.费)[0], stop = performance.now() + 1800, late = () => performance.now() > stop;      // 步子多的时候组合会爆，到点就用眼下最像的
  const go = (part) => {
    const out = [...part, ...rest], id = out.join(); if (all.has(id)) return;
    const acts = steps.filter((_, i) => !out.includes(i)), r = book(q, acts), same = (l, x) => (l || []).filter((y) => y.名 === x.名 && (y.进阶 == null || !!y.进阶 === !!x.进阶)).length;
    const far = (z) => unlike(z, eye, acts.some((x) => x.类 === '刷新') ? q.商店 : null, q.奖励) + (eye.装备栏 ? 0.6 * acts.filter((x) => x.类 === '装备' && same(eye.装备栏, x) > same(z.装备栏, x)).length : 0); let d = far(r.局面);
    if (d >= 1) for (const w of r.局面.待认 || []) if (w.类 === '干员' && !w.精锐) for (const n of w.可能 || []) if (!late() && r.局面.干员.filter((u) => u.名 === n && !u.精锐).length === 2) d = Math.min(d, 0.4 + far(book(r.局面, [{ 类: '得干员', 名: n }]).局面));      // 白送的人可能正好凑成三个
    const tail = out.every((i, k) => i === N0 - out.length + k);
    const sure = eye.做到 == null ? null : steps.reduce((c, _, i) => c + (out.includes(i) ? (i < eye.做到 ? 1.2 : 0) : i < eye.做到 ? 0 : i === eye.做到 && eye.半步 === true ? 0.3 : 1.5), 0);      // 代打亲眼看着做成的，不轻易推翻；它没碰过的，也别当做了
    all.set(id, { 漏: out, 差: d, 费: d + (sure ?? (!out.length ? 0 : tail ? 0.2 + 0.1 * out.length : 0.6 * out.length)), 局面: r.局面 });      // 时间不够、最后几步没做的最常见
  };
  for (let k = 0; k <= n; k++) go(Array.from({ length: k }, (_, i) => n - k + i));
  for (let i = n - 1; i >= 0; i--) go([i]);
  if (least().差 >= 1) for (let j = n - 1; j > 0 && !late(); j--) for (let i = j - 1; i >= 0 && !late(); i--) go([i, j]);
  if (least().差 >= 1) for (let k = 2; k < n && !late(); k++) for (let i = n - k - 1; i >= 0 && !late(); i--) go([i, ...Array.from({ length: k }, (_, x) => n - k + x)]);      // 中间一步没成，后面几步又还没做到
  const who = (x) => x.局面.干员.map((u) => (u.精锐 ? '★' : '') + u.名 + (u.场上 ? '@' : '')).sort().join(), b = least();
  return { 漏: b.漏, 差: b.差, 局面: b.局面, 别的: [...all.values()].filter((x) => x.费 < b.费 + 0.45 && who(x) !== who(b)).sort((x, y) => x.费 - y.费).slice(0, 8).map((x) => ({ 漏: x.漏, 干员: x.局面.干员 })) };
}

/** 机变：六张里挑一张。 */
export function pickCard(q, cards) {
  const { m, ps, warn } = build(q); const N = netOf(m, ps);
  const real = cards.map((c) => { if (!c) return null; if (c.类 === '装备' || itemId(c.名, c.进阶)) { const id = itemId(c.名, c.进阶); if (id) return { kind: 'item', id, tier: data.items[id]?.tier || 1, name: c.名 }; } const h = cardByName(c.名, c.说明); return h ? (h.enemyKey ? bountyCard(m.gd, h) : tacticCard(h)) : null; });
  const avail = cards.map((c, i) => (c && !c.已拿 && real[i] ? i : -1)).filter((i) => i >= 0);
  if (!avail.length) return { 选: null, 排名: [], 提醒: [...warn, '一张都没认出来'] };
  const kill = (k) => { try { return B.bountyKillChance(m, ps, k); } catch { return 0.5; } };
  const cands = C.enumerate(m, ps, C.context(m, ps), 'card', { cards: real, available: avail, killChance: kill });
  const r = cands.length > 1 ? score(N, m, ps, 'card', cands, { refreshes: 0, buys: 0, sells: 0, steps: 0 }, lineup(m, ps)) : { a: 0, p: [1] };
  const rank = cands.map((c, i) => [cards[c.act.idx].名, +r.p[i].toFixed(3), c.act.idx + 1]).sort((a, b) => b[1] - a[1]);
  return { 选: rank[0][0], 第几张: rank[0][2], 排名: rank, 悬赏: Object.fromEntries(cards.map((c, i) => [c?.名, real[i]?.kind === 'bounty' ? real[i].rounds || 1 : 0]).filter((x) => x[1])), 提醒: warn };
}

/** 自选：开局带谁。 */
export function pickDiy(q) {
  const { m, ps, warn } = build({ ...q, 自选: [] }); const N = netOf(m, ps); ps.diyBring = null; const out = [];
  DIY.bring(m, ps, V, (st, cands) => { const r = score(N, m, ps, 'diy', cands, { refreshes: 0, buys: 0, sells: 0, steps: 0 }, null); if (q.可带) { const okc = (i) => cands[i].act.kind !== 'diy' || q.可带.some((x) => (x.名 ?? x) === cands[i].act.c.name && (x.阶 == null || x.阶 === cands[i].act.tier)), l = cands.map((_, i) => i).filter(okc); if (l.length) r.a = l.reduce((x, y) => (r.p[y] > r.p[x] ? y : x), l[0]); } const a = cands[r.a].act; if (a.kind === 'diy') out.push({ 阶: a.tier, 名: a.c.name, 技能: a.c.skillIndex + 1, 模组: a.c.uniEquipId, 把握: +r.p[r.a].toFixed(3) }); return r.a; });
  return { 带: out, 提醒: warn };
}

/** 「更换指令」：三张里挑一张（策略名）。返回第几张（1 起）和换完以后的指令记录。 */
export function pickSwap(q, names) {
  const { m, ps } = build(q), ids = names.map((n) => { const l = data.bands[bandId(n)]?.skills || []; return (l.find((x) => x.type !== 'NONE') || l[0])?.effectId || null; }), ok2 = ids.map((x, i) => (x ? i : -1)).filter((i) => i >= 0);
  if (!ok2.length) return { 第几张: 1, 名: names[0] };
  const i = ok2[Math.max(0, CMD.draft(ps, ok2.map((k) => ids[k])))]; CMD.BC.beginCommandPrep(ps);
  if (ps.command) { ps.command.currentEffectId = ids[i]; freshCmd(m, ps, true); }
  return { 第几张: i + 1, 名: names[i], 指令: ps.command ? { 当前: ps.command.currentEffectId, 各: structuredClone(ps.command.records) } : null };
}
/** 单人开局：两组核心盟约选一组（另一组整局不出现）。各搭几个开局，看网络觉得哪边更有把握。 */
export function pickGroup(q, groups) {
  const val = groups.map((_, i) => { let v = 0; const n = 8; for (let s = 1; s <= n; s++) { const { m, ps } = build({ ...q, 回合: 1, 资金: 4, 商店等级: 1, 干员: [], 商店: [], 停用盟约: [...(q.停用盟约 || []), ...groups[1 - i]], 种子: s }); ps.shop.freeRefreshes = 1; try { ps.refresh(); } catch { /* 空店也能估 */ } const c = C.enumerate(m, ps, C.context(m, ps), 'econ', { frozeThisPrep: false, fielded: new Set(), benched: new Set(), linked: new Set() }); v += score(netFor(ps.bandId), m, ps, 'econ', c, { refreshes: 0, buys: 0, sells: 0, steps: 0 }, null).value / n; } return +v.toFixed(3); });
  return { 第几组: val[1] > val[0] ? 2 : 1, 值: val };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  netFor('band_bonus');
  process.stdout.on('error', () => process.exit(0));      // 悬浮窗关了就安静地退出
  const say = (o) => process.stdout.write(JSON.stringify(o) + '\n');
  say({ 就绪: true });
  for await (const line of createInterface({ input: process.stdin })) {
    if (!line.trim()) continue;
    let q = null;
    try { q = JSON.parse(line); const t0 = performance.now(); const r = q.问 === '机变' ? pickCard(q.局面, q.牌) : q.问 === '自选' ? pickDiy(q.局面) : q.问 === '换指令' ? pickSwap(q.局面, q.牌) : q.问 === '选组' ? pickGroup(q.局面, q.组) : q.问 === '记账' ? book(q.局面, q.做) : q.问 === '对账' ? settle(q.局面, q.步骤, q.画面) : advise(q.局面, { limit: q.最多 || 60 }); say({ ...r, 号: q.号, 毫秒: Math.round(performance.now() - t0) }); }
    catch (e) { say({ 错: String(e?.stack || e).slice(0, 900), 号: q?.号 }); }
  }
}
