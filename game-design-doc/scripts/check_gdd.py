#!/usr/bin/env python3
"""GDD 폴더를 검사한다.

검사 항목
  1. ID 중복 정의(RULE_, TEST_), 미정의 참조(RULE_, TEST_, DEC_, REG_, CONST_ 등 접두사 ID)
     범위 표기(`TEST_X_001~023` 등)는 낱개로 펼쳐 본다
  2. Layer 0~1 파일의 금지어 (엔진·언어·플랫폼·물리 입력 이름)
  3. Layer 0~1 파일의 금지 동의어 (용어표의 '금지 동의어' 칸)
  4. RULE 정의마다 필수 항목(근거·구현 단계·상태)이 있는지
  5. 같은 CONST_ 이름이 서로 다른 값으로 정의됐는지
  6. 마크다운 표 열 수 불일치
  7. --final: OPEN_ ID와 '미확정' 잔존
  8. 결정 레지스터의 U(사용자 결정) 항목 중 미확정 수
  9. 빠지기 쉬운 계약 절(경고): 표현·입력·아이템 파일이 있는데 그리기 층 순서·상호작용 피드백 같은 절이 없음

단독 실행 모드
  --trace        RULE↔TEST 연결표(마크다운, --json이면 JSON)
  --impact IDS   DEC_/REG_ ID를 참조하는 모든 파일:줄과 그 줄이 속한 RULE/TEST/절

출력: 사람이 읽는 글(기본) 또는 --json. 종료 코드: 0 = 오류 없음, 1 = 오류 있음(또는 실행 불가).
표준 라이브러리만 쓴다. ID를 "정의"로 보는 규칙은 SKILL.md의 "check_gdd.py" 절에 있다.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

# 미정의 참조를 보는 접두사. 다른 접두사(STAT, ACT, EVT ...)는 --prefixes 로 더한다.
DEFAULT_PREFIXES = ("RULE", "TEST", "DEC", "REG", "CONST")
# 중복 정의를 보는 접두사. DEC_·REG_ 는 결정 로그와 레지스터가 같은 ID를 다시 적기 때문에 뺀다.
# CONST_ 는 같은 값으로 다시 적는 것은 허용하고, 값이 다를 때만 const-conflict 로 잡는다.
DEFAULT_UNIQUE = ("RULE", "TEST")
# 끝이 숫자여야 ID로 본다. `RULE_UI` 같은 DOMAIN 언급은 ID가 아니다.
NUMBERED_PREFIXES = ("RULE", "TEST")
# 정의로 인정하는 형식. RULE_ 는 표 첫 칸을 색인(참조)으로 본다.
ALL_FORMS = frozenset({"heading", "yaml", "bullet", "table", "const"})
FORMS = {"RULE": frozenset({"heading", "yaml", "bullet"})}

# 범위로 펼치는 최대 크기. 넘으면 경고만 내고 펼치지 않는다.
MAX_RANGE = 500
# 정의 블록을 찾을 때 제목 대신 정의로 취급하는 접두사
BLOCK_PREFIXES = ("RULE", "TEST")

# 기본 금지어. 영문은 대소문자를 구분하고 단어 경계를 본다. 한글은 부분 문자열로 본다.
DEFAULT_DENY = (
    # 엔진
    "Unity", "Unreal", "Godot", "GameMaker", "Cocos", "Phaser", "Defold", "Bevy",
    # 엔진 API
    "MonoBehaviour", "ScriptableObject", "GameObject", "Prefab", "FixedUpdate",
    "Update()", "Time.deltaTime", "Instantiate", "PlayerPrefs", "Mathf",
    "_physics_process", "Rigidbody",
    # 언어·타입
    "C#", "C++", "TypeScript", "JavaScript", "GDScript", "Kotlin", "float",
    # 플랫폼·그래픽 API
    "Android", "iOS", "Windows", "macOS", "Linux", "Steam", "PlayStation",
    "Xbox", "Nintendo", "WebGL", "DirectX", "OpenGL", "Vulkan",
    "유니티", "언리얼", "안드로이드", "아이폰", "플레이스테이션", "엑스박스", "닌텐도",
    # 물리 입력 (논리 액션 ACT_* 로 쓴다)
    "Space", "Enter", "Esc", "Ctrl", "Shift", "WASD",
    "우클릭", "좌클릭", "스페이스바", "방향키",
)

# 용어표 머리 행에서 칸을 찾는 이름(공백·`*`·`_` 제거, 소문자로 비교)
KEY_HEADERS = ("영문 키", "영문키", "키", "key", "english key", "영문", "용어 키", "용어키")
SYNONYM_HEADERS = ("금지 동의어", "금지동의어", "금지 용어", "금지어", "동의어", "금지 표기",
                   "forbidden synonyms", "forbidden synonym", "forbidden", "banned synonyms")
# 상수표 머리 행
CONST_VALUE_HEADERS = ("값", "value", "기본값", "수치", "val", "default", "상수값")
CONST_UNIT_HEADERS = ("단위", "unit", "units")

# 규칙 필수 항목: 이름 → 같은 뜻으로 인정하는 표기
DEFAULT_RULE_FIELDS = ("근거", "구현 단계", "상태")
FIELD_ALIASES = {
    "근거": ("근거", "evidence", "basis", "rationale"),
    "구현 단계": ("구현 단계", "구현단계", "구현_단계", "stage", "impl_stage",
                  "implementation_stage", "phase"),
    "상태": ("상태", "status"),
}

LAYER_PATTERN = r"^L[01][-_]"
REGISTER_NAME = re.compile(r"decision|register|결정", re.I)
SKIPPABLE = ("range", "synonym", "rule-fields", "const", "contracts")

# 빠지기 쉬운 계약 절. (키, 이름, 파일 역할, 이름 정규식, 정할 것)
# 역할 파일(Layer 0~1)이 있을 때만 본다. Layer 0~1 어느 파일이든 제목·표 머리·굵은 항목 이름에
# 정규식이 걸리면 있는 것으로 본다. 없는 것은 경고다(오류가 아니다).
CONTRACT_ROLES = {
    "presentation": re.compile(r"present|표현|render|visual|graphic|그래픽|media", re.I),
    "input": re.compile(r"input|입력", re.I),
    "items": re.compile(r"item|아이템|inventory|인벤|가방|equip|장비", re.I),
}
CONTRACTS = (
    ("draw-order", "그리기 층 순서", "presentation",
     r"그리기\s*(?:층|순서|레이어)|그리는\s*순서|(?:렌더링?|표시|출력)\s*순서|(?:층|레이어)\s*순서"
     r"|draw(?:ing)?\s*order|render(?:ing)?\s*order|z[\s-]?order",
     "가림막(안개·시야)·효과·투사체·UI 틀의 앞뒤와 월드 창 자르기"),
    ("anim-groups", "애니메이션 상태와 그림 그룹", "presentation",
     r"애니메이션|애니|모션|그림\s*그룹|동작\s*그림|animation",
     "상태마다 그림 그룹·프레임 수·프레임 지속·반복·끝난 뒤 상태"),
    ("effect-owner", "효과 소유권", "presentation",
     r"(?:효과|이펙트)\s*(?:소유|생성|대응|목록|분리|규칙)|(?:타격|명중|행동별)\s*(?:효과|이펙트)|effects?\b",
     "행동 종류마다 생기는 효과·소리와 생기지 않는 효과"),
    ("asset-meta", "에셋 기준점·메타데이터", "presentation",
     r"에셋|자산\s*규약|기준점|피벗|앵커|\basset|\bpivot|\banchor",
     "기준점·좌우 반전 식, 보조 에셋 헤더 값 중 쓰는 것과 무시하는 것"),
    ("feedback", "상호작용 피드백", "input",
     r"피드백|호버|마우스\s*오버|포인터\s*오버|강조|하이라이트|hover|highlight|feedback",
     "대상별 오버·선택·드래그의 시작 조건·모양·층·사라지는 조건·우선순위"),
    ("arbitration", "입력 중재", "input",
     r"입력\s*(?:중재|우선순위|처리\s*순서|영역|차단|해석)|(?:지시|명령)\s*해석|중재|arbitration",
     "입력 영역, 화면 이동과 월드 명령의 분리, 모달 중 차단, 같은 틱 처리 순서"),
    ("item-handling", "물건 집기·놓기", "items",
     r"집기|놓기|휴대|드래그|끌어\s*놓|물건\s*조작|아이템\s*조작|carry|drag|pick\s*up",
     "집기·놓기 입력, 집는 순간 원래 칸에서 빠지는지, 커서에 붙는 그림, 놓는 곳별 결과, "
     "들고 있는 동안 막는 입력, 칸 배치, 실패 반응"),
)
BOLD_LABEL = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\*\*([^*]+)\*\*")

FENCE_OPEN = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
MARKER = re.compile(r"<!--\s*check_gdd:\s*(ignore-begin|ignore-end|ignore)\s*-->")
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*)$")
HEADING_NUMBER = re.compile(r"^(?:§\s*)?(?:\d+(?:\.\d+)*\.?|[A-Z]\.)\s+")
DELIM_CELL = re.compile(r"^\s*:?-+:?\s*$")
YAML_KEYS = "id|rule_id|test_id|evt_id|event_id|cue_id|state_id|entity_id|data_id|stat_id|action_id"
SPLIT_PIPE = re.compile(r"(?<!\\)\|")
FINAL_PATTERNS = (
    re.compile(r"(?<![A-Za-z0-9_])OPEN_[A-Z0-9][A-Z0-9_]*"),
    re.compile(r"미확정"),
)
PLACEHOLDER_TAIL = re.compile(r"^(N+|X+)$")
EVIDENCE_LINE = re.compile(r"^\s*(?:[-*+>]\s+)*\**근거\**\s*[:：]")
ANY_ID = re.compile(r"^[A-Z][A-Z0-9]*_[A-Z0-9][A-Z0-9_]*$")
PENDING_WORDS = re.compile(r"미확정|대기|pending|open", re.I)
RESOLVED_WORDS = re.compile(r"확정|결정|closed|done|resolved", re.I)
U_CLASS = re.compile(r"^[\s*`]*U(?![A-Za-z])")
TRAILING_DIGITS = re.compile(r"^(.*?)(\d+)$")

# 범위 표기: ID 바로 뒤의 `~`, `～`, `–`, `—`, `..`, `…`와 끝 번호(숫자 · `D13` · `_10` · 전체 ID)
RANGE_SEP = r"(?:~|～|–|—|\.\.\.|\.\.|…)"

# 상수 값: 숫자(천 단위 쉼표·밑줄 허용)와 붙어 있는 영문 단위
NUMBER = r"[+-]?\d+(?:[,_]\d{3})*(?:\.\d+)?"
NUMBER_UNIT = re.compile(rf"^({NUMBER})\s*([A-Za-zµ°%/]*)$")
NUMBER_UNIT_PREFIX = re.compile(rf"({NUMBER})(?:\s?([A-Za-zµ°%/]+))?")
BODY_CONST = re.compile(r"(?<![A-Za-z0-9_])`?(CONST_[A-Z0-9][A-Z0-9_]*[A-Z0-9])`?\s*=(?!=)\s*")
BARE_VALUE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]*")

# 금지 동의어 칸의 항목
NONE_WORDS = re.compile(r"^(?:[—–\-…]+|\.{2,}|없음|해당\s*없음|n/?a|none)$", re.I)
ASCII_TERM = re.compile(r"^[A-Za-z][A-Za-z0-9_.+#'\- ]*[A-Za-z0-9_+#]$")
WORD_TERM = re.compile(r"^[가-힣A-Za-z0-9_]{2,}$")
NOTE_RE = re.compile(r"[(（]([^()（）]*)[)）]")
# 금지 동의어 옆 괄호 주석은 보통 "이 뜻으로만 금지/이 자리는 허용"처럼 범위를 좁힌다. 금지를 되풀이하는 주석만 무조건 금지로 본다.
UNCONDITIONAL_NOTE = re.compile(r"금지|쓰지\s*않|사용\s*안|불가")


@dataclass
class Finding:
    check: str
    path: str
    line: int
    message: str
    severity: str = "error"
    id: Optional[str] = None


@dataclass
class Table:
    header_line: int  # 구분 행의 0부터 센 줄 번호(머리 행은 그 윗줄)
    header: List[str]
    rows: List[Tuple[int, List[str]]] = field(default_factory=list)


@dataclass(eq=False)
class Doc:
    path: Path
    rel: str
    lines: List[str]
    in_fence: List[bool]
    skip: List[bool]
    tables: List[Table] = field(default_factory=list)
    table_rows: List[int] = field(default_factory=list)  # 각 표의 머리 행 줄(0부터), tables와 같은 순서
    headings: List[Tuple[int, int, str]] = field(default_factory=list)  # (줄, 수준, 글)
    fences: List[Tuple[int, int]] = field(default_factory=list)  # (여는 줄, 닫는 줄)
    heading_level: Dict[int, int] = field(default_factory=dict)
    heading_idx: List[int] = field(default_factory=list)
    def_headings: Set[int] = field(default_factory=set)  # RULE/TEST를 정의하는 제목 줄


@dataclass(eq=False)
class Def:
    token: str
    rel: str
    line: int  # 1부터
    form: str
    doc: Doc


@dataclass
class ConstDef:
    value: str
    unit: str
    rel: str
    line: int


@dataclass
class RangeNote:
    kind: str  # large | reverse
    text: str
    token: str
    count: int


@dataclass
class IdIndex:
    defs: Dict[str, List[Def]] = field(default_factory=dict)
    refs: List[Tuple[str, str, int]] = field(default_factory=list)
    notes: List[Finding] = field(default_factory=list)
    consts: Dict[str, List[ConstDef]] = field(default_factory=dict)
    rule_index: List[Tuple[str, Doc, int]] = field(default_factory=list)


def split_cells(line: str) -> List[str]:
    s = line.strip()
    parts = SPLIT_PIPE.split(s)
    if s.startswith("|"):
        parts = parts[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        parts = parts[:-1]
    return parts


def is_delimiter_row(line: str) -> bool:
    if "|" not in line or "-" not in line:
        return False
    cells = split_cells(line)
    return bool(cells) and all(DELIM_CELL.match(c) for c in cells)


def cell_text(cell: str) -> str:
    return cell.strip().strip("*` ").strip()


def norm_label(text: str) -> str:
    return re.sub(r"[\s_\-*`]+", "", text).lower()


def indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" \t"))


def load_doc(path: Path, root: Path) -> Tuple[Optional[Doc], Optional[Finding]]:
    rel = path.relative_to(root).as_posix()
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        return None, Finding("read", rel, 0, f"UTF-8로 읽을 수 없음: {exc.reason}")
    except OSError as exc:
        return None, Finding("read", rel, 0, f"읽기 실패: {exc}")
    lines = re.split(r"\r\n|\n|\r", text)
    in_fence: List[bool] = []
    skip: List[bool] = []
    headings: List[Tuple[int, int, str]] = []
    fences: List[Tuple[int, int]] = []
    fence_char = ""
    fence_len = 0
    fence_start = -1
    block_skip = False
    for idx, line in enumerate(lines):
        m = FENCE_OPEN.match(line)
        inside = bool(fence_char)
        if fence_char:
            if m and m.group(1)[0] == fence_char and len(m.group(1)) >= fence_len \
                    and line.strip().strip(fence_char) == "":
                fences.append((fence_start, idx))
                fence_char, fence_len = "", 0
        elif m:
            fence_char, fence_len = m.group(1)[0], len(m.group(1))
            fence_start = idx
            inside = True
        in_fence.append(inside)
        if not inside:
            h = HEADING.match(line)
            if h:
                headings.append((idx, len(h.group(1)), h.group(2).strip()))
        marker = MARKER.search(line)
        line_skip = block_skip
        if marker:
            kind = marker.group(1)
            if kind == "ignore":
                line_skip = True
            elif kind == "ignore-begin":
                block_skip = True
                line_skip = True
            else:
                line_skip = True
                block_skip = False
        skip.append(line_skip)
    if fence_char:
        fences.append((fence_start, len(lines) - 1))
    doc = Doc(path, rel, lines, in_fence, skip, headings=headings, fences=fences)
    doc.heading_idx = [h[0] for h in headings]
    doc.heading_level = {h[0]: h[1] for h in headings}
    return doc, None


def scan_tables(doc: Doc) -> List[Finding]:
    """표를 찾아 doc.tables에 담고 열 수 불일치를 돌려준다."""
    findings: List[Finding] = []
    lines, in_fence = doc.lines, doc.in_fence
    n = len(lines)
    i = 1
    while i < n:
        if (not in_fence[i] and not in_fence[i - 1] and is_delimiter_row(lines[i])
                and "|" in lines[i - 1] and lines[i - 1].strip()):
            ncols = len(split_cells(lines[i]))
            header = split_cells(lines[i - 1])
            table = Table(i, header)
            if len(header) != ncols:
                findings.append(Finding(
                    "table", doc.rel, i,
                    f"머리 행 {len(header)}열, 구분 행 {ncols}열"))
            j = i + 1
            while j < n and not in_fence[j] and lines[j].strip() and "|" in lines[j]:
                cells = split_cells(lines[j])
                table.rows.append((j + 1, cells))
                if len(cells) != ncols:
                    findings.append(Finding(
                        "table", doc.rel, j + 1,
                        f"표는 {ncols}열인데 이 행은 {len(cells)}열"))
                j += 1
            doc.tables.append(table)
            doc.table_rows.append(i - 1)
            i = j
            continue
        i += 1
    return findings


def range_pattern(core: str, named: bool) -> str:
    full = f"(?P<full>{core})" if named else f"(?:{core})"
    short = r"(?P<short>_?[A-Z]*[0-9]+)" if named else r"(?:_?[A-Z]*[0-9]+)"
    return rf"[`*]*{RANGE_SEP}[`*]*(?:{full}|{short})(?![A-Za-z0-9_])"


class IdMatcher:
    def __init__(self, prefixes: Sequence[str]):
        alt = "|".join(sorted(prefixes, key=len, reverse=True))
        core = rf"(?:{alt})_[A-Z0-9][A-Z0-9_]*[A-Z0-9]"
        self.find = re.compile(rf"(?<![A-Za-z0-9_])({core})(?![A-Za-z0-9_])")
        self.range_tail = re.compile(range_pattern(core, True))
        tail = f"(?:{range_pattern(core, False)})?"
        self.first_cell = re.compile(rf"^[\s*`]*({core}){tail}[\s*`]*(?:[(（\[].*)?$")
        self.bullet = re.compile(
            rf"^\s*(?:[-*+]|\d+[.)])\s+[*`]*({core}){tail}(?:\s*[(（][^)）]*[)）])?"
            r"(?:[*`]*\s*[:：]|\s*[:：][*`]*)")
        self.heading = re.compile(rf"^[*`]*({core})(?![A-Za-z0-9_])")
        self.yaml = re.compile(
            rf"^\s*(?:-\s+)?(?:{YAML_KEYS})\s*:\s*[\"']?({core})[\"']?\s*(?:#.*)?$")

    @staticmethod
    def is_placeholder(token: str) -> bool:
        return bool(PLACEHOLDER_TAIL.match(token.rsplit("_", 1)[-1]))

    @staticmethod
    def is_id(token: str) -> bool:
        tail = token.rsplit("_", 1)[-1]
        if PLACEHOLDER_TAIL.match(tail):
            return False
        return not (token.split("_", 1)[0] in NUMBERED_PREFIXES and not tail.isdigit())

    def expand(self, text: str, token: str, end: int) -> Tuple[List[str], Optional[RangeNote], int]:
        """text[end:] 앞에 범위 꼬리가 있으면 token을 낱개로 펼친다.

        (ID 목록, 경고, 소비한 끝 위치)를 돌려준다. 범위가 아니면 ([token], None, end).
        자릿수(앞 0)는 시작 번호의 것을 따른다.
        """
        m = self.range_tail.match(text, end)
        hm = TRAILING_DIGITS.match(token)
        if not m or not hm:
            return [token], None, end
        head, digits = hm.groups()
        full, short = m.group("full"), m.group("short")
        if full:
            fm = TRAILING_DIGITS.match(full)
            if not fm or fm.group(1) != head:
                return [token], None, end
            end_digits = fm.group(2)
        else:
            sm = re.match(r"^_?([A-Z]*)(\d+)$", short)
            letters, end_digits = sm.groups()
            if letters and letters != re.search(r"[A-Z]*$", head).group(0):
                return [token], None, end
        first, last = int(digits), int(end_digits)
        label = token + re.sub(r"[`*]", "", text[end:m.end()])  # 경고에 보일 글: `ID~끝`
        if last < first:
            return [token], RangeNote("reverse", label, token, 0), end
        count = last - first + 1
        if count > MAX_RANGE:
            return [token], RangeNote("large", label, token, count), end
        width = len(digits)
        return [f"{head}{n:0{width}d}" for n in range(first, last + 1)], None, m.end()

    def scan(self, line: str) -> Tuple[List[str], List[RangeNote]]:
        """한 줄의 ID 출현을 모은다. 범위는 낱개로 펼친다."""
        tokens: List[str] = []
        notes: List[RangeNote] = []
        pos = 0
        for m in self.find.finditer(line):
            if m.start() < pos:
                continue  # 앞 범위의 끝 ID로 이미 소비함
            token = m.group(1)
            if not self.is_id(token):
                continue
            toks, note, pos = self.expand(line, token, m.end(1))
            tokens.extend(toks)
            if note:
                notes.append(note)
            pos = max(pos, m.end(1))
        return tokens, notes

    def occurrences(self, line: str) -> List[str]:
        return self.scan(line)[0]


# ---------------------------------------------------------------- 상수 값

def norm_number(text: str) -> str:
    try:
        d = Decimal(text.replace(",", "").replace("_", ""))
    except InvalidOperation:
        return text
    s = format(d.normalize(), "f")
    return "0" if s in ("-0", "") else s


def split_value_unit(raw: str) -> Tuple[str, str]:
    raw = raw.strip().strip("`*").strip()
    m = NUMBER_UNIT.match(raw)
    if m:
        return norm_number(m.group(1)), m.group(2).lower()
    return re.sub(r"\s+", " ", raw).casefold(), ""


def parse_inline_value(rest: str) -> Tuple[Optional[str], str]:
    """`CONST_X` = 뒤의 글에서 값과 단위를 읽는다. 읽을 수 없으면 (None, "")."""
    rest = rest.lstrip()
    if rest.startswith("`"):
        end = rest.find("`", 1)
        if end < 0:
            return None, ""
        raw = rest[1:end].strip()
        if not raw or "CONST_" in raw:
            return None, ""
        value, unit = split_value_unit(raw)
        if not unit:
            um = re.match(r"\s?([A-Za-zµ°%/]+)", rest[end + 1:])
            unit = um.group(1).lower() if um else ""
        return value, unit
    m = NUMBER_UNIT_PREFIX.match(rest)
    if m:
        return norm_number(m.group(1)), (m.group(2) or "").lower()
    m = BARE_VALUE.match(rest)
    if m and not m.group(0).startswith("CONST_"):
        return m.group(0).casefold(), ""
    return None, ""


def looks_like_value(raw: str) -> bool:
    text = raw.strip()
    if re.fullmatch(r"`[^`]+`", text):
        return True
    text = text.strip("*` ")
    return bool(NUMBER_UNIT.match(text))


def const_row_value(table: Table, cells: List[str]) -> Optional[Tuple[str, str]]:
    names = [norm_label(c) for c in table.header]
    value_idx = next((i for i, n in enumerate(names)
                      if n in {norm_label(h) for h in CONST_VALUE_HEADERS}), None)
    unit_idx = next((i for i, n in enumerate(names)
                     if n in {norm_label(h) for h in CONST_UNIT_HEADERS}), None)
    if value_idx is None:
        if len(cells) < 2 or not looks_like_value(cells[1]):
            return None
        value_idx = 1
    if value_idx >= len(cells) or not cell_text(cells[value_idx]):
        return None
    value, unit = split_value_unit(cells[value_idx])
    if unit_idx is not None and unit_idx < len(cells) and cell_text(cells[unit_idx]):
        unit = cell_text(cells[unit_idx]).lower()
    return value, unit


# ---------------------------------------------------------------- ID 수집

def collect_ids(docs: List[Doc], matcher: IdMatcher) -> IdIndex:
    """정의 위치, 모든 출현(범위는 펼침), 상수 값, RULE 색인 행을 모은다."""
    ids = IdIndex()
    yaml_defs: Dict[str, List[Def]] = {}
    seen_notes: Set[Tuple[str, int, str]] = set()

    def note(doc: Doc, lineno: int, rn: RangeNote) -> None:
        key = (doc.rel, lineno, rn.text)
        if key in seen_notes:
            return
        seen_notes.add(key)
        if rn.kind == "large":
            msg = f"범위 '{rn.text}'가 {rn.count}개라 펼치지 않음(한도 {MAX_RANGE}, 앞 ID만 봄)"
        else:
            msg = f"범위 '{rn.text}'의 끝 번호가 시작보다 작아 펼치지 않음(앞 ID만 봄)"
        ids.notes.append(Finding("range", doc.rel, lineno, msg, "warn", rn.token))

    def define(tokens: List[str], form: str, doc: Doc, lineno: int) -> None:
        for token in tokens:
            prefix = token.split("_", 1)[0]
            if not matcher.is_id(token) or form not in FORMS.get(prefix, ALL_FORMS):
                continue
            spots = (yaml_defs if form == "yaml" else ids.defs).setdefault(token, [])
            if not any(d.rel == doc.rel and d.line == lineno for d in spots):
                spots.append(Def(token, doc.rel, lineno, form, doc))
            if form == "heading" and prefix in BLOCK_PREFIXES:
                doc.def_headings.add(lineno - 1)

    def define_at(m: re.Match, text: str, form: str, doc: Doc, lineno: int) -> None:
        tokens, rn, _ = matcher.expand(text, m.group(1), m.end(1))
        if rn:
            note(doc, lineno, rn)
        define(tokens, form, doc, lineno)

    for doc in docs:
        for idx, line in enumerate(doc.lines):
            lineno = idx + 1
            if doc.in_fence[idx]:
                m = matcher.yaml.match(line)
                if m:
                    define([m.group(1)], "yaml", doc, lineno)
            else:
                h = HEADING.match(line)
                if h:
                    text = HEADING_NUMBER.sub("", h.group(2).strip(), count=1)
                    m = matcher.heading.match(text)
                    if m:
                        define_at(m, text, "heading", doc, lineno)
                m = matcher.bullet.match(line)
                if m:
                    define_at(m, line, "bullet", doc, lineno)
                if not doc.skip[idx]:
                    for cm in BODY_CONST.finditer(line):
                        value, unit = parse_inline_value(line[cm.end():])
                        if value is not None and matcher.is_id(cm.group(1)):
                            define([cm.group(1)], "const", doc, lineno)
                            ids.consts.setdefault(cm.group(1), []).append(
                                ConstDef(value, unit, doc.rel, lineno))
            if not doc.skip[idx]:
                tokens, notes = matcher.scan(line)
                for token in tokens:
                    ids.refs.append((token, doc.rel, lineno))
                for rn in notes:
                    note(doc, lineno, rn)
        for table in doc.tables:
            for lineno, cells in table.rows:
                if not cells:
                    continue
                m = matcher.first_cell.match(cells[0])
                if not m:
                    continue
                tokens, rn, _ = matcher.expand(cells[0], m.group(1), m.end(1))
                if rn:
                    note(doc, lineno, rn)
                for token in tokens:
                    if token.startswith("RULE_") and matcher.is_id(token):
                        ids.rule_index.append((token, doc, lineno))
                define(tokens, "table", doc, lineno)
                if m.group(1).startswith("CONST_") and not doc.skip[lineno - 1]:
                    cv = const_row_value(table, cells)
                    if cv:
                        ids.consts.setdefault(m.group(1), []).append(
                            ConstDef(cv[0], cv[1], doc.rel, lineno))
    # YAML 키는 제목·표·목록에 정의가 없을 때만 정의로 센다(제목 밑에 YAML을 다시 적는 경우).
    for token, spots in yaml_defs.items():
        if token not in ids.defs:
            ids.defs[token] = spots
    return ids


# ---------------------------------------------------------------- 정의 블록

def section_end(doc: Doc, start: int) -> int:
    """제목 줄 start가 여는 절의 끝(제외). 같거나 높은 수준의 제목이나 다른 RULE/TEST 정의 제목에서 끝난다."""
    level = doc.heading_level.get(start, 6)
    k = bisect_right(doc.heading_idx, start)
    for h in doc.heading_idx[k:]:
        if doc.heading_level[h] <= level or h in doc.def_headings:
            return h
    return len(doc.lines)


def bullet_end(doc: Doc, start: int) -> int:
    lines = doc.lines
    base = indent_of(lines[start])
    j, n = start + 1, len(lines)
    while j < n:
        if not lines[j].strip():
            k = j + 1
            while k < n and not lines[k].strip():
                k += 1
            if k < n and indent_of(lines[k]) > base:
                j = k
                continue
            break
        if indent_of(lines[j]) > base:
            j += 1
            continue
        break
    return j


def def_block(d: Def) -> Tuple[int, int]:
    """정의가 차지하는 줄 범위 [시작, 끝)(0부터)."""
    i = d.line - 1
    if d.form == "heading":
        return i, section_end(d.doc, i)
    if d.form == "bullet":
        return i, bullet_end(d.doc, i)
    if d.form == "yaml":
        for a, b in d.doc.fences:
            if a <= i <= b:
                return a, b + 1
    return i, i + 1


# ---------------------------------------------------------------- 규칙 필수 항목

def canonical_field(raw: str) -> str:
    """`stage`·`구현단계` 같은 표기를 기본 이름(`구현 단계`)으로 맞춘다. 모르는 이름은 그대로 둔다."""
    canon = {norm_label(a): name for name, al in FIELD_ALIASES.items() for a in al}
    return canon.get(norm_label(raw), raw.strip())


def build_field_specs(names: Sequence[str]) -> Dict[str, Tuple[re.Pattern, Set[str]]]:
    specs: Dict[str, Tuple[re.Pattern, Set[str]]] = {}
    for raw in names:
        name = canonical_field(raw)
        aliases = FIELD_ALIASES.get(name, (name,))
        alts = []
        for a in aliases:
            words = [re.escape(w) for w in re.split(r"[\s_\-]+", a.strip()) if w]
            alts.append(r"[\s_\-]*".join(words))
        prefix = r"(?:^[\s>*+\-]*(?:\d+[.)]\s+)?|[;·,/|.。(（]\s*)"
        pattern = (rf"{prefix}[*`_]*(?:{'|'.join(alts)})[*`_]*"
                   r"(?:\s*[(（][^)）]{0,30}[)）])?[*`_]*\s*[:：]")
        specs[name] = (re.compile(pattern, re.I), {norm_label(a) for a in aliases})
    return specs


def clean_value(text: str) -> str:
    value = re.sub(r"[*`]", "", text).strip()
    value = re.split(r"\s+[·;|]\s+", value)[0].strip()
    return value[:60]


def extract_fields(doc: Doc, start: int, end: int,
                   specs: Dict[str, Tuple[re.Pattern, Set[str]]]) -> Dict[str, str]:
    """줄 범위 안의 `항목: 값` 줄, 항목 이름 표(세로), 머리 행에 항목 이름이 있는 표(가로), YAML 키를 읽는다."""
    found: Dict[str, str] = {}
    for i in range(start, min(end, len(doc.lines))):
        line = doc.lines[i]
        for name, (rx, _) in specs.items():
            if name not in found:
                m = rx.search(line)
                if m:
                    found[name] = clean_value(line[m.end():])
    for table in doc.tables[bisect_left(doc.table_rows, start):bisect_left(doc.table_rows, end)]:
        for lineno, cells in table.rows:
            if not (start <= lineno - 1 < end) or not cells:
                continue
            key = norm_label(cells[0])
            for name, (_, aliases) in specs.items():
                if name not in found and key in aliases:
                    found[name] = clean_value(cells[1]) if len(cells) > 1 else ""
        names = [norm_label(c) for c in table.header]
        hits = {name: next(i for i, n in enumerate(names) if n in aliases)
                for name, (_, aliases) in specs.items() if any(n in aliases for n in names)}
        if hits and len(hits) >= min(2, len(specs)) and table.rows:
            row = table.rows[0][1]
            for name, col in hits.items():
                if name not in found:
                    found[name] = clean_value(row[col]) if col < len(row) else ""
    return found


@dataclass
class RuleInfo:
    token: str
    doc: Doc
    line: int
    first: Def
    fields: Dict[str, str]
    tokens: List[str]


def analyze_rules(idx: IdIndex, specs: Dict[str, Tuple[re.Pattern, Set[str]]]) -> List[RuleInfo]:
    """RULE 정의(제목·목록 머리·YAML)마다 항목을 읽는다. 같은 줄이 정의하는 범위 ID는 한 번만 본다."""
    groups: Dict[Tuple[str, int], RuleInfo] = {}
    for token in sorted(idx.defs):
        if not token.startswith("RULE_"):
            continue
        for d in idx.defs[token]:
            if d.form not in ("heading", "bullet", "yaml"):
                continue
            key = (d.rel, d.line)
            if key in groups:
                groups[key].tokens.append(token)
                continue
            start, end = def_block(d)
            groups[key] = RuleInfo(token, d.doc, d.line, d,
                                   extract_fields(d.doc, start, end, specs), [token])
    return sorted(groups.values(), key=lambda r: (r.doc.rel, r.line))


def check_rule_fields(rules: List[RuleInfo], required: Sequence[str]) -> Tuple[List[Finding], Counter]:
    findings: List[Finding] = []
    missing_counts: Counter = Counter()
    for rule in rules:
        if rule.doc.skip[rule.line - 1]:
            continue
        missing = [name for name in required if name not in rule.fields]
        if not missing:
            continue
        missing_counts.update(missing)
        label = rule.token if len(rule.tokens) == 1 else f"{rule.tokens[0]} 외 {len(rule.tokens) - 1}개"
        findings.append(Finding(
            "rule-fields", rule.doc.rel, rule.line,
            f"{label}: 필수 항목 없음 ({', '.join(missing)})", "error", rule.token))
    return findings, missing_counts


# ---------------------------------------------------------------- 상수 값 불일치

def check_consts(consts: Dict[str, List[ConstDef]]) -> List[Finding]:
    findings: List[Finding] = []
    for token, defs in sorted(consts.items()):
        defs = sorted(defs, key=lambda d: (d.rel, d.line))
        values = {d.value for d in defs}
        units = {d.unit for d in defs if d.unit}
        if len(values) <= 1 and len(units) <= 1:
            continue
        groups: Dict[Tuple[str, str], List[str]] = {}
        for d in defs:
            groups.setdefault((d.value, d.unit), []).append(f"{d.rel}:{d.line}")
        parts = [f"{(v + ' ' + u).strip()} ({', '.join(spots)})" for (v, u), spots in groups.items()]
        findings.append(Finding(
            "const-conflict", defs[0].rel, defs[0].line,
            f"{token} 값이 서로 다름: " + " ≠ ".join(parts), "error", token))
    return findings


# ---------------------------------------------------------------- 금지어·금지 동의어

def term_regex(term: str, ignore_case: bool) -> re.Pattern:
    pre = r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", term[:1]) else ""
    post = r"(?![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", term[-1:]) else ""
    return re.compile(pre + re.escape(term) + post, re.I if ignore_case else 0)


def load_deny_files(paths: Sequence[str]) -> List[re.Pattern]:
    out: List[re.Pattern] = []
    for p in paths:
        for raw in Path(p).expanduser().read_text(encoding="utf-8-sig").splitlines():
            term = raw.strip()
            if not term or term.startswith("#"):
                continue
            if term.startswith("re:"):
                out.append(re.compile(term[3:], re.I))
            else:
                out.append(term_regex(term, True))
    return out


def check_deny(docs: List[Doc], layer_re: re.Pattern, patterns: List[re.Pattern]) -> List[Finding]:
    findings: List[Finding] = []
    for doc in docs:
        if not layer_re.search(doc.path.name):
            continue
        for idx, line in enumerate(doc.lines):
            if doc.skip[idx] or EVIDENCE_LINE.match(line):
                continue
            hits = []
            for pat in patterns:
                m = pat.search(line)
                if m and m.group(0) not in hits:
                    hits.append(m.group(0))
            for hit in hits:
                findings.append(Finding(
                    "deny", doc.rel, idx + 1, f"금지어 '{hit}': {line.strip()[:70]}"))
    return findings


@dataclass
class SynonymRule:
    term: str
    key: str
    conditional: bool
    regex: re.Pattern
    upper_ok: bool  # 용어가 소문자·혼합 표기면 본문의 전부 대문자 토큰(KEY, TYPE 같은 식별자)은 건너뛴다


@dataclass
class SynonymTables:
    tables: List[Tuple[Doc, Table]] = field(default_factory=list)
    rules: List[SynonymRule] = field(default_factory=list)
    keys: Set[str] = field(default_factory=set)
    skipped_free_text: int = 0
    skipped_key_conflict: int = 0


def split_top_level(text: str) -> List[str]:
    """`,` `/` `·` `、` `;` `\\|` 로 나눈다. 괄호와 백틱 안은 나누지 않는다."""
    parts: List[str] = []
    buf: List[str] = []
    depth = 0
    in_code = False
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and text[i + 1:i + 2] == "|":
            parts.append("".join(buf))
            buf = []
            i += 2
            continue
        if ch == "`":
            in_code = not in_code
        elif not in_code:
            if ch in "([（【":
                depth += 1
            elif ch in ")]）】":
                depth = max(0, depth - 1)
            elif depth == 0 and ch in ",，/·、;；|":
                parts.append("".join(buf))
                buf = []
                i += 1
                continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return parts


def parse_synonyms(cell: str) -> Tuple[List[Tuple[str, bool]], int]:
    """금지 동의어 칸 → ([(용어, 조건부 여부)], 해석하지 못해 건너뛴 항목 수)."""
    out: List[Tuple[str, bool]] = []
    skipped = 0
    for item in split_top_level(cell):
        item = item.strip()
        notes = NOTE_RE.findall(item)
        term = NOTE_RE.sub("", item).replace("`", "").strip().strip("\"'“”‘’").strip()
        if not term or NONE_WORDS.match(term):
            continue
        if len(term) < 2 or not (ASCII_TERM.match(term) or WORD_TERM.match(term)):
            skipped += 1
            continue
        out.append((term, any(n.strip() and not UNCONDITIONAL_NOTE.search(n) for n in notes)))
    return out, skipped


def find_synonym_tables(docs: List[Doc]) -> SynonymTables:
    result = SynonymTables()
    key_names = {norm_label(h) for h in KEY_HEADERS}
    syn_names = {norm_label(h) for h in SYNONYM_HEADERS}
    pending: List[Tuple[str, str, bool]] = []
    for doc in docs:
        for table in doc.tables:
            names = [norm_label(c) for c in table.header]
            key_idx = next((i for i, n in enumerate(names) if n in key_names), None)
            syn_idx = next((i for i, n in enumerate(names) if n in syn_names), None)
            if key_idx is None or syn_idx is None:
                continue
            result.tables.append((doc, table))
            for _, cells in table.rows:
                if len(cells) <= max(key_idx, syn_idx):
                    continue
                keys = re.findall(r"`([^`]+)`", cells[key_idx]) or [cell_text(cells[key_idx])]
                keys = [k.strip() for k in keys if k.strip()]
                result.keys.update(k.casefold() for k in keys)
                terms, skipped = parse_synonyms(cells[syn_idx])
                result.skipped_free_text += skipped
                for term, cond in terms:
                    pending.append((term, keys[0] if keys else "?", cond))
    seen: Set[str] = set()
    for term, key, cond in pending:
        folded = term.casefold()
        if folded in result.keys:
            result.skipped_key_conflict += 1  # 다른 용어의 키이기도 한 말은 본문에서 가를 수 없다
            continue
        if folded in seen:
            continue
        seen.add(folded)
        upper = term.isupper()  # 대문자로 적은 용어(HP)는 그 표기 그대로만 본다
        result.rules.append(SynonymRule(term, key, cond, term_regex(term, not upper), not upper))
    return result


def inside_compound(line: str, m: re.Match) -> bool:
    """`L1-04-input-ui`, `a/input/b`, `input.md`처럼 이름·경로의 일부로 붙은 출현인가."""
    before, after = line[max(0, m.start() - 1):m.start()], line[m.end():m.end() + 2]
    if before in ("-", "/") or after[:1] in ("-", "/"):
        return True
    return bool(re.match(r"\.[A-Za-z0-9]", after) or (before == "." and m.start() > 1
                                                     and line[m.start() - 2].isalnum()))


def check_synonyms(docs: List[Doc], layer_re: re.Pattern, syn: SynonymTables) -> List[Finding]:
    """무조건 금지 동의어는 줄마다 오류, 조건부(주석이 범위를 좁힌 것)는 파일·용어마다 경고 하나로 묶는다."""
    findings: List[Finding] = []
    if not syn.rules:
        return findings
    table_lines: Dict[str, Set[int]] = {}
    for doc, table in syn.tables:
        spots = table_lines.setdefault(doc.rel, set())
        spots.add(table.header_line - 1)
        spots.add(table.header_line)
        spots.update(lineno - 1 for lineno, _ in table.rows)
    for doc in docs:
        if not layer_re.search(doc.path.name):
            continue
        own = table_lines.get(doc.rel, set())
        soft: Dict[str, List[Tuple[int, str]]] = {}
        for idx, line in enumerate(doc.lines):
            if idx in own or doc.skip[idx] or EVIDENCE_LINE.match(line):
                continue
            hit_terms: Set[str] = set()
            for rule in syn.rules:
                m = next((x for x in rule.regex.finditer(line)
                          if not (rule.upper_ok and x.group(0).isupper())
                          and not (x.group(0).isascii() and inside_compound(line, x))), None)
                if not m or rule.term in hit_terms:
                    continue
                hit_terms.add(rule.term)
                if rule.conditional:
                    soft.setdefault(rule.term, []).append((idx + 1, line))
                    continue
                findings.append(Finding(
                    "synonym", doc.rel, idx + 1,
                    f"금지 동의어 '{m.group(0)}' → `{rule.key}`: {line.strip()[:60]}",
                    "error", rule.key))
        for term, spots in soft.items():
            rule = next(r for r in syn.rules if r.term == term)
            lines = ", ".join(str(n) for n, _ in spots[:8]) + (" ..." if len(spots) > 8 else "")
            findings.append(Finding(
                "synonym", doc.rel, spots[0][0],
                f"조건부 금지 동의어 '{term}' → `{rule.key}` {len(spots)}줄(줄 {lines}): "
                f"용어표 주석의 허용 범위인지 확인", "warn", rule.key))
    findings.sort(key=lambda f: (f.path, f.line))
    return findings


# ---------------------------------------------------------------- 빠지기 쉬운 계약 절

def contract_labels(doc: Doc) -> List[str]:
    """제목, 표 머리 행, 굵은 항목 이름(`- **그리기 순서**: ...`). 코드 블록·ignore 줄은 뺀다."""
    labels = [text for idx, _, text in doc.headings if not doc.skip[idx]]
    labels += [" ".join(t.header) for t, row in zip(doc.tables, doc.table_rows) if not doc.skip[row]]
    for idx, line in enumerate(doc.lines):
        if not doc.in_fence[idx] and not doc.skip[idx]:
            m = BOLD_LABEL.match(line)
            if m:
                labels.append(m.group(1))
    return labels


def check_contracts(layer_docs: List[Doc]) -> Tuple[List[Finding], int]:
    """역할 파일이 있는데 계약 절 이름이 Layer 0~1 어디에도 없으면 경고. (경고, 본 계약 수)를 돌려준다."""
    findings: List[Finding] = []
    owners = {role: next((d for d in layer_docs if rx.search(d.path.name)), None)
              for role, rx in CONTRACT_ROLES.items()}
    labels = [label for d in layer_docs for label in contract_labels(d)]
    checked = 0
    for _key, title, role, pattern, hint in CONTRACTS:
        owner = owners[role]
        if owner is None:
            continue
        checked += 1
        rx = re.compile(pattern, re.I)
        if any(rx.search(label) for label in labels):
            continue
        findings.append(Finding(
            "contracts", owner.rel, 0,
            f"{title}: 제목·표·항목 이름이 Layer 0~1 어디에도 없음. 정할 것: {hint}. "
            f"쓸 것이 없으면 '해당 없음' 절을 둔다", "warn"))
    return findings, checked


# ---------------------------------------------------------------- 최종본·레지스터·DOMAIN

def check_final(docs: List[Doc]) -> List[Finding]:
    findings: List[Finding] = []
    for doc in docs:
        for idx, line in enumerate(doc.lines):
            if doc.skip[idx]:
                continue
            for pat in FINAL_PATTERNS:
                m = pat.search(line)
                if m:
                    findings.append(Finding(
                        "final", doc.rel, idx + 1, f"잔존 '{m.group(0)}': {line.strip()[:70]}"))
    return findings


def find_register(docs: List[Doc], explicit: Optional[str], root: Path) -> Optional[Doc]:
    if explicit:
        target = Path(explicit)
        target = target if target.is_absolute() else root / target
        for doc in docs:
            if doc.path.resolve() == target.resolve():
                return doc
        return None
    for doc in docs:
        if REGISTER_NAME.search(doc.path.name):
            return doc
    return None


def count_u_items(doc: Doc) -> Tuple[List[str], List[str]]:
    """(U 항목 ID 전부, 그중 미확정 ID)를 돌려준다."""
    total: List[str] = []
    pending: List[str] = []
    for table in doc.tables:
        names = [cell_text(c).lower() for c in table.header]
        cls_idx = next((i for i, n in enumerate(names) if n in ("분류", "class", "type", "kind")), None)
        if cls_idx is None:
            continue
        id_idx = names.index("id") if "id" in names else 0
        for lineno, cells in table.rows:
            if len(cells) <= max(cls_idx, id_idx):
                continue
            klass = cells[cls_idx]
            if not U_CLASS.match(klass):
                continue
            ident = cell_text(cells[id_idx])
            if not ANY_ID.match(ident):
                continue
            total.append(ident)
            if PENDING_WORDS.search(klass) or not RESOLVED_WORDS.search(klass):
                pending.append(ident)
    return total, pending


def check_domains(defs: Dict[str, List[Def]], allowed: Sequence[str]) -> List[Finding]:
    findings: List[Finding] = []
    for token, spots in sorted(defs.items()):
        parts = token.split("_")
        if parts[0] in ("RULE", "TEST") and len(parts) >= 3 and parts[1] not in allowed:
            findings.append(Finding(
                "domain", spots[0].rel, spots[0].line,
                f"{token}: DOMAIN '{parts[1]}'이 목록에 없음", id=token))
    return findings


# ---------------------------------------------------------------- 규칙↔테스트 연결

@dataclass
class Trace:
    rules: List[dict]
    rules_without_tests: List[dict]
    tests_without_rules: List[dict]
    tests: int


def block_tokens(doc: Doc, start: int, end: int, matcher: IdMatcher, prefix: str) -> List[str]:
    out: List[str] = []
    for i in range(start, min(end, len(doc.lines))):
        if doc.skip[i]:
            continue
        out.extend(t for t in matcher.scan(doc.lines[i])[0] if t.startswith(prefix + "_"))
    return out


def build_trace(idx: IdIndex, rules: List[RuleInfo], matcher: IdMatcher) -> Trace:
    """TEST 정의 블록이 RULE을 언급하거나 RULE 블록(제목 절·목록 항목·색인 행)이 TEST를 언급하면 연결한다."""
    rule_set = {t for t in idx.defs if t.startswith("RULE_")}
    test_defs = {t: ds for t, ds in idx.defs.items() if t.startswith("TEST_")}
    to_tests: Dict[str, Set[str]] = {t: set() for t in rule_set}
    to_rules: Dict[str, Set[str]] = {t: set() for t in test_defs}

    def link(rule: str, test: str) -> None:
        if rule in to_tests and test in to_rules:
            to_tests[rule].add(test)
            to_rules[test].add(rule)

    for test, ds in test_defs.items():
        for d in ds:
            a, b = def_block(d)
            for rule in block_tokens(d.doc, a, b, matcher, "RULE"):
                link(rule, test)
    for info in rules:
        a, b = def_block(info.first)
        tests = block_tokens(info.doc, a, b, matcher, "TEST")
        for rule in info.tokens:
            for test in tests:
                link(rule, test)
    for rule, doc, lineno in idx.rule_index:
        for test in block_tokens(doc, lineno - 1, lineno, matcher, "TEST"):
            link(rule, test)

    first_info: Dict[str, RuleInfo] = {}
    for info in rules:
        for token in info.tokens:
            first_info.setdefault(token, info)
    rows: List[dict] = []
    for token in sorted(rule_set):
        info = first_info.get(token)
        d = idx.defs[token][0]
        rows.append({
            "id": token, "file": d.rel, "line": d.line,
            "stage": info.fields.get("구현 단계", "") if info else "",
            "status": info.fields.get("상태", "") if info else "",
            "tests": sorted(to_tests[token]),
        })
    return Trace(
        rows,
        [r for r in rows if not r["tests"]],
        [{"id": t, "file": ds[0].rel, "line": ds[0].line}
         for t, ds in sorted(test_defs.items()) if not to_rules[t]],
        len(test_defs))


def md_cell(text: str) -> str:
    """마크다운 표 칸에 넣을 글. 이미 `\\|`로 쓴 파이프가 `\\\\|`가 되지 않게 먼저 풀고 다시 이스케이프한다."""
    return text.replace("\\|", "|").replace("|", "\\|") if text else "-"


def render_trace_md(trace: Trace) -> str:
    out = ["# RULE ↔ TEST 연결표", "",
           f"RULE {len(trace.rules)}개, TEST {trace.tests}개. "
           f"테스트 없는 RULE {len(trace.rules_without_tests)}개, "
           f"RULE을 참조하지 않는 TEST {len(trace.tests_without_rules)}개.", "",
           "| RULE | 정의 | 구현 단계 | 상태 | TEST |", "| --- | --- | --- | --- | --- |"]
    for r in trace.rules:
        tests = ", ".join(f"`{t}`" for t in r["tests"]) or "**없음**"
        out.append(f"| `{r['id']}` | {r['file']}:{r['line']} | {md_cell(r['stage'])} "
                   f"| {md_cell(r['status'])} | {tests} |")
    out += ["", f"## 테스트 없는 RULE ({len(trace.rules_without_tests)})", ""]
    out += [f"- `{r['id']}` ({r['file']}:{r['line']})" for r in trace.rules_without_tests] or ["- 없음"]
    out += ["", f"## RULE을 참조하지 않는 TEST ({len(trace.tests_without_rules)})", ""]
    out += [f"- `{t['id']}` ({t['file']}:{t['line']})" for t in trace.tests_without_rules] or ["- 없음"]
    return "\n".join(out) + "\n"


def trace_json(trace: Trace) -> dict:
    return {
        "rules": trace.rules,
        "rules_without_tests": [r["id"] for r in trace.rules_without_tests],
        "tests_without_rules": trace.tests_without_rules,
        "stats": {"rules": len(trace.rules), "tests": trace.tests,
                  "rules_without_tests": len(trace.rules_without_tests),
                  "tests_without_rules": len(trace.tests_without_rules)},
    }


# ---------------------------------------------------------------- 결정 영향 조회

def nearest_heading(doc: Doc, idx: int) -> str:
    k = bisect_right(doc.heading_idx, idx) - 1
    return doc.headings[k][2] if k >= 0 else ""


def build_impact(docs: List[Doc], idx: IdIndex, matcher: IdMatcher, wanted: Sequence[str]) -> List[dict]:
    """wanted ID마다 모든 출현(정의 포함)과 그 줄이 속한 RULE/TEST/절 제목을 모은다."""
    owners: Dict[str, List[Tuple[int, int, str]]] = {}
    for token, ds in idx.defs.items():
        if token.split("_", 1)[0] in BLOCK_PREFIXES:
            for d in ds:
                a, b = def_block(d)
                owners.setdefault(d.rel, []).append((a, b, token))

    def owner(rel: str, line_idx: int, prefix: str) -> Optional[str]:
        best: Optional[Tuple[int, str]] = None
        for a, b, token in owners.get(rel, ()):
            if token.startswith(prefix + "_") and a <= line_idx < b:
                if best is None or (b - a) < best[0]:
                    best = (b - a, token)
        return best[1] if best else None

    def_spots = {(d.token, d.rel, d.line) for ds in idx.defs.values() for d in ds}
    literal = {w: re.compile(rf"(?<![A-Za-z0-9_]){re.escape(w)}(?![A-Za-z0-9_])") for w in wanted}
    wanted_set = set(wanted)
    hits: Dict[str, List[dict]] = {w: [] for w in wanted}
    for doc in docs:
        for i, line in enumerate(doc.lines):
            found = [t for t in dict.fromkeys(matcher.scan(line)[0]) if t in wanted_set]
            for token in found:
                hits[token].append({
                    "file": doc.rel, "line": i + 1,
                    "kind": "정의" if (token, doc.rel, i + 1) in def_spots else "참조",
                    "rule": owner(doc.rel, i, "RULE"), "test": owner(doc.rel, i, "TEST"),
                    "section": nearest_heading(doc, i),
                    "text": line.strip()[:80],
                    "via_range": literal[token].search(line) is None,
                    "ignored": doc.skip[i],
                })
    return [{
        "id": w, "count": len(hits[w]),
        "files": sorted({h["file"] for h in hits[w]}),
        "hits": hits[w],
    } for w in wanted]


def render_impact_md(result: List[dict]) -> str:
    out: List[str] = []
    for item in result:
        defs = sum(1 for h in item["hits"] if h["kind"] == "정의")
        out += [f"# 결정 영향 조회: {item['id']}", ""]
        if not item["hits"]:
            out += ["참조 없음. ID 철자를 확인한다.", ""]
            continue
        out += [f"{item['count']}곳(정의 {defs}곳), 파일 {len(item['files'])}개: "
                + ", ".join(item["files"]), "",
                "| 위치 | 구분 | RULE | TEST | 절 제목 | 줄 |", "| --- | --- | --- | --- | --- | --- |"]
        for h in item["hits"]:
            mark = h["kind"]
            if h["via_range"]:
                mark += "(범위)"
            if h["ignored"]:
                mark += "(ignore)"
            out.append(f"| {h['file']}:{h['line']} | {mark} | {md_cell(h['rule'] or '')} "
                       f"| {md_cell(h['test'] or '')} | {md_cell(h['section'])} "
                       f"| {md_cell(h['text'])} |")
        out.append("")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- 출력

GROUPS = (
    ("read", "파일 읽기"),
    ("id-duplicate", "ID 중복 정의"),
    ("id-undefined", "ID 미정의 참조"),
    ("range", "ID 범위 표기"),
    ("domain", "DOMAIN 목록 밖 ID"),
    ("deny", "Layer 0~1 금지어"),
    ("synonym", "Layer 0~1 금지 동의어"),
    ("rule-fields", "규칙 필수 항목"),
    ("const-conflict", "상수 값 불일치"),
    ("trace", "규칙 테스트 연결(--require-tests)"),
    ("contracts", "빠지기 쉬운 계약 절"),
    ("table", "표 열 수 불일치"),
    ("final", "최종본 잔존 (OPEN_·미확정)"),
    ("register", "결정 레지스터"),
)


class Parser(argparse.ArgumentParser):
    def error(self, message: str):  # 종료 코드를 0/1로 맞춘다
        self.print_usage(sys.stderr)
        sys.stderr.write(f"{self.prog}: 오류: {message}\n")
        sys.exit(1)


def build_parser() -> argparse.ArgumentParser:
    p = Parser(description="GDD 폴더 검사: ID 중복·미정의·범위, Layer 0~1 금지어·금지 동의어, "
                           "규칙 필수 항목, 상수 값 불일치, 표 열 수, 잔존 표기, 결정 레지스터, "
                           "빠지기 쉬운 계약 절(경고). "
                           "--trace(규칙↔테스트 연결표)와 --impact(결정 영향 조회)는 단독 실행 모드다.")
    p.add_argument("folder", help="GDD 폴더")
    p.add_argument("--final", action="store_true",
                   help="최종본 검사: OPEN_ ID·'미확정' 잔존과 미확정 U 항목을 오류로 본다")
    p.add_argument("--json", action="store_true",
                   help='JSON 출력: {"errors":[...],"warnings":[...],"stats":{...}}. '
                        "항목마다 check·file·line·message·id. --trace·--impact와 함께 쓰면 그 결과를 JSON으로 낸다")
    p.add_argument("--deny", action="append", default=[], metavar="FILE",
                   help="추가 금지어 파일(한 줄에 하나, # 주석, re: 로 시작하면 정규식, 대소문자 무시). 여러 번 쓸 수 있다")
    p.add_argument("--no-default-deny", action="store_true", help="기본 금지어 목록을 쓰지 않는다")
    p.add_argument("--layer-pattern", default=LAYER_PATTERN, metavar="REGEX",
                   help=f"금지어·금지 동의어를 검사할 파일 이름 정규식(기본 {LAYER_PATTERN})")
    p.add_argument("--prefixes", default=",".join(DEFAULT_PREFIXES), metavar="LIST",
                   help="미정의 참조를 볼 ID 접두사(쉼표 구분). 기본: " + ",".join(DEFAULT_PREFIXES))
    p.add_argument("--unique-prefixes", default=",".join(DEFAULT_UNIQUE), metavar="LIST",
                   help="중복 정의를 볼 접두사(--prefixes 안에서만). 기본: " + ",".join(DEFAULT_UNIQUE))
    p.add_argument("--domains", default="", metavar="LIST",
                   help="RULE_/TEST_ ID의 DOMAIN 허용 목록(쉼표 구분). 없으면 검사하지 않는다")
    p.add_argument("--rule-fields", default=",".join(DEFAULT_RULE_FIELDS), metavar="LIST",
                   help="RULE 정의마다 있어야 하는 항목(쉼표 구분). 기본: " + ",".join(DEFAULT_RULE_FIELDS)
                        + ". 빈 문자열이면 검사하지 않는다")
    p.add_argument("--require-tests", action="store_true",
                   help="RULE을 참조하는 TEST가 없으면 오류로 본다(기본은 정보로만 표시)")
    p.add_argument("--trace", action="store_true",
                   help="단독 실행: RULE↔TEST 연결표를 마크다운으로 낸다(--json이면 JSON)")
    p.add_argument("--impact", metavar="ID[,ID]",
                   help="단독 실행: DEC_/REG_ ID를 참조하는 모든 파일:줄과 그 줄의 RULE/TEST/절 제목을 낸다")
    p.add_argument("--skip", default="", metavar="LIST",
                   help="건너뛸 새 검사(쉼표 구분): " + ",".join(SKIPPABLE))
    p.add_argument("--register", metavar="FILE",
                   help="결정 레지스터 파일(기본: 이름에 decision·register·결정이 든 파일)")
    p.add_argument("--all", action="store_true", help="항목별 출력 제한(20건)을 풀고 전부 보인다")
    return p


def format_spots(spots: List[Def]) -> str:
    return ", ".join(f"{d.rel}:{d.line}" for d in spots)


def split_list(text: str) -> List[str]:
    return [x.strip() for x in text.split(",") if x.strip()]


def finding_json(f: Finding) -> dict:
    return {"check": f.check, "file": f.path, "line": f.line, "message": f.message, "id": f.id}


def emit_json(out, data: dict) -> None:
    out.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def load_all(root: Path) -> Tuple[List[Doc], List[Finding]]:
    findings: List[Finding] = []
    docs: List[Doc] = []
    for path in sorted(root.rglob("*.md")):
        if any(part.startswith(".") for part in path.relative_to(root).parts):
            continue
        doc, err = load_doc(path, root)
        if err:
            findings.append(err)
            continue
        docs.append(doc)
        findings.extend(scan_tables(doc))
    return docs, findings


def run(argv: Optional[Sequence[str]] = None, out=None) -> int:
    out = out or sys.stdout
    args = build_parser().parse_args(argv)
    root = Path(args.folder).expanduser()
    if not root.is_dir():
        print(f"폴더가 아닙니다: {root}", file=sys.stderr)
        return 1

    prefixes = split_list(args.prefixes)
    bad = [x for x in prefixes if not re.fullmatch(r"[A-Z][A-Z0-9]*", x)]
    if bad:
        print(f"접두사는 대문자·숫자만 쓸 수 있습니다: {', '.join(bad)}", file=sys.stderr)
        return 1
    skip_checks = set(split_list(args.skip))
    unknown = sorted(skip_checks - set(SKIPPABLE))
    if unknown:
        print(f"--skip에 알 수 없는 검사: {', '.join(unknown)} (가능: {', '.join(SKIPPABLE)})",
              file=sys.stderr)
        return 1
    if args.impact and args.trace:
        print("--impact와 --trace는 함께 쓸 수 없습니다", file=sys.stderr)
        return 1
    wanted: List[str] = []
    if args.impact is not None:
        wanted = [x.strip("` ") for x in split_list(args.impact)]
        invalid = [x for x in wanted if not ANY_ID.match(x)]
        if not wanted or invalid:
            print(f"--impact에는 ID(예: DEC_D03)를 쉼표로 적는다: {', '.join(invalid) or '(비어 있음)'}",
                  file=sys.stderr)
            return 1
    required_fields = list(dict.fromkeys(canonical_field(x) for x in split_list(args.rule_fields)))
    try:
        layer_re = re.compile(args.layer_pattern)
        deny_patterns = [] if args.no_default_deny else [term_regex(t, False) for t in DEFAULT_DENY]
        deny_patterns += load_deny_files(args.deny)
    except (re.error, OSError, UnicodeDecodeError) as exc:
        print(f"옵션 오류: {exc}", file=sys.stderr)
        return 1

    docs, findings = load_all(root)
    read_errors = [f for f in findings if f.check == "read"]
    field_specs = build_field_specs(list(dict.fromkeys(list(DEFAULT_RULE_FIELDS) + required_fields)))
    trace_matcher = IdMatcher(("RULE", "TEST"))

    # ---- 단독 실행: 결정 영향 조회
    if wanted:
        prefix_set = list(dict.fromkeys(list(DEFAULT_PREFIXES) + prefixes + ["RULE", "TEST"]
                                        + [w.split("_", 1)[0] for w in wanted]))
        matcher = IdMatcher(prefix_set)
        result = build_impact(docs, collect_ids(docs, matcher), matcher, wanted)
        for f in read_errors:
            print(f"{f.path}  {f.message}", file=sys.stderr)
        if args.json:
            emit_json(out, {"ids": result})
        else:
            out.write(render_impact_md(result))
        missing = [r["id"] for r in result if not r["hits"]]
        if missing:
            print(f"참조 없음: {', '.join(missing)}", file=sys.stderr)
        return 1 if missing or read_errors else 0

    # ---- 단독 실행: 규칙↔테스트 연결표
    if args.trace:
        tidx = collect_ids(docs, trace_matcher)
        trace = build_trace(tidx, analyze_rules(tidx, field_specs), trace_matcher)
        for f in read_errors:
            print(f"{f.path}  {f.message}", file=sys.stderr)
        if args.json:
            emit_json(out, trace_json(trace))
        else:
            out.write(render_trace_md(trace))
        failed = bool(read_errors)
        if args.require_tests and trace.rules_without_tests:
            print(f"테스트 없는 RULE {len(trace.rules_without_tests)}개 (--require-tests)", file=sys.stderr)
            failed = True
        return 1 if failed else 0

    # ---- 일반 검사
    layer_docs = [d for d in docs if layer_re.search(d.path.name)]
    info_lines: List[str] = []

    # CONST_ 는 --prefixes 에 없어도 값 불일치 검사에 쓰므로 항상 모은다. 미정의 참조는 --prefixes 의 것만 본다.
    matcher = IdMatcher(list(dict.fromkeys(prefixes + ["CONST"])))
    idx = collect_ids(docs, matcher)
    defs, refs = idx.defs, idx.refs
    if "range" not in skip_checks:
        findings.extend(idx.notes)
    unique = set(split_list(args.unique_prefixes))
    for token, spots in sorted(defs.items()):
        if len(spots) > 1 and token.split("_", 1)[0] in unique:
            findings.append(Finding("id-duplicate", spots[0].rel, spots[0].line,
                                    f"{token} 정의 {len(spots)}곳: {format_spots(spots)}", id=token))
    counts = Counter(token for token, _, _ in refs)
    reported = set()
    for token, rel, line in refs:
        if token.split("_", 1)[0] not in prefixes:
            continue
        if token not in defs and token not in reported:
            reported.add(token)
            findings.append(Finding("id-undefined", rel, line,
                                    f"{token} 정의 없음 (참조 {counts[token]}곳)", id=token))
    if args.domains.strip():
        findings.extend(check_domains(defs, split_list(args.domains)))
    findings.extend(check_deny(docs, layer_re, deny_patterns))
    if args.final:
        findings.extend(check_final(docs))

    summary = ", ".join(
        f"{p} {sum(1 for t in defs if t.startswith(p + '_'))}" for p in prefixes
        if any(t.startswith(p + "_") for t in defs))
    info_lines.append(f"ID 정의: {summary or '없음'}")

    # 금지 동의어
    syn = find_synonym_tables(docs)
    if "synonym" not in skip_checks:
        if not syn.tables:
            info_lines.append("금지 동의어: 용어표 없음 (검사 생략)")
        else:
            info_lines.append(
                f"금지 동의어: 용어표 {len(syn.tables)}개, 검사 항목 {len(syn.rules)}개"
                f" (키와 겹쳐 뺀 것 {syn.skipped_key_conflict}개, 해석하지 못해 건너뛴 것 {syn.skipped_free_text}개)")
            findings.extend(check_synonyms(docs, layer_re, syn))

    # 상수
    const_defs = sum(1 for t in defs if t.startswith("CONST_"))
    const_refs = sum(1 for t, _, _ in refs if t.startswith("CONST_"))
    if const_defs or const_refs or idx.consts:
        info_lines.append(f"상수 CONST_: 등록 {const_defs}개, 참조 {const_refs}곳")
    else:
        info_lines.append("상수 CONST_: 등록 없음")
    if "const" not in skip_checks:
        findings.extend(check_consts(idx.consts))

    # 규칙 필수 항목, 규칙↔테스트
    need_rt = all(p in prefixes for p in ("RULE", "TEST"))
    tidx = idx if need_rt else collect_ids(docs, trace_matcher)
    rules = analyze_rules(tidx, field_specs)
    missing_counts: Counter = Counter()
    if required_fields and "rule-fields" not in skip_checks:
        rule_findings, missing_counts = check_rule_fields(rules, required_fields)
        findings.extend(rule_findings)
    trace = build_trace(tidx, rules, trace_matcher)
    if trace.rules or trace.tests:
        info_lines.append(
            f"RULE↔TEST: RULE {len(trace.rules)}개 중 테스트 없는 것 {len(trace.rules_without_tests)}개,"
            f" RULE을 참조하지 않는 TEST {len(trace.tests_without_rules)}개"
            + ("" if args.require_tests else " (--trace로 목록, --require-tests로 오류 처리)"))
    if args.require_tests:
        for r in trace.rules_without_tests:
            findings.append(Finding("trace", r["file"], r["line"],
                                    f"{r['id']}: 이 규칙을 참조하는 TEST 없음", "error", r["id"]))

    # 빠지기 쉬운 계약 절
    contract_missing = 0
    if "contracts" not in skip_checks:
        contract_findings, contracts_checked = check_contracts(layer_docs)
        contract_missing = len(contract_findings)
        findings.extend(contract_findings)
        if contracts_checked:
            info_lines.append(f"계약 절: {contracts_checked}개 중 없는 것 {contract_missing}개")
        else:
            info_lines.append("계약 절: 표현·입력·아이템 파일 없음 (검사 생략)")

    # 결정 레지스터
    register = find_register(docs, args.register, root)
    u_total: List[str] = []
    u_pending: List[str] = []
    if register is None:
        info_lines.append("결정 레지스터: 없음 (검사 생략)")
        if args.register:
            findings.append(Finding("register", args.register, 0, "지정한 결정 레지스터 파일을 찾을 수 없음"))
    else:
        u_total, u_pending = count_u_items(register)
        info_lines.append(
            f"결정 레지스터 {register.rel}: U 항목 {len(u_total)}개, 미확정 {len(u_pending)}개")
        if u_pending:
            findings.append(Finding(
                "register", register.rel, 0, "미확정 U 항목: " + ", ".join(u_pending),
                "error" if args.final else "warn"))

    errors = [f for f in findings if f.severity == "error"]
    warns = [f for f in findings if f.severity == "warn"]

    if args.json:
        stats = {
            "files": len(docs),
            "layer_files": len(layer_docs),
            "ids": {p: sum(1 for t in defs if t.startswith(p + "_")) for p in prefixes},
            "errors": len(errors),
            "warnings": len(warns),
            "rules": len(trace.rules),
            "tests": trace.tests,
            "rules_without_tests": len(trace.rules_without_tests),
            "tests_without_rules": len(trace.tests_without_rules),
            "constants": const_defs,
            "synonym_terms": len(syn.rules),
            "rule_fields_missing": dict(missing_counts),
            "contracts_missing": contract_missing,
            "u_items": len(u_total),
            "u_pending": len(u_pending),
            "result": "fail" if errors else "pass",
        }
        emit_json(out, {"errors": [finding_json(f) for f in errors],
                        "warnings": [finding_json(f) for f in warns], "stats": stats})
        return 1 if errors else 0

    print(f"GDD 검사: {root} (파일 {len(docs)}개, 금지어 검사 대상 {len(layer_docs)}개)", file=out)
    for line in info_lines:
        print(line, file=out)
    limit = None if args.all else 20
    for key, title in GROUPS:
        for severity, label in (("error", "오류"), ("warn", "경고")):
            group = [f for f in findings if f.check == key and f.severity == severity]
            if not group:
                continue
            print(f"\n[{label}] {title} ({len(group)}건)", file=out)
            for f in (group if limit is None else group[:limit]):
                where = f"{f.path}:{f.line}" if f.line else f.path
                print(f"  {where}  {f.message}", file=out)
            if limit is not None and len(group) > limit:
                print(f"  ... 외 {len(group) - limit}건 (--all로 전부 보기)", file=out)

    print(f"\n오류 {len(errors)}건, 경고 {len(warns)}건: {'실패' if errors else '통과'}", file=out)
    return 1 if errors else 0


def configure_streams() -> None:
    """콘솔·파이프·리다이렉트 어디서든 한글이 깨지지 않게 stdout·stderr를 UTF-8로 맞춘다.

    Windows의 cp949 환경은 PYTHONIOENCODING이 없으면 출력이 cp949 바이트가 되어 UTF-8로 읽는 쪽에서 깨진다.
    argparse의 --help와 오류 메시지도 이 스트림으로 나가므로 파싱 전에 호출한다.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_streams()
    return run(argv)


if __name__ == "__main__":
    sys.exit(main())
