"""战报网页 → 手机上能直接看的一张长图。python 战报长图.py 战报.html [出.png]
用本机的 Edge 在后台画（没有窗口，不抢焦点，不联网）。"""
import os
import subprocess
import sys
import tempfile

import cv2
import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
EDGE = next((p for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe") if os.path.exists(p)), None)


def shot(html, png=None, wide=760, tall=9000, scale=1.4):
    png = png or os.path.splitext(html)[0] + ".png"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        a = os.path.join(t, "a.png")
        subprocess.run([EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run", "--disable-extensions", f"--user-data-dir={t}\\u", f"--force-device-scale-factor={scale}", f"--window-size={wide},{tall}",
                        f"--screenshot={a}", "file:///" + os.path.abspath(html).replace("\\", "/")], timeout=60, capture_output=True, creationflags=0x08000000)
        im = cv2.imdecode(np.fromfile(a, np.uint8), 1)
    busy = np.where(np.abs(im.astype(int) - im[-1, 2].astype(int)).max(axis=(1, 2)) > 12)[0]      # 底下一大片空白裁掉
    im = im[:min(len(im), int(busy[-1]) + 40)]; cv2.imencode(".png", im, [cv2.IMWRITE_PNG_COMPRESSION, 7])[1].tofile(png); return png, im.shape


if __name__ == "__main__":
    print(*shot(*sys.argv[1:3]))
