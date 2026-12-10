import base64
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_board_html.py"

TINY_PNG_B64 = base64.b64encode(
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
).decode("ascii")

CLEAN_HTML = f"""<div style="max-width: 980px; margin: 0 auto; background-color: #FFFFFF; color: #1F2937; display: flex; flex-direction: column; gap: 16px;">
  <h1 style="margin: 0; font-size: 24px; color: #1E3A5F;">회의 요약</h1>
  <p style="margin: 0; color: #1F2937;">핵심 결정 사항을 정리한다.</p>
  <div style="border-width: 1px 1px 1px 4px; border-style: solid solid solid solid; border-color: #E5E7EB #E5E7EB #E5E7EB #3BA55C; background-color: rgba(236, 253, 243, 0.8); color: #1F2937; padding: 12px;">
    <img src="data:image/png;base64,{TINY_PNG_B64}" alt="의제 맵" style="display: block; width: 100%; max-width: 100%; height: auto;">
  </div>
</div>
"""


def run_check(html: str) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "post.html"
        target.write_text(html, encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(SCRIPT), str(target)],
            capture_output=True,
            text=True,
        )


class CheckBoardHtmlTest(unittest.TestCase):
    def test_clean_html_passes(self) -> None:
        r = run_check(CLEAN_HTML)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("위반 0건", r.stdout)
        self.assertIn("data: 그림: 1개", r.stdout)
        self.assertIn("본문 글자 수(태그 제외):", r.stdout)

    def test_style_tag_and_var_and_class_fail(self) -> None:
        html = (
            "<style>@import url('https://example.com/font.css'); "
            ":root { --navy: #1E3A5F; } "
            ".hero { background: linear-gradient(90deg, #000, #fff); color: var(--navy); } "
            "@media (max-width: 720px) { .hero { padding: 12px; } }</style>\n"
            '<div class="hero">제목</div>'
        )
        r = run_check(html)
        self.assertEqual(r.returncode, 1)
        self.assertIn("금지 태그 <style>", r.stdout)
        self.assertIn("class 속성", r.stdout)
        self.assertIn("var()", r.stdout)
        self.assertIn("linear-gradient()", r.stdout)
        self.assertIn("background 단축 속성", r.stdout)
        self.assertIn("외부 URL (CSS url())", r.stdout)
        self.assertNotIn("잘못된 CSS 선언", r.stdout)

    def test_script_and_link_and_external_urls_fail(self) -> None:
        html = """<link rel="stylesheet" href="https://example.com/a.css">
<script src="https://example.com/a.js"></script>
<a href="http://example.com/doc">문서</a>
<img src="https://example.com/a.png" alt="외부">
<div style="background-color: url(https://example.com/bg.png);">내용</div>"""
        r = run_check(html)
        self.assertEqual(r.returncode, 1)
        self.assertIn("금지 태그 <link>", r.stdout)
        self.assertIn("금지 태그 <script>", r.stdout)
        self.assertIn("외부 URL (href)", r.stdout)
        self.assertIn("외부 URL (src)", r.stdout)
        self.assertIn("외부 URL (CSS url())", r.stdout)
        self.assertIn("url()", r.stdout)

    def test_inline_disallowed_props_and_important_and_position_fail(self) -> None:
        html = (
            '<div style="position: fixed; background: #fff; border-left: 4px solid #000; '
            'box-shadow: 0 2px 4px #000; color: #111 !important; margin-top: -8px; display: none;">본문</div>'
        )
        r = run_check(html)
        self.assertEqual(r.returncode, 1)
        self.assertIn("position 속성", r.stdout)
        self.assertIn("background 단축 속성", r.stdout)
        self.assertIn("border-<변> 단축 속성", r.stdout)
        self.assertIn("허용 밖 CSS 속성", r.stdout)
        self.assertIn("!important 사용", r.stdout)
        self.assertIn("음수 여백(margin)", r.stdout)
        self.assertIn("허용 밖 display 값", r.stdout)

    def test_allowed_functions_pass(self) -> None:
        html = (
            '<div style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); '
            'width: calc(100% - 2px); color: hsl(210, 50%, 20%); background-color: hsla(0, 0%, 100%, 0.9);">본문</div>'
        )
        r = run_check(html)
        self.assertEqual(r.returncode, 0, r.stdout)


if __name__ == "__main__":
    unittest.main()
