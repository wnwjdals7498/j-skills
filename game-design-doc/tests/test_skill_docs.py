"""스킬 문서 자체의 검사: 길이, 링크, 목차, 이름 목록이 검사기와 맞는지."""

import re
import unittest
from urllib.parse import unquote

from test_check_gdd import ROOT, check_gdd, run_check, run_json

DOCS = [ROOT / "SKILL.md", *sorted((ROOT / "references").glob("*.md"))]
CODE_FENCE = re.compile(r"^(`{3,})[^\n]*\n.*?^\1\s*$", re.S | re.M)


def prose(path):
    """코드 블록과 코드 span을 뺀 글."""
    return re.sub(r"`[^`\n]*`", "", CODE_FENCE.sub("", path.read_text(encoding="utf-8")))


def slug(heading):
    """GitHub 방식의 제목 앵커."""
    text = re.sub(r"[`*]", "", heading).strip().lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def anchors(path):
    text = CODE_FENCE.sub("", path.read_text(encoding="utf-8"))
    return {slug(m.group(1)) for m in re.finditer(r"^#{1,6}\s+(.+)$", text, re.M)}


class SkillDocsTest(unittest.TestCase):
    def test_skill_md_length_and_frontmatter(self):
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        lines = len(text.splitlines())
        self.assertTrue(120 <= lines <= 180, lines)
        m = re.match(r"---\nname: game-design-doc\ndescription: (.+)\n---\n", text)
        self.assertTrue(m)
        self.assertLessEqual(len(m.group(1)), 1024)

    def test_relative_links_and_anchors_exist(self):
        broken = []
        for doc in DOCS:
            for target in re.findall(r"\]\(([^)\s]+)\)", prose(doc)):
                if re.match(r"[a-z]+:", target):
                    continue
                path, _, anchor = target.partition("#")
                full = (doc.parent / path).resolve() if path else doc
                if not full.exists():
                    broken.append(f"{doc.name}: {target}")
                elif anchor and unquote(anchor) not in anchors(full):
                    broken.append(f"{doc.name}: {target} (제목 없음)")
        self.assertEqual(broken, [])

    def test_long_references_have_a_table_of_contents_at_the_top(self):
        for doc in DOCS[1:]:
            lines = doc.read_text(encoding="utf-8").splitlines()
            if len(lines) > 100:
                self.assertIn("## 목차", lines[:12], doc.name)

    def test_every_reference_is_reachable_from_skill_md(self):
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        for doc in DOCS[1:]:
            self.assertIn(f"references/{doc.name}", text)

    def test_plain_style(self):
        for doc in DOCS:
            found = re.findall(r"[^\n]*(?:습니다|입니다|합니다|됩니다)[^\n]*", doc.read_text(encoding="utf-8"))
            self.assertEqual(found, [], doc.name)


class CheckerNamesTest(unittest.TestCase):
    def read(self, name):
        return (ROOT / "references" / name).read_text(encoding="utf-8")

    def test_module_names_match(self):
        text = self.read("modules.md")
        for module in check_gdd.MODULES:
            self.assertRegex(text, rf"(?m)^## {re.escape(module.title)}$")
            self.assertIn(f"| {module.title} |", text)

    def test_contract_names_are_documented(self):
        text = self.read("checker.md")
        for contract in check_gdd.CONTRACTS:
            self.assertIn(contract.title, text)

    def test_skip_names_match(self):
        full = ",".join(check_gdd.SKIPPABLE)
        for name in ("checker.md", "ci.md"):
            self.assertIn(full, self.read(name), name)

    def test_scale_sections_are_documented(self):
        text = self.read("checker.md")
        for scale in check_gdd.SCALES.values():
            for title, _ in scale.sections:
                self.assertIn(title, text)

    def test_json_stats_are_documented(self):
        text = self.read("checker.md")
        for key in run_json({"L1-03-world.md": "# x\n"})[1]["stats"]:
            self.assertIn(f"`{key}`", text)

    def test_one_page_column_matches_required_sections(self):
        rows = re.findall(r"(?m)^\| (§[^|]+)\|([^|]*)\|([^|]*)\|([^|]*)\|", self.read("template.md"))
        self.assertTrue(rows)
        marked = [[name for name, *cols in rows if cols[i].strip() == "●"] for i in range(2)]
        lite = [n for n in marked[0] if "한 줄 소개" not in n]
        for names, scale in ((lite, "lite"), (marked[1], "standard")):
            for title, pattern in check_gdd.SCALES[scale].sections:
                self.assertTrue(any(title in n or (pattern and re.search(pattern, n)) for n in names), (scale, title))
        patterns = [p for _, p in check_gdd.SCALES["lite"].sections]
        self.assertEqual([n for n in lite if not any(re.search(p, n) for p in patterns)], [])

    def test_register_file_name_is_detected(self):
        name = "L0-02-glossary-decisions.md"
        self.assertIn(f"`{name}`", self.read("template.md"))
        self.assertTrue(check_gdd.REGISTER_NAME.search(name))

    def test_options_are_documented(self):
        text = self.read("checker.md")
        for action in check_gdd.build_parser()._actions:
            for option in action.option_strings:
                if option.startswith("--") and option != "--help":
                    self.assertIn(option, text)


class TemplateExampleTest(unittest.TestCase):
    def test_yaml_example_passes_the_checker(self):
        text = (ROOT / "references" / "template.md").read_text(encoding="utf-8")
        blocks = [b for b in re.findall(r"(?ms)^```yaml\n.*?^```$", text) if "rule_id:" in b]
        self.assertEqual(len(blocks), 1)
        files = {"L1-06a-combat.md": "# 전투\n\n" + blocks[0] + "\n"}
        code, out = run_check(files, "--domains", "COMBAT", "--final", strict=True)
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
