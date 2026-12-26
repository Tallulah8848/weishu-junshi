// 用军师真实的商店和干员数据，单独核对策略给动作加了多少分。
import assert from 'node:assert/strict';
import {build, PLAY} from './军师脑.mjs';
const iron = '“暴躁铁皮”';
const item = {名:'博士投影', 类:'装备'};
function bonus(o) {
  const {m, ps, warn} = build({模式:'联机', 资金:15, 回合:10, 商店等级:4, ...o});
  assert.equal(warn.length, 0, JSON.stringify(warn));
  const logits = [0];
  PLAY.bias(ps._play, m, ps, 'econ', [{act:{kind:'buy', idx:0}}], logits);
  return logits[0];
}
const mech = {策略:'森蚺', 玩法:{必人:[iron,'锏'], 急:[[iron,['博士投影']]]}, 商店:[item]};
const piece = {名:iron, 场上:true};
assert.ok(bonus({...mech,干员:[piece]}) > 0);
assert.equal(bonus({...mech,干员:[piece],回合:15}), 0);
assert.equal(bonus({...mech,干员:[{...piece,精锐:true},{名:'锏'}]}), 0);
assert.equal(bonus({...mech,干员:[{...piece,装备:[item]}]}), 0);
assert.equal(bonus({...mech,干员:[]}), 0);
const a = {名:'镜匠',场上:true}, b = {名:'镜匠'};
const io = {策略:'伊奥莱塔·罗素', 玩法:{追精锐:true}, 商店:[b]};
assert.ok(bonus({...io,干员:[a,b]}) > 0);
assert.equal(bonus({...io,干员:[a]}), 0);
assert.equal(bonus({...io,干员:[b,b]}), 0);
assert.equal(bonus({...io,干员:[a,b],策略:'复奏'}), 0);
console.log('V4 策略分支 9 项通过');
