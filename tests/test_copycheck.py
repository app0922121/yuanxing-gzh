"""python3 -m unittest discover tests   查搬运脚本的回归测试，只用标准库，不碰真实指纹库。"""
import os, shutil, subprocess, sys, tempfile, unittest

SRC = os.environ.get("COPYCHECK") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "yuanxing-benchmark", "scripts", "copycheck.py")
REF = "招股书本身是具有法律效力的专业文件，有很多细致的规范要求，读的时候要先看清楚是谁在说话。"
OWN = "我们把两份文件放在桌上，先看日期，再看签字的人。"


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="查 搬运 ")
        os.makedirs(os.path.join(self.d, "s", "scripts"))
        self.py = shutil.copy(SRC, os.path.join(self.d, "s", "scripts", "copycheck.py"))
        self.ref = self.w("ref.txt", REF)

    def tearDown(self):
        shutil.rmtree(self.d)

    def w(self, name, s, enc="utf-8"):
        p = os.path.join(self.d, name)
        with open(p, "wb") as f:
            f.write(s if isinstance(s, bytes) else s.encode(enc))
        return p

    def run_(self, *a):
        r = subprocess.run([sys.executable, self.py, *a], capture_output=True, text=True)
        self.assertNotIn("Traceback", r.stderr)
        return r.returncode, r.stdout + r.stderr

    def check(self, s, **k):
        return self.run_("check", self.w("d.md", s, **k), "--ref", self.ref)

    # 本来就对的
    def test_copy_is_hit(self): self.assertEqual(self.check(OWN + REF)[0], 1)
    def test_own_is_clean(self): self.assertEqual(self.check(OWN)[0], 0)
    def test_quoted_is_not_error(self):
        c, o = self.check("他说：「" + REF[:27] + "」"); self.assertEqual(c, 0); self.assertIn("引号内", o)
    def test_punct_and_bold_do_not_hide(self):
        self.assertEqual(self.check("招股书本身，是**具有法律效力**的专业文件；有很多细致的规范要求")[0], 1)
    def test_add_then_check(self):
        self.assertEqual(self.run_("add", "某号", self.ref)[0], 0)
        self.assertEqual(self.run_("check", self.w("d.md", REF))[0], 1)
    def test_no_library(self): self.assertEqual(self.run_("check", self.w("d.md", OWN))[0], 2)

    # 显示通过、其实没查
    def test_url_does_not_swallow_text(self): self.assertEqual(self.check("见https://a.com/b，" + REF)[0], 1)
    def test_unclosed_quote(self): self.assertEqual(self.check("他说「开头漏了后引号\n" + REF + "\n又一段」")[0], 1)
    def test_long_copy_mostly_quoted(self):
        long = "".join(chr(0x4e00 + i * 7) for i in range(120)); self.ref = self.w("ref.txt", long)
        self.assertEqual(self.check("「" + long[:100] + "」" + long[100:])[0], 1)
    def test_fullwidth_digits(self):
        self.ref = self.w("ref.txt", "公司在2025年6月30日前要完成3次回购否则利息按8%计算")
        self.assertEqual(self.check("公司在２０２５年６月３０日前要完成３次回购否则利息按８％计算")[0], 1)
    def test_html_tags(self):
        self.assertEqual(self.check("<p>招股书本身是具有<strong>法律效力</strong>的专业文件，<br>有很多细致的规范要求</p>")[0], 1)
    def test_empty_draft(self): self.assertEqual(self.check("")[0], 2)
    def test_empty_ref(self):
        self.ref = self.w("ref.txt", "太短"); self.assertEqual(self.check(OWN)[0], 2)
    def test_add_empty(self): self.assertEqual(self.run_("add", "某号", self.w("e.txt", ""))[0], 2)
    def test_extra_file_not_ignored(self):
        c, _ = self.run_("check", self.w("a.md", OWN), self.w("b.md", REF), "--ref", self.ref); self.assertNotEqual(c, 0)
    def test_unknown_option(self): self.assertEqual(self.run_("check", self.w("a.md", OWN), "--refs", self.ref)[0], 2)
    def test_ref_without_file(self):
        self.run_("add", "某号", self.ref); self.assertEqual(self.run_("check", self.w("a.md", OWN), "--ref")[0], 2)

    # 报错要说人话，退出码不能和「命中」混
    def test_missing_file(self): self.assertEqual(self.run_("check", os.path.join(self.d, "没有.md"))[0], 2)
    def test_missing_ref(self): self.assertEqual(self.run_("check", self.w("a.md", OWN), "--ref", self.d + "/没有")[0], 2)
    def test_gbk(self): self.assertEqual(self.check(REF, enc="gb18030")[0], 1)
    def test_binary(self): self.assertEqual(self.check(b"PK\x03\x04\x00\x00" + bytes(range(256)))[0], 2)
    def test_bad_fp(self):
        self.run_("add", "某号", self.ref)
        shutil.copy(self.w("坏.fp", b"1234567"), os.path.join(self.d, "s", "assets", "fingerprints"))
        self.assertEqual(self.run_("check", self.w("a.md", OWN))[0], 2)
    def test_straight_quotes(self): self.assertEqual(self.check('他说："' + REF[:27] + '"')[0], 0)


if __name__ == "__main__":
    unittest.main()
