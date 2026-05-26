#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""readaware 共享工具：段落加载 + 文本归一化。

build_manifest.py（ingest 时）和 locate.py（read 时）都从这里加载段落，
保证两边对"第几段"的理解完全一致——manifest 里的 para_idx 才靠得住。
"""
import re
import unicodedata


def norm_ws(s):
    """去掉所有空白（含全角空格），用于第一道精确匹配。"""
    return re.sub(r"\s+", "", s.replace("　", ""))


def norm_strict(s):
    """更激进：去空白、去标点符号、去符号，用于宽松匹配。"""
    s = norm_ws(s)
    out = []
    for ch in s:
        cat = unicodedata.category(ch)
        if cat.startswith("P") or cat.startswith("S") or cat == "Zs":
            continue
        out.append(ch)
    return "".join(out)


def load_paragraphs(path):
    """每个非空行即一个段落（epub 提取的 txt 段落天然单行）。

    返回 [(lineno, text)]。这是 ingest 与 read 共同的"段落坐标系"，
    两边必须用同一个函数，否则 manifest 的 para_idx 会错位。
    """
    paras = []
    with open(path, encoding="utf-8") as f:
        for lineno, raw in enumerate(f, 1):
            text = raw.rstrip("\n")
            if text.strip():
                paras.append((lineno, text))
    return paras
