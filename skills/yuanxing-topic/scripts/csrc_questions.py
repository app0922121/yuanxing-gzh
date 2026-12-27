#!/usr/bin/env python3
"""取证监会「境外发行上市备案补充材料要求公示」，拆成「哪家公司被问了什么」，再按主题数公司数。只用标准库。
用法: python3 csrc_questions.py <输出目录> [--weeks 52] [--find 正则] [--company 公司简称]
产出: 监管在问什么.md（主题排行＋最近一期原文）  questions.json（每条问题：公司、日期、原文、链接）  来源存档/（原始 Word）
退出码: 0 全部取到且家数对得上；3 有期数没取到、没拆开或家数对不上（表里逐期写明）；2 列表页打不开。
注意: 主题按关键词归类，一条问题可以算进几个主题；数的是「被问到的公司」，不是「有问题的公司」。
"""
import argparse, concurrent.futures as cf, datetime as dt, html, io, json, os, re, shutil, subprocess, sys, time, urllib.parse, urllib.request, zipfile

B = "https://www.csrc.gov.cn"
HERE = os.path.dirname(os.path.abspath(__file__))


def get(u):
    for i, w in enumerate((0, 2, 5)):
        time.sleep(w)
        try:
            q = urllib.request.Request(urllib.parse.quote(u, safe=":/%?=&"), headers={"User-Agent": "Mozilla/5.0"})
            return urllib.request.urlopen(q, timeout=20).read()
        except Exception as e:
            if i == 2 or "CERTIFICATE" in str(e):
                raise


def text_of(path):
    if path.endswith(".docx"):
        x = zipfile.ZipFile(path).read("word/document.xml").decode("utf-8")
        return ["".join(html.unescape(t) for t in re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", re.sub(r"<w:(?:br|cr|tab)\b[^>]*/>", "<w:t>\n</w:t>", p))).strip() for p in re.findall(r"<w:p[ >].*?</w:p>", x, re.S)]
    if not shutil.which("textutil"):
        raise RuntimeError("旧版 Word／WPS 文件，本机没有 textutil，拆不开")
    r = subprocess.run(["textutil", "-convert", "txt", "-stdout", path], capture_output=True, text=True, timeout=30)
    return [l.strip(" \t•\u200f\u200e") for l in r.stdout.splitlines()]


ASK = re.compile(r"^(请你公司|请公司|请发行人|请对以下|请就以下|请补充)")
NUM = re.compile(r"^([一二三四五六七八九十]+、|[（(]?\d+[）).、．]|[①-⑳]|[（(][一二三四五六七八九十]+[）)]|第[一二三四五六七八九十]+[，、])")


def split(lines):
    """→ (公示写明的家数, [(公司, [问题…])…])。公司名＝短、没有句末标点、下一段是「请…」或编号问题"""
    # 公司名常粘在上一段末尾，用换行、全角空格或连续空格隔开
    L = [x.strip() for l in lines for x in re.split(r"\n|\u3000+|[ \u00a0]{2,}", re.sub(r"[\u200b-\u200f\u2060\ufeff\t•]", "", l)) if x.strip()]
    m = re.search(r"对\s*(\d+)\s*家", "".join(L[:8]))
    out = []
    for i, l in enumerate(L):
        nxt = L[i + 1] if i + 1 < len(L) else ""
        name = re.sub(r"^(\d+[.、．]|[（(]?[一二三四五六七八九十]+[）)、])\s*|[（(][^）)]*(备案|秘交)[^）)]*[）)]|[：:]$", "", l).strip()
        if (len(name) <= 30 and not re.search(r"[。；;：:？?，,]|补充材料要求|意见|情况|事项|^(请|20\d\d|[（(])", name) and (ASK.match(nxt) or NUM.match(nxt))):
            out.append((name, []))
        elif out and not (re.search(r"以下(事项|问题)", l) and len(l) < 60):
            q = out[-1][1]
            if q and not NUM.match(l) and not re.search(r"[。；;]$", q[-1]):  # 一句话被换行切开的，接回去
                q[-1] += l
            elif not re.search(r"^(请律师.*|明确的)?法律意见[：:]$|^明确的法律意见", l):
                q.append(l)
    return int(m.group(1)) if m else None, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out"); ap.add_argument("--weeks", type=int, default=52); ap.add_argument("--find"); ap.add_argument("--company")
    a = ap.parse_args()
    arch = os.path.join(a.out, "来源存档", "证监会补充材料要求"); os.makedirs(arch, exist_ok=True)
    since = (dt.date.today() - dt.timedelta(weeks=a.weeks)).isoformat()
    L = []
    try:
        for p in range(1, 12):
            s = get(B + "/csrc/c100098/common_list%s.shtml" % ("" if p == 1 else "_%d" % p)).decode("utf-8")
            r = re.findall(r'href="(/csrc/c100098/c\d+/content\.shtml)"[^>]*>\s*(.*?)\s*</a>.*?(\d{4}-\d\d-\d\d)', s, re.S)
            L += r
            if not r or r[-1][2] < since:
                break
    except Exception as e:
        print("列表页打不开：%s" % e); return 2
    if not L:
        print("列表页结构变了，一期都没读到"); return 2
    L = [x for x in dict.fromkeys(L) if x[2] >= since and "补充材料要求" in x[1]]

    def one(x):
        u, t, d = x
        row = {"date": d, "title": re.sub(r"<[^>]+>|\s", "", t), "url": B + u}
        try:
            old = [f for f in os.listdir(arch) if f.startswith(d + "-" + u.split("/")[3])]
            if old:
                path = os.path.join(arch, old[0])
            else:
                s = get(B + u).decode("utf-8")
                f = re.findall(r'href="([^"]*files/[^"]+)"', s)
                if not f:
                    raise RuntimeError("页面没有附件")
                b = get(B + u.rsplit("/", 1)[0] + "/" + html.unescape(f[0]))
                if b[:2] not in (b"PK", b"\xd0\xcf"):  # 路径不对时官网返回首页而且状态码是 200
                    raise RuntimeError("下到的不是 Word 文件")
                path = os.path.join(arch, d + "-" + u.split("/")[3] + os.path.splitext(f[0])[1])
                with open(path, "wb") as h:
                    h.write(b)
            row["said"], row["co"] = split(text_of(path))
            if row["said"] != len(row["co"]):
                row["err"] = "公示写 %s 家，拆出 %d 家，请打开原文核" % (row["said"], len(row["co"]))
            elif any(not q for _, q in row["co"]):
                row["err"] = "有公司没拆出问题，请打开原文核"
        except Exception as e:
            row["err"] = "没取到：%s" % e
        return row
    with cf.ThreadPoolExecutor(4) as ex:
        rows = list(ex.map(one, L))
    rows.sort(key=lambda r: r["date"], reverse=True)
    Q = [{"date": r["date"], "company": c, "q": q, "url": r["url"]} for r in rows for c, qs in r.get("co", []) for q in qs]
    with open(os.path.join(a.out, "questions.json"), "w") as h:
        json.dump(Q, h, ensure_ascii=False, indent=1)
    if a.find or a.company:
        hit = [q for q in Q if re.search(a.find or "", q["q"]) and re.search(a.company or "", q["company"])]
        lines = ["- %s｜%s｜%s｜%s" % (q["date"], q["company"], q["q"], q["url"]) for q in hit]
        f = os.path.join(a.out, "查询-%s.md" % re.sub(r"[^\w]+", "_", (a.company or "") + (a.find or ""))[:40])
        with open(f, "w") as h:
            h.write("\n".join(lines) + "\n")
        print("\n".join(lines[:None if a.company else 10]) + ("\n……只列最近 10 条，全部在 %s" % f if len(lines) > 10 and not a.company else ""))
        if a.company and not hit:
            print("这 %d 周的公示里没找到「%s」。可能用了别的简称，也可能公示更早，不能写成「没被问过」" % (a.weeks, a.company))
        elif a.find:
            print("\n（只数到写着这几个字的。换个说法就漏，下结论前把同义写法用 | 连上再数）")
        print("\n合计 %d 家公司、%d 条问题；全部 %d 家（%s 至 %s 公示，没取全 %d 期）" % (len({q["company"] for q in hit}), len(hit),
              len({q["company"] for q in Q}), min(q["date"] for q in Q), max(q["date"] for q in Q), sum("err" in r for r in rows)))
        return 0
    with open(os.path.join(HERE, "..", "assets", "themes.json")) as h:
        themes = json.load(h)["themes"]
    allc = {q["company"] for q in Q}
    dates = [r["date"] for r in rows if r.get("co")]
    cut = (dt.date.today() - dt.timedelta(weeks=8)).isoformat()
    newc = {q["company"] for q in Q if q["date"] >= cut}
    m = ["# 监管在问什么（证监会境外上市备案补充材料要求）", "",
         "- 范围：%s 至 %s 公示的 %d 期，%d 家公司（同一家重复公示只算一家）" % (min(dates or ["—"]), max(dates or ["—"]), len(dates), len(allc)),
         "- 口径：按关键词归类，一条问题可算进几个主题；数的是被问到的公司，**不等于这些公司有问题**；不是全部申请人",
         "- 排前面的多半是逐家都问的套话；好题常在**只问了少数几家、点名具体情形**的追问里", "",
         "| 主题 | 全期几家 | 占比 | 近 8 周几家（共 %d 家） | 最近两家 |" % len(newc), "|---|---|---|---|---|"]
    T = []
    for name, pat in themes.items():
        hit = [q for q in Q if re.search(pat, q["q"])]
        c = list(dict.fromkeys(q["company"] for q in hit))
        T.append((len(c), name, len({q["company"] for q in hit if q["date"] >= cut}), c[:2]))
    for n, name, k, ex2 in sorted(T, reverse=True):
        m.append("| %s | %d | %d%% | %d | %s |" % (name, n, round(100 * n / max(1, len(allc))), k, "、".join(ex2)))
    left = [q for q in Q if not any(re.search(p, q["q"]) for p in themes.values())]
    m += ["", "没归进任何主题的问题 %d 条（共 %d 条）。最近几条，常有新问法：" % (len(left), len(Q)), ""] + ["- %s %s：%s" % (q["date"], q["company"], q["q"][:120]) for q in left[:8]]
    if rows and rows[0].get("co"):
        m += ["", "## 最近一期原文：%s" % rows[0]["title"], "", rows[0]["url"], ""]
        for c, qs in rows[0]["co"]:
            m += ["**%s**" % c, ""] + ["- " + q for q in qs] + [""]
    bad = [r for r in rows if r.get("err")]
    if bad:
        m += ["## 没取全的期数", ""] + ["- %s：%s %s" % (r["date"], r["err"], r["url"]) for r in bad]
    with open(os.path.join(a.out, "监管在问什么.md"), "w") as h:
        h.write("\n".join(m) + "\n")
    print("%d 期，%d 家，%d 条问题；没取全 %d 期 → %s/监管在问什么.md" % (len(rows), len(allc), len(Q), len(bad), a.out))
    return 3 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
