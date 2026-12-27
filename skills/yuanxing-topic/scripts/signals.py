#!/usr/bin/env python3
"""一条命令取齐本周选题线索，全部是官方公开页面，不登录、不要密钥。只用标准库。
用法: python3 signals.py <输出目录> [--weeks 52] [--days 45] [--no-filings]
产出: 本周线索.md（规则变化、纪律行动、证监会要闻、新递表公司、监管问得最多的）  监管在问什么.md  questions.json  来源存档/
退出码: 0 全取到；3 有几路没取全（文首写明哪几路）。没取到写「未获取」，不当成「没有新变化」。
"""
import argparse, concurrent.futures as cf, datetime as dt, email.utils, html, json, os, re, subprocess, sys, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import csrc_questions as cq

HK = "https://www.hkex.com.hk"
RULE = "https://en-rules.hkex.com.hk"
MON = {m: i + 1 for i, m in enumerate("一月 二月 三月 四月 五月 六月 七月 八月 九月 十月 十一月 十二月".split())}


def plain(s):
    s = re.sub(r"<(script|style)\b.*?</\1>", "", s, flags=re.S)
    return re.sub(r"\s*\n\s*", "\n", html.unescape(re.sub(r"<[^>]+>", "\n", s)))


def page(u):
    try:
        return cq.get(u).decode("utf-8", "replace")
    except urllib.error.URLError as e:
        if "CERTIFICATE" not in str(e):
            raise
        # 港交所规则站少发一张中间证书，Python 验不过；curl 用系统证书库照常校验
        r = subprocess.run(["curl", "-sSfL", "-m", "25", "-A", "Mozilla/5.0", u], capture_output=True)
        if r.returncode:
            raise RuntimeError(r.stderr.decode("utf-8", "replace")[:200])
        return r.stdout.decode("utf-8", "replace")


def rss(u, since):
    out, items = [], re.findall(r"<item\b.*?</item>", page(u), re.S)
    if not items:
        raise RuntimeError("RSS 里一条都没有，可能改版")
    for i in items:
        f = lambda t: html.unescape((re.findall(r"<%s\b[^>]*>(.*?)</%s>" % (t, t), i, re.S) or [""])[0]).replace("<![CDATA[", "").replace("]]>", "").strip()
        d = email.utils.parsedate_to_datetime(f("pubDate")).date()
        if d >= since:
            out.append((d.isoformat(), re.sub(r"\s+", " ", f("title")), f("link")))
    return out


def hk_reg(since):
    r = rss(HK + "/Services/RSS-Feeds/regulatory-announcements?sc_lang=zh-HK", since)
    keep = [x for x in r if "取消上市地位" not in x[1]]
    note = ["- 官方只给最近 %d 条，最早到 %s，更早的没取到" % (len(r), min(x[0] for x in r))] if len(r) >= 50 else []
    return ["- %s｜%s｜%s" % x for x in keep] + note + ["- 另有「取消上市地位」通告 %d 条，没有逐条列" % (len(r) - len(keep))]


def sfc(since):
    return ["- %s｜%s｜%s" % x for x in rss("https://www.sfc.hk/TC/RSS-Feeds/Press-releases", since)]


def consult(since):
    """市场咨询：列近 15 个月开始的，标出有没有总结"""
    s = page(HK + "/News/Market-Consultations?sc_lang=zh-HK")
    old = dt.date.today() - dt.timedelta(days=460)
    out = []
    for b in s.split('class="whats_on_tdy_row"')[1:]:
        m = re.search(r"<div>(\d{1,2})</div></div><div>(\S+月) (20\d\d)</div>", b)
        t = re.search(r'whats_on_tdy_text_2"><a href="([^"]+)" title="([^"]+)"', b)
        if not (m and t):
            continue
        d = dt.date(int(m[3]), MON[m[2]], int(m[1]))
        if d < old:
            continue
        docs = [(html.unescape(n), HK + h if h[0] == "/" else h) for h, n in re.findall(r'<a href="([^"]+)" title="([^"]+)"\s+target="_blank">[^<]*<span', b)]
        if not docs:
            raise RuntimeError("咨询页的文件列表读不出来，不能判断有没有总结")
        out.append("- %s｜%s｜%s｜%s" % (d, html.unescape(t[2]), "已有总结" if any("總結" in n for n, _ in docs) else "**还没有总结，不是现行规则**", "；".join("%s %s" % x for x in docs)))
    if not out:
        raise RuntimeError("咨询页结构变了，一条都没读到")
    return out


def rules(since):
    s = page(RULE + "/rulebook/amendments-main-board-listing-rules")
    no = sorted({int(x) for x in re.findall(r'href="/rulebook/update-no-(\d+)"', s)}, reverse=True)[:3]
    if not no:
        raise RuntimeError("修订页结构变了")
    out = []
    for n in no:
        u = "%s/rulebook/update-no-%d" % (RULE, n)
        t = plain(page(u)); t = t[t.rfind("Update No. %d" % n):]
        t = re.split(r"\n(?:‹|›|Text\b|Clean\b|Attachment|Back to top|Print\b|Download|Alert|Contact|Career|Copyright)", t)[0]
        out += ["### 主板规则修订 No. %d" % n, u, "", "> " + re.sub(r"\n+", " ", t)[:2800], ""]
    return out


def csrc_news(since):
    """证监会要闻，只留和上市、境外、处罚有关的"""
    d = json.loads(page(cq.B + "/searchList/a1a078ee0bc54721ab6b148884c784a8?_isAgg=true&_isJson=true&_pageSize=50&_template=index&page=1"))["data"]["results"]
    if not d:
        raise RuntimeError("要闻一条都没读到")
    R = [(x["publishedTimeStr"][:10], x["title"], x["url"]) for x in d]
    if max(R)[0] < (dt.date.today() - dt.timedelta(days=30)).isoformat():
        raise RuntimeError("最新一条是 %s，接口可能换了" % max(R)[0])
    return ["- %s｜%s｜%s" % (t, n, ("https:" + u if u.startswith("//") else cq.B + u if u[0] == "/" else u)) for t, n, u in R
            if t >= since.isoformat() and re.search("上市|境外|跨境|发行|香港|H股|A股|处罚|违法|信息披露|公司治理|征求意见|规定|办法|指引", n)] or ["- 这段时间没有相关的"]


def filings(out):
    p = os.path.expanduser("~/.claude/skills/yuanxing-gzh/scripts/fetch_week.py")
    if not os.path.exists(p):
        raise RuntimeError("没装 yuanxing-gzh，取不了递表清单")
    d = os.path.join(out, "周数据"); os.makedirs(d, exist_ok=True)
    t = dt.date.today(); a = t - dt.timedelta(days=28)
    r = subprocess.run([sys.executable, p, d, "--from", a.isoformat(), "--to", t.isoformat()], capture_output=True, text=True, timeout=150)
    f = os.path.join(d, "周数据.md")
    if not os.path.exists(f):
        raise RuntimeError((r.stdout + r.stderr)[-200:])
    with open(f) as h:
        L = h.read().split("\n## 来源")[0].splitlines()
    return [l for l in L if not l.startswith("# ")] + (["", "（有几项未获取，见上）"] if r.returncode else [])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out"); ap.add_argument("--weeks", type=int, default=52); ap.add_argument("--days", type=int, default=45)
    ap.add_argument("--no-filings", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    today = dt.date.today(); since = today - dt.timedelta(days=a.days)
    jobs = {"规则改了什么（主板上市规则最近 3 次修订）": lambda: rules(since), "正在咨询、刚有总结的（港交所）": lambda: consult(since),
            "港交所监管通讯（近半年）": lambda: hk_reg(today - dt.timedelta(days=183)), "香港证监会新闻稿（近 %d 天）" % a.days: lambda: sfc(since),
            "中国证监会要闻（近 %d 天）" % a.days: lambda: csrc_news(since)}
    if not a.no_filings:
        jobs["近 4 周新递表、聆讯、新上市（栏目 A 用；写周报要按周另取）"] = lambda: filings(a.out)
    res, bad = {}, []
    with cf.ThreadPoolExecutor(6) as ex:
        ask = ex.submit(subprocess.run, [sys.executable, os.path.join(HERE, "csrc_questions.py"), a.out, "--weeks", str(a.weeks)], capture_output=True, text=True)
        fs = {k: ex.submit(f) for k, f in jobs.items()}
        for k, f in fs.items():
            try:
                res[k] = f.result()
            except Exception as e:
                res[k] = ["**未获取**：%s。这不等于没有新变化，请手工打开看。" % e]; bad.append(k)
        r = ask.result()
    for k, v in res.items():  # 递表那一路自己写了「未获取」的，也要报到文首
        if k not in bad and any("未获取" in l and "美股" not in l for l in v):
            bad.append(k.split("（")[0] + "（有几项未获取，见该节）")
    p = os.path.join(a.out, "监管在问什么.md")
    if r.returncode in (0, 3) and os.path.exists(p):
        with open(p) as h:
            q = h.read().split("\n## 没取全的期数")[0].splitlines()[2:]
        if r.returncode:
            bad.append("证监会补充材料要求（个别期数，见 监管在问什么.md 末尾）")
    else:
        q = ["**未获取**：%s" % (r.stdout + r.stderr)[-200:]]; bad.append("证监会补充材料要求")
    m = ["# 本周线索（%s 取）" % today, "", "没取全：" + ("；".join(bad) if bad else "无"), "",
         "这里只有官方原文线索，不是选题。写进选题前要打开原文读一遍。", ""]
    m += ["## 监管在问什么（中国证监会，境外上市备案）", ""] + q + [""]
    for k, v in res.items():
        m += ["## " + k, ""] + v + [""]
    with open(os.path.join(a.out, "本周线索.md"), "w") as h:
        h.write("\n".join(m) + "\n")
    print("没取全：%s\n→ %s/本周线索.md" % ("；".join(bad) if bad else "无", a.out))
    return 3 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
