#!/usr/bin/env python3
"""查稿子有没有搬运对标原文。只用标准库，不联网。
  copycheck.py check <稿子> [--ref 正文.txt …]   和已收录的指纹（及临时给的正文）比
  copycheck.py add <账号名> <正文.txt> …          收录对标正文的指纹（单向散列，不存原文）
退出码：引号外有命中 1，没有 0，用法错误 2。"""
import hashlib, os, re, sys

N = 14          # 连续相同多少个字算命中（经验值：短于此的多是固定说法）
B = 6           # 每条指纹字节数
DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "fingerprints")
KEEP = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")


def norm(raw):
    """只留汉字、字母、数字；返回文本和每个字在原文里的位置"""
    idx = [i for i, c in enumerate(raw) if KEEP.match(c)]
    return "".join(raw[i].lower() for i in idx), idx


def clean(raw):
    """去掉时间戳、网址、来源标记（用等长空格占位，位置不变）"""
    for p in (r"\[\d\d:\d\d\]", r"https?://\S+", r"\[S\d+[^\]]*\]"):
        raw = re.sub(p, lambda m: " " * len(m.group(0)), raw)
    return raw


def fp(s):
    return hashlib.blake2b(s.encode("utf-8"), digest_size=B).digest()


def grams(t):
    return [fp(t[i:i + N]) for i in range(len(t) - N + 1)]


def load():
    out = {}
    for f in sorted(os.listdir(DIR)) if os.path.isdir(DIR) else []:
        if f.endswith(".fp"):
            d = open(os.path.join(DIR, f), "rb").read()
            out[f[:-3]] = {d[i:i + B] for i in range(0, len(d), B)}
    return out


def quoted(raw):
    q = [False] * len(raw)
    for m in re.finditer(r"「[^」]*」|“[^”]*”|《[^》]*》|『[^』]*』", raw):
        for i in range(m.start(), m.end()):
            q[i] = True
    return q


def check(path, refs):
    raw = clean(open(path, encoding="utf-8").read())
    t, idx = norm(raw)
    lib = load()
    for r in refs:
        lib["临时：" + os.path.basename(r)] = set(grams(norm(clean(open(r, encoding="utf-8").read()))[0]))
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
            inq = sum(q[idx[k]] for k in span) >= 0.8 * len(span)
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
        sys.exit("账号名不能带斜杠或以点开头")
    os.makedirs(DIR, exist_ok=True)
    p = os.path.join(DIR, name + ".fp")
    s = load().get(name, set())
    n0 = len(s)
    for f in files:
        s |= set(grams(norm(clean(open(f, encoding="utf-8").read()))[0]))
    open(p, "wb").write(b"".join(sorted(s)))
    print("%s：收录 %d 篇，指纹 %d → %d" % (name, len(files), n0, len(s)))


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) >= 2 and a[0] == "check":
        refs = a[a.index("--ref") + 1:] if "--ref" in a else []
        sys.exit(check(a[1], refs))
    if len(a) >= 3 and a[0] == "add":
        add(a[1], a[2:])
        sys.exit(0)
    print(__doc__)
    sys.exit(0 if a in (["-h"], ["--help"]) else 2)
