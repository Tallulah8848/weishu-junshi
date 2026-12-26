// 摆位.mjs — 站位 + 装备军师。给出「谁上场、站哪格、朝哪边、装备给谁」，让自己对首领的伤害最高；普通回合不漏怪、多叠层。
//
// 用法：node 摆位.mjs           常驻。标准输入每行一个 JSON 问题，标准输出每行一个 JSON 回答（先出一行 {"就绪":true}）。
//   问：{"id":1,"局面":{…军师脑.mjs dump() 的格式…},"秒":3,"先给秒":0}
//   答：{"id":1,"好":true,"站位":[{名,精锐,行,列,朝,装备}],"换装备":[{装备,进阶,给,给精锐,做}],"地形":[[…]],"好处":"…","预计":{…},"理由":"…","假设":[…],"毫秒":2700}
//   给了「先给秒」会先回一条「阶段」是「先给一版」的，再回「最终」。同一份局面再问一次，会接着上次的继续算。
// 引擎用的是 v311/Stronghold-Protocol 里现成的模拟（只读它，不改它）：先用它自带 AI 的排阵办法出一批摆法，
// 再把每套摆法真的打一遍（server/sim），留伤害最高的，接着在最好的那套上换位置、换朝向、换装备继续试。
//
// 坐标：行 12 是最上面一排，行 9 是最下面一排；列 2 在最左边（自家目标点那侧），列 10 在最右边（敌人进场那侧）。
// 首领回合地图换成首领场地，但格子编号不变（联机里坐右半边的人，画面左右是反的，见 侧）。
import { isMainThread, parentPort, Worker, workerData } from 'node:worker_threads';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { createInterface } from 'node:readline';
import { spawn } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { patchAbyss } from './敌人表.mjs';

const VERSION = 'act3autochess@V3_1_1';
const HERE = path.dirname(fileURLToPath(import.meta.url));
const ENGINE = path.resolve(HERE, '..', 'v311', 'Stronghold-Protocol');
const load = (p) => import(pathToFileURL(path.join(ENGINE, p)).href);
{
  // 引擎按命令行里的 --version 选赛季数据（子线程看 workerData.argv）
  const argv = !isMainThread && workerData?.argv ? workerData.argv : process.argv;
  if (!argv.includes('--version')) argv.push('--version', VERSION);
}
await load('tools/versions/runtime.mjs');
const [{ Match }, { VirtualScheduler }, { getData }, B, { previewPlayer }, FA, W, BD, { PHASE, GEO }, { deriveSeed, createRng }, { rehearsalCap }, TW] = await Promise.all([
  load('server/match/Match.js'), load('server/match/scheduler.js'), load('server/data.js'), load('server/match/bot.js'), load('server/match/preview.js'),
  load('server/match/finalAssault.js'), load('server/match/waves.js'), load('server/match/board.js'), load('shared/constants.js'), load('server/sim/rng.js'),
  load('server/sim/rehearsal.js'), load('server/match/botStrategyContract.js'),
]);
const quiet = { warn() {}, error() {}, info() {}, debug() {} };
// 敌人数值用官方 12-23 平衡补丁后的（复刻版自带的是补丁前的）
export const data = patchAbyss(getData({ log: quiet }));
/** 每个人实际带的技能和模组（和买卖脑子用同一张表，也就是「技能模组表.md」让你换的那些）。不套这张表，换过技能的人全按默认技能算。 */
const LOADOUT = await (async () => {
  if (process.env.BAIWEI_LOADOUT === '0') return null;
  try {
    const { checkLoadout } = await load('shared/protocol.js'), r = checkLoadout(JSON.parse(readFileSync(path.resolve(HERE, '..', 'alpha-ark', 'data', 'loadout_v3_1_1.json'), 'utf8')), (id) => data.chess[id]);
    if (!r?.ok) { console.error('技能模组表没套上', JSON.stringify(r).slice(0, 300)); return null; }
    return Object.freeze(Object.fromEntries(Object.entries(r.loadout).map(([id, e]) => [id, Object.freeze({ skill: e.skill, module: e.module ?? null })])));
  } catch (e) { console.error('技能模组表没套上', e?.message); return null; }
})();
const DIRS = ['RIGHT', 'UP', 'DOWN', 'LEFT'];
const key = (r, c) => `${r},${c}`;

// ---------------------------------------------------------------- 局面 → 引擎里的一局
/**
 * 把一份「家底」变成引擎里停在休整期的一局。st：
 *  { mode, round, stage, boss, hiddenBoss, disabled:[], side:'L'|'R', alive, seed, pick, factions,
 *    me: { band, lp, layers:{}, cap, chess:[{id, items:[id], on, row, col, dir, meta}], held:[id], extra:{…} }, mate: 同上 | null }
 */
export class Field {
  constructor(st) {
    this.st = st;
    const mode = data.config.modes[st.mode];
    const solo = !/multi/.test(st.mode);
    const seats = (solo ? [0] : [0, 1, 2, 3]).map((i) => ({ seat: i, playerId: `p${i}`, name: `p${i}`, isBot: true, connected: true }));
    const m = this.m = new Match({ roomCode: 'BW', mode: solo ? 'solo' : 'coop', difficulty: mode.difficulty, modeId: st.mode, seats, seed: st.seed ?? 20261224, data, log: quiet,
      scheduler: new VirtualScheduler(), botRehearsal: 6, send: () => true, broadcast() {}, onEnd() {} });
    // 盟约一亮，引擎会把「每叠 N 层送一件」的欠账补发（维多利亚的重锤、远见的钱）。这里的局面是照抄来的，早领过了，不能再发一遍
    const tell = m.dispatch; m.dispatch = function (ps, hook, ...a) { return hook === 'onActiveBonds' ? undefined : tell.call(this, ps, hook, ...a); };
    this.solo = solo;
    m.round = st.round;
    m.phase = PHASE.PREP;
    m.stageId = st.stage; m.stage = m.gd.stage(st.stage);
    m.bossId = st.boss; m.hiddenBossId = st.hiddenBoss;
    m.disabledBonds = st.disabled || [];
    if (m.bondChoice) m.bondChoice.picked = 0;
    const [me, mate, ...rest] = m.order;
    this.me = me; this.mate = solo ? null : mate;
    // 还活着几个人决定血池多大（只影响首领回合）
    const alive = Math.max(1, Math.min(seats.length, st.alive ?? seats.length));
    rest.slice(Math.max(0, alive - 2)).forEach((p) => { p.alive = false; });
    if (mate && alive < 2) { mate.alive = false; this.mate = null; }
    const gd = m.gd;
    this.boss = st.round === gd.bossRound || (st.round === gd.hiddenRound && !!gd.hiddenRound);
    this.hidden = this.boss && st.round === gd.hiddenRound && st.round !== gd.bossRound;
    const only = (x) => { const l = []; l[st.round] = x; return { picks: l }; }; // 引擎只认数组
    const src = st.pick ? only(st.pick) : st.pickType ? only(W.pickRoundEntry(gd, createRng(deriveSeed(st.waveSeed ?? 7, `wave:${st.round}`)), st.pickType, st.round)) : (st.factions && st.factions.length ? st.factions : m.factions);
    const rng = createRng(deriveSeed(st.waveSeed ?? 7, `wave:${st.round}`));
    if (this.boss) {
      m.wave = null;
      const bossId = this.hidden ? st.hiddenBoss : st.boss;
      const players = this.mate && !st.solo1 ? (st.side === 'R' ? [mate.playerId, me.playerId] : [me.playerId, mate.playerId]) : [me.playerId];
      m.bossPairs = [players];
      m.bossWaves = [{ players, wave: W.buildBossWave(gd, rng, src, st.round, { bossId, solo: solo || players.length === 1 }) }];
      this.poolHp = FA.bossPoolHp(gd, bossId, m.alivePlayers().length);
      this.cap = B.faRehearsalTicks(m);
    } else {
      m.wave = W.buildNormalWave(gd, rng, src, st.round);
      this.poolHp = 0;
      this.cap = rehearsalCap(m.wave.timeLimit);
    }
    this.pieces = this.fill(me, st.me);
    this.held = st.me.held || [];
    if (this.mate) this.matePieces = st.mirror ? this.fill(mate, { ...st.me, held: [] }) : st.mate ? this.fill(mate, st.mate) : [];
    if (this.mate && st.mate && st.mateArrange) B.arrange(m, mate); // 队友的摆法不是这张图的：按这张图重新排
    this.map = me.deployMap();
  }

  /** 一个人的家底。返回按 st.chess 顺序排的棋子。 */
  fill(ps, p) {
    const x = p.extra || {};
    if (p.diy) { try { ps.setDiy(p.diy, { allowBot: true }); this.m._applyDiyBring(ps, Object.keys(p.diy)); } catch { /* 自选不支持就当普通位 */ } }
    const gd = ps.gd;
    if (LOADOUT) ps.loadout = LOADOUT;      // 队友带什么技能不知道，也按这张表算
    ps.bandId = p.band; ps.lp = p.lp ?? 30;
    ps.layers = { ...(p.layers || {}) };
    ps.bondCountBonus = { ...(x.bondCountBonus || {}) };
    ps.effects = x.effects ? structuredClone(x.effects) : [];
    ps.deviceOverrides = { ...(x.deviceOverrides || {}) };
    ps.tileOverrides = { ...(x.tileOverrides || {}) };
    ps.counters = { ...(x.counters || {}) };
    ps.bounties = x.bounties ? structuredClone(x.bounties) : [];
    ps.deployCapBonus = (p.cap ?? 8) - gd.deployCap;
    if (x.shopLevel) ps.shop.level = x.shopLevel;
    if (x.stats) Object.assign(ps.stats, x.stats);
    ps.hand = new Array(Math.max(10, p.chess.length + 2)).fill(null);
    ps.board = new Map();
    const out = p.chess.map((c) => {
      const q = ps.newPiece('chess', c.id, { meta: c.meta ? structuredClone(c.meta) : {} });
      q.items = (c.items || []).map((id) => ps.newPiece('item', id));
      q.dir = c.dir || 'RIGHT';
      return q;
    });
    ps.funds = 0;
    ps._deployMap = null; ps._deployField = undefined;
    const map = ps.deployMap();
    let h = 0;
    p.chess.forEach((c, i) => {
      const q = out[i], k = key(c.row, c.col);
      if (c.on && c.row != null && !ps.board.has(k) && ps.board.size < ps.deployCap && BD.canPlace(map, BD.placeClass(ps, gd.chess(c.id)), c.row, c.col)) ps.board.set(k, q);
      else ps.hand[h++] = q;
    });
    (p.held || []).forEach((id) => { const q = ps.newPiece('item', id); const i = ps.temp.findIndex((z) => z == null); if (i >= 0) ps.temp[i] = q; else ps.temp.push(q); });
    if (x.command) { ps.command = structuredClone(x.command); ps.commandMarks = structuredClone(x.commandMarks || []); }
    ps.recompute();
    for (const q of [...ps.board.values()]) if (q.kind === 'chess') ps.grantTokensFor(q);
    // 记录里摆好的召唤物（考试时的队友）
    for (const t of p.tokens || []) {
      const owner = out[t.owner];
      const card = owner && [...ps.hand, ...ps.temp].find((z) => z && z.kind === 'token' && z.ownerUid === owner.uid && z.id === t.id);
      if (card) try { ps.move(card.uid, { area: 'board', row: t.row, col: t.col }, t.dir); } catch { /* 放不下就算了 */ }
    }
    ps.recompute();
    return out;
  }

  /** 一套摆法 → 引擎的棋盘。plan：{ units:[{i, row, col, dir, items?}], tokens:[{id, i, row, col, dir}] } */
  boardOf(plan, pieces = this.pieces) {
    const board = new Map();
    for (const u of plan.units) {
      const p = pieces[u.i];
      board.set(key(u.row, u.col), { ...p, dir: u.dir, items: u.items ? u.items.map((id, j) => p.items[j]?.id === id ? p.items[j] : { uid: 900000 + u.i * 10 + j, kind: 'item', id }) : p.items });
    }
    let n = 0;
    for (const t of plan.tokens || []) if (!board.has(key(t.row, t.col))) board.set(key(t.row, t.col), { uid: 800000 + n++, kind: 'token', id: t.id, count: 1, ownerUid: pieces[t.i].uid, dir: t.dir, meta: {} });
    return board;
  }

  /** 首领战的战斗参数（照 bot.js bossCandidateOpts，种子可换）。 */
  bossOpts(board, seed, plan) {
    const { m, me } = this, gd = m.gd, g = m.bossGroupOf(me), wave = g.wave;
    const players = g.players.map((id) => m.players.get(id));
    let spawns = wave.spawns.map((s) => ({ ...s, mods: s.mods ? { ...s.mods } : undefined }));
    const waveSpawns = wave.spawns.map((s) => ({ ...s, mods: s.mods ? { ...s.mods } : undefined }));
    players.forEach((p, j) => { for (const b of W.bountySpawns(gd, m.round, wave, p.bounties, p.playerId, { solo: !!m.isSolo, side: j === 0 ? 'L' : 'R' })) spawns.push(b); });
    let routes = wave.routes;
    const teamLp = m.alivePlayers().reduce((s, p) => s + Math.max(0, p.lp), 0);
    const kind = this.hidden ? 'hidden' : 'boss', inputs = [];
    players.forEach((p, j) => {
      const view = previewPlayer(p, p === me ? board : this.st.mirror ? this.boardOf(plan, this.matePieces) : p.board);
      const input = view.battleInput({ side: j === 0 ? 'L' : 'R', colOffset: j === 0 ? 0 : 8 });
      input.lpForBoss = teamLp;
      const ev = { input, kind, round: m.round, spawns, waveSpawns, routes, side: players.length > 1 ? (j === 0 ? 'L' : 'R') : null, preview: true };
      m.dispatcher.dispatch(view, 'onBattleStart', ev);
      inputs.push(ev.input && typeof ev.input === 'object' ? ev.input : input);
      if (Array.isArray(ev.spawns)) spawns = ev.spawns;
      if (Array.isArray(ev.routes)) routes = ev.routes;
    });
    return { seed, kind, modeId: m.modeId, round: m.round, stageId: m.stageId, rect: { ...GEO.BOSS_RECT }, timeLimit: Infinity, players: inputs, spawns: m._sanitizeSpawns(spawns), routes,
      sharedBoss: new FA.SharedBossPool(this.poolHp), flags: { layerGainsEnabled: FA.bossLayerGainsEnabled(gd), ...gd.dp, enemyScale: gd.enemyScale(m.round) }, fieldId: 'bw', enemyOverrides: wave.overrides,
      waveId: wave.templateId, bossId: this.hidden ? m.hiddenBossId : m.bossId };
  }

  /** 一场战斗的参数，两种引擎都吃这个。 */
  optsOf(plan, seed = 1, hard = 1) {
    const { m, me } = this, board = this.boardOf(plan), s = deriveSeed(0xB1A5, `${seed}`);
    const opts = this.boss ? this.bossOpts(board, s, plan) : { ...m._normalOpts(me, { preview: true, board }), seed: s, fieldId: 'bw' };
    if (hard !== 1 && !this.boss && Array.isArray(opts.spawns)) opts.spawns = opts.spawns.map((x) => ({ ...x, mods: { ...(x.mods || {}), hpMul: (x.mods?.hpMul ?? 1) * hard, atkMul: (x.mods?.atkMul ?? 1) * hard } }));
    return opts;
  }
  /** 联防：自己守得完美以后，替漏怪的队友再守一场（照 server/match/unite.js：带着刚打完的血量和技力，不叠层）。r = 刚打完那场我这边的结果，sent = 要放进来的怪。 */
  uniteOpts(plan, seed, r, sent) {
    const { m, me } = this, gd = m.gd, board = this.boardOf(plan), view = previewPlayer(me, board), limit = m.wave?.timeLimit || 60, carry = new Map(), toks = new Set([...board.values()].filter((p) => p.kind === 'token').map((p) => p.uid));
    for (const x of r?.unitsEnd || []) {
      if (x?.uid == null) continue;
      const sp = Number.isFinite(x.sp) ? Math.max(0, x.sp) : 0;
      if (toks.has(x.uid)) { if (x.alive) carry.set(x.uid, { sp }); } else carry.set(x.uid, x.alive ? { hpPct: Number.isFinite(x.hpPct) ? Math.max(0, Math.min(1, x.hpPct)) : 1, sp } : { down: true });
    }
    const wave = W.buildUniteWave(gd, sent, 1, limit), input = view.battleInput({ side: 'L', colOffset: 0, carry, reached: true }), ev = { input, kind: 'unite', round: m.round, spawns: wave.spawns, preview: true };
    m.dispatcher.dispatch(view, 'onBattleStart', ev);
    return { seed: deriveSeed(0xB1A5, `u${seed}`), kind: 'unite', modeId: m.modeId, round: m.round, stageId: m.stageId, rect: { ...GEO.UNITE_RECT }, timeLimit: limit, players: [ev.input && typeof ev.input === 'object' ? ev.input : input], spawns: m._sanitizeSpawns(wave.spawns), routes: wave.routes,
      sharedBoss: null, flags: { layerGainsEnabled: false, ...gd.dp }, fieldId: 'u', enemyOverrides: m.wave?.overrides || {}, waveId: wave.templateId };
  }
  /** 队友大概会漏过来哪些怪：同一波里抽，个数按这一回合模拟里的平均数。 */
  strays(seed, n = STRAY[this.m.round] || 0) {
    const all = (this.m.wave?.spawns || []).filter((x) => x.enemyKey && !(x.action && String(x.action).toUpperCase() !== 'SPAWN')).flatMap((x) => Array.from({ length: Math.max(1, Math.min(20, x.count || 1)) }, () => x)), rnd = rngOf(seed * 7919 + this.m.round);
    return all.length ? Array.from({ length: n }, () => { const x = all[Math.floor(rnd() * all.length)]; return { enemyKey: x.enemyKey, mods: x.mods ? { ...x.mods } : null, lpr: x.lpr ?? 1, sourcePlayerId: 'mate', tag: null, bounty: null }; }) : [];
  }
  /** 开打（还没往前推）。 */
  begin(plan, seed = 1, hard = 1) {
    const b = this.m.newBattle(this.optsOf(plan, seed, hard), { preview: true });
    // 胄的无人机死掉会扣首领 2% 血：联机里真游戏不生效（单次 ≥30 万整下作废），也不是我打的，这里直接关掉
    if (this.boss) { const lose = b.loseHp; b.loseHp = function (t, v, o) { return o?.noHitLimit ? 0 : lose.call(this, t, v, o); }; }
    return { b, n: 0, plan };
  }
  /** 往前推到第 to 个 tick（1 秒 = 30 tick，游戏里两倍速，所以 60 tick = 真实 1 秒）。 */
  run(h, to) { const b = h.b, end = Math.min(to, this.cap); while (h.n < end && !b.finished) { b.step(); h.n++; } return b.finished || h.n >= this.cap; }
  /** 现在打成什么样。end = 结算（到点还没完就按时间到算，场上剩的算漏）。 */
  look(h, end = false) {
    const { me } = this, b = h.b, sec = h.n / 30;
    if (end && !b.finished) b.forceEnd('timeout');
    if (!end) { const q = b._perPlayer?.[me.playerId]; if (q) return { dmg: Math.max(0, Number(q.bossDamage) || 0), leaks: q.leaked.reduce((x, l) => x + (l && l.counted !== false ? 1 : 0), 0), kills: q.killed || 0, sec }; }
    const r = b.result(), pp = r.perPlayer[me.playerId] || {}, by = {};
    if (this.boss && typeof b.leaderHits === 'function') for (const x of b.leaderHits()) if (x.pid === me.playerId) { const i = this.pieces.findIndex((p) => p.uid === x.uid); if (i >= 0) by[i] = x.dmg; }
    return { dmg: Math.max(0, Number(pp.bossDamage) || 0), leaks: (pp.leaked || []).filter((l) => l && l.counted !== false).length, kills: pp.killed || 0, gain: Object.values(pp.layerGains || {}).reduce((a, x) => a + (Number(x) || 0), 0), sec, by,
      dead: (pp.unitsEnd || []).filter((u) => !u.alive).length, err: r.errors || 0 };
  }
  /** 从头打到尾。 */
  play(plan, seed = 1, cap = this.cap) { const h = this.begin(plan, seed); this.run(h, cap); return this.look(h, true); }
  /** 直接规定每个人身上的装备。 */
  setItems(items) {
    this.pieces.forEach((p, i) => { p.items = (items[i] || []).map((id) => this.me.newPiece('item', id)); }); this.me.recompute();
    if (this.st.mirror) { this.matePieces.forEach((p, i) => { p.items = (items[i] || []).map((id) => this.mate.newPiece('item', id)); }); this.mate.recompute(); }
  }

  /** 现在棋盘上的摆法。gear = 连身上的装备一起记（只在照搬别人摆好的局面时用）。 */
  current(gear = false) {
    const at = new Map(this.pieces.map((p, i) => [p.uid, i])), units = [], tokens = [];
    for (const [k, p] of this.me.board) {
      const [row, col] = k.split(',').map(Number);
      if (p.kind === 'chess') units.push({ i: at.get(p.uid), row, col, dir: p.dir || 'RIGHT', ...(gear ? { items: p.items.map((x) => x.id) } : {}) });
      else if (at.has(p.ownerUid)) tokens.push({ id: p.id, i: at.get(p.ownerUid), row, col, dir: p.dir || 'RIGHT' });
    }
    return { units, tokens };
  }
}

// ---------------------------------------------------------------- 候选摆法
const noop = () => {};
const none = function* () { return null; };
/** 只用来把一套摆法落到棋盘上（不买卖、不戴装备）。 */
const PLACE = B.createBotPrepSteps({ takeOffers: noop, sellJunk: noop, buyLoopSteps: none, levelUp: noop, planSpendSteps: none, spendDown: noop, maybeFreeze: noop, equipItems: noop, resolveTemp: noop,
  freeHandSlot: noop, rememberOwned: noop, ready: noop });
const planKey = (p) => [...p.units].sort((a, b) => a.i - b.i).map((u) => `${u.i}@${u.row},${u.col}${u.dir[0]}${u.items ? `[${u.items}]` : ''}`).join(' ') + '|' + [...(p.tokens || [])].map((t) => `${t.id}${t.i}@${t.row},${t.col}${t.dir[0]}`).sort().join(' ');

Object.assign(Field.prototype, {
  /** 这一格这个人站不站得了。 */
  canStand(i, r, c) { return BD.canPlace(this.map, BD.placeClass(this.me, this.me.gd.chess(this.pieces[i].id)), r, c); },
  /** 能站的格子。 */
  tilesOf(i) { return BD.legalTiles(this.map, BD.placeClass(this.me, this.me.gd.chess(this.pieces[i].id))); },
  /** 召唤物能不能放那儿（格子种类 + 有的必须放在主人攻击范围里 / 外）。 */
  tokenOk(t, u) {
    const rec = this.me.gd.token(t.id);
    if (!rec || !BD.canPlace(this.map, BD.positionClass(rec), t.row, t.col)) return false;
    const card = { kind: 'token', id: t.id, ownerUid: this.pieces[t.i].uid }, owner = { key: key(u.row, u.col), piece: this.pieces[t.i], dir: u.dir }, k = key(t.row, t.col);
    const inn = this.me.summonRange(card, owner), out = this.me.summonExcluded(card, owner);
    return !(inn && !inn.has(k)) && !(out && out.has(k));
  },
  /** 整套合不合规矩：不重叠、不超上场人数、格子站得了。返回 null 或原因。 */
  why(plan) {
    const occ = new Set(), who = new Map();
    if (plan.units.length > this.me.deployCap) return '超过上场人数';
    for (const u of plan.units) {
      const k = key(u.row, u.col);
      if (who.has(u.i)) return '同一个人放了两次';
      if (occ.has(k)) return '两个人站一格';
      if (!DIRS.includes(u.dir)) return '朝向不对';
      if (!this.canStand(u.i, u.row, u.col)) return '这格站不了';
      occ.add(k); who.set(u.i, u);
    }
    for (const t of plan.tokens || []) {
      const k = key(t.row, t.col), u = who.get(t.i);
      if (!u) return '召唤物的主人不在场';
      if (occ.has(k)) return '召唤物和别人站一格';
      if (!this.tokenOk(t, u)) return '召唤物放不了那格';
      occ.add(k);
    }
    return null;
  },
  /** 改完位置后，把放不住的召唤物挪到最近的合法空格；实在没有就先不放。 */
  fixTokens(plan) {
    const occ = new Set(plan.units.map((u) => key(u.row, u.col))), who = new Map(plan.units.map((u) => [u.i, u])), out = [];
    for (const t of plan.tokens || []) {
      const u = who.get(t.i);
      if (!u) continue;
      let best = null, bd = 1e9;
      if (!occ.has(key(t.row, t.col)) && this.tokenOk(t, u)) best = t;
      else for (const [r, c] of this.map.size ? [...this.map.keys()].map((k) => k.split(',').map(Number)) : []) {
        const q = { ...t, row: r, col: c }, d = Math.abs(r - t.row) + Math.abs(c - t.col);
        if (d < bd && !occ.has(key(r, c)) && this.tokenOk(q, u)) { best = q; bd = d; }
      }
      if (best) { occ.add(key(best.row, best.col)); out.push(best); }
    }
    return { units: plan.units, tokens: out };
  },
  /** 引擎的摆法（LayoutPlan）落到棋盘上，顺带把召唤物也放好，读成我们的格式。 */
  settle(plan, chosen, plans) {
    B.runSteps(PLACE.prepEnd(this.m, this.me, { done: true, best: plan, plans: plans || [null], chosen }));
    return this.current();
  },
  /** 自带 AI 会拿去彩排的全部摆法（第一套是它的默认摆法）。棋盘会停在最后一套上。 */
  stockPlans(limit = 8) {
    const { m, me } = this;
    let got = null;
    const old = m.botRehearsal;
    m.botRehearsal = limit;
    m.delegateRehearsal = ({ chosen, plans }) => { got = { chosen, plans }; return { done: true, best: plans[0], plans, chosen, run: () => true }; };
    try { B.arrange(m, me, { final: true, defer: true, delegate: true }); } finally { m.botRehearsal = old; m.delegateRehearsal = undefined; }
    if (!got) return [this.current()];
    return got.plans.map((p) => this.settle(p, got.chosen, [null, ...got.plans]));
  },
  /** 换一批人上场后的默认摆法。 */
  layoutFor(ids, params) {
    const chosen = ids.map((i) => this.pieces[i]), plan = B.planLayout(this.m, this.me, chosen, { ...B.LAYOUT_PARAMS, ...(params || {}) });
    plan.lineup = new Set(chosen.map((p) => p.uid));
    for (const [k, p] of [...this.me.board]) if (p.kind === 'chess' && !plan.lineup.has(p.uid)) { this.me.board.delete(k); const h = this.me.hand.findIndex((x) => x == null); if (h >= 0) this.me.hand[h] = p; else this.me.hand.push(p); }
    this.me.recompute();
    return this.settle(plan, chosen);
  },
  /** 把一套摆法真的放到棋盘上（给下一步的站位模型 / 戴装备用）。 */
  put(plan) {
    const { me } = this, on = new Set(plan.units.map((u) => u.i));
    for (const [k, p] of [...me.board]) { me.board.delete(k); if (p.kind === 'chess') { const h = me.hand.findIndex((x) => x == null); if (h >= 0) me.hand[h] = p; else me.hand.push(p); } }
    for (const u of plan.units) { const p = this.pieces[u.i], h = me.hand.indexOf(p); if (h >= 0) me.hand[h] = null; p.dir = u.dir; me.board.set(key(u.row, u.col), p); }
    for (let h = 0; h < me.hand.length; h++) if (me.hand[h]?.kind === 'token') me.hand[h] = null;
    me.temp = me.temp.map((p) => (p?.kind === 'token' ? null : p));
    me.recompute();
    for (const u of plan.units) if (on.has(u.i)) me.grantTokensFor(this.pieces[u.i]);
    me.recompute();
  },
  /** 整套阵型（人是怎么摆的）：盾堵在一处路口、别的路上离得最近的那格也放一个，输出按疼的先挑、治疗最后，都贴在盾后面打得到路口的地方。
   *  每处路口出两套（第二个盾：去堵别的路 / 站在第一个后面）。2026-12-25 用户亲手改的站法就是这样，彩排里也比一个个挪出来的好。 */
  forms(base, most = 28) {
    const { m, me } = this, gd = me.gd, model = B.fieldModel(m, me), roads = model.routes.filter((r) => !r.fly && r.tiles.length > 2).sort((a, b) => b.n * b.hp - a.n * a.hp), out = [];
    if (!roads.length) return out;
    const at = (k) => k.split(',').map(Number), far = (a, b) => Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1]), way = (a, b) => { const r = b[0] - a[0], c = b[1] - a[1]; return Math.abs(c) >= Math.abs(r) ? (c < 0 ? 'LEFT' : 'RIGHT') : r > 0 ? 'UP' : 'DOWN'; };
    const info = base.units.map((u) => { const c = B.rangeRec(me, gd.chess(this.pieces[u.i].id)), st = c?.stats || {}, heal = c?.dmgType === 'heal' || c?.attackKind === 'heal', wall = !heal && BD.placeClass(me, gd.chess(this.pieces[u.i].id)) === 'melee' && (st.blockCnt ?? 1) > 0 && c?.attackKind !== 'none';
      return { u, c, heal, wall, fly: !!c?.canHitFly, tough: (st.blockCnt || 1) * (st.maxHp || 1000) * (1 + (st.def || 0) / 400), dps: B.effDps(model, c) }; });
    const walls = info.filter((x) => x.wall).sort((a, b) => b.tough - a.tough), rest = info.filter((x) => !x.wall).sort((a, b) => a.heal - b.heal || b.dps - a.dps), fly = model.routes.filter((r) => r.fly);
    const spots = new Map(); // 路口：路上的一格 → 怪从哪边来
    for (const [ri, r] of roads.entries()) r.tiles.forEach((k, j) => { if (j > 0 && !spots.has(k)) spots.set(k, { ri, j, at: at(k), from: at(r.tiles[j - 1]) }); });
    const heads = [...spots.values()].filter((x) => !walls.length || this.canStand(walls[0].u.i, ...x.at));
    for (const h of heads) for (const deep of walls.length > 1 ? [0, 1] : [0]) {
      const occ = new Set(), units = [], K = new Map(), hold = [], face = [], put = (x, r, c, dir) => { occ.add(key(r, c)); units.push({ ...x.u, row: r, col: c, dir }); };
      const heat = (road, j, w) => { for (const [d, v] of [[0, 2], [1, 3], [2, 1.6], [3, 0.8], [-1, 0.5]]) { const k = road.tiles[j - d]; if (k) K.set(k, Math.max(K.get(k) || 0, v * w)); } };
      const seats = [{ road: roads[h.ri], j: h.j }];
      for (const r of roads) { if (r.tiles.includes(key(...h.at)) || seats.some((x) => x.road === r)) continue; let b = -1; r.tiles.forEach((k, j) => { if (j > 0 && (b < 0 || far(at(k), h.at) < far(at(r.tiles[b]), h.at))) b = j; }); if (b > 0) seats.push({ road: r, j: b }); }
      const back = seats.map((x) => ({ road: x.road, j: x.j + 1 })).filter((x) => x.j < x.road.tiles.length), order = deep ? [seats[0], back[0], ...seats.slice(1), ...back.slice(1)] : [...seats, ...back];
      for (const w of walls) {
        const q = order.find((x) => x && !x.used && this.canStand(w.u.i, ...at(x.road.tiles[x.j])) && !occ.has(x.road.tiles[x.j]));
        let t, dir = 'RIGHT';
        if (q) { q.used = true; t = at(q.road.tiles[q.j]); dir = way(t, at(q.road.tiles[q.j - 1])); heat(q.road, q.j, hold.length ? 0.7 : 1); }
        else { t = this.tilesOf(w.u.i).filter(([r, c]) => !occ.has(key(r, c))).sort((a, b) => far(a, h.at) - far(b, h.at))[0]; if (!t) break; dir = way(h.at, h.from); }
        put(w, t[0], t[1], dir); hold.push(t); face.push([t, STEP[dir]]);
      }
      if (!hold.length) { hold.push(h.at); face.push([h.at, STEP[way(h.at, h.from)]]); heat(roads[h.ri], h.j, 1); }
      for (const r of fly) r.tiles.forEach((k, j) => { if (far(at(k), h.at) <= 3) K.set(`飞${k}`, 1); });
      for (const x of rest) {
        let best = null, bv = -1e9; const mates = new Map(units.map((y) => [key(y.row, y.col), info.find((z) => z.u.i === y.i)?.wall ? 3 : 1]));
        for (const [r, c] of this.tilesOf(x.u.i)) {
          const k0 = key(r, c); if (occ.has(k0)) continue;
          const near = Math.min(...hold.map((y) => far(y, [r, c]))), ahead = face.reduce((a, [y, d]) => a + (Math.abs(r - y[0]) + Math.abs(c - y[1]) <= 3 && (r - y[0]) * d[0] + (c - y[1]) * d[1] > 0 ? 2.5 : 0), 0), road = model.ground.has(k0) ? 0.4 : 0;
          for (const dir of B.PLAN_DIRS) {
            let v = 0; for (const k of B.rangeTiles(x.c, r, c, dir)) v += x.heal ? mates.get(k) || 0 : (K.get(k) || 0) + (x.fly ? K.get(`飞${k}`) || 0 : 0);
            v = v - 0.25 * near - ahead - road; if (v > bv + 1e-9) { bv = v; best = [r, c, dir]; }
          }
        }
        if (!best) break; put(x, ...best);
      }
      if (units.length !== base.units.length) continue;
      const p = this.fixTokens({ units, tokens: base.tokens || [] }); if (this.why(p)) continue;
      out.push({ p, v: [...K.entries()].reduce((a, [k, w]) => a + w * units.reduce((z, y) => { const x = info.find((q) => q.u.i === y.i); return z + (x.heal || !B.rangeTiles(x.c, y.row, y.col, y.dir).includes(k) ? 0 : x.dps); }, 0), 0) });
    }
    const seen = new Set(); return out.sort((a, b) => b.v - a.v).map((x) => x.p).filter((p) => { const k = planKey(p); return !seen.has(k) && seen.add(k); }).slice(0, most);
  },
  /** alpha-ark 站位模型要的局面（照 training/demo/upeval_ai.mjs 的 genState；召唤物按 stronghold-rs summon_info 给）。 */
  arkState(plan) {
    this.put(plan);
    const { m, me: ps } = this, gd = ps.gd, pieces = [], summons = [];
    const card = (p, k) => { const r = gd.chess(p.id); return { uid: p.uid, id: p.id, e: gd.isGolden(p.id) ? 1 : 0, t: gd.tierOf(p.id), it: (p.items || []).map((x) => x.id), at: k, ...(k ? { d: p.dir || 'RIGHT' } : {}),
      ...(r?.diyFor ? { rec: { bonds: r.bonds || [], position: r.position ?? null, canHitFly: !!r.canHitFly, rangeGrid: r.rangeGrid ?? null } } : {}) }; };
    for (const [k, p] of ps.board) if (p.kind === 'chess') pieces.push(card(p, k));
    for (const p of [...ps.hand, ...ps.temp]) {
      if (p?.kind === 'chess') pieces.push(card(p, null));
      else if (p?.kind === 'token') summons.push({ uid: p.uid, id: p.id, own: p.ownerUid, n: Math.max(1, p.count || 1), at: null });
    }
    const bonds = {}, counts = {};
    for (const [b, v] of Object.entries(ps.bonds || {})) if (v && (v.count || v.layers)) bonds[b] = [v.count, v.tier, v.layers || 0];
    const wave = this.boss ? m.bossGroupOf(ps)?.wave : m.wave;
    for (const sp of wave?.spawns || []) { const ek = sp.key ?? sp.enemyKey; if (ek) counts[ek] = (counts[ek] || 0) + (sp.count || 1); }
    this._ark = { byUid: new Map(this.pieces.map((p, i) => [p.uid, i])), stacks: new Map(summons.map((x) => [x.uid, x])) };
    return { round: m.round, boss: this.boss, hidden: this.hidden, stage: m.stageId, bossId: this.hidden ? m.hiddenBossId : m.bossId, lp: ps.lp, actLayers: ps.activatedLayers(), lvl: ps.shop.level, cap: ps.deployCap, band: ps.bandId, P: null,
      pieces, bonds, layers: { ...ps.layers }, deployMap: [...ps.deployMap().entries()], summons,
      wave: { id: wave?.templateId ?? null, enemies: counts, routes: (wave?.routes || []).map((r) => (r ? { m: r.motion, s: r.start, e: r.end, c: r.checkpoints } : null)) } };
  },
  /** 站位模型的回答 → 我们的格式；不合规矩的返回 null。 */
  fromArk(rows) {
    const units = [], tokens = [];
    for (const [uid, k, dir] of rows) {
      const [row, col] = String(k).split(',').map(Number), i = this._ark.byUid.get(uid), st = this._ark.stacks.get(uid);
      if (i != null) units.push({ i, row, col, dir });
      else if (st) tokens.push({ id: st.id, i: this._ark.byUid.get(st.own), row, col, dir });
      else return null;
    }
    const plan = this.fixTokens({ units, tokens });
    return this.why(plan) ? null : plan;
  },
});

/** 引擎自带 AI 的做法：选人、戴装备，留在棋盘上（不买卖、不刷新）。返回戴装备的结果。 */
export function dress(f, ids = null) {
  const { m, me } = f;
  for (const k of ['sell', 'refresh', 'destroy', 'buy', 'levelUp']) me[k] = () => ({ ok: false, error: '只估算' });
  me.resolveTemp = () => {}; me.shop.slots = []; me.shop.freeRefreshes = 0; me.funds = 0;
  if (ids?.length) f.layoutFor(ids); else B.arrange(m, me);
  B.equipItems(m, me);
}
/** 首领回合的伤害装备要等有了彩排伤害再戴（引擎 §37.67）：by = {棋子序号: 对首领伤害}。 */
export function dressBoss(f, by) {
  const { m, me } = f;
  me._botFaHunt = null; // 引擎一回合只肯分一次，这里每套摆法都要各分一次
  if (by) me._botFaLead = { round: m.round, lead: new Map(Object.entries(by).map(([i, d]) => [f.pieces[i].uid, d])) };
  B.resolveTemp(m, me);
}

export const engine = { B, W, FA, BD, deriveSeed, createRng, GEO, PHASE, TW, planKey };

// ---------------------------------------------------------------- alpha-ark 站位模型（站位服务.py，单独一个 Python 小程序）
const PY = [process.env.BAIWEI_PYTHON, path.resolve(HERE, '..', 'python', 'python.exe'), path.resolve(HERE, '..', '.venv', 'Scripts', 'python.exe')].filter(Boolean);
export class Ark {
  constructor() {
    this.wait = new Map(); this.n = 0; this.ok = null; this.why = null;
    this.ready = new Promise((res) => { this._res = res; });
    const py = PY.find((p) => existsSync(p));
    if (!py) { this.fail('没找到带 torch 的 Python'); return; }
    try {
      this.ps = spawn(py, [path.join(HERE, '站位服务.py')], { stdio: ['pipe', 'pipe', 'ignore'], windowsHide: true, env: { ...process.env, CUDA_VISIBLE_DEVICES: '-1', OMP_NUM_THREADS: '1', MKL_NUM_THREADS: '1', PYTHONUTF8: '1', PYTHONDONTWRITEBYTECODE: '1', SP_REPO: ENGINE } });
    } catch (e) { this.fail(String(e?.message || e)); return; }
    this.ps.on('error', (e) => this.fail(String(e?.message || e)));
    this.ps.on('exit', (c) => this.fail(`站位模型退出了（${c}）`));
    this.ps.stdin.on('error', () => {});
    createInterface({ input: this.ps.stdout }).on('line', (l) => {
      let o; try { o = JSON.parse(l); } catch { return; }
      if ('ready' in o) { if (o.ready) { this.ok = true; this._res(true); } else this.fail(o.error); return; }
      const w = this.wait.get(o.id); if (w) { this.wait.delete(o.id); clearTimeout(w.timer); w.res(o); }
    });
  }
  fail(why) { if (this.ok === false) return; this.ok = false; this.why = why; this._res(false); for (const w of this.wait.values()) { clearTimeout(w.timer); w.res({ plans: [], error: why }); } this.wait.clear(); }
  /** 问一次：返回 { plans, src, logp }；用不了或超时就是空的。 */
  async ask(state, { K = 0, temp = 1, seed = 1, greedy = true, pins = [], timeout = 4000 } = {}) {
    if (this.ok === false || !(await Promise.race([this.ready, new Promise((r) => setTimeout(() => r(null), timeout))]))) return { plans: [], error: this.why || '站位模型还没准备好' };
    const id = ++this.n;
    return new Promise((res) => {
      const timer = setTimeout(() => { this.wait.delete(id); res({ plans: [], error: '站位模型超时' }); }, timeout);
      this.wait.set(id, { res, timer });
      this.ps.stdin.write(`${JSON.stringify({ id, state, K, temp, seed, greedy, pins })}\n`);
    });
  }
  close() { try { this.ps?.stdin.end(); } catch { /* 已经没了 */ } }
}

// ---------------------------------------------------------------- 看得懂的话 ↔ 引擎的编号
const plain = (s) => String(s ?? '').replace(/[\s“”"'‘’·・.．,，。:：()（）【】「」<>《》★☆—-]/g, '').toLowerCase();
const CHESS = new Map(), ITEM = new Map(), BOND = new Map(), BAND = new Map(), BOSS = [];
for (const [id, c] of Object.entries(data.chess)) if (!c.isDiy && !c.isHidden) { const k = plain(c.name), e = CHESS.get(k) || {}; e[c.isGolden ? 'b' : 'a'] ??= id; CHESS.set(k, e); }
for (const [id, c] of Object.entries(data.chess)) if (!c.isDiy && c.isHidden) { const k = plain(c.name), e = CHESS.get(k) || {}; e[c.isGolden ? 'b' : 'a'] ??= id; CHESS.set(k, e); }      // 商店里没有、只有策略会送的（“暴躁铁皮”）：不认识他就等于场上少一个人
for (const [id, c] of Object.entries(data.items)) { const k = plain(c.name), e = ITEM.get(k) || {}; e[c.isGolden ? 'b' : 'a'] ??= id; ITEM.set(k, e); }
const bondList = Array.isArray(data.bonds) ? data.bonds : Object.entries(data.bonds).map(([id, b]) => ({ bondId: id, ...b }));
const bondRec = new Map(bondList.map((b) => [b.bondId, b]));
for (const b of bondList) BOND.set(plain(b.name), b.bondId);
for (const [id, b] of Object.entries(data.bands)) BAND.set(plain(b.name), id);
for (const [id, b] of Object.entries(data.bosses)) BOSS.push({ id, k: plain(b.name).replace(/^假想敌/, ''), hidden: !!b.hidden });
const itemRec = (id) => data.items[id], itemName = (id) => itemRec(id)?.name || id, itemUp = (id) => !!itemRec(id)?.isGolden;
/** 戴上就用掉的（换人、送钱、升级之类）和法术：没法算进伤害，另外给建议。 */
const usedUp = (id) => { const r = itemRec(id); return !r || r.itemType === 'MAGIC' || String(r.kind || '').startsWith('consume_on_equip'); };
const MODES = { 单人: 'mode_single_20', 联机: 'mode_multi_abyss' };
const CORE = new Set(['yanShip', 'sargonShip', 'victoriaShip', 'kjeragShip', 'egirShip', 'siracusaShip', 'kazimierzShip', 'ursusShip', 'iberiaShip', 'lethaniaShip']);
const ARROW = { RIGHT: '→', LEFT: '←', UP: '↑', DOWN: '↓' }, FLIP = { RIGHT: 'LEFT', LEFT: 'RIGHT', UP: 'UP', DOWN: 'DOWN' }, WAY = { 右: 'RIGHT', 左: 'LEFT', 上: 'UP', 下: 'DOWN' };
/** 不知道盟约层数时按这个猜：回合 → [主盟约, 小盟约]（自带 AI 对局的中位数）。 */
const LAYERS = [[4, 3, 4], [6, 8, 8], [8, 18, 12], [10, 44, 20], [12, 92, 20], [13, 127, 27], [14, 148, 21], [15, 158, 23]];
const layerGuess = (r, core) => { let a = LAYERS[0]; for (const x of LAYERS) if (x[0] <= r) a = x; return r < 4 ? 1 : a[core ? 1 : 2]; };

/** 地图：认名字、m05、5 都行。不知道就用「能站的格子和别的图最像」的那张。 */
const STAGES = Object.keys(data.stages).filter((k) => /_m\d+$/.test(k));
const COOP = STAGES.filter((k) => !/_m01$/.test(k));
const LEGAL = new Map(STAGES.map((k) => [k, { normal: BD.buildDeployMap(data.stages[k], { field: 'normal' }), boss: BD.buildDeployMap(data.stages[k], { field: 'bossL' }) }]));
const COMMON = Object.fromEntries(['normal', 'boss'].map((w) => { let best = COOP[0], bv = -1; for (const s of COOP) { const a = LEGAL.get(s)[w]; let v = 0; for (const t of COOP) if (t !== s) { const b = LEGAL.get(t)[w]; let n = 0; for (const [k, c] of a) if (b.get(k) === c) n++; v += n / a.size; } if (v > bv) { bv = v; best = s; } } return [w, best]; }));
function stageOf(v) {
  if (v == null || v === '') return null;
  if (data.stages[v]) return v;
  const n = String(v).match(/m(\d{1,2})\b/i) || String(v).match(/(\d{1,2})/);
  return n ? STAGES.find((k) => k.endsWith(`_m${n[1].padStart(2, '0')}`)) || null : null;
}
function bossOf(v, hidden) {
  if (v == null || v === '') return null;
  if (data.bosses[v]) return !!data.bosses[v].hidden === hidden ? v : bossOf(data.bosses[v].name, hidden);
  const k = plain(v).replace(/^假想敌/, ''); if (!k) return null;
  const list = BOSS.filter((b) => b.hidden === hidden);
  return (list.find((b) => b.k === k) || list.find((b) => b.k.includes(k) || k.includes(b.k)))?.id || null;
}

/** 自选干员（甄选干员）的名单：借 alpha-ark 的现成做法（只读）。没有这个文件也不影响别的。 */
let DIY = null;
export async function loadDiy() {
  if (DIY) return;
  const f = path.resolve(HERE, '..', 'alpha-ark', 'training', 'econ', 'full', 'diy.mjs'), cfg = path.resolve(HERE, '..', 'alpha-ark', 'data', 'pool', 'diy_pool.json');
  try { const { makeDiy, loadPoolConfig } = await import(pathToFileURL(f).href); DIY = [await makeDiy({ REPO: ENGINE.replaceAll('\\', '/'), data, pool: loadPoolConfig(cfg) }), await makeDiy({ REPO: ENGINE.replaceAll('\\', '/'), data, pool: null })]; } catch { DIY = []; }
}
/** 名字 → 自选位的编号（先按给的阶，没给就 5 阶再 6 阶）；技能按三技能算。 */
function diyPick(name, tier, taken) {
  const k = plain(name);
  for (const t of tier ? [tier] : [5, 6]) for (const d of DIY || []) {
    const x = d.tiers?.[t], c = x?.cands.filter((z) => plain(z.name) === k).sort((a, b) => (b.pick.skillIndex ?? 0) - (a.pick.skillIndex ?? 0))[0], s = x?.slots.find((z) => !(z in taken));
    if (c && s) return [s, c.pick];
  }
  return null;
}

/**
 * 把一条问题翻成局面。认两种写法：军师脑.mjs 的 dump()，和「难度 / 手里装备 / 盟约层数 / 上场上限」那种。
 * 返回 { st, notes:[按什么假设算的], miss:[没认出来的], held, once:[戴上就用掉的装备] }。缺什么都不报错。
 */
export function understand(q) {
  const notes = [], miss = [];
  let mode = q.难度 ?? q.模式 ?? 'mode_multi_abyss'; mode = MODES[mode] || mode;
  if (!data.config.modes[mode]) { const hit = Object.entries(data.config.modes).find(([, x]) => plain(x.name) === plain(mode)); if (hit) mode = hit[0]; else { notes.push(`没认出难度「${mode}」，按联机终极模拟算`); mode = 'mode_multi_abyss'; } }
  const solo = !/multi/.test(mode);
  let round = Math.round(Number(q.回合));
  if (!(round >= 1 && round <= 15)) { round = 14; notes.push('没读到回合，按第 14 回合（首领战）算'); }
  const hidden = round === 15, boss = round >= 14;
  let stage = stageOf(q.地图), known = !!stage;
  if (!stage) { stage = COMMON[boss ? 'boss' : 'normal']; if (q.地图) miss.push(`地图 ${q.地图}`); notes.push(`不知道是哪张地图，格子按「${data.stages[stage].name}」排的；谁上场、装备给谁照样能用，站不了的格子就近挪一格`); }
  let bossId = bossOf(q.首领, false), hiddenBoss = bossOf(q.隐藏首领, true) || (hidden ? bossOf(q.首领, true) : null);
  if (boss && !(hidden ? hiddenBoss : bossId)) { const n = hidden ? q.隐藏首领 ?? q.首领 : q.首领; if (n) miss.push(`首领 ${n}`); notes.push('不知道首领是谁，按「假想敌：管」算的'); }
  bossId ||= 'boss_3'; hiddenBoss ||= 'boss_10';
  let band = q.策略 ? BAND.get(plain(q.策略)) || (data.bands[q.策略] ? q.策略 : null) : null;
  if (!band) { band = 'band_bonus'; notes.push(q.策略 ? `没认出策略「${q.策略}」，它的加成没算` : '不知道开局策略，它的加成没算'); }
  const itemId = (x) => { const n = typeof x === 'string' ? x : x?.名, up = typeof x === 'object' ? !!(x?.进阶 ?? x?.精锐) : /进阶|★/.test(x); if (data.items[n]) return n; const e = ITEM.get(plain(String(n ?? '').replace(/进阶/g, ''))); if (!e) { if (n) miss.push(`装备 ${n}`); return null; } return (up ? e.b || e.a : e.a || e.b); };
  // 自选位
  const picks = {}, slotOf = new Map();
  const bring = (name, tier) => { const k = plain(name); if (slotOf.has(k)) return slotOf.get(k); const p = diyPick(name, tier, picks); if (!p) return null; picks[p[0]] = p[1]; slotOf.set(k, p[0]); return p[0]; };
  for (const w of q.自选 || []) if (w?.名 && !bring(w.名, w.阶)) miss.push(`自选 ${w.名}`);
  const chess = [];
  const addAll = (list, on) => { for (const x of list || []) {
    const o = typeof x === 'string' ? { 名: x } : x; if (!o?.名) continue;
    const up = !!(o.精锐 ?? /★/.test(o.名)), k = plain(o.名); let id = data.chess[o.名] ? o.名 : null;
    if (!id && slotOf.has(k)) id = data.chess[slotOf.get(k)]?.[up ? 'goldenId' : 'baseId'] || slotOf.get(k);
    if (!id) { const e = CHESS.get(k); if (e) id = (up ? e.b : e.a) || e.a || e.b; }
    if (!id) { const s = bring(o.名, null); if (s) id = data.chess[s]?.[up ? 'goldenId' : 'baseId'] || s; }
    if (!id) { miss.push(`干员 ${o.名}`); continue; }
    const n = Math.max(1, Math.min(9, Number(o.数量) || 1)), dir = WAY[o.朝 ?? o.朝向] || o.朝 || o.朝向, sit = o.场上 ?? on ?? (o.行 != null && o.列 != null);
    for (let i = 0; i < n; i++) chess.push({ id, items: i ? [] : (o.装备 || []).map(itemId).filter(Boolean).slice(0, 4), on: !!sit, row: o.行 ?? null, col: o.列 ?? null, dir: DIRS.includes(dir) ? dir : 'RIGHT', faced: DIRS.includes(dir) });
  } };
  addAll(q.干员); addAll(q.场上, true); addAll(q.备战, false);
  const all = (q.装备栏 || q.手里装备 || []).map(itemId).filter(Boolean), held = all.filter((id) => !usedUp(id)), once = all.filter(usedUp);
  const layers = {};
  for (const [n, v] of Object.entries(q.盟约层数 || q.盟约 || {})) { const id = BOND.get(plain(n)) || (bondRec.has(n) ? n : null), k = typeof v === 'object' && v ? v.层数 : v; if (!id) miss.push(`盟约 ${n}`); else if (k != null && Number.isFinite(Number(k))) layers[id] = Number(k); }
  const count = new Map(), seen = new Set();
  for (const c of chess) { const b = c.id.replace(/_[ab]$/, ''); if (seen.has(b)) continue; seen.add(b); for (const x of data.chess[c.id]?.bonds || []) count.set(x, (count.get(x) || 0) + 1); }
  const guess = [];
  for (const [b, n] of count) { const r = bondRec.get(b); if (!r || layers[b] != null) continue; if (n >= (CORE.has(b) ? 3 : 2)) { layers[b] = layerGuess(round, CORE.has(b)); guess.push(`${r.name} ${layers[b]}`); } }
  if (guess.length) notes.push(`没读到层数的盟约按这一回合的常见值算：${guess.slice(0, 5).join('、')}${guess.length > 5 ? ' 等' : ''}`);
  const disabled = (q.停用盟约 || []).map((n) => BOND.get(plain(n)) || (bondRec.has(n) ? n : null)).filter(Boolean);
  const onField = chess.filter((c) => c.on).length, cap = Math.max(1, Number(q.场上人数上限 ?? q.上场上限) || Math.max(8, Math.min(12, onField)));
  const lp = Number(q.目标生命 ?? q.剩余生命) || 25;
  const alive = Math.max(1, Math.min(solo ? 1 : 4, Number(q.存活人数) || (solo ? 1 : 4)));
  const side = /右|^r$/i.test(String(q.侧 ?? '')) ? 'R' : 'L';
  const extra = { shopLevel: Number(q.商店等级) || 6 };
  const me = { band, lp, layers, cap, chess, held, extra, ...(Object.keys(picks).length ? { diy: picks } : {}) };
  let mate = null;
  if (boss && !solo && q.队友?.干员?.length) { const m = understand({ ...q, 干员: q.队友.干员, 场上: null, 备战: null, 装备栏: [], 手里装备: [], 盟约: q.队友.盟约 || {}, 盟约层数: null, 策略: q.队友.策略, 队友: null, 自选: [] }).st.me; mate = { ...m, held: [], chess: m.chess.map((c) => ({ ...c, on: false })) }; }
  if (boss && !solo && !q.侧) notes.push('不知道你在左半场还是右半场，按左半场给的坐标；在右半场的话左右反过来');
  if (boss && !solo && !mate) notes.push('同场队友的阵容看不到，按几种常见队友平均估的');
  const wave = (w) => Object.values(data.factions.entries).find((e) => e.key === w.键 && e.type === w.类);
  const may = boss || q.敌人?.回合 !== round ? [] : (q.敌人.可能 || []).filter(wave).map((w) => ({ type: w.类, key: w.键, N: w.普通 || [], E: w.精锐 || [], fly: wave(w).fly ?? w.类 === 'FLY' })); // 认出来的这一波（拿不准时有两三种）
  const foes = [...new Set((q.特训敌人 || []).map((n) => FOES[plain(n)] || (Object.values(FOES).includes(n) ? n : null)).filter(Boolean))].slice(0, 3);
  return { st: { mode, round, stage, boss: bossId, hiddenBoss, disabled, side, alive, seed: 7, me, mate, ...(foes.length ? { factions: foes } : {}), ...(may.length ? { picks: may } : {}), ...(mate ? { mateArrange: true } : {}) }, notes, miss, held, once, known, stay: !!q.不换人 };
}

// ---------------------------------------------------------------- 假想队友（自带 AI 联机终极对局里截下来的五套阵容；摆法到时按地图现排）
const MATES = [
  {"round":14,"band":"band_amedic","layers":{"steadShip":4,"indomShip":67,"preciShip":90,"skillfulShip":107,"arcaneShip":3,"swiftShip":12,"sargonShip":180},"chess":[["chess_char_5_23_a",[]],["chess_char_1_02_b",[]],["chess_char_4_18_a",[]],["chess_char_4_08_b",[]],["chess_char_2_04_b",[]],["chess_char_5_06_a",[]],["chess_char_5_16_a",[]]]},
  {"round":14,"band":"band_sarkazb","layers":{"preciShip":8,"siracusaShip":33,"skillfulShip":38,"swiftShip":50,"arcaneShip":50,"kazimierzShip":8,"kjeragShip":8,"lethaniaShip":233,"visiShip":5},"chess":[["chess_char_4_02_b",["chess_item_3_04_e_b"]],["chess_char_5_18_a",[]],["chess_char_2_07_a",["chess_item_4_09_e_b"]],["chess_char_2_01_b",[]],["chess_char_5_01_b",[]],["chess_char_3_13_b",[]],["chess_char_6_14_a",[]],["chess_char_1_19_a",[]]]},
  {"round":14,"band":"band_amedic","layers":{"kjeragShip":120,"siracusaShip":18,"steadShip":41,"indomShip":23,"skillfulShip":43,"arcaneShip":22,"victoriaShip":4,"visiShip":5,"swiftShip":16},"chess":[["chess_char_5_07_b",[]],["chess_char_6_15_a",[]],["chess_char_5_08_a",[]],["chess_char_3_09_b",["chess_item_4_10_e_b"]],["chess_char_3_08_a",[]],["chess_char_1_06_b",[]],["chess_char_4_09_a",[]],["chess_char_1_09_b",[]]]},
  {"round":14,"band":"band_sarkazb","layers":{"steadShip":12,"indomShip":72,"victoriaShip":143,"kjeragShip":16,"arcaneShip":31,"ursusShip":16,"skillfulShip":60,"visiShip":7,"deputShip":20},"chess":[["chess_char_3_15_b",["chess_item_6_03_e_a","chess_item_3_08_e_b"]],["chess_char_3_21_b",["chess_item_2_03_e_a","chess_item_5_07_e_a"]],["chess_char_6_02_a",[]],["chess_char_4_15_b",[]],["chess_char_6_08_a",[]],["chess_char_2_09_a",["chess_item_1_01_e_a","chess_item_3_09_e_b"]],["chess_char_6_20_a",[]],["chess_char_6_07_a",[]]]},
  {"round":14,"band":"band_amedic","layers":{"steadShip":37,"indomShip":20,"egirShip":139},"chess":[["chess_char_3_11_b",[]],["chess_char_3_10_a",[]],["chess_char_5_09_a",[]],["chess_char_6_13_a",[]],["chess_char_4_10_b",["chess_item_6_01_e_a","chess_item_3_06_e_a"]],["chess_char_4_11_b",[]],["chess_char_1_10_b",[]],["chess_char_6_12_a",[]]]},
  {"round":15,"band":"band_amedic","layers":{"steadShip":4,"indomShip":79,"preciShip":90,"skillfulShip":119,"arcaneShip":3,"swiftShip":12,"sargonShip":180},"chess":[["chess_char_5_06_a",[]],["chess_char_5_16_a",[]],["chess_char_2_04_b",[]],["chess_char_1_02_b",[]],["chess_char_4_08_b",[]],["chess_char_5_23_a",[]],["chess_char_4_24_a",[]],["chess_char_4_18_a",[]]]},
  {"round":15,"band":"band_sarkazb","layers":{"preciShip":8,"siracusaShip":33,"skillfulShip":38,"swiftShip":50,"arcaneShip":56,"kazimierzShip":16,"kjeragShip":16,"lethaniaShip":259,"visiShip":5},"chess":[["chess_char_4_02_b",["chess_item_3_04_e_b","chess_item_4_09_e_b"]],["chess_char_5_18_a",[]],["chess_char_5_01_b",[]],["chess_char_5_11_a",[]],["chess_char_2_07_b",[]],["chess_char_2_01_b",[]],["chess_char_3_13_b",[]],["chess_char_1_19_a",[]]]},
  {"round":15,"band":"band_amedic","layers":{"kjeragShip":120,"siracusaShip":18,"steadShip":41,"indomShip":23,"skillfulShip":45,"arcaneShip":24,"victoriaShip":4,"visiShip":5,"swiftShip":16},"chess":[["chess_char_5_07_b",[]],["chess_char_5_08_a",[]],["chess_char_4_09_a",[]],["chess_char_6_15_a",[]],["chess_char_3_09_b",["chess_item_4_10_e_b","chess_item_4_10_e_a"]],["chess_char_1_06_b",[]],["chess_char_1_09_b",[]],["chess_char_3_08_a",[]]]},
  {"round":15,"band":"band_sarkazb","layers":{"steadShip":12,"indomShip":72,"yanShip":8,"victoriaShip":148,"kjeragShip":16,"arcaneShip":36,"ursusShip":16,"skillfulShip":77,"visiShip":9,"deputShip":31},"chess":[["chess_char_3_15_b",["chess_item_6_03_e_a","chess_item_3_08_e_b"]],["chess_char_6_08_a",[]],["chess_char_6_07_a",[]],["chess_char_6_02_a",[]],["chess_char_6_20_a",[]],["chess_char_4_15_b",["chess_item_5_07_e_b","chess_item_4_10_e_a"]],["chess_char_3_21_b",["chess_item_2_03_e_a"]],["chess_char_2_09_a",["chess_item_1_01_e_a","chess_item_3_09_e_b"]]]},
  {"round":15,"band":"band_amedic","layers":{"steadShip":37,"indomShip":20,"egirShip":149},"chess":[["chess_char_5_09_a",[]],["chess_char_6_12_a",[]],["chess_char_4_10_b",["chess_item_6_01_e_a","chess_item_3_06_e_a"]],["chess_char_4_11_b",[]],["chess_char_3_10_a",[]],["chess_char_3_11_b",[]],["chess_char_6_13_a",[]],["chess_char_1_10_b",[]]]},
];

/** 开局页写着的特训敌人 → 引擎里的类别。单人两种各占 4 回合，联机三种各占 3 回合，其余回合是「特异」。 */
const FOES = { 飞行: 'FLY', 频次: 'TIMES', 元素: 'ELEMENT', 持续: 'DOT', 隐匿: 'INVISIBLE', 折射: 'REFLECTION', 致命: 'CRITIC', 复苏: 'REBORN' };
/** 第 k 个考场：换一个队友、换一批随从敌人。知道这局有哪几种特训敌人时，平时回合轮流用「特异 + 这几种」彩排。 */
export function cellState(st, k) {
  const boss = st.round >= 14, solo = !/multi/.test(st.mode) || st.alive < 2;
  const s = { ...st, seed: 1000 + k * 37, waveSeed: 7 + k };
  if (!boss && st.picks?.length && !st.pick) { const w = st.picks[k % st.picks.length], j = Math.floor(k / st.picks.length), one = (l, i) => (l.length ? l[i % l.length] : null); s.pick = { round: st.round, type: w.type, key: w.key, normal: one(w.N, j), elite: one(w.E, j), fly: !!w.fly, firstHalf: st.round <= 7 }; }
  else if (!boss && st.factions?.length && !st.pick && !st.pickType) { const l = ['SPECIAL', ...st.factions, 'SPECIAL']; s.pickType = l[k % l.length]; }
  if (boss && !solo && !st.mate) { const list = MATES.filter((x) => x.round === st.round), m = list[k % list.length]; s.mate = { band: m.band, lp: 25, layers: m.layers, cap: 9, held: [], extra: { shopLevel: 6 }, chess: m.chess.map(([id, items]) => ({ id, items, on: false })) }; s.mateArrange = true; }
  return s;
}

// ---------------------------------------------------------------- 打手：几条线程各自真打
/** 首领战打到 1/4、1/2 时看一眼：不到「目前第二名同一时刻」的 0.45 / 0.6 倍就不用打完了（调参局面上没误停过最好的那套）。 */
const MARKS = [0.25, 0.5], KEEP = [0.45, 0.6];
/** 联防里平均会放进来几个怪（64 桌联机终极模拟，12-27）。 */
/** V5「有余量就替队友兜一下」：兜得住几成最多加这么多分（漏一个怪 = 3 分，多叠一层 = 0.5 分）；自己的分差出 GAP 以上的不考虑。0 = 关掉。 */
const COVER = Number(process.env.BAIWEI_COVER ?? 1.5), GAP = 0.8;
const STRAY = { 4: 4, 5: 6, 6: 5, 7: 10, 8: 10, 9: 11, 10: 8, 11: 14, 12: 25, 13: 18 };
const LEAK = Number(process.env.BAIWEI_LEAK) || 3; // 漏一个怪扣几分（多叠一层 = 0.5 分）
const DEAD = Number(process.env.BAIWEI_DEAD ?? 0.6), HARD = Number(process.env.BAIWEI_HARD ?? 1.15), SLOW = Number(process.env.BAIWEI_SEC ?? 0.03); // 平时回合：倒一个人扣几分；彩排时敌人的血和攻击放大几倍；每多打一秒扣几分（朝对方向、射程够得着的清得快）
/** 联机首领战的有效伤害：60、120、240 秒（战斗里的秒，真实时间大约除以 1.4）各打了多少，前面的算得重。单人只看总共能不能打死。 */
const RUSH = process.env.BAIWEI_RUSH === '0' ? null : [0.5, 0.35, 0.15];
const rush = (f, mark, dmg) => (RUSH && /multi/.test(f.st.mode) && mark.length === 2 ? RUSH[0] * mark[0] + RUSH[1] * mark[1] + RUSH[2] * dmg : undefined);
const scoreOf = (boss, r) => (boss ? (((r.eff ?? r.dmg) / r.pool) * 100 + (r.dmg / r.pool > 0.995 ? 30 * Math.max(0, 1 - (r.sec || 240) / 240) : 0)) * (1 - Math.min(150, r.leaks) / 150) : -LEAK * r.leaks + 0.5 * (r.gain || 0) + 0.02 * (r.kills || 0) - DEAD * (r.dead || 0) - SLOW * (r.sec || 0));
/** 快速引擎：一个常驻的小程序，一行 JSON 进、一行 JSON 出。 */
const FAST = [process.env.BAIWEI_FAST, path.resolve(HERE, '..', 'engine', 'field.exe'), path.resolve(HERE, '..', 'alpha-ark', 'engine', 'target-test', 'release', 'field.exe')].filter(Boolean).find((p) => existsSync(p));
const SIMDATA = path.resolve(HERE, '..', 'alpha-ark', 'data', 'simdata_v3_1_1_diy_p1.json');
class Fast {
  static has() { return process.env.BAIWEI_FAST !== '0' && !!FAST && existsSync(SIMDATA); }
  constructor(threads) {
    this.n = 0; this.wait = new Map(); this.buf = ''; this.p = spawn(FAST, [SIMDATA, String(threads)], { stdio: ['pipe', 'pipe', 'ignore'], windowsHide: true });
    this.p.stdout.setEncoding('utf8');
    this.p.stdout.on('data', (d) => { this.buf += d; let i; while ((i = this.buf.indexOf('\n')) >= 0) { const l = this.buf.slice(0, i), k = /^\{"id":(\d+)/.exec(l); this.buf = this.buf.slice(i + 1); const f = k && this.wait.get(+k[1]); if (f) { this.wait.delete(+k[1]); f(l); } } });
    const gone = () => { this.dead = true; const l = [...this.wait.values()]; this.wait.clear(); for (const f of l) f('{"panic":"快速引擎没了"}'); };
    this.p.on('error', gone); this.p.on('exit', gone); this.p.stdin.on('error', gone);
  }
  /** q 是一段写好的 JSON（还没有编号），f 收到的是回来的那一行。 */
  raw(q, f) { if (this.dead) return f('{"panic":"快速引擎没了"}'); const id = ++this.n; this.wait.set(id, f); this.p.stdin.write(`{"id":${id},${q.slice(1)}\n`); }
}
/** 主线程只开一个，几条工作线程都通过主线程找它打。 */
let ONE = null, fell = 0;
const theFast = (n) => { if (!Fast.has()) return null; if (!ONE || (ONE.dead && ++fell < 4)) ONE = new Fast(Math.max(2, n)); return ONE.dead ? null : ONE; };
/** 工作线程这头：把话递给主线程，等它把结果递回来。 */
const relay = { n: 0, wait: new Map(), ask(q) { const id = ++this.n; return new Promise((res) => { this.wait.set(id, res); parentPort.postMessage({ ask: id, q: JSON.stringify(q) }); }); }, got({ ans, r }) { const f = this.wait.get(ans); this.wait.delete(ans); f?.(JSON.parse(r)); } };
class Bench {
  constructor() { this.f = new Map(); this.fast = !isMainThread && workerData?.fast ? relay : null; this.miss = 0; }
  field(m) {
    const k = `${m.sid}|${m.cell}|${m.ver}`;
    if (!this.f.has(k)) {
      for (const x of [...this.f.keys()]) if (!x.startsWith(`${m.sid}|`)) this.f.delete(x);
      const f = new Field(m.st);
      if (m.items) f.setItems(m.items);
      this.f.set(k, f);
    }
    return this.f.get(k);
  }
  /** 打一场：先问快速引擎，它不会就自己打。 */
  async fight(m) {
    if (m.cover && !this.fast) return { cover: null, ms: 0 };
    if (this.fast && this.miss < 5) { const r = await this.quick(m); if (r) return r; if (++this.miss === 5) console.error('快速引擎连着五场不会打，这一回合改用原来的'); }
    return this.slow(m);
  }
  async quick(m) {
    const t0 = performance.now(), f = this.field(m), o = f.optsOf(m.plan, m.seed, m.hard ?? (f.boss ? 1 : HARD)), cap = (m.half ? Math.floor(f.cap / 2) : f.cap) / 30, me = f.me.playerId;
    const r = await this.fast.ask({ spec: { ...o, sharedBoss: undefined }, seed: o.seed, hp: f.boss ? f.poolHp : null, cap, every: f.boss && !m.half ? cap / 4 : 0 });
    if (r.panic) { if (!this.told) { this.told = true; console.error('快速引擎：' + String(r.panic).slice(0, 200)); } return null; }
    this.miss = 0;
    if (m.cover) { // 兜底加试：自己这场守得完美，才轮得到去替队友守；放进来的怪按平时的两倍，分得出高下
      const pp = r.per?.[me] || {}; if ((pp.leaked || []).some((l) => l && l.counted !== false)) return { cover: 0, fast: true, ms: performance.now() - t0 };
      const sent = f.strays(m.seed, (STRAY[f.m.round] || 0) * 2); if (!sent.length) return { cover: null, fast: true, ms: 0 };
      const v = f.uniteOpts(m.plan, m.seed, pp, sent), z = await this.fast.ask({ spec: v, seed: v.seed, hp: null, cap: v.timeLimit, every: 0 });
      return { cover: z.panic ? null : 1 - Math.min(sent.length, (z.per?.[me]?.leaked || []).length) / sent.length, fast: true, ms: performance.now() - t0 };
    }
    const pp = r.per?.[me] || {}, by = {}, mine = (o) => Object.entries(o || {}).filter(([k]) => k.startsWith(me + '|')), sum = (o) => mine(o).reduce((a, [, v]) => a + v, 0);
    if (f.boss) for (const [k, v] of mine(r.by)) { const i = f.pieces.findIndex((p) => String(p.uid) === k.slice(me.length + 1)); if (i >= 0) by[i] = v; }
    const dmg = Math.max(0, Number(pp.bossDamage) || 0), z = { dmg: m.half ? dmg * 2 : dmg, leaks: (pp.leaked || []).filter((l) => l && l.counted !== false).length, kills: pp.killed || 0, gain: Object.values(pp.layerGains || {}).reduce((a, x) => a + (Number(x) || 0), 0), sec: r.sec, by,
      dead: (pp.unitsEnd || []).filter((u) => !u.alive).length, err: r.err || 0, mark: f.boss && !m.half ? MARKS.map((q) => sum(r.marks?.[Math.round(q * 4) - 1] ?? r.by)) : [], pool: f.poolHp, fast: true, ms: performance.now() - t0 };
    return m.half ? { ...z, half: true } : { ...z, eff: rush(f, z.mark, z.dmg) };
  }
  /** 原来的引擎打一场。首领回合在 MARKS 那几个时刻记一下伤害；cut[i] = 到第 i 个时刻至少要有多少，差太远就提前收。 */
  slow(m) {
    const t0 = performance.now(), f = this.field(m), h = f.begin(m.plan, m.seed, m.hard ?? (f.boss ? 1 : HARD)), mark = [];
    if (m.half) { f.run(h, Math.floor(f.cap / 2)); const x = f.look(h); return { ...f.look(h, true), leaks: x.leaks, dmg: x.dmg * 2, mark, half: true, pool: f.poolHp, ms: performance.now() - t0 }; } // 只打半场：看谁打首领疼，好分装备
    if (f.boss) for (const [i, q] of MARKS.entries()) {
      f.run(h, Math.floor(f.cap * q)); const x = f.look(h); mark.push(x.dmg);
      if (m.cut && x.dmg < m.cut[i]) { const d = x.dmg * (f.cap / Math.max(1, h.n)) * 0.7; return { ...x, mark, dmg: d, eff: rush(f, [0, 0], 0) === undefined ? undefined : d * 0.5, early: true, pool: f.poolHp, ms: performance.now() - t0 }; }
    }
    f.run(h, f.cap); const z = f.look(h, true);
    return { ...z, mark, eff: rush(f, mark, z.dmg), pool: f.poolHp, ms: performance.now() - t0 };
  }
}
if (!isMainThread && workerData?.role === '打手') {
  const bench = new Bench();
  parentPort.on('message', async (m) => { if (m.ans) return relay.got(m); let r; try { r = await bench.fight(m); } catch (e) { r = { error: String(e?.stack || e).slice(0, 400) }; } parentPort.postMessage({ n: m.n, r }); });
  parentPort.postMessage({ n: 0, r: '到位' });
}

/** 一队打手：交一场就发给空着的线程。 */
export class Pool {
  constructor(n) { this.size = n; this.w = []; this.n = 0; this.wait = new Map(); this.free = []; this.idle = []; this.deaths = 0; for (let i = 0; i < n; i++) this.spawn(); }
  spawn() {
    const w = new Worker(fileURLToPath(import.meta.url), { workerData: { role: '打手', argv: ['--version', VERSION], fast: Fast.has() } });
    w.busy = null; this.w.push(w);
    w.on('message', ({ n, r, ask, q }) => { if (ask) { const back = (l) => { try { w.postMessage({ ans: ask, r: l }); } catch { /* 线程没了 */ } }, e = theFast(this.size); return e ? e.raw(q, back) : back('{"panic":"没有快速引擎"}'); } if (n) { const f = this.wait.get(n); this.wait.delete(n); w.busy = null; f?.(r); } this.free.push(w); const l = this.idle; this.idle = []; for (const go of l) go(); });
    const gone = (e) => { const i = this.w.indexOf(w); if (i < 0) return; this.w.splice(i, 1); this.free = this.free.filter((x) => x !== w); if (w.busy) { const f = this.wait.get(w.busy); this.wait.delete(w.busy); f?.({ error: String(e) }); } if (!this.closed && ++this.deaths < 6) this.spawn(); };
    w.on('error', gone); w.on('exit', () => gone('线程没了'));
  }
  /** 等到有空的线程（空出来就把等着的全叫醒：有的早就不等了，只叫一个会叫错人）。 */
  async ready() { while (!this.free.length) await new Promise((r) => this.idle.push(r)); }
  /** 派一场（没有空线程就排队等）。 */
  async fight(m) { while (!this.free.length) await this.ready(); const w = this.free.shift(), n = ++this.n; w.busy = n; return new Promise((res) => { this.wait.set(n, res); w.postMessage({ ...m, n }); }); }
  close() { this.closed = true; for (const w of this.w) w.terminate(); }
}

// ---------------------------------------------------------------- 靠站位拿的盟约层数（休整期结束时，站在某人前面 / 后面给层数的那几种特质）
const GAR = new Map((Array.isArray(data.garrisons) ? data.garrisons : Object.entries(data.garrisons || {}).map(([id, g]) => ({ garrisonId: id, ...g }))).map((g) => [g.garrisonId ?? g.id, g]));
const STEP = { RIGHT: [0, 1], LEFT: [0, -1], UP: [1, 0], DOWN: [-1, 0] };
export function posLayers(f, plan) {
  const gd = f.me.gd, live = new Set(Object.entries(f.me.bonds || {}).filter(([, v]) => v && v.tier > 0).map(([b]) => b)), at = new Map();
  for (const u of plan.units) at.set(key(u.row, u.col), { u, c: gd.chess(f.pieces[u.i].id) });
  const bonds = (x) => (x.c?.bonds || []).filter((b) => live.has(b)).length, gars = (x) => (x.c?.garrisonIds || []).map((g) => GAR.get(g)).filter(Boolean);
  const front = (x, k = 1) => { const [r, c] = STEP[x.u.dir]; return at.get(key(x.u.row + r * k, x.u.col + c * k)); };
  const addBond = (g) => String(g.bbStr?.bond || '').split(',').filter((b) => live.has(b)).length * Number(g.bb?.count || 0);
  const spot = (x, g, n) => { const o = front(x, g.bbStr?.dir === 'behind' ? -1 : 1); return (bonds(x) + (o && o !== x ? bonds(o) : 0)) * n; };
  let t = 0;
  for (const x of at.values()) for (const g of gars(x)) {
    const k = g.effectKey;
    if (k === 'SERVER_ADD_BOND_POSITION') t += spot(x, g, Number(g.bb?.count || 0));
    else if (k === 'SERVER_ADD_BOND_POSITION_COUNT_SELL_PRICE') t += spot(x, g, Number(x.c?.sellPrice || 1) * Number(g.bb?.multi || 1));
    else if (k === 'SERVER_FRONT_SAME_EFFECT_PREP_FIN' || k === 'SERVER_FRONT_SAME_EFFECT_PREP_START') { const o = front(x), ev = k.endsWith('FIN') ? 'SERVER_PREP_FIN' : 'SERVER_PREP_START'; if (o) for (const h of gars(o)) if (h.eventType === ev) t += h.effectKey === 'SERVER_ADD_BOND' ? addBond(h) : h.effectKey === 'SERVER_ADD_BOND_POSITION' ? spot(x, h, Number(h.bb?.count || 0)) : 0; }
    else if (k === 'SERVER_TRIGGER_ANOTHER') { const o = front(x); if (o) for (const h of gars(o)) if (h.eventType === 'SERVER_GAIN' && h.effectKey === 'SERVER_ADD_BOND') t += addBond(h); }
  }
  return t;
}

// ---------------------------------------------------------------- 想：出一批摆法 → 打 → 好的多打几场 → 在最好的附近再改
const FORMS = process.env.BAIWEI_FORMS !== '0'; // 整套阵型和整队平移（关掉就是 12-25 晚上以前的办法，考试对比用）
const pickOne = (rnd, list) => list[Math.floor(rnd() * list.length)];
const rngOf = (seed) => { let a = seed >>> 0; return () => { a = (a + 0x6D2B79F5) >>> 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; };

/** 在一套摆法上随手改一处：换位置 / 挪空格 / 转向 / 换人上场 / 换装备。by = 每人对首领的伤害。改不成返回 null。 */
export function tweak(f, plan, by, rnd, freeItems) {
  const units = plan.units.map((u) => ({ ...u, ...(u.items ? { items: [...u.items] } : {}) })), tokens = (plan.tokens || []).map((t) => ({ ...t }));
  const occ = new Set(units.map((u) => key(u.row, u.col))), total = Object.values(by || {}).reduce((a, x) => a + x, 0) || 1;
  const weak = units.map((u) => [u, (by?.[u.i] || 0) / total]).sort((a, b) => a[1] - b[1]);
  const kind = rnd(), worn = (u) => u.items || f.pieces[u.i].items.map((x) => x.id);
  if (freeItems?.length && kind < 0.22) { // 手里的装备换个人戴
    const h = pickOne(rnd, freeItems), from = units.find((u) => worn(u).includes(h)), to = pickOne(rnd, weak.slice(-4))[0];
    if (!to || to === from || worn(to).length >= (f.me.gd.equipSlots?.(f.pieces[to.i].id) ?? 2) || worn(to).includes(h)) return null;
    if (from) { const a = [...worn(from)]; a.splice(a.indexOf(h), 1); from.items = a; }
    to.items = [...worn(to), h];
  } else if (kind < 0.38) { // 替补换上来
    const on = new Set(units.map((u) => u.i)), off = f.pieces.map((_, i) => i).filter((i) => !on.has(i));
    if (!off.length) return null;
    const model = B.fieldModel(f.m, f.me), dps = off.map((i) => [i, B.effDps(model, f.me.gd.chess(f.pieces[i].id))]).sort((a, b) => b[1] - a[1]).slice(0, 4);
    const [i] = pickOne(rnd, dps), out = units.length >= f.me.deployCap ? pickOne(rnd, weak.slice(0, 4))[0] : null;
    if (out) units.splice(units.indexOf(out), 1);
    const o2 = new Set(units.map((u) => key(u.row, u.col)));
    let spot = out && f.canStand(i, out.row, out.col) ? [out.row, out.col] : null;
    if (!spot || rnd() < 0.3) { const free = f.tilesOf(i).filter(([r, c]) => !o2.has(key(r, c))); if (!free.length) return null; spot = pickOne(rnd, free); }
    units.push({ i, row: spot[0], col: spot[1], dir: out?.dir || 'RIGHT' });
  } else if (kind < 0.6) { // 两个人对调
    const a = pickOne(rnd, units), b = pickOne(rnd, units);
    if (a === b || !f.canStand(a.i, b.row, b.col) || !f.canStand(b.i, a.row, a.col)) return null;
    [a.row, b.row, a.col, b.col, a.dir, b.dir] = [b.row, a.row, b.col, a.col, b.dir, a.dir];
  } else if (FORMS && kind < 0.66) { // 整队一起挪一两格（站不了的就近找空格）
    const dr = pickOne(rnd, [-1, 0, 0, 1, -2, 2]), dc = pickOne(rnd, [-2, -1, 1, 2, 0]), o2 = new Set(); if (!dr && !dc) return null;
    for (const u of units) { const t = [u.row + dr, u.col + dc], g = !o2.has(key(...t)) && f.canStand(u.i, ...t) ? t : f.tilesOf(u.i).filter(([r, c]) => !o2.has(key(r, c))).sort((x, y) => Math.abs(x[0] - t[0]) + Math.abs(x[1] - t[1]) - Math.abs(y[0] - t[0]) - Math.abs(y[1] - t[1]))[0]; if (!g) return null; [u.row, u.col] = g; o2.add(key(...g)); }
  } else if (FORMS && kind < 0.74) { // 贴到另一个人身边去
    const u = pickOne(rnd, units), v = pickOne(rnd, units); if (u === v) return null;
    const free = f.tilesOf(u.i).filter(([r, c]) => !occ.has(key(r, c)) && Math.abs(r - v.row) + Math.abs(c - v.col) <= 2); if (!free.length) return null;
    [u.row, u.col] = pickOne(rnd, free); u.dir = v.dir;
  } else if (kind < 0.85) { // 挪到空格
    const u = pickOne(rnd, units), free = f.tilesOf(u.i).filter(([r, c]) => !occ.has(key(r, c)));
    if (!free.length) return null;
    free.sort((x, y) => Math.abs(x[0] - u.row) + Math.abs(x[1] - u.col) - Math.abs(y[0] - u.row) - Math.abs(y[1] - u.col));
    [u.row, u.col] = pickOne(rnd, free.slice(0, 8));
    if (rnd() < 0.4) u.dir = pickOne(rnd, DIRS);
  } else { const u = pickOne(rnd, units), d = pickOne(rnd, DIRS); if (d === u.dir) return null; u.dir = d; }
  const p = f.fixTokens({ units, tokens });
  return f.why(p) ? null : p;
}

/** 淘汰赛：每一轮只让前几名多打一场，每轮换一个考场（队友、随从、种子都不同）。mean(c,k) 只比前 k 场，大家在同样的考场上比。 */
const QUOTA = [Infinity, 8, 5, 3, 2, 2, 1, 1];
const RUNG = [1, 2, 4, 8, 14, 22], LADDER = process.env.BAIWEI_LADDER !== '0'; // 平时回合一场只要二十毫秒：每级留三分之一往上打，最后在打满十几场的里面挑（首领回合一场半秒多，还用上面的老办法）
class Race {
  constructor(ladder = false) { this.c = []; this.seen = new Map(); this.base = null; this.k = {}; this.ladder = ladder && LADDER; }
  /** 先试谁：自带默认 → 模型最满意的 → 自带别的和模型抽样轮着来 → 换人的 → 小改。 */
  add(plan, src, pos = 0) {
    const id = planKey(plan); if (this.seen.has(id)) return this.seen.get(id);
    const n = this.k[src] = (this.k[src] || 0) + 1, rank = !this.base ? 0 : src === '自带默认' ? 0 : src === '照现在的摆' ? 0.1 * n : src === '自带别的摆法' ? n : src === '整套阵型' ? 0.6 + n * 0.4 : src === '站位模型' ? (n === 1 ? 0.5 : n - 0.5) : src === '站位模型（换人）' ? 2 * n + 0.7 : 1000 + this.c.length;
    const c = { plan, src, pos, rank, s: [], r: [], run: 0 };
    this.seen.set(id, c); this.c.push(c); this.base ||= c; return c;
  }
  mean(c, k = c.s.length) { let t = 0; for (let j = 0; j < k; j++) t += c.s[j]; return k ? t / k : -Infinity; }
  /** 逐级淘汰：第 j 级的前三分之一升到第 j+1 级。先照顾高的，再试新来的。 */
  climb() {
    for (let j = RUNG.length - 2; j >= 0; j--) {
      const k = RUNG[j], l = this.c.filter((c) => c.s.length >= k && !c.dead); if (l.length < 3) continue;
      const hit = l.sort((a, b) => this.mean(b, k) - this.mean(a, k)).slice(0, Math.floor(l.length / 3)).find((c) => c.s.length < RUNG[j + 1] && !c.run);
      if (hit) return hit;
    }
    if (this.base.s.length && this.base.s.length < 4 && !this.base.run && this.c.filter((c) => c.s.length).length >= 12) return this.base; // 自带摆法也多打几场，好报「比自带多多少」
    return null;
  }
  /** 打得最多的那一级（至少三套）里，从好到坏。 */
  top() {
    const l = this.c.filter((c) => c.s.length && !c.dead); let j = RUNG.length - 1;
    while (j > 0 && l.filter((c) => c.s.length >= RUNG[j]).length < 3) j--;
    const k = RUNG[j]; return { k, l: l.filter((c) => c.s.length >= k).sort((a, b) => this.mean(b, k) - this.mean(a, k)) };
  }
  /** 下一场打谁。先让够好的升级，再试新来的；都没有就返回 null。 */
  next() {
    if (this.ladder && this.base) { const c = this.climb(); if (c) return c; let b = null; for (const x of this.c) if (!x.s.length && !x.run && !x.dead && (!b || x.rank < b.rank)) b = x; return b; }
    for (let k = QUOTA.length - 1; k >= 1; k--) {
      const l = this.c.filter((c) => c.s.length >= k && !c.dead); if (!l.length) continue;
      const n = Math.min(QUOTA[k], Math.floor(this.c.filter((c) => c.s.length >= k).length / 3)), hit = l.sort((a, b) => this.mean(b, k) - this.mean(a, k)).slice(0, n).find((c) => c.s.length === k && !c.run);
      if (hit) return hit;
      if (k <= 2 && this.base.s.length === k && !this.base.run && l.length >= 6) return this.base; // 自带摆法也多打两场，好报「比自带多多少」
    }
    let b = null; for (const c of this.c) if (!c.s.length && !c.run && !c.dead && (!b || c.rank < b.rank)) b = c;
    return b;
  }
  /** 现在最好的：场数够多的里面平均最高的。 */
  best() {
    const l = this.c.filter((c) => c.s.length && !c.dead); if (!l.length) return this.hint ? { c: this.hint, k: 0 } : null;
    if (this.ladder) { const t = this.top(); return { c: t.l[0], k: t.k }; }
    let k = Math.min(4, Math.max(...l.map((c) => c.s.length)));
    while (k > 1 && l.filter((c) => c.s.length >= k).length < 2) k--;
    let b = null; for (const c of l) if (c.s.length >= k && (!b || this.mean(c, k) > this.mean(b, k))) b = c;
    return { c: b, k };
  }
  /** 第 k 个考场上，各时刻「第二名」的伤害（提前叫停用）。 */
  bar(k) { const l = this.c.map((c) => c.r[k]).filter((r) => r && !r.early && r.mark?.length); return l.length < 3 ? null : MARKS.map((_, i) => l.map((r) => r.mark[i]).sort((a, b) => b - a)[1] * KEEP[i]); }
  reset(first) { this.hint = first; this.seen = new Map(); for (const c of this.c) { this.seen.set(planKey(c.plan), c); c.r0 = c.r; c.s = []; c.r = []; c.run = 0; c.dead = false; } if (first && first !== this.base) first.rank = 0.1; }
}

const now = () => performance.now();
/** 每多动一个人扣多少：普通回合按「漏一个怪 = 3 分」算，首领回合按伤害的百分之几算。休整就那么几十秒，不值得为一点点好处大搬家。 */
const MOVE = { normal: Number(process.env.BAIWEI_MOVE ?? 0.05), boss: Number(process.env.BAIWEI_MOVE_BOSS ?? 0.006) };
let SID = 0;
/** 一份局面的思考过程。run() 可以分几次叫，后面的接着前面的算。 */
export class Session {
  constructor(u, { pool, ark = null, useArk = true, useStock = true, search = true } = {}) {
    Object.assign(this, { u, pool, ark, useArk, useStock, search, sid: `s${++SID}`, t0: now(), fights: 0, err: null, arkErr: null, arkMs: 0, arkBusy: 0, lastPin: 0, cells: new Map(), running: new Set(), ver: 0, avg: 0 });
    const f = this.f = new Field(u.st);
    this.boss = f.boss; this.avg = f.boss ? 600 : 200;
    this.worn = f.pieces.map((p) => p.items.map((x) => x.id));
    this.now = new Map(f.current().units.map((x) => [x.i, { ...x, faced: !!u.st.me.chess[x.i]?.faced }])); // 场上的人现在站哪格：少动一个是一个
    // 场上已经站满了人：先按这些人排，换人要明显更好才换
    const cur = u.st.me.chess.map((c, i) => (c.on ? i : -1)).filter((i) => i >= 0);
    this.cur = cur.length && (u.stay || cur.length >= Math.min(f.me.deployCap, f.pieces.length)) ? new Set(cur.slice(0, f.me.deployCap)) : null; this.stay = !!u.stay && !!this.cur;
    dress(f, this.cur && [...this.cur]);
    this.first = this.items = f.pieces.map((p) => p.items.map((x) => x.id));
    this.rnd = rngOf(u.st.round * 1009 + f.pieces.length * 31);
    this.race = new Race(!f.boss);
    const own = this.cur ? [f.current()] : [];
    this.plans = [...own, ...f.stockPlans(8)].filter((p, i, a) => a.findIndex((q) => planKey(q) === planKey(p)) === i);
    (useStock ? this.plans : this.plans.slice(0, 1)).forEach((p, i) => { this.add(p, i ? '自带别的摆法' : '自带默认'); if (!i && this.now.size) for (const q of this.keep(p)) this.add(q, '照现在的摆'); });
    if (FORMS && !f.boss && useStock) for (const p of f.forms(this.plans[0])) this.add(p, '整套阵型');
    this.refit = !f.boss || !f.me.itemCards().length;
    this.prep = now() - this.t0;
    this.asking = useArk ? this.askFirst().catch((e) => { this.arkErr = String(e?.message || e); }) : Promise.resolve();
  }
  cell(k) { if (!this.cells.has(k)) this.cells.set(k, cellState(this.u.st, k)); return this.cells.get(k); }
  /** 场上的人都不动，只把该上场的人补进来（补到自带摆法给他的那格，被占了就近找空格）。 */
  keep(goal) {
    const { f, now: at } = this, want = new Map(goal.units.map((x) => [x.i, x])), all = [...at.values()].map(({ faced, ...x }) => x), out = [];
    const build = (stay) => {
      const units = stay.map((x) => ({ ...x })), occ = new Set(units.map((x) => key(x.row, x.col))), spare = all.filter((x) => !stay.includes(x));
      for (const x of goal.units) {
        if (units.some((y) => y.i === x.i) || units.length >= f.me.deployCap) continue;
        const free = [[x.row, x.col], ...spare.map((y) => [y.row, y.col]), ...f.tilesOf(x.i).sort((a, b) => Math.abs(a[0] - x.row) + Math.abs(a[1] - x.col) - Math.abs(b[0] - x.row) - Math.abs(b[1] - x.col))].find(([r, c]) => !occ.has(key(r, c)) && f.canStand(x.i, r, c));
        if (free) { units.push({ i: x.i, row: free[0], col: free[1], dir: x.dir }); occ.add(key(free[0], free[1])); }
      }
      const p = f.fixTokens({ units, tokens: goal.tokens || [] });
      if (!f.why(p)) out.push(p);
    };
    build(all.filter((x) => want.has(x.i)));                         // 该下场的下来，换该上的
    if (all.some((x) => !want.has(x.i))) build(all);                 // 一个都不换
    return out;
  }
  /** 比现在要多动几下手：挪一个人算 1，只转个方向算 0.6。 */
  moves(p) { let n = 0; for (const x of p.units) { const y = this.now.get(x.i); if (y) n += y.row !== x.row || y.col !== x.col ? 1 : y.faced && y.dir !== x.dir ? 0.6 : 0; } return n; }
  /** 要从备战席换几个人上来。 */
  swaps(p) { return this.cur ? p.units.filter((x) => !this.cur.has(x.i)).length : 0; }
  /** 每个人身上写明戴什么：已经戴着的摘不下来，手里的每件只能给一个人。不合规矩返回 null。 */
  wear(p) {
    const { worn, items } = this, left = [...(this.u.st.me.held || [])], units = p.units.map((x) => ({ ...x, items: [...(x.items || items[x.i])] })), said = new Map(p.units.map((x) => [x.i, !!x.items]));
    for (const x of [...units].sort((a, b) => said.get(b.i) - said.get(a.i))) {
      const more = [...x.items]; for (const id of worn[x.i]) { const j = more.indexOf(id); if (j < 0) return null; more.splice(j, 1); }
      const ok = more.filter((id) => { const j = left.indexOf(id); if (j < 0) return false; left.splice(j, 1); return true; }); x.items = [...worn[x.i], ...ok];
      if (x.items.length > Math.max(2, worn[x.i].length)) return null;
    }
    return { units, tokens: p.tokens };
  }
  add(p, src) { const q = this.wear(p); if (!q || (this.stay && this.swaps(q))) return null; const c = this.race.add(q, src, this.boss ? 0 : posLayers(this.f, q)); c.swap ??= this.swaps(q); c.move ??= this.moves(q); return c; }
  /** 站位模型：先要它最满意的一套，再抽一批不同的；换过人的阵容也各问一次。 */
  async askFirst() {
    const { plans, boss } = this;
    await this.askArk(plans[0], { K: 0, seed: 1 }, '站位模型');
    await this.askArk(plans[0], { K: boss ? 12 : 8, seed: 2, greedy: false }, '站位模型');
    const ids = (p) => p.units.map((x) => x.i).sort((a, b) => a - b).join(','), other = new Map();
    for (const p of plans) if (ids(p) !== ids(plans[0]) && !other.has(ids(p))) other.set(ids(p), p);
    for (const p of [...other.values()].slice(0, 2)) await this.askArk(p, { K: 3, seed: 3 }, '站位模型（换人）');
  }
  async askArk(base, opt, src) {
    const { ark, f } = this;
    if (!ark || ark.ok === false) { this.arkErr = ark?.why || '没开'; return; }
    this.arkBusy++;
    const t = now();
    try {
      const state = f.arkState(base), link = f._ark, g = await ark.ask(state, { ...opt, pins: (opt.pins || []).map((a) => a.map((i) => f.pieces[i].uid)) });
      if (g.error) this.arkErr = g.error;
      f._ark = link;
      const own = new Map(base.units.filter((x) => x.items).map((x) => [x.i, x.items]));
      (g.plans || []).forEach((rows, j) => { const p = f.fromArk(rows); if (!p) return; for (const x of p.units) if (own.has(x.i)) x.items = own.get(x.i); this.add(p, g.src?.[j] === 'pin' ? '局部重摆' : src); });
    } finally { this.arkBusy--; this.arkMs += now() - t; }
  }
  launch(c) {
    const k = c.s.length, { race } = this, half = !this.refit, ver = this.ver;
    c.run = 1;
    const p = this.pool.fight({ sid: this.sid, cell: k, ver: 0, st: this.cell(k), items: this.first, plan: c.plan, seed: k + 1, half, cut: this.boss && !half && k === 0 && c !== race.base ? race.bar(0) : null }).then((r) => {
      this.running.delete(p); this.fights += half ? 0.5 : 1;
      if (ver !== this.ver) { if (r?.by && !c.s.length && !c.run) this.regear(c, r.by); return; } // 分装备之前开打的那几场：只拿来分装备
      c.run = 0;
      if (!r || r.error) { c.dead = true; this.err = r?.error || '打手没了'; return; }
      if (!r.early) this.avg = this.avg * 0.85 + (half ? 2 : 1) * r.ms * 0.15; c.r.push(r); const v = scoreOf(this.boss, r); c.s.push(this.boss ? v * (1 - 0.02 * c.swap - MOVE.boss * c.move) : v + 0.5 * c.pos - 0.3 * c.swap - MOVE.normal * c.move);
      if (r.early) c.dead = true;
    });
    this.running.add(p);
  }
  /** 手里的伤害装备按这份伤害排名分下去，返回每个人身上该有的装备。算完棋盘和手牌还原。 */
  gear(plan, by) {
    const { f } = this, { me } = f; f.put(plan);
    const wear = f.pieces.map((p) => [...p.items]), hand = [...me.hand], temp = [...me.temp];
    dressBoss(f, by);
    const it = f.pieces.map((p) => p.items.map((x) => x.id));
    f.pieces.forEach((p, i) => { p.items = wear[i]; }); me.hand.splice(0, me.hand.length, ...hand); me.temp.splice(0, me.temp.length, ...temp); me.recompute();
    return it;
  }
  regear(c, by) { const it = this.gear(c.plan, by); c.plan = this.wear({ units: c.plan.units.map((x) => ({ ...x, items: it[x.i] })), tokens: c.plan.tokens }) || c.plan; return it; }
  /** 首领回合手里的伤害装备：先不戴、各打半场，看谁打首领最疼再戴。打过的摆法按它自己的排名分，没打过的先照最好那套的分法；分完重新比。 */
  fit() {
    const { race } = this, b = race.best().c, own = race.c.filter((c) => c.r.length && !c.dead);
    this.refit = true; this.ver++;
    for (const c of own) { const it = this.regear(c, c.r[0].by); if (c === b) this.items = it; }
    for (const c of race.c) if (!own.includes(c)) c.plan = this.wear({ units: c.plan.units.map((x) => ({ i: x.i, row: x.row, col: x.col, dir: x.dir })), tokens: c.plan.tokens }) || c.plan;
    race.reset(b);
  }
  /** 有余量就替队友兜一下：自己的成绩和最好那套差不多的几套，各替队友守几场，守得多的优先（自己先漏了就轮不到去守，算守住 0）。自己都常常守不住就不管。 */
  nearly() {
    const { race } = this, t = race.top(), b = t.l[0]; if (!b || !t.k || b.r.slice(0, t.k).reduce((a, r) => a + r.leaks, 0) > 1.2 * Math.min(t.k, b.r.length)) return [];
    const at = (c) => race.mean(c, Math.min(t.k, c.s.length));
    return race.c.filter((c) => c === b || !c.dead && c.s.length >= Math.min(4, t.k) && at(c) >= race.mean(b, Math.min(t.k, c.s.length)) - GAP).sort((x, y) => (y === b) - (x === b) || at(y) - at(x)).slice(0, 8);
  }
  async cover(end) {
    const { race } = this, near = this.nearly(), t = race.top(), b = near[0]; if (near.length < 2) return;
    const avg = (c, q) => c.r.slice(0, t.k).reduce((a, r) => a + q(r), 0) / Math.max(1, Math.min(t.k, c.r.length)), leak = (c) => avg(c, (r) => r.leaks), gain = (c) => avg(c, (r) => r.gain || 0) + c.pos;
    while (now() < end - 350) { const l = near.filter((c) => c.s.length < t.k && !c.dead && !c.run); if (!l.length && !near.some((c) => c.run)) break; for (const c of l) this.launch(c); await Promise.race([...this.running, new Promise((r) => setTimeout(r, 40))]); }      // 场数少的先补打到一样多，再比才公平
    const l = near.filter((c) => c === b || !c.dead && c.s.length >= t.k && race.mean(c, t.k) >= race.mean(b, t.k) - GAP && leak(c) <= leak(b) + 0.05 && gain(c) >= gain(b) - 1), got = new Map(l.map((c) => [c, []]));
    for (let k = 0; k < 6 && now() < end - 60; k++) await Promise.all(l.map((c) => this.pool.fight({ sid: this.sid, cell: k, ver: 0, st: this.cell(k), items: this.first, plan: c.plan, seed: k + 1, cover: true }).then((r) => { if (r && r.cover != null) got.get(c).push(r.cover); })));
    const hold = (c) => { const a = got.get(c); return a.length ? a.reduce((x, y) => x + y, 0) / a.length : null; }; if (hold(b) == null) return;
    const val = (c) => (hold(c) == null || got.get(c).length < got.get(b).length ? -Infinity : race.mean(c, t.k) + COVER * hold(c)), pick = l.reduce((x, y) => (val(y) > val(x) + 1e-9 ? y : x), b);
    this.cov = { from: b, c: pick, k: t.k, was: hold(b), hold: hold(pick), n: l.length };
  }
  /** 算到时间用完（limit 毫秒）。first 毫秒时先给一版（emit）。返回最后的回答；被 stop 打断返回 null。 */
  async run(limit, { first = 0, emit = null, stop = () => false, fights = 0 } = {}) {
    const aid = COVER > 0 && !this.boss && this.u.st.round >= 4 && /multi/.test(this.u.st.mode) && (this.u.st.alive ?? 4) > 1 && Fast.has(), t0 = now(), last = t0 + (fights ? 600000 : limit), full = this.fights + this.running.size + fights, { race, pool, f } = this;
    let sent = !first || !emit, calm = 0, end = last - (aid && !fights ? Math.min(700, limit * 0.12) : 0), help = aid; const { u } = this;
    while (!stop()) {
      if (now() >= end) { if (end >= last || this.nearly().length > 1) break; help = false; end = last; }      // 没有可兜的：预留的时间还给正事
      if (fights && this.fights + this.running.size >= full) break;
      if (this.sure && now() - t0 > 12000) break;
      if (!sent && now() - t0 >= first && race.best()) { sent = true; emit(this.answer(t0, '先给一版')); }
      if (!this.refit && race.best()) { const n = race.c.filter((c) => c.s.length), arkIn = !this.useArk || !this.ark?.ok || n.some((c) => c.src === '站位模型') || now() - t0 > 0.45 * limit; if (n.length >= Math.min(pool.w.length, 4, race.c.length) && race.base.s.length && arkIn) this.fit(); }
      let c = race.next();
      if (!c && this.search && race.best()) { // 没有等着打的了：围着最好的那套再想几套
        const b = race.best().c, by = (b.r[0] || b.r0?.[0])?.by || {};
        if (this.useArk && this.ark?.ok && !this.arkBusy && now() - this.lastPin > 600 && b.plan.units.length > 2) {
          this.lastPin = now();
          const tot = Object.values(by).reduce((a, x) => a + x, 0) || 1, pins = [];
          for (let j = 0; j < 8; j++) pins.push(b.plan.units.filter((x) => this.rnd() < 0.45 + 0.5 * Math.min(1, ((by[x.i] || 0) / tot) * 3)).map((x) => x.i));
          this.askArk(b.plan, { K: 0, seed: 100 + this.fights, greedy: false, pins }, '局部重摆').catch(() => {});
        }
        const free = this.boss ? u.st.me.held : [];
        const near = race.ladder ? race.top().l.slice(0, 5) : [];
        for (let j = 0, n = 0; j < 60 && n < pool.w.length; j++) { const b2 = near.length > 1 && this.rnd() < 0.45 ? pickOne(this.rnd, near) : b, p = tweak(f, b2.plan, by, this.rnd, free); if (p) { const x = this.add(p, '小改'); if (x && !x.s.length && !x.run) n++; } }
        c = race.next();
      }
      if (c && pool.free.length) { calm = 0; if (now() + 0.9 * this.avg > end) break; this.launch(c); if (fights) await new Promise((r) => setTimeout(r, 0)); continue; }
      if (!c && !this.running.size && !this.arkBusy && ++calm > 20) break;
      await Promise.race([...this.running, c ? pool.ready() : new Promise((r) => setTimeout(r, 25)), new Promise((r) => setTimeout(r, Math.max(5, Math.min(100, end - now()))))]);
    }
    if (stop()) return null;
    while (fights && this.running.size) await Promise.race(this.running);
    if (this.running.size) await Promise.race([Promise.all(this.running), new Promise((r) => setTimeout(r, Math.max(0, end - now())))]);
    this.cov = null; if (help && !stop()) await this.cover(fights ? now() + 3000 : last).catch((e) => { this.err = String(e?.message || e); });
    return stop() ? null : this.answer(t0, '最终');
  }

  // -------------------------------------------------------------- 回答
  /** 单人首领战：眼下最好的那套打了 8 场以上，场场一个人打光首领、一个怪没漏，不用再想了。 */
  get sure() { if (!this.boss || /multi/.test(this.u.st.mode) || !this.refit) return false; const c = this.race.best()?.c; return !!c && c.r.length >= 8 && c.r.every((r) => r.dmg / r.pool > 0.995 && !r.leaks); }
  own(x) { return x.items || this.items[x.i] || []; }
  answer(t0, stage) {
    const { f, race, u, boss, worn } = this, st = u.st, gd = f.me.gd, b = stage === '最终' && this.cov ? { c: this.cov.c, k: this.cov.k } : race.best(), old = !!b && !b.k, see = (c) => ({ plan: c.plan, src: c.src, pos: c.pos, r: old ? c.r0 || [] : c.r }), base = see(race.base), same = !b || b.c === race.base, pick = same ? base : see(b.c), plan = pick.plan;
    const name = (i) => gd.chess(f.pieces[i].id)?.name || f.pieces[i].id, up = (i) => !!gd.isGolden(f.pieces[i].id);
    const avg = (c, q, n = Math.max(1, pick.r.length)) => { const a = c.r.slice(0, n).map(q); return a.length ? a.reduce((x, y) => x + y, 0) / a.length : 0; };
    const both = Math.min(pick.r.length, base.r.length), by = {};
    for (const r of pick.r) for (const [i, d] of Object.entries(r.by || {})) by[i] = (by[i] || 0) + d;
    const tot = Object.values(by).reduce((a, x) => a + x, 0) || 1, rank = Object.entries(by).sort((a, c) => c[1] - a[1]), on = new Map(plan.units.map((x) => [x.i, x])), road = B.fieldModel(f.m, f.me).ground;
    const mine = (q) => avg(pick, q), theirs = (q, mul) => { if (!both || pick === base) return mine(q); const a = avg(pick, q, both), z = avg(base, q, both); return mul ? (a > 0 ? mine(q) * z / a : z) : Math.max(0, mine(q) + z - a); };
    const share = boss ? avg(pick, (r) => r.dmg / r.pool) : 0, leaks = avg(pick, (r) => r.leaks), sec = avg(pick, (r) => r.sec);
    const hold = pick.r.length >= 3 && pick.r.every(r => Number.isFinite(r.leaks)) ? Math.round(100 * avg(pick, r => Number(r.leaks === 0))) : null;
    // 装备：这次要新戴的
    const give = [], after = f.pieces.map((_, i) => (on.has(i) ? this.own(on.get(i)) : worn[i]));
    after.forEach((a, i) => { const w = [...worn[i]]; for (const id of a) { const j = w.indexOf(id); if (j >= 0) w.splice(j, 1); else give.push({ 装备: itemName(id), 进阶: itemUp(id), 给: name(i), 给精锐: up(i), 做: `把「${itemName(id)}${itemUp(id) ? '（进阶）' : ''}」给 ${name(i)}${up(i) ? '（精锐）' : ''}` }); } });
    const kept = [...u.held]; for (const g of after.flat()) { const j = kept.indexOf(g); if (j >= 0) kept.splice(j, 1); }
    const once = (u.once || []).map((id) => { let t = null; try { f.put(plan); t = B.itemTarget(f.m, f.me, { id, kind: 'item', uid: -1 }); } catch { /* 没主意 */ } return { 装备: itemName(id), 进阶: itemUp(id), 给: t ? gd.chess(t.id)?.name : null }; });
    // 和自带摆法比（同样的考场、同样的场数）
    let good = '';
    if (pick !== base && both) {
      if (boss) { const a = avg(pick, (r) => r.dmg, both), z = avg(base, (r) => r.dmg, both); if (z > 0 && a > z * 1.005) good = `这么摆比游戏自带摆法彩排伤害多 ${a / z >= 3 ? `${((a / z - 1) * 100).toFixed(0)}%（${(a / z).toFixed(1)} 倍）` : `${((a / z - 1) * 100).toFixed(0)}%`}`; } else { const d = avg(base, (r) => r.leaks, both) - avg(pick, (r) => r.leaks, both), g = avg(pick, (r) => (r.gain || 0) + pick.pos, both) - avg(base, (r) => (r.gain || 0) + base.pos, both); if (d > 0.05) good = `这么摆比游戏自带摆法少漏 ${d.toFixed(1)} 个怪`; else if (g >= 1 && d > -0.05) good = `这么摆比游戏自带摆法多叠 ${g.toFixed(0)} 层盟约`; }
    }
    const seat = [...plan.units].sort((a, c) => a.i - c.i), out = this.cur ? [...this.cur].filter((i) => !on.has(i)) : [], into = this.cur ? seat.filter((x) => !this.cur.has(x.i)) : [];
    const el = (i) => `${name(i)}${up(i) ? '（精锐）' : ''}`, swap = into.map((x, j) => ({ 上: name(x.i), 上精锐: up(x.i), 下: out[j] != null ? name(out[j]) : null, 下精锐: out[j] != null ? up(out[j]) : null, 做: out[j] != null ? `把场上的 ${el(out[j])} 换成 ${el(x.i)}` : `${el(x.i)} 上场` }));
    const pct = (x) => `${(x * 100).toFixed(x < 0.1 ? 1 : 0)}%`, say = [];
    if (boss) { say.push(`彩排里你一个人能打掉首领约 ${pct(share)} 的血`); const main = rank.slice(0, 2).filter(([, d]) => d > 0).map(([i, d]) => `${name(i)}（占你伤害的 ${Math.round((d / tot) * 100)}%）`); if (main.length) say.push(`主力是${main.join('和')}`); } else if (pick.r.length) say.push(leaks < 0.05 ? '彩排里不漏怪' : `彩排里平均漏 ${leaks.toFixed(1)} 个，已经是试过的摆法里最少的一档`);
    if (stage === '最终' && this.cov?.hold >= 0.5) say.push(`有余量，队友漏过来的怪大约能兜住 ${pct(this.cov.hold)}`);
    const wall = plan.units.filter((x) => road.has(key(x.row, x.col)) && ['TANK', 'WARRIOR', 'PIONEER'].includes(gd.chess(f.pieces[x.i].id)?.profession)).map((x) => name(x.i));
    if (swap.length) say.push(swap.map((x) => x.做).join('，'));
    if (wall.length) say.push(`${wall.slice(0, 3).join('、')}站在敌人走的路上挡怪`);
    const units = seat.map((x) => ({ 名: name(x.i), 精锐: up(x.i), 行: x.row, 列: x.col, 朝: x.dir, 位置: spotOf(x), 装备: this.own(x).map(itemName), ...(boss ? { 伤害占比: +((by[x.i] || 0) / tot).toFixed(3) } : {}) }));
    return { 好: true, 阶段: stage, 回合: st.round, 首领战: boss, 站位: units, 召唤物: (plan.tokens || []).map((t) => ({ 名: gd.token(t.id)?.name || t.id, 主人: name(t.i), 行: t.row, 列: t.col, 朝: t.dir })), 换人: swap, 换装备: give,
      不上场: f.pieces.map((_, i) => i).filter((i) => !on.has(i)).map((i) => ({ 名: name(i), 精锐: up(i) })), 装备先留着: kept.map((id) => ({ 装备: itemName(id), 进阶: itemUp(id) })), 用掉型装备: once,
      地形: gridOf(f), 镜像: boss && st.side === 'R', 地图: data.stages[st.stage]?.name, 地图是猜的: !u.known, 好处: good, 理由: say.length ? `${say.join('；')}。` : '', 假设: u.notes, 没认出来: u.miss, 来自: pick.src,
      预计: boss ? { 占血池: +share.toFixed(4), 自带摆法占血池: +theirs((r) => r.dmg / r.pool, true).toFixed(4), 播报: [80, 50, 20].find((x) => share * 100 >= x) || 0, 用时秒: Math.round(sec / 2), 漏怪: +leaks.toFixed(2) } : { 守住率: hold, 漏怪: +leaks.toFixed(2), 自带摆法漏怪: +theirs((r) => r.leaks).toFixed(2), 叠层: +(avg(pick, (r) => r.gain || 0) + pick.pos).toFixed(1), ...(stage === '最终' && this.cov ? { 兜底: +this.cov.hold.toFixed(2), 不管队友时兜底: +this.cov.was.toFixed(2) } : {}), 用时秒: Math.round(sec / 2) },
      动几个: Math.round(this.moves(plan) * 10) / 10, 试打场数: Math.round(this.fights), 毫秒: Math.round(now() - t0), 细节: { 准备: Math.round(this.prep), 站位模型: Math.round(this.arkMs), 站位模型问题: this.arkErr || undefined, 打手问题: this.err || undefined, 候选: race.c.length, 每场毫秒: Math.round(this.avg) } };
  }
}

/** 一句话说清站哪儿。从蓝门那边数、说「朝敌人 / 朝蓝门」，左半场右半场都对得上。 */
const spotOf = (x) => `${{ 12: '最上排', 11: '上数第二排', 10: '下数第二排', 9: '最下排' }[x.row]}，从蓝门数第 ${x.col - 1} 列，朝${{ RIGHT: '敌人', LEFT: '蓝门', UP: '上', DOWN: '下' }[x.dir]}`;

/** 地形图：4 排（行 12 → 9，上面那排在前）× 9 列（列 2 → 10，左边在前）。坐标是引擎坐标。 */
export function gridOf(f) {
  const stg = f.m.stage, model = B.fieldModel(f.m, f.me), body = f.boss ? B.fieldModel(f.m, f.me, true).lead?.tiles : null, rows = [];
  for (let r = 12; r >= 9; r--) {
    const line = [];
    for (let c = 2; c <= 10; c++) {
      const k = key(r, c), g = f.boss ? BD.fieldTile('bossL', r, c) : [r, c], t = stg.tiles[stg.rows[g[0]]?.[g[1]]], d = f.map.get(k), z = t?.tileKey || '';
      const o = { 行: r, 列: c, 类: d === 'melee' ? '近战' : d === 'ranged' ? '远程' : z === 'tile_end' ? '终点' : z === 'tile_start' || (f.boss && z === 'tile_telout') ? '入口' : '不能放' };
      if (model.ground.has(k)) o.路 = true;
      if (body?.has(k)) o.首领 = true;
      line.push(o);
    }
    rows.push(line);
  }
  return rows;
}

// ---------------------------------------------------------------- 常驻：一行问、一行答
async function serve() {
  const T = Math.max(1, Math.min(8, Number(process.env.BAIWEI_THREADS) || 4));
  if (process.env.BAIWEI_LOW === '1') { try { os.setPriority(os.constants.priority.PRIORITY_BELOW_NORMAL); } catch { /* 改不了就算了 */ } }
  const say = (o) => process.stdout.write(`${JSON.stringify(o)}\n`);
  const pool = new Pool(T), ark = process.env.BAIWEI_ARK === '0' ? null : new Ark();
  let cur = 0, line = Promise.resolve(), last = null;
  const quit = () => { ark?.close(); pool.close(); process.exit(0); };
  process.stdout.on('error', quit);
  const rl = createInterface({ input: process.stdin });
  rl.on('close', quit);
  const sorry = (id, t) => say({ id, 好: false, 阶段: '最终', 站位: [], 换装备: [], 地形: [], 好处: '', 毫秒: 0, 出错: t });
  rl.on('line', (l) => {
    if (!l.trim()) return;
    let q; try { q = JSON.parse(l); } catch { sorry(null, '这一行不是 JSON'); return; }
    if (q.cmd === '退出') { quit(); return; }
    if (q.cmd === '在吗') { say({ id: q.id, 好: true, 线程: pool.w.length, 站位模型: ark ? (ark.ok ?? '还在加载') : '关着', 站位模型问题: ark?.why || undefined }); return; }
    const mine = ++cur; // 来了新问题，旧的就不算了
    line = line.then(async () => {
      if (mine !== cur) { sorry(q.id, '有新的局面，这条不算了'); return; }
      try {
        const t0 = now(), g = q.局面 || q, u = understand(g), sec = Number(q.秒) || 3;
        if (!u.st.me.chess.length) { sorry(q.id, `没有认得出来的干员，排不了${u.miss.length ? `（没认出：${u.miss.slice(0, 5).join('、')}）` : ''}`); return; }
        const sig = JSON.stringify([u.stay, u.st.mode, u.st.round, u.st.stage, u.st.boss, u.st.hiddenBoss, u.st.side, u.st.me, u.st.mate, u.st.factions, u.st.picks]);
        const go = last?.sig === sig ? last.s : new Session(u, { pool, ark }); // 同一份局面再问一次：接着上次的算
        last = { sig, s: go };
        const r = await go.run(Math.max(300, sec * 1000 - 250 - (now() - t0)), { first: Number(q.先给秒) * 1000 || 0, stop: () => mine !== cur, emit: (o) => say({ id: q.id, ...o }) });
        if (!r) { sorry(q.id, '有新的局面，这条不算了'); return; }
        say({ id: q.id, ...r, 毫秒: Math.round(now() - t0) });
      } catch (e) { last = null; sorry(q.id, `算的时候出错了：${String(e?.message || e).slice(0, 200)}`); if (process.env.BAIWEI_DEBUG) process.stderr.write(`${e?.stack}\n`); }
    });
  });
  await Promise.all([pool.ready(), loadDiy()]);
  await Promise.race([ark ? ark.ready : null, new Promise((r) => setTimeout(r, 20000))]);
  // 热身：先拿假想队友的阵容各算一次，第一次真问就不会慢
  for (const [round, ms] of [[14, 3200], [10, 900]]) { try { const x = MATES[0], u = { st: { mode: 'mode_multi_abyss', round, stage: COMMON.boss, boss: 'boss_3', hiddenBoss: 'boss_10', disabled: [], side: 'L', alive: 4, seed: 7, mate: null, me: { band: x.band, lp: 25, layers: x.layers, cap: 8, held: [], extra: { shopLevel: 6 }, chess: x.chess.map(([id, items]) => ({ id, items, on: false })) } }, notes: [], miss: [], held: [], once: [], known: true }; await new Session(u, { pool, ark }).run(ms); } catch { /* 热身失败不影响正事 */ } }
  say({ 就绪: true, 线程: pool.w.length, 站位模型: !!ark?.ok, 站位模型问题: ark?.why || undefined });
}
if (isMainThread && process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) serve();
