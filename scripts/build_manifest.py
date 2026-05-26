#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""readaware · ingest 阶段的结构解析器。

把一本书的正文 txt 解析成 manifest.json：卷/章标题在第几段、正文起止、
前置内容（版权/作者的话/目录）与后记的边界。read 阶段的 locate.py 只读这份
manifest，不再重新解析——所有"这本书长什么样"的知识都沉在这里。

用法：
    python3 build_manifest.py text.txt -o manifest.json \
        --title "卡拉马佐夫兄弟" --translator "荣如德"
    python3 build_manifest.py text.txt --toc        # 只打印解析出的结构，自检用

不同译本/版式如果解析不准，调下面几个 --front-heading / --back-heading 或正则即可，
不用改 locate.py。默认值适配"上海译文 / epub 提取、段落单行"的中文版式。
"""
import argparse
import json
import re
import sys

from common import load_paragraphs, norm_ws

# ---- 默认的中文版式启发式（可被命令行覆盖）----
DEFAULT_VOL_RE = r"^第([一二三四五六七八九十]+)卷(?:\s+(.*))?$"
DEFAULT_CHAP_RE = r"^[一二三四五六七八九十]+\s+\S"
DEFAULT_EPILOGUE = "尾声"
DEFAULT_FRONT = ["版权信息", "作者的话", "文前辅文", "献给", "重要人物表"]
DEFAULT_BACK = ["译后记", "编后记", "后记", "附录"]

CN_NUM = {c: i for i, c in enumerate("零一二三四五六七八九", 0)}


def cn_to_int(s):
    """把'一''十''十一''二十三'这类中文数字转 int（够用到几十）。"""
    if s in CN_NUM and s != "十":
        return CN_NUM[s]
    if s == "十":
        return 10
    if s.startswith("十"):
        return 10 + CN_NUM.get(s[1:], 0)
    if "十" in s:
        tens, ones = s.split("十")
        return CN_NUM.get(tens, 1) * 10 + (CN_NUM.get(ones, 0) if ones else 0)
    return CN_NUM.get(s, 0)


def find_body_start(paras, chap_re):
    """正文起点：第一个'章标题段'且其后紧跟长正文段（目录里章标题后跟的是短标题）。"""
    for i in range(len(paras) - 1):
        if chap_re.match(paras[i][1]) and len(paras[i + 1][1]) > 50:
            return i
    return None


def find_toc_start(paras, vol_re):
    """目录起点：第一处匹配卷标题的段（目录里会先出现'第一卷'）。"""
    for i, (_, text) in enumerate(paras):
        if vol_re.match(text):
            return i
    return None


def find_body_end(paras, body_start, back_headings):
    """正文终点：正文起点之后第一个后记类标题段；没有则到文件末尾。"""
    for i in range(body_start + 1, len(paras)):
        if paras[i][1].strip() in back_headings:
            return i
    return len(paras)


def parse_toc(paras, toc_start, body_start, vol_re, chap_re, epilogue):
    """从首个卷标题到正文起点之间解析目录，得到卷与章的规范顺序。"""
    if toc_start is None:
        return []
    vols = []
    for _, text in paras[toc_start:body_start]:
        m = vol_re.match(text)
        if m:
            vols.append({
                "num": cn_to_int(m.group(1)),
                "title": (m.group(2) or "").strip() if m.lastindex and m.lastindex >= 2 else "",
                "chapters": [],
            })
        elif text.strip() == epilogue:
            vols.append({"num": None, "title": epilogue, "chapters": []})
        elif chap_re.match(text) and vols:
            vols[-1]["chapters"].append(text)
    return vols


def map_chapters(paras, body_start, body_end, vols, chap_re):
    """在正文里按目录顺序把章标题匹配回卷。返回 markers 列表。"""
    expected = []  # (vol, chap_idx_in_vol, chap_text)
    for vol in vols:
        for ci, chap in enumerate(vol["chapters"], 1):
            expected.append((vol, ci, chap))
    if not expected:
        return [], 0

    markers = []
    # 正文首段即第一章标题
    v, ci, ct = expected[0]
    markers.append(_marker(paras, body_start, v, ci, ct))
    norm_expected = [norm_ws(e[2]) for e in expected]
    cur = 0
    for i in range(body_start + 1, body_end):
        if cur + 1 < len(expected) and norm_ws(paras[i][1]) == norm_expected[cur + 1]:
            cur += 1
            v, ci, ct = expected[cur]
            markers.append(_marker(paras, i, v, ci, ct))
    return markers, len(expected)


def _marker(paras, idx, vol, chap_idx, chap_text):
    return {
        "para_idx": idx,
        "lineno": paras[idx][0],
        "volume": vol["num"],
        "volume_title": vol["title"],
        "chapter": chap_idx,
        "chapter_title": chap_text,
    }


def find_front_marks(paras, body_start, front_headings):
    """前置内容里出现的分节标题（版权/作者的话…），用于定位时报出所在小节。"""
    marks = []
    for i in range(0, body_start):
        if paras[i][1].strip() in front_headings:
            marks.append({"para_idx": i, "lineno": paras[i][0], "label": paras[i][1].strip()})
    return marks


def build(paras, args):
    vol_re = re.compile(args.vol_re)
    chap_re = re.compile(args.chap_re)
    body_start = find_body_start(paras, chap_re)
    if body_start is None:
        sys.exit("无法定位正文起点：检查 --chap-re 是否匹配本书的章标题格式。")
    toc_start = find_toc_start(paras, vol_re)
    body_end = find_body_end(paras, body_start, args.back)
    vols = parse_toc(paras, toc_start, body_start, vol_re, chap_re, args.epilogue)
    markers, chap_total = map_chapters(paras, body_start, body_end, vols, chap_re)
    front_marks = find_front_marks(paras, body_start, args.front)
    back_label = paras[body_end][1].strip() if body_end < len(paras) else None

    manifest = {
        "title": args.title,
        "translator": args.translator,
        "source": args.source_name,
        "para_count": len(paras),
        "body_start": body_start,
        "body_end": body_end,
        "toc_start": toc_start,
        "back_label": back_label,
        "front_marks": front_marks,
        "markers": markers,
        # 解析自检数字，方便 ingest 时人工核对
        "_stats": {"volumes": len(vols), "chapters_in_toc": chap_total, "chapters_matched": len(markers)},
        "_vols": [{"num": v["num"], "title": v["title"], "chapters": v["chapters"]} for v in vols],
    }
    return manifest


def print_toc(manifest):
    s = manifest["_stats"]
    print(f"标题：{manifest['title'] or '(未填)'}　译者：{manifest['translator'] or '(未填)'}")
    print(f"卷数：{s['volumes']}　目录章数：{s['chapters_in_toc']}　正文匹配到的章：{s['chapters_matched']}")
    if s["chapters_in_toc"] != s["chapters_matched"]:
        print("⚠️  目录章数与正文匹配数不一致——可能有章标题没对上，定位会受影响，建议核对。")
    for v in manifest["_vols"]:
        head = f"第{v['num']}卷 {v['title']}" if v["num"] else v["title"]
        print(f"\n{head}（{len(v['chapters'])} 章）")
        for ch in v["chapters"]:
            print(f"  {ch}")


def main():
    ap = argparse.ArgumentParser(description="把一本书的正文 txt 解析成 readaware manifest.json")
    ap.add_argument("textfile", help="正文 txt 路径")
    ap.add_argument("-o", "--out", help="manifest.json 输出路径（不给则只打印结构）")
    ap.add_argument("--title", default="", help="书名")
    ap.add_argument("--translator", default="", help="译者")
    ap.add_argument("--source-name", default="text.txt", help="manifest 里记录的正文文件名")
    ap.add_argument("--toc", action="store_true", help="只打印解析出的结构后退出（自检）")
    ap.add_argument("--vol-re", default=DEFAULT_VOL_RE, help="卷标题正则（group1=卷号中文数字, group2=卷名）")
    ap.add_argument("--chap-re", default=DEFAULT_CHAP_RE, help="章标题正则")
    ap.add_argument("--epilogue", default=DEFAULT_EPILOGUE, help="无编号的收尾卷名（如'尾声'）")
    ap.add_argument("--front", nargs="*", default=DEFAULT_FRONT, help="前置内容分节标题")
    ap.add_argument("--back", nargs="*", default=DEFAULT_BACK, help="正文后的后记类标题")
    args = ap.parse_args()

    try:
        paras = load_paragraphs(args.textfile)
    except FileNotFoundError:
        sys.exit(f"找不到文件：{args.textfile}")

    manifest = build(paras, args)

    if args.toc or not args.out:
        print_toc(manifest)
        return

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    s = manifest["_stats"]
    print(f"已写入 {args.out}")
    print(f"卷 {s['volumes']}　章 {s['chapters_matched']}/{s['chapters_in_toc']}（匹配/目录）")
    if s["chapters_in_toc"] != s["chapters_matched"]:
        print("⚠️  章数对不齐，建议 --toc 核对后再用。")


if __name__ == "__main__":
    main()
