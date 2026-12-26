"""联机终极模拟全队通关率。只使用已结束休整期的数据。"""
import json
import math
from pathlib import Path

try:
    TABLE = json.loads(Path(__file__).with_name("通关预测.json").read_text("utf8"))["回合"]
except (OSError, ValueError, KeyError):
    TABLE = {}

def snapshot(s):
    active = {x["名"] for x in s.get("激活") or []}
    layers = sum(v.get("层数") or 0 for k,v in (s.get("盟约") or {}).items() if k in active)
    return s.get("目标生命"), s.get("商店等级"), layers if active else None

def predict(d, n, previous):
    if d.get("模式") != "联机" or d.get("难度") != "终极模拟":
        return ""
    row = TABLE.get(str(n))
    if not row or not previous and n != 1:
        return ""
    values = previous or (0,0,0)
    if n > 1 and any(x is None for x in values):
        return ""
    z = [max(-3,min(3,(v-m)/s)) for v,m,s in zip(values,row["中心"],row["尺度"])]
    a,*b = row["系数"]
    percent = round(100/(1+math.exp(-a-sum(x*y for x,y in zip(z,b)))))
    return f"模拟通关率 {max(1,min(percent,99))}%"
