// 指令.mjs — 策略自带的「指令」什么时候用、用在谁身上。61 个策略里有 35 个带主动指令，其余是被动的，选了就一直生效。
// 按指令的效果写规则，不按策略名写，所以「追随者们」每回合换来的指令也会用。
//   pick(m, ps, 时机, {uid, 槽})  → null 或 { 编号, 目标:{uid}|{slot}|{row,col}|{}, 效果 }
//   时机：先（休整一开始，和每做完一步）｜换刷新（正想刷新）｜换卖（正想卖掉 uid）｜买装备（正想买第几格的装备）｜不买了（正想结束）｜收尾（人都定了，点准备之前）
//   gear(m, ps) → null 或 { item, target }：装上就销毁、换来干员的那几种特殊装备（寻呼模块、信标），网络没练过，这里替它用
import { pathToFileURL } from 'node:url';

/** 盟约型策略各靠哪个盟约：这个盟约被停用就不能选。 */
export const NEEDS = { band_yan2: 'yanShip', band_yan: 'yanShip', band_sargon: 'sargonShip', band_pepe: 'sargonShip', band_victoria: 'victoriaShip', band_harold: 'victoriaShip', band_egir: 'egirShip', band_clementia: 'egirShip', band_kazimier: 'kazimierzShip', band_mlynar: 'kazimierzShip',
  band_kjerag2: 'kjeragShip', band_kjerag: 'kjeragShip', band_siracusa: 'siracusaShip', band_bond: 'siracusaShip', band_lethania: 'lethaniaShip', band_ursus: 'ursusShip', band_iberia: 'iberiaShip' };

export async function make({ REPO, C, data, B }) {
  const BC = await import(pathToFileURL(`${REPO}/server/match/bandCommands.js`).href);
  const bb = (b) => ({ ...(b.bb || {}), ...(b.bbStr || {}) });
  const text = (gd, p) => (gd.chess(p.id)?.garrisonIds || []).map((g) => gd.garrison(g)).filter(Boolean);
  const NAME = new Map(Object.values(data.bonds).map((b) => [b.name, b.id]));
  const gold = (ps, p) => !!(ps.gd || ps.m.gd).isGolden(p.id), tier = (ps, p) => (ps.gd || ps.m.gd).tierOf(p.id);
  const bondsOf = (ps, p) => (ps.gd || ps.m.gd).chess(p.id)?.bonds || [];
  const lit = (ps, b) => !!ps.bonds?.[b]?.active;
  const litOf = (ps, p) => bondsOf(ps, p).filter((b) => lit(ps, b));
  const litAll = (ps) => Object.keys(ps.bonds || {}).filter((b) => lit(ps, b));
  const field = (ps) => C.boardChess(ps).map(([k, p]) => ({ k, p })), bench = (ps) => ps.hand.filter((p) => p?.kind === 'chess');
  const room = (ps) => ps.hand.filter((x) => x == null).length;
  const copies = (ps, p) => { const gd = ps.gd || ps.m.gd, b = gd.baseIdOf(p.id); return [...field(ps).map((x) => x.p), ...bench(ps), ...ps.temp.filter((x) => x?.kind === 'chess')].filter((x) => x !== p && !gd.isGolden(x.id) && gd.baseIdOf(x.id) === b).length; };
  /** 这个人有多能打：阶数、精锐、身上的装备，再加单打首领的伤害。 */
  const might = (ps, p) => tier(ps, p) * 10 + (gold(ps, p) ? 25 : 0) + (p.items || []).reduce((s, x) => s + 3 + 2 * ((ps.gd || ps.m.gd).item(x.id)?.tier || 1), 0) + 60 * (C.tabLg(p.id, '1000/25') || 0);
  /** 一个特质触发一次值几层（激活的盟约按 1 算，没激活的按 0.25），给东西的折成层。 */
  function worth(ps, p, ev) {
    const gd = ps.gd || ps.m.gd; let v = 0;
    for (const g of text(gd, p)) {
      if (g.eventType !== ev) continue; const d = String(g.desc || '');
      for (const m of d.matchAll(/((?:【[^】]+】)+)层数\+(\d+)/g)) for (const n of m[1].matchAll(/【([^】]+)】/g)) { const b = NAME.get(n[1]); if (b) v += (lit(ps, b) ? 1 : d.includes('已激活') ? 0 : 0.25) * +m[2]; }
      for (const m of d.matchAll(/自身(以及|及)?(身前一格干员)?(?:所属|已激活的)?盟约层数\+(\d+)/g)) v += Math.max(1, litOf(ps, p).length) * +m[3] * (m[2] ? 1.8 : 1);
      if (/自身所属盟约层数\+(\d+)/.test(d)) v += 0.2 * +RegExp.$1;
      if (/核心盟约层数\+(\d+)/.test(d)) v += +RegExp.$1 * litAll(ps).filter((b) => data.bonds[b]?.isCore).length;
      if (/层数最多的盟约层数\+(\d+)/.test(d)) v += +RegExp.$1;
      if (/整备区每名干员已激活的盟约层数\+(\d+)/.test(d)) v += +RegExp.$1 * bench(ps).reduce((s, x) => s + litOf(ps, x).length, 0);
      if (/同一行每有1名干员/.test(d)) v += 3;
      if (/每获得过一名干员/.test(d)) v += 3;
      if (/获得(一|两)(件|个|枚)/.test(d)) v += /变形同构体|重锤|小鼓|手套|之币/.test(d) ? (RegExp.$1 === '两' ? 14 : 8) : 6;
    }
    return v;
  }
  /** 战斗里叠层、但有上限的特质：上限乘激活盟约数，用来挑「提高叠层上限」给谁。 */
  const capped = (ps, p) => text(ps.gd || ps.m.gd, p).reduce((s, g) => { const m = /每场战斗至多叠加(\d+)层/.exec(String(g.desc || '')); return s + (m ? (10 + Math.min(40, +m[1])) * Math.max(1, litOf(ps, p).length) : 0); }, 0);
  const best = (l, f, min = -Infinity) => l.map((x) => [f(x), x]).filter((x) => x[0] > min).sort((a, b) => b[0] - a[0])[0]?.[1] ?? null;
  const spare = (ps) => { const w = new Set([...(ps._econLinks?.keys?.() || []), ...(ps._econLinks?.values?.() || [])]); return bench(ps).filter((p) => !gold(ps, p) && !w.has(p.uid) && !(p.items || []).length); };
  const has = (ps, bond) => ps.bonds?.[bond]?.count || 0;
  const usable = (m, bond) => { try { return m.bondPlayable ? !!m.bondPlayable(bond) : !(m.disabledBonds || []).includes(bond); } catch { return true; } };
  const price = (ps, s) => { try { return ps.priceOf(s); } catch { return 3; } };
  const shop = (ps, kind) => ps.shop.slots.map((s, i) => ({ s, i })).filter((x) => x.s && !x.s.sold && x.s.kind === kind);

  function pick(m, ps, when, o = {}) {
    const s = BC.commandSkill(ps), v = s && BC.commandView(ps); if (!s || !v || !v.usable || !v.targets.length || ps.offers?.length) return null;
    const keys = (s.buffs || []).map((b) => b.key), K = keys.find((k) => k.startsWith('skill_') && !/^skill_cost_/.test(k)), p = bb(s.buffs.find((b) => b.key === K) || {}), R = m.round, cost = v.currentCost, on = field(ps), all = [...on.map((x) => x.p), ...bench(ps)];
    const at = new Set(v.targets.map((t) => t.uid ?? (t.slot != null ? 's' + t.slot : t.row != null ? `${t.row},${t.col}` : ''))), out = (t) => ({ 编号: s.effectId, 目标: t, 效果: K, 价: cost, 说: s.desc });
    const man = (x) => (x && at.has(x.uid) ? out({ uid: x.uid }) : null), go = () => out({});
    const last = when === '收尾';
    switch (K) {
      case 'skill_gain_gold_cd_by_gold': return when === '先' ? go() : null;
      case 'skill_take_shop_char': return when === '先' && room(ps) >= (p.count || 1) && shop(ps, 'chess').length ? go() : null;
      case 'skill_gain_all_shop_char': { const l = shop(ps, 'chess'), g = l.reduce((a, x) => a + Math.min(3, price(ps, x.s)), 0) * 0.75; return when === '先' && l.length && room(ps) >= l.length && cost <= Math.max(2, g) ? go() : null; }
      case 'skill_gain_bond_char': { if (when !== '先' && when !== '不买了') return null; if (!room(ps) || !usable(m, p.bond)) return null; const n = has(ps, p.bond); return cost <= (n >= 3 ? 3 : n >= 1 || R <= 4 ? 2 : 1) ? go() : null; }
      case 'skill_trigger_garr_event': { const ev = p.event || 'SERVER_GAIN', x = best(all, (q) => worth(ps, q, ev), 0); return x && (last || (when === '先' && worth(ps, x, ev) >= 6)) && room(ps) ? man(x) : null; }
      case 'skill_garr_event_extra_exec': return last ? man(best(all, (q) => worth(ps, q, p.event || 'SERVER_PREP_FIN'), 0)) : null;
      case 'skill_act_bond_grow_garr_cnt': return last ? man(best(all, (q) => litOf(ps, q).length + (on.some((x) => x.p === q) ? 0.1 : 0), 0.5)) : null;
      case 'skill_layer_limit_grow_round': return last ? man(best(on.map((x) => x.p), (q) => capped(ps, q), 0)) : null;
      case 'skill_upgrade_char': { if (!last && when !== '先') return null; const c = on.map((x) => x.p).filter((q) => !gold(ps, q)), x = best(c, (q) => might(ps, q) - 12 * copies(ps, q)); return x && (tier(ps, x) >= 6 || (R >= 8 && tier(ps, x) >= 5) || (R >= 11 && tier(ps, x) >= 4) || R >= 13) ? man(x) : null; }
      case 'skill_copy_char_with_equip': { if (!last && when !== '先') return null; if (!room(ps)) return null; const x = best(on.map((y) => y.p), (q) => might(ps, q)); if (!x) return null; const w = (x.items || []).length; return (gold(ps, x) && tier(ps, x) >= 5 && w >= 1 && R >= 8) || (gold(ps, x) && tier(ps, x) >= 4 && R >= 11) || R >= 13 ? man(x) : null; }
      case 'skill_transform_char_up_tier': { if (!last && when !== '不买了') return null; const x = best(spare(ps).filter((q) => tier(ps, q) < 6 && !copies(ps, q)), (q) => tier(ps, q)); return man(x); }
      case 'skill_remove_gain_bond_char': {
        if (!usable(m, p.bond) || ps.funds < cost) return null; const n = has(ps, p.bond); if (n < 2 && R > 4) return null;
        if (p.in_shop) { if (when !== '换刷新' && when !== '不买了') return null; const x = best(shop(ps, 'chess').filter((y) => at.has('s' + y.i) && !((ps.gd || m.gd).chess(y.s.id)?.bonds || []).includes(p.bond)), (y) => (ps.gd || m.gd).tierOf(y.s.id)); return x && ps.funds >= cost + 2 ? out({ slot: x.i }) : null; }
        if (when !== '不买了' && !last) return null; return man(best(spare(ps).filter((q) => !bondsOf(ps, q).includes(p.bond) && !copies(ps, q)), (q) => tier(ps, q), 1)); }
      case 'skill_sell_char_bond_layer': {
        const n = litAll(ps).length; if (when === '换卖' && o.uid && at.has(o.uid)) return n ? out({ uid: o.uid }) : null;
        if ((!last && when !== '不买了') || n < 2) return null; const x = best(spare(ps).filter((q) => !copies(ps, q)), (q) => tier(ps, q)); if (x) return last ? man(x) : null;
        if (!last && room(ps)) { const y = best(shop(ps, 'chess').filter((z) => price(ps, z.s) <= ps.funds), (z) => (ps.gd || m.gd).tierOf(z.s.id)); if (y) return { 买: y.i }; } return null; }
      case 'skill_next_equip_buy_discount': return when === '买装备' && o.槽 != null && price(ps, ps.shop.slots[o.槽]) > 0 ? go() : null;
      case 'skill_refresh_shop_high_tier': return when === '换刷新' && ps.shop.level < 6 && !(ps.shop.freeRefreshes > 0) ? go() : null;
      case 'skill_refresh_shop_bond_char': return when === '换刷新' && !(ps.shop.freeRefreshes > 0) && usable(m, p.bond) && (has(ps, p.bond) >= 2 || R <= 3) ? go() : null;
      case 'skill_refresh_shop_board_char': return when === '换刷新' && ps.funds >= cost + 3 && ((R >= 9 && on.filter((x) => !gold(ps, x.p) && tier(ps, x.p) >= 4 && copies(ps, x.p) >= 1).length >= 1) || R >= 12) ? go() : null;
      case 'skill_change_shop_equip': return when === '换刷新' || when === '不买了' ? (ps.funds >= 1 ? go() : null) : null;
      case 'skill_transform_char_same_tier': { if (when !== '换刷新' && when !== '不买了') return null; if (ps.funds < 2) return null; const x = best(shop(ps, 'chess').filter((y) => at.has('s' + y.i)), (y) => (ps.gd || m.gd).tierOf(y.s.id)); return x ? out({ slot: x.i }) : null; }
      case 'skill_mark_shop_equip_tag': { if (!last || ps.funds < cost) return null; const gd = ps.gd || m.gd, free = on.filter((x) => (x.p.items || []).length < 2).length, x = best(shop(ps, 'item').filter((y) => at.has('s' + y.i)), (y) => (B.faItemMods(gd.item(y.s.id)) ? 10 : 1) * (gd.item(y.s.id)?.tier || 1)); return x && free >= 2 ? out({ slot: x.i }) : null; }
      case 'skill_mark_char_inst_tag': {
        if (!last || ps.funds < cost) return null; const l = on.map((x) => x.p);
        if (p.cond === 'gold') return man(best(l.filter((q) => !gold(ps, q)), (q) => might(ps, q)));
        if (p.tag === 'eff_band22') { const r = bench(ps).slice(-1)[0], x = r && best(l, (q) => -might(ps, q)); return r && x && might(ps, r) > might(ps, x) + 5 ? man(x) : null; }
        return man(best(l, (q) => might(ps, q))); }
      case 'skill_mark_pos_grow_use_cnt': case 'skill_add_pos_effect_enemy': {
        const box = K === 'skill_add_pos_effect_enemy'; if (box ? when !== '先' || ps.funds < cost || R > 12 : !last) return null;
        const n = new Map(); try { for (const r of B.fieldModel(m, ps).routes || []) if (!r.fly || box) for (const k of r.tiles || []) n.set(k, (n.get(k) || 0) + (r.n || 1)); } catch { /* 没有路线就只看位置 */ }
        const me = on.map((x) => x.k.split(',').map(Number)), near = (r, c) => me.filter(([a, b]) => Math.abs(a - r) + Math.abs(b - c) <= 2).length;
        const x = best(v.targets.filter((t) => Number.isInteger(t.row)), (t) => { const w = n.get(`${t.row},${t.col}`) || 0; return box ? (w ? -5 - w : 0) - 0.1 * t.col - 0.3 * near(t.row, t.col) : (w ? 3 + Math.min(4, w / 6) : -9) + near(t.row, t.col); });
        return x && (box ? !(n.get(`${x.row},${x.col}`) > 0) : n.get(`${x.row},${x.col}`) > 0) ? out({ row: x.row, col: x.col }) : null; }
      case 'skill_drop_hp_to_low_gain_coin': { if (when !== '先') return null; const low = Math.min(...m.alivePlayers().filter((q) => q !== ps).map((q) => q.lp)); return Number.isFinite(low) && ps.lp - low >= 3 && ps.lp - low <= 11 && low >= 12 ? go() : null; }
      default: return null;
    }
  }
  /** 收尾才用、又要花钱的指令：先把钱留出来，不让网络花光。 */
  const save = (m, ps) => { const s = BC.commandSkill(ps), v = s && BC.commandView(ps); if (!v?.usable || !v.currentCost || m.round < 4) return 0; return (s.buffs || []).some((b) => b.key === 'skill_mark_shop_equip_tag' || b.key === 'skill_mark_char_inst_tag') ? v.currentCost : 0; };
  /** 真的用掉。 */
  const use = (ps, c) => { try { return C.okR(ps.useCommand(c.编号, c.目标)); } catch { return false; } };
  const cards = (ps) => (typeof ps.itemCards === 'function' ? ps.itemCards() : [...ps.temp, ...ps.hand]).filter((x) => x?.kind === 'item');
  function gear(m, ps) {
    const gd = ps.gd || m.gd; if (ps.offers?.length || !room(ps)) return null;
    for (const it of cards(ps)) { const n = gd.item(it.id)?.name; if (n !== '寻呼模块' && n !== '信标') continue;
      const l = [...field(ps).map((x) => x.p), ...bench(ps)].filter((p) => ps.gd.equipSlots ? (p.items || []).length < gd.equipSlots(p.id) : (p.items || []).length < 2);
      const x = n === '寻呼模块' ? best(l, (p) => 3 * (ps.bonds?.[bondsOf(ps, p)[0]]?.count || 0) + tier(ps, p)) : best(spare(ps).filter((p) => !copies(ps, p)), (p) => tier(ps, p), 1);
      if (x) return { item: it.uid, target: x.uid }; }
    return null;
  }
  /** 「更换指令」：两三张里挑一张（追随者们、投机骰子）。按下面这个次序，越靠前越先拿。 */
  const LIKE = ['skill_sell_char_bond_layer', 'skill_act_bond_grow_garr_cnt', 'skill_upgrade_char', 'skill_copy_char_with_equip', 'promote_char_extra_award', 'skill_garr_event_extra_exec', 'skill_gain_gold_cd_by_gold', 'skill_take_shop_char', 'skill_trigger_garr_event', 'skill_refresh_shop_high_tier', 'skill_transform_char_up_tier', 'promote_equip_extra_award', 'skill_change_shop_equip', 'skill_layer_limit_grow_round', 'skill_gain_bond_char', 'skill_mark_char_inst_tag', 'skill_next_equip_buy_discount'];
  function draft(ps, ids) { const rows = BC.skillRows(ps), sc = ids.map((id) => { const r = rows.find((x) => x.effectId === id), i = Math.min(...(r?.buffs || []).map((b) => LIKE.indexOf(b.key)).filter((x) => x >= 0), 90); return r ? 100 - i : 0; }); return sc.indexOf(Math.max(...sc)); }
  return { pick, use, gear, draft, save, BC };
}
