"""독립 리뷰와 실사용 시험에서 나온 문제의 회귀 테스트."""

import unittest

from test_check_gdd import check_gdd, run_check, run_json
from test_check_gdd_generality import checks, rule, DEC


def deny(text, *args, name="L1-03-world.md"):
    _, data = run_json({name: text + "\n"}, *args)
    return len(checks(data["errors"], "deny")), len(checks(data["warnings"], "deny"))


class AmbiguousWordTest(unittest.TestCase):
    def test_english_words_next_to_punctuation_only_warn(self):
        for text in ("# Space", "Space, time, and gravity.", "Windows, doors, and walls.", "| Windows | 4 |"):
            self.assertEqual(deny(text), (0, 1), text)

    def test_module_name_cell_is_not_checked(self):
        table = "| Module | On/Off | File |\n| --- | --- | --- |\n| Space | On | L1-03 |\n"
        self.assertEqual(deny(table), (0, 0))
        self.assertEqual(deny(table.replace("L1-03", "Unreal")), (1, 0))
        self.assertEqual(deny("| 모듈 | 켬·끔 | 이유 |\n| --- | --- | --- |\n| Space | 켬 | 격자 |\n"), (0, 0))

    def test_inflected_verbs_and_articles_are_input_context(self):
        for text in ("The player presses Space.", "Also held Shift to run", "by tapping Space", "hitting Enter",
                     "Press the Space to jump.", "Press and hold Shift", "pushes Enter"):
            self.assertEqual(deny(text), (1, 0), text)

    def test_binding_tables_stay_errors(self):
        self.assertEqual(deny("- Space"), (1, 0))
        self.assertEqual(deny("| A | B |\n| --- | --- |\n| `ACT_JUMP` | Space |"), (1, 0))
        self.assertEqual(deny("| Action | Key |\n| --- | --- |\n| Jump | Space |"), (1, 0))
        self.assertEqual(deny("| 행동 | 값 |\n| --- | --- |\n| 점프 | Space |"), (1, 0))


class PlatformLineTest(unittest.TestCase):
    def test_platform_item_line_is_exempt(self):
        for text in ("- **플레이 환경**: Android 휴대 기기, 터치", "- **Platform**: Windows PC and Steam build",
                     "| 플레이 환경 | Windows, iOS |", "- **플레이 환경(기기)**: iOS",
                     "| **플레이 환경(기기)** | iOS, macOS |", "| Platform (PC) | Windows |"):
            self.assertEqual(deny(text, name="L0-01-charter.md"), (0, 0), text)
            self.assertEqual(deny(text, "--scale", "lite", name="GDD.md"), (0, 0), text)

    def test_only_the_charter_layer_is_exempt(self):
        for text in ("- **Platform**: Unity", "| 플레이 환경 | Unity |"):
            self.assertEqual(deny(text), (1, 0), text)
            self.assertEqual(deny(text, "--layer-pattern", "charter", name="charter.md"), (1, 0), text)

    def test_other_lines_are_still_checked(self):
        self.assertEqual(deny("플레이 환경은 Android다", name="L0-01-charter.md"), (1, 0))


class ControlsSectionTest(unittest.TestCase):
    GDD = "# 게임\n\n## 행동\n\n걷는다.\n\n## {title}\n\n| 행동 | 키 |\n| --- | --- |\n| 걷기 | WASD |\n\n### 패드\n\n방향 키\n{tail}"

    def warns(self, title, tail="", *args):
        _, data = run_json({"GDD.md": self.GDD.format(title=title, tail=tail)}, *(args or ("--scale", "lite")))
        return checks(data["errors"] + data["warnings"], "deny")

    def test_section_is_layer_2_in_lite(self):
        for title in ("조작 배치", "Controls mapping", "9. 조작 배치 (시제품)"):
            self.assertEqual(self.warns(title), [], title)

    def test_section_ends_at_the_next_heading_of_the_same_level(self):
        found = self.warns("조작 배치", "\n## 소리\n\nWASD\n")
        self.assertEqual([f["line"] for f in found], [19])

    def test_other_titles_and_other_scales_are_checked(self):
        self.assertEqual(len(self.warns("키 안내")), 2)
        self.assertEqual(len(self.warns("조작 배치", "", "--layer-pattern", "GDD")), 2)

    def test_layer_pattern_keeps_the_exemption_in_lite(self):
        args = ("--scale", "lite", "--layer-pattern", "^GDD")
        self.assertEqual(self.warns("조작 배치", "", *args), [])
        found = self.warns("조작 배치", "\n## 소리\n\nWASD\n", *args)
        self.assertEqual([f["line"] for f in found], [19])

    def test_section_does_not_count_as_the_action_section(self):
        _, data = run_json({"GDD.md": "# 게임\n\n## 조작 배치\n\n| 조작 | 키 |\n| --- | --- |\n| 걷기 | WASD |\n"},
                           "--scale", "lite")
        self.assertTrue(any("플레이어 행동" in f["message"] for f in checks(data["warnings"], "scale")))


class FinalCodeTest(unittest.TestCase):
    def final(self, text):
        _, data = run_json({"L1-03-world.md": text}, "--final")
        return ([f["line"] for f in checks(data["errors"], "final")],
                [f["line"] for f in checks(data["warnings"], "final")])

    def test_placeholders_in_code_are_not_remnants(self):
        self.assertEqual(self.final('```yaml\n# TODO: x\ndate: "YYYY-MM-DD"\nplayer: "{{name}}"\nhint: "<엔진>"\n```\n'
                                    "자리표시는 `<이름>`·`{{이름}}`·`TODO`다.\n"), ([], []))

    def test_undecided_marks_are_remnants_even_in_code(self):
        self.assertEqual(self.final("```yaml\nref: OPEN_TEST_01\nstatus: 미확정\nhp: TBD\n```\n"), ([2, 3, 4], []))

    def test_placeholders_outside_code_are_remnants(self):
        self.assertEqual(self.final("`a` {{이름}} `b`\n"), ([1], []))


class StatusValueTest(unittest.TestCase):
    def test_values(self):
        for value, kind in (
                ("확정", "확정"), ("확정됨", "확정"), ("확정(2031-01-01)이다", "확정"), ("확정 2031-01-01", "확정"),
                ("확정, 사용자 답", "확정"), ("가설이다", "가설"), ("가설: 시제품", "가설"), ("검증됨 PT-01", "검증됨"),
                ("검증 완료", "검증됨"), ("대기 중", "대기"), ("대기중", "대기"), ("대기(REG_U01)중", "대기"),
                ("대기 REG_U01", "대기"), ("기술 기본값", "확정"), ("미결정", "대기"), ("Confirmed", "확정"),
                ("확정 전", None), ("확정 아님", None), ("확정되지 않음", None), ("검증 필요", None),
                ("검증 중", None), ("검증 안 됨", None), ("대기열에 들어간다", None), ("대기 시간 3초", None),
                ("대기실", None), ("finalized", None),
                ("검증 계획", None), ("검증 방법: 시제품", None), ("검증", None), ("검증 완료 예정", None),
                ("검증됨이다", "검증됨"), ("검증 완료됨", "검증됨"), ("검증됨(PT-01)", "검증됨"),
                ("가설 미검증", "가설"), ("가설 검증 중", "가설"), ("가설 확인 대상", "가설"), ("가설 중 하나", "가설"),
                ("가설 아님", None), ("가설이 아니다", None), ("가설검증표", None)):
            self.assertEqual(check_gdd.status_kind(value), kind, value)

    def test_undecided_rule_status_fails_final(self):
        files = {"L1-03-run.md": "# 달리기\n\n" + rule("미결정") + DEC + "\n## 미결정\n\n없음\n"}
        _, data = run_json(files, "--final", strict=True)
        found = checks(data["errors"], "final")
        self.assertEqual([f["id"] for f in found], ["RULE_RUN_001"])
        self.assertEqual(run_json(files, strict=True)[0], 0)

    def test_quoted_undecided_status_in_yaml_fails_final(self):
        for value in ('"미결정"', "'미결정'", "미결정"):
            text = f"```yaml\nrule_id: RULE_RUN_001\nstatus: {value}\n```\n"
            _, data = run_json({"L1-03-run.md": text}, "--final")
            self.assertEqual([f["id"] for f in checks(data["errors"], "final")], ["RULE_RUN_001"], value)


class ModuleTableTest(unittest.TestCase):
    def read(self, rows, *args, name="L0-01-charter.md"):
        text = "| 모듈 | 켬/끔 | 이유 |\n| --- | --- | --- |\n" + "".join(f"| {a} | {b} | x |\n" for a, b in rows)
        _, data = run_json({name: text}, *args)
        return data["stats"]["modules_on"], [f["message"] for f in checks(data["warnings"], "modules")]

    def test_separators_notes_and_spellings(self):
        on, notes = self.read([("턴/단계", "켬"), ("진행 / 경제", "예 (일부)"), ("공간", "아니오 (나중)"), ("상대", "아니요")])
        self.assertEqual((on, notes), (["턴·단계", "진행·경제"], []))

    def test_state_must_match_whole_cell(self):
        for state in ("켬 아님", "켬/끔", "on hold", "끔?"):
            on, notes = self.read([("서사", state)])
            self.assertEqual((on, len(notes)), ([], 1), state)

    def test_others_row_closes_the_table(self):
        for name in ("나머지", "Others"):
            on, notes = self.read([("저장", "켬"), (name, "끔")], "--scale", "standard")
            self.assertEqual((on, notes), (["저장"], []), name)
        _, notes = self.read([("저장", "켬")], "--scale", "standard")
        self.assertEqual(len(notes), 1)
        _, notes = self.read([("저장", "켬"), ("나머지", "켬")], "--scale", "standard")
        self.assertEqual(len(notes), 2)  # 켬으로는 쓸 수 없고, 빠진 모듈도 그대로 알린다


class ExcludeTest(unittest.TestCase):
    def test_globs(self):
        cases = (
            ("en/a.md", r".\en", True), ("en/a.md", "./en/", True), ("en/sub/a.md", "en/*", True),
            ("en/sub/a.md", "en/**", True), ("EN/a.md", "en", True), ("old/a.md", r"old\*.md", True),
            ("old/sub/a.md", r"old\*.md", False), ("old/sub/a.md", "old/**/*.md", True),
            ("old/a.md", "old/**/*.md", True), ("a/b/x.en.md", "**/*.en.md", True), ("english/a.md", "en", False),
            ("a.md", "*.md", True), ("a/b.md", "*.md", False), ("a.md", ".", False))
        for rel, glob, expected in cases:
            self.assertEqual(check_gdd.is_excluded(rel, [glob]), expected, (rel, glob))


class ConstRangeTest(unittest.TestCase):
    def test_every_id_in_the_range_gets_the_value(self):
        text = "| 상수 | 값 | 단위 |\n| --- | --- | --- |\n| `CONST_LV_1`~`3` | 10 | 개 |\n\n`CONST_LV_2` = {} 개\n"
        _, data = run_json({"L1-03-world.md": text.format(99)})
        self.assertEqual([f["id"] for f in checks(data["errors"], "const-conflict")], ["CONST_LV_2"])
        self.assertEqual(run_json({"L1-03-world.md": text.format(10)})[0], 0)


class SynonymNoteTest(unittest.TestCase):
    def glossary(self, cell, body):
        table = f"| Key | Forbidden synonyms |\n| --- | --- |\n| `HP` | {cell} |\n| `GOLD` | — |\n"
        return {"L0-02-glossary.md": table, "L1-03-world.md": body + "\n"}

    def test_english_prohibition_notes_are_unconditional(self):
        for note in ("do not use", "forbidden", "Never use", "banned", "don't use"):
            _, data = run_json(self.glossary(f"life ({note})", "life drops"))
            self.assertEqual(len(checks(data["errors"], "synonym")), 1, note)
        _, data = run_json(self.glossary("life (in sentences ok)", "life drops"))
        self.assertEqual(len(checks(data["warnings"], "synonym")), 1)

    def test_skipped_terms_are_named_with_a_reason(self):
        files = self.glossary("돈, 생명 외 철자, gold, 체력", "x")
        _, out = run_check(files)
        line = next(x for x in out.splitlines() if x.startswith("건너뛴 금지 동의어"))
        self.assertIn("'돈'(한 글자", line)
        self.assertIn("'생명 외 철자'(", line)
        self.assertIn("'gold'(", line)
        self.assertNotIn("체력", line)
        _, data = run_json(files)
        self.assertEqual([s["term"] for s in data["stats"]["synonym_skipped"]], ["돈", "생명 외 철자", "gold"])


class MessageTest(unittest.TestCase):
    def test_missing_scale_is_reported_as_information(self):
        files = {"L0-01-charter.md": "# 헌장\n"}
        code, out = run_check(files, "--final")
        self.assertEqual(code, 0)
        self.assertIn("필수 절은 보지 않았다", out)
        self.assertNotIn("필수 절은 보지 않았다", run_check(files, "--scale", "full")[1])

    def test_target_message_does_not_suggest_the_scale_already_given(self):
        _, data = run_json({"README.md": "# x\n"}, "--scale", "lite")
        self.assertNotIn("--scale lite", checks(data["warnings"], "target")[0]["message"])


if __name__ == "__main__":
    unittest.main()
