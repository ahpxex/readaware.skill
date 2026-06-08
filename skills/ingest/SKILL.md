---
name: ReadAware Ingest
description: 把一本书导入 readaware 书库——提取正文、解析卷/章结构、生成可定位的 manifest。当用户想"加一本书""把这个 epub/txt 导进来读""开始读某本新书"时触发。Ingest a book into the reading library so read can locate passages in it.
allowed-tools: Bash, Read, Write, AskUserQuestion
---

# readaware:ingest — turn a book into a "locatable structure"

Goal: put the user's book into the library `~/.claude/readaware/books/<slug>/`, holding
`text.txt` (cleaned body text) and `manifest.json` (which paragraph each volume/chapter
starts at, and the front-matter/back-matter boundaries). Afterwards `readaware:read` uses
this manifest to precisely locate the passages the user throws at it.

The scripts live in `${CLAUDE_PLUGIN_ROOT}/scripts/`: `build_manifest.py` does the structure parsing.

## Steps

### 1. Get the body text as a txt
- A `.txt` from the user is easiest — use it directly.
- For an `.epub`: use `pandoc input.epub -t plain -o text.txt`; if there's no pandoc, try
  `ebook-convert` (Calibre). If neither exists, tell the user to convert to txt first —
  don't force it.
- Target format: **one paragraph per line, no blank lines between paragraphs** (epub
  extraction is usually like this naturally). `build_manifest.py` splits on "non-empty
  line = one paragraph".

### 2. Pick a slug, make the dir, drop in the text
- Give the book a short slug (lowercase English, e.g. `karamazov`, `brothers-k`).
- `mkdir -p ~/.claude/readaware/books/<slug>`, copy the body text in, and name it `text.txt`.

### 3. Self-check the structure before writing the manifest (key — don't skip)
First run `--toc` to see whether parsing is right, and **hand the result to the user to verify**:
```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/build_manifest.py" \
    ~/.claude/readaware/books/<slug>/text.txt \
    --title "Title" --translator "Translator" --toc
```
Check two things: **whether the volume/chapter counts are right**; and if the script warns
"TOC chapter count ≠ body match count", some chapter headings didn't line up and locating
will drift.

### 4. If the layout is off, tune parameters — don't edit the script
`build_manifest.py`'s parsing heuristics default to a Chinese layout (`第X卷`,
Chinese-numeral chapter titles, `尾声`, `作者的话/译后记`, etc.). When a different
layout/translation doesn't line up, adjust the command-line parameters and retry:
- `--vol-re` (volume-title regex; group1 = volume number, group2 = volume name)
- `--chap-re` (chapter-title regex)
- `--epilogue` (name of an unnumbered closing volume)
- `--front` (list of front-matter section titles), `--back` (list of back-matter titles)

The differences live in parameters/data; `locate.py` never moves. Once `--toc` looks right,
go to the next step.

### 5. Write the manifest
```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/build_manifest.py" \
    ~/.claude/readaware/books/<slug>/text.txt \
    -o ~/.claude/readaware/books/<slug>/manifest.json \
    --title "Title" --translator "Translator"   # carry over any parameters you tuned in step 4
```

### 6. (Optional but recommended) Write a book card so read "knows" the book better
In the book dir, write `card.md`: this book's core motifs, main characters, and structures
worth stopping for. `read` references it during analysis so the interpretation hugs *this*
book instead of being generic. Write it from what you know about the book, **flag anything
uncertain**, and don't make things up.

### 7. Set it as the active book
Write it into `~/.claude/readaware/state.json`:
```json
{"active_book": "<slug>"}
```
(Create the file if it doesn't exist. `read` defaults to `active_book`; it can be omitted
when the library has only one book.)

## When done
Tell the user: which book was ingested, how many volumes and chapters were parsed, where it
lives, and whether a card was written. They can start `readaware:read`.
