# 远行资本市场点评 · 公众号选题与写稿 skill

三个给 Claude Code 用的 skill，写港股 IPO、A+H、境内外上市规则类的公众号文章，律师视角。

| skill | 做什么 |
|---|---|
| `yuanxing-topic` v0.5.0 | 定这周写什么：取证监会备案补充材料要求（按公司拆开、按主题数家数）、港交所规则修订、咨询和公告、近 4 周递表和聆讯公司，出 4 个能直接开写的题，推荐一个，等人圈定 |
| `yuanxing-gzh` v0.6.1 | 从选题、存一手来源、写稿，到审核、排版和机检，交付正文 HTML、Word、标题、摘要、图表、来源清单等九件 |
| `yuanxing-benchmark` v0.3.1 | 学五类对标号的切入角度和结构：给一个题目，出两个切法让你挑；查稿子有没有和对标原文连续相同的句子；补新的对标号 |

## 安装

```bash
git clone https://github.com/app0922121/yuanxing-gzh
cd yuanxing-gzh
mkdir -p ~/.claude/skills
cp -R skills/yuanxing-topic skills/yuanxing-gzh skills/yuanxing-benchmark ~/.claude/skills/
```

然后直接说「远行这周写什么」「写一篇避坑清单」「这个题怎么切」「查一下搬运」。脚本用 Python 3；出图要用本机的 Chrome。改脚本或词表后，在仓库目录跑 `python3 -m unittest discover tests`。

## 用之前要知道

- **产出不是法律意见。** 流程里的审核都由 AI 模拟，发布前要由执业律师看过。
- **不写草稿箱，也不发布。** 只留了接口说明。
- `yuanxing-topic` 和不用 skill 比，**没有稳赢**：两轮 AI 盲评分别是 1 比 1、2 比 2（第二轮换了题）；赢了开源的 [wewrite](https://github.com/imraywang/wewrite) 选题模块（按它的降级办法跑，没装命令行）。最后一轮是律师视角的选它、创始人视角的选另一份，v0.5.0 按创始人的意见改过，没有再比。它的长处是官方线索取得全、几分钟能定。
- 选题里的家数按关键词统计，换个说法就会漏；被证监会问到不等于有问题。旧版 WPS 附件要用 macOS 自带的 textutil 才能拆。
- 周报取数只有港股，没有美股；GEM 新上市报告官方更新很慢，多数周会写「GEM 未获取」。
- 没在真公众号后台试贴过。
- `yuanxing-benchmark` 的切口**没有赢过不用 skill 的写法**：两轮盲比（四位 AI 评委、四道题）都输，都赢了另一个开源选题 skill。所以默认推荐不看对标的那版，对标版只当第二意见。
- 没有附对标号的原文或指纹。查搬运前，先收录你自己取得的正文，或用 `--ref` 指定。
- 规则和接口说明核对到 2026年12月，用之前请再核。

## 参考

写底稿再对照的做法来自 [nuwa-skill](https://github.com/alchaincyf/nuwa-skill)（MIT）；「换个话题还能用吗」来自 [ahao-writing-dna-distiller](https://github.com/ahao31196/ahao-writing-dna-distiller)（MIT）。去 AI 味参考了 khazix-writer 和 [Humanizer-zh](https://github.com/op7418/Humanizer-zh)。只取做法，没有复制文字。
