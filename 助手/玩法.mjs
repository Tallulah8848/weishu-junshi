// 玩法.mjs — 「照你说的玩」。你点名的（哪家盟约要几个人、哪个干员）是必须有的核心，其余的位置照旧由网络挑它最拿手的。
// 试过把高手的整套阵容照抄（八个人全指定）：听话是听话，首领伤害只剩一两成——层数叠不起来。所以只管核心，别的不插手。
//   计划 = { 名, 必盟:[[盟约名, 几人]], 必人:[人名], 喜欢:[[人名, 0～1]], 店:[[第几回合, 几级]], 装备:[[人名, [装备名]]], 力度? }
//   attach(m, ps, 计划) → 对上这一局；bias → 在网络的打分上加力；level → 照计划升店；next → 收尾时换谁上场；report → 凑到哪一步了
import fs from 'node:fs'; import { pathToFileURL } from 'node:url';

/** 凑哪家时谁更值得要：换进这个★以后整队快了多少，模拟里量的（tools/考场/潜力.mjs）。文件坏了就当没有名单。 */
const LIKED = (() => { try { return JSON.parse(fs.readFileSync(new URL('./凑人名单.json', import.meta.url), 'utf8')); } catch { return {}; } })();

/** 几把力，都是在模拟里试出来的。JUNSHI_WANFA 可以临时改（一段 JSON）。
 *  坡：[[回合, 缺买的力], …] 越晚越急，写了就不看 起 / 缺买。锁：第几回合起才锁死（凑齐前不许卖、不许换下），之前换得掉。上起：第几回合起凑齐了就得上场。不挑：第几回合起还没凑齐就不挑人了（名单里减分的也照收）。谁：{人名: 加减}，这家没凑齐时谁更值得要。
 *  这几样和 engine-r128/src/goal.rs 的 ramp / lock / up / late / pref 是同一套，改一边要改两边。 */
export const K = { 缺买: 11, 够买: 1.5, 人买: 14, 喜欢: 1.5, 护: 60, 上: 7, 装核: 9, 剩装: 5, 急: 16, 好装: 3, 起: 7, 坡: null, 锁: 12, 上起: 5, 不挑: 99, 谁: LIKED, 备胎: 1, 齐: [0.1, 0.35, 1.1, 4], 半: 0.04, 远: [0.35, 0.5, 0.45, 0], 换: 1.03, 多换: 6, ...(() => { try { return JSON.parse(process.env.JUNSHI_WANFA || '{}'); } catch { return {}; } })() };

export async function make({ REPO, ARK, data, C, scoreLineup }) {
  const { computeBonds } = await import(pathToFileURL(`${REPO}/server/match/bondsMeta.js`).href), GN = await import(pathToFileURL(`${ARK}/training/econ/gains.mjs`).href);
  const BOND = new Map(Object.entries(data.bonds).map(([id, b]) => [b.name, b.id || id])), ROOT = new Map(), GEAR = new Map();
  for (const [id, c] of Object.entries(data.chess)) if (!c.isGolden && !(c.isHidden && ROOT.has(c.name))) ROOT.set(c.name, c.id || id);
  for (const [id, x] of Object.entries(data.items)) { const r = x.baseId || x.id || id; if (!GEAR.has(x.name)) GEAR.set(x.name, r); }
  const phase = (r) => (r <= 4 ? 0 : r <= 7 ? 1 : r <= 10 ? 2 : 3);
  const bondsOf = (gd, id) => gd.chess(id)?.bonds || [];
  const mine = (ps) => [...C.boardChess(ps).map(([, p]) => p), ...ps.hand, ...ps.temp].filter((p) => p?.kind === 'chess');
  /** 这些人里，每家盟约有几个不同的人。 */
  function have(gd, l) { const s = new Map(); for (const p of l) { const r = gd.baseIdOf(p.id); for (const b of bondsOf(gd, r)) (s.get(b) || s.set(b, new Set()).get(b)).add(r); } return s; }

  /** 把计划和这一局对上：停用的盟约去掉、名字换成编号。什么都没剩就当没有计划。 */
  function attach(m, ps, x) {
    if (!x) return null; const gd = ps.gd || m.gd, off = new Set(m.staticInactiveBonds || []);
    const diy = new Map(); for (const [sid, rec] of ps._diyRecords || []) if (rec && !rec.isGolden) diy.set(rec.name, sid);
    const root = (n) => { const id = diy.get(n) || ROOT.get(n); return id && gd.chess(id) ? gd.baseIdOf(id) : null; }, gone = new Set([...(m.bannedChess || [])].map((id) => gd.baseIdOf(id)));
    const P = { 名: x.名 || '', f: x.力度 ?? 1, need: new Map(), core: new Set(), like: new Map(), shop: (x.店 || []).slice().sort((a, b) => a[0] - b[0]), gear: new Map(), hot: new Set() };
    const left = (b) => { let k = 0; for (const [id, c] of Object.entries(data.chess)) if (!c.isGolden && !c.isHidden && !c.isDiy && (c.bonds || []).includes(b) && !gone.has(c.id || id)) k++; return k; };      // 这局这家盟约还有几个人能买到（附加盟约变灰只是少几个人，凑够照样能亮）
    for (const [b, n] of x.必盟 || []) { const id = BOND.get(b); if (id && !off.has(id) && left(id) >= (n || 3)) P.need.set(id, n || 3); }
    for (const n of x.必人 || []) { const r = root(n); if (r && !gone.has(r)) P.core.add(r); }
    for (const [n, w] of x.喜欢 || []) { const r = root(n); if (r && !gone.has(r)) P.like.set(r, w ?? 1); }
    for (const [n, l] of x.装备 || []) { const r = root(n); if (r) for (const g of l) { const id = GEAR.get(g); if (id) (P.gear.get(id) || P.gear.set(id, new Set()).get(id)).add(r); } }
    for (const [n, l] of x.急 || []) { const r = root(n); if (r) for (const g of l) { const id = GEAR.get(g); if (id) { P.hot.add(id); (P.gear.get(id) || P.gear.set(id, new Set()).get(id)).add(r); } } }      // 见到就要的（给大丑直接升精锐的「博士投影」）
    P.elite = x.追精锐 && ps.bandId === 'band_ioleta';
    return P.elite || P.need.size || P.core.size || P.like.size || P.shop.length ? P : null;
  }
  /** 这个人在要凑的盟约里、而且还缺他：1 = 正缺，0.4 = 凑够了再多一个备胎，0.15 = 早够了，0 = 不相干或者已经有他。 */
  function lack(P, gd, r, H) { let v = 0; for (const b of bondsOf(gd, r)) { const n = P.need.get(b); if (!n) continue; const s = H.get(b), k = s?.size || 0; if (s?.has(r)) continue; v = Math.max(v, k < n ? 1 : k < n + K.备胎 ? 0.4 : 0.15); } return v; }

  /** 这一回合缺人时买的力；还没到凑的时候是 0。 */
  const urge = (r) => { if (!K.坡?.length) return r >= K.起 ? K.缺买 : 0; let v = 0; for (const [a, x] of K.坡) if (r >= a) v = x; return v; };
  const taste = (gd, k, r = 0) => { const v = K.谁[gd.chess(k)?.name] || 0; return v < 0 && r >= K.不挑 ? 0 : v; };

  /** 在网络的打分上加一把力：只管核心，别的不碰。 */
  function bias(P, m, ps, kind, cands, logits) {
    if (!P || (kind !== 'econ' && kind !== 'offer')) return; const gd = ps.gd || m.gd, r = m.round, all = mine(ps), H = have(gd, all), f = P.f;
    const plain = new Map(), gold = new Set(); for (const p of all) { const k = gd.baseIdOf(p.id); if (gd.isGolden(p.id)) gold.add(k); else plain.set(k, (plain.get(k) || 0) + 1); }
    // 统御号令只强化场上精锐。只在场上有本体且能立刻三合一时略微偏向第三张。
    const active = P.elite && new Set(C.boardChess(ps).map(([, p]) => gd.baseIdOf(p.id)));
    const pull = (id) => {                                                                                // 一个干员值多少额外的力
      const k = gd.baseIdOf(id), n = plain.get(k) || 0; if (P.core.has(k)) return K.人买 * (gold.has(k) ? 0.25 : 1);
      const go = urge(r), v = go ? lack(P, gd, k, H) : 0; let d = v >= 1 ? go * (0.75 + 0.06 * gd.tierOf(k)) + taste(gd, k, r) : K.够买 * v * 2 + (v ? 0.7 * Math.max(0, taste(gd, k, r)) : 0);
      if (!v && [...P.need.keys()].some((b) => bondsOf(gd, k).includes(b))) d = gold.has(k) ? 0 : (K.够买 + 0.5 * Math.max(0, taste(gd, k, r))) * (n >= 2 ? 1.5 : 1);      // 已经有他了：再来一张往精锐凑
      const promote = active && active.has(k) && n === 2 && !gold.has(k) && !gd.isGolden(id);
      return d + K.喜欢 * (P.like.get(k) || 0) + (promote ? 0.65 : 0); };
    // 博士投影到下一回合才晋升。只看指定对象，锏没精锐不代表大丑还需要投影。
    const wants = (id, p) => P.gear.get(id)?.has(gd.baseIdOf(p.id)) && !gd.isGolden(p.id)
      && (p.items || []).length < gd.equipSlots(p.id);
    const itemKey = (p) => gd.item(p.id)?.baseId || p.id;
    const gearPull = (id) => {
      if (!P.hot.has(id)) return P.gear.has(id) ? K.好装 : 0;
      if (r >= 15 || !all.some((p) => wants(id, p))) return 0;
      if ([...ps.hand, ...ps.temp].some((p) => p?.kind === 'item' && itemKey(p) === id)
          || all.some((p) => (p.items || []).some((it) => itemKey(it) === id))) return 0;
      return K.急;
    };
    const O = have(gd, C.boardChess(ps).map(([, q]) => q)), done = (b) => (H.get(b)?.size || 0) >= P.need.get(b), live = (b) => (O.get(b)?.size || 0) >= P.need.get(b);      // done = 手上够数了；live = 场上已经凑齐
    const key = (p) => { const k = gd.baseIdOf(p.id); if (P.core.has(k)) return 1; let v = 0; for (const b of bondsOf(gd, k)) { const n = P.need.get(b); if (n && (H.get(b)?.size || 0) <= n) v = 1; } return v && !(gold.has(k) && !gd.isGolden(p.id)) ? v : 0; };      // 卖了 / 换下就凑不齐的人
    cands.forEach((c, i) => {
      const a = c.act; let d = 0;
      if (a.kind === 'buy') { const s = ps.shop.slots[a.idx]; if (!s?.id) return; d = s.kind === 'item' ? gearPull(gd.item(s.id)?.baseId || s.id) : pull(s.id); }
      else if (a.kind === 'offer') { const s = ps.offers[0]?.slots[a.idx]; if (!s?.id) return; d = s.kind === 'item' ? gearPull(gd.item(s.id)?.baseId || s.id) : pull(s.id) * 0.8; }
      else if (a.kind === 'sell' || a.kind === 'bench') { const p = ps.find(a.uid)?.piece; if (p?.kind === 'chess') { const k = gd.baseIdOf(p.id); d = a.kind === 'sell' ? -(r < K.锁 && !P.core.has(k) ? (taste(gd, k, r) < 0 ? 0 : urge(r)) : K.护) * key(p) : P.core.has(k) ? -K.护 : bondsOf(gd, k).some((b) => P.need.has(b) && live(b) && O.get(b).size <= P.need.get(b)) ? -K.护 * 0.6 : 0; } }      // 没凑齐之前，可以先在备战席等着
      else if (a.kind === 'field') { const p = ps.find(a.uid)?.piece; if (p?.kind === 'chess') { const k = gd.baseIdOf(p.id); d = P.core.has(k) ? K.上 * 1.5 : r >= K.上起 && bondsOf(gd, k).some((b) => P.need.has(b) && done(b) && !live(b) && !O.get(b)?.has(k)) ? K.上 : 0; } }
      else if (a.kind === 'equip') {
        const it = ps.find(a.item)?.piece, t = ps.find(a.target)?.piece; if (!it || !t) return; const g = P.gear.get(gd.item(it.id)?.baseId || it.id), k = gd.baseIdOf(t.id);
        if (g && P.hot.has(itemKey(it))) d = r < 15 && all.some((p) => wants(itemKey(it), p)) ? (wants(itemKey(it), t) ? K.急 + 10 : -K.急 - 10) : 0;
        else if (g) d = g.has(k) ? K.装核 : [...g].some((x) => plain.has(x) || gold.has(x)) ? -K.装核 * 0.7 : 0;
        else if (P.core.has(k) && (t.items || []).length < gd.equipSlots(t.id)) d = P.gear.size > P.hot.size && r < 12 ? -K.剩装 * 0.6 : K.剩装 * ((gd.equipSlots(t.id) || 2) > 2 ? 1 : 0.5);
      }
      logits[i] += d * f;
    });
  }
  /** 计划说这会儿该到几级、钱又够：升。返回候选里「升级」是第几个，没有就 -1。 */
  const level = (P, m, ps, cands) => (P && ps.shop.level < P.shop.reduce((a, [r, l]) => (m.round >= r ? Math.max(a, l) : a), 0) ? cands.findIndex((c) => c.act.kind === 'level') : -1);

  /** 假如场上是这些人：眼下多强，加上照这样叠层、打到首领战会多强。不动真的局面（引擎重算盟约会真发奖励，所以用纯计算的那个）。 */
  function worth(P, m, ps, list) {
    const gd = ps.gd || m.gd, r = m.round, keys = [...ps.board].filter(([, p]) => p?.kind === 'chess').map(([k]) => k), free = []; for (let a = 9; a <= 12; a++) for (let c = 2; c <= 10; c++) { const k = `${a},${c}`; if (!ps.board.has(k)) free.push(k); }
    const board = new Map([...ps.board].filter(([, p]) => p?.kind !== 'chess')); list.forEach((p, i) => board.set(keys[i] ?? free[i - keys.length] ?? `9,${20 + i}`, p));
    const on = new Set(list), now = Object.create(ps, { board: { value: board }, hand: { value: ps.hand.filter((p) => !on.has(p)) }, bonds: { value: null, writable: true } }), ph = phase(r); let t;
    try {
      now.bonds = computeBonds(gd, now); t = scoreLineup(gd, now, { round: r, enemies: 30, bossId: m.bossId, breakdown: false }).total;
      const far = K.远[ph], left = Math.min(6, Math.max(0, 14 - r));
      if (far && left) {                                                                                  // 照这样再打几场，层数到多少
        const ops = [...board].filter(([, p]) => p?.kind === 'chess').map(([k, p]) => ({ uid: p.uid, id: p.id, tile: k, dir: p.dir || 'RIGHT', bonds: bondsOf(gd, p.id), elite: !!gd.isGolden(p.id) })), lit = new Set(Object.entries(now.bonds).filter(([, x]) => x?.active).map(([b]) => b));
        const g = GN.battleGains(gd, { round: r, ops, active: lit, indom: { active: lit.has('indomShip'), layers: now.bonds.indomShip?.layers || 0 }, links: new Map() }).total, b2 = {}; for (const [b, x] of Object.entries(now.bonds)) b2[b] = { ...x, layers: x.layers + (g[b] || 0) * left * 0.8 };
        now.bonds = b2; t = (1 - far) * t + far * scoreLineup(gd, now, { round: 14, enemies: 30, bossId: m.bossId, breakdown: false }).total;
      }
    } catch { return null; }
    for (const p of list) if (!known(gd, p)) t += guess(gd, p, t);                                       // 打分表里没有的人（策略送的“暴躁铁皮”）：按身板估一个
    const H = have(gd, list); let n = 0, full = 0, part = 0;
    for (const [b, k] of P.need) { const c = H.get(b)?.size || 0; n++; if (c >= k) full++; part += Math.min(1, c / k); }
    const roots = new Set(list.map((p) => gd.baseIdOf(p.id))); for (const c of P.core) { n += 1.5; if (roots.has(c)) { full += 1.5; part += 1.5; } }
    let like = 0; for (const x of roots) like += P.like.get(x) || 0;
    return Math.max(0.2, t) * (1 + P.f * ((n ? (K.齐[ph] * full + K.半 * part) / n : 0) + 0.02 * like));
  }
  const known = (gd, p) => p.id.includes('_diy') || C.tabLg(p.id) > 0 || gd.chess(p.id)?.profession === 'MEDIC' || !gd.chess(p.id)?.dmgType;
  const guess = (gd, p, t) => { const c = gd.chess(p.id), s = c?.stats || {}, up = gd.isGolden(p.id) ? 2.2 : 1.6, dps = Math.max(0.1, (s.atk || 0) * up - 300) / (s.bat || 1.6) * Math.min(2, s.blockCnt || 1); return Math.min(Math.max(1.5, 0.35 * t), dps / 260); };

  /** 收尾时：换谁上场最好。返回要做的一步 { kind:'bench'|'field', uid }，不用换就 null。换人的第二步记在 P.todo 里。 */
  function next(P, m, ps, { fielded = new Set(), benched = new Set() } = {}) {
    if (!P || !(P.need.size || P.core.size) || ps.offers?.length) return null;
    if (P.round !== m.round) { P.round = m.round; P.done = 0; P.todo = []; P.mine = new Set(); P.back = new Set(); }
    while (P.todo.length) { const a = P.todo.shift(), l = ps.find(a.uid); if (!l || (a.kind === 'field') === (l.area === 'board')) continue; if (a.kind === 'field' && ps.deployCount >= ps.deployCap) continue; return a; }
    if (P.done >= K.多换) return null;
    const gd = ps.gd || m.gd, on = C.boardChess(ps).map(([, p]) => p), off = ps.hand.filter((p) => p?.kind === 'chess' && !(P.back ??= new Set()).has(p.uid)); if (!off.length) return null; void benched;
    const roots = new Set(on.map((p) => gd.baseIdOf(p.id))), useful = off.filter((p) => { const k = gd.baseIdOf(p.id); return P.core.has(k) || bondsOf(gd, k).some((b) => P.need.has(b)); });
    if (!useful.length || (ps.deployCount >= ps.deployCap && ps.hand.every(Boolean))) return null;
    const base = worth(P, m, ps, on); if (base == null) return null; let best = null; const room = ps.deployCap - ps.deployCount;
    for (const p of useful) {
      const k = gd.baseIdOf(p.id), same = roots.has(k);
      if (room > 0) { const v = same ? null : worth(P, m, ps, [...on, p]); if (v != null && v > base && (!best || v > best.v)) best = { v, up: p }; continue; }
      for (const q of on) { if (P.mine?.has(q.uid) || P.core.has(gd.baseIdOf(q.id)) || (same && gd.baseIdOf(q.id) !== k)) continue; const v = worth(P, m, ps, on.map((x) => (x === q ? p : x))); if (v != null && v > base * K.换 && (!best || v > best.v)) best = { v, up: p, down: q }; }
    }
    if (!best && room <= 0) best = group(P, m, ps, on, useful, base); void fielded;                            // 换一个还凑不齐、要两三个一起换才齐
    if (!best) return null; P.done++;
    const l = best.list || [best]; for (const x of l) { (P.mine ??= new Set()).add(x.up.uid); if (x.down) P.back.add(x.down.uid); }      // 我换上的这回合不再动，换下的不再上
    P.todo = l.flatMap((x) => [...(x.down ? [{ kind: 'bench', uid: x.down.uid }] : []), { kind: 'field', uid: x.up.uid }]); return P.todo.shift();
  }
  /** 缺两三个人的盟约：一次换上几个，凑齐了再比划不划算。 */
  function group(P, m, ps, on, useful, base) {
    const gd = ps.gd || m.gd, O = have(gd, on); let best = null; const empty = ps.hand.filter((x) => x == null).length;
    for (const [b, n] of P.need) {
      const miss = n - (O.get(b)?.size || 0); if (miss < 2 || miss > 4) continue; const seen = new Set(), up = useful.filter((p) => { const k = gd.baseIdOf(p.id); if (!bondsOf(gd, k).includes(b) || O.get(b)?.has(k) || seen.has(k)) return false; seen.add(k); return true; }).sort((x, y) => (gd.isGolden(y.id) - gd.isGolden(x.id)) || gd.tierOf(y.id) - gd.tierOf(x.id)).slice(0, miss); if (up.length < miss) continue;
      let list = on.slice(); const pairs = [];
      for (const p of up) { let one = null; for (const q of list) { if (up.includes(q) || P.mine?.has(q.uid) || P.core.has(gd.baseIdOf(q.id)) || bondsOf(gd, q.id).some((x) => P.need.has(x) && (O.get(x)?.size || 0) <= P.need.get(x))) continue; const v = worth(P, m, ps, list.map((x) => (x === q ? p : x))); if (v != null && (!one || v > one.v)) one = { v, up: p, down: q }; } if (!one) break; pairs.push(one); list = list.map((x) => (x === one.down ? p : x)); }
      if (pairs.length === miss && empty >= 1) { const v = pairs[pairs.length - 1].v; if (v > base * K.换 && (!best || v > best.v)) best = { v, list: pairs }; }
    }
    return best;
  }

  /** 凑到哪一步了（给人看的）。 */
  function report(P, m, ps) {
    if (!P) return null; const gd = ps.gd || m.gd, on = C.boardChess(ps).map(([, p]) => p), H = have(gd, on), A = have(gd, mine(ps)), name = (id) => gd.chess(id)?.name || id, own = new Set(mine(ps).map((p) => gd.baseIdOf(p.id))), up = new Set(on.map((p) => gd.baseIdOf(p.id)));
    return { 名: P.名, 盟约: [...P.need].map(([b, n]) => ({ 名: data.bonds[b].name, 要: n, 场上: H.get(b)?.size || 0, 手上: A.get(b)?.size || 0, 层: Math.round(ps.layers?.[b] || 0) })), 人: [...P.core].map((x) => ({ 名: name(x), 有: own.has(x), 在场: up.has(x) })) };
  }
  return { attach, bias, level, next, report, K };
}
