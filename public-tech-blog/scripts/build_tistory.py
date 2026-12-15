#!/usr/bin/env python3
"""Turn a Markdown draft into one paste-ready Tistory Markdown file.

The output holds front matter, title and tag candidates, and a single ```html block:
inline styles plus one small night-mode <style>, draw.io diagrams exported to PNG
and embedded as base64.
Standard library only. Needs draw.io Desktop when the draft references .drawio files.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from collections.abc import Callable
from html import escape
from pathlib import Path

STYLE_FILE = Path(__file__).resolve().parents[1] / "assets" / "tistory-style.json"
IMAGE = re.compile(r'^!\[([^\]]*)\]\(([^)\s]+)(?:\s+"([^"]*)")?\)$')
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
BULLET = re.compile(r"^[-*]\s+(.*)$")
NUMBER = re.compile(r"^\d+\.\s+(.*)$")
TABLE_RULE = re.compile(r"^\|(?:\s*:?-+:?\s*\|)+$")
INLINE = re.compile(r"`([^`]+)`|\[([^\]]+)\]\((https?://[^)\s]+)\)|\*\*(.+?)\*\*")
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}


class BuildError(Exception):
    """A problem the author has to fix in the draft or the environment."""


# ---------------------------------------------------------------- front matter

def parse_front_matter(text: str) -> tuple[dict[str, object], str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise BuildError("머리말이 없습니다: 첫 줄이 '---'여야 합니다")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise BuildError("머리말을 닫는 '---'가 없습니다") from None
    meta: dict[str, object] = {}
    key = ""
    for raw in lines[1:end]:
        item = re.match(r"^\s+-\s+(.*)$", raw)
        items = meta.get(key)
        if item and isinstance(items, list):
            items.append(_unquote(item.group(1)))
        elif ":" in raw:
            key, value = (part.strip() for part in raw.split(":", 1))
            if not value:
                meta[key] = []
            elif value.startswith("[") and value.endswith("]"):
                meta[key] = [_unquote(v) for v in value[1:-1].split(",") if v.strip()]
            else:
                meta[key] = _unquote(value)
    for required in ("title", "tags", "summary", "title_options", "tag_options"):
        if not meta.get(required):
            raise BuildError(f"머리말에 '{required}'가 없습니다")
    return meta, "\n".join(lines[end + 1:])


def _unquote(value: str) -> str:
    value = value.strip()
    return value[1:-1] if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'" else value


# ---------------------------------------------------------------- images

def find_drawio() -> str:
    override = os.environ.get("DRAWIO_CLI")
    if override:
        if Path(override).is_file():
            return override
        raise BuildError(f"DRAWIO_CLI 경로에 파일이 없습니다: {override}")
    for name in ("drawio", "draw.io"):
        found = shutil.which(name)
        if found:
            return found
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/draw.io/draw.io.exe",
        Path(os.environ.get("PROGRAMFILES", "")) / "draw.io/draw.io.exe",
        Path("/Applications/draw.io.app/Contents/MacOS/draw.io"),
        Path("/opt/drawio/drawio"),
    ]
    for path in candidates:
        if path.is_file():
            return str(path)
    raise BuildError("draw.io 데스크톱을 찾지 못했습니다. 설치하거나 DRAWIO_CLI로 실행 파일 경로를 지정하세요")


def export_drawio(source: Path, scale: float = 2) -> Path:
    """Export to a sibling PNG. Reuses the PNG when it is newer than the source."""
    target = source.with_suffix(".png")
    if target.exists() and target.stat().st_mtime >= source.stat().st_mtime:
        return target
    target.unlink(missing_ok=True)
    # No --embed-diagram: it would publish the editable source inside the image.
    command = [find_drawio(), "--export", "--format", "png", "--scale", str(scale), "--border", "16",
               "--theme", "light", "--transparent", "--output", str(target), str(source)]
    try:
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=120, check=False)
    except subprocess.TimeoutExpired:
        raise BuildError(f"draw.io 내보내기가 120초 안에 끝나지 않았습니다: {source}") from None
    # The CLI can exit 0 without writing a file, so check the file itself.
    if not target.is_file() or target.stat().st_size == 0:
        raise BuildError(f"draw.io 내보내기 실패: {source}\n{result.stdout}{result.stderr}".rstrip())
    shrink_png(target)
    return target


def shrink_png(path: Path) -> None:
    """Cut flat-colour diagrams to a 256-colour palette. Skipped when Pillow is missing."""
    try:
        from PIL import Image
    except ImportError:
        return
    small = path.with_suffix(".tmp.png")
    with Image.open(path) as img:
        img.convert("RGBA").quantize(256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE).save(small, optimize=True)
    if small.stat().st_size < path.stat().st_size:
        small.replace(path)
    else:
        small.unlink()


def image_size_attr(path: Path) -> str:
    data = path.read_bytes()[:24]
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return ""
    width, height = struct.unpack(">II", data[16:24])
    return f' width="{width}" height="{height}"'


def render_image(alt: str, ref: str, caption: str, base: Path, css: dict[str, str]) -> str:
    if not alt.strip():
        raise BuildError(f"그림 설명(alt)이 비어 있습니다: {ref}")
    source = (base / ref).resolve()
    if not source.is_file():
        raise BuildError(f"그림 파일이 없습니다: {ref}")
    if source.suffix.lower() == ".drawio":
        source = export_drawio(source)
    mime = MIME.get(source.suffix.lower())
    if not mime:
        raise BuildError(f"지원하지 않는 그림 형식입니다: {ref}")
    data = base64.b64encode(source.read_bytes()).decode("ascii")
    # The inner <p> lets skins that colour only <p> in night mode reach the caption too.
    note = (f'<figcaption style="{css["figcaption"]}"><p style="{css["caption_p"]}">{inline(caption, css)}</p></figcaption>'
            if caption else "")
    return (
        f'<figure style="{css["figure"]}"><img src="data:{mime};base64,{data}" alt="{escape(alt)}"'
        f'{image_size_attr(source)} style="{css["img"]}">{note}</figure>'
    )


# ---------------------------------------------------------------- Markdown subset

def inline(text: str, css: dict[str, str]) -> str:
    out, pos = [], 0
    for m in INLINE.finditer(text):
        out.append(escape(text[pos:m.start()], quote=False))
        code, label, url, strong = m.groups()
        if code is not None:
            out.append(f'<code style="{css["code"]}">{escape(code, quote=False)}</code>')
        elif url is not None:
            out.append(f'<a href="{escape(url)}" style="{css["a"]}">{inline(label, css)}</a>')
        else:
            out.append(f'<strong style="{css["strong"]}">{inline(strong, css)}</strong>')
        pos = m.end()
    out.append(escape(text[pos:], quote=False))
    return "".join(out)


def split_row(line: str) -> list[str]:
    cells = re.split(r"(?<!\\)\|", line.strip().strip("|"))
    return [c.strip().replace("\\|", "|") for c in cells]


def is_block_start(line: str) -> bool:
    return bool(line.startswith(("```", "|", ">")) or HEADING.match(line) or IMAGE.match(line)
                or BULLET.match(line) or NUMBER.match(line))


def render_markdown(body: str, css: dict[str, str], image: Callable[[str, str, str], str]) -> str:
    lines = body.splitlines()
    out: list[str] = []
    i = 0
    lead_open = True  # the first paragraph group before any h2 becomes the lead box

    def paragraph(rows: list[str], style: str = "p") -> str:
        return f'<p style="{css[style]}">' + "<br>".join(inline(r, css) for r in rows) + "</p>"

    while i < len(lines):
        line = lines[i].rstrip()
        if not line:
            i += 1
            continue
        heading = HEADING.match(line)
        picture = IMAGE.match(line)
        if line.startswith("```"):
            end = next((j for j in range(i + 1, len(lines)) if lines[j].strip() == "```"), None)
            if end is None:
                raise BuildError(f"본문 {i + 1}번째 줄: 코드 블록이 닫히지 않았습니다")
            # Backticks become entities so the block can never close the outer ```html fence.
            code = escape("\n".join(lines[i + 1:end]), quote=False).replace("`", "&#96;")
            out.append(f'<pre style="{css["pre"]}"><code style="{css["pre_code"]}">{code}</code></pre>')
            i = end + 1
        elif heading:
            level, title = len(heading.group(1)), heading.group(2)
            if level > 3:
                raise BuildError(f"본문 {i + 1}번째 줄: 제목은 ###까지만 지원합니다")
            if level > 1:  # the post title has its own field in Tistory
                lead_open = False
                out.append(f'<h{level} style="{css[f"h{level}"]}">{inline(title, css)}</h{level}>')
            i += 1
        elif picture:
            out.append(image(picture.group(1), picture.group(2), picture.group(3) or ""))
            i += 1
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(lines[i].rstrip())
                i += 1
            if len(rows) < 2 or not TABLE_RULE.match(rows[1]):
                raise BuildError(f"표의 둘째 줄이 구분선이 아닙니다: {rows[0]}")
            head = "".join(f'<th style="{css["th"]}">{inline(c, css)}</th>' for c in split_row(rows[0]))
            width = len(split_row(rows[0]))
            trs = []
            for row in rows[2:]:
                cells = split_row(row)
                if len(cells) != width:
                    raise BuildError(f"표의 칸 수가 머리줄과 다릅니다: {row}")
                trs.append("<tr>" + "".join(f'<td style="{css["td"]}">{inline(c, css)}</td>' for c in cells) + "</tr>")
            out.append(
                f'<div style="{css["table_wrap"]}"><table style="{css["table"]}"><thead><tr>{head}</tr></thead>'
                f'<tbody>{"".join(trs)}</tbody></table></div>'
            )
        elif line.startswith(">"):
            rows = []
            while i < len(lines) and lines[i].startswith(">"):
                rows.append(lines[i].lstrip("> ").rstrip())
                i += 1
            out.append(f'<blockquote style="{css["quote"]}">{paragraph(rows)}</blockquote>')
        elif BULLET.match(line) or NUMBER.match(line):
            pattern, tag = (BULLET, "ul") if BULLET.match(line) else (NUMBER, "ol")
            items = []
            while i < len(lines) and pattern.match(lines[i]):
                items.append(pattern.match(lines[i]).group(1).rstrip())  # type: ignore[union-attr]
                i += 1
            if i < len(lines) and re.match(r"^\s+\S", lines[i]):
                raise BuildError(f"본문 {i + 1}번째 줄: 중첩 목록은 지원하지 않습니다")
            if all(item.startswith("[!]") for item in items):
                out.extend(f'<div style="{css["warn"]}">{paragraph([item], "warn_p")}</div>' for item in items)
            else:
                lis = "".join(f'<li style="{css["li"]}">{inline(item, css)}</li>' for item in items)
                out.append(f'<{tag} style="{css[tag]}">{lis}</{tag}>')
        else:
            rows = []
            while i < len(lines) and lines[i].strip() and not (rows and is_block_start(lines[i])):
                rows.append(lines[i].strip())
                i += 1
            # Tistory resets <p> margins with !important, so spacing lives on the outer div.
            out.append(f'<div style="{css["lead" if lead_open else "block"]}">{paragraph(rows)}</div>')
            lead_open = False
    # If Tistory ever drops <style> or class, the inline color:inherit still covers most skins.
    return (f'<style>{css["night_css"]}</style>\n<div class="ptb-post" style="{css["wrapper"]}">\n'
            + "\n".join(out) + "\n</div>")


# ---------------------------------------------------------------- output

def option_table(header: str, rows: object, columns: int, key: str) -> list[str]:
    out = [header, "|" + "---|" * columns]
    for row in rows if isinstance(rows, list) else []:
        cells = [c.strip() for c in str(row).split("|")]
        if len(cells) != columns:
            raise BuildError(f"{key} 항목은 '|'로 나눈 {columns}칸이어야 합니다: {row}")
        out.append("| " + " | ".join(cells) + " |")
    return out


def assemble(meta: dict[str, object], html: str) -> str:
    tags = meta["tags"] if isinstance(meta["tags"], list) else [meta["tags"]]
    title, summary = str(meta["title"]), str(meta["summary"])
    parts = ["---", f"title: {json.dumps(title, ensure_ascii=False)}"]
    if meta.get("date"):
        parts.append(f"date: {meta['date']}")
    parts += [f"tags: [{', '.join(map(str, tags))}]", f"summary: {json.dumps(summary, ensure_ascii=False)}", "---", ""]
    parts += ["## 제목", "", f"추천: **{title}**", ""]
    parts += option_table("| 안 | 제목 | 장점 | 단점 | 적합한 조건 |", meta["title_options"], 5, "title_options")
    parts += ["", "## 태그", "", "추천(쉼표째 복사):", "", "```text", ",".join(map(str, tags)), "```", ""]
    parts += option_table("| 안 | 태그 | 적합한 조건 |", meta["tag_options"], 3, "tag_options")
    parts += ["", "## 본문 HTML", "", "아래 블록 안쪽만 복사해 티스토리 글쓰기의 HTML 모드에 붙여 넣습니다.", "",
              "```html", html, "```", ""]
    return "\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Markdown 초안을 티스토리용 단일 HTML이 든 Markdown으로 변환")
    parser.add_argument("draft", type=Path, help="초안 Markdown")
    parser.add_argument("-o", "--output", type=Path, help="결과 Markdown (기본: <초안 이름>.tistory.md)")
    parser.add_argument("--preview", type=Path, help="브라우저 확인용 HTML도 저장할 경로")
    parser.add_argument("--preview-dark", type=Path, help="야간모드 확인용 HTML도 저장할 경로")
    args = parser.parse_args(argv)
    output = args.output or args.draft.with_name(args.draft.stem + ".tistory.md")
    if output.resolve() == args.draft.resolve():
        parser.error("출력 경로가 초안과 같습니다")

    try:
        meta, body = parse_front_matter(args.draft.read_text(encoding="utf-8"))
        css = json.loads(STYLE_FILE.read_text(encoding="utf-8"))
        images = 0

        def image(alt: str, ref: str, caption: str) -> str:
            nonlocal images
            images += 1
            return render_image(alt, ref, caption, args.draft.parent, css)

        html = render_markdown(body, css, image)
        output.write_text(assemble(meta, html), encoding="utf-8")
    except (BuildError, OSError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 1
    # Skins often pin a dark text colour on elements and only swap the page colours at night.
    pinned = ",".join(f".contents_style {t}" for t in ("p", "li", "th", "td", "h2", "h3", "figcaption"))
    for path, skin, mode in ((args.preview, "background:#ffffff;color:#222222", "light"),
                             (args.preview_dark, "background:#1e1e1e;color:#dddddd", "dark")):
        if not path:
            continue
        page = (f'<!DOCTYPE html><html lang="ko" data-theme="{mode}"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1"><title>preview</title>'
                # Same reset the live Tistory page applies to post bodies.
                "<style>.tt_article_useless_p_margin p{padding-top:0!important;padding-bottom:0!important;"
                "margin-top:0!important;margin-bottom:0!important}"
                f"{pinned}{{color:#333333}}</style></head>"
                f'<body style="{skin}"><div class="tt_article_useless_p_margin contents_style">{html}</div></body></html>')
        path.write_text(page, encoding="utf-8")
    print(f"{output}: 그림 {images}개, HTML {len(html.encode('utf-8')) / 1024:.0f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
