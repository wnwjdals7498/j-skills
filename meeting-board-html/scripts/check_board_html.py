#!/usr/bin/env python3
"""사내 메신저 게시판 입력용 HTML 정적 검사기 (Python 3.9 표준 라이브러리 전용).

검사 기준 원천: /data/workspace/messenger (조사일 2026-12-10)
- docs/ui/decisions/318.md
- docs/ui/decisions/365.md
- apps/web/src/report/html.ts::safeHtml
- packages/types/src/editor.ts::scrubTree, portableStyle

위반이 1건 이상 있으면 종료 코드 1, 없으면 0을 반환한다.
"""

from __future__ import annotations

import argparse
import base64
import re
import sys
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# 서버 허용 인라인 CSS 속성 (47개)
ALLOWED_PROPS = frozenset({
    "color", "background-color",
    "font-family", "font-size", "font-style", "font-weight",
    "text-align", "text-decoration", "vertical-align", "line-height",
    "width", "height", "min-width", "max-width",
    "margin", "margin-top", "margin-right", "margin-bottom", "margin-left",
    "padding", "padding-top", "padding-right", "padding-bottom", "padding-left",
    "border", "border-collapse", "border-color", "border-style", "border-width", "border-radius",
    "display", "flex", "flex-direction", "flex-wrap", "flex-grow", "flex-shrink", "flex-basis",
    "justify-content", "align-items", "align-self",
    "grid-template-columns", "grid-template-rows", "grid-column", "grid-row",
    "gap", "row-gap", "column-gap", "white-space",
})

# 서버 허용 CSS 함수 (7개)
ALLOWED_FUNCS = frozenset({
    "rgb", "rgba", "hsl", "hsla", "calc", "repeat", "minmax",
})

# 서버 허용 display 값 (14개)
ALLOWED_DISPLAY = frozenset({
    "block", "inline", "inline-block",
    "flex", "inline-flex", "grid", "inline-grid",
    "table", "table-row", "table-cell",
    "table-header-group", "table-row-group", "table-footer-group",
    "list-item",
})

FORBIDDEN_TAGS = frozenset({
    "style", "script", "link", "iframe", "object", "embed", "form", "input", "button",
})

SKIP_TEXT_TAGS = frozenset({"head", "style", "script", "title", "noscript"})
BLOCK_TAGS = frozenset({
    "div", "p", "h1", "h2", "h3", "h4", "h5", "h6",
    "ul", "ol", "li", "table", "thead", "tbody", "tfoot", "tr", "th", "td",
    "br", "hr", "section", "header", "footer", "figure", "figcaption", "blockquote", "pre",
})

BORDER_SIDE_RE = re.compile(r"^border-(top|right|bottom|left)(?:-(?:width|style|color))?$")
CSS_FUNC_RE = re.compile(r"([a-zA-Z_-][a-zA-Z0-9_-]*)\s*\(")
CSS_URL_RE = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.IGNORECASE)
HTTP_URL_RE = re.compile(r"^\s*https?://", re.IGNORECASE)
NEG_MARGIN_RE = re.compile(r"(?:^|\s)-\d")
DATA_URI_RE = re.compile(r"^data:([^;,]+)?(;base64)?,(.*)$", re.IGNORECASE | re.DOTALL)
INNERMOST_BLOCK_RE = re.compile(r"\{([^{}]*)\}")

BODY_HTML_MAX_CHARS = 2_000_000


@dataclass
class DataImageInfo:
    index: int
    mime: str
    uri_chars: int
    decoded_bytes: int
    line: int


@dataclass
class CheckResult:
    violations: List[Tuple[str, str]] = field(default_factory=list)
    data_images: List[DataImageInfo] = field(default_factory=list)
    body_text_chars: int = 0
    raw_chars: int = 0
    style_attr_count: int = 0
    inline_decl_count: int = 0

    def add(self, category: str, detail: str) -> None:
        self.violations.append((category, detail))


def split_css_declarations(css_text: str) -> List[str]:
    """따옴표와 괄호 안의 세미콜론을 보존하며 CSS 선언 목록을 분리한다."""
    decls: List[str] = []
    buf: List[str] = []
    quote: Optional[str] = None
    depth = 0
    for ch in css_text:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            if depth > 0:
                depth -= 1
            buf.append(ch)
        elif ch == ";" and depth == 0:
            part = "".join(buf).strip()
            if part:
                decls.append(part)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        decls.append(tail)
    return decls


def check_css_declaration(
    raw_decl: str,
    location: str,
    result: CheckResult,
) -> None:
    """단일 CSS 선언(속성: 값)을 게시판 허용 규칙으로 검사한다."""
    if ":" not in raw_decl:
        result.add("잘못된 CSS 선언", f"{location}: '{raw_decl}'")
        return
    prop_raw, val_raw = raw_decl.split(":", 1)
    prop = prop_raw.strip().lower()
    val = val_raw.strip()
    if not prop:
        return

    # 1) 속성 검사
    if prop == "background":
        result.add("background 단축 속성", f"{location}: '{prop}: {val[:60]}' (background-color 사용)")
    elif BORDER_SIDE_RE.match(prop):
        result.add("border-<변> 단축 속성", f"{location}: '{prop}: {val[:60]}' (border-width/style/color 4변 표기 사용)")
    elif prop == "position":
        result.add("position 속성", f"{location}: '{prop}: {val[:60]}'")
    elif prop.startswith("--"):
        result.add("CSS 변수 정의", f"{location}: '{prop}: {val[:60]}'")
    elif prop not in ALLOWED_PROPS:
        result.add("허용 밖 CSS 속성", f"{location}: '{prop}'")

    # 2) !important 및 역슬래시 검사
    if re.search(r"!important\b", val, re.IGNORECASE):
        result.add("!important 사용", f"{location}: '{prop}: {val[:60]}'")
    if "\\" in val:
        result.add("CSS 이스케이프(\\) 사용", f"{location}: '{prop}: {val[:60]}'")

    # 3) CSS 함수 검사 (var(), linear-gradient(), url() 등)
    for fm in CSS_FUNC_RE.finditer(val):
        fn = fm.group(1).lower()
        if fn not in ALLOWED_FUNCS:
            result.add("허용 밖 CSS 함수", f"{location}: '{fn}()' in '{prop}'")

    # 4) CSS url() 안의 외부 URL 검사
    for um in CSS_URL_RE.finditer(val):
        target = um.group(2).strip()
        if HTTP_URL_RE.match(target):
            result.add("외부 URL (CSS url())", f"{location}: '{target[:80]}'")

    # 5) display 허용 값 검사
    if prop == "display":
        clean_val = re.sub(r"\s*!important\b", "", val, flags=re.IGNORECASE).strip().lower()
        if clean_val not in ALLOWED_DISPLAY:
            result.add("허용 밖 display 값", f"{location}: 'display: {val}'")

    # 6) 음수 margin 차단 검사
    if prop.startswith("margin") and NEG_MARGIN_RE.search(val):
        result.add("음수 여백(margin)", f"{location}: '{prop}: {val}'")


def check_style_block(css_text: str, line: int, result: CheckResult) -> None:
    """<style> 블록 내부 CSS에서 금지 함수·속성·!important·외부 URL을 검사한다."""
    cleaned = re.sub(r"/\*[\s\S]*?\*/", "", css_text)
    loc = f"줄 {line} <style> 내부"
    # @import 등 블록 바깥 url() 외부 요청도 검사
    outside_blocks = INNERMOST_BLOCK_RE.sub("", cleaned)
    for um in CSS_URL_RE.finditer(outside_blocks):
        target = um.group(2).strip()
        result.add("허용 밖 CSS 함수", f"{loc}: 'url()' in '@규칙'")
        if HTTP_URL_RE.match(target):
            result.add("외부 URL (CSS url())", f"{loc}: '{target[:80]}'")

    for m in INNERMOST_BLOCK_RE.finditer(cleaned):
        body = m.group(1).strip()
        if not body:
            continue
        for decl in split_css_declarations(body):
            check_css_declaration(decl, loc, result)


def decode_data_uri_size(uri: str) -> Tuple[str, int]:
    """data: URI의 MIME 형식과 디코딩 바이트 크기를 계산한다."""
    m = DATA_URI_RE.match(uri)
    if not m:
        return ("unknown", len(uri.encode("utf-8")))
    mime = (m.group(1) or "text/plain").lower()
    is_b64 = bool(m.group(2))
    payload = m.group(3)
    if is_b64:
        compact = re.sub(r"\s+", "", payload)
        try:
            decoded = base64.b64decode(compact, validate=False)
            return (mime, len(decoded))
        except Exception:
            return (mime, len(compact) * 3 // 4)
    return (mime, len(payload.encode("utf-8")))


class BoardHtmlInspector(HTMLParser):
    def __init__(self, result: CheckResult) -> None:
        super().__init__(convert_charrefs=True)
        self.result = result
        self.skip_stack: List[str] = []
        self.in_style = False
        self.style_line = 0
        self.style_buf: List[str] = []
        self.text_parts: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        line, _ = self.getpos()

        if t in SKIP_TEXT_TAGS:
            self.skip_stack.append(t)
        elif t in BLOCK_TAGS and not self.skip_stack:
            self.text_parts.append(" ")

        if t in FORBIDDEN_TAGS:
            self.result.add(f"금지 태그 <{t}>", f"줄 {line}: <{t}>")
            if t == "style":
                self.in_style = True
                self.style_line = line
                self.style_buf = []

        for raw_name, raw_val in attrs:
            name = raw_name.lower()
            val = raw_val or ""

            if name == "class":
                self.result.add("class 속성", f"줄 {line} <{t}>: class=\"{val[:60]}\"")
            elif name == "id":
                self.result.add("id 속성", f"줄 {line} <{t}>: id=\"{val[:60]}\"")
            elif name.startswith("on"):
                self.result.add("이벤트 속성(on*)", f"줄 {line} <{t}>: {name}")

            if name in ("src", "href"):
                if HTTP_URL_RE.match(val):
                    self.result.add(f"외부 URL ({name})", f"줄 {line} <{t}>: {name}=\"{val[:80]}\"")
                elif name == "src" and val.lstrip().lower().startswith("data:"):
                    uri = val.strip()
                    mime, byte_len = decode_data_uri_size(uri)
                    self.result.data_images.append(
                        DataImageInfo(
                            index=len(self.result.data_images) + 1,
                            mime=mime,
                            uri_chars=len(uri),
                            decoded_bytes=byte_len,
                            line=line,
                        )
                    )

            if name == "style":
                self.result.style_attr_count += 1
                decls = split_css_declarations(val)
                self.result.inline_decl_count += len(decls)
                loc = f"줄 {line} <{t}> style"
                for decl in decls:
                    check_css_declaration(decl, loc, self.result)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "style" and self.in_style:
            check_style_block("".join(self.style_buf), self.style_line, self.result)
            self.in_style = False
            self.style_buf = []
        if self.skip_stack and self.skip_stack[-1] == t:
            self.skip_stack.pop()
        elif t in BLOCK_TAGS and not self.skip_stack:
            self.text_parts.append(" ")

    def handle_data(self, data: str) -> None:
        if self.in_style:
            self.style_buf.append(data)
            return
        if not self.skip_stack:
            self.text_parts.append(data)


def inspect_html(html_text: str) -> CheckResult:
    result = CheckResult(raw_chars=len(html_text))
    if result.raw_chars > BODY_HTML_MAX_CHARS:
        result.add(
            "본문 길이 상한 초과",
            f"전체 {result.raw_chars:,}자 > 상한 {BODY_HTML_MAX_CHARS:,}자",
        )
    inspector = BoardHtmlInspector(result)
    inspector.feed(html_text)
    inspector.close()
    if inspector.in_style and inspector.style_buf:
        check_style_block("".join(inspector.style_buf), inspector.style_line, result)
    norm_text = re.sub(r"\s+", " ", "".join(inspector.text_parts)).strip()
    result.body_text_chars = len(norm_text)
    return result


def format_report(path: Path, result: CheckResult, max_per_category: int = 5) -> str:
    lines: List[str] = []
    lines.append(f"대상 파일: {path}")
    lines.append(
        f"본문 글자 수(태그 제외): {result.body_text_chars:,}자 "
        f"| 전체 HTML: {result.raw_chars:,}자 (상한 {BODY_HTML_MAX_CHARS:,}자)"
    )
    lines.append(
        f"인라인 style 속성: {result.style_attr_count}개 "
        f"| 인라인 CSS 선언: {result.inline_decl_count}개"
    )

    if result.data_images:
        total_uri = sum(img.uri_chars for img in result.data_images)
        total_bytes = sum(img.decoded_bytes for img in result.data_images)
        lines.append(
            f"data: 그림: {len(result.data_images)}개 "
            f"(URI 합계 {total_uri:,}자, 디코딩 약 {total_bytes / 1024:.1f}KB)"
        )
        for img in result.data_images:
            lines.append(
                f"  - #{img.index} (줄 {img.line}): {img.mime}, "
                f"URI {img.uri_chars:,}자, 약 {img.decoded_bytes / 1024:.1f}KB"
            )
    else:
        lines.append("data: 그림: 0개")

    if not result.violations:
        lines.append("판정: 통과 (위반 0건)")
        return "\n".join(lines)

    grouped: Dict[str, List[str]] = {}
    for cat, detail in result.violations:
        grouped.setdefault(cat, []).append(detail)

    lines.append(f"판정: 실패 (위반 {len(result.violations)}건, 유형 {len(grouped)}종)")
    for cat, items in grouped.items():
        lines.append(f"[!] {cat} ({len(items)}건)")
        for item in items[:max_per_category]:
            lines.append(f"  - {item}")
        if len(items) > max_per_category:
            lines.append(f"  - ... 외 {len(items) - max_per_category}건")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="메신저 게시판 입력용 HTML 정적 검사기 (위반 있으면 종료 코드 1)"
    )
    parser.add_argument("html_file", help="검사할 HTML 파일 경로")
    parser.add_argument(
        "--max-samples",
        type=int,
        default=5,
        help="유형별 최대 출력 예시 수 (기본 5)",
    )
    args = parser.parse_args(argv)

    path = Path(args.html_file)
    if not path.is_file():
        print(f"[!] 파일을 찾을 수 없음: {path}", file=sys.stderr)
        return 2

    html_text = path.read_text(encoding="utf-8")
    result = inspect_html(html_text)
    print(format_report(path, result, max_per_category=max(1, args.max_samples)))
    return 1 if result.violations else 0


if __name__ == "__main__":
    sys.exit(main())
