---
name: ReadAware Ingest
description: 把一本书导入 readaware 书库——提取正文、解析卷/章结构、生成可定位的 manifest。当用户想"加一本书""把这个 epub/txt 导进来读""开始读某本新书"时触发。Ingest a book into the reading library so read can locate passages in it.
allowed-tools: Bash, Read, Write, AskUserQuestion
---

# readaware:ingest —— 把一本书变成"可定位的结构"

目标：把用户的一本书放进书库 `~/.claude/readaware/books/<slug>/`，里面有
`text.txt`（清洗后的正文）和 `manifest.json`（卷/章在第几段、前置/后记边界）。
之后 `readaware:read` 靠这份 manifest 精确定位用户扔来的原文。

脚本在 `${CLAUDE_PLUGIN_ROOT}/scripts/`：`build_manifest.py` 负责解析结构。

## 步骤

### 1. 拿到正文 txt
- 用户给 `.txt` 最省事，直接用。
- 给的是 `.epub`：用 `pandoc input.epub -t plain -o text.txt`，没有 pandoc 就试 `ebook-convert`（Calibre）。两者都没有，就告诉用户先转成 txt 再来，别硬来。
- 目标格式：**一段一行、段间无空行**（epub 提取通常天然如此）。`build_manifest.py` 按"非空行=一段"切。

### 2. 定 slug、建目录、放正文
- 给书起个短 slug（英文小写，如 `karamazov`、`brothers-k`）。
- `mkdir -p ~/.claude/readaware/books/<slug>` ，把正文复制进去命名 `text.txt`。

### 3. 先自检结构，再写 manifest（关键，别跳）
先 `--toc` 看解析对不对，**把结果给用户核对**：
```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/build_manifest.py" \
    ~/.claude/readaware/books/<slug>/text.txt \
    --title "书名" --translator "译者" --toc
```
看两件事：**卷数/章数对不对**；脚本若提示"目录章数 ≠ 正文匹配数"说明有章标题没对上，定位会漂。

### 4. 版式不对就调参数，不要改脚本
`build_manifest.py` 的解析启发式默认适配中文版式（`第X卷`、中文数字章标题、`尾声`、`作者的话/译后记` 等）。换了版式/译本对不齐时，调命令行参数重试：
- `--vol-re`（卷标题正则，group1=卷号、group2=卷名）
- `--chap-re`（章标题正则）
- `--epilogue`（无编号收尾卷名）
- `--front`（前置分节标题列表）、`--back`（后记类标题列表）

差异沉在参数/数据里，`locate.py` 永远不动。调到 `--toc` 看着对了，再进下一步。

### 5. 写 manifest
```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/build_manifest.py" \
    ~/.claude/readaware/books/<slug>/text.txt \
    -o ~/.claude/readaware/books/<slug>/manifest.json \
    --title "书名" --translator "译者"   # 第 4 步调过的参数一并带上
```

### 6.（可选但推荐）写一张 book card，让 read 更"懂这本书"
在书目录下写 `card.md`：这本书的核心母题、主要人物、值得停下来看的结构。
read 会在分析时参考它，让解读贴着这本书而不是泛泛而谈。基于你对该书的了解写，
**注明不确定的地方**，别编。

### 7. 设为当前在读的书
把它写进 `~/.claude/readaware/state.json`：
```json
{"active_book": "<slug>"}
```
（文件不存在就创建。read 默认读 active_book；书库只有一本时可省。）

## 完成后
告诉用户：导入了哪本书、解析出多少卷多少章、放在哪、是否写了 card。可以开始 `readaware:read` 了。
