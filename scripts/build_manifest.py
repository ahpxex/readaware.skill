#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""readaware · ingest 阶段的结构解析器（通用版）。

把一本书的正文 txt 解析成 manifest.json：卷/部、章在第几段、正文起止、
前置内容（版权/作者的话/目录）与后记的边界。read 阶段的 locate.py 只读这份
manifest，不再重新解析。

通用策略（不再只认某一种版式）：
  1. 用一套覆盖中/英/数字/罗马数字的 heading 规则识别"卷/部"标题与"章"标题；
     卷/部是**可选**的——只有章、没有卷的扁平书也能解析。
  2. 有目录（正文前一段密集的标题块）→ 按目录顺序拿卷+章，再到正文按序匹配章标题。
     这条路适合"卷标题只出现在目录、正文靠章号重置换卷"的书（如多数中文长篇）。
  3. 没目录 → 直接扫正文：每个卷/部标题起一个新卷；没有卷标题时，靠章号重置推断卷边界；
     连章号都没有就当成单层扁平结构。
  4. 目录解析出来但正文匹配率过低（版式对不齐）→ 自动回退到扫正文。

仍可用命令行覆盖识别规则（--part-re / --chap-re / --epilogue / --front / --back），
但默认值已能直接处理大部分中英文版式，通常不需要调。

用法：
    python3 build_manifest.py text.txt -o manifest.json --title "书名" --translator "译者"
    python3 build_manifest.py text.txt --toc        # 只打印解析出的结构，自检用
"""
import argparse
import json
import os
import re
import sys

from common import load_paragraphs, norm_ws

# ============ 数字解析（中文数字 / 阿拉伯 / 罗马 / 英文词）============
CN_NUM = {c: i for i, c in enumerate("零一二三四五六七八九", 0)}
CN_NUM["两"] = 2
EN_ONES = {w: i for i, w in enumerate(
    ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
     "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
     "seventeen", "eighteen", "nineteen"], 0)}
EN_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
           "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}


def cn_to_int(s):
    if s in CN_NUM and s != "十":
        return CN_NUM[s]
    if s == "十":
        return 10
    if s.startswith("十"):
        return 10 + CN_NUM.get(s[1:], 0)
    if "十" in s:
        tens, ones = s.split("十", 1)
        return CN_NUM.get(tens, 1) * 10 + (CN_NUM.get(ones, 0) if ones else 0)
    if "百" in s:  # 够用到几百
        h, rest = s.split("百", 1)
        n = CN_NUM.get(h, 1) * 100
        return n + (cn_to_int(rest) if rest and rest != "零" else 0)
    return CN_NUM.get(s, None)


def roman_to_int(s):
    s = s.upper()
    if not s or any(c not in ROMAN for c in s):
        return None
    total, prev = 0, 0
    for c in reversed(s):
        v = ROMAN[c]
        total += -v if v < prev else v
        prev = max(prev, v)
    return total


def en_words_to_int(s):
    s = s.strip().lower().replace("-", " ")
    parts = s.split()
    if not parts:
        return None
    if len(parts) == 1:
        if parts[0] in EN_ONES:
            return EN_ONES[parts[0]]
        if parts[0] in EN_TENS:
            return EN_TENS[parts[0]]
        return None
    if len(parts) == 2 and parts[0] in EN_TENS and parts[1] in EN_ONES and EN_ONES[parts[1]] < 10:
        return EN_TENS[parts[0]] + EN_ONES[parts[1]]
    return None


def to_int(token):
    """把一个数字 token（任意体系）转成 int，认不出返回 None。"""
    if token is None:
        return None
    t = token.strip()
    if not t:
        return None
    if t.isdigit():
        return int(t)
    if all(c in CN_NUM or c in "十百千零〇两" for c in t):
        v = cn_to_int(t)
        if v is not None:
            return v
    if all(c in "IVXLCDMivxlcdm" for c in t):
        v = roman_to_int(t)
        if v is not None:
            return v
    return en_words_to_int(t)


# ============ heading 识别规则（可被命令行覆盖）============
# 数字 token：中文数字 / 阿拉伯 / 罗马 / 英文词
_NUM = r"[0-9]+|[IVXLCDMivxlcdm]+|[一二三四五六七八九十百千零〇两]+|[A-Za-z]+(?:[ -][A-Za-z]+)?"
_TAIL = r"(?:[\s:：．.、·—\-]+(.*))?$"  # 可选的标题尾巴

# 卷/部级（第X卷/部/篇、Part/Book/Volume X）
DEFAULT_PART_RES = [
    rf"^第\s*({_NUM})\s*[卷部篇]{_TAIL}",
    rf"^(?:Part|Book|Volume)\s+({_NUM})\b{_TAIL}",
]
# 章级·带前缀（第X章/回/节、Chapter X）——标题可长
DEFAULT_CHAP_PREFIX_RES = [
    rf"^第\s*({_NUM})\s*[章回节折出]{_TAIL}",
    rf"^(?:Chapter|CHAPTER|Ch\.)\s+({_NUM})\b{_TAIL}",
]
# 章级·裸数字（"一 标题" / "1. 标题" / "IV 标题"）——要求短、无句末标点，避免误吞正文句子
DEFAULT_CHAP_BARE_RES = [
    r"^([一二三四五六七八九十]+)\s+(\S.*)$",          # 中文数字 + 空格 + 标题（多数中文长篇）
    r"^([0-9]+)[.、．]\s*(\S.*)$",                      # 1. 标题
    r"^([IVXLCDM]+)[.、．]\s*(\S.*)$",                  # IV. 标题
]
DEFAULT_EPILOGUE = ["尾声", "终曲", "Epilogue", "Epilog"]
DEFAULT_FRONT = ["版权信息", "作者的话", "文前辅文", "献给", "重要人物表",
                 "前言", "序", "序言", "目录", "Contents", "Preface", "Foreword", "Introduction"]
DEFAULT_BACK = ["译后记", "编后记", "后记", "附录", "注释",
                "Afterword", "Postscript", "Appendix", "Notes", "Acknowledgments"]

# 裸数字 heading（"一 标题"）的最大长度——只为挡住"碰巧以数字+空格开头的整段正文"。
# 不按句末标点过滤：真实章标题里常含 。！？（如"定当如此，定当如此！"）。
BARE_MAX_LEN = 80


class Layout:
    """把一组识别规则编译好，提供 parse_heading。"""

    def __init__(self, part_res, chap_prefix_res, chap_bare_res, epilogue):
        self.part = [re.compile(r) for r in part_res]
        self.chap_prefix = [re.compile(r) for r in chap_prefix_res]
        self.chap_bare = [re.compile(r) for r in chap_bare_res]
        self.epilogue = set(epilogue)

    def parse_heading(self, text):
        """返回 {'level':'part'|'chapter','num':int|None,'title':str,'raw':str} 或 None。"""
        t = text.strip()
        if not t:
            return None
        for r in self.part:
            m = r.match(t)
            if m:
                return {"level": "part", "num": to_int(m.group(1)),
                        "title": (m.group(2) or "").strip() if m.lastindex and m.lastindex >= 2 else "",
                        "raw": t}
        if t in self.epilogue:
            return {"level": "part", "num": None, "title": t, "raw": t}
        for r in self.chap_prefix:
            m = r.match(t)
            if m:
                return {"level": "chapter", "num": to_int(m.group(1)),
                        "title": (m.group(2) or "").strip() if m.lastindex and m.lastindex >= 2 else "",
                        "raw": t}
        if len(t) <= BARE_MAX_LEN:
            for r in self.chap_bare:
                m = r.match(t)
                if m:
                    return {"level": "chapter", "num": to_int(m.group(1)),
                            "title": (m.group(2) or "").strip(), "raw": t}
        return None


# ============ 边界探测 ============
def find_body_start(paras, layout, lookahead=3):
    """正文起点：第一个"章标题段"，其后在遇到下一个标题之前先出现非标题段落。

    这是区分目录与正文的关键信号——目录里章标题后面紧跟的是另一个标题，正文里章标题
    后面紧跟的是散文。**不靠长度阈值**：开篇段落很短的章也能正确识别为正文起点。
    """
    for i in range(len(paras) - 1):
        h = layout.parse_heading(paras[i][1])
        if not h or h["level"] != "chapter":
            continue
        for j in range(i + 1, min(i + 1 + lookahead, len(paras))):
            if layout.parse_heading(paras[j][1]):
                break  # 先遇到另一个标题 → i 多半是目录条目，跳过
            return i  # 先遇到非标题段落（散文）→ i 是正文里第一章
    return None


def find_toc_start(paras, body_start, layout, max_gap=3, min_headings=2):
    """目录起点：从 body_start 往上回溯，圈出紧贴正文的那段密集标题块。

    允许块内夹少量非标题行（如"目录"标题、卷名说明）。圈不出足够标题就当没有目录。
    """
    if body_start is None or body_start <= 0:
        return None
    toc_start, gap, count = None, 0, 0
    for i in range(body_start - 1, -1, -1):
        if layout.parse_heading(paras[i][1]):
            toc_start, gap, count = i, 0, count + 1
        else:
            gap += 1
            if gap > max_gap:
                break
    return toc_start if count >= min_headings else None


def find_body_end(paras, body_start, back_headings):
    """正文终点：正文起点之后第一个后记类标题段；没有则到文件末尾。"""
    back = set(back_headings)
    for i in range(body_start + 1, len(paras)):
        if paras[i][1].strip() in back:
            return i
    return len(paras)


def find_front_marks(paras, body_start, front_headings):
    front = set(front_headings)
    return [{"para_idx": i, "lineno": paras[i][0], "label": paras[i][1].strip()}
            for i in range(0, body_start) if paras[i][1].strip() in front]


# ============ 两条解析路径 ============
def parse_toc(paras, toc_start, body_start, layout):
    """目录区 → 卷/部与章的规范顺序。卷可选：只有章时归入一个隐式卷。"""
    if toc_start is None:
        return []
    parts = []
    for _, text in paras[toc_start:body_start]:
        h = layout.parse_heading(text)
        if not h:
            continue
        if h["level"] == "part":
            parts.append({"num": h["num"], "title": h["title"],
                          "label": text.strip(), "chapters": []})
        else:
            if not parts:
                parts.append({"num": None, "title": "", "label": "", "chapters": []})
            parts[-1]["chapters"].append(text.strip())
    return parts


def _marker(idx, lineno, part, chap_idx, chap_raw, gidx):
    return {"para_idx": idx, "lineno": lineno,
            "part": part["num"], "part_title": part["title"], "part_label": part["label"],
            "chapter": chap_idx, "chapter_title": chap_raw.strip(), "global_chapter": gidx}


def map_chapters_via_toc(paras, body_start, body_end, parts):
    """按目录顺序，把章标题在正文里逐个匹配回卷。返回 markers。"""
    expected = []  # (part, chap_idx_in_part, chap_text)
    for p in parts:
        for ci, chap in enumerate(p["chapters"], 1):
            expected.append((p, ci, chap))
    if not expected:
        return [], 0
    markers = []
    p, ci, ct = expected[0]
    markers.append(_marker(body_start, paras[body_start][0], p, ci, ct, 1))
    norm_expected = [norm_ws(e[2]) for e in expected]
    cur, gidx = 0, 1
    for i in range(body_start + 1, body_end):
        if cur + 1 < len(expected) and norm_ws(paras[i][1]) == norm_expected[cur + 1]:
            cur += 1
            gidx += 1
            p, ci, ct = expected[cur]
            markers.append(_marker(i, paras[i][0], p, ci, ct, gidx))
    return markers, len(expected)


def scan_body(paras, body_start, body_end, layout):
    """没目录时直接扫正文。卷靠卷标题或章号重置推断，都没有就单层扁平。"""
    markers = []
    part_idx, part_label = 0, ""
    chap_in_part, gidx, prev_num = 0, 0, None
    saw_part_heading = False
    for i in range(body_start, body_end):
        h = layout.parse_heading(paras[i][1])
        if not h:
            continue
        if h["level"] == "part":
            part_idx += 1
            part_label = paras[i][1].strip()
            chap_in_part, prev_num = 0, None
            saw_part_heading = True
            continue
        num = h["num"]
        if (not saw_part_heading and prev_num is not None and num is not None
                and num <= prev_num):  # 章号重置 → 新卷
            part_idx += 1
            chap_in_part, part_label = 0, ""
        chap_in_part += 1
        gidx += 1
        prev_num = num
        markers.append({"para_idx": i, "lineno": paras[i][0],
                        "part": part_idx if part_idx > 0 else None,
                        "part_title": "", "part_label": part_label,
                        "chapter": chap_in_part, "chapter_title": paras[i][1].strip(),
                        "global_chapter": gidx})
    return markers


# ============ 用 epub 自带结构（extract_text.py 产出的边车）解析 ============
EXTRA_BODY_RE = re.compile(
    r"^\s*(Prologue|Epilogue|Interlude|Preamble|Prelude|序幕|楔子|尾声|终章|终曲|序章)\b", re.I)


def load_struct(textfile):
    """找 <textfile 去扩展名>.struct.json（extract_text.py 对 epub 产出的目录结构）。"""
    path = os.path.splitext(textfile)[0] + ".struct.json"
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (ValueError, OSError):
            return None
    return None


def build_from_struct(paras, struct, args, layout):
    """有 epub 目录结构时直接用它——比正则猜版式可靠。信息不足则返回 None 退回正则。"""
    H = sorted((h for h in struct.get("headings", []) if 0 <= h["para_idx"] < len(paras)),
               key=lambda h: h["para_idx"])
    if len(H) < 2:
        return None

    def is_body_title(t):
        return layout.parse_heading(t) is not None or bool(EXTRA_BODY_RE.match(t))

    flags = [is_body_title(h["title"]) for h in H]
    if not any(flags):
        return None  # 目录条目都不像正文卷章（标题没编号）→ 退回正则
    first = flags.index(True)
    last = len(flags) - 1 - flags[::-1].index(True)
    front, body, back = H[:first], H[first:last + 1], H[last + 1:]

    body_depths = sorted({h["depth"] for h in body})
    part_depth = body_depths[0] if len(body_depths) >= 2 else None

    markers = []
    cur_part_label, cur_part_num, chap_in_part, gidx = "", None, 0, 0
    for h in body:
        ph = layout.parse_heading(h["title"])
        is_part = (part_depth is not None and h["depth"] == part_depth) or (ph and ph["level"] == "part")
        if is_part:
            cur_part_label = h["title"]
            cur_part_num = ph["num"] if ph else None
            chap_in_part = 0
            continue
        if markers and markers[-1]["para_idx"] == h["para_idx"]:
            continue  # 同一段已有章 marker（多锚点/空分隔页），不重复
        chap_in_part += 1
        gidx += 1
        markers.append({"para_idx": h["para_idx"], "lineno": paras[h["para_idx"]][0],
                        "part": cur_part_num, "part_title": "", "part_label": cur_part_label,
                        "chapter": chap_in_part, "chapter_title": h["title"], "global_chapter": gidx})
    if not markers:
        return None

    body_start = markers[0]["para_idx"]
    body_end = back[0]["para_idx"] if back else len(paras)
    front_marks = [{"para_idx": h["para_idx"], "lineno": paras[h["para_idx"]][0], "label": h["title"]}
                   for h in front]
    n_parts = len({(m["part"], m["part_label"]) for m in markers})
    return {
        "title": args.title, "translator": args.translator, "source": args.source_name,
        "para_count": len(paras), "body_start": body_start, "body_end": body_end,
        "toc_start": front[-1]["para_idx"] + 1 if front else None,
        "back_label": back[0]["title"] if back else None,
        "front_marks": front_marks, "markers": markers,
        "_stats": {"mode": "epub-struct", "parts": n_parts,
                   "chapters_in_toc": len(markers), "chapters_matched": len(markers)},
        "_parts": [],
    }


# ============ 组装 ============
def build(paras, args):
    # --chap-re 给的额外规则按"带前缀"追加；裸数字规则保持默认，避免误伤正文。
    layout = Layout(args.part_re, DEFAULT_CHAP_PREFIX_RES + args.chap_re,
                    DEFAULT_CHAP_BARE_RES, args.epilogue)

    struct = load_struct(args.textfile)  # epub 自带目录优先
    if struct:
        m = build_from_struct(paras, struct, args, layout)
        if m:
            return m

    body_start = find_body_start(paras, layout)
    if body_start is None:
        sys.exit("无法定位正文起点：没识别到『章标题段+紧跟长正文』。"
                 "检查版式，或用 --chap-re / --part-re 补充本书的标题格式。")
    toc_start = find_toc_start(paras, body_start, layout)
    body_end = find_body_end(paras, body_start, args.back)

    parts = parse_toc(paras, toc_start, body_start, layout)
    chap_in_toc = sum(len(p["chapters"]) for p in parts)
    mode = "scan"
    if chap_in_toc:
        markers, chap_total = map_chapters_via_toc(paras, body_start, body_end, parts)
        mode = "toc"
        if len(markers) < 0.6 * chap_total:  # 目录与正文对不齐 → 回退扫正文
            markers = scan_body(paras, body_start, body_end, layout)
            chap_total = len(markers)
            mode = "scan(toc-fallback)"
    else:
        markers = scan_body(paras, body_start, body_end, layout)
        chap_total = len(markers)

    front_marks = find_front_marks(paras, body_start, args.front)
    back_label = paras[body_end][1].strip() if body_end < len(paras) else None
    n_parts = len({(m["part"], m["part_label"]) for m in markers}) if mode != "toc" else len(parts)

    return {
        "title": args.title, "translator": args.translator, "source": args.source_name,
        "para_count": len(paras), "body_start": body_start, "body_end": body_end,
        "toc_start": toc_start, "back_label": back_label,
        "front_marks": front_marks, "markers": markers,
        "_stats": {"mode": mode, "parts": n_parts,
                   "chapters_in_toc": chap_in_toc, "chapters_matched": len(markers)},
        "_parts": [{"num": p["num"], "title": p["title"], "label": p["label"],
                    "chapters": p["chapters"]} for p in parts],
    }


def print_toc(manifest):
    s = manifest["_stats"]
    print(f"标题：{manifest['title'] or '(未填)'}　译者：{manifest['translator'] or '(未填)'}")
    print(f"解析方式：{s['mode']}　卷/部：{s['parts']}　"
          f"目录章数：{s['chapters_in_toc']}　正文匹配到的章：{s['chapters_matched']}")
    if s["mode"] == "toc" and s["chapters_in_toc"] != s["chapters_matched"]:
        print("⚠️  目录章数与正文匹配数不一致——可能有章标题没对上，定位会受影响，建议核对。")
    if manifest["_parts"]:  # 有目录：按卷打印
        for p in manifest["_parts"]:
            head = p["label"] or (p["title"] or "（卷）")
            print(f"\n{head}（{len(p['chapters'])} 章）")
            for ch in p["chapters"]:
                print(f"  {ch}")
    else:  # 扫正文：按 marker 打印
        cur = object()
        for m in manifest["markers"]:
            key = (m["part"], m["part_label"])
            if key != cur:
                cur = key
                head = m["part_label"] or (f"第 {m['part']} 卷/部" if m["part"] else "（正文）")
                print(f"\n{head}")
            print(f"  {m['chapter_title']}")


def main():
    ap = argparse.ArgumentParser(description="把一本书的正文 txt 解析成 readaware manifest.json（通用版）")
    ap.add_argument("textfile", help="正文 txt 路径")
    ap.add_argument("-o", "--out", help="manifest.json 输出路径（不给则只打印结构）")
    ap.add_argument("--title", default="", help="书名")
    ap.add_argument("--translator", default="", help="译者")
    ap.add_argument("--source-name", default="text.txt", help="manifest 里记录的正文文件名")
    ap.add_argument("--toc", action="store_true", help="只打印解析出的结构后退出（自检）")
    ap.add_argument("--part-re", nargs="*", default=DEFAULT_PART_RES,
                    help="卷/部标题正则（group1=卷号, group2=卷名），可给多条")
    ap.add_argument("--chap-re", nargs="*", default=[],
                    help="额外的带前缀章标题正则（group1=章号, group2=章名），追加在默认规则之后")
    ap.add_argument("--epilogue", nargs="*", default=DEFAULT_EPILOGUE, help="无编号的收尾卷名")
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
    detail = {"toc": f"/{s['chapters_in_toc']}（匹配/目录）",
              "epub-struct": "（来自 epub 目录）"}.get(s["mode"], "（扫正文）")
    print(f"已写入 {args.out}")
    print(f"解析方式 {s['mode']}　卷/部 {s['parts']}　章 {s['chapters_matched']}{detail}")
    if s["mode"] == "toc" and s["chapters_in_toc"] != s["chapters_matched"]:
        print("⚠️  章数对不齐，建议 --toc 核对后再用。")


if __name__ == "__main__":
    main()
