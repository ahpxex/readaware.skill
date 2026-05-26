# ReadAware

陪你精读一本长篇的 Claude Code 插件。不是给你"读后感"，是当你的共读对话者：
你扔一段原文，它精确定位到卷/章，然后按**你自己的**阅读偏好把它读透。

## 三个 skill

| Skill | 干什么 | 何时用 |
|---|---|---|
| `readaware:onboarding` | 访谈你本人，建立/更新阅读偏好档案 | 第一次用、或想改"该怎么跟我说话" |
| `readaware:ingest` | 把一本书导入成可定位的结构 | 加一本新书 |
| `readaware:read` | 逐段共读：定位原文 → 按你的偏好分析 | 每次贴出原文、想精读某段 |

设计上的分工：**onboarding 管"你是谁"，ingest 管"这本书"，read 管"怎么读"**。三者通过磁盘上的文件通信，各自独立、可单独触发。

## 数据放哪（全局，跨项目复用）

```
~/.claude/readaware/
├── profile.md              # onboarding 产出：读者偏好档案
├── state.json              # 当前在读的书 {"active_book": "<slug>"}
└── books/
    └── <slug>/
        ├── text.txt        # ingest 产出：清洗后的正文
        ├── manifest.json   # ingest 产出：卷/章结构、前置/后记边界
        └── card.md         # 可选：这本书的母题/人物/结构，供 read 参考
```

正文与结构是**输入**，放全局书库，read 在任何目录都能用。你写的笔记/文章是你自己的产出，留在你工作的地方，本插件不碰。

## 脚本

```
scripts/
├── common.py          # 共享：段落加载 + 文本归一化
├── build_manifest.py  # ingest 用：解析卷/章结构 → manifest.json（版式启发式沉在这里）
└── locate.py          # read 用：读 manifest，定位原文片段 → 卷/章 + 上下文
```

关键设计：**"这本书长什么样"的知识全在 ingest（build_manifest 的参数）里，locate.py 永远通用。** 换译本/版式只调 ingest 参数，不改定位器。

## 本地测试

```bash
claude --plugin-dir /path/to/readaware
# 然后 /readaware:onboarding → /readaware:ingest → /readaware:read
```

`build_manifest.py` 的默认启发式适配中文版式（`第X卷`、中文数字章标题、`尾声`、`作者的话/译后记`）。换版式时用 `--vol-re / --chap-re / --epilogue / --front / --back` 覆盖，详见 `readaware:ingest`。
