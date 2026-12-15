import base64
import json
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_tistory
import check_post
from drawio_kit import Diagram

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
HEADER = """---
title: "제목: 부제"
tags: [a, b]
summary: "요약"
title_options:
  - "A | 제목 | 장점 | 단점 | 조건"
tag_options:
  - "A | a, b | 조건"
---

"""
BODY = """# 제목

도입 문장입니다.

## 절

본문 **굵게** `a<b` [링크](https://example.com/?a=1&b=2)

![그림 설명](pic.png "캡션")

- 하나
- 둘

- [!] 조심하세요.

| a | b |
|---|---|
| 1 | 2 |

```js
const s = `x`; // <tag>
```
"""


class BuildTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        (self.dir / "pic.png").write_bytes(PNG)

    def build(self, text):
        draft = self.dir / "post.md"
        draft.write_text(text, encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "build_tistory.py"), str(draft)],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        out = self.dir / "post.tistory.md"
        return result, out.read_text(encoding="utf-8") if out.exists() else ""

    def test_result_passes_checker(self):
        result, text = self.build(HEADER + BODY)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(check_post.check_tistory(text), ([], 1))
        self.assertEqual(check_post.check(text, [])[0], [])
        self.assertIn('title: "제목: 부제"', text)
        self.assertIn(base64.b64encode(PNG).decode(), text)
        self.assertIn("a&lt;b", text)
        self.assertIn("?a=1&amp;b=2", text)

    def test_code_backticks_cannot_close_fence(self):
        _, text = self.build(HEADER + BODY)
        html = text.split("```html\n", 1)[1].rsplit("\n```", 1)[0]
        self.assertNotIn("`", html)
        self.assertIn("&#96;x&#96;", html)

    def test_author_mistakes_are_reported(self):
        cases = {
            "파일이 없습니다": "![설명](none.png)\n",
            "alt": "![](pic.png)\n",
            "중첩 목록": "- a\n  - b\n",
            "칸 수": "| a | b |\n|---|---|\n| 1 |\n",
            "닫히지 않았습니다": "```js\nx\n",
        }
        for message, body in cases.items():
            with self.subTest(message):
                result, text = self.build(HEADER + body)
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)
                self.assertEqual(text, "")

    def test_missing_title_options_fails(self):
        result, _ = self.build(HEADER.replace("title_options", "other") + BODY)
        self.assertEqual(result.returncode, 1)
        self.assertIn("title_options", result.stderr)


class CheckTistoryTest(unittest.TestCase):
    def problems(self, html):
        text = f"## 제목\n## 태그\n```html\n{html}\n```\n"
        found = check_post.check_tistory(text)[0]
        return "\n".join(p for p in found if "ptb-post" not in p)

    def test_rejects_unsafe_html(self):
        cases = {
            "night_css와 다름": "<style>p{}</style>",
            "color:inherit 없음": "<p>a</p>",
            "'class'": '<p class="x">a</p>',
            "'position'": '<p style="position:absolute">a</p>',
            "url()": '<p style="color:url(x)">a</p>',
            "base64 PNG": '<img src="https://example.com/a.png" alt="a">',
            "한쪽만 고정": '<p style="color:#111111">a</p>',
            "배경색 중 한쪽": '<p style="background-color:#ffffff">a</p>',
            "alt 없음": f'<img src="data:image/png;base64,{base64.b64encode(PNG).decode()}">',
            "깨짐": '<img src="data:image/png;base64,AAAA" alt="a">',
            "짝이 맞지": "<div><span>a</div>",
            "href": '<a href="javascript:x">a</a>',
        }
        for message, html in cases.items():
            with self.subTest(message):
                self.assertIn(message, self.problems(html))

    def test_night_mode_safe_colors_pass(self):
        for style in ("color:inherit", "background-color:rgba(127,127,127,0.2)", "color:#eee;background-color:#111"):
            with self.subTest(style):
                self.assertEqual(self.problems(f'<span style="{style}">a</span>'), "")

    def test_missing_night_support_is_reported(self):
        text = "## 제목\n## 태그\n```html\n<div>a</div>\n```\n"
        self.assertIn("ptb-post", "\n".join(check_post.check_tistory(text)[0]))

    def test_deny_term_ignores_base64_but_not_text(self):
        body = '---\ntitle: a\ntags: b\nsummary: c\n---\n<img src="data:image/png;base64,AcmeAAAA">\n'
        self.assertEqual(check_post.check(body, ["acme"])[0], [])
        self.assertTrue(check_post.check(body + "acme\n", ["acme"])[0])


class StyleAndDiagramTest(unittest.TestCase):
    def test_every_text_style_follows_outer_color(self):
        css = json.loads(build_tistory.STYLE_FILE.read_text(encoding="utf-8"))
        for key in set(css) - {"_comment", "night_css", "wrapper", "img", "pre", "pre_code"}:
            with self.subTest(key):
                self.assertIn("color:inherit", css[key])
        self.assertNotIn(";color:", css["wrapper"])  # night_css sets it here; inline would win

    def test_kit_writes_valid_escaped_xml(self):
        d = Diagram('a "b" & c')
        a = d.box(0, 0, 100, 50, "x < y\n둘째 줄")
        d.arrow(a, d.text(0, 100, 100, 50, "t"), sides="bottom-top")
        cells = ET.fromstring(d.xml()).findall(".//mxCell")
        self.assertEqual(cells[2].get("value"), "x &lt; y<br>둘째 줄")
        self.assertEqual(cells[4].get("source"), a)

    def test_drawio_export(self):
        try:
            build_tistory.find_drawio()
        except build_tistory.BuildError:
            self.skipTest("draw.io 데스크톱 없음")
        with tempfile.TemporaryDirectory() as tmp:
            d = Diagram("t")
            d.box(0, 0, 100, 50, "가")
            png = build_tistory.export_drawio(d.save(Path(tmp) / "t.drawio"))
            self.assertTrue(png.read_bytes().startswith(b"\x89PNG"))
            try:
                from PIL import Image
            except ImportError:
                return
            with Image.open(png) as img:
                self.assertEqual(img.convert("RGBA").getpixel((0, 0))[3], 0)


if __name__ == "__main__":
    unittest.main()
