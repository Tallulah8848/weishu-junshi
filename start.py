"""打开军师。出错时把原因写进「打不开的原因.txt」。"""
import ctypes, os, runpy, sys, traceback
ROOT = os.path.dirname(os.path.abspath(__file__)); APP = os.path.join(ROOT, "助手", "app.py")
os.environ.setdefault("BAIWEI_PYTHON", os.path.join(ROOT, ".venv", "Scripts", "python.exe"))
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"; sys.dont_write_bytecode = True
for k in ("PYTHONPATH", "PYTHONHOME", "NODE_OPTIONS"): os.environ.pop(k, None)
sys.path.insert(0, os.path.dirname(APP)); sys.argv = [APP, *sys.argv[1:]]
try:
    runpy.run_path(APP, run_name="__main__")
except SystemExit:
    raise
except BaseException:
    s = traceback.format_exc()
    with open(os.path.join(ROOT, "打不开的原因.txt"), "w", encoding="utf-8-sig") as f: f.write(s)
    ctypes.windll.user32.MessageBoxW(None, "军师没打开。原因写在「打不开的原因.txt」里：\n\n" + s[-600:], "卫戍军师", 0x10)
