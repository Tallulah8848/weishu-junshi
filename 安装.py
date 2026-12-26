"""把军师要用的东西装齐：Python 库、别人开源的引擎和模型、认画面用的游戏图标。

    python 安装.py
    python 安装.py --镜像 https://gh-proxy.com/ --pip源 https://pypi.tuna.tsinghua.edu.cn/simple      # GitHub / PyPI 连不上时

断了重跑一遍就行，下好的不会再下。东西都放在这个文件夹里，不动系统；不想要了把整个文件夹删掉就干净。
仓库里不放别人的代码、模型和鹰角的图，都从原来的地方取，版本写死在下面。
"""
import argparse
import concurrent.futures
import fnmatch
import hashlib
import io
import json
import os
import platform
import re
import shutil
import ssl
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import venv
import zipfile

for s in (sys.stdout, sys.stderr):
    try: s.reconfigure(encoding="utf-8", line_buffering=True)
    except (AttributeError, ValueError): pass
ROOT = os.path.dirname(os.path.abspath(__file__)); GOT = os.path.join(ROOT, "下载")
P = argparse.ArgumentParser(description="装军师要用的东西"); P.add_argument("--镜像", default="", help="GitHub 的加速前缀，比如 https://gh-proxy.com/"); P.add_argument("--pip源", default=""); P.add_argument("--只下东西", action="store_true", help="不建 .venv、不装 Python 库"); A = P.parse_args()

SP, ARK = "Stardust-minus/Stronghold-Protocol", "Archettto/alpha-ark"
V3 = "data/versions/act3autochess-v3_1_1"
SKIP = ["data/versions/act1*", "data/versions/act2*", "data/i18n/*", "data/versions/*/i18n/*"]
# (仓库, 提交, 放在哪, 要哪些, 不要哪些)
ZIPS = [
    (SP, "8c3c6696019b86a3c2340ff0382a557762913ea2", "v311/Stronghold-Protocol", ["server/*", "shared/*", "data/*", "tools/versions/*", "plugins/*", "packs/*", "schemas/*", "package.json", "LICENSE", "NOTICE.md", "THIRD-PARTY-NOTICES.md", "README.md"], SKIP),
    (ARK, "9e544c743fcc74f339f7a9cd61cbb4261a2d5eed", "alpha-ark", ["training/*", "engine/*.json", "data/*", "LICENSE", "NOTICE.md", "README.md"], []),
    (SP, "7c8cb5db69d45cacc072061166c681b0ff15254e", "alpha-ark/third_party/Stronghold-Protocol-dev", ["server/*", "shared/*", "data/*", "tools/versions/*", "plugins/*", "package.json", "LICENSE", "NOTICE.md", "THIRD-PARTY-NOTICES.md"], SKIP),
]
MODELS = f"https://github.com/{ARK}/releases/download/v0.3.2/"
SUMS = {"econ-v0.3.2": "2e51dfd217980aad5158dc97c5221c68218aa0aa0d561cb1267a8db8915aa41c", "econ-v0.3.2.json": "b64b91aad4e715c2234b2abe6691124f7758ac757077980a92ee06dbd1fc7de6",
        "placement-v0.2.0.pt": "b5784964118a66db122afc436fba0849502b654c4b9832cf8330fe92deebf162"}
FIELD = "https://github.com/Tallulah8848/weishu-junshi/releases/download/{}/field.exe"      # 快速引擎，GitHub 按 engine/ 里的源码自动编译的
ICONS = "https://raw.githubusercontent.com/ArknightsAssets/ArknightsAssets2/cn/assets/dyn/ui/autochess/[uc]autochesscommon/arts/"
at = lambda *p: os.path.join(ROOT, *"/".join(p).split("/"))


def stop(why):
    print("\n★ " + why); sys.exit(1)


def trust():
    """Windows 的根证书是用到才下载的，Python 不会自己去取，有的电脑会因此连 GitHub 都说证书不对：把 pip 自带的那份证书表也加上。"""
    c = ssl.create_default_context(); l = [at(".venv/Lib/site-packages/pip/_vendor/certifi/cacert.pem")]
    try: from pip._vendor import certifi; l.append(certifi.where())
    except ImportError: pass
    for p in l:
        if os.path.exists(p): c.load_verify_locations(p); break
    return c


def fetch(url, tries=4, must=True):
    """下载到内存。GitHub 的地址前面可以加加速前缀。must=False：下不到就返回 None。"""
    u = urllib.parse.quote(url, safe=":/?&=%"); u = A.镜像.rstrip("/") + "/" + u if A.镜像 else u; err = None
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "weishu-junshi-installer"}), timeout=60, context=trust()) as r:
                n, buf, t = int(r.headers.get("Content-Length") or 0), io.BytesIO(), time.time()
                while True:
                    b = r.read(1 << 20)
                    if not b: break
                    buf.write(b)
                    if time.time() - t > 5: t = time.time(); print(f"    {buf.tell() / 1e6:.0f}{f' / {n / 1e6:.0f}' if n else ''} MB")
                if n and buf.tell() != n: raise OSError("没下完整")
                return buf.getvalue()
        except OSError as e:
            err = e
            if getattr(e, "code", None) == 404: break
            time.sleep(1.5 * (k + 1))
    if not must: return None
    stop(f"下不动：{url}\n  {err}\n  连不上 GitHub 就加上 --镜像 https://gh-proxy.com/ 再跑一遍，下好的不会重下。")


def check():
    if platform.system() != "Windows": stop("只能在 Windows 上用。")
    if sys.version_info[:2] != (3, 12) or sys.maxsize < 2 ** 32: stop(f"要 64 位的 Python 3.12（认字的库最高只到 3.12，numpy 最低要 3.12），现在是 {platform.python_version()}。\n  到 https://www.python.org/downloads/ 装 3.12，再跑 py -3.12 安装.py")
    node = shutil.which("node"); v = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip() if node else ""; m = re.match(r"v(\d+)", v)
    if not m or int(m[1]) < 22: stop(f"要 Node.js 22 以上，{'现在是 ' + v if v else '没找到'}。到 https://nodejs.org/ 装长期支持版，装完重开这个窗口。")
    print(f"Python {platform.python_version()}，Node {v}")


def libs():
    py = at(".venv/Scripts/python.exe")
    if not os.path.exists(py): print("建 .venv"); venv.create(at(".venv"), with_pip=True)
    print("装 Python 库（第一次大约 500 MB，里面最大的是 torch）")
    if subprocess.run([py, "-m", "pip", "install", "--disable-pip-version-check", "-r", at("requirements.txt"), *(["-i", A.pip源] if A.pip源 else [])]).returncode: stop("Python 库没装上，看上面 pip 说的原因。网络不行就加 --pip源 https://pypi.tuna.tsinghua.edu.cn/simple")


def unzip(repo, sha, to, only, skip):
    mark, want = at(to, ".版本"), sha + " " + hashlib.sha256(repr((only, skip)).encode()).hexdigest()[:8]
    if os.path.exists(mark) and open(mark, encoding="utf-8").read().strip() == want: print(f"  {to} 有了"); return
    print(f"  {repo} @ {sha[:8]} → {to}"); z = zipfile.ZipFile(io.BytesIO(fetch(f"https://codeload.github.com/{repo}/zip/{sha}"))); n = 0
    for i in z.infolist():
        r = i.filename.split("/", 1)[-1]                       # 压缩包里最外面套着一层文件夹
        if i.is_dir() or not r or not any(fnmatch.fnmatch(r, p) for p in only) or any(fnmatch.fnmatch(r, p) for p in skip): continue
        if ".." in r.split("/") or r.startswith("/") or ":" in r: stop(f"压缩包里有不对劲的文件名：{r}")
        p = at(to, r); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f: f.write(z.read(i))
        n += 1
    if n < 20: stop(f"{repo} 里只取到 {n} 个文件，不对劲")
    with open(mark, "w", encoding="utf-8") as f: f.write(want)


def patch():
    """对引擎的两处小改动（都是 GPL-3.0，照样公开在这里）。"""
    p = at("v311/Stronghold-Protocol/server/match/bot.js"); s = open(p, encoding="utf-8").read(); x = "export { selfPlan as _spSelfPlan, pagerUse as _spPagerUse };"
    if x not in s:                                             # 多导出两个函数：想让军师的脑子在自带 AI 排阵之前先买东西
        with open(p, "a", encoding="utf-8", newline="\n") as f: f.write("\n// weishu-junshi: the prep preamble pieces, for an environment that lets a policy shop before the legacy layout.\n" + x + "\n")
    p = at("alpha-ark/third_party/Stronghold-Protocol-dev/server/sim/content/bosses.js"); s = open(p, encoding="utf-8").read()
    a = "{ source: by, noHitLimit: true }); b3.fx('beam', { x: d.x, y: d.y, from: d.id, to: boss.id, kind: 'droneLink' });"; b = a.replace("noHitLimit: true", "noHitLimit: false")
    if b not in s:                                             # 假想敌：胄的无人机死了扣首领 2% 血：真机里这一下也受单次 30 万的限制
        if s.count(a) != 1: stop("bosses.js 和预想的不一样，补丁打不上")
        with open(p, "w", encoding="utf-8", newline="\n") as f: f.write(s.replace(a, b))


def data():
    for k in ("bands", "bonds", "bosses", "chess", "config", "items", "stages"):
        p = at("advisor/data_v311", f"v3_1_1.{k}.json"); os.makedirs(os.path.dirname(p), exist_ok=True); shutil.copyfile(at("v311/Stronghold-Protocol", V3, k + ".json"), p)


def models():
    os.makedirs(at("alpha-ark/models"), exist_ok=True)
    for n, want in SUMS.items():
        p = at("alpha-ark/models", n); sha = lambda b: hashlib.sha256(b).hexdigest()
        if os.path.exists(p) and sha(open(p, "rb").read()) == want: print(f"  {n} 有了"); continue
        print(f"  {n}"); b = fetch(MODELS + n)
        if sha(b) != want: stop(f"{n} 的校验值对不上，没有用它")
        with open(p, "wb") as f: f.write(b)


def engine():
    """快速引擎：没有它也能用，只是站位想得慢，所以下不到不算失败。"""
    tag = open(at("engine/VERSION"), encoding="utf-8").read().strip(); p, mark = at("engine/field.exe"), at("engine/.版本")
    if os.path.exists(p) and os.path.exists(mark) and open(mark, encoding="utf-8").read().strip() == tag: print("  有了"); return
    b, s = fetch(FIELD.format(tag), must=False), fetch(FIELD.format(tag) + ".sha256", must=False)
    if not b or not s: print("  没下到。不影响使用，站位会想得慢一些；以后重跑一遍安装.py 会再试。"); return
    if hashlib.sha256(b).hexdigest() != s.decode().split()[0]: print("  校验值对不上，没有用它"); return
    with open(p, "wb") as f: f.write(b)
    with open(mark, "w", encoding="utf-8") as f: f.write(tag)


def icons():
    load = lambda k: json.load(open(at("advisor/data_v311", f"v3_1_1.{k}.json"), encoding="utf-8")).items()
    l = [(at("助手/读图_策略头像", k + ".png"), f"bandicon/{v['iconId']}.png") for k, v in load("bands")] + [(at("助手/读图_装备图标", t + ".png"), f"shopitemicon/{t}.png") for t in sorted({v["trapId"] for _, v in load("items")})]
    todo = [x for x in l if not os.path.exists(x[0])]; print(f"  要 {len(l)} 张，还差 {len(todo)} 张")
    for d in ("助手/读图_策略头像", "助手/读图_装备图标"): os.makedirs(at(d), exist_ok=True)

    def one(x):
        b = fetch(ICONS + x[1])
        if b[:4] != b"\x89PNG": stop(f"{x[1]} 不是图片")
        with open(x[0], "wb") as f: f.write(b)
    with concurrent.futures.ThreadPoolExecutor(8) as ex: list(ex.map(one, todo))


if __name__ == "__main__":
    check()
    if not A.只下东西: libs()
    print("引擎");
    for z in ZIPS: unzip(*z)
    patch(); data()
    print("快速引擎"); engine()
    print("模型"); models()
    print("图标"); icons()
    print("\n装好了。双击「打开军师.cmd」。\n第一次用先看 README 的「开局前准备一次」：有十几个干员要换技能，不换会弱很多。")
