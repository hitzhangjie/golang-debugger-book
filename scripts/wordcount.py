#!/usr/bin/env python3
"""按 SUMMARY.md 的章节结构统计电子书内容量。

统计范围（严谨口径）：

- 只统计 SUMMARY.md 中列出的 Markdown 文件；SUMMARY.md 本身、以及磁盘上
  存在但未列入 SUMMARY 的文件都不计入。
- 按 SUMMARY 顶层条目的顺序聚合；顶层条目之间的嵌套条目归入其所属章节。
- 章节名直接采用 SUMMARY 中的标题。

单项口径：

- 汉字：Unicode Han 字符数，不含中文标点。
- 英文单词：连续的 [A-Za-z0-9_] 片段（Word 对中文文档的计数方式）。
- 字数：汉字数 + 英文单词数，即 Microsoft Word 的「字数」口径。
- 中文标点：全角标点与中文专用标点，单列统计，不计入字数。
- 正文：围栏代码块（``` / ~~~）之外的文本，已去掉 Markdown 链接地址、
  裸 URL 与 HTML 注释。
- 代码：围栏代码块内的文本，按块数、行数、字符数单独统计，不计入字数。
- 图 / 表：正文中的 Markdown 图片、<img> 标签，以及表格分隔行。
- 总字符：含 Markdown 标记、空格、代码的原始字符数，仅供横向参考。

用法：
    python3 scripts/wordcount.py
    python3 scripts/wordcount.py --root book
"""

import argparse
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# Python 标准库 re 不支持 \p{Han}，这里枚举常用汉字区段
HAN_RE = re.compile(
    "[㐀-䶿一-鿿豈-﫿"
    "\U00020000-\U0002ffff]"
)

# 中文标点：CJK 符号区、全角标点、弯引号/省略号/破折号/间隔号
CJK_PUNCT_RE = re.compile(
    "[　-〿"
    "！-／：-＠［-｀｛-･"
    "—‘’“”…·]"
)

EN_WORD_RE = re.compile(r"[A-Za-z0-9_]+")
FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
LINK_TARGET_RE = re.compile(r"\]\([^)]*\)")
BARE_URL_RE = re.compile(r"https?://\S+")
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)|<img\b[^>]*>", re.I)
TABLE_SEP_RE = re.compile(
    r"^[ \t]*\|?[ \t]*:?-{2,}:?[ \t]*(\|[ \t]*:?-{2,}:?[ \t]*)+\|?[ \t]*$"
)
SUMMARY_ENTRY_RE = re.compile(
    r"^(\s*)[*+-]\s+\[([^\]]*)\]\(\s*([^)\s]+)"
)

COLUMNS = [
    ("章节", "left"),
    ("汉字", "right"),
    ("英文词", "right"),
    ("字数", "right"),
    ("占比", "right"),
    ("代码块", "right"),
    ("代码行", "right"),
    ("图", "right"),
    ("表", "right"),
    ("总字符", "right"),
]

LANG_ALIASES = {
    "golang": "go",
    "sh": "bash",
    "shell": "bash",
    "console": "bash",
    "py": "python",
    "js": "javascript",
    "ts": "typescript",
    "yml": "yaml",
}

EXT_LANG = {
    "go": "go", "c": "c", "h": "c", "cc": "cpp", "cpp": "cpp",
    "py": "python", "sh": "bash", "bash": "bash", "js": "javascript",
    "ts": "typescript", "json": "json", "yaml": "yaml", "yml": "yaml",
}


@dataclass
class Stats:
    han: int = 0
    en: int = 0
    punct: int = 0
    code_blocks: int = 0
    code_lines: int = 0
    code_chars: int = 0
    images: int = 0
    tables: int = 0
    raw: int = 0
    files: int = 0
    # 语言 -> [块数, 行数]
    langs: Dict[str, List[int]] = field(default_factory=dict)

    @property
    def words(self) -> int:
        return self.han + self.en

    def merge(self, other: "Stats") -> None:
        self.han += other.han
        self.en += other.en
        self.punct += other.punct
        self.code_blocks += other.code_blocks
        self.code_lines += other.code_lines
        self.code_chars += other.code_chars
        self.images += other.images
        self.tables += other.tables
        self.raw += other.raw
        self.files += other.files
        for lang, (blocks, lines) in other.langs.items():
            cur = self.langs.setdefault(lang, [0, 0])
            cur[0] += blocks
            cur[1] += lines


@dataclass
class Section:
    """SUMMARY 的一个顶层条目。"""

    title: str
    files: List[str] = field(default_factory=list)


def normalize_lang(info: str) -> str:
    """把围栏 info 串归一化为语言名。

    兼容 ``523:596:pkg/proc/breakpoints.go`` 这类写成源码位置的 info 串，
    按扩展名推断语言，避免统计里出现伪语言。
    """
    info = info.strip()
    if not info:
        return "text"
    token = info.split()[0].lower()
    if token in LANG_ALIASES:
        return LANG_ALIASES[token]
    if re.fullmatch(r"[a-z][a-z0-9+#_-]*", token):
        return token
    match = re.search(r"\.([A-Za-z0-9_]+)", token)
    if match and match.group(1).lower() in EXT_LANG:
        return EXT_LANG[match.group(1).lower()]
    return "text"


def scan_file(path: Path) -> Stats:
    """统计单个文件；代码围栏按文件独立配对，不跨文件继承状态。"""
    st = Stats(files=1)
    raw = path.read_text(encoding="utf-8")
    st.raw = len(raw)

    in_code = False
    lang = None
    for line in raw.splitlines(keepends=True):
        fence = FENCE_RE.match(line)
        if fence:
            if in_code:
                in_code = False
                lang = None
            else:
                in_code = True
                lang = normalize_lang(fence.group(2))
                st.code_blocks += 1
                st.langs.setdefault(lang, [0, 0])[0] += 1
            continue

        if in_code:
            st.code_lines += 1
            st.code_chars += len(line)
            if lang:
                st.langs[lang][1] += 1
            continue

        # 正文：先去掉 HTML 注释，再统计素材，最后剔除链接地址等噪声
        prose = HTML_COMMENT_RE.sub("", line)
        st.images += len(IMAGE_RE.findall(prose))
        if TABLE_SEP_RE.match(prose):
            st.tables += 1
        prose = LINK_TARGET_RE.sub("]", prose)
        prose = BARE_URL_RE.sub("", prose)
        st.han += len(HAN_RE.findall(prose))
        st.en += len(EN_WORD_RE.findall(prose))
        st.punct += len(CJK_PUNCT_RE.findall(prose))

    if in_code:
        print(f"警告: 代码围栏未闭合: {path}", file=sys.stderr)
    return st


def parse_summary(root: Path) -> List[Section]:
    """按 SUMMARY.md 的顶层条目建立章节列表，嵌套条目归入所属章节。"""
    summary = root / "SUMMARY.md"
    if not summary.is_file():
        sys.exit(f"找不到 {summary}；无法确定电子书章节结构")

    sections: List[Section] = []
    current: Optional[Section] = None
    for lineno, line in enumerate(summary.read_text(encoding="utf-8").splitlines(), 1):
        match = SUMMARY_ENTRY_RE.match(line)
        if not match:
            continue
        indent, title, target = match.groups()
        target = target.split("#")[0].strip()
        if not target or re.match(r"[a-z]+://", target):
            continue
        target = str(Path(target))
        if not indent:
            current = Section(title=title, files=[target])
            sections.append(current)
        elif current is not None:
            current.files.append(target)
        else:
            print(f"警告: {summary}:{lineno} 的条目没有顶层章节: {target}",
                  file=sys.stderr)
    return sections


def collect(root: Path, sections: List[Section]) -> Tuple[List[Tuple[str, Stats]], Stats]:
    """按 SUMMARY 顺序逐章合并统计，只计入 SUMMARY 列出的文件。"""
    rows: List[Tuple[str, Stats]] = []
    total = Stats()
    seen = set()
    for section in sections:
        stats = Stats()
        for rel in section.files:
            if rel in seen:
                print(f"警告: 文件在 SUMMARY 中重复出现，已忽略: {rel}",
                      file=sys.stderr)
                continue
            seen.add(rel)
            path = root / rel
            if not path.is_file():
                print(f"警告: SUMMARY 中的文件不存在: {rel}", file=sys.stderr)
                continue
            stats.merge(scan_file(path))
        total.merge(stats)
        rows.append((section.title, stats))
    return rows, total


def display_width(text: str) -> int:
    """终端显示宽度：全角/宽字符按 2 列计。"""
    width = 0
    for ch in text:
        if unicodedata.combining(ch):
            continue
        width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return width


def pad(text: str, width: int, align: str = "left") -> str:
    gap = max(0, width - display_width(text))
    if align == "right":
        return " " * gap + text
    return text + " " * gap


def render_table(headers: List[str], aligns: List[str],
                 rows: List[List[str]]) -> None:
    widths = []
    for i, header in enumerate(headers):
        widths.append(max(display_width(header),
                          *(display_width(row[i]) for row in rows)))

    def render(cells: List[str]) -> str:
        return "  ".join(
            pad(cell, widths[i], aligns[i]) for i, cell in enumerate(cells)
        )

    print(render(headers))
    print("-" * (sum(widths) + 2 * (len(widths) - 1)))
    for row in rows:
        print(render(row))


def fmt(n: int) -> str:
    return f"{n:,}"


def unreferenced_files(root: Path, seen: set) -> List[str]:
    return sorted(
        str(path.relative_to(root))
        for path in root.rglob("*.md")
        if "_book" not in path.parts
        and "node_modules" not in path.parts
        and path.name != "SUMMARY.md"
        and str(path.relative_to(root)) not in seen
    )


def print_summary(rows: List[Tuple[str, Stats]], total: Stats,
                  unreferenced: List[str]) -> None:
    count = len(rows)
    average = total.words / count if count else 0
    biggest = max(rows, key=lambda item: item[1].words) if rows else None

    lang_items = sorted(total.langs.items(), key=lambda kv: kv[1][1],
                        reverse=True)
    shown = lang_items[:6]
    lang_text = ", ".join(f"{name} {fmt(lines)}行"
                          for name, (_, lines) in shown)
    if len(lang_items) > len(shown):
        lang_text += f", 等{len(lang_items)}种"

    words = total.words or 1
    rows_out = [
        ("  字数（Word 口径）", fmt(total.words)),
        ("    汉字", f"{fmt(total.han)}（{total.han / words * 100:.1f}%）"),
        ("    英文词", f"{fmt(total.en)}（{total.en / words * 100:.1f}%）"),
        ("    中文标点", f"{fmt(total.punct)}（不计入字数）"),
        ("  代码", f"{fmt(total.code_lines)} 行 / "
                 f"{fmt(total.code_chars)} 字符 / {fmt(total.code_blocks)} 块"),
        ("    语言分布", lang_text or "无"),
        ("  素材", f"图 {fmt(total.images)} 张 / 表 {fmt(total.tables)} 个"),
        ("  文件", f"{fmt(total.files)} 个（均在 SUMMARY 中）"),
        ("  章节", f"{count} 章（SUMMARY 顶层条目）"),
        ("  平均每章字数", fmt(round(average))),
    ]
    if biggest:
        rows_out.append(("  最大章节", f"{biggest[0]}（{fmt(biggest[1].words)}）"))
    if unreferenced:
        rows_out.append(("  未纳入 SUMMARY", f"{len(unreferenced)} 个（不计入统计）"))
    else:
        rows_out.append(("  未纳入 SUMMARY", "无"))
    rows_out.append(("  总字符（参考）", fmt(total.raw)))

    label_width = max(display_width(label) for label, _ in rows_out)
    print("统计口径")
    print("  范围      仅统计 SUMMARY.md 列出的文件，按顶层条目顺序聚合")
    print("  正文      围栏代码块之外的文本；代码、链接地址不计入字数")
    print("  字数      汉字数 + 英文单词数（Microsoft Word 中文文档口径）")
    print("  汉字      不含中文标点；英文词为连续的 [A-Za-z0-9_] 片段")
    print()
    print("汇总")
    for label, value in rows_out:
        print(f"{pad(label, label_width)}  {value}")
    for rel in unreferenced:
        print(f"{' ' * label_width}  - {rel}")


def main() -> None:
    parser = argparse.ArgumentParser(description="按 SUMMARY.md 统计电子书内容量")
    parser.add_argument("--root", default="book", help="电子书根目录")
    args = parser.parse_args()

    root = Path(args.root)
    if not root.is_dir():
        sys.exit(f"找不到目录: {root}")

    sections = parse_summary(root)
    if not sections:
        sys.exit("SUMMARY.md 中没有可用条目")

    chapter_rows, total = collect(root, sections)
    seen = {rel for section in sections for rel in section.files}

    out_rows = []
    for title, stats in chapter_rows:
        pct = stats.words / total.words * 100 if total.words else 0
        out_rows.append([
            title,
            fmt(stats.han),
            fmt(stats.en),
            fmt(stats.words),
            f"{pct:.1f}%",
            fmt(stats.code_blocks),
            fmt(stats.code_lines),
            fmt(stats.images),
            fmt(stats.tables),
            fmt(stats.raw),
        ])
    out_rows.append([
        "合计", fmt(total.han), fmt(total.en), fmt(total.words),
        "100.0%" if total.words else "0.0%", fmt(total.code_blocks),
        fmt(total.code_lines), fmt(total.images), fmt(total.tables),
        fmt(total.raw),
    ])

    render_table(
        [name for name, _ in COLUMNS],
        [align for _, align in COLUMNS],
        out_rows,
    )
    print()
    print_summary(chapter_rows, total, unreferenced_files(root, seen))


if __name__ == "__main__":
    main()
