"""远行资本市场点评 · 稿件源文件（article.md）解析与公共规则。只用标准库。

源文件写法（受限 Markdown）：
---
column: A                # A/B/C/D
title: 主标题
titles:                  # 备选标题，至少 5 个（含主标题）
  - ...
summary: 内容摘要 100–150 字
cutoff: 2026年12月26日    # 资料截止日期
moments: 朋友圈转发文案
cover: 封面文字方案
tax: false               # 选题是否涉及税务
---
## 二级标题        ### 三级标题（最多到三级；文章标题算一级）
普通段落；**加粗**；来源标记 [S3] 或 [S3:p112]；内容性质标签 【政策明确】【专业解读】【有待明确】
- 无序列表        1. 有序列表
:::box 👤 适用对象        （提示框，图标须在统一图标体系内）
...
:::
:::case 虚构案例：标题     （虚构案例/情景假设框）
:::formula               （公式单独成行）
:::table 表题            （管道表格；HTML 里超过 3 列自动改成卡片，Word 里一律改成字段条目）
![图题](charts/xxx.png)
"""
import html, io, json, os, re, zipfile

PRIMARY = "#0F4C81"
DISCLAIMER = "本文基于公开信息整理，仅供交流参考，不构成法律意见或投资建议。"
TAX_DISCLAIMER = "具体处理应结合交易事实、相关文件及届时有效的法律政策进行个案分析。"
ICONS = {
    "👤": "适用对象", "🧭": "判断标准", "🔄": "生命周期", "💰": "成本与现金流", "📊": "数据分析",
    "📅": "时间期限", "⚖": "法律视角", "🔍": "信息与证据", "⚠": "风险提示", "✅": "行动建议",
}
LABELS = ["【政策明确】", "【专业解读】", "【有待明确】"]
WORD_RANGE = {"A": (1500, 3000), "B": (2500, 4500), "C": (1200, 2500), "D": (800, 1500)}
SRC_RE = re.compile(r"\[S(\d+)(?::p([0-9A-Za-z.\-–,、]+))?\]")


# 有序列表：「1. 」或「1、」。「2023、2024及2025年度」「23.57%」不是列表
OL_RE = re.compile(r"^\s*(\d{1,3})(?:\.\s+|、(?!\d)\s*)")
UL_RE = re.compile(r"^\s*[-*]\s+")


class Bad(Exception):
    """文件读不了、格式坏了：没查成，退出码 2"""


def read(path):
    """读文本：UTF-8（带不带 BOM 都行）→ GB18030 → docx 抽正文；去掉 Word 不接受的控制字符"""
    try:
        data = open(path, "rb").read()
    except OSError as e:
        raise Bad("读不了文件：%s（%s）" % (path, e.strerror))
    if data[:2] == b"PK":
        try:
            x = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode("utf-8")
        except Exception:
            raise Bad("不是能读的文本或 Word 文件：%s" % path)
        x = re.sub(r"<w:(?:tab|br)\b[^>]*/>", " ", x)
        return "\n".join(html.unescape("".join(re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", p))) for p in x.split("</w:p>"))
    for enc in ("utf-8-sig", "gb18030"):
        try:
            t = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise Bad("认不出编码，另存为 UTF-8 再试：%s" % path)
    if "\x00" in t:
        raise Bad("不是文本文件（或是 UTF-16），另存为 UTF-8 再试：%s" % path)
    return re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f]", "", t.replace("\r\n", "\n").replace("\r", "\n"))


def unquote(v):
    v = v.strip()
    return v[1:-1] if len(v) > 1 and v[0] == v[-1] and v[0] in "\"'" else v


def read_front(text):
    m = re.match(r"^\s*---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", text, re.S)
    if not m:
        return {}, text
    meta, key, fold = {}, None, None
    for line in m.group(1).split("\n"):
        kv = re.match(r"^([A-Za-z_]+):\s*(.*)$", line)
        if fold is not None and not kv:  # 「key: |」「key: >」后面缩进的多行
            if line.strip():
                fold.append(line.strip())
                meta[key] = "\n".join(fold)
            continue
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        li = re.match(r"^\s*-\s+(.*)$", line)
        if li and key:
            meta.setdefault(key, [])
            if isinstance(meta[key], list):
                meta[key].append(unquote(li.group(1)))
            continue
        if kv:
            key, val, fold = kv.group(1), kv.group(2).strip(), None
            if re.fullmatch(r"[|>][+-]?", val):
                fold, meta[key] = [], ""
            else:
                meta[key] = [] if val == "" else unquote(val)
    return meta, text[m.end():]


def cells(line):
    """拆一行表格；「\\|」是格子里的竖线，不是分隔"""
    s = re.sub(r"^\|", "", line.strip())
    s = re.sub(r"(?<!\\)\|$", "", s)
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]


def parse_blocks(body):
    """返回块列表：dict(type=h2|h3|h4|p|ul|ol|box|case|formula|table|img, ...)"""
    lines, i, out = body.split("\n"), 0, []

    def flush_para(buf):
        if buf:
            out.append({"type": "p", "text": " ".join(s.strip() for s in buf).strip()})
            buf.clear()

    buf = []
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if s.startswith(":::") and len(s) > 3:
            flush_para(buf)
            head = s[3:].strip()
            kind, _, title = head.partition(" ")
            inner = []
            i += 1
            depth = 1  # 允许嵌套（如 :::case 里放 :::formula）
            while i < len(lines):
                t = lines[i].strip()
                if t == ":::":
                    depth -= 1
                    if depth == 0:
                        break
                elif t.startswith(":::"):
                    depth += 1
                inner.append(lines[i])
                i += 1
            closed = i < len(lines)
            i += 1
            title = title.strip()
            if not closed:
                out.append({"type": "bad", "why": "「:::%s」没有用 ::: 收尾，后面的内容都被它吞了" % head})
            if kind == "formula":
                out.append({"type": "formula", "lines": [x.strip() for x in inner if x.strip()]})
            elif kind == "table":
                body = [x for x in inner if x.strip() and not re.match(r"^\s*\|?[\s:\-|]*-[\s:\-|]*$", x)]
                rows = [cells(x) for x in body if "|" in x]
                out.append({"type": "table", "title": title, "rows": rows, "stray": [x.strip() for x in body if "|" not in x]})
            elif kind in ("box", "case"):
                icon = ""
                if kind == "box":
                    icon, _, title = title.partition(" ")
                out.append({"type": kind, "icon": icon.replace("\ufe0f", ""), "title": title.strip(),
                            "blocks": parse_blocks("\n".join(inner))})
            else:
                out.append({"type": "p", "text": "\n".join(inner)})
            continue
        if not s:
            flush_para(buf)
        elif re.match(r"^#{2,5}\s", s):
            flush_para(buf)
            n = len(s) - len(s.lstrip("#"))
            out.append({"type": "h%d" % n, "text": s[n:].strip()})
        elif s.startswith("# "):
            flush_para(buf)
            out.append({"type": "h1", "text": s[2:].strip()})
        elif re.match(r"^!\[.*\]\(.*\)$", s):
            flush_para(buf)
            m = re.match(r"^!\[(.*)\]\((.*)\)$", s)
            out.append({"type": "img", "alt": m.group(1), "src": m.group(2)})
        elif UL_RE.match(s) or OL_RE.match(s):
            flush_para(buf)
            kind = "ul" if UL_RE.match(s) else "ol"
            items, start = [], int(OL_RE.match(s).group(1)) if kind == "ol" else 1
            while i < len(lines):
                t = lines[i].strip()
                if not t:  # 有序列表各项之间空一行，序号接得上就还是同一个列表
                    j = i
                    while j < len(lines) and not lines[j].strip():
                        j += 1
                    nx = OL_RE.match(lines[j]) if j < len(lines) and kind == "ol" else None
                    if nx and int(nx.group(1)) == start + len(items):
                        i = j
                        continue
                    break
                if UL_RE.match(t) or OL_RE.match(t):
                    items.append((UL_RE if UL_RE.match(t) else OL_RE).sub("", t, count=1))
                elif lines[i].startswith("  "):
                    items[-1] += t
                else:
                    break
                i += 1
            out.append({"type": kind, "items": items, "start": start})
            continue
        elif s.startswith("|"):
            flush_para(buf)
            out.append({"type": "rawtable", "text": s})
        else:
            buf.append(s)
        i += 1
    flush_para(buf)
    return out


def load(path):
    meta, body = read_front(read(path))
    return meta, parse_blocks(body), body


def walk(blocks, inside=None):
    """深度遍历，产出 (块, 所在容器块或 None)"""
    for b in blocks:
        yield b, inside
        if b["type"] in ("box", "case"):
            yield from walk(b["blocks"], b)


def pieces(b):
    """一个块里读者看得到的每一段字（容器只给标题，里面的块由 walk 另外走到）"""
    t = b["type"]
    if t == "table":
        return [b["title"]] * bool(b["title"]) + [c for r in b["rows"] for c in r if c]
    if t in ("box", "case"):
        return [b["title"]] * bool(b["title"])
    return {"formula": b.get("lines"), "ul": b.get("items"), "ol": b.get("items"), "img": [b.get("alt", "")], "bad": []}.get(t) or ([b["text"]] if b.get("text") else [])


def plain(text):
    """去掉标记后的可读文本（用于数字数）"""
    t = SRC_RE.sub("", text)
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)
    return t


def count_chars(text):
    """中文按字、英文数字按连续串算 1，近似公众号后台字数口径"""
    t = plain(text)
    cjk = len(re.findall(r"[\u4e00-\u9fff]", t))
    latin = len(re.findall(r"[A-Za-z0-9][A-Za-z0-9.,%+\-]*", t))
    return cjk + latin


def body_text(blocks):
    parts = []
    for b, _ in walk(blocks):
        if b["type"] in ("p", "h2", "h3", "h4"):
            parts.append(b["text"])
        elif b["type"] in ("ul", "ol"):
            parts += b["items"]
        elif b["type"] == "formula":
            parts += b["lines"]
        elif b["type"] == "table":
            parts += [" ".join(r) for r in b["rows"]]
        elif b["type"] in ("box", "case"):
            parts.append(b["title"])
    return "\n".join(parts)


def load_sources(article_path):
    p = os.path.join(os.path.dirname(os.path.abspath(article_path)), "sources.json")
    if not os.path.exists(p):
        return None
    try:
        d = json.loads(read(p))
    except ValueError as e:
        raise Bad("sources.json 不是合法的 JSON：%s" % e)
    ss = d.get("sources") if isinstance(d, dict) else d
    if not isinstance(ss, list) or not all(isinstance(s, dict) for s in ss):
        raise Bad("sources.json 要写成 {\"sources\": [{…}, …]}")
    return {"sources": [{k: "" if v is None else str(v) for k, v in s.items()} for s in ss]}
