"""README 追加 §26.3：1~2 只的结果。"""

from pathlib import Path

README = Path.home() / "private" / "qbw" / "README.md"
text = README.read_text(encoding="utf-8")
if "§26.3" not in text:
    block = """
### §26.3 补跑 1~2 只

| 只数 | v3 年化 | v3 回撤 | v3 胜率 | v3 补回 | v3 笔数 | v2 年化 | v2 回撤 | 差值 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 0.6% | −79.8% | 34.8% | 57 | 278 | 1.0% | −79.6% | −0.5pp |
| 2 | 2.9% | −71.4% | 34.5% | 107 | 548 | 3.6% | −70.9% | −0.7pp |
| 3 | 4.5% | −68.9% | 34.1% | 162 | 824 | 4.2% | −70.5% | +0.2pp |

（全历史，20 次种子均值；近三年 1 只 9.0% / 2 只 17.4%，同样低于 3 只以上的 22.9~26.1%。）

单票和双票的问题不是收益曲线难看，而是**没有分散**：1 只档 20 次种子的年化区间是 −14.2% ~ +26.8%，
标准差 10.8pp，回撤到 −80%；2 只略好但仍 −71%。结论：**持仓数 3 只以下不用考虑**，
3 只是「能看」的起点，7~8 只是回撤和收益的折中点。
"""
    idx = text.find("\n## §27")
    if idx < 0:
        text = text.rstrip() + "\n" + block
    else:
        text = text[:idx] + block + text[idx:]
    README.write_text(text, encoding="utf-8")
    print("readme 26.3 ok")
