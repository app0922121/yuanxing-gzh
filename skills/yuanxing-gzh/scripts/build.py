#!/usr/bin/env python3
"""article.md → 公众号正文 HTML（仅内联 CSS）＋ Word 版（楷体 / Times New Roman，0 表格）。只用标准库。
用法: python3 build.py <稿件目录>/article.md
产出（同目录）: 01-正文.html  02-正文.docx  04-内容摘要.md  05-传播文案.md  08-来源清单.md  预览.html（带手机宽度外框，仅本地看，不交付）
页码写在哪：HTML 正文只留来源编号，页码收在文末参考资料；Word 版逐句带页码，给审稿人核对用
同名文件已存在时，旧版先收进 _历史版本/<时间>/
"""
import html, os, re, shutil, struct, sys, time, zipfile
from itertools import zip_longest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import yxlib as L

P = L.PRIMARY
INK, SUB, TINT, LINE, RISK = "#333333", "#666666", "#F2F6FA", "#D9E2EC", "#B5442E"
BASE = "font-size:16px;line-height:1.8;color:%s;" % INK  # 只写在最外层；段落继承，不逐段重复（公众号正文上限 2 万字符）
S = {
    "wrap": BASE + "letter-spacing:0.5px;padding:0 4px;word-break:break-word;",
    "p": "margin:0 0 16px 0;",
    "h2": "font-size:19px;line-height:1.5;font-weight:bold;color:%s;margin:36px 0 16px 0;padding-left:10px;border-left:4px solid %s;" % (P, P),
    "h3": "font-size:17px;line-height:1.6;font-weight:bold;color:%s;margin:24px 0 12px 0;" % INK,
    "h4": "font-weight:bold;color:%s;margin:16px 0 8px 0;" % P,
    "li": "margin:0 0 8px 0;",
    "box": "margin:20px 0;padding:14px 14px 2px 14px;background-color:%s;border-radius:6px;" % TINT,
    "boxh": "font-weight:bold;color:%s;margin:0 0 10px 0;" % P,
    "case": "margin:20px 0;padding:14px 14px 2px 14px;border:1px dashed %s;border-radius:6px;" % P,
    "formula": "margin:12px 0 16px 0;padding:10px 12px;background-color:#FAFAFA;border-left:3px solid %s;font-size:15px;line-height:1.8;color:%s;" % (LINE, INK),
    "cap": "font-size:14px;line-height:1.6;color:%s;margin:6px 0 20px 0;text-align:center;" % SUB,
    "card": "margin:0 0 10px 0;padding:10px 12px;border:1px solid %s;border-radius:6px;" % LINE,
    "cardh": "font-weight:bold;color:%s;margin:0 0 4px 0;" % P,
    "cardp": "font-size:15px;margin:0;",
    "th": "font-size:14px;line-height:1.6;padding:8px 6px;border:1px solid %s;background-color:%s;color:%s;font-weight:bold;text-align:left;" % (LINE, TINT, P),
    "td": "font-size:14px;line-height:1.6;padding:8px 6px;border:1px solid %s;color:%s;text-align:left;vertical-align:top;" % (LINE, INK),
    "tag": "color:%s;" % P,
    "tagq": "color:%s;" % RISK,
    "sup": "font-size:11px;color:%s;vertical-align:super;" % SUB,
    "small": "font-size:14px;line-height:1.7;color:%s;word-break:break-all;" % SUB,
}


def inline(t, src_no):
    t = html.escape(t, quote=False)
    t = re.sub(r"\*\*(.+?)\*\*", r'<strong>\1</strong>', t)
    for lab in L.LABELS:
        t = t.replace(lab, '<span style="%s">%s</span>' % (S["tagq"] if lab == "【有待明确】" else S["tag"], lab))

    def rep(m):
        n = src_no.get(m.group(1), m.group(1))
        return '<span style="%s">[%s]</span>' % (S["sup"], n)
    # 标点挪到来源标记前面，避免标点单独掉到下一行；相邻的同一来源只标一次
    t = re.sub(r"\s*((?:\[S\d+(?::p[^\]]+)?\]\s*)+)([。；，、])", r"\2\1", t)
    t = L.SRC_RE.sub(rep, t)
    return re.sub(r'(<span style="[^"]*super;">\[[^\]]*\]</span>)(\s*\1)+', r"\1", t)


def render(blocks, src_no, depth=0):
    o = []
    for b in blocks:
        t = b["type"]
        if t in ("h2", "h3", "h4"):
            o.append('<section style="%s">%s</section>' % (S[t], inline(b["text"], src_no)))
        elif t == "p":
            o.append('<p style="%s">%s</p>' % (S["p"], inline(b["text"], src_no)))
        elif t in ("ul", "ol"):
            for k, it in enumerate(b["items"], 1):
                mark = "•" if t == "ul" else "%d." % (b["start"] + k - 1)
                o.append('<p style="%spadding-left:1.1em;text-indent:-1.1em;">%s %s</p>'
                         % (S["li"], mark, inline(it, src_no)))
        elif t == "box":
            o.append('<section style="%s"><p style="%s">%s %s</p>%s</section>'
                     % (S["box"], S["boxh"], b["icon"], inline(b["title"], src_no), render(b["blocks"], src_no, depth + 1)))
        elif t == "case":
            o.append('<section style="%s"><p style="%s">%s</p>%s</section>'
                     % (S["case"], S["boxh"], inline(b["title"], src_no), render(b["blocks"], src_no, depth + 1)))
        elif t == "formula":
            o.append('<section style="%s">%s</section>' % (S["formula"], "<br>".join(inline(x, src_no) for x in b["lines"])))
        elif t == "img":
            o.append('<p style="margin:20px 0 0 0;text-align:center;"><img src="%s" alt="%s" style="max-width:100%%;height:auto;"></p><p style="%s">%s</p>'
                     % (html.escape(b["src"]), html.escape(b["alt"]), S["cap"], html.escape(b["alt"])))
        elif t == "table":
            rows = b["rows"]
            if not rows:
                continue
            if b["title"]:
                o.append('<p style="%s">%s</p>' % (S["boxh"], inline(b["title"], src_no)))
            head, data = rows[0], rows[1:]
            if len(head) <= 3:
                trs = ["<tr>%s</tr>" % "".join('<th style="%s">%s</th>' % (S["th"], inline(c, src_no)) for c in head)]
                for r in data:
                    trs.append("<tr>%s</tr>" % "".join('<td style="%s">%s</td>' % (S["td"], inline(c, src_no)) for c in r))
                o.append('<section style="overflow-x:auto;margin:0 0 20px 0;"><table style="width:100%%;border-collapse:collapse;table-layout:fixed;">%s</table></section>' % "".join(trs))
            else:  # 手机端过宽：一行一张卡片
                for r in data:
                    body = "".join('<p style="%s"><span style="color:%s;">%s：</span>%s</p>' % (S["cardp"], SUB, inline(h, src_no), inline(c, src_no))
                                   for h, c in zip_longest(head[1:], r[1:], fillvalue=""))
                    o.append('<section style="%s"><p style="%s">%s</p>%s</section>' % (S["card"], S["cardh"], inline(r[0], src_no), body))
    return "\n".join(o)


def source_numbering(body, sources):
    """按正文首次出现顺序给来源编号"""
    order = []
    for m in L.SRC_RE.finditer(body):
        if m.group(1) not in order:
            order.append(m.group(1))
    if sources:
        for s in sources.get("sources", []):
            sid = str(s.get("id", "")).lstrip("S")
            if sid and sid not in order:
                order.append(sid)
    return {sid: i for i, sid in enumerate(order, 1)}


def sources_blocks(meta, sources, src_no, body):
    """文末：参考资料、资料截止日期、免责声明（由脚本生成，保证逐字）"""
    lines = []
    by_id = {str(s.get("id", "")).lstrip("S"): s for s in (sources or {}).get("sources", [])}
    pages, seen = {}, {}
    for m in L.SRC_RE.finditer(body):
        if m.group(2) and m.group(2) not in pages.setdefault(m.group(1), []):
            pages[m.group(1)].append(m.group(2))
    for sid, n in sorted(src_no.items(), key=lambda x: x[1]):
        s = by_id.get(sid)
        if not s:
            lines.append("[%d] （来源 S%s 未登记）" % (n, sid))
            continue
        pg = pages.get(sid, [])
        pg = sorted({x.strip() for p in pg for x in re.split(r"[、,，]", p) if x.strip()}, key=lambda x: [int(y) if y.isdigit() else y for y in re.split(r"(\d+)", x)])
        tail = ("引用页：%s。" % "、".join(pg)) if pg else ""
        doc, sep, part = s.get("title", "").partition(" — ")
        if sep and doc in seen:  # 同一份文件的其他章节：只写章节、页码、链接
            lines.append("[%d] 同 [%d] 文件 — %s。%s%s" % (n, seen[doc], part, tail, s.get("url", "")))
            continue
        if sep:
            seen[doc] = n
        seg = [s.get("title", "")]
        for k, lab in (("issuer", ""), ("doc_no", ""), ("published", "发布日期："), ("effective", "实施日期：")):
            v = s.get(k, "")
            # 需求十(二)：编号、发布日期、实施日期没有也要写明，读者才分得清是没有还是漏了
            if not v:
                v = "未载明"
            if k == "doc_no" and v.startswith(("不适用", "未载明")):
                lab = "文件编号："
            if v not in seg[0]:
                seg.append(lab + v)
        lines.append("[%d] %s。%s%s" % (n, "，".join(x for x in seg if x), tail, s.get("url", "")))
    return lines


def source_list_md(meta, sources, src_no, body):
    """08-来源清单.md：需求十(二) 的字段逐条列全，和正文编号一致"""
    out = ["# 来源清单", "", "资料截止日期：%s。编号与正文、文末参考资料一致。" % meta.get("cutoff", ""), ""]
    pages = {}
    for m in L.SRC_RE.finditer(body):
        if m.group(2) and m.group(2) not in pages.setdefault(m.group(1), []):
            pages[m.group(1)].append(m.group(2))
    by_id = {str(s.get("id", "")).lstrip("S"): s for s in (sources or {}).get("sources", [])}
    for sid, n in sorted(src_no.items(), key=lambda x: x[1]):
        s = by_id.get(sid, {})
        out.append("## [%d] %s" % (n, s.get("title", "未登记")))
        for k, lab in (("issuer", "发布机关"), ("doc_no", "文件编号"), ("published", "发布日期"), ("effective", "实施日期"), ("url", "官方链接"),
                       ("checked", "核查日期"), ("kind", "来源类型"), ("read", "阅读情况"), ("local", "本地存档")):
            out.append("- %s：%s" % (lab, s.get(k) or "未填"))
        out.append("- 正文引用页：%s" % ("、".join("p" + p for p in pages.get(sid, [])) or "未标页码"))
        out.append("")
    return "\n".join(out)


def build_html(meta, blocks, body, sources):
    src_no = source_numbering(body, sources)
    o = ['<section style="%s">' % S["wrap"], render(blocks, src_no)]
    o.append('<section style="%s">参考资料</section>' % S["h2"])
    ref = [html.escape(ln, quote=False) for ln in sources_blocks(meta, sources, src_no, body)] + ["资料截止日期：%s" % html.escape(str(meta.get("cutoff", "")))]
    o.append('<section style="%s">%s</section>' % (S["small"], "<br>".join(ref)))
    disc = L.DISCLAIMER + (L.TAX_DISCLAIMER if str(meta.get("tax", "")).lower() == "true" else "")
    o.append('<section style="margin:24px 0 0 0;padding:12px 14px;border-top:1px solid %s;"><p style="font-size:14px;line-height:1.7;color:%s;margin:0;">%s</p></section>' % (LINE, SUB, disc))
    o.append("</section>")
    return "\n".join(o), src_no


# ---------- Word（最小 OOXML，0 表格） ----------
def emu_size(path, max_w=5400000, max_h=8000000):
    """图在 Word 里的宽高：PNG、JPEG；太宽或太高（版心约 24.6 厘米）等比缩小"""
    w = h = None
    d = open(path, "rb").read()
    if d[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", d[16:24])
    elif d[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(d) and d[i] == 0xFF:
            if d[i + 1] == 0xFF:
                i += 1
                continue
            if 0xC0 <= d[i + 1] <= 0xCF and d[i + 1] not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", d[i + 5:i + 9])
                break
            i += 2 + struct.unpack(">H", d[i + 2:i + 4])[0]
    if not w or not h:
        return None
    k = min(1, max_w / (w * 9525), max_h / (h * 9525))
    return int(w * 9525 * k), int(h * 9525 * k)


def ext(path):
    return ".jpg" if open(path, "rb").read(2) == b"\xff\xd8" else ".png"


def x(t):
    return html.escape(t, quote=False)


def runs(t, src_no, bold=False, color=None, size=None):
    out = []
    t = L.SRC_RE.sub(lambda m: "〔%s%s〕" % (src_no.get(m.group(1), m.group(1)), ("·p" + m.group(2)) if m.group(2) else ""), t)
    for i, part in enumerate(re.split(r"\*\*(.+?)\*\*", t)):
        if not part:
            continue
        b = bold or i % 2 == 1
        rpr = '<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="楷体" w:cs="Times New Roman"/>'
        if b:
            rpr += "<w:b/>"
        if color:
            rpr += '<w:color w:val="%s"/>' % color
        if size:
            rpr += '<w:sz w:val="%d"/><w:szCs w:val="%d"/>' % (size, size)
        out.append('<w:r><w:rPr>%s</w:rPr><w:t xml:space="preserve">%s</w:t></w:r>' % (rpr, x(part)))
    return "".join(out)


def para(inner, before=0, after=120, indent=0, hanging=0, keep=False):
    ppr = '<w:spacing w:before="%d" w:after="%d" w:line="360" w:lineRule="auto"/>' % (before, after)
    if indent or hanging:
        ppr += '<w:ind w:left="%d" w:hanging="%d"/>' % (indent, hanging)
    if keep:
        ppr = "<w:keepNext/>" + ppr
    return "<w:p><w:pPr>%s</w:pPr>%s</w:p>" % (ppr, inner)


def docx_blocks(blocks, src_no, media, base, ind=0):
    o = []
    for b in blocks:
        t = b["type"]
        if t == "h2":
            o.append(para(runs(b["text"], src_no, True, "0F4C81", 30), 280, 120, keep=True))
        elif t == "h3":
            o.append(para(runs(b["text"], src_no, True, None, 26), 200, 100, keep=True))
        elif t == "h4":
            o.append(para(runs(b["text"], src_no, True, "0F4C81", 24), 120, 80, keep=True))
        elif t == "p":
            o.append(para(runs(b["text"], src_no), indent=ind))
        elif t in ("ul", "ol"):
            for k, it in enumerate(b["items"], 1):
                mark = "• " if t == "ul" else "%d. " % (b["start"] + k - 1)
                o.append(para(runs(mark + it, src_no), after=60, indent=ind + 360, hanging=360))
        elif t in ("box", "case"):
            title = ((b["icon"] + " ") if b.get("icon") else "") + b["title"]
            o.append(para(runs(title, src_no, True, "0F4C81"), 160, 80, indent=ind, keep=True))
            o += docx_blocks(b["blocks"], src_no, media, base, ind + 240)
        elif t == "formula":
            for ln in b["lines"]:
                o.append(para(runs(ln, src_no), after=60, indent=ind + 480))
        elif t == "table":  # 0 表格：改写为紧凑字段条目
            rows = b["rows"]
            if b["title"]:
                o.append(para(runs(b["title"], src_no, True, "0F4C81"), 160, 80, keep=True))
            for r in rows[1:]:
                rest = "；".join("%s：%s" % (h, c) if h else c for h, c in zip_longest(rows[0][1:], r[1:], fillvalue=""))
                o.append(para(runs(r[0], src_no, True) + runs("　" + rest, src_no), after=60, indent=ind + 360, hanging=360))
        elif t == "img":
            pth = os.path.join(base, b["src"])
            sz = emu_size(pth) if os.path.exists(pth) else None
            if sz:
                media.append(pth)
                n = len(media)
                draw = ('<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="%d" cy="%d"/>'
                        '<wp:docPr id="%d" name="图%d"/><a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                        '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                        '<pic:nvPicPr><pic:cNvPr id="%d" name="图%d"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="rImg%d"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                        '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>'
                        % (sz[0], sz[1], n, n, n, n, n, sz[0], sz[1]))
                o.append('<w:p><w:pPr><w:jc w:val="center"/></w:pPr>%s</w:p>' % draw)
            o.append('<w:p><w:pPr><w:jc w:val="center"/><w:spacing w:after="160"/></w:pPr>%s</w:p>' % runs(b["alt"] if b["alt"].startswith("图") else "图：" + b["alt"], src_no, False, "666666", 21))
    return o


def build_docx(meta, blocks, body, sources, src_no, out, base):
    media = []
    ps = [para(runs(str(meta.get("title", "")), src_no, True, "0F4C81", 36), 0, 240)]
    ps += docx_blocks(blocks, src_no, media, base)
    ps.append(para(runs("参考资料", src_no, True, "0F4C81", 30), 280, 120))
    for ln in sources_blocks(meta, sources, src_no, body):
        ps.append(para(runs(ln, src_no, size=21), after=60, indent=360, hanging=360))
    ps.append(para(runs("资料截止日期：%s" % meta.get("cutoff", ""), src_no, size=21), 120, 120))
    disc = L.DISCLAIMER + (L.TAX_DISCLAIMER if str(meta.get("tax", "")).lower() == "true" else "")
    ps.append(para(runs(disc, src_no, False, "666666", 21), 200, 0))
    ns = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
          'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"')
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document %s><w:body>%s'
           '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1800" w:bottom="1440" w:left="1800" w:header="851" w:footer="992" w:gutter="0"/></w:sectPr>'
           '</w:body></w:document>') % (ns, "".join(ps))
    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:docDefaults><w:rPrDefault><w:rPr>'
              '<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="楷体" w:cs="Times New Roman"/><w:sz w:val="24"/><w:szCs w:val="24"/><w:lang w:val="en-US" w:eastAsia="zh-CN"/>'
              '</w:rPr></w:rPrDefault></w:docDefaults><w:style w:type="paragraph" w:default="1" w:styleId="a"><w:name w:val="Normal"/></w:style></w:styles>')
    rels = ['<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>']
    for n, pth in enumerate(media, 1):
        rels.append('<Relationship Id="rImg%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image%d%s"/>' % (n, n, ext(pth)))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/><Default Extension="jpg" ContentType="image/jpeg"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                   '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", styles)
        z.writestr("word/_rels/document.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">%s</Relationships>' % "".join(rels))
        for n, pth in enumerate(media, 1):
            z.write(pth, "word/media/image%d%s" % (n, ext(pth)))


def side_files(meta, sources, src_no, body):
    return {
        "04-内容摘要.md": "# 内容摘要（100–150 字）\n\n%s\n" % meta.get("summary", ""),
        "05-传播文案.md": "# 传播文案\n\n## 朋友圈转发文案\n\n%s\n\n## 封面文字方案\n\n%s\n" % (meta.get("moments", ""), meta.get("cover", "")),
        "08-来源清单.md": source_list_md(meta, sources, src_no, body)}


_STAMP = time.strftime("%Y%m%d-%H%M%S")


def backup(p):
    """覆盖前留一份到 _历史版本/<时间>/，不在稿件目录里堆文件"""
    if os.path.exists(p):
        d = os.path.join(os.path.dirname(p), "_历史版本", _STAMP)
        os.makedirs(d, exist_ok=True)
        shutil.copy2(p, os.path.join(d, os.path.basename(p)))


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    src = os.path.abspath(sys.argv[1])
    base = os.path.dirname(src)
    meta, blocks, body = L.load(src)
    sources = L.load_sources(src)
    frag, src_no = build_html(meta, blocks, body, sources)
    out_html, out_docx, out_prev = (os.path.join(base, n) for n in ("01-正文.html", "02-正文.docx", "预览.html"))
    for p in (out_html, out_docx):
        backup(p)
    open(out_html, "w", encoding="utf-8").write(frag + "\n")
    title = html.escape(str(meta.get("title", "")))
    open(out_prev, "w", encoding="utf-8").write(
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>预览 · %s</title></head>'
        '<body style="margin:0;background:#EDEDED;"><div style="max-width:375px;margin:0 auto;background:#fff;padding:20px 16px 40px 16px;">'
        '<h1 style="font-size:22px;line-height:1.4;margin:0 0 20px 0;color:#111;">%s</h1>%s</div></body></html>' % (title, title, frag))
    build_docx(meta, blocks, body, sources, src_no, out_docx, base)
    for n, txt in side_files(meta, sources, src_no, body).items():
        backup(os.path.join(base, n))
        open(os.path.join(base, n), "w", encoding="utf-8").write(txt)
    print("已生成：\n  %s\n  %s\n  %s（本地预览，不交付）" % (out_html, out_docx, out_prev))


if __name__ == "__main__":
    try:
        main()
    except L.Bad as e:
        print("没生成：%s" % e, file=sys.stderr)
        sys.exit(2)
