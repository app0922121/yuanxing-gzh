#!/usr/bin/env python3
"""从港交所公开页面取一周数据：栏目 D 周报的四组数，和栏目 A 的「本周新递表清单」。只用标准库。
用法: python3 fetch_week.py <输出目录> [--from 2026-12-14 --to 2026-12-18]     不写日期＝四组数都取得全的最近一周（交易所新上市报告通常滞后约一周）；写稿想要更近的周就自己指定
产出: 周数据.md（可直接抄进稿件）  周数据.json  来源存档/（原始文件）
来源（都是公开页面，不登录）：披露易申请版本列表 JSON（主板、GEM，本年＋上年）；新上市公司报告 xlsx；每日行情报告（首日收市价）。
退出码: 0 = 四组数都取到；3 = 有文件没下到或主板数没取全（周数据.md 照写，缺的写「未获取」）；GEM 报告官方更新慢，只在表里注明，不算失败；2 = 参数写错。
取不到的一律写「未获取」并写明原因，不估、不用媒体数字补。美股不在本脚本范围。
"""
import argparse, concurrent.futures as cf, datetime as dt, html, io, json, os, re, sys, time, urllib.request, zipfile

UA = {"User-Agent": "Mozilla/5.0"}
N1 = "https://www1.hkexnews.hk/"
N2 = "https://www2.hkexnews.hk/-/media/HKEXnews/Homepage/New-Listings/New-Listing-Information/New-Listing-Report/"


def get(url, path):
    """下载到 path；失败返回错误说明，成功返回 None"""
    e = None
    for wait in (0, 2, 5):  # 披露易偶尔断线，重试两次
        time.sleep(wait)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
                data = r.read()
            json.loads(data) if path.endswith(".json") else zipfile.ZipFile(io.BytesIO(data)).read("xl/worksheets/sheet1.xml")  # 返回的是报错网页就算没取到
            open(path, "wb").write(data)
            return None
        except Exception as ex:
            e = ex
    return "%s: %s" % (type(e).__name__, e)


def cn(d):
    return "%d年%d月%d日" % (d.year, d.month, d.day)


def dmy(s):
    return dt.datetime.strptime(s, "%d/%m/%Y").date()


def xlsx_rows(path):
    z = zipfile.ZipFile(path)
    ss = ["".join(re.findall(r"<t[^>]*>(.*?)</t>", s, re.S))
          for s in re.findall(r"<si>(.*?)</si>", z.read("xl/sharedStrings.xml").decode("utf-8"), re.S)]
    x = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    out = []
    for r in re.findall(r"<row [^>]*>(.*?)</row>", x, re.S):
        row = {}
        for col, attr, v in re.findall(r'<c r="([A-Z]+)\d+"([^>]*?)>(?:(?!</c>).)*?<v>(.*?)</v>', r, re.S):
            row[col] = html.unescape(ss[int(v)]) if 't="s"' in attr else v
        out.append(row)
    return out


def covered(rows, y, a, b):
    """这份年度报告有没有覆盖到本周落在 y 年里的那几天"""
    ao = asof(rows)
    closed = (dt.date.today() - dt.date(y, 12, 31)).days > 60  # 过去年度的报告停在最后一次上市那天，不再更新，算全
    return ao, closed or bool(ao) and ao >= min(b, last_trade(y))


def last_trade(y):
    """年内最后一个工作日：上年报告的截止日停在这天就算全"""
    d = dt.date(y, 12, 31)
    while d.weekday() > 4:
        d -= dt.timedelta(1)
    return d


def xl_date(v):
    return dt.date(1899, 12, 30) + dt.timedelta(int(float(v))) if re.fullmatch(r"\d{5}(\.0)?", str(v)) else None


def asof(rows):
    for r in rows[:6]:
        m = re.search(r"截至\s*(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", " ".join(map(str, r.values())))
        if m:
            return dt.date(*map(int, m.groups()))


def closings(day, codes):
    """每日行情报告一天 8–25MB，大半是逐笔成交；报价表在最前面，边下边找，找齐就停。
    每只证券两行，第二行第一个数是收市价。返回 ({代号: (收市价, 货币, 原文)}, 错误说明或 None)"""
    url = "https://www.hkex.com.hk/eng/stat/smstat/dayquot/d%se.htm" % day.strftime("%y%m%d")
    want, got, buf = {int(c): c for c in codes}, {}, b""
    pat = re.compile(r"^[*# ]?\s*(\d{1,5})\s+\S.*\s(HKD|RMB|USD)\s")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
            stop = time.time() + 45
            while want.keys() - got.keys() and time.time() < stop:
                chunk = r.read(262144)
                buf += chunk
                lines = re.sub(r"<[^>]+>", "", buf.decode("utf-8", "ignore")).splitlines()
                done = len(lines) if not chunk else len(lines) - 2
                for i in range(max(done, 0)):
                    m = pat.match(lines[i])
                    if m and int(m.group(1)) in want and int(m.group(1)) not in got and i + 1 < len(lines):
                        v = re.match(r"\s*(\d[\d.,]*)", lines[i + 1])
                        got[int(m.group(1))] = (float(v.group(1).replace(",", "")) if v else None, m.group(2),
                                                re.sub(r"\s+", " ", lines[i] + " ／ " + lines[i + 1]).strip())
                # 页首目录里也有这行字，所以要出现第二次才说明报价表读完了
                if not chunk or sum("SALES RECORDS FOR ALL STOCKS" in x for x in lines) >= 2:
                    break
    except Exception as e:
        return {}, "%s: %s" % (type(e).__name__, e)
    return {want[k]: v for k, v in got.items()}, None


def iso(s):
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        raise argparse.ArgumentTypeError("日期要写成 2026-12-14：%s" % s)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("--from", dest="a", type=iso)
    ap.add_argument("--to", dest="b", type=iso)
    o = ap.parse_args()
    today = dt.date.today()
    if bool(o.a) != bool(o.b):
        ap.error("--from 和 --to 要一起给")
    if o.a:
        a, b = o.a, o.b
    else:
        last_fri = today - dt.timedelta(days=(today.weekday() - 4) % 7)
        a, b = last_fri - dt.timedelta(4), last_fri
    if a > b:
        ap.error("起始日晚于结束日")
    if (b - a).days > 31:
        ap.error("一次最多取一个月")
    arc = os.path.join(o.out, "来源存档")
    os.makedirs(arc, exist_ok=True)
    y = b.year
    if not o.a:  # 默认周：新上市报告覆盖到哪一周，就写哪一周；年初新年度的报告还没出，就看上年的
        aos = []
        for yy in (y, y - 1):
            p = os.path.join(arc, "NLR%d_Chi.xlsx" % yy)
            if not get(N2 + "Main/NLR%d_Chi.xlsx" % yy, p):
                aos.append(asof(xlsx_rows(p)))
            if any(aos):
                break
        ao = max([x for x in aos if x], default=None)
        while ao and b > ao and (today - b).days < 60:
            a, b = a - dt.timedelta(7), b - dt.timedelta(7)
        y = b.year
    jobs, notes = {}, []
    for yy in (y, y - 1):
        for bd in ("sehk", "gem"):
            n = "app_%d_%s_c.json" % (yy, bd)
            jobs[n] = N1 + "ncms/json/eds/" + n
    years = sorted({a.year, b.year})  # 跨年的周，两个年度的报告都要
    for yy in years:
        jobs["NLR%d_Chi.xlsx" % yy] = N2 + "Main/NLR%d_Chi.xlsx" % yy
        jobs["GEM_newlistings%d.xlsx" % yy] = N2 + "GEM/tc_newlistings%d.xlsx" % yy
    with cf.ThreadPoolExecutor(6) as ex:
        errs = dict(zip(jobs, ex.map(lambda k: get(jobs[k], os.path.join(arc, k)), jobs)))
    for k, e in errs.items():
        if e:
            notes.append("未获取：%s（%s）" % (k, e))

    apps, phips, upd, gone = [], [], {}, []
    seen = set()
    for k in jobs:
        if not k.startswith("app_") or errs[k]:
            continue
        d = json.load(open(os.path.join(arc, k), encoding="utf-8"))
        bd = "GEM" if "_gem_" in k else "主板"
        if "_%d_" % y in k:
            upd[bd] = dmy(d["uDate"])
        for c in d["app"]:
            day = dmy(c["d"])
            if c.get("s") == "LT" and not c.get("ls") and a <= day <= b:  # 上市后，列表会清空该公司的文件记录，只剩列表日期
                apps.append({"公司": c["a"], "板": bd, "刊发日": cn(day), "编号": c["id"], "链接": "已上市，列表里的文件记录已清空，按列表日期计入"})
                gone.append(c["a"])
            for l in c.get("ls", []) + c.get("ps", []):
                t = l.get("nF") or ""
                day = dmy(l["d"])
                if not a <= day <= b or "第一次呈交" not in t:
                    continue
                u = l.get("u2") or l.get("u1") or "#"
                rec = {"公司": c["a"], "板": bd, "刊发日": cn(day), "编号": c["id"],
                       "链接": (N1 + "app/" + u) if u != "#" else "列表页未给链接（可能已失效或被取代）"}
                key = (c["id"], t, l["d"])
                if key in seen:
                    continue
                seen.add(key)
                if "申請版本" in t:
                    apps.append(rec)
                elif "聆訊後資料集" in t:
                    phips.append(rec)
    for bd, u in upd.items():
        if u < b:
            notes.append("披露易%s列表更新到 %s，晚于这一天的刊发情况未获取" % (bd, cn(u)))

    if (today - b).days > 14:
        notes.append("这一周结束已超过两周：此后上市的公司，其聆讯后资料集记录已从列表清空，聆讯家数会少算；写稿时要说明，或改写最近的周")
    if gone:
        notes.append("%d 家已上市公司按列表日期计入递表" % len(gone))
    lst, part_lst, part_gem, gem_err = [], False, False, False
    for yy in years:
        k = "NLR%d_Chi.xlsx" % yy
        if errs[k]:
            part_lst = True
            continue
        rows = xlsx_rows(os.path.join(arc, k))
        ao, ok = covered(rows, yy, a, b)
        if not ok:
            part_lst = True
            notes.append("主板 %d 年新上市报告截至 %s，这之后的新上市未获取" % (yy, cn(ao) if ao else "日期未识别"))
        for r in rows:
            day = xl_date(r.get("E", ""))
            if re.fullmatch(r"\d{4,5}", str(r.get("B", ""))) and day and a <= day <= b:
                p = str(r.get("J", ""))
                price = float(p) if re.fullmatch(r"[\d.]+(E-?\d+)?", p) else None
                lst.append({"代号": r["B"].zfill(5), "公司": re.sub(r"\s+", " ", r.get("C", "")).strip(), "板": "主板", "上市日": day,
                            "发售价": round(price, 4) if price is not None else None, "备注": "" if price is not None else re.sub(r"\s+", " ", p)})
    for yy in years:
        k = "GEM_newlistings%d.xlsx" % yy
        if errs[k]:
            part_gem = gem_err = True
            continue
        rows = xlsx_rows(os.path.join(arc, k))
        ao, ok = covered(rows, yy, a, b)
        if not ok:
            part_gem = True
            notes.append("GEM %d 年新上市报告截至 %s（该表不是每周更新），本周 GEM 是否有新上市要到披露易 GEM 页面人工看一眼" % (yy, cn(ao) if ao else "日期未识别"))
        for r in rows:
            day = xl_date(r.get("A", ""))
            if day and a <= day <= b and re.fullmatch(r"\d{4,5}", str(r.get("B", ""))):
                lst.append({"代号": r["B"].zfill(5), "公司": r.get("C", ""), "板": "GEM", "上市日": day, "发售价": None, "备注": "GEM 发售价请人工核"})

    days = sorted({x["上市日"] for x in lst if x["发售价"] is not None})
    need = {d: [x["代号"] for x in lst if x["上市日"] == d and x["发售价"] is not None] for d in days}
    with cf.ThreadPoolExecutor(4) as ex:
        res = dict(zip(days, ex.map(lambda d: closings(d, need[d]), days)))
    for x in lst:
        x["首日收市价"] = None
        if x["发售价"] is None:
            continue
        got, e = res[x["上市日"]]
        c = got.get(x["代号"])
        if e:
            x["备注"] = "首日收市价未获取（%s）" % e
        elif not c or c[0] is None:
            x["备注"] = "行情报告里没找到该代号或当日无收市价，首日收市价未获取"
        elif c[1] != "HKD":
            x["备注"] = "交易货币 %s，与发售价不可直接比" % c[1]
        else:
            x["首日收市价"], x["行情原文"] = c[0], c[2]
    for d in days:
        open(os.path.join(arc, "行情_%s_摘录.txt" % d.strftime("%y%m%d")), "w", encoding="utf-8").write(
            "\n".join(x["行情原文"] for x in lst if x["上市日"] == d and x.get("行情原文")) + "\n")

    cmp_ = [x for x in lst if x["首日收市价"] is not None]
    below = [x for x in cmp_ if x["首日收市价"] < x["发售价"]]
    # 递表看本周涉及年度的列表；聆讯的公司多半是上年递的表，本年和上年的列表缺一份都不算全
    miss = [k for k in jobs if k.startswith(tuple("app_%d_" % yy for yy in years)) and errs[k]]
    miss_ph = [k for k in jobs if k.startswith("app_") and errs[k]]
    main_n = sum(x["板"] == "主板" for x in lst)
    part_app = "（列表只更新到 %s）" % cn(min(upd.values())) if upd and min(upd.values()) < b else ""
    priced = [x for x in lst if x["发售价"] is not None]
    # 没取全就不给数：缺数据时写「0 家」会被当成事实
    if part_lst and not priced:
        brk = "未获取（新上市报告还没覆盖到本周末）"
    elif not priced:
        brk = "不适用（本周没有带发售价的新上市）"
    elif len(cmp_) < len(priced):
        brk = "未获取全：%d 家里有 %d 家没取到首日收市价，已取到的里面低于发售价 %d 家" % (len(priced), len(priced) - len(cmp_), len(below))
    else:
        brk = "%d 家（分母：有发售价的 %d 家）%s" % (len(below), len(cmp_), "，仅限报告已覆盖的日期" if part_lst else "")
    m = ["# 周数据 · %s至%s" % (cn(a), cn(b)), "", "取数日：%s。以下由 fetch_week.py 从港交所公开文件取得，写稿前打开链接抽查。" % cn(today), "",
         "| 项目 | 数量 |", "|---|---|",
         "| 首次刊发申请版本（递表） | %s |" % ("未获取（列表下载失败，重跑一次）" if miss else "%d 家（主板 %d，GEM %d）%s" % (len(apps), sum(x["板"] == "主板" for x in apps), sum(x["板"] == "GEM" for x in apps), part_app)),
         "| 首次刊发聆讯后资料集（聆讯） | %s |" % ("未获取（本年或上年的列表下载失败，重跑一次）" if miss_ph else "%d 家%s%s" % (len(phips), part_app, "（旧周，会少算，不能当总数）" if (today - b).days > 14 else "")),
         "| 新上市 | %s |" % (("主板未获取全" + ("，已取到 %d 家" % main_n if main_n else "") if part_lst else "主板 %d 家" % main_n)
                         + ("；GEM 未获取" if part_gem else "；GEM %d 家" % (len(lst) - main_n))),
         "| 首日收市价低于发售价（破发） | %s |" % brk, ""]
    for name, rs, no in (("首次刊发申请版本", apps, miss), ("首次刊发聆讯后资料集", phips, miss_ph)):
        m += ["## " + name, ""] + (["- %s（%s，%s刊发，编号 %s）%s" % (x["公司"], x["板"], x["刊发日"], x["编号"], x["链接"]) for x in rs] or ["- 未获取，不能当成没有" if no else "- 本周列表里没有"])
        m += ["- 以上不全：%s 没取到" % "、".join(no)] * bool(no and rs) + [""]
    m += ["## 新上市与首日", ""]
    for x in lst:
        pf = "发售价 %s 港元" % x["发售价"] if x["发售价"] is not None else "发售价 不适用／未获取"
        cp = "首日收市价 %s 港元" % x["首日收市价"] if x["首日收市价"] is not None else "首日收市价 未获取"
        m.append("- %s %s（%s，%s上市）：%s，%s%s" % (x["代号"], x["公司"], x["板"], cn(x["上市日"]), pf, cp, "。" + x["备注"] if x["备注"] else ""))
    if not lst:
        m.append("- 未获取，不能当成没有" if part_lst or part_gem else "- 本周报告里没有")
    m += ["", "## 未获取与提醒", ""] + ["- " + n for n in notes] + [
        "- 「递表」＝披露易首次刊发申请版本。保密递交的申请不会出现在这里，所以不能写成「本周只有 N 家递表」。",
        "- 「聆讯」＝首次刊发聆讯后资料集的日子，不是上市委员会聆讯当天。",
        "- 「破发」只比首日收市价与发售价，不含碎股、手续费；介绍上市没有发售价，不进分母。",
        "- 美股未获取：SEC 要求自动程序在请求头里留联系方式，本脚本不代填。需要时人工到 EDGAR 查 F-1／424B4。", ""]
    m += ["## 来源", ""] + ["- %s：%s" % (k, v) for k, v in jobs.items() if not errs[k]] + ["- 每日行情报告：https://www.hkex.com.hk/chi/stat/smstat/dayquot/d<年月日>e.htm （各上市日，原文摘录见来源存档）"]
    open(os.path.join(o.out, "周数据.md"), "w", encoding="utf-8").write("\n".join(m) + "\n")
    json.dump({"from": str(a), "to": str(b), "fetched": str(today), "递表": None if miss else apps, "聆讯后资料集": None if miss_ph else phips, "新上市": None if part_lst and not lst else lst, "新上市取全": not (part_lst or part_gem), "未获取": notes},
              open(os.path.join(o.out, "周数据.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)
    print("\n".join(m))
    if miss_ph or part_lst or gem_err or len(cmp_) < len(priced):
        print("有数没取全，见「未获取」。", file=sys.stderr)
        sys.exit(3)


if __name__ == "__main__":
    main()
