"""yuanxing-gzh 脚本回归：合格样稿改坏一处，看机检报不报；不联网。
用法: python3 -m unittest discover tests
"""
import contextlib, datetime as dt, io, json, os, re, shutil, struct, subprocess, sys, tempfile, unittest, zipfile, zlib
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
S = os.environ.get("GZH_SCRIPTS") or os.path.join(HERE, "..", "skills", "yuanxing-gzh", "scripts")
sys.path.insert(0, S)
PY = [sys.executable, "-B"]


def png(w, h):
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 1, 0, 0, 0, 0)) + ch(b"IDAT", zlib.compress((b"\0" * (w // 8 + 1)) * h)) + ch(b"IEND", b"")


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        shutil.copytree(os.path.join(HERE, "sample"), self.d, dirs_exist_ok=True)
        os.makedirs(self.p("charts"), exist_ok=True)
        with open(self.p("charts/01-timeline.png"), "wb") as f:
            f.write(png(1080, 1886))
        self.art = self.get("article.md")

    def p(self, n):
        return os.path.join(self.d, n)

    def get(self, n):
        with open(self.p(n), encoding="utf-8") as f:
            return f.read()

    def put(self, n, t, enc="utf-8"):
        with open(self.p(n), "wb") as f:
            f.write(t.encode(enc))

    def run_(self, name, *a):
        r = subprocess.run(PY + [os.path.join(S, name)] + list(a), capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def build(self):
        return self.run_("build.py", self.p("article.md"))

    def check(self, *a):
        return self.run_("check.py", self.p("article.md"), *a)

    def add(self, text, build=True):
        """在结语前插入一段，重排，返回机检结果"""
        self.put("article.md", self.art.replace("## 结语", text + "\n\n## 结语"))
        if build:
            self.build()
        return self.check()

    def text(self):
        h = re.sub(r"<[^>]+>", "", self.get("01-正文.html"))
        with zipfile.ZipFile(self.p("02-正文.docx")) as z:
            w = re.sub(r"<[^>]+>", "", z.read("word/document.xml").decode())
        return h, w

    def has(self, code, out):
        self.assertIn("[ERROR %s]" % code, out)

    def ok(self, r):
        self.assertEqual(r[0], 0, r[1])


class Layout(Base):
    def test_sample_passes(self):
        self.build(); self.ok(self.check())

    def test_year_at_line_start_kept(self):
        self.ok(self.add("2023、2024及2025年度的数字都来自会计师报告 [S1:p5]。"))
        for t in self.text():
            self.assertIn("2023、2024及2025年度", t)

    def test_percent_at_line_start_kept(self):
        self.ok(self.add("23.57%这个数写在文件里 [S1:p5]。"))
        self.assertIn("23.57%这个数", self.text()[0])

    def test_ordered_list_across_blank_lines(self):
        self.ok(self.add("1. 第一步甲甲\n\n2. 第二步乙乙\n\n3、第三步丙丙"))
        for t in self.text():
            self.assertRegex(t, r"2\. 第二步乙乙"); self.assertRegex(t, r"3\. 第三步丙丙")

    def test_table_extra_cell(self):
        self.has("S27", self.add(":::table 比较\n| 甲 | 乙 |\n|---|---|\n| 一 | 二 | 多出来的话 |\n:::")[1])
        for t in self.text():
            self.assertIn("多出来的话", t)

    def test_table_escaped_pipe(self):
        self.ok(self.add(":::table 比较\n| 甲 | 乙 |\n|---|---|\n| 写法 A\\|B | 说明尾巴 |\n:::"))
        for t in self.text():
            self.assertIn("A|B", t); self.assertIn("说明尾巴", t)

    def test_table_without_leading_pipe(self):
        self.ok(self.add(":::table 比较\n甲 | 乙\n---|---\n写法一 | 没有竖线开头\n:::"))
        for t in self.text():
            self.assertIn("没有竖线开头", t)

    def test_table_stray_line(self):
        self.has("S27", self.add(":::table 比较\n| 甲 | 乙 |\n|---|---|\n| 一 | 二 |\n这行不是表格\n:::")[1])

    def test_table_bold_first_cell(self):
        self.ok(self.add(":::table 比较\n| 甲 | 乙 |\n|---|---|\n| **到期日** | 二 |\n:::"))
        self.assertNotIn("**", self.text()[1])

    def test_unclosed_box(self):
        self.has("S26", self.add(":::box 👤 没收尾\n- 甲")[1])

    def test_markdown_leftovers(self):
        for x in ("见[规则页面](https://example.org/r)。", "这里**没闭合。", "一段`代码`。"):
            self.has("H16", self.add(x)[1])

    def test_h4(self):
        self.has("S02", self.add("#### 太深的标题")[1])

    def test_tall_image_fits_page(self):
        self.build()
        with zipfile.ZipFile(self.p("02-正文.docx")) as z:
            cy = max(int(x) for x in re.findall(r'<wp:extent cx="\d+" cy="(\d+)"', z.read("word/document.xml").decode()))
        self.assertLess(cy / 360000, 24.6)

    def test_image_word_cannot_hold(self):
        self.put("charts/x.gif", "GIF89a")
        self.has("D06", self.add("![示意](charts/x.gif)")[1])

    def test_control_char(self):
        self.ok(self.add("从文件里抄来的一段\x0c话。"))


class Fresh(Base):
    def test_article_sources_image(self):
        self.build()
        self.put("sources.json", self.get("sources.json").replace("主板上市规则", "改过的文件名"))
        self.has("H00", self.check()[1])
        self.build(); self.ok(self.check())
        with open(self.p("charts/01-timeline.png"), "wb") as f:
            f.write(png(1080, 900))
        self.has("H00", self.check()[1])


class Words(Base):
    def test_every_visible_place(self):
        for old, new in (("title: 甲公司递表", "title: 零风险递表"), ("  - 协议到期那天，谁说了算", "  - 协议到期零风险，谁说了算"), ("cover: 协议", "cover: 零风险，协议"),
                         ("moments: 协议", "moments: 零风险，协议"), ("summary: ", "summary: 零风险。"), ("👤 这和谁有关", "👤 零风险和谁有关"),
                         ("虚构案例：三个人", "虚构案例：零风险三个人"), ("![协议签署", "![零风险协议签署"), (":::table 风险分级", ":::table 零风险分级")):
            assert old in self.art
            self.put("article.md", self.art.replace(old, new, 1)); self.build()
            self.has("L01", self.check()[1])

    def test_chart_text(self):
        self.build(); self.put("charts/02.html", "<p>零风险</p>"); self.has("L01", self.check()[1])

    def test_normal_sentences(self):
        for x in ("这一安排不一定会被认定为控股股东。", "持有该附属公司百分之百股权 [S1:p2]。", "个人股东要看资本所得税怎么算。", "运输成本所占比例上升。", "这是增长的根本所在。", "陈先生曾担任某大学法学院主任。",
                  "上交所规则原文写「本所可以要求发行人说明」 [S2]。", "这并不等于零风险。", "没有人能说万无一失。", "该公司代理客户的商品销售。", "正如我们所见，基本所有文件都写了。", "监管机构收紧了披露要求 [S2]。", "监管收紧了对披露的要求 [S2]。"):
            c, o = self.add(x); self.assertEqual(c, 0, x + o)

    def test_bad_sentences(self):
        for x in ("这样做零风险。", "绝对没有风险。", "这样 100% 合规。", "这样做零**风险**。", "這樣絕對合法。", "监管最近明显收紧。", "XX律所认为可以。", "我团队去年帮一家公司办过。",
                  "本所认为可以。", "我们的客户都这样做。", "我们曾代理过这类项目。", "本人担任某所合伙人。", "这样做一定会被处罚。", "「零风险」上市的办法。"):
            c, o = self.add(x, build=False); self.assertRegex(o, r"ERROR L0[123]", x)

    def test_redline_files(self):
        self.put("a.txt", "本稿说这样做零风险。", "gb18030")
        c, o = self.run_("check.py", "--redline", self.p("a.txt")); self.assertEqual(c, 1); self.has("L01", o)
        with zipfile.ZipFile(self.p("a.docx"), "w") as z:
            z.writestr("word/document.xml", "<w:document><w:p><w:r><w:t>这样做零</w:t></w:r><w:r><w:t>风险。</w:t></w:r></w:p></w:document>")
        self.has("L01", self.run_("check.py", "--redline", self.p("a.docx"))[1])
        for a in (["--redline", self.p("无.txt")], ["--redline"], ["--redlin", "x"]):
            c, o = self.run_("check.py", *a); self.assertEqual(c, 2, o); self.assertNotIn("Traceback", o)


class Math(Base):
    def f(self, line):
        return self.add(":::formula\n%s\n:::" % line, build=False)[1]

    def test_formula(self):
        for x in ("1.2亿元－3,000万元＝9,000万元", "第1年 100＋200＝300 万元", "100＋200＝300 万元", "10 元×100 万股＝1,000 万元", "3,000万元÷1.2亿元＝25%", "7÷30≈23.33%",
                  "2025年度 300 万元－100 万元＝200 万元", "（100＋200）×2＝600", "13.24＋3.30＋7.02＝23.56%"):
            self.assertNotIn("C02", self.f(x), x); self.assertNotIn("C01", self.f(x), x)
        for x in ("1亿元＋2,000万元＝2,001 万元", "1万元＋2,000元＝2,001元", "7÷30≈23.4%", "第1年 100＋200＝400 万元"):
            self.has("C02", self.f(x))

    def test_inline(self):
        self.assertIn("ERROR C03", self.add("收入 100 万元＋200 万元＝400 万元 [S1:p1]。", build=False)[1])
        for x in ("收入 100 万元＋200 万元＝300 万元 [S1:p1]。", "2023年1月－6月＝上半年。"):
            self.assertNotIn("C03", self.add(x, build=False)[1], x)


class Inputs(Base):
    def test_front_matter_forms(self):
        a = self.art.replace("title: 甲公司递表：一致行动协议先到期会怎样", 'title: "甲公司递表：一致行动协议先到期会怎样"', 1).replace("\n  - ", "\n- ")
        a = a.replace("cover: 协议到期，谁说了算", "cover: |\n  第一行封面\n  第二行封面")
        self.put("article.md", "\ufeff" + a.replace("\n", "\r\n")); self.build(); self.ok(self.check())
        self.assertIn("第一行封面\n第二行封面", self.get("05-传播文案.md")); self.assertNotIn('"甲公司', self.text()[1])

    def test_sources(self):
        good = json.loads(self.get("sources.json"))
        good["sources"][1]["published"] = 2026
        self.put("sources.json", json.dumps(good["sources"])); self.build(); self.ok(self.check())
        good["sources"].append(dict(good["sources"][0], title="完全不同的乙文件"))
        self.put("sources.json", json.dumps(good)); self.has("R09", self.check()[1])
        self.put("sources.json", "{坏的"); c, o = self.build(); self.assertEqual(c, 2); self.assertNotIn("Traceback", o)

    def test_layout_only(self):
        self.put("article.md", self.art.replace("## 风险怎么排优先级", "## 怎么排").replace("⚠", "🔍")); self.build()
        short = re.sub(r"(?s)## 把同一件事再走一遍.*?(?=## 风险)", "", self.art)
        self.put("article.md", short); self.build()
        self.assertEqual(self.check()[0], 1); self.ok(self.check("--layout"))
        self.put("article.md", short.replace("## 结语", "这样做零风险。\n\n## 结语")); self.build()
        self.assertEqual(self.check("--layout")[0], 1)

    def test_final_record(self):
        self.put("charts/01-timeline.html", "<p>先后</p>"); os.utime(self.p("charts/01-timeline.html"), (1, 1)); self.build(); self.check()
        self.put("03-备选标题.md", "备选标题" * 20)
        rec = "".join("## %s（一）\n\n### P0\n\n没有 P0。\nP2 一条：第三段语序，未做修改，理由是原文如此。\n\n" % w for w in ("专业审核", "数据复核", "编辑审核", "冷读者"))
        self.put("09-审核记录.md", rec); self.ok(self.check("--final"))
        self.put("09-审核记录.md", rec.replace("## 数据复核（一）\n\n### P0\n\n没有 P0。", "## 数据复核（一）\n\n状态：未做，等人来补，先留着这一节。")); self.has("P02", self.check("--final")[1])


def xlsx(asof, rows):
    """最小的 xlsx：rows 是 [{列: 值}]，字符串进共享表"""
    ss, out = [], []
    for i, r in enumerate([{"A": "截至%d年%d月%d日" % (asof.year, asof.month, asof.day)}] + rows, 1):
        c = ""
        for k, v in r.items():
            if isinstance(v, str):
                ss.append(v); c += '<c r="%s%d" t="s"><v>%d</v></c>' % (k, i, len(ss) - 1)
            else:
                c += '<c r="%s%d"><v>%s</v></c>' % (k, i, v)
        out.append('<row r="%d">%s</row>' % (i, c))
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("xl/sharedStrings.xml", "".join("<si><t>%s</t></si>" % s for s in ss)); z.writestr("xl/worksheets/sheet1.xml", "".join(out))
    return b.getvalue()


class Week(unittest.TestCase):
    """离线替身：上年报告 2 家、本年报告 1 家，各一份递表列表"""
    def go(self, *args, today=dt.date(2026, 1, 5), drop=(), junk=()):
        import fetch_week as W
        ser = lambda d: (d - dt.date(1899, 12, 30)).days
        row = lambda code, d: {"B": code, "C": "公司" + code, "E": ser(d), "J": 10.0}
        app = lambda y, n, d: json.dumps({"uDate": "05/01/2026", "app": [{"id": "%d%d" % (y, i), "a": "申請%d-%d" % (y, i), "d": d, "ls": [{"nF": "申請版本（第一次呈交）", "d": d, "u1": "x.pdf"}]} for i in range(n)]}).encode()
        gem = lambda y: xlsx(dt.date(y, 12, 31), [])
        files = {"NLR2025_Chi.xlsx": xlsx(dt.date(2025, 12, 31), [row("6651", dt.date(2025, 12, 30)), row("6600", dt.date(2025, 12, 30))]),
                 "NLR2026_Chi.xlsx": xlsx(dt.date(2026, 1, 2), [row("6082", dt.date(2026, 1, 2))]),
                 "tc_newlistings2025.xlsx": gem(2025), "tc_newlistings2026.xlsx": gem(2026)}
        for y, n, d in ((2024, 0, ""), (2025, 2, "30/12/2025"), (2026, 1, "02/01/2026")):
            files["app_%d_sehk_c.json" % y] = app(y, n, d); files["app_%d_gem_c.json" % y] = app(y, 0, d)

        def opener(req, timeout=0):
            n = req.full_url.rsplit("/", 1)[1]
            if n in drop or n not in files:
                raise OSError("404 " + n)
            return io.BytesIO(b"<html>busy</html>" if n in junk else files[n])

        class D(dt.date):
            @classmethod
            def today(cls):
                return cls(today.year, today.month, today.day)
        out, code, buf = tempfile.mkdtemp(), 0, io.StringIO()
        self.addCleanup(shutil.rmtree, out, True)
        with mock.patch.object(W.urllib.request, "urlopen", opener), mock.patch.object(W.time, "sleep"), mock.patch.object(W.dt, "date", D), \
                mock.patch.object(W, "closings", lambda d, c: ({x: (9.0, "HKD", "行情") for x in c}, None)), mock.patch.object(sys, "argv", ["x", out] + list(args)), \
                contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            try:
                W.main()
            except SystemExit as e:
                code = e.code or 0
        return code, buf.getvalue()

    CROSS = ("--from", "2025-12-29", "--to", "2026-01-02")

    def test_cross_year(self):
        c, o = self.go(*self.CROSS)
        self.assertEqual(c, 0, o); self.assertIn("主板 3 家", o); self.assertIn("| 3 家（主板 3", o)

    def test_last_year_missing(self):
        c, o = self.go(*self.CROSS, drop=("NLR2025_Chi.xlsx",)); self.assertEqual(c, 3); self.assertIn("主板未获取全，已取到 1 家", o)
        c, o = self.go(*self.CROSS, drop=("app_2025_sehk_c.json",)); self.assertEqual(c, 3); self.assertRegex(o, r"递表） \| 未获取")

    def test_new_year_report_not_out(self):
        c, o = self.go(today=dt.date(2026, 1, 3), drop=("NLR2026_Chi.xlsx",))
        self.assertIn("2025年12月22日至2025年12月26日", o); self.assertIn("主板 0 家", o); self.assertEqual(c, 0, o)

    def test_offline_and_junk(self):
        alls = ["NLR2025_Chi.xlsx", "NLR2026_Chi.xlsx", "tc_newlistings2025.xlsx", "tc_newlistings2026.xlsx"] + ["app_%d_%s_c.json" % (y, b) for y in (2024, 2025, 2026) for b in ("sehk", "gem")]
        for kw in ({"drop": alls}, {"junk": alls}):
            c, o = self.go(*self.CROSS, **kw)
            self.assertEqual(c, 3, o); self.assertNotIn("0 家", o); self.assertNotIn("本周列表里没有", o); self.assertNotIn("本周报告里没有", o)

    def test_arguments(self):
        for a in (("--from", "2026-01-02"), ("--from", "2026-13-01", "--to", "2026-13-02"), ("--from", "2026-01-05", "--to", "2026-01-01")):
            self.assertEqual(self.go(*a)[0], 2)


if __name__ == "__main__":
    unittest.main()
