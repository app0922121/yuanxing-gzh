#!/usr/bin/env python3
"""查选题卡：字段齐不齐、链接是不是官方且打得开、标题字数、红线词、和写过的重不重复。只用标准库。
用法: python3 check_cards.py <选题卡.md> [--ledger 选题台账.md] [--no-net]
退出码: 0 没有 ERROR；1 有 ERROR。只查得出这些，查不出链接内容和卡片说法是否一致，那一步要自己打开读。
"""
import argparse, concurrent.futures as cf, difflib, json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
FIELDS = ["栏目", "暂定标题", "读者问题", "内容切口", "为什么是现在", "原文怎么说", "三问", "一手来源", "别人写过什么", "还缺什么", "红线预检", "一句话结论"]
OFFICIAL = r"(^|\.)(hkex\.com\.hk|hkexnews\.hk|csrc\.gov\.cn|sfc\.hk|gov\.cn|gov\.hk|sse\.com\.cn|szse\.cn|bse\.cn|sec\.gov)$"


def rd(p):
    with open(p, encoding="utf-8") as h:
        return h.read()


def alive(u):
    r = subprocess.run(["curl", "-sSL", "-m", "20", "-A", "Mozilla/5.0", "-r", "0-2000", "-o", os.devnull, "-w", "%{http_code} %{url_effective}", u], capture_output=True, text=True)
    code, _, end = r.stdout.partition(" ")
    if code not in ("200", "206"):
        return "打不开（%s）" % (code or r.stderr[:60])
    if re.fullmatch(r"https?://[^/]+/?", end) and not re.fullmatch(r"https?://[^/]+/?", u):
        return "被转到了首页"


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("card"); ap.add_argument("--ledger"); ap.add_argument("--no-net", action="store_true")
    a = ap.parse_args()
    cards = re.split(r"(?m)^## (?=题\d)", re.split(r"(?m)^## 没选的", rd(a.card))[0])[1:]
    E, W = [], []
    if not cards:
        E.append("一张卡都没读到：每张卡以「## 题1 …」开头")
    words = {}
    for p in (os.path.join(HERE, "..", "assets", "wordlists.json"), os.path.expanduser("~/.claude/skills/yuanxing-gzh/assets/wordlists.json")):
        if os.path.exists(p):
            words = json.loads(rd(p)); break
    else:
        W.append("没找到红线词表（装了 yuanxing-gzh 才有），红线词这次没查")
    old = []
    if a.ledger and os.path.exists(a.ledger):
        old = [c.strip() for l in rd(a.ledger).splitlines() if l.startswith("|") for c in l.split("|")[3:4] if c.strip() and "---" not in c]
    else:
        W.append("没有台账，没查重复；自己和已写过的稿比一遍")
    urls = {}
    for c in cards:
        n = c.split("\n")[0].strip()
        F = dict((k, v.strip()) for k, v in re.findall(r"(?ms)^\*\*([^*\n]+?)\*\*[：:](.*?)(?=^\*\*[^*\n]+?\*\*[：:]|\Z)", c))
        for f in FIELDS:
            if not F.get(f):
                E.append("%s：缺「%s」" % (n, f))
        t = F.get("暂定标题", "").split("\n")[0].strip()
        if len(t) > 28:
            E.append("%s：标题 %d 字，超过 28" % (n, len(t)))
        u = re.findall(r"https?://[^\s）)｜|>\]，。；]+", F.get("一手来源", ""))
        if not u:
            E.append("%s：一手来源里没有链接" % n)
        if "已读原文" not in F.get("一手来源", ""):
            E.append("%s：一手来源没有一条写明「已读原文」" % n)
        if u and not any(re.search(OFFICIAL, x.split("/")[2]) for x in u):
            E.append("%s：没有一条官方来源" % n)
        for x in u:
            urls.setdefault(x, n)
        body = "\n".join(v for k, v in F.items() if k != "红线预检")
        for k, L in words.items():
            for w in L if isinstance(L, list) else []:
                w = w if isinstance(w, str) else w[0]
                try:
                    m = re.search(w, body)
                except re.error:
                    m = re.search(re.escape(w), body)
                if m:
                    W.append("%s：出现「%s」（%s），看上下文是不是碰红线" % (n, m.group(0), k))
        for o in old:
            if difflib.SequenceMatcher(None, t, o).ratio() > 0.55:
                W.append("%s：标题和台账里的「%s」很像，确认不是同一个题" % (n, o))
    if not a.no_net and urls:
        with cf.ThreadPoolExecutor(6) as ex:
            for (x, n), r in zip(urls.items(), ex.map(alive, urls)):
                if r:
                    E.append("%s：%s %s" % (n, x, r))
    print("%d 张卡，%d 条链接%s" % (len(cards), len(urls), "（没联网查）" if a.no_net else ""))
    for x in E: print("ERROR", x)
    for x in W: print("WARN ", x)
    print("ERROR %d，WARN %d" % (len(E), len(W)))
    return 1 if E else 0


if __name__ == "__main__":
    sys.exit(main())
