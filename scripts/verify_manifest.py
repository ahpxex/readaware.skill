#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""readaware · ingest 自检器：验证 manifest 与正文是否对得上。

给一个客观的 pass/fail + 问题清单，让 ingest 不靠肉眼看 --toc 就能判断解析对不对，
不对时按 SKILL 的"逐级修复"流程处理。所有问题都尽量指出**具体位置**，方便定位。

用法：
    python3 verify_manifest.py BOOK_DIR

退出码：0 = 通过（可能带 WARN），1 = 有 FAIL（结构明显不对，需修复）。
"""
import argparse
import json
import os
import re
import statistics
import sys

from common import load_paragraphs

SENT = re.compile(r"[。．.!?！？]")


def main():
    ap = argparse.ArgumentParser(description="验证 readaware manifest 与正文是否对得上")
    ap.add_argument("book_dir", help="书目录（含 text.txt 与 manifest.json）")
    args = ap.parse_args()

    man_path = os.path.join(args.book_dir, "manifest.json")
    try:
        with open(man_path, encoding="utf-8") as f:
            man = json.load(f)
    except (FileNotFoundError, ValueError) as e:
        sys.exit(f"读不到 manifest：{e}")
    text_path = os.path.join(args.book_dir, man.get("source", "text.txt"))
    try:
        paras = load_paragraphs(text_path)
    except FileNotFoundError:
        sys.exit(f"找不到正文：{text_path}")

    n = len(paras)
    bs, be = man.get("body_start"), man.get("body_end")
    markers = man.get("markers", [])
    s = man.get("_stats", {})
    fails, warns, oks = [], [], []

    # 1) 段数一致（para_idx 才靠得住）
    if n != man.get("para_count", n):
        fails.append(f"正文段数({n}) ≠ manifest.para_count({man.get('para_count')})——正文被改过，需重新 ingest。")
    else:
        oks.append(f"段数一致（{n} 段）")

    # 2) body 区间合法
    if not (isinstance(bs, int) and isinstance(be, int) and 0 <= bs < be <= n):
        fails.append(f"body 区间非法 [{bs},{be})（总段 {n}）")

    # 3) markers 基本结构
    idxs = [m["para_idx"] for m in markers]
    if not markers:
        fails.append("没有任何章 marker——整本书没解析出结构。")
    else:
        if any(b <= a for a, b in zip(idxs, idxs[1:])):
            fails.append("章 marker 段号非严格递增——结构错乱。")
        if isinstance(bs, int) and isinstance(be, int):
            off = [i for i in idxs if not (bs <= i < be)]
            if off:
                fails.append(f"{len(off)} 个章 marker 落在 body 区间 [{bs},{be}) 之外。")
        oks.append(f"章数 {len(markers)}，卷/部 {s.get('parts')}，mode={s.get('mode')}")

    # 4) toc 模式：目录章数必须等于正文匹配数
    if s.get("mode") == "toc" and s.get("chapters_in_toc") != s.get("chapters_matched"):
        fails.append(f"目录章数({s.get('chapters_in_toc')}) ≠ 正文匹配({s.get('chapters_matched')})——有章标题没对上，定位会漂。")

    # 5) 切分密度：过度切分（误判正文为标题）/ 过疏（漏章）
    if markers and isinstance(bs, int) and isinstance(be, int) and be > bs:
        per = (be - bs) / len(markers)
        if per < 2:
            fails.append(f"平均每章仅 {per:.1f} 段——疑似把正文行误判成章标题（过度切分）。")
        body_paras = be - bs
        spans = [b - a for a, b in zip(idxs, idxs[1:])] + [be - idxs[-1]]
        med = statistics.median(spans) if spans else 0
        for k, sp in enumerate(spans):
            if body_paras > 200 and sp > 0.4 * body_paras:
                fails.append(f"第 {idxs[k]+1} 段起的一章跨 {sp} 段、占 body 的 {sp/body_paras:.0%}"
                             "——几乎整本书是「一章」，多半漏了章标题。")
            elif sp > max(200, 8 * med):
                warns.append(f"第 {idxs[k]+1} 段起的一章跨 {sp} 段（章中位 {med:.0f} 段）——这段里可能漏了章标题。")

    # 6) 像正文/参考文献的"章标题"（假阳性，例如把"V. S. Nechaeva…"当章号）。
    #    只在正则模式下查：epub-struct 的标题来自权威 NCX 目录，是书自己的标签，
    #    再长再花哨（"Chapter Three: The Dropout: Turn On, Tune In…"）也是真的，不该误判。
    #    真标题可以带 ？！，但很短；正文/引文是又长、又多句末标点/逗号。
    def prose_like(t):
        return (len(t) > 100
                or (len(t) > 30 and len(SENT.findall(t)) >= 2)
                or (t.count("，") + t.count(",")) >= 6)
    if s.get("mode") != "epub-struct":
        prosey = [m["chapter_title"] for m in markers if prose_like(m.get("chapter_title", ""))]
        if prosey:
            bucket = fails if len(prosey) > 0.1 * max(1, len(markers)) else warns
            bucket.append(f"{len(prosey)} 个章标题不像标题、像正文/参考文献，例如 {prosey[0][:50]!r}")

    # 7) body 起点过晚（前面的章可能被当成前置内容吞掉）
    if isinstance(bs, int) and bs > 0.2 * n and bs > 50:
        warns.append(f"body_start={bs}（占全书 {bs/n:.0%}）偏晚——开头几章可能被当成前置内容了。")

    # 8) 空标题
    empty = sum(1 for m in markers if not m.get("chapter_title", "").strip())
    if empty:
        warns.append(f"{empty} 个章标题为空。")

    for o in oks:
        print("  ✓", o)
    for w in warns:
        print("  ⚠️", w)
    for f in fails:
        print("  ✗", f)
    print()
    if fails:
        print(f"结论：FAIL —— {len(fails)} 项硬问题{f'、{len(warns)} 项告警' if warns else ''}，需修复后再用。")
        sys.exit(1)
    print("结论：PASS" + (f"（{len(warns)} 项告警，建议扫一眼）" if warns else "（无告警）"))


if __name__ == "__main__":
    main()
