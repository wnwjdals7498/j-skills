"""check_gdd.py 기능별 통과·실패 테스트.

1 한글 출력(cp949 흉내) · 2 금지 동의어 · 3 규칙 필수 항목 · 4 규칙↔테스트 연결표
5 결정 영향 조회 · 6 상수 값 불일치 · 7 범위 ID · 8 JSON 출력과 CI 예시
"""

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_check_gdd import (COMBAT, ROOT, SCRIPT, check_gdd, extract_skeleton_files,
                            run_check, run_json)

RULE_FULL = """### 1.1 `RULE_COMBAT_001` 피해

- **규칙**: 피해 = ATK - DEF
- **근거**: PT-03
- **구현 단계**: R3
- **상태**: 확정
"""


def rule_ids(findings):
    return [f["id"] for f in findings]


# ---------------------------------------------------------------- 1. 한글 출력

CP949_DRIVER = (
    "import io, runpy, sys\n"
    "sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='cp949', errors='strict')\n"
    "sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='cp949', errors='strict')\n"
    "sys.argv = sys.argv[1:]\n"
    "runpy.run_path(sys.argv[0], run_name='__main__')\n"
)


def clean_env():
    """PYTHONIOENCODING·PYTHONUTF8 같은 PYTHON* 변수가 없는 환경."""
    return {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}


def run_cp949(*args):
    """stdout·stderr가 cp949인 파이프를 흉내 내 스크립트를 `__main__`으로 실행한다."""
    return subprocess.run([sys.executable, "-E", "-c", CP949_DRIVER, str(SCRIPT), *args],
                          capture_output=True, env=clean_env())


class Cp949ConsoleTest(unittest.TestCase):
    def test_simulation_really_produces_cp949_bytes(self):
        r = subprocess.run(
            [sys.executable, "-E", "-c",
             "import io, sys\n"
             "sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='cp949')\n"
             "print('한글')"],
            capture_output=True, env=clean_env())
        self.assertEqual(r.stdout.strip(), "한글".encode("cp949"))
        with self.assertRaises(UnicodeDecodeError):
            r.stdout.decode("utf-8")

    def test_help_is_utf8_under_cp949(self):
        r = run_cp949("--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout.decode("utf-8")
        self.assertIn("GDD 폴더 검사", out)
        for option in ("--impact", "--trace", "--json", "--rule-fields", "--require-tests"):
            self.assertIn(option, out)

    def test_report_is_utf8_under_cp949(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "L1-06a-combat.md").write_text(COMBAT, encoding="utf-8")
            r = run_cp949(tmp)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("오류 0건, 경고 0건: 통과", r.stdout.decode("utf-8"))
            (Path(tmp) / "L1-06b-ai.md").write_text("Unity를 쓴다. 우클릭.\n", encoding="utf-8")
            r = run_cp949(tmp)
            self.assertEqual(r.returncode, 1)
            self.assertIn("금지어 '우클릭'", r.stdout.decode("utf-8"))

    def test_error_messages_are_utf8_under_cp949(self):
        r = run_cp949(str(ROOT / "no-such-dir"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("폴더가 아닙니다", r.stderr.decode("utf-8"))
        r = run_cp949(str(ROOT), "--bogus")
        self.assertEqual(r.returncode, 1)
        self.assertIn("오류", r.stderr.decode("utf-8"))

    def test_json_keeps_korean_under_cp949(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "L1-06a-combat.md").write_text("참조 `RULE_COMBAT_099`\n", encoding="utf-8")
            r = run_cp949(tmp, "--json")
        self.assertEqual(r.returncode, 1)
        data = check_gdd.json.loads(r.stdout.decode("utf-8"))
        self.assertIn("정의 없음", data["errors"][0]["message"])

    def test_redirect_to_file_is_utf8_without_pythonioencoding(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "L1-06a-combat.md").write_text(COMBAT, encoding="utf-8")
            target = Path(tmp) / "out.txt"
            with open(target, "wb") as fh:
                r = subprocess.run([sys.executable, str(SCRIPT), tmp], stdout=fh,
                                   stderr=subprocess.STDOUT, env=clean_env())
            self.assertEqual(r.returncode, 0)
            self.assertIn("GDD 검사", target.read_bytes().decode("utf-8"))

    def test_configure_streams_switches_encoding(self):
        import io
        raw = io.BytesIO()
        fake = io.TextIOWrapper(raw, encoding="cp949")
        old = sys.stdout
        sys.stdout = fake
        try:
            check_gdd.configure_streams()
            print("한글")
            fake.flush()
        finally:
            sys.stdout = old
        self.assertEqual(fake.encoding, "utf-8")
        self.assertEqual(raw.getvalue().strip(), "한글".encode("utf-8"))


# ---------------------------------------------------------------- 2. 금지 동의어

GLOSSARY = """# L0-02 용어

| 영문 키 | 한글 | 금지 동의어 | 정의 파일 |
| --- | --- | --- | --- |
| `HP` | 체력 | Life, Health | L1-06a |
| `ATK` | 공격력 | Power / Damage | L1-06a |
| `DEF` | 방어력 | Armor·Shield | L1-06a |
| `TICK` | 틱 | frame, step | L1-03 |
| `FRAME` | 프레임 | tick(혼용 금지) | L1-03 |
| `ORE` | 광석 | resource(문장 중 허용), mineral | L1-06a |
| `GATE` | 문 | Moonvale 외 철자, door | L1-06e |
| `NONE` | 없음 | — | |
"""


def syn_run(text, *args, name="L1-06a-combat.md", glossary=GLOSSARY, **kw):
    return run_check({"L0-02-glossary-ids.md": glossary, name: text}, *args, **kw)


class SynonymTest(unittest.TestCase):
    def test_glossary_alone_passes(self):
        code, out = run_check({"L0-02-glossary-ids.md": GLOSSARY})
        self.assertEqual(code, 0, out)
        self.assertIn("금지 동의어: 용어표 1개", out)

    def test_forbidden_synonym_in_layer_file_fails(self):
        code, out = syn_run("상대의 Health가 0이면 끝난다.\n")
        self.assertEqual(code, 1)
        self.assertIn("Layer 0~1 금지 동의어", out)
        self.assertIn("L1-06a-combat.md:1  금지 동의어 'Health' → `HP`", out)

    def test_separators_comma_slash_and_middle_dot(self):
        text = "Life\nPower\nDamage\nArmor\nShield\nstep\n"
        code, out = syn_run(text)
        self.assertEqual(code, 1)
        for term, key in (("Life", "HP"), ("Power", "ATK"), ("Damage", "ATK"),
                          ("Armor", "DEF"), ("Shield", "DEF"), ("step", "TICK")):
            self.assertIn(f"금지 동의어 '{term}' → `{key}`", out)

    def test_term_table_itself_is_exempt_but_other_glossary_text_is_not(self):
        code, out = run_check({"L0-02-glossary-ids.md": GLOSSARY + "\n체력은 Health가 아니다.\n"})
        self.assertEqual(code, 1)
        self.assertEqual(out.count("금지 동의어 'Health'"), 1)
        self.assertIn("L0-02-glossary-ids.md:14", out)

    def test_evidence_line_marker_and_non_layer_files_are_exempt(self):
        text = ("- **근거**: 원본은 Health라고 부른다.\n"
                "Health 표기 <!-- check_gdd: ignore -->\n"
                "<!-- check_gdd: ignore-begin -->\nPower\n<!-- check_gdd: ignore-end -->\n")
        code, out = syn_run(text)
        self.assertEqual(code, 0, out)
        files = {"L0-02-glossary-ids.md": GLOSSARY, "README.md": "Health\n",
                 "psm/psm_pc.md": "Health\n", "L2-extra.md": "Health\n"}
        code, out = run_check(files)
        self.assertEqual(code, 0, out)

    def test_matching_is_case_insensitive_but_all_caps_identifiers_are_skipped(self):
        code, out = syn_run("health와 HEALTH 와 Healthy 와 Healthcare.\n")
        self.assertEqual(code, 1)
        self.assertIn("'health'", out)
        self.assertEqual(out.count("금지 동의어 '"), 1)  # HEALTH(식별자)·Healthy는 건너뜀

    def test_uppercase_term_matches_only_uppercase(self):
        glossary = ("| 영문 키 | 금지 동의어 |\n| --- | --- |\n| `DURABILITY` | HP |\n")
        code, out = syn_run("hp가 줄어든다.\n", glossary=glossary)
        self.assertEqual(code, 0, out)
        code, out = syn_run("HP가 줄어든다.\n", glossary=glossary)
        self.assertEqual(code, 1)
        self.assertIn("'HP' → `DURABILITY`", out)

    def test_names_and_paths_are_not_flagged(self):
        glossary = "| 영문 키 | 금지 동의어 |\n| --- | --- |\n| `ACTION` | input, key |\n"
        text = "자세한 것은 `L1-04-input-ui.md`와 docs/input/key.md, input.md를 본다. player_key도 있다.\n"
        code, out = syn_run(text, glossary=glossary)
        self.assertEqual(code, 0, out)
        code, out = syn_run("그냥 input을 받는다.\n", glossary=glossary)
        self.assertEqual(code, 1)

    def test_code_span_and_other_tables_are_checked(self):
        text = "- `health` 필드\n\n| 필드 | 뜻 |\n| --- | --- |\n| Armor | 방어 |\n"
        code, out = syn_run(text)
        self.assertEqual(code, 1)
        self.assertIn("'health'", out)
        self.assertIn("'Armor'", out)

    def test_conditional_synonym_is_one_warning_per_file_and_term(self):
        text = "resource가 많다.\n다른 resource.\n세 번째 Resource.\n"
        code, out = syn_run(text)
        self.assertEqual(code, 0, out)
        self.assertIn("[경고] Layer 0~1 금지 동의어 (1건)", out)
        self.assertIn("조건부 금지 동의어 'resource' → `ORE` 3줄(줄 1, 2, 3)", out)

    def test_note_that_repeats_the_ban_is_unconditional(self):
        code, out = syn_run("mineral\n")
        self.assertEqual(code, 1)
        glossary = GLOSSARY.replace("mineral", "stone(혼용 금지)")
        code, out = syn_run("stone\n", glossary=glossary)
        self.assertEqual(code, 1)
        self.assertIn("'stone' → `ORE`", out)

    def test_synonym_equal_to_another_key_is_dropped(self):
        code, out = syn_run("TICK마다 frame을 그린다. tick은 단위다.\n")
        self.assertEqual(code, 0, out)
        self.assertIn("키와 겹쳐 뺀 것 2개", out)

    def test_free_text_item_is_skipped_but_neighbours_still_checked(self):
        code, out = syn_run("Moonvale\n")
        self.assertEqual(code, 0, out)
        self.assertIn("해석하지 못해 건너뛴 것 1개", out)
        code, out = syn_run("door\n")
        self.assertEqual(code, 1)
        self.assertIn("'door' → `GATE`", out)

    def test_header_name_variants(self):
        for header in ("| 키 | 금지동의어 |", "| Key | Forbidden synonyms |", "| **영문 키** | **금지 용어** |"):
            glossary = f"{header}\n| --- | --- |\n| `HP` | Health |\n"
            code, out = syn_run("Health\n", glossary=glossary)
            self.assertEqual(code, 1, header)
            self.assertIn("→ `HP`", out)

    def test_hangul_synonym_and_unknown_headers(self):
        glossary = "| 영문 키 | 금지 동의어 |\n| --- | --- |\n| `HP` | 생명, 건강 |\n"
        code, out = syn_run("생명이 줄어든다.\n", glossary=glossary)
        self.assertEqual(code, 1)
        other = "| 이름 | 비고 |\n| --- | --- |\n| `HP` | Health |\n"
        code, out = syn_run("Health\n", glossary=other)
        self.assertEqual(code, 0, out)
        self.assertIn("용어표 없음", out)

    def test_skip_option_and_layer_pattern(self):
        code, out = syn_run("Health\n", "--skip", "synonym")
        self.assertEqual(code, 0, out)
        code, out = syn_run("Health\n", name="layer1_rules.md")
        self.assertEqual(code, 0, out)
        code, out = syn_run("Health\n", "--layer-pattern", r"^layer[01]", name="layer1_rules.md")
        self.assertEqual(code, 1)

    def test_json_item_carries_the_glossary_key(self):
        code, data = syn_run_json("Health\n")
        self.assertEqual(code, 1)
        item = data["errors"][0]
        self.assertEqual((item["check"], item["id"], item["file"], item["line"]),
                         ("synonym", "HP", "L1-06a-combat.md", 1))

    def test_parse_synonyms_unit(self):
        parse = check_gdd.parse_synonyms
        why, one = "낱말 하나가 아님", "한 글자라 다른 낱말 속에서도 걸림"
        self.assertEqual(parse("Life, Health"), ([("Life", False), ("Health", False)], []))
        self.assertEqual(parse("rand(식 안의 `rand`는 허용)"), ([("rand", True)], []))
        self.assertEqual(parse("tick(혼용 금지)"), ([("tick", False)], []))
        self.assertEqual(parse("pixel(문장 중), box(대화 상자와 혼동)"),
                         ([("pixel", True), ("box", True)], []))
        self.assertEqual(parse("Moonvale 외 철자"), ([], [("Moonvale 외 철자", why)]))
        self.assertEqual(parse("—"), ([], []))
        self.assertEqual(parse("  "), ([], []))
        self.assertEqual(parse("game time, a\\|b"), ([("game time", False)], [("a", one), ("b", one)]))
        self.assertEqual(parse("`game_time`, clock"), ([("game_time", False), ("clock", False)], []))
        self.assertEqual(parse("north/south 표기"), ([("north", False)], [("south 표기", why)]))


def syn_run_json(text, *args):
    return run_json({"L0-02-glossary-ids.md": GLOSSARY, "L1-06a-combat.md": text}, *args)


# ---------------------------------------------------------------- 3. 규칙 필수 항목

class RuleFieldsTest(unittest.TestCase):
    def test_complete_rule_passes(self):
        code, out = run_check({"L1-06a-combat.md": RULE_FULL}, strict=True)
        self.assertEqual(code, 0, out)

    def test_missing_fields_fail_and_name_them(self):
        doc = "### 1.1 `RULE_COMBAT_001` 피해\n\n- **규칙**: x\n- **근거**: PT-03\n"
        code, out = run_check({"L1-06a-combat.md": doc}, strict=True)
        self.assertEqual(code, 1)
        self.assertIn("[오류] 규칙 필수 항목 (1건)", out)
        self.assertIn("L1-06a-combat.md:1  RULE_COMBAT_001: 필수 항목 없음 (구현 단계, 상태)", out)
        code, out = run_check({"L1-06a-combat.md": "### `RULE_COMBAT_001` 피해\n"}, strict=True)
        self.assertIn("(근거, 구현 단계, 상태)", out)

    def test_label_forms(self):
        forms = (
            "- 근거: a\n- 구현 단계: R1\n- 상태: 확정\n",
            "**근거**: a\n\n**구현 단계**: R1\n\n**상태**: 확정\n",
            "- **근거:** a\n- **구현 단계:** R1\n- **상태:** 확정\n",
            "- **규칙**: x. 근거: a. **구현 단계**: R17. **상태**: 확정(설계).\n",
            "- 근거(원본): a · 구현 단계: R1 · 상태: 확정\n",
            "1. 근거: a\n2. 구현_단계: R1\n3. 상태: 확정\n",
            "- 구현단계: R1\n- 근거 : a\n- 상태：확정\n",
        )
        for body in forms:
            doc = "### 1.1 `RULE_COMBAT_001` 이름\n\n" + body
            code, out = run_check({"L1-06a-combat.md": doc}, strict=True)
            self.assertEqual(code, 0, body + out)

    def test_yaml_keys_and_english_aliases(self):
        doc = ("### 1.1 `RULE_COMBAT_001` 이름\n\n```yaml\nrule_id: RULE_COMBAT_001\n"
               "evidence: PT-03\nstage: R3\nstatus: 확정\n```\n")
        code, out = run_check({"L1-06a-combat.md": doc}, strict=True)
        self.assertEqual(code, 0, out)

    def test_yaml_only_rule_is_checked_inside_its_fence(self):
        ok = "```yaml\nrule_id: RULE_COMBAT_001\n근거: a\n구현 단계: R1\n상태: 확정\n```\n"
        code, out = run_check({"L1-06a-combat.md": ok}, strict=True)
        self.assertEqual(code, 0, out)
        bad = "```yaml\nrule_id: RULE_COMBAT_001\n근거: a\n```\n\n- 구현 단계: R1\n- 상태: 확정\n"
        code, out = run_check({"L1-06a-combat.md": bad}, strict=True)
        self.assertEqual(code, 1)
        self.assertIn("(구현 단계, 상태)", out)

    def test_two_column_table_form(self):
        doc = ("### 1.1 `RULE_COMBAT_001` 이름\n\n| 항목 | 내용 |\n| --- | --- |\n"
               "| **근거** | PT-03 |\n| 구현 단계 | R3 |\n| 상태 | 확정 |\n")
        code, out = run_check({"L1-06a-combat.md": doc}, strict=True)
        self.assertEqual(code, 0, out)

    def test_header_table_form_needs_two_field_columns(self):
        doc = ("### 1.1 `RULE_COMBAT_001` 이름\n\n| 근거 | 구현 단계 | 상태 |\n| --- | --- | --- |\n"
               "| PT-03 | R3 | 확정 |\n")
        code, out = run_check({"L1-06a-combat.md": doc}, strict=True)
        self.assertEqual(code, 0, out)
        # 근거 칸 하나뿐인 표(수용 테스트 표)나 FSM 표의 `상태`는 항목으로 치지 않는다.
        doc = ("### 1.1 `RULE_COMBAT_001` 이름\n\n| ID | 기대 | 근거 |\n| --- | --- | --- |\n"
               "| `TEST_COMBAT_001` | 7 | PT-03 |\n\n"
               "| 현재 상태 | 다음 상태 |\n| --- | --- |\n| A | B |\n\n| 상태 | 뜻 |\n| --- | --- |\n| A | B |\n")
        code, out = run_check({"L1-06a-combat.md": doc}, strict=True)
        self.assertEqual(code, 1)
        self.assertIn("(근거, 구현 단계, 상태)", out)

    def test_section_ends_at_next_heading_of_same_or_higher_level(self):
        doc = (RULE_FULL + "\n### 1.2 `RULE_COMBAT_002` 다음\n\n- **규칙**: y\n\n"
               "## 다른 절\n\n- 근거: a\n- 구현 단계: R1\n- 상태: 확정\n")
        code, out = run_check({"L1-06a-combat.md": doc}, strict=True)
        self.assertEqual(code, 1)
        self.assertIn("RULE_COMBAT_002: 필수 항목 없음 (근거, 구현 단계, 상태)", out)
        self.assertNotIn("RULE_COMBAT_001: 필수", out)

    def test_subheadings_belong_to_the_rule_but_a_nested_rule_does_not(self):
        doc = ("### 1.1 `RULE_COMBAT_001` 이름\n\n- 근거: a\n\n#### 식\n\n- 구현 단계: R1\n- 상태: 확정\n")
        code, out = run_check({"L1-06a-combat.md": doc}, strict=True)
        self.assertEqual(code, 0, out)
        nested = ("### 1.1 `RULE_COMBAT_001` 이름\n\n- 근거: a\n\n"
                  "#### 1.1.1 `RULE_COMBAT_002` 안쪽\n\n- 구현 단계: R1\n- 상태: 확정\n")
        code, out = run_check({"L1-06a-combat.md": nested}, strict=True)
        self.assertEqual(code, 1)
        self.assertIn("RULE_COMBAT_001: 필수 항목 없음 (구현 단계, 상태)", out)
        self.assertIn("RULE_COMBAT_002: 필수 항목 없음 (근거)", out)

    def test_fields_option_relaxes_and_extends(self):
        doc = "### 1.1 `RULE_COMBAT_001` 이름\n\n- 근거: a\n- 난수: 없음\n"
        code, out = run_check({"L1-06a-combat.md": doc}, "--rule-fields", "근거")
        self.assertEqual(code, 0, out)
        code, out = run_check({"L1-06a-combat.md": doc}, "--rule-fields", "근거,난수")
        self.assertEqual(code, 0, out)
        code, out = run_check({"L1-06a-combat.md": doc}, "--rule-fields", "근거,테스트")
        self.assertEqual(code, 1)
        self.assertIn("(테스트)", out)
        code, out = run_check({"L1-06a-combat.md": doc}, "--rule-fields", "")
        self.assertEqual(code, 0, out)

    def test_aliases_in_option(self):
        doc = "### 1.1 `RULE_COMBAT_001` 이름\n\n- 구현 단계: R1\n"
        code, out = run_check({"L1-06a-combat.md": doc}, "--rule-fields", "stage")
        self.assertEqual(code, 0, out)

    def test_ignore_marker_and_range_heading(self):
        code, out = run_check(
            {"L1-06a-combat.md": "### `RULE_COMBAT_001` 이름 <!-- check_gdd: ignore -->\n"}, strict=True)
        self.assertEqual(code, 0, out)
        doc = "### `RULE_COMBAT_001~003` 묶음\n\n- 근거: a\n"
        code, out = run_check({"L1-06a-combat.md": doc}, strict=True)
        self.assertEqual(code, 1)
        self.assertEqual(out.count("필수 항목 없음"), 1)
        self.assertIn("RULE_COMBAT_001 외 2개", out)

    def test_bullet_defined_rule(self):
        doc = "- **RULE_COMBAT_001**: 한 줄 규칙\n  - 근거: a\n  - 구현 단계: R1\n  - 상태: 확정\n"
        code, out = run_check({"L1-06a-combat.md": doc}, strict=True)
        self.assertEqual(code, 0, out)

    def test_skip_option_and_json_stats(self):
        doc = "### 1.1 `RULE_COMBAT_001` 이름\n"
        code, out = run_check({"L1-06a-combat.md": doc}, "--skip", "rule-fields", strict=True)
        self.assertEqual(code, 0, out)
        code, data = run_json({"L1-06a-combat.md": doc}, strict=True)
        self.assertEqual(data["stats"]["rule_fields_missing"], {"근거": 1, "구현 단계": 1, "상태": 1})
        self.assertEqual(data["errors"][0]["check"], "rule-fields")
        self.assertEqual(data["errors"][0]["id"], "RULE_COMBAT_001")


# ---------------------------------------------------------------- 4. 규칙↔테스트 연결표

TRACE_DOC = """# L1-06a

### 1.1 `RULE_COMBAT_001` 피해

- **근거**: PT-03
- **구현 단계**: R3
- **상태**: 확정

### 1.2 `RULE_COMBAT_002` 드롭

- **근거**: PT-05
- **구현 단계**: R4
- **상태**: 대기(`REG_U01`)

## 수용 테스트

| ID | 규칙 | 기대 |
| --- | --- | --- |
| `TEST_COMBAT_001` | `RULE_COMBAT_001` | 7 |
| `TEST_COMBAT_002` | `RULE_COMBAT_001~002` | 1 |
| `TEST_COMBAT_003` | 없음 | 3 |
"""


class TraceTest(unittest.TestCase):
    def trace(self, files, *args, **kw):
        if isinstance(files, str):
            files = {"L1-06a-combat.md": files}
        return run_json(files, "--trace", *args, **kw)

    def test_markdown_table_lists_tests_stage_and_status(self):
        code, out = run_check({"L1-06a-combat.md": TRACE_DOC}, "--trace")
        self.assertEqual(code, 0, out)
        self.assertIn("# RULE ↔ TEST 연결표", out)
        self.assertIn("| `RULE_COMBAT_001` | L1-06a-combat.md:3 | R3 | 확정 "
                      "| `TEST_COMBAT_001`, `TEST_COMBAT_002` |", out)
        self.assertIn("| `RULE_COMBAT_002` | L1-06a-combat.md:9 | R4 | 대기(REG_U01) "
                      "| `TEST_COMBAT_002` |", out)
        self.assertIn("## RULE을 참조하지 않는 TEST (1)", out)
        self.assertIn("- `TEST_COMBAT_003` (L1-06a-combat.md:21)", out)
        self.assertIn("## 테스트 없는 RULE (0)", out)

    def test_untested_rule_is_listed_separately(self):
        doc = TRACE_DOC + "\n### 1.3 `RULE_COMBAT_003` 새 규칙\n\n- 근거: a\n"
        code, out = run_check({"L1-06a-combat.md": doc}, "--trace")
        self.assertEqual(code, 0, out)
        self.assertIn("| `RULE_COMBAT_003` | L1-06a-combat.md:23 | - | - | **없음** |", out)
        self.assertIn("## 테스트 없는 RULE (1)", out)

    def test_json_trace(self):
        code, data = self.trace(TRACE_DOC)
        self.assertEqual(code, 0)
        self.assertEqual(set(data), {"rules", "rules_without_tests", "tests_without_rules", "stats"})
        first = data["rules"][0]
        self.assertEqual((first["id"], first["stage"], first["status"], first["tests"]),
                         ("RULE_COMBAT_001", "R3", "확정", ["TEST_COMBAT_001", "TEST_COMBAT_002"]))
        self.assertEqual(data["tests_without_rules"][0]["id"], "TEST_COMBAT_003")
        self.assertEqual(data["stats"], {"rules": 2, "tests": 3, "rules_without_tests": 0,
                                         "tests_without_rules": 1})

    def test_untested_rule_is_info_by_default_and_error_with_require_tests(self):
        doc = RULE_FULL
        code, out = run_check({"L1-06a-combat.md": doc}, strict=True)
        self.assertEqual(code, 0, out)
        self.assertIn("RULE 1개 중 테스트 없는 것 1개", out)
        self.assertIn("--require-tests", out)
        code, out = run_check({"L1-06a-combat.md": doc}, "--require-tests", strict=True)
        self.assertEqual(code, 1)
        self.assertIn("[오류] 규칙 테스트 연결(--require-tests) (1건)", out)
        self.assertIn("L1-06a-combat.md:1  RULE_COMBAT_001: 이 규칙을 참조하는 TEST 없음", out)
        code, data = run_json({"L1-06a-combat.md": doc}, "--require-tests", strict=True)
        self.assertEqual((data["errors"][0]["check"], data["errors"][0]["id"]),
                         ("trace", "RULE_COMBAT_001"))
        self.assertEqual(data["stats"]["rules_without_tests"], 1)

    def test_require_tests_passes_when_every_rule_has_a_test(self):
        doc = RULE_FULL + "\n| ID | 규칙 |\n| --- | --- |\n| `TEST_COMBAT_001` | `RULE_COMBAT_001` |\n"
        code, out = run_check({"L1-06a-combat.md": doc}, "--require-tests", strict=True)
        self.assertEqual(code, 0, out)

    def test_orphan_test_stays_info_even_with_require_tests(self):
        doc = RULE_FULL + "\n## 시나리오\n\n- **TEST_QA_901**: 스모크\n"
        code, data = run_json({"L1-06a-combat.md": doc, "L1-09-qa.md":
                               "| ID | 규칙 |\n| --- | --- |\n| `TEST_COMBAT_001` | `RULE_COMBAT_001` |\n"},
                              "--require-tests", strict=True)
        self.assertEqual(code, 0)
        self.assertEqual(data["stats"]["tests_without_rules"], 1)

    def test_test_heading_with_rule_in_parentheses_links(self):
        doc = RULE_FULL + "\n### TEST_COMBAT_001 — 피해 (RULE_COMBAT_001)\n\n| 입력 | 기대 |\n| --- | --- |\n| 10 | 7 |\n"
        code, data = self.trace(doc, strict=True)
        self.assertEqual(data["rules"][0]["tests"], ["TEST_COMBAT_001"])

    def test_rule_section_or_index_row_mentioning_a_test_links(self):
        doc = RULE_FULL + "- **검증**: `TEST_COMBAT_001`\n\n## 수용 테스트\n\n- **TEST_COMBAT_001**: 기대 7\n"
        code, data = self.trace(doc, strict=True)
        self.assertEqual(data["rules"][0]["tests"], ["TEST_COMBAT_001"])
        self.assertEqual(data["tests_without_rules"], [])
        doc = (RULE_FULL + "\n- **TEST_COMBAT_001**: 기대 7\n\n## 색인\n\n| 규칙 | 테스트 |\n| --- | --- |\n"
               "| `RULE_COMBAT_001` | `TEST_COMBAT_001` |\n")
        code, data = self.trace(doc, strict=True)
        self.assertEqual(data["rules"][0]["tests"], ["TEST_COMBAT_001"])

    def test_test_table_inside_the_rule_section_links(self):
        doc = RULE_FULL + "\n| ID | 기대 |\n| --- | --- |\n| `TEST_COMBAT_001` | 7 |\n"
        code, data = self.trace(doc, strict=True)
        self.assertEqual(data["rules"][0]["tests"], ["TEST_COMBAT_001"])

    def test_test_bullet_block_with_nested_rule_reference(self):
        doc = RULE_FULL + "\n## 시험\n\n- **TEST_COMBAT_001**: 기대 7\n  - 대상: `RULE_COMBAT_001`\n"
        code, data = self.trace(doc, strict=True)
        self.assertEqual(data["rules"][0]["tests"], ["TEST_COMBAT_001"])

    def test_undefined_rule_reference_does_not_create_a_row(self):
        doc = RULE_FULL + "\n## 시험\n\n| ID | 규칙 |\n| --- | --- |\n| `TEST_COMBAT_001` | `RULE_COMBAT_099` |\n"
        code, data = self.trace(doc, strict=True)
        self.assertEqual([r["id"] for r in data["rules"]], ["RULE_COMBAT_001"])
        self.assertEqual(data["rules"][0]["tests"], [])
        self.assertEqual(data["tests_without_rules"][0]["id"], "TEST_COMBAT_001")

    def test_ignored_lines_do_not_link(self):
        doc = RULE_FULL + ("\n## 시험\n\n| ID | 규칙 |\n| --- | --- |\n"
                           "| `TEST_COMBAT_001` | `RULE_COMBAT_001` | <!-- check_gdd: ignore --> |\n")
        code, data = self.trace(doc, strict=True)
        self.assertEqual(data["rules"][0]["tests"], [])

    def test_trace_mode_skips_other_checks_and_honours_require_tests(self):
        files = {"L1-06a-combat.md": RULE_FULL + "\n참조 `RULE_COMBAT_099`\nUnity\n"}
        code, out = run_check(files, "--trace", strict=True)
        self.assertEqual(code, 0, out)
        self.assertNotIn("금지어", out)
        code, out = run_check(files, "--trace", "--require-tests", strict=True)
        self.assertEqual(code, 1)

    def test_trace_and_impact_cannot_be_combined(self):
        code, out = run_check({"L1-06a-combat.md": RULE_FULL}, "--trace", "--impact", "DEC_D01")
        self.assertEqual(code, 1)

    def test_trace_works_when_prefix_option_omits_rule_and_test(self):
        code, out = run_check({"L1-06a-combat.md": TRACE_DOC}, "--prefixes", "DEC")
        self.assertEqual(code, 0, out)
        self.assertIn("RULE 2개 중 테스트 없는 것 0개", out)


# ---------------------------------------------------------------- 5. 결정 영향 조회

IMPACT_FILES = {
    "L0-01-charter.md": "# 헌장\n\n## 6. 설계 근거 로그\n\n| ID | 결정 |\n| --- | --- |\n| `DEC_D03` | 결정 |\n",
    "L1-06a-combat.md": ("### 1.1 `RULE_COMBAT_001` 피해\n\n- **근거**: `DEC_D03`\n\n"
                         "## 수용 테스트\n\n| ID | 규칙 | 기대 |\n| --- | --- | --- |\n"
                         "| `TEST_COMBAT_001` | `RULE_COMBAT_001` (`DEC_D03`) | 7 |\n\n"
                         "- **TEST_QA_901**: 스모크. 결정 `DEC_D03`을 따른다.\n  - 이어짐 `DEC_D03`\n"),
}


class ImpactTest(unittest.TestCase):
    def impact(self, ids, files=None, *args):
        return run_json(files or IMPACT_FILES, "--impact", ids, *args)

    def test_every_reference_with_owner_and_section(self):
        code, data = self.impact("DEC_D03")
        self.assertEqual(code, 0)
        item = data["ids"][0]
        self.assertEqual((item["id"], item["count"]), ("DEC_D03", 5))
        self.assertEqual(item["files"], ["L0-01-charter.md", "L1-06a-combat.md"])
        hits = {(h["file"], h["line"]): h for h in item["hits"]}
        definition = hits[("L0-01-charter.md", 7)]
        self.assertEqual((definition["kind"], definition["rule"], definition["test"], definition["section"]),
                         ("정의", None, None, "6. 설계 근거 로그"))
        in_rule = hits[("L1-06a-combat.md", 3)]
        self.assertEqual((in_rule["kind"], in_rule["rule"], in_rule["test"]),
                         ("참조", "RULE_COMBAT_001", None))
        self.assertEqual(in_rule["section"], "1.1 `RULE_COMBAT_001` 피해")
        in_test_row = hits[("L1-06a-combat.md", 9)]
        self.assertEqual((in_test_row["rule"], in_test_row["test"], in_test_row["section"]),
                         (None, "TEST_COMBAT_001", "수용 테스트"))
        self.assertIn("DEC_D03", in_test_row["text"])
        self.assertEqual(hits[("L1-06a-combat.md", 11)]["test"], "TEST_QA_901")
        self.assertEqual(hits[("L1-06a-combat.md", 12)]["test"], "TEST_QA_901")

    def test_markdown_output_and_several_ids(self):
        files = dict(IMPACT_FILES)
        files["L0-03-decision-register.md"] = "| ID | 분류 |\n| --- | --- |\n| `REG_U01` | U 대기 |\n"
        code, out = run_check(files, "--impact", "DEC_D03, `REG_U01`")
        self.assertEqual(code, 0, out)
        self.assertIn("# 결정 영향 조회: DEC_D03", out)
        self.assertIn("5곳(정의 1곳), 파일 2개: L0-01-charter.md, L1-06a-combat.md", out)
        self.assertIn("| L1-06a-combat.md:3 | 참조 | RULE_COMBAT_001 | - | 1.1 `RULE_COMBAT_001` 피해 |", out)
        self.assertIn("# 결정 영향 조회: REG_U01", out)
        self.assertIn("| L0-03-decision-register.md:3 | 정의 | - | - | - |", out)

    def test_unknown_id_exits_1(self):
        code, out = run_check(IMPACT_FILES, "--impact", "DEC_D99")
        self.assertEqual(code, 1)
        self.assertIn("참조 없음", out)

    def test_invalid_id_exits_1(self):
        for value in ("", "dec_d01", "DEC", "DEC D01"):
            code, out = run_check(IMPACT_FILES, "--impact", value)
            self.assertEqual(code, 1, value)

    def test_range_mentions_count(self):
        files = {"L0-01-charter.md": "결정 `DEC_D01`~`D05`은 확정이다.\n"}
        code, data = self.impact("DEC_D03", files)
        self.assertEqual(code, 0)
        self.assertEqual(data["ids"][0]["count"], 1)
        self.assertTrue(data["ids"][0]["hits"][0]["via_range"])
        code, out = run_check(files, "--impact", "DEC_D03")
        self.assertIn("| 참조(범위) |", out)
        code, data = self.impact("DEC_D01", files)
        self.assertFalse(data["ids"][0]["hits"][0]["via_range"])
        code, data = self.impact("DEC_D06", files)
        self.assertEqual(code, 1)

    def test_any_prefix_and_ignored_flag(self):
        files = {"L1-06a-combat.md": "### `RULE_COMBAT_001` x\n\n구 ID `RULE_COMBAT_001` <!-- check_gdd: ignore -->\n"}
        code, data = self.impact("RULE_COMBAT_001", files)
        self.assertEqual(code, 0)
        hits = data["ids"][0]["hits"]
        self.assertEqual([h["kind"] for h in hits], ["정의", "참조"])
        self.assertEqual([h["ignored"] for h in hits], [False, True])

    def test_standalone_mode_ignores_other_findings(self):
        files = dict(IMPACT_FILES)
        files["L1-09-qa.md"] = "Unity `RULE_COMBAT_404` `DEC_D03`\n"
        code, out = run_check(files, "--impact", "DEC_D03")
        self.assertEqual(code, 0, out)
        self.assertNotIn("금지어", out)

    def test_backslash_pipe_in_table_cell_is_not_double_escaped(self):
        files = {"L0-02-glossary-ids.md": "| `DEC_` | `DEC_{P\\|G\\|U}{NN}` | `DEC_D01` |\n"}
        code, out = run_check(files, "--impact", "DEC_D01")
        self.assertEqual(code, 0, out)
        self.assertIn("`DEC_{P\\|G\\|U}{NN}`", out)
        self.assertNotIn("\\\\|", out)


# ---------------------------------------------------------------- 6. 상수 값 불일치

CONST_TABLE = """## 상수

| 상수 | 값 | 단위 | 뜻 |
| --- | --- | --- | --- |
| `CONST_TICK_MS` | 50 | ms | 틱 길이 |
| `CONST_MAP_W` | 25,600 | px | 맵 너비 |
"""


class ConstTest(unittest.TestCase):
    def check(self, text, *args, name="L1-03-world.md", **kw):
        return run_check({name: text}, *args, **kw)

    def test_registered_and_referenced_constants_pass(self):
        code, out = self.check(CONST_TABLE + "\n본문은 `CONST_TICK_MS`와 `CONST_MAP_W`를 쓴다.\n")
        self.assertEqual(code, 0, out)
        self.assertIn("상수 CONST_: 등록 2개, 참조 4곳", out)

    def test_no_registration_is_reported_as_none(self):
        code, out = self.check("본문.\n")
        self.assertEqual(code, 0, out)
        self.assertIn("상수 CONST_: 등록 없음", out)

    def test_undefined_constant_reference_fails(self):
        code, out = self.check(CONST_TABLE + "\n`CONST_SWING_BUFFER`를 쓴다.\n")
        self.assertEqual(code, 1)
        self.assertIn("CONST_SWING_BUFFER 정의 없음", out)

    def test_same_name_different_value_fails(self):
        second_table = "| 상수 | 값 | 단위 |\n| --- | --- | --- |\n| `CONST_TICK_MS` | 40 | ms |\n"
        for extra in ("`CONST_TICK_MS` = 40 ms이다.\n",
                      "`CONST_TICK_MS` = `40`\n",
                      "CONST_TICK_MS = 40\n",
                      second_table):
            text = CONST_TABLE + "\n" + extra
            code, out = self.check(text)
            self.assertEqual(code, 1, extra + out)
            self.assertIn("[오류] 상수 값 불일치 (1건)", out)
            self.assertIn("CONST_TICK_MS 값이 서로 다름", out)
            self.assertIn("50 ms (L1-03-world.md:5)", out)

    def test_conflict_across_files_names_both_spots(self):
        code, out = run_check({"L1-03-world.md": CONST_TABLE,
                               "L1-06a-combat.md": "`CONST_TICK_MS` = 25 ms\n"})
        self.assertEqual(code, 1)
        self.assertIn("50 ms (L1-03-world.md:5) ≠ 25 ms (L1-06a-combat.md:1)", out)

    def test_same_value_restated_passes_in_any_notation(self):
        text = (CONST_TABLE + "\n`CONST_TICK_MS` = 50 ms, 다시 `CONST_TICK_MS` = `50`.\n"
                "`CONST_MAP_W` = 25600 px, `CONST_MAP_W` = 25,600px, CONST_MAP_W = 25_600 px\n")
        code, out = self.check(text)
        self.assertEqual(code, 0, out)

    def test_decimal_values_compare_numerically(self):
        text = ("| 상수 | 값 |\n| --- | --- |\n| `CONST_RATE_A` | 0.50 |\n\n"
                "`CONST_RATE_A` = 0.5\n")
        code, out = self.check(text)
        self.assertEqual(code, 0, out)
        code, out = self.check(text + "`CONST_RATE_A` = 0.55\n")
        self.assertEqual(code, 1)

    def test_unit_mismatch_is_a_conflict_but_missing_unit_is_not(self):
        code, out = self.check(CONST_TABLE + "\n`CONST_TICK_MS` = 50 s\n")
        self.assertEqual(code, 1)
        self.assertIn("50 ms", out)
        code, out = self.check(CONST_TABLE + "\n`CONST_TICK_MS` = 50\n")
        self.assertEqual(code, 0, out)

    def test_text_values_and_value_header_variants(self):
        text = "| Name | Value |\n| --- | --- |\n| `CONST_MODE_Z` | `hard` |\n\n`CONST_MODE_Z` = `Hard`\n"
        code, out = self.check(text)
        self.assertEqual(code, 0, out)
        code, out = self.check(text + "`CONST_MODE_Z` = easy\n")
        self.assertEqual(code, 1)

    def test_headerless_value_uses_second_cell(self):
        text = ("| 이름 | 설정 | 단위 |\n| --- | --- | --- |\n| `CONST_AAA_B` | 40 | ms |\n\n"
                "| 이름 | 설정 | 단위 |\n| --- | --- | --- |\n| `CONST_AAA_B` | 41 | ms |\n")
        code, out = self.check(text)
        self.assertEqual(code, 1)
        self.assertIn("40 ms", out)
        self.assertIn("41 ms", out)

    def test_table_row_without_a_value_defines_but_does_not_conflict(self):
        text = ("| 이름 | 뜻 |\n| --- | --- |\n| `CONST_AAA_B` | 시뮬레이션 틱 길이 |\n\n"
                "`CONST_AAA_B` = 40 ms\n")
        code, out = self.check(text)
        self.assertEqual(code, 0, out)

    def test_comparisons_fences_and_placeholders_are_not_definitions(self):
        text = (CONST_TABLE + "\n`CONST_TICK_MS` == 40, `CONST_TICK_MS` <= 60, `CONST_TICK_MS` >= 10\n"
                "```text\nCONST_TICK_MS = 99\n```\n"
                "형식은 `CONST_{NAME}`, `CONST_X`, `CONST_`.\n")
        code, out = self.check(text)
        self.assertEqual(code, 0, out)

    def test_ignore_marker_skips_a_definition(self):
        text = CONST_TABLE + "\n옛 값 `CONST_TICK_MS` = 40 ms <!-- check_gdd: ignore -->\n"
        code, out = self.check(text)
        self.assertEqual(code, 0, out)

    def test_skip_const_and_prefix_options(self):
        text = CONST_TABLE + "\n`CONST_TICK_MS` = 40 ms\n`CONST_NOPE_Z`\n"
        code, out = self.check(text, "--skip", "const")
        self.assertEqual(code, 1)  # CONST_NOPE_Z 미정의는 남는다
        self.assertNotIn("값이 서로 다름", out)
        code, out = self.check(text, "--prefixes", "RULE,TEST")
        self.assertEqual(code, 1)
        self.assertIn("값이 서로 다름", out)
        self.assertNotIn("CONST_NOPE_Z 정의 없음", out)

    def test_json_item(self):
        code, data = run_json({"L1-03-world.md": CONST_TABLE + "\n`CONST_TICK_MS` = 40 ms\n"})
        item = data["errors"][0]
        self.assertEqual((item["check"], item["id"], item["file"], item["line"]),
                         ("const-conflict", "CONST_TICK_MS", "L1-03-world.md", 5))
        self.assertEqual(data["stats"]["constants"], 2)


# ---------------------------------------------------------------- 7. 범위 ID

class RangeTest(unittest.TestCase):
    def setUp(self):
        self.matcher = check_gdd.IdMatcher(("RULE", "TEST", "DEC", "REG", "ACT"))

    def expand(self, line):
        tokens, notes = self.matcher.scan(line)
        return tokens, notes

    def test_separators(self):
        for sep in ("~", "～", "–", "—", "..", "...", "…"):
            tokens, notes = self.expand(f"`TEST_X_001`{sep}`003` 참조")
            self.assertEqual(tokens, ["TEST_X_001", "TEST_X_002", "TEST_X_003"], sep)
        tokens, _ = self.expand("RULE_X_901–905, TEST_X_001..010")
        self.assertEqual(len(tokens), 15)
        self.assertEqual(tokens[4], "RULE_X_905")
        self.assertEqual(tokens[-1], "TEST_X_010")

    def test_end_forms(self):
        self.assertEqual(self.expand("`DEC_D01`~`D03`")[0], ["DEC_D01", "DEC_D02", "DEC_D03"])
        self.assertEqual(self.expand("DEC_G01~G02")[0], ["DEC_G01", "DEC_G02"])
        self.assertEqual(self.expand("`ACT_QUICKSLOT_1`…`_3`")[0],
                         ["ACT_QUICKSLOT_1", "ACT_QUICKSLOT_2", "ACT_QUICKSLOT_3"])
        self.assertEqual(self.expand("`ACT_QUICKSLOT_1`…`ACT_QUICKSLOT_3`")[0],
                         ["ACT_QUICKSLOT_1", "ACT_QUICKSLOT_2", "ACT_QUICKSLOT_3"])
        self.assertEqual(self.expand("**RULE_X_001**~**003**")[0][-1], "RULE_X_003")
        self.assertEqual(self.expand("REG_U01~U02")[0], ["REG_U01", "REG_U02"])

    def test_not_a_range(self):
        for line in ("~~RULE_X_001~~ 취소", "RULE_X_001 ~ 5 TICK", "RULE_X_001~", "RULE_X_001~TICK3",
                     "RULE_X_001~X_003", "DEC_D01~E05", "RULE_X_001·002"):
            tokens, notes = self.expand(line)
            self.assertEqual(tokens, ["DEC_D01"] if line.startswith("DEC") else ["RULE_X_001"], line)
            self.assertEqual(notes, [], line)

    def test_zero_padding_follows_the_start_number(self):
        self.assertEqual(self.expand("TEST_X_008~011")[0],
                         ["TEST_X_008", "TEST_X_009", "TEST_X_010", "TEST_X_011"])
        self.assertEqual(self.expand("TEST_X_8~11")[0], ["TEST_X_8", "TEST_X_9", "TEST_X_10", "TEST_X_11"])
        self.assertEqual(self.expand("RULE_X_099~101")[0], ["RULE_X_099", "RULE_X_100", "RULE_X_101"])
        self.assertEqual(self.expand("TEST_X_001~23")[0][-1], "TEST_X_023")

    def test_size_limit(self):
        tokens, notes = self.expand("TEST_X_001~500")
        self.assertEqual((len(tokens), notes), (500, []))
        tokens, notes = self.expand("TEST_X_001~501")
        self.assertEqual(tokens, ["TEST_X_001"])
        self.assertEqual((notes[0].kind, notes[0].count), ("large", 501))

    def test_reverse_range_is_a_warning(self):
        tokens, notes = self.expand("RULE_X_010~003")
        self.assertEqual(tokens, ["RULE_X_010"])
        self.assertEqual(notes[0].kind, "reverse")

    def test_single_element_range(self):
        self.assertEqual(self.expand("TEST_X_003~003")[0], ["TEST_X_003"])

    def test_range_reference_is_checked_for_every_member(self):
        defs = ("| ID | 뜻 |\n| --- | --- |\n| `TEST_COMBAT_001` | a |\n| `TEST_COMBAT_003` | c |\n")
        code, out = run_check({"L1-09-qa.md": defs + "\n색인: `TEST_COMBAT_001`~`004`\n"})
        self.assertEqual(code, 1)
        self.assertIn("TEST_COMBAT_002 정의 없음", out)
        self.assertIn("TEST_COMBAT_004 정의 없음", out)
        self.assertNotIn("TEST_COMBAT_003 정의 없음", out)
        self.assertNotIn("TEST_COMBAT_001 정의 없음", out)

    def test_definition_positions_expand(self):
        doc = ("### 1.1 `RULE_COMBAT_001~003` 묶음\n\n"
               "- **TEST_QA_901~902 (스모크)**: 시나리오\n\n"
               "| ID | 뜻 |\n| --- | --- |\n| `TEST_COMBAT_001`~`003` | 셋 |\n\n"
               "참조: RULE_COMBAT_002 RULE_COMBAT_003 TEST_QA_902 TEST_COMBAT_002\n")
        code, out = run_check({"L1-06a-combat.md": doc})
        self.assertEqual(code, 0, out)
        self.assertIn("RULE 3, TEST 5", out)

    def test_overlapping_range_definitions_are_duplicates(self):
        doc = "### `RULE_COMBAT_001~003` 가\n\n### `RULE_COMBAT_003~004` 나\n"
        code, out = run_check({"L1-06a-combat.md": doc})
        self.assertEqual(code, 1)
        self.assertIn("RULE_COMBAT_003 정의 2곳", out)
        self.assertNotIn("RULE_COMBAT_001 정의 2곳", out)

    def test_oversized_range_warns_but_does_not_fail(self):
        doc = "### `TEST_COMBAT_001` 첫\n\n참조 `TEST_COMBAT_001~900`\n"
        code, out = run_check({"L1-06a-combat.md": doc})
        self.assertEqual(code, 0, out)
        self.assertIn("[경고] ID 범위 표기 (1건)", out)
        self.assertIn("L1-06a-combat.md:3", out)
        self.assertIn("900개라 펼치지 않음", out)

    def test_reverse_range_warns_but_does_not_fail(self):
        doc = "### `RULE_COMBAT_010` 첫\n\n색인 RULE_COMBAT_010~003\n"
        code, out = run_check({"L1-06a-combat.md": doc})
        self.assertEqual(code, 0, out)
        self.assertIn("끝 번호가 시작보다 작아", out)

    def test_range_in_ignored_line_is_skipped_and_skip_option_hides_warning(self):
        doc = "### `TEST_COMBAT_001` 첫\n\n옛 `TEST_COMBAT_001~009` <!-- check_gdd: ignore -->\n"
        code, out = run_check({"L1-06a-combat.md": doc})
        self.assertEqual(code, 0, out)
        self.assertNotIn("ID 범위 표기", out)
        doc = "### `TEST_COMBAT_001` 첫\n\n참조 `TEST_COMBAT_001~900`\n"
        code, out = run_check({"L1-06a-combat.md": doc}, "--skip", "range")
        self.assertNotIn("ID 범위 표기", out)

    def test_range_warning_json_item(self):
        doc = "### `TEST_COMBAT_001` 첫\n\n참조 `TEST_COMBAT_001~900`\n"
        code, data = run_json({"L1-06a-combat.md": doc})
        item = data["warnings"][0]
        self.assertEqual((item["check"], item["id"], item["line"]), ("range", "TEST_COMBAT_001", 3))


# ---------------------------------------------------------------- 8. JSON 출력과 CI 예시

class JsonOutputTest(unittest.TestCase):
    def test_pass_has_exact_top_level_keys_and_stats(self):
        code, data = run_json({"L1-06a-combat.md": COMBAT})
        self.assertEqual(code, 0)
        self.assertEqual(set(data), {"errors", "warnings", "stats"})
        self.assertEqual(data["errors"], [])
        stats = data["stats"]
        self.assertEqual((stats["files"], stats["layer_files"], stats["errors"], stats["warnings"]),
                         (1, 1, 0, 0))
        self.assertEqual(stats["result"], "pass")
        self.assertEqual(stats["ids"], {"RULE": 1, "TEST": 1, "DEC": 0, "REG": 0, "CONST": 0})
        for key in ("rules", "tests", "rules_without_tests", "tests_without_rules", "constants",
                    "synonym_terms", "rule_fields_missing", "u_items", "u_pending"):
            self.assertIn(key, stats)

    def test_every_item_has_the_five_keys_and_exit_code_is_unchanged(self):
        files = {"L1-06a-combat.md": "참조 `RULE_COMBAT_099`\nUnity를 쓴다\n\n| a | b |\n| --- | --- |\n| 1 |\n",
                 "L0-03-decision-register.md": "| ID | 분류 |\n| --- | --- |\n| `REG_U01` | U 대기 |\n"}
        code, data = run_json(files)
        self.assertEqual(code, 1)
        self.assertEqual(data["stats"]["result"], "fail")
        self.assertEqual({e["check"] for e in data["errors"]}, {"id-undefined", "deny", "table"})
        for item in data["errors"] + data["warnings"]:
            self.assertEqual(set(item), {"check", "file", "line", "message", "id"})
            self.assertIsInstance(item["line"], int)
        undefined = next(e for e in data["errors"] if e["check"] == "id-undefined")
        self.assertEqual((undefined["id"], undefined["file"], undefined["line"]),
                         ("RULE_COMBAT_099", "L1-06a-combat.md", 1))
        self.assertIsNone(next(e for e in data["errors"] if e["check"] == "deny")["id"])
        self.assertEqual(data["stats"]["errors"], len(data["errors"]))
        warning = data["warnings"][0]
        self.assertEqual((warning["check"], warning["line"], warning["file"]),
                         ("register", 0, "L0-03-decision-register.md"))
        text_code, _ = run_check(files)
        self.assertEqual(text_code, code)

    def test_warnings_only_exits_0(self):
        rows = "| ID | 분류 |\n| --- | --- |\n| `REG_U01` | U 대기 |\n"
        code, data = run_json({"L0-03-decision-register.md": rows})
        self.assertEqual(code, 0)
        self.assertEqual((len(data["errors"]), len(data["warnings"])), (0, 1))
        code, data = run_json({"L0-03-decision-register.md": rows}, "--final")
        self.assertEqual(code, 1)
        self.assertEqual(data["errors"][0]["check"], "register")

    def test_json_is_not_limited_to_twenty_items(self):
        doc = "\n".join(f"참조 `RULE_COMBAT_{n:03d}`" for n in range(1, 31)) + "\n"
        code, data = run_json({"L1-06a-combat.md": doc})
        self.assertEqual(len(data["errors"]), 30)

    def test_duplicate_item_carries_the_id(self):
        files = {"L1-06a-combat.md": COMBAT, "L1-06b-ai.md": "### 2.1 `RULE_COMBAT_001` 다른\n"}
        code, data = run_json(files)
        dup = next(e for e in data["errors"] if e["check"] == "id-duplicate")
        self.assertEqual(dup["id"], "RULE_COMBAT_001")

    def test_only_json_is_printed(self):
        code, out = run_check({"L1-06a-combat.md": COMBAT}, "--json")
        self.assertTrue(out.lstrip().startswith("{"))
        self.assertNotIn("GDD 검사:", out)

    def test_cli_json_is_utf8_and_keeps_hangul(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "L1-06a-combat.md").write_text("참조 `RULE_COMBAT_099`\n", encoding="utf-8")
            r = subprocess.run([sys.executable, str(SCRIPT), tmp, "--json"], capture_output=True,
                               env=clean_env())
        self.assertEqual(r.returncode, 1)
        data = check_gdd.json.loads(r.stdout.decode("utf-8"))
        self.assertIn("정의 없음", data["errors"][0]["message"])

    def test_unknown_skip_value_exits_1(self):
        code, _ = run_check({"L1-06a-combat.md": COMBAT}, "--skip", "nope")
        self.assertEqual(code, 1)


CI_DOC = ROOT / "references" / "ci.md"


class CiExampleTest(unittest.TestCase):
    def blocks(self, lang):
        text = CI_DOC.read_text(encoding="utf-8")
        return re.findall(rf"```{lang}\n(.*?)```", text, re.S)

    def test_ci_doc_has_hook_and_workflow_examples(self):
        text = CI_DOC.read_text(encoding="utf-8")
        for needle in ("pre-commit", "actions/checkout", "check_gdd.py", "--json", "--final",
                       "--require-tests", "::error"):
            self.assertIn(needle, text)
        self.assertTrue(self.blocks("yaml"))
        self.assertTrue(self.blocks("bash"))

    def test_annotation_script_turns_json_into_workflow_commands(self):
        scripts = [b for b in self.blocks("python") if "json.load" in b]
        self.assertEqual(len(scripts), 1)
        files = {"L1-06a-combat.md": "참조 `RULE_COMBAT_099`\n",
                 "L0-03-decision-register.md": "| ID | 분류 |\n| --- | --- |\n| `REG_U01` | U 대기 |\n"}
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                (Path(tmp) / name).write_text(text, encoding="utf-8")
            checked = subprocess.run([sys.executable, str(SCRIPT), tmp, "--json"],
                                     capture_output=True, env=clean_env())
            env = dict(clean_env(), GDD_DIR="docs/gdd/")
            # cp949 입출력 환경에서도 한글이 살아야 한다(스크립트가 UTF-8로 재설정한다)
            annotated = subprocess.run([sys.executable, "-E", "-c", scripts[0]], input=checked.stdout,
                                       capture_output=True, env=env)
        self.assertEqual(annotated.returncode, 0, annotated.stderr)
        out = annotated.stdout.decode("utf-8")
        self.assertIn("::error file=docs/gdd/L1-06a-combat.md,line=1,title=id-undefined::", out)
        self.assertIn("RULE_COMBAT_099 정의 없음", out)
        self.assertIn("::warning file=docs/gdd/L0-03-decision-register.md,title=register::", out)
        self.assertIn("GDD 검사: 오류 1건, 경고 1건", out)

    def test_hook_script_checks_the_staged_snapshot(self):
        hooks = [b for b in self.blocks("bash") if "check_gdd.py" in b and "git " in b]
        self.assertEqual(len(hooks), 1)
        for needle in ("git checkout-index", "--require-tests", "set -euo pipefail", "mktemp"):
            self.assertIn(needle, hooks[0])


if __name__ == "__main__":
    unittest.main()
