"""编译 src.rs，把编好的小程序（几 KB）塞进 助手_改/算得快.mjs 里那一行。
python 拼.py [哪个文件夹的 算得快.mjs，默认 助手_改]      Rust 装在 tools/rust。
"""
import base64
import os
import re
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE)); R = os.path.join(ROOT, "tools", "rust")
env = {**os.environ, "CARGO_HOME": os.path.join(R, "cargo"), "RUSTUP_HOME": os.path.join(R, "rustup")}; rustc = os.path.join(R, "cargo", "bin", "rustc.exe")
out = os.path.join(HERE, "fast.wasm")
r = subprocess.run([rustc if os.path.exists(rustc) else "rustc", "--edition", "2021", "--target", "wasm32-unknown-unknown", "-C", "opt-level=3", "-C", "target-feature=+simd128", "-C", "panic=abort", "-C", "lto=fat", "-C", "strip=symbols", "--crate-type", "cdylib", os.path.join(HERE, "src.rs"), "-o", out], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
print(r.stderr[-3000:])
if r.returncode: raise SystemExit("没编过")
b = open(out, "rb").read(); print("编好了", len(b), "字节")
f = os.path.join(ROOT, sys.argv[1] if len(sys.argv) > 1 else "助手_改", "算得快.mjs"); s = open(f, encoding="utf-8").read()
s, n = re.subn(r"const WASM = '[^']*';", lambda m: f"const WASM = '{base64.b64encode(b).decode()}';", s)
if n != 1: raise SystemExit(f"{f} 里该换的那行找到 {n} 处")
open(f, "w", encoding="utf-8", newline="\n").write(s); print("塞进", f)
