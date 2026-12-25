// 敌人表.mjs — 官方 2026-12-23 20:30 平衡补丁后的「终极模拟」敌人倍率，盖在网页复刻版（还是补丁前的数）上面。
// 数值来自 alpha-ark/training/econ/full/enemy_buffs_multi_abyss.json（上游作者按客户端解包整理）。
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const FILE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', 'alpha-ark', 'training', 'econ', 'full', 'enemy_buffs_multi_abyss.json');
const MODE = 'mode_multi_abyss', round6 = (x) => +x.toFixed(6);

/** 每回合 {atk, hp, speed, aspdAdd, supplyHp, excludeEffect}，格式跟 config.modes[…].enemyScale 一样。 */
export function abyssScale(effects) {
  const j = JSON.parse(readFileSync(FILE, 'utf8')), out = {};
  for (const [r, ids] of Object.entries(j.rounds)) {
    let hp = 1, atk = 1, speed = 1, aspd = 0, supply = 1;
    for (const id of ids) for (const b of (j.effects?.[id] || effects[id]).buffs) {
      const v = b.bb || {}, off = b.bbStr?.enemy_exclude || '';
      if (b.key === 'enemy_attribute_mul') { hp *= v.max_hp ?? 1; atk *= v.atk ?? 1; if (v.max_hp && /enemy_1196_msfyin/.test(off)) supply *= v.max_hp; }
      else if (b.key === 'enemy_attribute_add') aspd += v.attack_speed ?? 0;
      else if (b.key === 'env_gbuff_new' && b.bbStr?.key === 'enemy_move_speed_mul') speed += v.move_speed ?? 0;
      else throw new Error(`敌人表：不认识的增益 ${id} ${b.key}`);
    }
    out[r] = { atk: round6(atk), hp: round6(hp), speed: round6(speed), aspdAdd: aspd, excludeEffect: 'aceffect_enemy_7', ...(supply !== 1 ? { supplyHp: round6(supply) } : {}) };
  }
  return out;
}
/** 把联机终极的表换成补丁后的。data = 复刻版 loadData() 的结果（要有 config 和 effects）。 */
export function patchAbyss(data) {
  const swap = (o, k, v) => Object.freeze(Object.create(Object.getPrototypeOf(o), { ...Object.getOwnPropertyDescriptors(o), [k]: { value: v, enumerable: true } }));    // 原数据是锁住的，换一层壳
  const mode = data.config.modes[MODE];
  return swap(data, 'config', swap(data.config, 'modes', swap(data.config.modes, MODE, swap(mode, 'enemyScale', Object.freeze(abyssScale(data.effects))))));
}
