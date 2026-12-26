#!/usr/bin/env python3
"""稿件机检：对 article.md、sources.json、01-正文.html、02-正文.docx 跑硬规则，输出 ERROR / WARN。只用标准库。
用法: python3 check.py <稿件目录>/article.md [--json] [--final | --layout]
      --final 交付前用：加查九件交付物和四项审核记录齐不齐；--layout 只排版时用：版式、红线、丢字、图、算式照报 ERROR，篇幅和模块降为 WARN
      python3 check.py --redline <稿子.txt/.md/.docx>     只查红线、措辞、格式和文中算式（审外来稿用，不要求稿件头和来源清单，不写文件）
退出码: 0 = ERROR 为 0；1 = 有 ERROR；2 = 没查成（文件读不了、格式坏了、参数写错）。结果同时写入同目录 校验报告.txt
ERROR = 需求文档写明的硬性要求没满足；WARN = 需要人看一眼再决定（脚本不替人下结论）。
规则出处见 references/checks.md（每条对应需求文档章节）。
"""
import html, json, os, re, sys, unicodedata, zipfile
import xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build as B
import yxlib as L

HERE = os.path.dirname(os.path.abspath(__file__))
WL = json.load(open(os.path.join(HERE, "..", "assets", "wordlists.json"), encoding="utf-8"))
E, W = [], []


def err(code, msg):
    E.append((code, msg))


def warn(code, msg):
    W.append((code, msg))


def short(t, n=28):
    t = t.replace("\n", " ")
    return t if len(t) <= n else t[:n] + "…"


def check_meta(meta):
    col = str(meta.get("column", "")).upper()
    if col not in L.WORD_RANGE:
        err("M01", "column 必须是 A/B/C/D，当前：%r" % meta.get("column"))
    title = str(meta.get("title", ""))
    if not title:
        err("M02", "缺主标题 title")
    titles = meta.get("titles", [])
    titles = titles if isinstance(titles, list) else [titles]
    if len(set(titles)) < 5:
        err("M03", "备选标题不足 5 个（当前 %d 个）" % len(set(titles)))
    for t in [title] + titles:
        n = len(re.sub(r"\s", "", t))
        if n > 28:
            err("M04", "标题超过 28 字（%d 字）：%s" % (n, t))
    sm = str(meta.get("summary", ""))
    n = L.count_chars(sm)
    if not 100 <= n <= 150:
        err("M05", "内容摘要应为 100–150 字，当前 %d 字" % n)
    if not re.fullmatch(r"\d{4}年\d{1,2}月\d{1,2}日", str(meta.get("cutoff", ""))):
        err("M06", "资料截止日期 cutoff 缺失或格式不是「2026年12月26日」")
    for k, name in (("moments", "朋友圈转发文案"), ("cover", "封面文字方案")):
        if not str(meta.get(k, "")).strip():
            err("M07", "缺%s（%s）" % (name, k))
    return col


def all_text_blocks(blocks):
    for b, inside in L.walk(blocks):
        if b["type"] == "p":
            yield b["text"], b, inside
        elif b["type"] in ("ul", "ol"):
            for it in b["items"]:
                yield it, b, inside
        elif b["type"] in ("h2", "h3", "h4"):
            yield b["text"], b, inside
        elif b["type"] == "table":
            for r in b["rows"]:
                yield " ".join(r), b, inside


def check_structure(meta, blocks, col):
    types = [b["type"] for b, _ in L.walk(blocks)]
    if "h1" in types:
        err("S01", "正文里不要写一级标题（# ），主标题写在 front matter 的 title")
    if "h5" in types or "h4" in types:
        err("S02", "标题层级超过三级：文章标题算一级，正文小标题只用 ## 和 ###")
    for b, _ in L.walk(blocks):
        if b["type"] == "bad":
            err("S26", b["why"])
        if b["type"] == "table":
            name = b["title"] or "（没写表题）"
            if b["stray"]:
                err("S27", "表格「%s」里有不是表格的行，会丢：%s" % (name, short(b["stray"][0])))
            if len(b["rows"]) < 2:
                err("S27", "表格「%s」少于两行（表头＋至少一行）" % name)
            for x in b["rows"][1:]:
                if len(x) != len(b["rows"][0]):
                    err("S27", "表格「%s」有一行是 %d 格，表头是 %d 格（格子里要写竖线用 \\|）：%s" % (name, len(x), len(b["rows"][0]), short("｜".join(x))))
    if "rawtable" in types:
        err("S03", "表格必须写在 :::table 块里（否则不会被转成手机卡片和 Word 字段条目）")
    text = L.body_text(blocks)
    n = L.count_chars(text)
    lo, hi = L.WORD_RANGE.get(col, (0, 10 ** 9))
    if not lo <= n <= hi:
        err("S04", "栏目 %s 篇幅应为 %d–%d 字，当前约 %d 字" % (col, lo, hi, n))
    # 段落长度
    for t, b, _ in all_text_blocks(blocks):
        if b["type"] == "p" and L.count_chars(t) > 200:
            err("S05", "段落超过 200 字（%d 字），拆成小标题/列表/提示框：%s" % (L.count_chars(t), short(t)))
    # 需求五-02：导语 150–300 字（第一个小标题之前；A、B 必须，C、D 可精简）
    intro = 0
    for b in blocks:
        if b["type"] in ("h2", "h3", "h4"):
            break
        if b["type"] == "p":
            intro += L.count_chars(b["text"])
    if intro > 300 or (col in ("A", "B") and intro < 150):
        (err if col in ("A", "B") else warn)("S23", "导语应为 150–300 字，当前约 %d 字" % intro)
    # 需求四(三)：连续文字超过 200 字要拆。跨段累计，导语另按 S23 管
    acc, first, seen_h = 0, "", False
    for b in list(blocks) + [{"type": "end"}]:
        if b["type"] == "p":
            first = first or b["text"]
            acc += len(re.sub(r"\s", "", L.plain(b["text"])))
            continue
        if acc > 200 and seen_h:
            warn("S24", "连续 %d 字没有小标题、列表、图或提示框（需求四(三)：超过 200 字应拆开）：%s" % (acc, short(first)))
        acc, first = 0, ""
        seen_h = seen_h or b["type"].startswith("h")
    # 需求七(一)3：金额统一用万元或百万元
    for t, b, _ in all_text_blocks(blocks):
        m = re.search(r"\d(?:[\d,.]*)\s*亿(?:元|美元|港元|人民币)", t)
        if m:
            warn("S25", "金额统一用万元或百万元，出现「%s」；引用原文的可保留" % m.group(0))
    # 视觉锚点：连续纯段落过长
    run = 0
    for b in blocks:
        if b["type"] == "p":
            run += L.count_chars(b["text"])
            if run > 600:
                warn("S09", "连续超过 600 字没有小标题、列表、图或提示框（约两屏纯文字），在这附近加一个视觉锚点：%s" % short(b["text"]))
                run = 0
        else:
            run = 0
    # 图标体系
    seen = {}
    for b, _ in L.walk(blocks):
        if b["type"] == "box":
            if b["icon"] not in L.ICONS:
                err("S06", "提示框图标不在统一图标体系内：%r（%s）" % (b["icon"], b["title"]))
            seen.setdefault(b["icon"], set()).add(b["title"])
    # 导语
    lead = []
    for b in blocks:
        if b["type"] != "p":
            break
        lead.append(b["text"])
    lead_n = L.count_chars("".join(lead))
    heads = " ".join(b["text"] for b, _ in L.walk(blocks) if b["type"] in ("h2", "h3", "h4"))
    heads += " " + " ".join(b["title"] for b, _ in L.walk(blocks) if b["type"] in ("box", "case"))
    icons = set(seen)
    full = col in ("A", "B")
    if full and not 150 <= lead_n <= 300:
        err("S07", "导语（第一个小标题之前的段落）应为 150–300 字，当前 %d 字" % lead_n)
    if not full and lead_n == 0:
        err("S07", "开头要先给结论：第一个小标题之前至少有一段")
    first300 = L.plain(text)[:340]
    if not re.search(r"\d{4}年\d{1,2}月\d{1,2}日", first300):
        (err if full else warn)("S08", "开头 300 字内没有出现具体日期（发布/递表/生效日期）")

    def need(code, name, ok):
        if not ok:
            err(code, "缺模块：" + name)
    if full:
        summ = None
        bl = list(L.walk(blocks))
        for i, (b, _) in enumerate(bl):
            title = b.get("text", "") + b.get("title", "")
            if b["type"] in ("h2", "h3", "box") and re.search(r"摘要|核心结论|先说结论|先看结论", title):
                inner = b["blocks"] if b["type"] == "box" else [x for x, _ in bl[i + 1:i + 4]]
                for x in inner:
                    if x["type"] in ("ul", "ol"):
                        summ = x
                        break
                break
        need("S10", "执行摘要（小标题含「摘要/核心结论/先说结论」，下接 3–6 条列表）", summ is not None)
        if summ is not None and not 3 <= len(summ["items"]) <= 6:
            err("S10", "执行摘要应为 3–6 条，当前 %d 条" % len(summ["items"]))
        need("S11", "适用对象（👤 提示框，或小标题含「适用对象/和谁有关/谁需要关注」）", "👤" in icons or re.search(r"适用对象|和谁有关|谁需要关注", heads))
        need("S12", "业务流程／生命周期（🔄 提示框，或小标题含「流程/阶段/生命周期/时间线」）", "🔄" in icons or re.search(r"流程|阶段|生命周期|时间线", heads))
        need("S13", "核心规则（小标题含「规则」）", re.search(r"规则", heads))
        cases = [b for b, _ in L.walk(blocks) if b["type"] == "case"]
        need("S14", "数据案例（:::case 块）", bool(cases))
        need("S15", "法律视角（⚖ 提示框，或小标题含「法律视角」）", "⚖" in icons or re.search(r"法律视角", heads))
        if str(meta.get("tax", "")).lower() == "true":
            need("S16", "税务视角（小标题含「税务视角」）", re.search(r"税务视角", heads))
        need("S17", "风险分级（⚠ 提示框，或小标题含「风险」）", "⚠" in icons or re.search(r"风险", heads))
        need("S18", "行动清单（✅ 提示框，或小标题含「行动」）", "✅" in icons or re.search(r"行动", heads))
        if not (re.search(r"7\s*天", text) and re.search(r"30\s*天", text) and re.search(r"年度", text)):
            err("S18", "行动清单要分「未来 7 天 / 30 天 / 年度」三档")
        need("S19", "待明确问题（小标题含「待明确/尚未明确/未明确」）", re.search(r"待明确|尚未明确|未明确", heads))
        need("S20", "结语（小标题含「结语/最后」）", re.search(r"结语|最后|写在最后", heads))
        for lab in L.LABELS:
            if lab not in text:
                err("S21", "全文没有出现内容性质标签 %s（政策明确 / 专业解读 / 有待明确三类都要区分）" % lab)
    # 虚构案例规范
    for b, _ in L.walk(blocks):
        if b["type"] == "case":
            inner = b["title"] + L.body_text(b["blocks"])
            if not re.search(r"虚构|情景假设", b["title"]):
                err("S22", "案例框标题必须写明「虚构案例」或「情景假设」：%s" % b["title"])
            if "假设" not in inner:
                err("S22", "案例没有列出假设：%s" % b["title"])
            if not re.search(r"不代表|不构成", inner):
                err("S22", "案例缺少「不代表任何实际结论」的说明：%s" % b["title"])


def check_readability(blocks, col):
    """读得顺不顺：只报能数出来的，判断留给编辑审核和冷读者"""
    segs = []
    for t, b, inside in all_text_blocks(blocks):
        if b["type"] in ("table", "h2", "h3", "h4"):
            continue
        p = re.sub(r"【[^】]*】", "", L.plain(t))
        segs.append(p)
        for s in re.split(r"[。！？；!?]", p):
            if L.count_chars(s) > 70:
                warn("E01", "一句超过 70 字（%d 字），拆成两句：%s" % (L.count_chars(s), short(s, 40)))
    # 同一段话重复：12 个汉字以上的片段出现 3 次及以上
    joined, cnt = "\n".join(segs), {}
    for i in range(len(joined) - 12):
        g = joined[i:i + 12]
        if re.fullmatch(r"[\u4e00-\u9fff]{12}", g):
            cnt[g] = cnt.get(g, 0) + 1
    rep = [g for g, c in cnt.items() if c >= 3]
    if rep:
        warn("E02", "同样的话出现 3 次以上，删到最多两次：%s" % "；".join(rep[:3]))
    n = L.count_chars("\n".join(segs)) or 1
    labs = sum(L.body_text(blocks).count(x) for x in L.LABELS)
    if labs > max(6, n / 250):
        warn("E03", "性质标签 %d 个，偏密，读者会一直被打断；同一段落或同一列表共用一个标签" % labs)
    head = [b for b in blocks if b["type"] in ("h2", "p", "box", "ul", "case")]
    first = L.plain(" ".join(b.get("text", "") for b in head if b["type"] == "p")[:400])
    if col in ("A", "B", "C") and not re.search(r"[？?]|为什么|怎么|如果你", first):
        warn("E04", "开头 400 字里没有提出读者的问题；先让读者知道这篇在回答什么")


MULT = {"亿": 1e8, "千万": 1e7, "百万": 1e6, "万": 1e4}
TIMES = r"第?\s*(?:19|20)\d{2}\s*年(?:度|\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*日)?)?|第\s*\d+\s*[^\d\s＋+－\-×*÷/(（＝=≈]"


def segment(p):
    """一段算式 → 三种算法：按亿、万换算后的值；不管单位的值；用到的单位；最后一个数的（小数位, 倍数, 是不是百分数）；原文。认不出就返回 None"""
    p = unicodedata.normalize("NFKC", p).replace("–", "-").replace("—", "-").replace("−", "-").replace("×", "*").replace("÷", "/")
    p = re.sub(TIMES, " ", re.sub(r"(\d),(?=\d{3})", r"\1", p))
    units, last, out = set(), [None], [[], []]
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(亿|千万|百万|万|%)?(元|股|美元|港元|港币|人民币)?|([+\-*/()])|(.)", p, re.S):
        if m.group(1):
            n, u = m.group(1), m.group(2)
            k = MULT.get(u, 1)
            if u in MULT:
                units.add(u)
            elif m.group(3):
                units.add("个")
            dec = len(n.split(".")[1]) if "." in n else 0
            last[0] = (dec, k, u == "%")
            for o, f in ((out[0], k), (out[1], 1)):
                o.append("(%s/100)" % n if u == "%" else "(%s*%r)" % (n, f) if f != 1 else n)
        else:
            c = m.group(4) or " "
            for o in out:
                o.append(c)
    vals = []
    for o in out:
        s = "".join(o).strip()
        s = re.sub(r"\(\s*\)", " ", s).strip()
        if not re.search(r"\d", s) or re.search(r"[\d)]\s+[\d(]", s):
            return None
        try:
            vals.append(eval(s, {"__builtins__": {}}, {}))
        except Exception:
            return None
    return vals[0], vals[1], units, last[0], p


def same(segs, loose):
    """各段是否相等。loose：按最后一段写出来的小数位四舍五入"""
    dec, k, pct = segs[-1][3]
    units = set().union(*(s[2] for s in segs))

    def eq(i, mult):
        v = [s[i] for s in segs]
        tol = 0.5 * 10 ** -dec * mult / (100 if pct else 1) if loose else 1e-9 * max(1, abs(v[0]))
        return all(abs(x - v[-1]) <= tol + 1e-9 * max(1, abs(v[-1])) for x in v)
    if pct and not any("%" in s[4] for s in segs[:-1]):  # 「13.24＋3.30＝16.54%」只在末尾写 %
        v = [s[1] for s in segs]
        if all(abs(x - v[-1] * 100) <= 0.5 * 10 ** -dec + 1e-9 for x in v[:-1]):
            return True
    # 全行只出现一种单位时，「100＋200＝300 万元」这种只在末尾写单位的也算对；混用亿和万就必须换算
    return eq(0, k) or (len(units) <= 1 and eq(1, 1))


def check_inline_math(t):
    """正文句子里的算式：把「算式＝结果」抠出来复算。认不出的不报"""
    U = r"\d,，.()（）%％\s亿万百千元股美港币人民"
    for m in re.finditer(r"([(（\d][%s]*[＋+－\-×*÷/][%s＋+－\-×*÷/]*)[＝=≈]\s*([\d,，.]+\s*(?:亿|千万|百万|万)?\s*[%%％]?)" % (U, U), t):
        segs = [segment(x.rstrip("，,. ")) for x in m.groups()]
        if None not in segs and not same(segs, True):
            err("C03", "句中算式复算不一致：%s（左边算得 %s）" % (m.group(0).strip(), fmt(segs[0][0])))


# 只收词表里会用到的繁体字，不做全文转换
TRAD = str.maketrans("絕對風險穩賺縮鬆綁開閘關監後違規門無問會證說們師務項戶經辦當團隊擔點擊關諮詢歡費領轉發禮權威頂級專業內傳據聽薦買賣議審過標價漲萬禍統斷",
                     "绝对风险稳赚缩松绑开闸关监后违规门无问会证说们师务项户经办当团队担点击关咨询欢费领转发礼权威顶级专业内传据听荐买卖议审过标价涨万祸统断")
NEG = re.compile(r"(不等于|不是|并非|不代表|不意味着|没有?人?(能|敢)说?|不能(说|写|保证)|不保证|不要|切勿|无法保证|谈不上|不存在|(?<![特个差区类级])别)[^，。；！？]{0,8}$")
CITE = re.compile(r"(规则|原文|指引|文件|条文|章程|问答|决定|通知书)[^。；「」“”]{0,12}$")


def norm(t):
    """去加粗、去汉字之间的空格、全角字母数字转半角、常见繁体转简，只用来比对词表"""
    t = "".join(unicodedata.normalize("NFKC", c) if "\uff10" <= c <= "\uff5a" or c == "％" else c for c in L.SRC_RE.sub("", t))
    t = re.sub(r"[*_`\u200b\ufeff]", "", t).translate(TRAD)
    return re.sub(r"(?<=[\u4e00-\u9fff%])[ \u3000]+(?=[\u4e00-\u9fff])|(?<=[\u4e00-\u9fff])[ \u3000]+(?=\d)|(?<=[%\d])[ \u3000]+(?=[\u4e00-\u9fff])", "", t)


def excused(t, m):
    """前面有否定，或在引号里而且引号前写明是哪份文件：降为 WARN，由人判"""
    pre = t[:m.start()]
    if NEG.search(pre):
        return "前面有否定"
    q = max(pre.rfind("「"), pre.rfind("“"))
    if q >= 0 and not re.search("[」”]", pre[q:]) and CITE.search(pre[:q]):
        return "像是引规则或文件原文"


def word_lines(meta, blocks, base=None):
    """读者看得到的每一行字：标题、摘要、封面、朋友圈、正文、框标题、公式、图注、图里的字"""
    for k, name in (("title", "标题"), ("titles", "备选标题"), ("summary", "摘要"), ("cover", "封面"), ("moments", "朋友圈")):
        v = meta.get(k, "")
        for x in dict.fromkeys(v if isinstance(v, list) else str(v).split("\n")):
            if str(x).strip():
                yield name + "｜", str(x)
    for b, _ in L.walk(blocks):
        for x in L.pieces(b):
            yield "", x
    d = os.path.join(base, "charts") if base else ""
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if f.endswith(".html"):
            h = re.sub(r"(?s)<!--.*?-->|<(style|script)\b.*?</\1>", "", L.read(os.path.join(d, f)))
            for x in re.split(r"<[^>]+>|\n", h):
                if x.strip():
                    yield "图 %s｜" % f, html.unescape(x.strip())


def check_wording(lines):
    seen = {}
    for where, t in lines:
        s = where + short(t)
        check_inline_math(t)
        n = norm(t)
        for key, code, hard, msg in (("absolute", "L01", 1, "绝对化／恐吓式表述"), ("policy_tone", "L02", 1, "政策定性用语"),
                                     ("identity", "L03", 1, "疑似身份标识或客户／在办项目信息"), ("predict", "L04", 0, "疑似预测股价／估值／发行或审批结果，请人工判断"),
                                     ("marketing", "L05", 0, "营销／诱导用语"), ("gossip", "L08", 0, "疑似八卦／私德内容，请人工判断"),
                                     ("hearsay", "L11", 0, "传闻或无来源说法")):
            for w in WL[key]:
                hits = list(re.finditer(w, n))
                if not hits:
                    continue
                why = [excused(n, m) for m in hits]
                bad = next((m for m, y in zip(hits, why) if not y), None)
                if hard and bad:
                    err(code, "%s「%s」：%s" % (msg, bad.group(0), s))
                else:
                    warn(code, "%s「%s」%s：%s" % (msg, hits[0].group(0), "（%s，留着要在审核记录里写理由）" % why[0] if hard else "", s))
        for w in WL["buzz"]:
            seen[w] = seen.get(w, 0) + n.count(w)
        # 日期与文号格式
        if re.search(r"[〇零一二三四五六七八九]{4}年", t):
            err("L06", "禁用汉字纪年：%s" % s)
        tt = re.sub(r"https?://\S+", "", t)
        if re.search(r"(?<![\d.])(19|20)\d{2}[-/.]\d{1,2}[-/.]\d{1,2}(?!\d)", tt):
            err("L06", "日期要写成「2023年3月31日」：%s" % s)
        if re.search(r"[\[（(【]\s*(19|20)\d{2}\s*[\]）)】]\s*(第\s*)?\d+\s*号", tt):
            err("L07", "文号年份要用六角括号，如〔2023〕43号：%s" % s)
    for w, c in seen.items():
        if c >= 2:
            warn("L09", "空泛词「%s」出现 %d 次" % (w, c))


NUM_UNIT = re.compile(r"\d[\d,，.]*\s*(%|％|万|亿|港元|美元|人民币|元|股|倍|个百分点)")
RULE_REF = re.compile(r"第\s*[\d.A-Z]+\s*[条章]|Rule\s*\d|〔\d{4}〕\d+号")


def check_sources(blocks, body, sources, base):
    used = {m.group(1) for m in L.SRC_RE.finditer(body)}
    if sources is None:
        err("R01", "缺 sources.json（来源清单）")
        return
    ids = [str(s.get("id", "")).lstrip("S") for s in sources["sources"]]
    for sid in sorted({x for x in ids if ids.count(x) > 1}):
        err("R09", "来源编号 S%s 登记了两次以上，后一条会顶掉前一条" % sid)
    by = dict(zip(ids, sources["sources"]))
    for sid in sorted(used - set(by)):
        err("R02", "正文引用了 [S%s]，来源清单里没有登记" % sid)
    for sid, s in by.items():
        for k, name in (("title", "文件全称"), ("issuer", "发布机关"), ("doc_no", "文件编号"), ("published", "发布日期"),
                        ("effective", "实施日期"), ("url", "官方链接"), ("checked", "核查日期"), ("kind", "来源类型")):
            if not str(s.get(k, "")).strip():
                err("R03", "来源 S%s 缺字段「%s」（确实没有就写「不适用」）" % (sid, name))
        if s.get("kind") == "媒体":
            warn("R04", "来源 S%s 是媒体报道，不得作为某一事实的唯一依据" % sid)
        if s.get("read") not in ("已读原文",):
            warn("R05", "来源 S%s 标记为「%s」，未读原文的不能支撑条文或数字" % (sid, s.get("read", "未标")))
        loc = s.get("local", "")
        if loc and not loc.startswith(("不适用", "无", "未")) and not os.path.exists(os.path.join(base, loc)):
            warn("R10", "来源 S%s 写的本地存档不存在：%s" % (sid, loc))
        if sid not in used:
            warn("R06", "来源 S%s 登记了但正文没有引用" % sid)
    for t, b, inside in all_text_blocks(blocks):
        if inside is not None and inside["type"] == "case":
            continue
        if b["type"] in ("h2", "h3", "h4"):
            continue
        if L.SRC_RE.search(t):
            continue
        if NUM_UNIT.search(t):
            warn("R07", "带单位的数字没有来源标记 [S#]：%s" % short(t, 36))
        elif RULE_REF.search(t):
            warn("R08", "提到条号／文号但没有来源标记 [S#]：%s" % short(t, 36))


def fmt(v):
    return "{:,}".format(int(round(v))) if abs(v - round(v)) < 1e-9 else "%.6g" % v


def check_formulas(blocks, base):
    rows, cases, lead, last_p = [], [], {}, ""
    for b in blocks:
        if b["type"] == "case":
            items = [x for y in b["blocks"] for x in (y.get("items", []) if y["type"] in ("ul", "ol") else [])]
            items = items or [y["text"] for y in b["blocks"] if y["type"] == "p"]  # 假设写成段落的，整段抄
            cases.append((b["title"], [L.plain(x) for x in items]))
        if b["type"] == "formula":
            for ln in b["lines"]:
                lead[ln] = last_p
        elif b["type"] == "p":
            last_p = b["text"]
    for b, inside in L.walk(blocks):
        if b["type"] != "formula":
            continue
        for ln in b["lines"]:
            parts = re.split(r"[＝=≈]", ln)
            if len(parts) < 2:
                warn("C01", "公式行里没有等号，无法复核：%s" % ln)
                continue
            segs = [s for s in map(segment, parts) if s]
            ok = len(segs) >= 2 and same(segs, "≈" in ln)
            one = len(set().union(*(s[2] for s in segs))) <= 1 if segs else True
            nums = [s[1 if one else 0] for s in segs]
            if len(segs) < 2:
                warn("C01", "公式两边有一侧不是纯算式，无法复核：%s" % ln)
            elif not ok:
                err("C02", "公式复算不一致：%s（各段算得 %s）" % (ln, " / ".join(fmt(v) for v in nums)))
            rows.append((ln, nums, ok))
    if rows:
        out = ["# 计算底稿（由 check.py 从正文公式块复算生成，勿手改）", "",
               "口径：把公式行按等号拆开，每一段独立计算（同一行混用亿、万的先换算成个数），各段结果一致才算通过；带「≈」的，按正文写出的小数位四舍五入后必须相等。百分数在下面按小数列出（0.2357＝23.57%）。", ""]
        for i, (ln, nums, ok) in enumerate(rows, 1):
            out.append("%d. 正文公式：`%s`" % (i, ln))
            out.append("   - 各段复算：%s" % ("；".join(fmt(v) for v in nums) if nums else "无法复算"))
            out.append("   - 结论：%s" % ("一致" if ok else "不一致或无法复核"))
            out.append("   - 依据：%s" % (lead[ln] if ln in lead else "虚构案例，假设见下"))
        for t, items in cases:
            out += ["", "## 假设（抄自正文案例框）：%s" % t, ""] + ["- " + x for x in items]
        img = [b["alt"] for b, _ in L.walk(blocks) if b["type"] == "img"]
        if img:
            out += ["", "## 图表口径（抄自图注）", ""] + ["- " + x for x in img]
        open(os.path.join(base, "07-计算底稿.md"), "w", encoding="utf-8").write("\n".join(out) + "\n")


def check_charts(base):
    """图宽 1080，手机上缩到约 343：图内 34px 以下在手机上不足 11px"""
    d = os.path.join(base, "charts")
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if not f.endswith(".html"):
            continue
        h = re.sub(r"/\*.*?\*/|<!--.*?-->", "", L.read(os.path.join(d, f)), flags=re.S)
        small = sorted({int(x) for x in re.findall(r"font-size:\s*(\d+)px", h) if int(x) < 34})
        if small:
            err("G01", "图 %s 有小于 34px 的字（%s），手机上看不清；放大，或把口径移到正文图说" % (f, small))
        png = os.path.join(d, f[:-5] + ".png")
        if not os.path.exists(png) or os.path.getmtime(png) < os.path.getmtime(os.path.join(d, f)):
            err("G02", "图 %s 的 PNG 缺失或比源文件旧，重跑 render_charts.py" % f)


def is_chromatic(hexc):
    h = hexc.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    mx, mn = max(r, g, b), min(r, g, b)
    return mx > 0 and (mx - mn) / mx > 0.15


def check_numbers(base, name, out_text, code):
    """源稿和成品逐个比数字：排版脚本不能把数字改坏（实例：行首「23.57%」被当成第 23 条列表）"""
    from collections import Counter
    pat = r"\d[\d,]*(?:\.\d+)?%?"
    body = L.load(os.path.join(base, "article.md"))[2].replace("\\|", "|")
    body = re.sub(r"\[S\d+[^\]]*\]|\]\([^)]*\)", " ", body)
    body = re.sub(L.OL_RE.pattern, "", body, flags=re.M)
    miss = Counter(re.findall(pat, body)) - Counter(re.findall(pat, html.unescape(out_text)))
    if miss:
        err(code, "%s 里少了源稿的数字：%s（多半是排版脚本改坏了，逐处核对）" % (name, "、".join(list(miss)[:8])))


def bare(t):
    """只留读者看得到的字，去掉空白和来源标记，用来比「源稿的字在不在成品里」"""
    t = re.sub(r"〔\d{1,3}(?:·p[^〕]*)?〕", "", L.SRC_RE.sub("", t))
    return re.sub(r"\s|\*\*", "", t)


def check_words_kept(name, out_text, blocks, code):
    """总闸：源稿每一块的字都要能在成品里找到，丢一格表格、一行列表都算丢"""
    out, lost = bare(out_text), []
    for b, _ in L.walk(blocks):
        ps = L.pieces(b)
        if b["type"] == "table" and b["rows"]:  # 表头第一格：改成卡片和字段条目时有意不写
            ps.remove(b["rows"][0][0]) if b["rows"][0][0] in ps else None
        for x in ps:
            if bare(x) and bare(x) not in out:
                lost.append(short(L.plain(x), 40))
    if lost:
        err(code, "%s 里少了源稿的 %d 处文字：%s" % (name, len(lost), "；".join(lost[:3])))


def check_fresh(base, meta, blocks, body, sources):
    """拿现在的 article.md、sources.json 和图重排一遍，和成品对不上就是旧的"""
    frag, no = B.build_html(meta, blocks, body, sources)
    want = dict(B.side_files(meta, sources, no, body), **{"01-正文.html": frag + "\n"})
    stale = [f for f, x in want.items() if os.path.exists(os.path.join(base, f)) and L.read(os.path.join(base, f)) != x]
    p = os.path.join(base, "02-正文.docx")
    if os.path.exists(p):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            q = os.path.join(td, "x.docx")
            B.build_docx(meta, blocks, body, sources, no, q, base)
            with zipfile.ZipFile(p) as z1, zipfile.ZipFile(q) as z2:
                if {i.filename: i.CRC for i in z1.infolist()} != {i.filename: i.CRC for i in z2.infolist()}:
                    stale.append("02-正文.docx")
    if stale:
        err("H00", "%s 和现在的 article.md、sources.json 或图片对不上，重新跑 build.py" % "、".join(stale))


def check_html(base, blocks):
    p = os.path.join(base, "01-正文.html")
    if not os.path.exists(p):
        err("H00", "还没有 01-正文.html，先跑 build.py")
        return
    h = L.read(p)
    seen_text = html.unescape(re.sub(r"<[^>]+>", "", h))
    for tag in ("style", "script", "link", "iframe", "form", "input", "object", "embed", "video", "audio", "svg", "meta", "html", "body", "head"):
        if re.search(r"<%s[\s>/]" % tag, h, re.I):
            err("H01", "正文 HTML 含不允许的标签 <%s>（只能用内联 CSS 的正文片段）" % tag)
    for attr in ("class", "id", "onclick", "onload"):
        if re.search(r"\s%s\s*=" % attr, h, re.I):
            err("H02", "正文 HTML 含属性 %s=（公众号编辑器会丢弃，样式只能写在 style 里）" % attr)
    for m in re.finditer(r'(?:src|href)\s*=\s*"([^"]*)"', h, re.I):
        u = m.group(1)
        if re.match(r"^(https?:)?//", u) and "mmbiz.qpic.cn" not in u:
            err("H03", "外链资源／链接：%s" % u)
        elif u.startswith("data:"):
            err("H03", "图片不能用 data: 内嵌")
        elif not u.startswith("http"):
            if not os.path.exists(os.path.join(base, u)):
                err("H04", "图片文件不存在：%s" % u)
            else:
                warn("H05", "本地图片 %s：进草稿箱前须先上传到公众号素材库并换成返回的图片地址" % u)
    if re.search(r"url\s*\(", h, re.I) or "@import" in h or "@font-face" in h:
        err("H03", "样式里有外链（url() / @import / @font-face）")
    for bad in (r"position\s*:", r"float\s*:", r"display\s*:\s*(flex|grid)", r"!important"):
        if re.search(bad, h, re.I):
            warn("H06", "样式 /%s/ 在公众号里表现不稳定" % bad)
    if "font-size:16px" not in h or "line-height:1.8" not in h:
        err("H07", "正文字号 16px／行高 1.8 未写入内联样式")
    root = re.match(r'\s*<section style="([^"]*)"', h)
    if not root or "font-size:16px" not in root.group(1) or "line-height:1.8" not in root.group(1):
        err("H07", "最外层没有写 16px／1.8，段落会用公众号默认字号")
    for m in re.finditer(r'<p style="([^"]*margin:0 0 (?:16|8)px 0[^"]*)"', h):
        if re.search(r"font-size:(?!16px)|line-height:(?!1\.8)", m.group(1)):
            err("H07", "有正文段落不是 16px／1.8")
            break
    colors = {c.upper() for c in re.findall(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b", h)}
    chroma = sorted(c for c in colors if is_chromatic(c))
    if L.PRIMARY.upper() not in colors:
        err("H08", "主色 %s 没有用上" % L.PRIMARY)
    if len(chroma) > 3:
        err("H09", "彩色超过三种：%s" % "、".join(chroma))
    for m in re.finditer(r"<table.*?</table>", h, re.S):
        first = re.search(r"<tr>(.*?)</tr>", m.group(0), re.S)
        if first and len(re.findall(r"<t[hd]", first.group(1))) > 3:
            err("H10", "表格超过 3 列，手机端会过宽")
    if L.DISCLAIMER not in h:
        err("H11", "HTML 里没有逐字的固定免责声明")
    for tag in ("blockquote", "h1", "h4", "h5", "h6"):
        if re.search(r"<%s[\s>]" % tag, h, re.I):
            err("H13", "正文 HTML 不要用 <%s>（提示框和小标题都用 section）" % tag)
    if re.search(r'href\s*=\s*"#', h):
        err("H14", "不能有页内锚点 href=\"#…\"（草稿接口会拒绝）")
    if re.search(r"calc\(|@media", h):
        err("H15", "样式里有 calc() 或 @media，公众号会丢弃")
    for ph in ("TODO", "{{", "【待补", "（资料路径", "placeholder", "由 build.py 生成", "……（", "**", "](", "`", ":::"):
        if ph in seen_text:
            err("H16", "正文里残留占位符、工作标记或没被识别的 Markdown 记号：%s" % ph)
    if re.search(r"\[S\d", h):
        err("H19", "来源标记没被识别，原样漏进了正文：%s" % re.search(r"\[S\d[^\]]*\]?", h).group(0))
    check_numbers(base, "01-正文.html", re.sub(r"<[^>]+>", " ", h), "H20")
    check_words_kept("01-正文.html", html.unescape(re.sub(r"<[^>]+>", "", re.sub(r'<span style="[^"]*super;">[^<]*</span>', "", h))), blocks, "H21")
    plain_len = len(re.sub(r"<[^>]+>", "", h))
    if plain_len >= 20000 or len(h.encode("utf-8")) >= 1024 * 1024:
        err("H17", "正文超过公众号接口上限（去标签后须少于 2 万字符、小于 1M），当前 %d 字符" % plain_len)
    elif len(h) >= 20000:
        warn("H18", "含标签的 HTML 共 %d 字符，超过 2 万；官方没说明 2 万是否含标签，写草稿箱前要实测" % len(h))
    for m in re.finditer(r"<table", h):
        if "overflow-x:auto" not in h[max(0, m.start() - 120):m.start()]:
            err("H10", "表格外层缺少 overflow-x:auto 容器")
    if re.search(r"<img(?![^>]*alt=\"[^\"]+\")", h):
        warn("H12", "有图片缺 alt（图题）")


def check_docx(base, blocks):
    p = os.path.join(base, "02-正文.docx")
    if not os.path.exists(p):
        err("D00", "还没有 02-正文.docx，先跑 build.py")
        return
    with zipfile.ZipFile(p) as z:
        pics = len([n for n in z.namelist() if n.startswith("word/media/")])
        d = z.read("word/document.xml").decode("utf-8")
        st = z.read("word/styles.xml").decode("utf-8") if "word/styles.xml" in z.namelist() else ""
    try:
        ET.fromstring(d.encode("utf-8"))
    except ET.ParseError as e:
        err("D05", "Word 版内部格式坏了，可能打不开（%s）" % e)
    want = sum(b["type"] == "img" for b, _ in L.walk(blocks))
    if pics != want:
        err("D06", "源稿有 %d 张图，Word 版里只有 %d 张（图不存在，或不是 PNG、JPEG）" % (want, pics))
    if "<w:tbl>" in d or "<w:tbl " in d:
        err("D01", "Word 版里有表格（要求 0 表格）")
    for m in re.finditer(r"<w:rFonts ([^/]*)/>", d + st):
        a = m.group(1)
        ea = re.search(r'w:eastAsia="([^"]*)"', a)
        asc = re.search(r'w:ascii="([^"]*)"', a)
        if (ea and ea.group(1) != "楷体") or (asc and asc.group(1) != "Times New Roman"):
            err("D02", "Word 版字体不是 楷体 / Times New Roman：%s" % a)
            break
    check_numbers(base, "02-正文.docx", re.sub(r"<[^>]+>", "", d.replace("</w:p>", " ")), "D04")
    check_words_kept("02-正文.docx", html.unescape(re.sub(r"<[^>]+>", "", d)), blocks, "D07")
    if L.DISCLAIMER not in re.sub(r"<[^>]+>", "", d):
        err("D03", "Word 版里没有逐字的固定免责声明")


def check_package(base):
    """交付前查九件齐不齐（需求十二(一)）"""
    need = [("1 正文 HTML", "01-正文.html"), ("2 Word 版", "02-正文.docx"), ("3 备选标题", "03-备选标题.md"), ("4 内容摘要", "04-内容摘要.md"),
            ("5 传播文案", "05-传播文案.md"), ("8 来源清单", "08-来源清单.md"), ("9 审核记录", "09-审核记录.md")]
    for name, f in need:
        p = os.path.join(base, f)
        if not os.path.exists(p) or os.path.getsize(p) < 30:
            err("P01", "交付物缺失或为空：%s（%s）" % (name, f))
    art = L.read(os.path.join(base, "article.md"))
    if ":::formula" in art and not os.path.exists(os.path.join(base, "07-计算底稿.md")):
        err("P01", "有公式但缺 07-计算底稿.md")
    if "](charts/" in art and not [f for f in os.listdir(os.path.join(base, "charts")) if f.endswith(".html")]:
        err("P01", "图表缺可编辑源文件（charts/*.html）")
    p = os.path.join(base, "09-审核记录.md")
    rec = L.read(p) if os.path.exists(p) else ""
    for w in ("专业审核", "数据复核", "编辑审核", "冷读者"):
        m = re.search(r"^(#+)[^\n]*%s[^\n]*\n(.*)" % w, rec, re.S | re.M)
        sec = re.split(r"(?m)^#{1,%d} " % len(m.group(1)), m.group(2))[0] if m else ""  # 到同级或更高一级标题为止
        if len(sec.strip()) < 20:
            err("P02", "审核记录里没有「%s」一节，或内容是空的" % w)
        elif re.search(r"(?m)^[\s\-*>]*(?:状态|结果|结论)?[：:]?\s*(未做|未进行|没做|待做|尚未审|待审)(?!任何)(?!修改|改动|调整)", sec[:200]):
            err("P02", "「%s」还没做，不能算交付" % w)
    if not os.path.isdir(os.path.join(base, "来源存档")):
        warn("P03", "没有 来源存档/，以后规则改了没法回查当时依据")


def main():
    if len(sys.argv) < 2:
        sys.exit(print(__doc__) or 2)
    if sys.argv[1] == "--redline":
        if len(sys.argv) < 3:
            raise L.Bad("--redline 后面要写文件")
        text = L.read(sys.argv[2])
        if not text.strip():
            raise L.Bad("文件是空的：%s" % sys.argv[2])
        check_wording(("", x.strip()) for x in text.split("\n") if x.strip())
        if L.DISCLAIMER not in text:
            err("H11", "没有逐字的固定免责声明")
        print("红线机检 ｜ ERROR = %d ｜ WARN = %d" % (len(E), len(W)))
        for x in E:
            print("[ERROR %s] %s" % x)
        for x in W:
            print("[WARN  %s] %s" % x)
        print("机检没报不等于没问题：红线九条仍要逐句人读（references/03 第三节）。")
        sys.exit(1 if E else 0)
    extra = set(sys.argv[2:]) - {"--json", "--final", "--layout"}
    if extra or sys.argv[1].startswith("--"):
        raise L.Bad("用法：check.py <稿件目录>/article.md [--json] [--final | --layout]")
    src = os.path.abspath(sys.argv[1])
    base = os.path.dirname(src)
    meta, blocks, body = L.load(src)
    col = check_meta(meta)
    check_structure(meta, blocks, col)
    check_readability(blocks, col)
    check_wording(word_lines(meta, blocks, base))
    if L.DISCLAIMER in body:
        warn("L10", "免责声明由 build.py 自动加在文末，正文里不用再写一遍")
    sources = L.load_sources(src)
    check_sources(blocks, body, sources, base)
    check_formulas(blocks, base)
    check_charts(base)
    check_fresh(base, meta, blocks, body, sources)
    check_html(base, blocks)
    check_docx(base, blocks)
    if "--final" in sys.argv:
        check_package(base)
    if "--layout" in sys.argv:  # 只排版：稿子本身的篇幅、模块、来源登记不归排版管，列出来给人看
        keep = re.compile(r"[HDLGC]\d|M02|S0[123]$|S2[67]|R02|R09")
        W.extend((c, "（只排版，不拦）" + x) for c, x in E if not keep.match(c))
        E[:] = [(c, x) for c, x in E if keep.match(c)]
    n = L.count_chars(L.body_text(blocks))
    lines = ["校验报告 · %s" % os.path.basename(base), "栏目 %s ｜ 正文约 %d 字 ｜ ERROR = %d ｜ WARN = %d" % (col, n, len(E), len(W)), ""]
    lines += ["[ERROR %s] %s" % x for x in E]
    lines += ["[WARN  %s] %s" % x for x in W]
    if not E:
        lines.append("ERROR = 0。WARN 需逐条在 09-审核记录.md 里写明处理结果。")
    lines.append("")
    lines.append("注：机检只覆盖能自动判定的硬规则；红线里的「客户与在办项目、未公开信息、单一个案代表普遍口径」以及事实是否与原文一致，必须由人对照来源核。")
    rep = "\n".join(lines)
    open(os.path.join(base, "校验报告.txt"), "w", encoding="utf-8").write(rep + "\n")
    if "--json" in sys.argv:
        print(json.dumps({"errors": E, "warns": W, "chars": n}, ensure_ascii=False, indent=1))
    else:
        print(rep)
    sys.exit(1 if E else 0)


if __name__ == "__main__":
    try:
        main()
    except L.Bad as e:
        print("没查成：%s" % e, file=sys.stderr)
        sys.exit(2)
