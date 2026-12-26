#!/usr/bin/env python3
"""稿件机检：对 article.md、sources.json、01-正文.html、02-正文.docx 跑硬规则，输出 ERROR / WARN。只用标准库。
用法: python3 check.py <稿件目录>/article.md [--json] [--final]     --final 交付前用：加查九件交付物和四项审核记录齐不齐
      python3 check.py --redline <任意纯文本稿>     只查红线、措辞、格式和文中算式（审外来稿用，不要求稿件头和来源清单，不写文件）
退出码: 0 = ERROR 为 0；1 = 有 ERROR。结果同时写入同目录 校验报告.txt
ERROR = 需求文档写明的硬性要求没满足；WARN = 需要人看一眼再决定（脚本不替人下结论）。
规则出处见 references/checks.md（每条对应需求文档章节）。
"""
import json, os, re, sys, zipfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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
    if "h5" in types:
        err("S02", "标题层级超过三级（出现 #####）")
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


def check_inline_math(t):
    """正文句子里的算式：把「算式＝结果」抠出来复算"""
    for m in re.finditer(r"([(（\d][\d,，.()（）%％＋+－\-×*÷/]*[＋+－\-×*÷/][\d,，.()（）%％＋+－\-×*÷/]*)\s*[＝=≈]\s*([\d,，.]+\s*[%％]?)", t):
        try:
            a, b = (eval(norm_expr(x), {"__builtins__": {}}, {}) for x in m.groups())
        except Exception:
            continue
        r = m.group(2)
        k = 100 if re.search(r"[%％]", r) else 1
        dec = len((re.search(r"\.(\d+)", r) or [None, ""])[1])
        if abs(a - b) * k > 0.5 * 10 ** -dec + 1e-9:
            err("C03", "句中算式复算不一致：%s（左边算得 %s）" % (m.group(0), fmt(a)))


def check_wording(blocks, body):
    for t, b, inside in all_text_blocks(blocks):
        check_inline_math(t)
        for w in WL["hearsay"]:
            if w in t:
                warn("L11", "传闻或无来源说法「%s」：%s" % (w, short(t)))
        for w in WL["absolute"]:
            if w in t:
                err("L01", "绝对化／恐吓式表述「%s」：%s" % (w, short(t)))
        for w in WL["policy_tone"]:
            if w in t:
                err("L02", "政策定性用语「%s」：%s" % (w, short(t)))
        for w in WL["identity"]:
            if re.search(w, t):
                err("L03", "疑似身份标识或客户／在办项目信息（/%s/）：%s" % (w, short(t)))
        for w in WL["predict"]:
            if re.search(w, t):
                warn("L04", "疑似预测股价／估值／发行或审批结果（/%s/），请人工判断：%s" % (w, short(t)))
        for w in WL["marketing"]:
            if w in t:
                warn("L05", "营销／诱导用语「%s」：%s" % (w, short(t)))
        for w in WL["gossip"]:
            if re.search(w, t):
                warn("L08", "疑似八卦／私德内容（/%s/），请人工判断：%s" % (w, short(t)))
        # 日期与文号格式
        if re.search(r"[〇零一二三四五六七八九]{4}年", t):
            err("L06", "禁用汉字纪年：%s" % short(t))
        tt = re.sub(r"https?://\S+", "", t)
        if re.search(r"(?<![\d.])(19|20)\d{2}[-/.]\d{1,2}[-/.]\d{1,2}(?!\d)", tt):
            err("L06", "日期要写成「2023年3月31日」：%s" % short(t))
        if re.search(r"[\[（(【]\s*(19|20)\d{2}\s*[\]）)】]\s*(第\s*)?\d+\s*号", tt):
            err("L07", "文号年份要用六角括号，如〔2023〕43号：%s" % short(t))
    for w in WL["buzz"]:
        c = body.count(w)
        if c >= 2:
            warn("L09", "空泛词「%s」出现 %d 次" % (w, c))


NUM_UNIT = re.compile(r"\d[\d,，.]*\s*(%|％|万|亿|港元|美元|人民币|元|股|倍|个百分点)")
RULE_REF = re.compile(r"第\s*[\d.A-Z]+\s*[条章]|Rule\s*\d|〔\d{4}〕\d+号")


def check_sources(blocks, body, sources):
    used = {m.group(1) for m in L.SRC_RE.finditer(body)}
    if sources is None:
        err("R01", "缺 sources.json（来源清单）")
        return
    by = {str(s.get("id", "")).lstrip("S"): s for s in sources.get("sources", [])}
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


def norm_expr(s):
    s = s.replace("，", ",").replace("－", "-").replace("–", "-").replace("—", "-").replace("＋", "+").replace("×", "*").replace("÷", "/").replace("％", "%")
    s = s.replace("（", "(").replace("）", ")")
    s = re.sub(r"(\d),(?=\d{3})", r"\1", s)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", s)
    s = re.sub(r"[^\d.+\-*/()]", "", s)
    return s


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
            vals = []
            for p in parts:
                e_ = norm_expr(p)
                if not e_ or not re.search(r"\d", e_):
                    vals.append(None)
                    continue
                try:
                    vals.append(eval(e_, {"__builtins__": {}}, {}))
                except Exception:
                    vals.append(None)
            nums = [v for v in vals if v is not None]
            approx = "≈" in ln
            ok = len(nums) >= 2
            if ok and approx:  # 约数：按写出来的小数位四舍五入后必须相等
                last = re.findall(r"\d[\d,]*(?:\.(\d+))?\s*(%|％)?", parts[-1])
                dec, pct = (len(last[0][0]), bool(last[0][1])) if last else (0, False)
                k = 100 if pct else 1
                ok = all(abs(v * k - nums[-1] * k) <= 0.5 * 10 ** -dec + 1e-9 for v in nums)
            elif ok:
                ok = all(abs(v - nums[0]) <= 1e-9 * max(1, abs(nums[0])) for v in nums)
            if len(nums) < 2:
                warn("C01", "公式两边有一侧不是纯算式，无法复核：%s" % ln)
            elif not ok:
                err("C02", "公式复算不一致：%s（各段算得 %s）" % (ln, " / ".join(fmt(v) for v in nums)))
            rows.append((ln, nums, ok))
    if rows:
        out = ["# 计算底稿（由 check.py 从正文公式块复算生成，勿手改）", "",
               "口径：把公式行按等号拆开，每一段去掉单位后独立计算，各段结果一致才算通过；带「≈」的，按正文写出的小数位四舍五入后必须相等。百分数在下面按小数列出（0.2357＝23.57%）。", ""]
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
        h = re.sub(r"/\*.*?\*/|<!--.*?-->", "", open(os.path.join(d, f), encoding="utf-8").read(), flags=re.S)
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
    import html as _h
    from collections import Counter
    pat = r"\d[\d,]*(?:\.\d+)?%?"
    body = open(os.path.join(base, "article.md"), encoding="utf-8").read().split("---", 2)[-1]
    body = re.sub(r"\[S\d+[^\]]*\]|\]\([^)]*\)", " ", body)
    body = re.sub(r"(?m)^\s*\d+(?:\.\s+|、)", "", body)
    miss = Counter(re.findall(pat, body)) - Counter(re.findall(pat, _h.unescape(out_text)))
    if miss:
        err(code, "%s 里少了源稿的数字：%s（多半是排版脚本改坏了，逐处核对）" % (name, "、".join(list(miss)[:8])))


def check_html(base):
    p = os.path.join(base, "01-正文.html")
    if not os.path.exists(p):
        err("H00", "还没有 01-正文.html，先跑 build.py")
        return
    h = open(p, encoding="utf-8").read()
    if os.path.getmtime(p) < os.path.getmtime(os.path.join(base, "article.md")):
        err("H00", "01-正文.html 比 article.md 旧，重新跑 build.py")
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
    for ph in ("TODO", "{{", "【待补", "（资料路径", "placeholder"):
        if ph in h:
            err("H16", "正文里残留占位符或工作标记：%s" % ph)
    if re.search(r"\[S\d", h):
        err("H19", "来源标记没被识别，原样漏进了正文：%s" % re.search(r"\[S\d[^\]]*\]?", h).group(0))
    check_numbers(base, "01-正文.html", re.sub(r"<[^>]+>", " ", h), "H20")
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


def check_docx(base):
    p = os.path.join(base, "02-正文.docx")
    if not os.path.exists(p):
        err("D00", "还没有 02-正文.docx，先跑 build.py")
        return
    with zipfile.ZipFile(p) as z:
        d = z.read("word/document.xml").decode("utf-8")
        st = z.read("word/styles.xml").decode("utf-8") if "word/styles.xml" in z.namelist() else ""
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
    art = open(os.path.join(base, "article.md"), encoding="utf-8").read()
    if ":::formula" in art and not os.path.exists(os.path.join(base, "07-计算底稿.md")):
        err("P01", "有公式但缺 07-计算底稿.md")
    if "](charts/" in art and not [f for f in os.listdir(os.path.join(base, "charts")) if f.endswith(".html")]:
        err("P01", "图表缺可编辑源文件（charts/*.html）")
    p = os.path.join(base, "09-审核记录.md")
    rec = open(p, encoding="utf-8").read() if os.path.exists(p) else ""
    for w in ("专业审核", "数据复核", "编辑审核", "冷读者"):
        m = re.search(r"^#+[^\n]*%s[^\n]*\n(.*?)(?=^#+ |\Z)" % w, rec, re.S | re.M)
        if not m or len(m.group(1).strip()) < 20:
            err("P02", "审核记录里没有「%s」一节，或内容是空的" % w)
        elif re.search(r"未做|未进行|没做|待做|尚未审|待审", m.group(1)[:200]):
            err("P02", "「%s」还没做，不能算交付" % w)
    if not os.path.isdir(os.path.join(base, "来源存档")):
        warn("P03", "没有 来源存档/，以后规则改了没法回查当时依据")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    if sys.argv[1] == "--redline":
        text = open(sys.argv[2], encoding="utf-8").read()
        blocks = [{"type": "p", "text": x.strip()} for x in text.split("\n") if x.strip()]
        check_wording(blocks, text)
        if L.DISCLAIMER not in text:
            err("H11", "没有逐字的固定免责声明")
        print("红线机检 ｜ ERROR = %d ｜ WARN = %d" % (len(E), len(W)))
        for x in E:
            print("[ERROR %s] %s" % x)
        for x in W:
            print("[WARN  %s] %s" % x)
        print("机检没报不等于没问题：红线九条仍要逐句人读（references/03 第三节）。")
        sys.exit(1 if E else 0)
    src = os.path.abspath(sys.argv[1])
    base = os.path.dirname(src)
    meta, blocks, body = L.load(src)
    col = check_meta(meta)
    check_structure(meta, blocks, col)
    check_readability(blocks, col)
    check_wording(blocks, body)
    if L.DISCLAIMER in body:
        warn("L10", "免责声明由 build.py 自动加在文末，正文里不用再写一遍")
    check_sources(blocks, body, L.load_sources(src))
    check_formulas(blocks, base)
    check_charts(base)
    check_html(base)
    check_docx(base)
    if "--final" in sys.argv:
        check_package(base)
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
    main()
