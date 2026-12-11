import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_gdd.py"

_spec = importlib.util.spec_from_file_location("check_gdd", SCRIPT)
check_gdd = importlib.util.module_from_spec(_spec)
sys.modules["check_gdd"] = check_gdd  # dataclass 가 모듈을 찾는다
_spec.loader.exec_module(check_gdd)

DOMAINS = "COMBAT,ENEMY,PROGRESS,MAP,TIME,SAVE,NET,UI,INPUT,AUDIO,MEDIA,QA"

COMBAT = """# L1-06a 전투

### 1.1 `RULE_COMBAT_001` 피해 계산

- **규칙**: 피해 = max(1, ATK - DEF / 2)
- **근거**: PT-03
- **구현 단계**: R3
- **상태**: 확정

## 수용 테스트

| ID | 입력 | 기대 |
| --- | --- | --- |
| `TEST_COMBAT_001` | ATK 10, DEF 6 | 7 |
"""


def run_check(files, *args, extra_files=None, strict=False):
    """임시 폴더에 files를 쓰고 check_gdd.run 결과 (코드, 출력)을 돌려준다.

    strict=False이면 규칙 필수 항목 검사를 끈다(`--rule-fields ""`). 규칙 제목만 적은 짧은 문서로
    다른 검사를 시험하는 테스트가 많아서다. strict=True이거나 --rule-fields를 직접 주면 기본 그대로 돈다.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "gdd"
        root.mkdir()
        for name, text in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        for name, text in (extra_files or {}).items():
            (Path(tmp) / name).write_text(text, encoding="utf-8")
        resolved = [a.replace("{tmp}", tmp) for a in args]
        if not strict and "--rule-fields" not in resolved:
            resolved = ["--rule-fields", "", *resolved]
        buf = io.StringIO()
        with contextlib.redirect_stderr(io.StringIO()):
            code = check_gdd.run([str(root), *resolved], out=buf)
        return code, buf.getvalue()


def run_json(files, *args, extra_files=None, strict=False):
    """--json 출력을 읽어 (코드, dict)를 돌려준다."""
    code, out = run_check(files, "--json", *args, extra_files=extra_files, strict=strict)
    return code, json.loads(out)


class CleanFolderTest(unittest.TestCase):
    def test_clean_folder_passes(self):
        code, out = run_check({"L1-06a-combat.md": COMBAT})
        self.assertEqual(code, 0, out)
        self.assertIn("오류 0건", out)
        self.assertIn("RULE 1", out)
        self.assertIn("TEST 1", out)

    def test_missing_folder_exits_1(self):
        r = subprocess.run([sys.executable, str(SCRIPT), str(ROOT / "no-such-dir")],
                           capture_output=True)
        self.assertEqual(r.returncode, 1)

    def test_bad_option_exits_1(self):
        r = subprocess.run([sys.executable, str(SCRIPT), str(ROOT), "--bogus"],
                           capture_output=True)
        self.assertEqual(r.returncode, 1)

    def test_cli_runs_and_prints_korean(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "L1-06a-combat.md").write_text(COMBAT, encoding="utf-8")
            env = dict(os.environ, PYTHONIOENCODING="utf-8")
            r = subprocess.run([sys.executable, str(SCRIPT), tmp], capture_output=True,
                               text=True, encoding="utf-8", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("통과", r.stdout)


class IdTest(unittest.TestCase):
    def test_duplicate_rule_heading_in_two_files_fails(self):
        files = {
            "L1-06a-combat.md": COMBAT,
            "L1-06b-ai.md": "### 2.1 `RULE_COMBAT_001` 다른 규칙\n",
        }
        code, out = run_check(files)
        self.assertEqual(code, 1)
        self.assertIn("ID 중복 정의", out)
        self.assertIn("RULE_COMBAT_001", out)
        self.assertIn("L1-06b-ai.md:1", out)

    def test_duplicate_test_in_table_fails(self):
        files = {
            "L1-06a-combat.md": COMBAT + "| `TEST_COMBAT_001` | 다른 입력 | 다른 기대 |\n",
        }
        code, out = run_check(files)
        self.assertEqual(code, 1)
        self.assertIn("TEST_COMBAT_001 정의 2곳", out)

    def test_rule_in_index_table_is_a_reference_not_a_definition(self):
        index = "# 색인\n\n| ID | 설명 |\n| --- | --- |\n| `RULE_COMBAT_001` | 피해 |\n"
        code, out = run_check({"L1-06a-combat.md": COMBAT, "L1-09-qa.md": index})
        self.assertEqual(code, 0, out)

    def test_undefined_reference_fails(self):
        files = {"L1-06a-combat.md": COMBAT + "\n피해는 `RULE_COMBAT_099`를 따른다.\n"}
        code, out = run_check(files)
        self.assertEqual(code, 1)
        self.assertIn("ID 미정의 참조", out)
        self.assertIn("RULE_COMBAT_099 정의 없음", out)

    def test_undefined_dec_and_reg_fail_but_defined_pass(self):
        charter = ("| ID | 결정 |\n| --- | --- |\n| `DEC_P01` | 단위 |\n\n"
                   "참조: `DEC_P01`, `DEC_P02`, `REG_R07`\n")
        code, out = run_check({"L0-01-charter.md": charter})
        self.assertEqual(code, 1)
        self.assertIn("DEC_P02 정의 없음", out)
        self.assertIn("REG_R07 정의 없음", out)
        self.assertNotIn("DEC_P01 정의 없음", out)

    def test_dec_defined_twice_is_not_a_duplicate(self):
        a = "| ID | 결정 |\n| --- | --- |\n| `DEC_P01` | 단위 |\n"
        b = "| ID | 결정 |\n| --- | --- |\n| `DEC_P01` | 단위(재기재) |\n"
        code, out = run_check({"L0-01-charter.md": a, "L0-03-decision-register.md": b})
        self.assertEqual(code, 0, out)

    def test_yaml_rule_id_defines_when_no_heading(self):
        doc = "```yaml\nrule_id: RULE_COMBAT_DAMAGE_001\n```\n\n참조 `RULE_COMBAT_DAMAGE_001`\n"
        code, out = run_check({"L1-06a-combat.md": doc})
        self.assertEqual(code, 0, out)

    def test_yaml_under_heading_is_not_a_duplicate(self):
        doc = COMBAT + "\n```yaml\nrule_id: RULE_COMBAT_001\n```\n"
        code, out = run_check({"L1-06a-combat.md": doc})
        self.assertEqual(code, 0, out)

    def test_two_yaml_definitions_are_a_duplicate(self):
        doc = ("```yaml\nrule_id: RULE_COMBAT_007\n```\n\n"
               "```yaml\n- rule_id: RULE_COMBAT_007\n```\n")
        code, out = run_check({"L1-06a-combat.md": doc})
        self.assertEqual(code, 1)
        self.assertIn("RULE_COMBAT_007 정의 2곳", out)

    def test_bullet_and_annotated_table_cell_define_tests(self):
        doc = ("- **TEST_QA_901 (스모크)**: 새 게임을 시작한다.\n\n"
               "| ID | 장면 |\n| --- | --- |\n| TEST_QA_902 (C01) | 첫 화면 |\n\n"
               "참조 `TEST_QA_901` `TEST_QA_902`\n")
        code, out = run_check({"L1-09-qa.md": doc})
        self.assertEqual(code, 0, out)

    def test_heading_defines_only_the_first_id(self):
        doc = "### TEST_INPUT_901 래치 (RULE_INPUT_901)\n"
        code, out = run_check({"L1-04-input.md": doc})
        self.assertEqual(code, 1)
        self.assertIn("RULE_INPUT_901 정의 없음", out)
        self.assertNotIn("TEST_INPUT_901 정의 없음", out)

    def test_ids_inside_a_heading_text_are_references(self):
        doc = "### 1.1 `RULE_TIME_901` 시간\n\n#### 보조 설명 (`RULE_TIME_901` 1.)\n"
        code, out = run_check({"L1-03-world.md": doc})
        self.assertEqual(code, 0, out)

    def test_numbering_prefix_before_heading_id_is_allowed(self):
        for heading in ("### 1.2 `RULE_TIME_901` 이름", "## § 3.1 `RULE_TIME_901` 이름",
                        "#### A. **RULE_TIME_901** 이름", "# RULE_TIME_901 이름"):
            code, out = run_check({"L1-03-world.md": heading + "\n\n참조 `RULE_TIME_901`\n"})
            self.assertEqual(code, 0, heading + out)

    def test_domain_mentions_and_placeholders_are_ignored(self):
        doc = ("형식은 `RULE_{DOMAIN}_{NNN}`이고 `RULE_COMBAT_NNN`, `RULE_TIME_95x`, "
               "`RULE_UI`, `TEST_XXX` 같은 표기는 ID가 아니다.\n")
        code, out = run_check({"L1-03-world.md": doc})
        self.assertEqual(code, 0, out)

    def test_ignore_marker_skips_undefined_reference(self):
        doc = "삭제된 `RULE_COMBAT_050` 이력 <!-- check_gdd: ignore -->\n"
        code, out = run_check({"L1-06a-combat.md": doc})
        self.assertEqual(code, 0, out)

    def test_extra_prefix_is_checked_only_when_requested(self):
        doc = "입력은 `ACT_SWING`이다.\n"
        code, out = run_check({"L1-04-input.md": doc})
        self.assertEqual(code, 0, out)
        code, out = run_check({"L1-04-input.md": doc}, "--prefixes", "RULE,TEST,ACT")
        self.assertEqual(code, 1)
        self.assertIn("ACT_SWING 정의 없음", out)

    def test_extra_prefix_duplicate_needs_unique_prefixes(self):
        doc = "| ID | 뜻 |\n| --- | --- |\n| `ACT_SWING` | 휘두르기 |\n| `ACT_SWING` | 또 |\n"
        code, out = run_check({"L1-04-input.md": doc}, "--prefixes", "RULE,TEST,ACT")
        self.assertEqual(code, 0, out)
        code, out = run_check({"L1-04-input.md": doc}, "--prefixes", "RULE,TEST,ACT",
                              "--unique-prefixes", "RULE,TEST,ACT")
        self.assertEqual(code, 1)
        self.assertIn("ACT_SWING 정의 2곳", out)

    def test_domains_option(self):
        doc = "### 1.1 `RULE_FISHING_001` 낚시\n"
        code, out = run_check({"L1-06a-combat.md": doc})
        self.assertEqual(code, 0, out)
        code, out = run_check({"L1-06a-combat.md": doc}, "--domains", DOMAINS)
        self.assertEqual(code, 1)
        self.assertIn("DOMAIN 'FISHING'", out)

    def test_invalid_prefix_exits_1(self):
        code, _ = run_check({"L1-06a-combat.md": COMBAT}, "--prefixes", "rule")
        self.assertEqual(code, 1)


class DenyTest(unittest.TestCase):
    def test_deny_words_flagged_in_layer_files_only(self):
        text = "엔진은 Unity를 쓰고 C#으로 짠다. 우클릭하면 이동한다.\n"
        files = {
            "L1-06a-combat.md": text,
            "psm/psm_pc.md": text,
            "README.md": text,
            "L2-extra.md": text,
        }
        code, out = run_check(files)
        self.assertEqual(code, 1)
        self.assertIn("금지어 'Unity'", out)
        self.assertIn("금지어 'C#'", out)
        self.assertIn("금지어 '우클릭'", out)
        self.assertIn("L1-06a-combat.md:1", out)
        for other in ("psm/psm_pc.md:", "README.md:", "L2-extra.md:"):
            self.assertNotIn(other, out)

    def test_word_boundary_and_case(self):
        text = "Community unity 공동체. Updated Windowsill. windows 창. Spaceship.\n"
        code, out = run_check({"L1-06a-combat.md": text})
        self.assertEqual(code, 0, out)

    def test_evidence_line_is_exempt(self):
        text = ("- **근거**: 원본에서 마우스 우클릭으로 이동한다.\n"
                "근거: Unity 구현 확인\n"
                "> 근거: 좌클릭\n")
        code, out = run_check({"L1-06a-combat.md": text})
        self.assertEqual(code, 0, out)

    def test_ignore_marker_line_and_block(self):
        text = ("Android 리마스터는 별도 문서다. <!-- check_gdd: ignore -->\n"
                "<!-- check_gdd: ignore-begin -->\n"
                "iOS\nSteam\n"
                "<!-- check_gdd: ignore-end -->\n"
                "Xbox 판은 없다.\n")
        code, out = run_check({"L1-06a-combat.md": text})
        self.assertEqual(code, 1)
        self.assertIn("금지어 'Xbox'", out)
        for word in ("Android", "iOS", "Steam"):
            self.assertNotIn(f"금지어 '{word}'", out)

    def test_deny_file_adds_terms_case_insensitive(self):
        files = {"L1-06a-combat.md": "이 규칙은 acmegame 전용이다. TOKEN-123\n"}
        extra = {"deny.txt": "# 주석\nAcmeGame\nre:TOKEN-\\d+\n"}
        code, out = run_check(files, "--deny", "{tmp}/deny.txt", extra_files=extra)
        self.assertEqual(code, 1)
        self.assertIn("금지어 'acmegame'", out)
        self.assertIn("금지어 'TOKEN-123'", out)

    def test_no_default_deny(self):
        files = {"L1-06a-combat.md": "Unity\n"}
        code, out = run_check(files, "--no-default-deny")
        self.assertEqual(code, 0, out)

    def test_layer_pattern_option(self):
        files = {"layer1_rules.md": "Unity\n"}
        code, _ = run_check(files)
        self.assertEqual(code, 0)
        code, out = run_check(files, "--layer-pattern", r"^layer[01]")
        self.assertEqual(code, 1)
        self.assertIn("금지어 'Unity'", out)

    def test_code_fence_is_checked(self):
        files = {"L1-06a-combat.md": "```yaml\ntrigger: Update()\n```\n"}
        code, out = run_check(files)
        self.assertEqual(code, 1)
        self.assertIn("금지어 'Update()'", out)


class TableTest(unittest.TestCase):
    def test_consistent_tables_pass(self):
        doc = ("| a | b |\n| --- | --- |\n| 1 | 2 |\n| 3 | |\n\n"
               "a | b\n--- | ---\n1 | 2\n")
        code, out = run_check({"README.md": doc})
        self.assertEqual(code, 0, out)

    def test_short_and_long_rows_fail(self):
        doc = "| a | b | c |\n| --- | --- | --- |\n| 1 | 2 |\n| 1 | 2 | 3 | 4 |\n"
        code, out = run_check({"README.md": doc})
        self.assertEqual(code, 1)
        self.assertIn("표 열 수 불일치 (2건)", out)
        self.assertIn("README.md:3  표는 3열인데 이 행은 2열", out)
        self.assertIn("README.md:4  표는 3열인데 이 행은 4열", out)

    def test_header_and_delimiter_mismatch_fails(self):
        doc = "| a | b | c |\n| --- | --- |\n| 1 | 2 |\n"
        code, out = run_check({"README.md": doc})
        self.assertEqual(code, 1)
        self.assertIn("머리 행 3열, 구분 행 2열", out)

    def test_escaped_pipe_is_one_cell_but_pipe_in_code_span_splits(self):
        ok = "| a | b |\n| --- | --- |\n| `x \\| y` | 2 |\n"
        code, out = run_check({"README.md": ok})
        self.assertEqual(code, 0, out)
        bad = "| a | b |\n| --- | --- |\n| `10 · d / |d|` | 2 |\n"
        code, out = run_check({"README.md": bad})
        self.assertEqual(code, 1)
        self.assertIn("표는 2열인데 이 행은 4열", out)

    def test_table_inside_code_fence_is_ignored(self):
        doc = "```text\n| a | b |\n| --- | --- |\n| 1 |\n```\n"
        code, out = run_check({"README.md": doc})
        self.assertEqual(code, 0, out)

    def test_nested_fence_lengths(self):
        doc = ("````markdown\n```yaml\nx: 1\n```\n| a | b |\n| --- | --- |\n| 1 |\n````\n\n"
               "| a | b |\n| --- | --- |\n| 1 | 2 |\n")
        code, out = run_check({"README.md": doc})
        self.assertEqual(code, 0, out)

    def test_table_ends_at_blank_line(self):
        doc = "| a | b |\n| --- | --- |\n| 1 | 2 |\n\n문단 | 안의 파이프\n"
        code, out = run_check({"README.md": doc})
        self.assertEqual(code, 0, out)


class FinalTest(unittest.TestCase):
    TEXT = ("질문은 `OPEN_COMBAT_01`이다.\n"
            "이 결정은 미확정이다.\n"
            "구 ID <!-- check_gdd: ignore -->  `OPEN_COMBAT_02` 미확정\n")

    def test_remnants_ignored_without_final(self):
        code, out = run_check({"L1-06a-combat.md": self.TEXT})
        self.assertEqual(code, 0, out)

    def test_remnants_fail_with_final(self):
        code, out = run_check({"L1-06a-combat.md": self.TEXT}, "--final")
        self.assertEqual(code, 1)
        self.assertIn("최종본 잔존", out)
        self.assertIn("'OPEN_COMBAT_01'", out)
        self.assertIn("'미확정'", out)
        self.assertEqual(out.count("잔존 '"), 2)

    def test_final_checks_every_markdown_file(self):
        code, out = run_check({"README.md": "미확정\n", "psm/psm_pc.md": "OPEN_PSM_01\n"}, "--final")
        self.assertEqual(code, 1)
        self.assertIn("README.md:1", out)
        self.assertIn("psm/psm_pc.md:1", out)

    def test_open_placeholder_form_is_not_a_remnant(self):
        code, out = run_check({"L0-02-ids.md": "작업 중에는 `OPEN_{약어}_{NN}`을 쓴다.\n"}, "--final")
        self.assertEqual(code, 0, out)


REGISTER = """# 레지스터

| ID | 분류 | 질문 | 추천 |
| --- | --- | --- | --- |
{rows}
"""
CLASS_TABLE = """## 분류 기준

| 분류 | 뜻 | ID 형식 |
| --- | --- | --- |
| U | 사용자 결정 | 기존 `DEC_Dnn`, 신규 `REG_Unn` |
"""


class RegisterTest(unittest.TestCase):
    def reg(self, rows):
        return {"L0-03-decision-register.md": REGISTER.format(rows=rows) + CLASS_TABLE}

    def test_pending_u_is_a_warning_without_final(self):
        rows = ("| `REG_U01` | U 대기 | 질문 | A |\n"
                "| `REG_U02` | U 확정 | 질문 | 확정(A) |\n"
                "| `REG_R01` | R | 질문 | 임시 |\n")
        code, out = run_check(self.reg(rows))
        self.assertEqual(code, 0, out)
        self.assertIn("U 항목 2개, 미확정 1개", out)
        self.assertIn("[경고] 결정 레지스터", out)
        self.assertIn("REG_U01", out)

    def test_pending_u_fails_with_final(self):
        rows = "| `REG_U01` | U | 질문 | A |\n| `REG_U02` | U 미확정 | 질문 | A |\n"
        code, out = run_check(self.reg(rows), "--final")
        self.assertEqual(code, 1)
        self.assertIn("미확정 2개", out)
        self.assertIn("[오류] 결정 레지스터", out)

    def test_all_resolved_passes_final(self):
        rows = "| `REG_U01` | U 확정 | 질문 | 확정(A, 날짜) |\n| `DEC_D01` | **U 확정** | 질문 | 확정 |\n"
        code, out = run_check(self.reg(rows), "--final")
        self.assertEqual(code, 0, out)
        self.assertIn("U 항목 2개, 미확정 0개", out)

    def test_class_description_table_is_not_counted(self):
        code, out = run_check(self.reg(""))
        self.assertIn("U 항목 0개", out)

    def test_no_register_file_is_skipped(self):
        code, out = run_check({"L1-06a-combat.md": COMBAT})
        self.assertIn("결정 레지스터: 없음", out)

    def test_explicit_register_option(self):
        files = {"L0-09-open-items.md": REGISTER.format(rows="| `REG_U01` | U 대기 | q | A |\n")}
        code, out = run_check(files, "--register", "L0-09-open-items.md", "--final")
        self.assertEqual(code, 1)
        self.assertIn("L0-09-open-items.md: U 항목 1개, 미확정 1개", out)
        code, out = run_check(files, "--register", "missing.md")
        self.assertEqual(code, 1)
        self.assertIn("찾을 수 없음", out)


class ReadTest(unittest.TestCase):
    def test_non_utf8_file_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "L1-06a-combat.md").write_bytes(b"\xff\xfe\x00bad")
            buf = io.StringIO()
            code = check_gdd.run([tmp], out=buf)
        self.assertEqual(code, 1)
        self.assertIn("파일 읽기", buf.getvalue())

    def test_crlf_and_bom_files_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "L1-06a-combat.md").write_bytes(
                b"\xef\xbb\xbf" + COMBAT.replace("\n", "\r\n").encode("utf-8"))
            buf = io.StringIO()
            code = check_gdd.run([tmp], out=buf)
        self.assertEqual(code, 0, buf.getvalue())

    def test_output_limit_and_all(self):
        doc = "\n".join(f"참조 `RULE_COMBAT_{n:03d}`" for n in range(1, 31)) + "\n"
        code, out = run_check({"L1-06a-combat.md": doc})
        self.assertIn("외 10건", out)
        code, out = run_check({"L1-06a-combat.md": doc}, "--all")
        self.assertNotIn("외 10건", out)
        self.assertIn("RULE_COMBAT_030 정의 없음", out)


def extract_skeleton_files(source="skeletons.md", prefix=""):
    """참고 문서의 `## 파일: <이름>` 블록을 꺼낸다. prefix를 주면 그것으로 시작하는 파일만, 앞부분을 떼고 돌려준다."""
    lines = (ROOT / "references" / source).read_text(encoding="utf-8").split("\n")
    files = {}
    i = 0
    while i < len(lines):
        m = re.match(r"^## 파일: (\S+)\s*$", lines[i])
        if m:
            j = i + 1
            while not lines[j].startswith("````markdown"):
                j += 1
            k = j + 1
            body = []
            while lines[k].rstrip() != "````":
                body.append(lines[k])
                k += 1
            if m.group(1).startswith(prefix):
                files[m.group(1)[len(prefix):]] = "\n".join(body) + "\n"
            i = k
        i += 1
    return files


class SkeletonTest(unittest.TestCase):
    """references/skeletons.md 의 뼈대가 모든 검사를 통과한다(규칙 필수 항목 포함)."""

    def test_skeleton_files_are_extracted(self):
        files = extract_skeleton_files()
        for name in ("README.md", "L0-01-charter.md", "L0-02-glossary-ids.md",
                     "L0-03-decision-register.md", "L1-03-world.md", "L1-04-input-ui.md",
                     "L1-05-data-save.md", "L1-06a-combat.md", "L1-06b-monsters.md", "L1-06c-progress.md",
                     "L1-07-events-ports.md", "L1-08-presentation-audio.md", "L1-09-qa.md",
                     "psm/psm_pc_engine.md"):
            self.assertIn(name, files)

    def test_skeleton_passes(self):
        code, out = run_check(extract_skeleton_files(), "--domains", DOMAINS, strict=True)
        self.assertEqual(code, 0, out)
        self.assertIn("U 항목 2개, 미확정 1개", out)
        self.assertIn("금지 동의어: 용어표 1개", out)
        self.assertIn("상수 CONST_: 등록 7개", out)
        self.assertIn("테스트 없는 것 0개", out)

    def test_skeleton_passes_full_scale_with_only_the_pending_u_warning(self):
        code, data = run_json(extract_skeleton_files(), "--scale", "full", "--require-tests", strict=True)
        self.assertEqual(code, 0, data["errors"])
        self.assertEqual([w["check"] for w in data["warnings"]], ["register"])
        self.assertTrue(all(data["stats"]["rule_status"].values()), data["stats"]["rule_status"])

    def test_skeleton_passes_require_tests(self):
        code, out = run_check(extract_skeleton_files(), "--require-tests", strict=True)
        self.assertEqual(code, 0, out)

    def test_skeleton_passes_final_once_u_is_resolved(self):
        files = extract_skeleton_files()
        reg = files["L0-03-decision-register.md"]
        self.assertIn("| U 대기 |", reg)
        files["L0-03-decision-register.md"] = reg.replace("| U 대기 |", "| U 확정 |")
        code, out = run_check(files, "--final", "--scale", "full", "--domains", DOMAINS,
                              "--require-tests", strict=True)
        self.assertEqual(code, 0, out)
        self.assertIn("경고 0건", out)

    def test_skeleton_range_ids_are_expanded(self):
        files = extract_skeleton_files()
        qa = files["L1-09-qa.md"]
        self.assertIn("`TEST_COMBAT_001`~`004`", qa)
        self.assertIn("TEST_QA_901~902", qa)
        code, out = run_check(files, "--prefixes", "RULE,TEST", strict=True)
        self.assertEqual(code, 0, out)
        files["L1-09-qa.md"] = qa.replace("`TEST_COMBAT_001`~`004`", "`TEST_COMBAT_001`~`005`")
        code, out = run_check(files, strict=True)
        self.assertEqual(code, 1)
        self.assertIn("TEST_COMBAT_005 정의 없음", out)

    def test_skeleton_trace_links_every_rule(self):
        code, data = run_json(extract_skeleton_files(), "--trace", strict=True)
        self.assertEqual(code, 0)
        self.assertEqual(data["rules_without_tests"], [])
        self.assertEqual([t["id"] for t in data["tests_without_rules"]],
                         ["TEST_QA_901", "TEST_QA_902"])

    def test_skeleton_catches_forbidden_synonym_and_constant_drift(self):
        files = extract_skeleton_files()
        files["L1-06a-combat.md"] += "\n상대의 Health가 0이면 쓰러진다.\n"
        code, out = run_check(files, strict=True)
        self.assertEqual(code, 1)
        self.assertIn("금지 동의어 'Health' → `HP`", out)
        files = extract_skeleton_files()
        files["L1-04-input-ui.md"] += "\n선입력은 `CONST_SWING_BUFFER` = 4 TICK이다.\n"
        code, out = run_check(files, strict=True)
        self.assertEqual(code, 1)
        self.assertIn("CONST_SWING_BUFFER 값이 서로 다름", out)

    def test_skeleton_psm_may_name_engine_but_layer_files_may_not(self):
        files = extract_skeleton_files()
        files["psm/psm_pc_engine.md"] += "\nUnity 매핑\n"
        code, out = run_check(files, strict=True)
        self.assertEqual(code, 0, out)
        files["L1-03-world.md"] += "\nUnity 매핑\n"
        code, out = run_check(files, strict=True)
        self.assertEqual(code, 1)
        self.assertIn("L1-03-world.md", out)

class SmallSkeletonTest(unittest.TestCase):
    """references/skeletons-small.md 의 두 예시가 맞는 규모의 최종 검사를 오류·경고 없이 통과한다."""

    def test_one_page(self):
        files = extract_skeleton_files("skeletons-small.md", "lite/")
        self.assertEqual(list(files), ["GDD.md"])
        code, data = run_json(files, "--scale", "lite", "--final", strict=True)
        self.assertEqual((code, data["errors"], data["warnings"]), (0, [], []))
        self.assertNotIn("실시간", data["stats"]["modules_on"])

    def test_tabletop(self):
        files = extract_skeleton_files("skeletons-small.md", "tabletop/")
        self.assertIn("L1-03-table.md", files)
        code, data = run_json(files, "--scale", "standard", "--final", "--require-tests", strict=True)
        self.assertEqual((code, data["errors"], data["warnings"]), (0, [], []))
        self.assertIn("비디지털", data["stats"]["modules_on"])


if __name__ == "__main__":
    unittest.main()
