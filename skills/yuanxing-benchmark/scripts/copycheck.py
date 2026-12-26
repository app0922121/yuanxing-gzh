#!/usr/bin/env python3
"""查稿子有没有搬运对标原文。只用标准库，不联网。
  copycheck.py check <稿子> [--ref 正文.txt …]   和已收录的指纹（及临时给的正文）比
  copycheck.py add <账号名> <正文.txt> …          收录对标正文的指纹（单向散列，不存原文）
退出码：引号外有命中 1，没有 0；没查成（用法、文件、空稿、空库）一律 2。"""
import hashlib, os, re, sys, unicodedata

N = 14          # 连续相同多少个字算命中（经验值：短于此的多是固定说法）
B = 6           # 每条指纹字节数
DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "fingerprints")
KEEP = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")


class Bad(Exception):
    """没查成：说清原因，退出码 2"""


def read(path):
    try:
        with open(path, "rb") as f:
            d = f.read()
    except OSError as e:
        raise Bad("读不了 %s：%s" % (path, e.strerror))
    for enc in ("utf-8-sig", "gb18030"):
        try:
            s = d.decode(enc)
        except UnicodeDecodeError:
            continue
        if "\0" not in s:
            return s.replace("\r\n", "\n")
    raise Bad("%s 不是文本文件：Word、PDF 请先另存为 .txt 或 .md" % path)


def norm(raw):
    """只留汉字、字母、数字（全角转半角）；返回文本和每个字在原文里的位置"""
    t, idx = [], []
    for i, c in enumerate(raw):
        for x in c if "\u4e00" <= c <= "\u9fff" else unicodedata.normalize("NFKC", c).lower():
            if KEEP.match(x):
                t.append(x)
                idx.append(i)
    return "".join(t), idx


def clean(raw):
    """去掉时间戳、网址、来源标记、HTML 标签（用等长空格占位，换行保留，位置不变）"""
    for p in (r"\[\d\d:\d\d\]", r"https?://[!-~]+", r"\[S\d+[^\]\n]*\]",
              r"(?is)<(style|script)\b.*?</\1\s*>", r"</?[A-Za-z][^<>]{0,2000}>"):
        raw = re.sub(p, lambda m: re.sub(r"[^\n]", " ", m.group(0)), raw)
    return raw


def text(path):
    """读文件并整理；不够 N 个字就没法比，不能当成「没命中」"""
    raw = clean(read(path))
    t, idx = norm(raw)
    if len(t) < N:
        raise Bad("%s 的正文不足 %d 个字，没法比" % (path, N))
    return raw, t, idx


def fp(s):
    return hashlib.blake2b(s.encode("utf-8"), digest_size=B).digest()


def grams(t):
    return [fp(t[i:i + N]) for i in range(len(t) - N + 1)]


def load():
    out = {}
    for f in sorted(os.listdir(DIR)) if os.path.isdir(DIR) else []:
        if f.endswith(".fp"):
            with open(os.path.join(DIR, f), "rb") as h:
                d = h.read()
            if not d or len(d) % B:
                raise Bad("指纹文件坏了：%s，请删掉后重新 add" % f)
            out[f[:-3]] = {d[i:i + B] for i in range(0, len(d), B)}
    return out


def quoted(raw):
    q = [False] * len(raw)
    for m in re.finditer(r"「[^」\n]*」|“[^”\n]*”|《[^》]{0,80}》|『[^』\n]*』|\"[^\"\n]*\"", raw):
        for i in range(m.start(), m.end()):
            q[i] = True
    return q


def outside(flags):
    """一段命中里，连着多少个字在引号外"""
    n = best = 0
    for f in flags:
        n = 0 if f else n + 1
        best = max(best, n)
    return best


def check(path, refs):
    raw, t, idx = text(path)
    lib = load()
    for r in refs:
        lib["临时：" + os.path.basename(r)] = set(grams(text(r)[1]))
    if not lib:
        print("没有可比的对标正文：先用 add 收录，或用 --ref 给出正文")
        return 2
    g, q = grams(t), quoted(raw)
    bad = tot = 0
    for name, s in lib.items():
        i = 0
        while i < len(g):
            if g[i] not in s:
                i += 1
                continue
            j = i
            while j + 1 < len(g) and g[j + 1] in s:
                j += 1
            a, b = i, j + N - 1
            span = range(a, b + 1)
            flags = [q[idx[k]] for k in span]
            inq = sum(flags) >= 0.8 * len(span) and outside(flags) < N
            line = raw.count("\n", 0, idx[a]) + 1
            tot += 1
            bad += not inq
            print("[%s] 第 %d 行，%d 字，与「%s」相同：%s" % (
                "引号内，看是不是条文或披露原文" if inq else "引号外，要改", line, b - a + 1, name,
                re.sub(r"\s+", " ", raw[idx[a]:idx[b] + 1])[:80]))
            i = b + 1
    print("比了 %d 个来源：命中 %d 处，其中引号外 %d 处。" % (len(lib), tot, bad))
    print("只能查连续 %d 字以上的相同句子；改写、案例、比喻、数据的搬运要人看（references/boundary.md）。" % N)
    return 1 if bad else 0


def add(name, files):
    if re.search(r"[/\\]", name) or name.startswith("."):
        raise Bad("账号名不能带斜杠或以点开头")
    os.makedirs(DIR, exist_ok=True)
    p = os.path.join(DIR, name + ".fp")
    s = load().get(name, set())
    n0 = len(s)
    for f in files:
        s |= set(grams(text(f)[1]))
    with open(p + ".tmp", "wb") as f:
        f.write(b"".join(sorted(s)))
    os.replace(p + ".tmp", p)
    print("%s：收录 %d 篇，指纹 %d → %d" % (name, len(files), n0, len(s)))


def main(a):
    if a in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    if len(a) >= 2 and a[0] == "check":
        rest = a[2:]
        if not rest or (rest[0] == "--ref" and len(rest) > 1 and not any(x.startswith("--") for x in rest[1:])):
            return check(a[1], rest[1:])
        raise Bad("看不懂的参数：%s\n一次查一份稿子，对照正文放在 --ref 后面" % " ".join(rest))
    if len(a) >= 3 and a[0] == "add":
        return add(a[1], a[2:])
    print(__doc__)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Bad as e:
        print("没查成：%s" % e, file=sys.stderr)
        sys.exit(2)
