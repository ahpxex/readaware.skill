#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""readaware · read 阶段的定位器（运行时工具）。

吃一段原文片段，在某本书的正文里找到它，报出卷号/章号和上下文段落。
不再解析结构——直接读 ingest 生成的 manifest.json。所有书都共用这一个脚本。

用法：
    python3 locate.py BOOK_DIR "要查找的原文短句"
    python3 locate.py BOOK_DIR "片段" -B 4 -A 4      # 上下文各 4 段
    python3 locate.py BOOK_DIR "片段" -n 5           # 最多 5 处匹配

BOOK_DIR 是书库里某本书的目录，里面应有 text.txt 和 manifest.json
（默认在 ~/.claude/readaware/books/<slug>/）。
匹配对标点/空格不敏感：先按去空白匹配，找不到再按去标点匹配。
"""
import argparse
import json
import os
import sys

from common import load_paragraphs, norm_strict, norm_ws


def load_book(book_dir):
    man_path = os.path.join(book_dir, "manifest.json")
    try:
        with open(man_path, encoding="utf-8") as f:
            manifest = json.load(f)
    except FileNotFoundError:
        sys.exit(f"找不到 manifest：{man_path}\n这本书还没 ingest，先用 readaware:ingest 导入。")
    text_path = os.path.join(book_dir, manifest.get("source", "text.txt"))
    try:
        paras = load_paragraphs(text_path)
    except FileNotFoundError:
        sys.exit(f"找不到正文：{text_path}")
    if len(paras) != manifest.get("para_count", len(paras)):
        print(f"⚠️  正文段数({len(paras)})与 manifest 记录({manifest.get('para_count')})不符，"
              "定位可能错位，建议重新 ingest。", file=sys.stderr)
    return paras, manifest


def chapter_of(markers, para_idx):
    """二分/线性找出 para_idx 所属的最后一个不晚于它的章 marker。"""
    found = None
    for m in markers:
        if m["para_idx"] <= para_idx:
            found = m
        else:
            break
    return found


def describe(manifest, para_idx):
    body_start = manifest["body_start"]
    body_end = manifest["body_end"]
    toc_start = manifest.get("toc_start")

    if para_idx >= body_end:  # 后记类
        label = manifest.get("back_label") or "后记"
        return f"位置：{label}（正文之后的附记，非小说卷章）"

    if para_idx < body_start:  # 前置内容
        if toc_start is not None and toc_start <= para_idx < body_start:
            return "位置：目录"
        label = "前置内容"
        for fm in reversed(manifest.get("front_marks", [])):
            if fm["para_idx"] <= para_idx:
                label = fm["label"]
                break
        return f"位置：{label}（前置内容，非小说卷章）"

    m = chapter_of(manifest["markers"], para_idx)
    if m is None:
        return "位置：正文（未能归入具体卷章）"
    if m["volume"] is None:
        vol_line = f"卷：{m['volume_title']}"
    else:
        vol_line = f"卷：第{m['volume']}卷 {m['volume_title']}".rstrip()
    return f"{vol_line}\n章：第{m['chapter']}章 · {m['chapter_title']}"


def search(paras, query):
    q1 = norm_ws(query)
    hits = [i for i, (_, t) in enumerate(paras) if q1 and q1 in norm_ws(t)]
    if hits:
        return hits, "去空白匹配"
    q2 = norm_strict(query)
    hits = [i for i, (_, t) in enumerate(paras) if q2 and q2 in norm_strict(t)]
    if hits:
        return hits, "去标点宽松匹配"
    return [], None


def print_match(paras, manifest, hit_idx, before, after, idx, total):
    lineno = paras[hit_idx][0]
    print(f"【匹配 {idx}/{total}】")
    print(describe(manifest, hit_idx))
    print(f"段落：全文第 {hit_idx + 1} 段（文件行 {lineno}）")
    print("─" * 30 + " 上下文 " + "─" * 30)
    lo = max(0, hit_idx - before)
    hi = min(len(paras), hit_idx + after + 1)
    for j in range(lo, hi):
        text = paras[j][1]
        print(f"\n>>> {text}\n" if j == hit_idx else text)
    print("─" * 68)
    print()


def main():
    ap = argparse.ArgumentParser(description="在某本书正文中定位原文片段（读 manifest.json）")
    ap.add_argument("book_dir", help="书目录（含 text.txt 与 manifest.json）")
    ap.add_argument("query", nargs="?", help="要查找的原文片段")
    ap.add_argument("-B", "--before", type=int, default=2, help="上文段落数（默认 2）")
    ap.add_argument("-A", "--after", type=int, default=2, help="下文段落数（默认 2）")
    ap.add_argument("-n", "--max", type=int, default=3, help="最多显示几处匹配（默认 3）")
    args = ap.parse_args()

    paras, manifest = load_book(args.book_dir)
    if not args.query:
        ap.error("请提供要查找的原文片段。")

    hits, mode = search(paras, args.query)
    if not hits:
        print("未在全文中找到这段文字。可能：不在本书 / 是其他译本 / 转述有出入。")
        print("建议换一个更独特的短句、人名或意象再试。")
        return

    shown = min(len(hits), args.max)
    tail = f"，仅显示前 {args.max} 处" if len(hits) > args.max else ""
    print(f"《{manifest.get('title') or '?'}》　匹配方式：{mode}　命中 {len(hits)} 处{tail}\n")
    for k, hit_idx in enumerate(hits[: args.max], 1):
        print_match(paras, manifest, hit_idx, args.before, args.after, k, shown)


if __name__ == "__main__":
    main()
