"""여러 장르·언어·규모의 문서에서 조용한 통과와 오탐을 막는 테스트.

검사 대상 0개 · 미결정 낱말 · 자리표시 · 상수 값 읽기 · 상태 값 · 금지어 문맥 · 링크
· `--scale` · `--exclude` · 모듈 표와 계약 · 가설 상태
"""

import unittest

from test_check_gdd import COMBAT, check_gdd, run_check, run_json


def checks(items, name):
    return [i for i in items if i["check"] == name]


def rule(status="확정", evidence="DEC_P01", extra=""):
    return ("### 1.1 `RULE_RUN_001` 달리기\n\n- **규칙**: x\n"
            f"- **근거**: {evidence}\n- **구현 단계**: R1\n- **상태**: {status}\n{extra}")


DEC = "\n| ID | 결정 | 상태 |\n| --- | --- | --- |\n| `DEC_P01` | x | 확정 |\n"


# ---------------------------------------------------------------- 조용한 통과

class TargetTest(unittest.TestCase):
    def test_no_layer_file_warns_and_fails_final(self):
        files = {"GDD.md": "# 게임\n\nUnity로 만든다.\n"}
        code, data = run_json(files)
        self.assertEqual(code, 0)
        found = checks(data["warnings"], "target")
        self.assertEqual(len(found), 1)
        self.assertIn("--scale lite", found[0]["message"])
        code, data = run_json(files, "--final")
        self.assertEqual(code, 1)
        self.assertEqual(len(checks(data["errors"], "target")), 1)

    def test_layer_file_has_no_target_finding(self):
        code, data = run_json({"L1-06a-combat.md": COMBAT}, "--final")
        self.assertEqual(code, 0)
        self.assertEqual(checks(data["errors"] + data["warnings"], "target"), [])


class RegisterWordTest(unittest.TestCase):
    def count(self, klass):
        doc = f"| ID | 분류 |\n| --- | --- |\n| `REG_U01` | {klass} |\n"
        return run_json({"L0-03-decision-register.md": doc})[1]["stats"]["u_pending"]

    def test_pending_words(self):
        for klass in ("U 미결정", "U 미정", "U 보류", "U undecided", "U unconfirmed", "U unresolved",
                      "U TBD", "U"):
            self.assertEqual(self.count(klass), 1, klass)

    def test_resolved_words(self):
        for klass in ("U 확정", "U 결정", "U confirmed", "U decided", "U accepted", "U approved", "U closed"):
            self.assertEqual(self.count(klass), 0, klass)


class FinalPlaceholderTest(unittest.TestCase):
    def test_placeholders_fail_only_with_final(self):
        for text in ("값은 TBD로 둔다", "TODO 채우기", "날짜 YYYY-MM-DD이다", "{{게임 이름}}", "추후 결정한다",
                     "추후작성"):
            files = {"L1-03-world.md": f"# 세계\n\n{text}\n"}
            self.assertEqual(run_json(files)[0], 0, text)
            code, data = run_json(files, "--final")
            self.assertEqual(code, 1, text)
            self.assertEqual(len(checks(data["errors"], "final")), 1, text)

    def test_common_word_and_angle_placeholder_only_warn(self):
        for text in ("색은 미정", "대상은 <엔진>이다"):
            code, data = run_json({"L1-03-world.md": f"# 세계\n\n{text}\n"}, "--final")
            self.assertEqual(code, 0, text)
            self.assertEqual(len(checks(data["warnings"], "final")), 1, text)

    def test_undefined_and_date_format_are_not_placeholders(self):
        doc = "# 세계\n\n미정의 동작은 없다. 날짜는 `YYYY-MM-DD` 형식이다.\n줄<br>바꿈\n"
        code, data = run_json({"L1-03-world.md": doc}, "--final")
        self.assertEqual(code, 0)
        self.assertEqual(checks(data["warnings"], "final"), [])


class ConstReadTest(unittest.TestCase):
    def test_count_headers_are_value_columns(self):
        for header in ("개수", "수량", "count", "qty", "amount"):
            doc = (f"| 구성물 | 설명 | {header} |\n| --- | --- | --- |\n| `CONST_CARD_N1` | 탐험 카드 | 24 |\n\n"
                   "카드는 `CONST_CARD_N1` = 20장이다.\n")
            code, data = run_json({"L1-03-world.md": doc})
            self.assertEqual(code, 1, header)
            self.assertEqual(len(checks(data["errors"], "const-conflict")), 1)

    def test_unreadable_value_warns_unless_registered_elsewhere(self):
        doc = "| 상수 | 뜻 |\n| --- | --- |\n| `CONST_CARD_MAX` | 손패 상한 |\n"
        code, data = run_json({"L1-03-world.md": doc})
        self.assertEqual(code, 0)
        self.assertEqual([w["id"] for w in checks(data["warnings"], "const-value")], ["CONST_CARD_MAX"])
        code, data = run_json({"L1-03-world.md": doc + "\n`CONST_CARD_MAX` = 7\n"})
        self.assertEqual(checks(data["warnings"], "const-value"), [])

    def test_hangul_units(self):
        table = "| 상수 | 값 | 단위 |\n| --- | --- | --- |\n| `CONST_WAIT_A` | 3 | 초 |\n\n"
        for body, code_expected in (("3 초", 0), ("3초다", 0), ("3 s", 0), ("3 분", 1), ("3분마다", 1), ("3", 0)):
            code, out = run_check({"L1-03-world.md": table + f"기다림은 `CONST_WAIT_A` = {body}\n"})
            self.assertEqual(code, code_expected, body + out)

    def test_words_that_only_start_with_a_unit_are_not_units(self):
        table = "| 상수 | 값 | 단위 |\n| --- | --- | --- |\n| `CONST_WAIT_A` | 3 | 칸 |\n\n"
        for body in ("3 초과면 멈춘다", "3 개월", "3 장면", "3 분기"):
            code, out = run_check({"L1-03-world.md": table + f"`CONST_WAIT_A` = {body}\n"})
            self.assertEqual(code, 0, body + out)

    def test_axis_names_are_real_constants(self):
        code, data = run_json({"L1-03-world.md": "위치는 `CONST_SPAWN_X`, `CONST_SPAWN_N`이다.\n"})
        self.assertEqual({e["id"] for e in data["errors"]}, {"CONST_SPAWN_X", "CONST_SPAWN_N"})
        code, out = run_check({"L1-03-world.md": "형식 `CONST_FOO_XX`, `CONST_FOO_NNN`, `REG_NN`, `RULE_FOO_N`\n"})
        self.assertEqual(code, 0, out)


class StatusValueTest(unittest.TestCase):
    def test_unrelated_status_line_is_not_the_rule_status(self):
        doc = "### 1.1 `RULE_RUN_001` 비\n\n- 근거: a\n- 구현 단계: R1\n- 상태: 젖음\n"
        code, data = run_json({"L1-03-world.md": doc}, strict=True)
        self.assertEqual(code, 1)
        self.assertIn("(상태)", data["errors"][0]["message"])
        self.assertIn("가설", data["errors"][0]["message"])

    def test_real_status_after_an_unrelated_one_is_found(self):
        doc = "### 1.1 `RULE_RUN_001` 비\n\n- 상태: 젖음\n- 근거: a\n- 구현 단계: R1\n- 상태: 확정\n"
        code, out = run_check({"L1-03-world.md": doc}, strict=True)
        self.assertEqual(code, 0, out)

    def test_allowed_values(self):
        for status in ("가설(시제품 3판)", "검증됨(PT-03)", "확정", "대기(`REG_U01`)", "**확정**",
                       "Hypothesis (playtest)", "validated", "confirmed", "pending"):
            doc = rule(status, "a")
            extra = {"L0-03-decision-register.md": "| ID | 분류 |\n| --- | --- |\n| `REG_U01` | U 대기 |\n"}
            code, out = run_check({"L1-03-world.md": doc, **extra}, strict=True)
            self.assertEqual(code, 0, status + out)

    def test_phase_and_basis_are_not_field_names(self):
        doc = "### 1.1 `RULE_RUN_001` x\n\n- Basis: a\n- Phase: End\n- 상태: 확정\n"
        code, out = run_check({"L1-03-world.md": doc}, strict=True)
        self.assertEqual(code, 1)
        self.assertIn("(근거, 구현 단계)", out)

    def test_hypothesis_passes_final_and_is_counted(self):
        files = {"L1-03-world.md": rule("가설(시제품 3판)", "a")}
        code, data = run_json(files, "--final", strict=True)
        self.assertEqual(code, 0)
        self.assertEqual(data["stats"]["rule_status"], {"가설": 1, "검증됨": 0, "확정": 0, "대기": 0})
        self.assertIn("가설 1개", run_check(files, "--final", strict=True)[1])


class LinkTest(unittest.TestCase):
    def test_broken_relative_link_warns(self):
        doc = ("# 세계\n\n[있음](L1-04-input.md#절) [없음](L1-99-none.md) ![그림](img/a.png)\n"
               "[웹](https://example.com/a.md) [앵커](#절) [밖](../spec/a.md) `[예시](x.md)`\n"
               "```text\n[코드](y.md)\n```\n[뺌](z.md) <!-- check_gdd: ignore -->\n")
        files = {"L1-03-world.md": doc, "L1-04-input.md": "# 입력 피드백\n\n## 입력 중재\n"}
        code, data = run_json(files)
        self.assertEqual(code, 0)
        found = checks(data["warnings"], "links")
        self.assertEqual([(w["line"]) for w in found], [3, 3])
        self.assertIn("L1-99-none.md", found[0]["message"])
        code, data = run_json(files, "--skip", "links")
        self.assertEqual(checks(data["warnings"], "links"), [])


# ---------------------------------------------------------------- 금지어 문맥

class DenyContextTest(unittest.TestCase):
    def deny(self, text):
        _, data = run_json({"L1-03-world.md": text + "\n"})
        return len(checks(data["errors"], "deny")), len(checks(data["warnings"], "deny"))

    def test_english_words_only_warn(self):
        for text in ("Space station opens.", "Enter the station.", "The night Shift begins.",
                     "a sense of Unity among players", "Steam rises from the pipe"):
            self.assertEqual(self.deny(text), (0, 1), text)

    def test_platform_or_input_context_is_an_error(self):
        for text in ("Press Space to jump", "the Enter key", "`Shift` moves", "Windows build", "Unity engine",
                     "Unity를 쓴다", "Space를 누른다", "Windows용"):
            errors, _ = self.deny(text)
            self.assertEqual(errors, 1, text)

    def test_more_physical_inputs_and_engines(self):
        for text in ("마우스 왼쪽 버튼을 누른다", "방향 키로 움직인다", "패드 스틱을 민다", "오른쪽 클릭",
                     "Roblox에서", "Pygame으로", "right-click the tile"):
            self.assertEqual(self.deny(text)[0], 1, text)
        self.assertEqual(self.deny("터치하면 열린다"), (0, 1))

    def test_english_evidence_line_is_exempt(self):
        for text in ("- **Evidence**: measured on Windows build", "evidence: Unity engine test",
                     "| **근거** | Unity 시제품 |"):
            self.assertEqual(self.deny(text), (0, 0), text)


# ---------------------------------------------------------------- 옵션

LITE = """# 고양이 배달

- **한 줄 소개**: 비 오는 날 짐을 옮긴다.

## 경험 기둥

## 반복 루프

## 플레이어 행동

## 핵심 규칙

## 승패와 끝

## 범위

## 확인할 가설
"""


class ScaleTest(unittest.TestCase):
    def test_lite_checks_every_document_and_only_warns_for_deny(self):
        files = {"GDD.md": LITE + "\nGodot으로 만든다.\n", "README.md": "Godot\n", "psm/a.md": "Godot\n"}
        code, data = run_json(files, "--scale", "lite", "--final", strict=True)
        self.assertEqual(code, 0)
        self.assertEqual([w["file"] for w in checks(data["warnings"], "deny")], ["GDD.md"])
        self.assertEqual(data["stats"]["layer_files"], 1)

    def test_lite_does_not_require_rule_fields(self):
        doc = LITE + "\n### `RULE_RUN_001` 달리기\n"
        self.assertEqual(run_check({"GDD.md": doc}, "--scale", "lite", strict=True)[0], 0)
        code, _ = run_check({"GDD.md": doc}, "--scale", "lite", "--rule-fields", "근거")
        self.assertEqual(code, 1)

    def test_default_rule_fields_by_scale(self):
        doc = {"L1-03-world.md": "### `RULE_RUN_001` x\n\n- 근거: a\n- 상태: 확정\n"}
        for scale, missing in (("standard", {}), ("full", {"구현 단계": 1})):
            _, data = run_json(doc, "--scale", scale, strict=True)
            self.assertEqual(data["stats"]["rule_fields_missing"], missing, scale)
        _, data = run_json(doc, "--scale", "full", "--rule-fields", "근거")
        self.assertEqual(data["stats"]["rule_fields_missing"], {})
        _, data = run_json(doc, strict=True)
        self.assertEqual(data["stats"]["rule_fields_missing"], {"구현 단계": 1})

    def test_missing_sections_warn_then_fail_final(self):
        files = {"L0-01-charter.md": "# 헌장\n"}
        self.assertEqual(run_json(files, "--final")[0], 0)  # 규모를 주지 않으면 보지 않는다
        for scale in ("standard", "full"):
            code, data = run_json(files, "--scale", scale)
            self.assertEqual(code, 0)
            self.assertGreater(len(checks(data["warnings"], "scale")), 5)
            code, data = run_json(files, "--scale", scale, "--final")
            self.assertEqual(code, 1)
        code, data = run_json({"GDD.md": "# 게임\n"}, "--scale", "lite", "--final")
        self.assertEqual(code, 1)
        joined = " ".join(e["message"] for e in checks(data["errors"], "scale"))
        for name in ("경험", "루프", "범위", "가설"):
            self.assertIn(name, joined)

    def test_lite_with_layer_pattern_uses_the_pattern(self):
        files = {"GDD.md": LITE, "notes.md": "Godot\n"}
        _, data = run_json(files, "--scale", "lite", "--layer-pattern", "^GDD")
        self.assertEqual(checks(data["warnings"], "deny"), [])

    def test_unknown_scale_exits_1(self):
        with self.assertRaises(SystemExit) as ctx:
            run_check({"GDD.md": LITE}, "--scale", "huge")
        self.assertEqual(ctx.exception.code, 1)


class ExcludeTest(unittest.TestCase):
    def test_translation_folder(self):
        files = {"L1-06a-combat.md": COMBAT, "en/L1-06a-combat.md": COMBAT, "en/sub/L1-06b.md": COMBAT}
        self.assertEqual(run_json(files)[0], 1)
        for glob in ("en", "en/", "en/*", "en/**"):
            code, data = run_json(files, "--exclude", glob)
            self.assertEqual(code, 0, glob)
            self.assertEqual((data["stats"]["files"], data["stats"]["excluded"]), (1, 2))

    def test_option_repeats_and_trace_uses_it(self):
        files = {"L1-06a-combat.md": COMBAT, "en/L1-06a.md": COMBAT, "old.md": COMBAT}
        code, data = run_json(files, "--exclude", "en", "--exclude", "old.md", "--trace")
        self.assertEqual(data["stats"]["rules"], 1)


class DomainTest(unittest.TestCase):
    def test_two_word_domain(self):
        files = {"L1-06a-combat.md": "### `RULE_COMBAT_DAMAGE_001` x\n"}
        self.assertEqual(run_check(files, "--domains", "COMBAT_DAMAGE")[0], 0)
        code, out = run_check(files, "--domains", "COMBAT")
        self.assertEqual(code, 1)
        self.assertIn("DOMAIN 'COMBAT_DAMAGE'", out)


# ---------------------------------------------------------------- 모듈 표와 계약

def charter(*rows):
    return ("# 헌장\n\n## 모듈\n\n| 모듈 | 켬·끔 | 이유 또는 파일 |\n| --- | --- | --- |\n"
            + "".join(f"| {name} | {state} | x |\n" for name, state in rows))


def contracts(files, *args):
    _, data = run_json(files, *args)
    return data, " ".join(w["message"] for w in checks(data["warnings"], "contracts"))


class ModuleTableTest(unittest.TestCase):
    def test_all_fifteen_names_are_known(self):
        self.assertEqual(len(check_gdd.MODULES), 15)
        rows = [(m.title, "끔") for m in check_gdd.MODULES]
        data, _ = contracts({"L0-01-charter.md": charter(*rows)})
        self.assertEqual(checks(data["warnings"], "modules"), [])
        self.assertEqual(data["stats"]["modules_on"], [])

    def test_only_enabled_modules_are_checked(self):
        files = {"L0-01-charter.md": charter(("저장", "켬"), ("온라인", "끔"), ("2D 스프라이트", "끔")),
                 "L1-08-presentation.md": "# 표현\n"}
        data, text = contracts(files)
        self.assertIn("저장 원자성", text)
        self.assertIn("마이그레이션", text)
        self.assertNotIn("그리기 층", text)
        self.assertNotIn("권한", text)
        self.assertEqual(data["stats"]["contracts_missing"], 2)
        self.assertEqual(data["warnings"][0]["file"], "L0-01-charter.md")
        self.assertEqual(data["warnings"][0]["line"], 7)

    def test_new_contracts_by_module(self):
        for module, needle in (("진행·경제", "재화"), ("상대", "예고"), ("온라인", "권한"), ("3D 표현", "렌더"),
                               ("포인터·물건 조작", "집기")):
            _, text = contracts({"L0-01-charter.md": charter((module, "켬"))})
            self.assertIn(needle, text, module)

    def test_item_file_without_pointer_module_is_quiet(self):
        files = {"L0-01-charter.md": charter(("비디지털", "켬"), ("포인터·물건 조작", "끔")),
                 "L1-06a-장비-카드.md": "# 장비 카드\n"}
        self.assertEqual(contracts(files)[1], "")

    def test_no_table_keeps_the_three_roles_only(self):
        files = {"L1-05-data-save.md": "# 데이터\n", "L1-06b-progress.md": "# 진행\n",
                 "L1-06c-적.md": "# 적\n", "L1-07-network.md": "# 통신\n"}
        self.assertEqual(contracts(files)[1], "")

    def test_visual_novel_file_is_not_a_presentation_file(self):
        self.assertEqual(contracts({"L1-06a-visual-novel-script.md": "# Script\n"})[1], "")
        self.assertNotEqual(contracts({"L1-08-visual.md": "# Visual\n"})[1], "")

    def test_unknown_name_and_state_warn(self):
        data, _ = contracts({"L0-01-charter.md": charter(("전투", "켬"), ("저장", "아마도"))})
        found = checks(data["warnings"], "modules")
        self.assertEqual(len(found), 2)
        self.assertIn("전투", found[0]["message"])
        self.assertIn("아마도", found[1]["message"])

    def test_english_names_and_marks(self):
        doc = ("| Module | On/Off | Note |\n| --- | --- | --- |\n| Save | on | x |\n| Online | off | x |\n"
               "| **2D sprites** (`L1-08`) | **On** | x |\n")
        data, _ = contracts({"L0-01-charter.md": doc})
        self.assertEqual(checks(data["warnings"], "modules"), [])
        self.assertEqual(data["stats"]["modules_on"], ["2D 스프라이트", "저장"])

    def test_scale_warns_about_modules_left_out_of_the_table(self):
        files = {"L0-01-charter.md": charter(("저장", "끔"))}
        data, _ = contracts(files, "--scale", "standard")
        self.assertIn("온라인", checks(data["warnings"], "modules")[0]["message"])
        self.assertEqual(checks(contracts(files)[0]["warnings"], "modules"), [])

    def test_module_contracts_are_satisfied_by_sections(self):
        doc = ("# 저장\n\n## 저장 원자성과 손상 복구\n\n## 스키마 마이그레이션\n\n## 재화 흐름\n\n"
               "## 인지와 공격 예고\n\n## 네트워크 권한과 재접속\n\n## 렌더 패스\n\n## 애니메이션 블렌드\n\n"
               "## 효과 소유권\n\n## 스케일·소켓·LOD\n")
        names = ("저장", "진행·경제", "상대", "온라인", "3D 표현")
        files = {"L0-01-charter.md": charter(*[(n, "켬") for n in names]), "L1-05-x.md": doc}
        self.assertEqual(contracts(files)[1], "")


class ContractWordTest(unittest.TestCase):
    def test_loose_names_do_not_satisfy(self):
        files = {"L1-04-input.md": "# 조작\n\n## 핵심 강조 사항\n",
                 "L1-08-media.md": "# 표현\n\n## Side effects of saving\n\n## Asset list\n\n## 프로모션\n"}
        _, text = contracts(files)
        for needle in ("상호작용 피드백", "효과 소유권", "에셋 기준점", "애니메이션 상태"):
            self.assertIn(needle, text)

    def test_english_input_names(self):
        doc = "# Input\n\n## Input priority\n\n## Selection states\n"
        self.assertEqual(contracts({"L1-04-input.md": doc})[1], "")


if __name__ == "__main__":
    unittest.main()
