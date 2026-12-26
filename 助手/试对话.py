"""对话的考卷：开局给前三名、固定玩、有风险先问、到点没答怎么办。python 试对话.py"""
import json, sys
sys.stdout.reconfigure(encoding="utf-8")
import 玩法 as W
from 对话 import Talk, say_it
mk = lambda b=None, m=(), s=(): {"盟": b or {}, "人": list(m), "策": list(s)}
T = {W.key(w): {"比": r, "莱在": a, "莱禁": z, "活": 1.0, "平活": 1.0, "齐": q, "局": 48, "想": w} for w, r, a, z, q in ((mk({"炎": 3}), .58, .5, .66, .9), (mk({"谢拉格": 3}), .9, .85, .95, .9), (mk({"萨尔贡": 3}), .8, .75, .85, .9), (mk({}, [W.IRON], ["森蚺"]), 1.1, .97, 1.25, 1.0), (mk({}, [], ["哈洛德"]), 1.0, .9, 1.1, 1.0))}
real_load = W.load; W.load = lambda f, o: T if f == "玩法强度.json" else real_load(f, o)      # 考试用固定的强度，不跟着真数据变
clock, bad = [0.0], []
def new(conf=None): return Talk(conf if conf is not None else {}, now=lambda: clock[0])
def check(what, ok, t=None):
    print("对" if ok else "★错", what)
    if not ok: bad.append(what); print("     ", t.quiz if t else "", t.lines[-3:] if t else "")
IN, OUT_ = ["阿戈尔", "叙拉古", "萨尔贡", "乌萨斯", "伊比利亚", "坚守"], ["炎", "叙拉古", "萨尔贡", "莱塔尼亚", "伊比利亚", "坚守"]
pick = lambda t: [x["字"] for x in t.quiz["选"]] if t.quiz else None

print("— 开局前三名"); t = new(); check("什么都没说：开局先给前三名，停着等", t.look("开局", 停用=IN) and t.quiz["类"] == "挑" and len(pick(t)) == 3, t); check("第一名就是平时打法（莱塔尼亚没禁）", pick(t)[0] == "复奏 · 莱塔尼亚法师队" and pick(t)[1] == "森蚺 · 大丑", t)
clock[0] += 26; check("到点没选：默认第一名", not t.look("开局") and t.now() is None and t.plan() is None, t); check("同一局不再问", not t.look("开局") and t.quiz is None, t)
t.newgame(); t.look("开局", 停用=OUT_); check("莱塔尼亚被禁的局：排名跟着变，大丑第一、没有被禁的炎", pick(t)[0] == "森蚺 · 大丑" and not any("炎" in x or "萨尔贡" in x for x in pick(t)), t); clock[0] += 26; t.look("开局"); check("到点没选：真的玩第一名大丑", t.now() and t.now()["人"] == [W.IRON] and t.bands(["复奏"])[0] == "森蚺", t)
t.newgame(); t.look("开局", 停用=IN); t.answer("2"); check("点第二个：这局玩大丑", t.now()["人"] == [W.IRON] and not t.look("开局"), t); t.newgame(); check("下一局重新挑", t.want is None and t.look("开局", 停用=IN) and t.quiz["类"] == "挑", t)
t.hear("3"); check("打字说 3 也行", t.quiz is None and t.here is not None, t); t.newgame(); t.look("开局", 停用=IN); t.hear("谢拉格"); check("挑的时候打字说别的：听你的", t.quiz is None and t.now()["盟"] == {"谢拉格": 3}, t)
t.newgame(); t.look("开局", 停用=IN); t.stick = True; t.answer("2"); check("勾了以后都玩这个：固定下来", t.fix["人"] == [W.IRON] and t.conf["固定"]["人"] == [W.IRON], t); t.newgame(); check("固定以后每局不再挑", not t.look("开局", 停用=IN) and t.quiz is None and t.now()["人"] == [W.IRON], t)
t = new(); t.look("开局", 停用=IN); clock[0] += 20; t.more(); clock[0] += 20; check("打开对话框：多等一会儿", t.look("开局") and t.quiz is not None, t)

t = new(); t.look("开局", 停用=["炎", "乌萨斯", "助力", "不屈"], 难度="极速模拟", 模式="单人"); check("极速模拟：没有森蚺和复奏，也没有卡西米尔，都不列", t.quiz and not any(k in x for x in pick(t) for k in ("大丑", "森蚺", "复奏", "卡西米尔")), t); check("第一名写着真会选的策略", pick(t)[0].split(" · ")[0] in W.BOOK.bands, t)
t.hear("大丑"); check("极速模拟里说大丑：讲清楚没有森蚺", t.quiz and "极速模拟里没有「森蚺」" in t.quiz["说"][0], t); t.answer("退回"); t.look("中途", 回合=3, 策略="伊奥莱塔·罗素", 亮着=[{"名": "奥术", "人数": 3}]); check("真实在打什么写得明明白白", t.real().startswith("策略 伊奥莱塔·罗素　莱塔尼亚法师队　亮着：奥术3"), t); print("     ", t.real())
t.hear("现在玩的是什么策略"); check("问现在玩的什么：照实说", "伊奥莱塔·罗素" in t.lines[-1][1], t); t.hear("平时打法叫什么"); check("问平时那套叫什么：说得清", "法师" in t.lines[-1][1], t)
t = new(); t.hear("以后都玩大丑"); t.hear("不玩大丑了"); check("不玩大丑了：真的不玩", t.fix is None and t.once is None and "不玩大丑" in t.lines[-1][1], t); t = new(); t.hear("炎"); t.hear("别玩炎了"); check("正问着炎的风险，说别玩炎了", t.quiz is None and t.want is None, t); t.hear("我不想玩维多利亚"); check("本来没玩的，说不玩也不会变成要玩", t.want is None and "本来就没" in t.lines[-1][1], t)
print("— 固定玩、玩别的"); c = {}; t = new(c); t.hear("以后都玩大丑"); check("以后都玩大丑", t.fix["人"] == [W.IRON] and "以后" in t.lines[-1][1], t); check("记进设置，重开还在", new(json.loads(json.dumps(c))).now()["人"] == [W.IRON])
t.hear("这把玩谢拉格"); check("固定大丑，但这把玩谢拉格", t.now()["盟"] == {"谢拉格": 3} and t.fix["人"] == [W.IRON], t); t.look("开局", 停用=IN); t.newgame(); check("下一把又回到大丑", t.now()["人"] == [W.IRON], t)
t.hear("每局都问我"); check("取消固定：每局再问", t.fix is None and c["固定"] is None and t.look("开局", 停用=IN) and t.quiz["类"] == "挑", t)
t = new(c := {}); t.hear("以后都按平时的打"); check("固定按平时的打：不问也不凑", t.fix == W.NONE and not t.look("开局", 停用=IN) and t.now() is None and not new(json.loads(json.dumps(c))).look("开局", 停用=IN), t)
t = new(); t.hear("按平时的打"); check("只说按平时的打：这把不问", not t.look("开局", 停用=IN) and t.now() is None, t); t.newgame(); check("下一把照样给前三名", t.look("开局", 停用=IN), t)
t = new(); t.hear("大丑"); check("没说以后：给个「以后都玩」的按钮", t.fix is None and t.now()["人"] == [W.IRON] and t.chips == ["以后都玩大丑"], t); t.hear(t.chips[0]); check("点那个按钮就固定", t.fix["人"] == [W.IRON], t); check("还没开局就说好的，开局不会丢", not t.look("开局", 停用=IN) and t.now()["人"] == [W.IRON], t)
for w in (mk({"炎": 3, "谢拉格": 6}), mk({"精准": 3}, [W.IRON], ["森蚺"]), mk({}, ["逻各斯"], ["复奏"]), mk({}, ["森蚺"]), mk({"叙拉古": 3}, [], ["贾维"])): check("按钮上的话自己听得懂：" + say_it(w), W.understand("玩" + say_it(w))["想"] == w)

print("— 有风险先问"); t = new(); t.hear("大丑"); check("选策略时森蚺排最前", t.bands(["复奏", "森蚺", "夕"])[0] == "森蚺"); check("给军师脑的计划点了大丑的名", t.plan()["必人"] == [W.IRON]); t.look("开局", 停用=IN)
check("森蚺被队友抢了：要问，而且要等", t.look("策略", 没了的策略=["森蚺"]) and [x["键"] for x in t.quiz["选"]] == ["退回"], t); clock[0] += 16; check("到点没回答：这局按平时的", not t.look("策略") and t.now() is None and t.plan() is None, t)
t = new(); t.hear("炎"); check("炎弱：还没开局就先问", t.quiz and t.quiz["阶段"] == "没开局" and t.quiz["到"] is None and t.want is None, t); t.answer("退回"); check("退回：没换", t.want is None and t.quiz is None, t)
t.hear("以后都玩炎谢"); t.hear("继续"); check("问完说继续，固定也记得", t.quiz is None and set(t.fix["盟"]) == {"炎", "谢拉格"}, t); check("说过继续的风险，开局不再问", not t.look("开局", 停用=IN) and t.quiz is None, t); t.newgame()
check("这局炎被禁：再问一次，等你", t.look("开局", 停用=OUT_) and "被禁" in t.quiz["说"][0] and "只凑谢拉格" in t.quiz["选"][1]["字"] and "大丑" in t.quiz["选"][0]["字"], t); t.answer("继续"); check("继续：只凑谢拉格，不再问", t.now()["盟"] == {"谢拉格": 3} and not t.look("开局") and t.plan()["必盟"] == [["谢拉格", 3]], t); check("固定的还是炎谢", set(t.fix["盟"]) == {"炎", "谢拉格"})
t.newgame(); t.look("开局", 停用=OUT_); clock[0] += 26; check("开局问了没答：退到这局的第一名", not t.look("开局") and t.now()["人"] == [W.IRON], t)
t = new(); t.hear("谢拉格"); check("谢拉格够强：直接答应", t.quiz is None and t.now()["盟"] == {"谢拉格": 3}, t); t.look("开局", 停用=IN); g = {"名": "谢拉格", "盟约": [{"名": "谢拉格", "要": 3, "场上": 0, "手上": 1, "层": 0}], "人": []}
check("第 8 回合没凑齐：先不吵你", not t.look("中途", 回合=8, 进度=g) and t.quiz is None, t); check("第 10 回合还没凑齐：问你，但不停手", not t.look("中途", 回合=10, 进度=g) and t.quiz is not None and t.quiz["默认"] == "继续", t); t.answer("退回"); check("中途退回：这局不凑了", t.plan() is None, t)
t = new(); t.hear("炎谢"); check("开局前问的没答就进了局：不会丢，按新情况再问", t.quiz["阶段"] == "没开局" and t.look("开局", 停用=OUT_) and t.quiz["类"] == "险" and "被禁" in t.quiz["说"][0], t)
t = new(); t.look("开局", 停用=OUT_); t.hear("炎"); check("开了局才说想玩炎：马上告诉你被禁了", t.quiz and t.quiz["等"] and [x["键"] for x in t.quiz["选"]] == ["退回"], t)
t = new(); t.look("中途", 停用=IN, 回合=5, 策略="复奏"); t.hear("大丑"); check("打到一半说大丑：这局来不及", t.now() is None and "来不及" in t.lines[-1][1], t); t.newgame(); check("下一局照着选大丑", t.now() and t.now()["人"] == [W.IRON], t)

print("— 听和答"); t = new(); t.hear("老八就是艾雅法拉"); t.hear("玩老八"); check("教一次外号就会", (t.want or (t.quiz or {}).get("原") or {}).get("人") == ["艾雅法拉"], t)
t = new(); t.hear("薇薇安那"); check("名字打错一个字也认得", (t.want or (t.quiz or {}).get("原") or {}).get("人") == ["薇薇安娜"], t); t.hear("什么鬼东西"); check("听不懂就说听不懂", "没听懂" in t.lines[-1][1], t)
t = new(); t.hear("玩什么好"); check("问玩什么好：给几个可以点的", len(t.chips) == 3, t); [t.hear(x) for x in t.chips]; check("那几个按钮都听得懂", not any("没听懂" in x for _, x in t.lines), t)
t = new(); t.hear("炎强不强"); check("只问强弱：不改打法", t.want is None and "六成" in t.lines[-1][1] and t.chips, t); t = new(); t.hear("玩电表倒转"); check("不会的手法老实说", "不会" in t.lines[-1][1], t)
print("全对" if not bad else f"没过 {len(bad)} 项：" + "、".join(bad)); sys.exit(len(bad))
