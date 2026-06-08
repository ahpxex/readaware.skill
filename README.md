# ReadAware

A Claude Code plugin that reads a long book *with* you. It doesn't hand you a book
report — it's your co-reader: you throw it a passage, it pinpoints the volume/chapter
that passage belongs to, then reads it closely **the way you, specifically, want to be read to**.

The premise: close reading is personal. The same paragraph of *The Brothers Karamazov*
should be unpacked one way for a philosophy student and another for someone reading it
for the first time at midnight. ReadAware separates **who you are**, **what the book is**,
and **how to read** into three independent skills that talk to each other through files
on disk — so each can be triggered and re-run on its own.

## The three skills

| Skill | What it does | When to use it |
|---|---|---|
| `readaware:onboarding` | Interviews *you* and builds/updates your reading-preference profile | First run, or when you want to change "how it should talk to me" |
| `readaware:ingest` | Imports a book into a locatable structure | Adding a new book |
| `readaware:read` | The co-reading loop: locate the passage → analyze it per your profile | Every time you paste a passage and want to read it closely |

The division of labor: **onboarding owns "who you are", ingest owns "this book", read owns
"how to read".** Style lives entirely in your profile; `read` only carries the method of
reading a book accurately and thoroughly — it never bakes in a voice.

## Where data lives (global, reused across projects)

```
~/.claude/readaware/
├── profile.md              # onboarding output: the reader's preference profile
├── state.json              # which book is active: {"active_book": "<slug>"}
└── books/
    └── <slug>/
        ├── text.txt        # ingest output: cleaned body text
        ├── manifest.json   # ingest output: volume/chapter structure, front/back-matter bounds
        └── card.md         # optional: this book's motifs/characters/structure, for read to reference
```

Body text and structure are **inputs** — they sit in the global library, so `read` works
from any directory. The notes and writing *you* produce are your own output and stay
wherever you work; this plugin doesn't touch them.

## Scripts

```
scripts/
├── common.py          # shared: paragraph loading + text normalization
├── build_manifest.py  # used by ingest: parse volume/chapter structure → manifest.json (layout heuristics live here)
└── locate.py          # used by read: read the manifest, locate a passage → volume/chapter + context
```

The key design rule: **all knowledge of "what this book looks like" lives in ingest
(the `build_manifest.py` parameters); `locate.py` stays universal, forever.** Switching
translation or layout means tuning ingest parameters — never editing the locator.

`build_manifest.py` defaults to a Chinese layout (`第X卷`, Chinese-numeral chapter titles,
`尾声`, `作者的话/译后记`). Override with `--vol-re / --chap-re / --epilogue / --front / --back`
for other layouts; `readaware:ingest` walks you through it.

## Install / local testing

```bash
claude --plugin-dir /path/to/readaware
# then: /readaware:onboarding → /readaware:ingest → /readaware:read
```

A typical first run:

1. `/readaware:onboarding` — answer a short interview; it writes `profile.md`.
2. `/readaware:ingest` — point it at a `.txt` (or `.epub`); it builds `text.txt` + `manifest.json`,
   and you eyeball the parsed table of contents with `--toc` before committing.
3. `/readaware:read` — paste any passage from the book; it locates the volume/chapter and
   reads it closely in your voice.

## Roadmap

**Shipped — v0.1.0**
- Three skills: `onboarding`, `ingest`, `read`
- `build_manifest.py` with Chinese-layout heuristics; generic, whitespace/punctuation-insensitive `locate.py`
- Global, cross-project library under `~/.claude/readaware/`

**Near-term**
- Built-in layout presets for Western editions (`Part`/`Book`/`Chapter`, Roman & Arabic
  numbering) so non-Chinese books ingest without hand-tuning regexes
- An `ingest` helper that scaffolds `card.md` (motifs / characters / structure) instead of
  writing it by hand
- `read`: list and switch the active book when the library holds several
- Fuzzy locate fallback (ratio-based) for paraphrased or OCR-noisy passages, plus
  cross-paragraph matches

**Later / ideas**
- Per-book reading log — where you are, what you've already discussed — so `read` can pick
  up the thread instead of starting cold
- Dependency-free EPUB extraction (no pandoc/Calibre needed)
- Profile presets / quick-start, so a fast first read can skip the full onboarding interview
- Optional spoiler-guard: don't reference events past the reader's current position

Roadmap items beyond v0.1.0 are aspirational, not commitments — order will follow what
turns out to actually hurt in real reading.

## License

MIT © fanynchina
