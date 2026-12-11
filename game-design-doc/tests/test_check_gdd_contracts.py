"""빠지기 쉬운 계약 절 검사(경고) 테스트.

표현·입력 파일이 있으면 그리기 층 순서, 애니메이션 상태와 그림 그룹, 효과 소유권, 에셋 기준점,
상호작용 피드백, 입력 중재 절이 Layer 0~1 어딘가에 있는지 본다. 없으면 경고만 내고 종료 코드는 그대로다.
"""

import unittest

from test_check_gdd import COMBAT, extract_skeleton_files, run_check, run_json

PRESENTATION_FULL = """# L1-08 표현

## 1. 그리기 층 순서

| 층 | 그리는 것 |
| --- | --- |
| 1 | 바닥 |

## 2. 애니메이션 상태와 그림 그룹

## 3. 효과 소유권

## 4. 에셋 규약
"""

INPUT_FULL = """# L1-04 입력

## 1. 입력 영역과 중재

## 2. 상호작용 피드백
"""

GROUP = "[경고] 빠지기 쉬운 계약 절"


def contract_warnings(data):
    return [w for w in data["warnings"] if w["check"] == "contracts"]


class ContractTriggerTest(unittest.TestCase):
    def test_no_role_file_means_no_check(self):
        code, out = run_check({"L1-06a-combat.md": COMBAT})
        self.assertEqual(code, 0, out)
        self.assertNotIn(GROUP, out)
        self.assertIn("계약 절: 표현·입력·아이템 파일 없음 (검사 생략)", out)

    def test_bare_presentation_file_warns_four_times_but_passes(self):
        code, data = run_json({"L1-08-presentation-audio.md": "# L1-08 표현\n\n소리만 적었다.\n"})
        self.assertEqual(code, 0)
        warns = contract_warnings(data)
        self.assertEqual(len(warns), 4)
        self.assertEqual({w["file"] for w in warns}, {"L1-08-presentation-audio.md"})
        self.assertEqual({w["line"] for w in warns}, {0})
        self.assertIsNone(warns[0]["id"])
        joined = " ".join(w["message"] for w in warns)
        for title in ("그리기 층 순서", "애니메이션 상태와 그림 그룹", "효과 소유권", "에셋 기준점"):
            self.assertIn(title, joined)
        self.assertEqual(data["stats"]["contracts_missing"], 4)

    def test_bare_input_file_warns_for_feedback_and_arbitration(self):
        code, out = run_check({"L1-04-input-ui.md": "# L1-04 입력\n\n## 1. 논리 액션\n"})
        self.assertEqual(code, 0, out)
        self.assertIn(f"{GROUP} (2건)", out)
        self.assertIn("상호작용 피드백", out)
        self.assertIn("입력 중재", out)
        self.assertIn("계약 절: 2개 중 없는 것 2개", out)

    def test_full_sections_pass_without_warning(self):
        code, data = run_json({"L1-08-presentation-audio.md": PRESENTATION_FULL,
                               "L1-04-input-ui.md": INPUT_FULL})
        self.assertEqual(code, 0)
        self.assertEqual(contract_warnings(data), [])
        self.assertEqual(data["stats"]["contracts_missing"], 0)

    def test_warning_never_changes_exit_code_even_with_final(self):
        code, _ = run_check({"L1-08-presentation-audio.md": "# 표현\n"}, "--final")
        self.assertEqual(code, 0)

    def test_item_file_needs_pick_and_place_section(self):
        bare = "# L1-06d 아이템\n\n## 1. 줍기\n"
        code, data = run_json({"L1-06d-items-shop.md": bare})
        self.assertEqual(code, 0)
        warns = contract_warnings(data)
        self.assertEqual(len(warns), 1)
        self.assertIn("물건 집기·놓기", warns[0]["message"])
        self.assertIn("커서에 붙는 그림", warns[0]["message"])
        full = bare + "\n## 2. 가방 집기·놓기\n"
        code, data = run_json({"L1-06d-items-shop.md": full})
        self.assertEqual(contract_warnings(data), [])
        code, data = run_json({"L1-06d-inventory.md": "# 가방\n\n## 드래그와 놓기 실패 반응\n"})
        self.assertEqual(contract_warnings(data), [])


class ContractLabelTest(unittest.TestCase):
    def test_section_in_another_layer_file_counts(self):
        fog = "# L1-06e 안개\n\n### 3.8 `RULE_FOG_008` 밝기와 월드 그리기 순서\n"
        code, data = run_json({"L1-08-presentation.md": "# 표현\n", "L1-06e-fog.md": fog})
        titles = " ".join(w["message"] for w in contract_warnings(data))
        self.assertNotIn("그리기 층 순서", titles)
        self.assertIn("효과 소유권", titles)

    def test_bold_item_label_and_table_header_count(self):
        doc = ("# 표현\n\n- **그리기 순서**: 층 번호가 순서를 정한다.\n"
               "1. **타격 이펙트**: 근접 명중은 소리만 낸다.\n\n"
               "| 상태 | 그림 그룹 | 프레임 수 |\n| --- | --- | --- |\n| 대기 | 0 | 4 |\n\n"
               "## 기준점(피벗)\n")
        code, data = run_json({"L1-08-presentation.md": doc})
        self.assertEqual(contract_warnings(data), [])

    def test_not_applicable_section_counts(self):
        doc = PRESENTATION_FULL.replace("## 3. 효과 소유권", "## 3. 효과 소유권 (해당 없음: 효과가 없다)")
        code, data = run_json({"L1-08-presentation.md": doc})
        self.assertEqual(contract_warnings(data), [])

    def test_layer2_and_readme_do_not_count(self):
        psm = "# PSM\n\n## 그리기 층 순서 매핑\n"
        code, data = run_json({"L1-08-presentation.md": "# 표현\n", "psm/psm_pc.md": psm,
                               "README.md": "## 그리기 층 순서\n"})
        titles = " ".join(w["message"] for w in contract_warnings(data))
        self.assertIn("그리기 층 순서", titles)

    def test_code_fence_and_ignore_lines_do_not_count(self):
        doc = ("# 표현\n\n```markdown\n## 그리기 층 순서\n```\n\n"
               "## 효과 소유권 <!-- check_gdd: ignore -->\n")
        code, data = run_json({"L1-08-presentation.md": doc})
        titles = " ".join(w["message"] for w in contract_warnings(data))
        self.assertIn("그리기 층 순서", titles)
        self.assertIn("효과 소유권", titles)

    def test_body_text_alone_does_not_count(self):
        doc = "# 표현\n\n효과는 그리기 층 순서를 따른다는 문장만 있다.\n"
        code, data = run_json({"L1-08-presentation.md": doc})
        titles = " ".join(w["message"] for w in contract_warnings(data))
        self.assertIn("그리기 층 순서", titles)

    def test_english_labels_count(self):
        doc = "# Presentation\n\n## Draw order\n\n## Animation states\n\n## Effects\n\n## Asset pivots\n"
        code, data = run_json({"L1-08-presentation.md": doc})
        self.assertEqual(contract_warnings(data), [])


class ContractOptionTest(unittest.TestCase):
    def test_skip_option_hides_the_check(self):
        code, out = run_check({"L1-08-presentation.md": "# 표현\n"}, "--skip", "contracts")
        self.assertEqual(code, 0, out)
        self.assertNotIn(GROUP, out)
        self.assertNotIn("계약 절:", out)

    def test_custom_layer_pattern_selects_role_files(self):
        files = {"layer1_presentation.md": "# 표현\n"}
        code, data = run_json(files)
        self.assertEqual(contract_warnings(data), [])
        code, data = run_json(files, "--layer-pattern", r"^layer[01]")
        self.assertEqual(len(contract_warnings(data)), 4)


class ContractSkeletonTest(unittest.TestCase):
    def test_skeleton_has_every_contract_section(self):
        code, out = run_check(extract_skeleton_files(), strict=True)
        self.assertEqual(code, 0, out)
        self.assertNotIn(GROUP, out)
        self.assertIn("계약 절: 11개 중 없는 것 0개", out)

    def test_removing_a_skeleton_section_warns(self):
        files = extract_skeleton_files()
        media = files["L1-08-presentation-audio.md"]
        self.assertIn("그리기 층", media)
        files["L1-08-presentation-audio.md"] = media.replace("그리기 층", "화면 구성")
        code, out = run_check(files, strict=True)
        self.assertEqual(code, 0, out)
        self.assertIn(GROUP, out)
        self.assertIn("그리기 층 순서", out)


if __name__ == "__main__":
    unittest.main()
