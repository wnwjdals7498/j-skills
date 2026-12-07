#!/usr/bin/env python3
"""GDD 폴더를 검사한다.

검사 항목
  1. ID 중복 정의(RULE_, TEST_), 미정의 참조(RULE_, TEST_, DEC_, REG_ 등 접두사 ID)
  2. Layer 0~1 파일의 금지어 (엔진·언어·플랫폼·물리 입력 이름)
  3. 마크다운 표 열 수 불일치
  4. --final: OPEN_ ID와 '미확정' 잔존
  5. 결정 레지스터의 U(사용자 결정) 항목 중 미확정 수

종료 코드: 0 = 오류 없음, 1 = 오류 있음(또는 실행 불가). 표준 라이브러리만 쓴다.
ID를 "정의"로 보는 규칙은 SKILL.md의 "check_gdd.py" 절에 있다.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

# 미정의 참조를 보는 접두사. 다른 접두사(STAT, ACT, EVT ...)는 --prefixes 로 더한다.
DEFAULT_PREFIXES = ("RULE", "TEST", "DEC", "REG")
# 중복 정의를 보는 접두사. DEC_·REG_ 는 결정 로그와 레지스터가 같은 ID를 다시 적기 때문에 뺀다.
DEFAULT_UNIQUE = ("RULE", "TEST")
# 끝이 숫자여야 ID로 본다. `RULE_UI` 같은 DOMAIN 언급은 ID가 아니다.
NUMBERED_PREFIXES = ("RULE", "TEST")
# 정의로 인정하는 형식. RULE_ 는 표 첫 칸을 색인(참조)으로 본다.
ALL_FORMS = frozenset({"heading", "yaml", "bullet", "table"})
FORMS = {"RULE": frozenset({"heading", "yaml", "bullet"})}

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

LAYER_PATTERN = r"^L[01][-_]"
REGISTER_NAME = re.compile(r"decision|register|결정", re.I)

FENCE_OPEN = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
MARKER = re.compile(r"<!--\s*check_gdd:\s*(ignore-begin|ignore-end|ignore)\s*-->")
HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*)$")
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


@dataclass
class Finding:
    check: str
    path: str
    line: int
    message: str
    severity: str = "error"


@dataclass
class Table:
    header_line: int
    header: List[str]
    rows: List[Tuple[int, List[str]]] = field(default_factory=list)


@dataclass
class Doc:
    path: Path
    rel: str
    lines: List[str]
    in_fence: List[bool]
    skip: List[bool]
    tables: List[Table] = field(default_factory=list)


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
    fence_char = ""
    fence_len = 0
    block_skip = False
    for line in lines:
        m = FENCE_OPEN.match(line)
        inside = bool(fence_char)
        if fence_char:
            if m and m.group(1)[0] == fence_char and len(m.group(1)) >= fence_len \
                    and line.strip().strip(fence_char) == "":
                fence_char, fence_len = "", 0
        elif m:
            fence_char, fence_len = m.group(1)[0], len(m.group(1))
            inside = True
        in_fence.append(inside)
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
    return Doc(path, rel, lines, in_fence, skip), None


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
            i = j
            continue
        i += 1
    return findings


class IdMatcher:
    def __init__(self, prefixes: Sequence[str]):
        alt = "|".join(sorted(prefixes, key=len, reverse=True))
        core = rf"(?:{alt})_[A-Z0-9][A-Z0-9_]*[A-Z0-9]"
        self.find = re.compile(rf"(?<![A-Za-z0-9_])({core})(?![A-Za-z0-9_])")
        self.first_cell = re.compile(rf"^[\s*`]*({core})[\s*`]*(?:[(（\[].*)?$")
        self.bullet = re.compile(
            rf"^\s*(?:[-*+]|\d+[.)])\s+[*`]*({core})(?:\s*[(（][^)）]*[)）])?"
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

    def occurrences(self, line: str) -> List[str]:
        return [t for t in self.find.findall(line) if self.is_id(t)]


def collect_ids(docs: List[Doc], matcher: IdMatcher):
    """정의 위치와 모든 출현을 모은다."""
    defs: Dict[str, List[Tuple[str, int]]] = {}
    yaml_defs: Dict[str, List[Tuple[str, int]]] = {}
    refs: List[Tuple[str, str, int]] = []

    def define(token: str, form: str, doc: Doc, lineno: int) -> None:
        if not matcher.is_id(token) or form not in FORMS.get(token.split("_", 1)[0], ALL_FORMS):
            return
        spots = (yaml_defs if form == "yaml" else defs).setdefault(token, [])
        if (doc.rel, lineno) not in spots:
            spots.append((doc.rel, lineno))

    for doc in docs:
        for idx, line in enumerate(doc.lines):
            lineno = idx + 1
            if doc.in_fence[idx]:
                m = matcher.yaml.match(line)
                if m:
                    define(m.group(1), "yaml", doc, lineno)
            else:
                h = HEADING.match(line)
                if h:
                    m = matcher.heading.match(HEADING_NUMBER.sub("", h.group(1).strip(), count=1))
                    if m:
                        define(m.group(1), "heading", doc, lineno)
                m = matcher.bullet.match(line)
                if m:
                    define(m.group(1), "bullet", doc, lineno)
            if not doc.skip[idx]:
                for token in matcher.occurrences(line):
                    refs.append((token, doc.rel, lineno))
        for table in doc.tables:
            for lineno, cells in table.rows:
                if cells:
                    m = matcher.first_cell.match(cells[0])
                    if m:
                        define(m.group(1), "table", doc, lineno)
    # YAML 키는 제목·표·목록에 정의가 없을 때만 정의로 센다(제목 밑에 YAML을 다시 적는 경우).
    for token, spots in yaml_defs.items():
        if token not in defs:
            defs[token] = spots
    return defs, refs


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


def cell_text(cell: str) -> str:
    return cell.strip().strip("*` ").strip()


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


def check_domains(defs, allowed: Sequence[str]) -> List[Finding]:
    findings: List[Finding] = []
    for token, spots in sorted(defs.items()):
        parts = token.split("_")
        if parts[0] in ("RULE", "TEST") and len(parts) >= 3 and parts[1] not in allowed:
            rel, line = spots[0]
            findings.append(Finding(
                "domain", rel, line, f"{token}: DOMAIN '{parts[1]}'이 목록에 없음"))
    return findings


GROUPS = (
    ("read", "파일 읽기"),
    ("id-duplicate", "ID 중복 정의"),
    ("id-undefined", "ID 미정의 참조"),
    ("domain", "DOMAIN 목록 밖 ID"),
    ("deny", "Layer 0~1 금지어"),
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
    p = Parser(description="GDD 폴더 검사: ID 중복·미정의, Layer 0~1 금지어, 표 열 수, 잔존 표기, 결정 레지스터")
    p.add_argument("folder", help="GDD 폴더")
    p.add_argument("--final", action="store_true",
                   help="최종본 검사: OPEN_ ID·'미확정' 잔존과 미확정 U 항목을 오류로 본다")
    p.add_argument("--deny", action="append", default=[], metavar="FILE",
                   help="추가 금지어 파일(한 줄에 하나, # 주석, re: 로 시작하면 정규식, 대소문자 무시). 여러 번 쓸 수 있다")
    p.add_argument("--no-default-deny", action="store_true", help="기본 금지어 목록을 쓰지 않는다")
    p.add_argument("--layer-pattern", default=LAYER_PATTERN, metavar="REGEX",
                   help=f"금지어를 검사할 파일 이름 정규식(기본 {LAYER_PATTERN})")
    p.add_argument("--prefixes", default=",".join(DEFAULT_PREFIXES), metavar="LIST",
                   help="미정의 참조를 볼 ID 접두사(쉼표 구분). 기본: " + ",".join(DEFAULT_PREFIXES))
    p.add_argument("--unique-prefixes", default=",".join(DEFAULT_UNIQUE), metavar="LIST",
                   help="중복 정의를 볼 접두사(--prefixes 안에서만). 기본: " + ",".join(DEFAULT_UNIQUE))
    p.add_argument("--domains", default="", metavar="LIST",
                   help="RULE_/TEST_ ID의 DOMAIN 허용 목록(쉼표 구분). 없으면 검사하지 않는다")
    p.add_argument("--register", metavar="FILE",
                   help="결정 레지스터 파일(기본: 이름에 decision·register·결정이 든 파일)")
    p.add_argument("--all", action="store_true", help="항목별 출력 제한(20건)을 풀고 전부 보인다")
    return p


def format_spots(spots: List[Tuple[str, int]]) -> str:
    return ", ".join(f"{rel}:{line}" for rel, line in spots)


def run(argv: Optional[Sequence[str]] = None, out=None) -> int:
    out = out or sys.stdout
    args = build_parser().parse_args(argv)
    root = Path(args.folder).expanduser()
    if not root.is_dir():
        print(f"폴더가 아닙니다: {root}", file=sys.stderr)
        return 1

    prefixes = [x.strip() for x in args.prefixes.split(",") if x.strip()]
    bad = [x for x in prefixes if not re.fullmatch(r"[A-Z][A-Z0-9]*", x)]
    if bad:
        print(f"접두사는 대문자·숫자만 쓸 수 있습니다: {', '.join(bad)}", file=sys.stderr)
        return 1
    try:
        layer_re = re.compile(args.layer_pattern)
        deny_patterns = [] if args.no_default_deny else [term_regex(t, False) for t in DEFAULT_DENY]
        deny_patterns += load_deny_files(args.deny)
    except (re.error, OSError, UnicodeDecodeError) as exc:
        print(f"옵션 오류: {exc}", file=sys.stderr)
        return 1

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

    layer_docs = [d for d in docs if layer_re.search(d.path.name)]
    print(f"GDD 검사: {root} (파일 {len(docs)}개, 금지어 검사 대상 {len(layer_docs)}개)", file=out)

    matcher = IdMatcher(prefixes)
    defs, refs = collect_ids(docs, matcher)
    unique = {x.strip() for x in args.unique_prefixes.split(",") if x.strip()}
    for token, spots in sorted(defs.items()):
        if len(spots) > 1 and token.split("_", 1)[0] in unique:
            findings.append(Finding("id-duplicate", spots[0][0], spots[0][1],
                                    f"{token} 정의 {len(spots)}곳: {format_spots(spots)}"))
    counts = Counter(token for token, _, _ in refs)
    reported = set()
    for token, rel, line in refs:
        if token not in defs and token not in reported:
            reported.add(token)
            findings.append(Finding("id-undefined", rel, line,
                                    f"{token} 정의 없음 (참조 {counts[token]}곳)"))
    if args.domains.strip():
        findings.extend(check_domains(defs, [x.strip() for x in args.domains.split(",") if x.strip()]))
    findings.extend(check_deny(docs, layer_re, deny_patterns))
    if args.final:
        findings.extend(check_final(docs))

    summary = ", ".join(
        f"{p} {sum(1 for t in defs if t.startswith(p + '_'))}" for p in prefixes
        if any(t.startswith(p + "_") for t in defs))
    print(f"ID 정의: {summary or '없음'}", file=out)

    register = find_register(docs, args.register, root)
    if register is None:
        print("결정 레지스터: 없음 (검사 생략)", file=out)
        if args.register:
            findings.append(Finding("register", args.register, 0, "지정한 결정 레지스터 파일을 찾을 수 없음"))
    else:
        total, pending = count_u_items(register)
        print(f"결정 레지스터 {register.rel}: U 항목 {len(total)}개, 미확정 {len(pending)}개", file=out)
        if pending:
            findings.append(Finding(
                "register", register.rel, 0, "미확정 U 항목: " + ", ".join(pending),
                "error" if args.final else "warn"))

    errors = [f for f in findings if f.severity == "error"]
    warns = [f for f in findings if f.severity == "warn"]
    limit = None if args.all else 20
    for key, title in GROUPS:
        group = [f for f in findings if f.check == key]
        if not group:
            continue
        label = "오류" if any(f.severity == "error" for f in group) else "경고"
        print(f"\n[{label}] {title} ({len(group)}건)", file=out)
        for f in (group if limit is None else group[:limit]):
            where = f"{f.path}:{f.line}" if f.line else f.path
            print(f"  {where}  {f.message}", file=out)
        if limit is not None and len(group) > limit:
            print(f"  ... 외 {len(group) - limit}건 (--all로 전부 보기)", file=out)

    print(f"\n오류 {len(errors)}건, 경고 {len(warns)}건: {'실패' if errors else '통과'}", file=out)
    return 1 if errors else 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    return run(argv)


if __name__ == "__main__":
    sys.exit(main())
