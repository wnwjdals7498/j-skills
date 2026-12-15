#!/usr/bin/env python3
"""Check a public blog post before publishing.

Errors (exit 1): CJK ideographs (hanja), emoji, IPv4 addresses, deny-list terms,
unbalanced code fences, missing front matter keys.
Warnings (exit 0): prose length outside the target range.

--tistory checks a build_tistory.py result instead: one ```html block, inline styles
from the allow-list only, night-mode safe colours, every image embedded as base64 with
alt text.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

HANJA = re.compile(r"[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF]")
EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]"
)
IPV4 = re.compile(r"(?<![\w.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\w.])")
FENCE = re.compile(r"^\s*(```|~~~)")
REQUIRED_KEYS = ("title", "tags", "summary")
PROSE_MIN, PROSE_MAX = 40, 150
DATA_URI = re.compile(r"data:image/[a-z+.-]+;base64,[A-Za-z0-9+/=]+")

# Grounds for both lists: references/tistory-html.md
ALLOWED_TAGS = {"a", "blockquote", "br", "code", "div", "em", "figcaption", "figure", "h2", "h3", "hr", "img", "li", "ol", "p", "pre", "span", "strong", "table", "tbody", "td", "th", "thead", "tr", "ul"}
ALLOWED_PROPS = {"background-color", "border", "border-bottom", "border-collapse", "border-left", "border-radius", "box-sizing", "color", "display", "font-family", "font-size", "font-weight", "height", "line-height", "list-style-type", "margin", "max-width", "overflow-wrap", "overflow-x", "padding", "text-align", "text-decoration", "vertical-align", "white-space", "width", "word-break"}
ALLOWED_ATTRS = {"style", "href", "src", "alt", "width", "height"}
TEXT_TAGS = {"a", "blockquote", "figcaption", "h2", "h3", "li", "p", "strong", "td", "th"}
STYLE_FILE = Path(__file__).resolve().parents[1] / "assets" / "tistory-style.json"
WRAPPER_CLASS = "ptb-post"
VOID_TAGS = {"br", "hr", "img"}
MAGIC = {"image/png": b"\x89PNG", "image/jpeg": b"\xff\xd8\xff", "image/gif": b"GIF8", "image/webp": b"RIFF"}


class TistoryHtml(HTMLParser):
    """Collects problems in the paste-ready fragment."""

    def __init__(self) -> None:
        super().__init__()
        self.problems: list[str] = []
        self.images = 0
        self.has_night_css = False
        self.has_wrapper = False
        self._night_css: str = json.loads(STYLE_FILE.read_text(encoding="utf-8"))["night_css"]
        self._open: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "style" and not attrs:  # its text is compared in handle_data
            self._open.append(tag)
            return
        if tag not in ALLOWED_TAGS:
            self.problems.append(f"HTML: 허용 밖 태그 <{tag}>")
        if tag not in VOID_TAGS:
            self._open.append(tag)
        values = {k: v or "" for k, v in attrs}
        if tag == "div" and values.get("class") == WRAPPER_CLASS:
            self.has_wrapper = True
            del values["class"]
        for name in values:
            if name not in ALLOWED_ATTRS:
                self.problems.append(f"HTML: <{tag}>에 허용 밖 속성 '{name}'")
        rules: dict[str, str] = {}
        for rule in filter(str.strip, values.get("style", "").split(";")):
            prop, _, value = rule.partition(":")
            rules[prop.strip().lower()] = value.strip().lower()
            if prop.strip().lower() not in ALLOWED_PROPS:
                self.problems.append(f"HTML: <{tag}>에 허용 밖 CSS '{prop.strip()}'")
            if "url(" in value.lower() or "var(" in value.lower():
                self.problems.append(f"HTML: <{tag}> CSS 값에 url() 또는 var()")
        # A fixed colour on one side only breaks in the skin's other (day/night) mode.
        fixed_text = rules.get("color", "inherit") != "inherit"
        background = rules.get("background-color", "transparent")
        fixed_background = background != "transparent" and not background.startswith("rgba(")
        if fixed_text != fixed_background:
            self.problems.append(f"HTML: <{tag}>의 글자색과 배경색 중 한쪽만 고정됨(야간모드에서 안 보일 수 있음)")
        if tag in TEXT_TAGS and "color" not in rules:
            self.problems.append(f"HTML: <{tag}>에 color:inherit 없음(스킨이 박은 짙은 글자색이 밤에도 남음)")
        if tag == "a" and not values.get("href", "").startswith(("https://", "http://")):
            self.problems.append("HTML: <a>의 href가 http(s) 주소가 아님")
        if tag == "img":
            self._check_image(values)

    def _check_image(self, values: dict[str, str]) -> None:
        self.images += 1
        if not values.get("alt", "").strip():
            self.problems.append(f"HTML: 그림 {self.images}번에 alt 없음")
        head, _, data = values.get("src", "").partition(";base64,")
        mime = head.replace("data:", "", 1)
        if not head.startswith("data:") or mime not in MAGIC:
            self.problems.append(f"HTML: 그림 {self.images}번이 base64 PNG·JPEG·GIF·WEBP가 아님")
            return
        try:
            raw = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            raw = b""
        if not raw.startswith(MAGIC[mime]):
            self.problems.append(f"HTML: 그림 {self.images}번의 base64가 깨짐")

    def handle_data(self, data: str) -> None:
        if self._open and self._open[-1] == "style":
            if data == self._night_css:
                self.has_night_css = True
            else:
                self.problems.append("HTML: <style> 내용이 tistory-style.json의 night_css와 다름")

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID_TAGS:
            return
        if not self._open or self._open.pop() != tag:
            self.problems.append(f"HTML: 짝이 맞지 않는 </{tag}>")

    def close(self) -> None:
        super().close()
        if self._open:
            self.problems.append(f"HTML: 닫히지 않은 태그 {self._open}")


def check_tistory(text: str) -> tuple[list[str], int]:
    """Return (problems, image count) for a build_tistory.py result."""
    blocks = re.findall(r"^```html\n(.*?)^```$", text, re.MULTILINE | re.DOTALL)
    if len(blocks) != 1:
        return [f"```html 블록이 1개여야 하는데 {len(blocks)}개입니다"], 0
    parser = TistoryHtml()
    parser.feed(blocks[0])
    parser.close()
    problems = list(dict.fromkeys(parser.problems))
    if not (parser.has_night_css and parser.has_wrapper):
        problems.append("HTML: 야간모드용 <style> 또는 ptb-post 감싸기 없음")
    for section in ("## 제목", "## 태그"):
        if section not in text.splitlines():
            problems.append(f"'{section}' 절 없음")
    return problems, parser.images


def split_front_matter(lines: list[str]) -> tuple[list[str], int]:
    """Return (front matter lines, index where body starts)."""
    if not lines or lines[0].strip() != "---":
        return [], 0
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return lines[1:i], i + 1
    return [], 0


def load_deny(terms: list[str], deny_file: str | None) -> list[str]:
    out = [t.strip() for t in terms if t.strip()]
    if deny_file:
        for raw in Path(deny_file).expanduser().read_text(encoding="utf-8").splitlines():
            term = raw.strip()
            if term and not term.startswith("#"):
                out.append(term)
    return out


def check(text: str, deny: list[str]) -> tuple[list[str], list[str], int]:
    errors: list[str] = []
    warnings: list[str] = []
    # base64 is noise here: a short deny term could match it by chance.
    lines = DATA_URI.sub("data:", text).splitlines()

    front, body_start = split_front_matter(lines)
    if not front:
        errors.append("front matter 없음: 첫 줄이 '---'인 머리말이 필요합니다")
    else:
        keys = {ln.split(":", 1)[0].strip() for ln in front if ":" in ln}
        for key in REQUIRED_KEYS:
            if key not in keys:
                errors.append(f"front matter에 '{key}' 없음")

    fences = 0
    in_code = False
    prose = 0
    for no, line in enumerate(lines, start=1):
        if hanja := HANJA.search(line):
            errors.append(f"{no}: 한자 '{hanja.group()}'")
        if emoji := EMOJI.search(line):
            errors.append(f"{no}: 이모지 U+{ord(emoji.group()):04X}")
        for m in IPV4.finditer(line):
            if all(0 <= int(part) <= 255 for part in m.groups()):
                errors.append(f"{no}: IPv4 '{m.group()}'")
        lowered = line.lower()
        for term in deny:
            if term.lower() in lowered:
                errors.append(f"{no}: 금지어 '{term}'")
        if FENCE.match(line):
            fences += 1
            in_code = not in_code
            continue
        if no > body_start and not in_code and line.strip():
            prose += 1

    if fences % 2:
        errors.append(f"코드 블록 짝이 맞지 않음: 펜스 {fences}개")
    if prose > PROSE_MAX:
        warnings.append(f"본문 {prose}줄: {PROSE_MAX}줄 초과. 이론부터 덜어 내세요")
    elif prose < PROSE_MIN:
        warnings.append(f"본문 {prose}줄: {PROSE_MIN}줄 미만. 단계가 빠졌는지 확인하세요")
    return errors, warnings, prose


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="공개 블로그 글 사전 점검")
    parser.add_argument("post", help="검사할 Markdown 파일")
    parser.add_argument("--deny", action="append", default=[], help="금지어(여러 번 지정 가능)")
    parser.add_argument("--deny-file", help="금지어 목록 파일(한 줄에 하나, #은 주석)")
    parser.add_argument("--tistory", action="store_true", help="build_tistory.py 결과 파일을 검사")
    args = parser.parse_args(argv)

    text = Path(args.post).read_text(encoding="utf-8")
    errors, warnings, prose = check(text, load_deny(args.deny, args.deny_file))
    if args.tistory:
        html_errors, images = check_tistory(text)
        errors += html_errors
        warnings = []  # prose length is judged on the draft

    for e in errors:
        print(f"ERROR {e}")
    for w in warnings:
        print(f"WARN  {w}")
    size = f"그림 {images}개" if args.tistory else f"본문(코드·머리말 제외) {prose}줄"
    print(f"{size}, 오류 {len(errors)}건, 경고 {len(warnings)}건")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
