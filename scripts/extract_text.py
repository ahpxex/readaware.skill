#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""readaware · ingest 第 1 步：把 .txt / .epub / .html 提取成正文格式。

输出 build_manifest.py 期望的格式：**一段一行**（段内换行/多空格折叠成单行），空行丢弃。
纯标准库，不依赖 pandoc / calibre。

对 .epub 还会顺带产出一份**结构边车** `<out>.struct.json`：从 epub 自带的 NCX/nav 目录
取出章/部标题及其所在段落。这是 epub 里**权威的结构信息**——比事后用正则猜版式靠谱得多
（人名缩写"V."不会再被当成罗马数字章号，章号单独成行的书也不会漏章）。
build_manifest.py 见到这份边车就直接用它，没有才退回正则解析。

用法：
    python3 extract_text.py input.epub -o text.txt   # 同时写出 text.struct.json
    python3 extract_text.py input.txt  -o text.txt
    python3 extract_text.py input.epub               # 不给 -o 则打到 stdout（不写边车）
"""
import argparse
import json
import os
import re
import sys
import zipfile
from html.parser import HTMLParser
from xml.etree import ElementTree as ET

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


def _resolve(base, href):
    href = href.split("#")[0]
    return os.path.normpath(os.path.join(base, href)).replace(os.sep, "/") if base else href


def _parse_ncx(z, ncx_path):
    """解析 NCX 目录 → [(depth, label, src_file)]，按文档顺序，含嵌套深度。"""
    try:
        root = ET.fromstring(z.read(ncx_path))
    except Exception:
        return []
    ncx_dir = os.path.dirname(ncx_path)
    out = []

    def text_of(navlabel):
        for t in navlabel.iter():
            if _localname(t.tag) == "text" and t.text:
                return t.text.strip()
        return ""

    def walk(el, depth):
        for child in el:
            if _localname(child.tag) != "navPoint":
                continue
            label, src = "", ""
            for sub in child:
                ln = _localname(sub.tag)
                if ln == "navLabel":
                    label = text_of(sub)
                elif ln == "content":
                    src = sub.get("src", "")
            if src:
                out.append((depth, label, _resolve(ncx_dir, src)))
            walk(child, depth + 1)

    for el in root.iter():
        if _localname(el.tag) == "navMap":
            walk(el, 1)
            break
    return out


def _parse_nav(z, nav_path):
    """解析 EPUB3 nav 文档的 toc（无 NCX 时的后备）→ [(depth, label, src_file)]。"""
    try:
        data = z.read(nav_path).decode("utf-8", "ignore")
    except Exception:
        return []
    nav_dir = os.path.dirname(nav_path)
    # 粗解析：找 epub:type="toc" 的 nav 块里的 <a href>，按出现顺序（深度信息略）
    m = re.search(r'<nav[^>]*epub:type="toc".*?>(.*?)</nav>', data, re.S | re.I)
    block = m.group(1) if m else data
    out = []
    for href, label in re.findall(r'<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S | re.I):
        label = re.sub(r"<[^>]+>", "", label).strip()
        out.append((1, label, _resolve(nav_dir, href)))
    return out


def epub_extract(path):
    """返回 (paragraphs, headings)。headings=[{para_idx,title,depth}]，无目录时为 []。"""
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        try:
            root = ET.fromstring(z.read("META-INF/container.xml"))
        except KeyError:
            sys.exit("不是合法 epub：缺 META-INF/container.xml")
        opf_path = next((el.get("full-path") for el in root.iter()
                         if _localname(el.tag) == "rootfile" and el.get("full-path")), None)
        if not opf_path or opf_path not in names:
            sys.exit("不是合法 epub：找不到 OPF。")
        base = os.path.dirname(opf_path)
        opf = ET.fromstring(z.read(opf_path))
        manifest, spine, ncx_id, nav_href = {}, [], None, None
        for el in opf.iter():
            ln = _localname(el.tag)
            if ln == "item" and el.get("id"):
                manifest[el.get("id")] = el.get("href")
                props = el.get("properties", "")
                if "nav" in props.split():
                    nav_href = el.get("href")
                if el.get("media-type") == "application/x-dtbncx+xml":
                    ncx_id = el.get("id")
            elif ln == "itemref" and el.get("idref"):
                spine.append(el.get("idref"))

        # 按 spine 顺序提取，记录每个文件的起始段
        paras, file_start = [], {}
        for idref in spine:
            href = manifest.get(idref)
            if not href:
                continue
            key = _resolve(base, href)
            for cand in (key, os.path.join(base, href.split("#")[0]) if base else href.split("#")[0]):
                if cand in names:
                    file_start.setdefault(key, len(paras))
                    file_start.setdefault(os.path.basename(key), len(paras))
                    paras.extend(xhtml_to_paras(z.read(cand).decode("utf-8", "ignore")))
                    break

        # 目录：优先 NCX，其次 nav
        toc = []
        ncx_path = _resolve(base, manifest[ncx_id]) if ncx_id and ncx_id in manifest else None
        if ncx_path and ncx_path in names:
            toc = _parse_ncx(z, ncx_path)
        elif nav_href:
            toc = _parse_nav(z, _resolve(base, nav_href))

        # 不在这里按 para 去重——空的"卷分隔页"会让卷标题和它的第一章落在同一段，
        # 去重会误删第一章。同段的多条目交给 build_manifest 处理（卷设上下文、章建 marker）。
        headings = []
        for depth, label, src in toc:
            pa = file_start.get(src)
            if pa is None:
                pa = file_start.get(os.path.basename(src))
            if pa is None or not label:
                continue
            headings.append({"para_idx": pa, "title": label, "depth": depth})
        headings.sort(key=lambda h: (h["para_idx"], h["depth"]))
        return paras, headings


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
    headings = []
    if ext == ".epub":
        paras, headings = epub_extract(args.input)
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
        msg = f"已写入 {args.out}（{len(paras)} 段）"
        if headings:
            struct_path = os.path.splitext(args.out)[0] + ".struct.json"
            with open(struct_path, "w", encoding="utf-8") as f:
                json.dump({"headings": headings}, f, ensure_ascii=False, indent=2)
            msg += f"；结构边车 {os.path.basename(struct_path)}（{len(headings)} 个目录条目）"
        print(msg)
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
