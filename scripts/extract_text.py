#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""readaware · ingest 第 1 步：把 .txt / .epub 提取成正文格式。

输出格式正是 build_manifest.py 期望的：**一段一行**（段内换行/多空格折叠成单行），
空行自动丢弃。纯标准库实现，不依赖 pandoc / calibre。

用法：
    python3 extract_text.py input.epub -o text.txt
    python3 extract_text.py input.txt  -o text.txt   # .txt 也过一遍，做规整
    python3 extract_text.py input.epub               # 不给 -o 则打到 stdout

epub 即一个 zip：META-INF/container.xml 指向 OPF；OPF 的 spine 给出 XHTML 的阅读顺序。
我们按 spine 顺序读每个 XHTML，按块级标签切段、去标签、折叠空白。
.html/.xhtml 单文件也支持。
"""
import argparse
import os
import re
import sys
import zipfile
from html.parser import HTMLParser
from xml.etree import ElementTree as ET

# 这些块级标签的边界即段落边界
BLOCK_TAGS = {"p", "div", "br", "li", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6",
              "tr", "section", "article", "header", "footer", "pre", "figcaption"}
SKIP_TAGS = {"script", "style", "head"}


class TextExtractor(HTMLParser):
    """把一段 (X)HTML 抽成段落列表。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.paras, self.cur, self.skip = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip += 1
        if tag in BLOCK_TAGS:
            self._flush()

    def handle_startendtag(self, tag, attrs):
        if tag in BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS and self.skip:
            self.skip -= 1
        if tag in BLOCK_TAGS:
            self._flush()

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.cur.append(data)

    def _flush(self):
        if self.cur:
            line = re.sub(r"\s+", " ", "".join(self.cur)).strip()
            if line:
                self.paras.append(line)
            self.cur = []

    def result(self):
        self._flush()
        return self.paras


def xhtml_to_paras(data):
    p = TextExtractor()
    try:
        p.feed(data)
    except Exception:
        pass  # 容忍个别文件解析异常，尽量多拿
    return p.result()


def _localname(tag):
    return tag.split("}")[-1]


def epub_paragraphs(path):
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        # 1) container.xml → OPF 路径
        try:
            root = ET.fromstring(z.read("META-INF/container.xml"))
        except KeyError:
            sys.exit("不是合法 epub：缺 META-INF/container.xml")
        opf_path = None
        for el in root.iter():
            if _localname(el.tag) == "rootfile" and el.get("full-path"):
                opf_path = el.get("full-path")
                break
        if not opf_path or opf_path not in names:
            sys.exit("不是合法 epub：找不到 OPF。")
        base = os.path.dirname(opf_path)
        opf = ET.fromstring(z.read(opf_path))
        # 2) OPF manifest（id→href）+ spine（阅读顺序）
        manifest, spine = {}, []
        for el in opf.iter():
            ln = _localname(el.tag)
            if ln == "item" and el.get("id"):
                manifest[el.get("id")] = el.get("href")
            elif ln == "itemref" and el.get("idref"):
                spine.append(el.get("idref"))
        # 3) 按 spine 顺序提取
        paras = []
        for idref in spine:
            href = manifest.get(idref)
            if not href:
                continue
            href = href.split("#")[0]
            cand = os.path.normpath(os.path.join(base, href)) if base else href
            for key in (cand, cand.replace(os.sep, "/"), href):
                if key in names:
                    data = z.read(key).decode("utf-8", "ignore")
                    paras.extend(xhtml_to_paras(data))
                    break
        return paras


def html_paragraphs(path):
    with open(path, encoding="utf-8", errors="ignore") as f:
        return xhtml_to_paras(f.read())


def txt_paragraphs(path):
    out = []
    with open(path, encoding="utf-8", errors="ignore") as f:
        for raw in f:
            t = re.sub(r"\s+", " ", raw).strip()
            if t:
                out.append(t)
    return out


def main():
    ap = argparse.ArgumentParser(description="把 .txt/.epub/.html 提取成 readaware 正文（一段一行）")
    ap.add_argument("input", help="输入文件（.txt / .epub / .html / .xhtml）")
    ap.add_argument("-o", "--out", help="输出 txt 路径（不给则打到 stdout）")
    args = ap.parse_args()

    if not os.path.exists(args.input):
        sys.exit(f"找不到文件：{args.input}")
    ext = os.path.splitext(args.input)[1].lower()
    if ext == ".epub":
        paras = epub_paragraphs(args.input)
    elif ext in (".html", ".xhtml", ".htm"):
        paras = html_paragraphs(args.input)
    elif ext in (".txt", ""):
        paras = txt_paragraphs(args.input)
    else:
        sys.exit(f"不支持的格式：{ext or '(无扩展名)'}（支持 .txt / .epub / .html）")

    if not paras:
        sys.exit("没提取到任何正文——文件可能是扫描版、DRM 加密或空文件。")

    text = "\n".join(paras) + "\n"
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"已写入 {args.out}（{len(paras)} 段）")
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
