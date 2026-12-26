#!/usr/bin/env python3
"""把 <稿件目录>/charts/*.html（可编辑源文件）用无头 Chrome 截成同名 PNG（公众号用图）。只用标准库。
用法: python3 render_charts.py <稿件目录>
每个图表 HTML 的 <head> 里要有 <meta name="chart-size" content="1080x720">（宽固定 1080；高度脚本会自己量，写多少都行）。
图里不放 logo、姓名、机构名、二维码；不用 AI 生图（会写错中文和数字）。
"""
import glob, os, pathlib, re, shutil, subprocess, sys, tempfile

CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
]


def find_chrome():
    for c in CANDIDATES:
        if os.path.exists(c):
            return c
    for n in ("google-chrome", "chromium", "chromium-browser"):
        p = shutil.which(n)
        if p:
            return p
    return None


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    d = os.path.join(os.path.abspath(sys.argv[1]), "charts")
    files = sorted(glob.glob(os.path.join(glob.escape(d), "*.html")))
    if not files:
        sys.exit("charts/ 下没有 .html 图表源文件")
    chrome = find_chrome()
    if not chrome:
        sys.exit("没找到 Chrome/Chromium/Edge，无法出图。请告诉用户，不要改用 AI 生图。")
    bad = 0
    for f in files:
        src = open(f, encoding="utf-8").read()
        m = re.search(r'name="chart-size"\s+content="(\d+)x(\d+)"', src)
        if not m:
            print("跳过（缺 chart-size）：", f)
            bad += 1
            continue
        if re.search(r'(src|href)\s*=\s*"https?:', src) or "@import" in src:
            print("跳过（图表源文件里有外链）：", f)
            bad += 1
            continue
        w, h = int(m.group(1)), int(m.group(2))
        # 先让浏览器量出内容真实高度，免得底部被裁；多留 90px 是无头 Chrome 窗口边框占掉的高度
        with tempfile.TemporaryDirectory() as td:
            t = os.path.join(td, "m.html")
            open(t, "w", encoding="utf-8").write(src.replace("</body>", "<script>document.title='H='+Math.ceil(document.body.getBoundingClientRect().height)</script></body>"))
            q = subprocess.run([chrome, "--headless=new", "--disable-gpu", "--window-size=%d,800" % w, "--dump-dom", pathlib.Path(t).as_uri()],
                               capture_output=True, text=True, timeout=60)
        g = re.search(r"<title>H=(\d+)", q.stdout)
        if g:
            h = int(g.group(1)) + 90
        out = f[:-5] + ".png"
        r = subprocess.run([chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                            "--window-size=%d,%d" % (w, h), "--screenshot=" + out, pathlib.Path(f).as_uri()],
                           capture_output=True, text=True, timeout=90)
        if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(f) - 1:
            print("已出图：", out)
        else:
            print("出图失败：", f, r.stderr[-300:])
            bad += 1
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
