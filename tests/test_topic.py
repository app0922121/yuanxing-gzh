"""python3 -m unittest discover tests   选题脚本回归：不联网，只用标准库。"""
import contextlib, datetime as dt, io, json, os, re, subprocess, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
S = os.environ.get("TOPIC_SCRIPTS") or os.path.join(HERE, "..", "skills", "yuanxing-topic", "scripts")
sys.path.insert(0, S)
sys.dont_write_bytecode = True
import check_cards as cc, csrc_questions as cq, signals as sg

ASK = "请你公司补充说明以下事项，请律师核查并出具明确的法律意见："
HEAD = ["境外发行上市备案补充材料要求", "（2026年1月5日—2026年1月9日）", "国际司共对3家企业出具补充材料要求，具体如下："]
CARD = "# 选题卡\n\n## 题1 甲\n\n" + "\n".join("**%s**：%s" % (f, {"暂定标题": "代持解除了，为什么还要说明", "一手来源": "\n- 文件（已读原文） https://www.csrc.gov.cn/a.shtml"}.get(f, "有内容")) for f in cc.FIELDS)


class Split(unittest.TestCase):
    def names(self, lines):
        n, out = cq.split(HEAD + lines)
        self.assertEqual(n, 3)
        return [c for c, _ in out], out

    def test_plain(self):
        c, o = self.names(["甲科技", ASK, "一、请说明代持。", "二、请说明外汇。", "乙医药", ASK, "一、请说明历次增资。", "丙动力", ASK, "请说明回购。"])
        self.assertEqual(c, ["甲科技", "乙医药", "丙动力"]); self.assertEqual([len(q) for _, q in o], [2, 1, 1])

    def test_name_glued_and_suffix(self):
        c, _ = self.names(["甲科技：", ASK, "一、请说明代持。    乙医药", ASK, "请说明外汇。\n\u3000丙动力（已备案，秘交转公开）", ASK, "请说明回购。"])
        self.assertEqual(c, ["甲科技", "乙医药", "丙动力"])

    def test_invisible_chars(self):
        c, _ = self.names(["\u200c甲科技", ASK, "请说明一。", "乙\ufeff医药", ASK, "请说明二。", "丙动力", ASK, "请说明三。"])
        self.assertEqual(c, ["甲科技", "乙医药", "丙动力"])

    def test_broken_sentence_joined(self):
        _, o = self.names(["甲科技", ASK, "一、请说明历次增资的定", "价依据及合理性。", "乙医药", ASK, "请说明一。", "丙动力", ASK, "请说明二。"])
        self.assertEqual(o[0][1], ["一、请说明历次增资的定价依据及合理性。"])


class Fetch(unittest.TestCase):
    def run_(self, body):
        d = tempfile.mkdtemp(); today = dt.date.today().isoformat()
        def get(u):
            if "common_list" in u: return ('<a href="/csrc/c100098/c1/content.shtml">境外发行上市备案补充材料要求公示</a><span>%s</span>' % today if u.endswith("list.shtml") else "").encode()
            return b'<a href="c1/files/a.docx">' if u.endswith("content.shtml") else body
        out = io.StringIO()
        with mock.patch.object(cq, "get", get), mock.patch.object(sys, "argv", ["x", d]), contextlib.redirect_stdout(out):
            rc = cq.main()
        return rc, open(os.path.join(d, "监管在问什么.md")).read()

    def test_homepage_is_not_a_file(self):
        rc, m = self.run_(b"<html>home</html>")
        self.assertEqual(rc, 3); self.assertIn("下到的不是 Word 文件", m)


class Signals(unittest.TestCase):
    def row(self, extra=""):
        t = dt.date.today()
        mon = [k for k, v in sg.MON.items() if v == t.month][0]
        return ('x class="whats_on_tdy_row"><div>%02d</div></div><div>%s %d</div><div class="whats_on_tdy_text_2"><a href="/x" title="某諮詢文件" target="_blank">某</a>'
                '<a href="/a.pdf" title="諮詢文件"  target="_blank">諮詢文件<span>pdf</span></a>%s' % (t.day, mon, t.year, extra))

    def test_consult_state(self):
        with mock.patch.object(sg, "page", lambda u: self.row()):
            self.assertIn("还没有总结", sg.consult(None)[0])
        done = '<a href="/b.pdf" title="諮詢意見總結 (2026年7月)"  target="_blank">諮詢意見總結<span>pdf</span></a>'
        with mock.patch.object(sg, "page", lambda u: self.row(done)):
            self.assertIn("已有总结", sg.consult(None)[0])

    def test_unreadable_docs_raise(self):
        with mock.patch.object(sg, "page", lambda u: re.sub("<span>", "<b>", self.row())), self.assertRaises(RuntimeError):
            sg.consult(None)

    def test_failure_is_not_no_news(self):
        d = tempfile.mkdtemp()
        def boom(*a): raise RuntimeError("断网")
        with mock.patch.object(sg, "page", boom), mock.patch.object(sg.subprocess, "run", return_value=mock.Mock(returncode=2, stdout="打不开", stderr="")), \
             mock.patch.object(sys, "argv", ["x", d, "--no-filings"]), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sg.main(), 3)
        m = open(os.path.join(d, "本周线索.md")).read()
        self.assertEqual(m.count("**未获取**"), 6)


    def test_partial_gap_reaches_top(self):
        d = tempfile.mkdtemp()
        ok = lambda *a: ["- 有"]
        with mock.patch.multiple(sg, rules=ok, consult=ok, hk_reg=ok, sfc=ok, csrc_news=ok, filings=lambda o: ["| 新上市 | 主板未获取全 |"]), \
             mock.patch.object(sg.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="", stderr="")), \
             mock.patch.object(sys, "argv", ["x", d]), contextlib.redirect_stdout(io.StringIO()):
            open(os.path.join(d, "监管在问什么.md"), "w").write("# x\n\n- 内容\n")
            self.assertEqual(sg.main(), 3)
        self.assertRegex(open(os.path.join(d, "本周线索.md")).read().split("\n")[2], "近 4 周.*未获取")

class Cards(unittest.TestCase):
    def run_(self, s, *a):
        p = os.path.join(tempfile.mkdtemp(), "c.md"); open(p, "w").write(s)
        r = subprocess.run([sys.executable, "-B", os.path.join(S, "check_cards.py"), p, "--no-net", *a], capture_output=True, text=True)
        self.assertNotIn("Traceback", r.stderr)
        return r.returncode, r.stdout

    def test_good(self):
        self.assertEqual(self.run_(CARD)[0], 0)

    def test_bad(self):
        for a, b, msg in (("**还缺什么**：有内容", "", "缺「还缺什么」"), ("（已读原文）", "", "已读原文"), ("www.csrc.gov.cn", "finance.sina.com.cn", "没有一条官方来源"),
                          ("www.csrc.gov.cn", "www.csrc.gov.cn.evil.com", "没有一条官方来源"), ("代持解除了，", "代" * 30, "超过 28")):
            rc, o = self.run_(CARD.replace(a, b)); self.assertEqual(rc, 1, msg); self.assertIn(msg, o)
        self.assertEqual(self.run_("空")[0], 1)

    def test_ledger_dup(self):
        p = os.path.join(tempfile.mkdtemp(), "l.md"); open(p, "w").write("| 日期 | 栏目 | 标题 |\n|---|---|---|\n| 1 | B | 代持解除了，为什么还得说明 |\n")
        self.assertIn("很像", self.run_(CARD, "--ledger", p)[1])


if __name__ == "__main__":
    unittest.main()
