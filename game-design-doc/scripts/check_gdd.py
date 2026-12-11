#!/usr/bin/env python3
"""GDD 폴더를 검사한다.

검사 항목
  1. ID 중복 정의(RULE_, TEST_), 미정의 참조(RULE_, TEST_, DEC_, REG_, CONST_ 등 접두사 ID)
     범위 표기(`TEST_X_001~023` 등)는 낱개로 펼쳐 본다
  2. Layer 0~1 파일의 금지어 (엔진·언어·플랫폼·물리 입력 이름). 영어 문장 속의 흔한 낱말은 경고
  3. Layer 0~1 파일의 금지 동의어 (용어표의 '금지 동의어' 칸)
  4. RULE 정의마다 필수 항목(근거·구현 단계·상태)이 있는지, 상태 값이 정한 낱말로 시작하는지
  5. 같은 CONST_ 이름이 서로 다른 값으로 정의됐는지, 값을 읽지 못한 상수 행(경고)
  6. 마크다운 표 열 수 불일치, 없는 파일로 가는 상대 링크(경고)
  7. --final: OPEN_ ID, '미확정', TBD·{{자리}} 같은 자리표시 잔존
  8. 결정 레지스터의 U(사용자 결정) 항목 중 미확정 수
  9. 빠지기 쉬운 계약 절(경고): 헌장의 모듈 표에서 켠 모듈의 계약 절이 없음.
     모듈 표가 없으면 표현·입력·아이템 파일 이름으로 추측한다
 10. --scale lite|standard|full: 규모별 필수 절(작업 중 경고, --final 오류)
 11. 검사할 Layer 0~1 파일이 하나도 없음(작업 중 경고, --final 오류)

단독 실행 모드
  --trace        RULE↔TEST 연결표(마크다운, --json이면 JSON)
  --impact IDS   DEC_/REG_ ID를 참조하는 모든 파일:줄과 그 줄이 속한 RULE/TEST/절

출력: 사람이 읽는 글(기본) 또는 --json. 종료 코드: 0 = 오류 없음, 1 = 오류 있음(또는 실행 불가).
표준 라이브러리만 쓴다. ID를 "정의"로 보는 규칙과 옵션 설명은 references/checker.md에 있다.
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
from urllib.parse import unquote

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
    "Roblox", "Pygame", "MonoGame", "libGDX", "RPG Maker", "Ren'Py", "PixiJS", "Three.js",
    # 엔진 API
    "MonoBehaviour", "ScriptableObject", "GameObject", "Prefab", "FixedUpdate",
    "Update()", "Time.deltaTime", "Instantiate", "PlayerPrefs", "Mathf",
    "_physics_process", "Rigidbody",
    # 언어·타입
    "C#", "C++", "TypeScript", "JavaScript", "GDScript", "Kotlin", "float",
    # 플랫폼·그래픽 API
    "Android", "iOS", "Windows", "macOS", "Linux", "Steam", "PlayStation",
    "Xbox", "Nintendo", "WebGL", "DirectX", "OpenGL", "Vulkan",
    "유니티", "언리얼", "로블록스", "안드로이드", "아이폰", "플레이스테이션", "엑스박스", "닌텐도",
    # 물리 입력 (논리 액션 ACT_* 로 쓴다)
    "Space", "Enter", "Esc", "Ctrl", "Shift", "WASD",
    "우클릭", "좌클릭",
)
# 띄어쓰기·표기가 여러 가지인 물리 입력 이름
DEFAULT_DENY_PATTERNS = (
    r"마우스\s*(?:왼쪽|오른쪽|가운데|휠)(?:\s*버튼)?", r"(?:왼쪽|오른쪽)\s*클릭",
    r"(?:패드|아날로그|왼쪽|오른쪽)\s*스틱", r"방향\s*키", r"스페이스\s*바", r"엔터\s*키", r"시프트\s*키",
    r"(?<![A-Za-z])(?:(?:left|right|middle)[\s-]click|(?:left|right|middle)\s+mouse\s+button|arrow\s+keys?"
    r"|space\s*bar|d-pad|analog\s+stick)(?![A-Za-z])",
)
# 영어에서 흔한 낱말이기도 한 금지어. 영어 글에서 입력·플랫폼 문맥이 없으면 경고로 낮춘다.
AMBIGUOUS_DENY = frozenset({"Space", "Enter", "Shift", "Windows", "Steam", "Unity", "float"})
INPUT_VERB = (r"press(?:es|ed|ing)?|hold(?:s|ing)?|held|tap(?:s|ped|ping)?|hit(?:s|ting)?|push(?:es|ed|ing)?"
              r"|releas(?:e|es|ed|ing)")
INPUT_CONTEXT = re.compile(INPUT_VERB, re.I)
DENY_CONTEXT = re.compile(
    rf"{INPUT_VERB}|(?:key|button|bar|build|engine|platform|version|port)s?|pc", re.I)
BINDING_HEADER = re.compile(r"키(?!워드)|버튼|\b(?:keys?|buttons?|bindings?)\b", re.I)
# 중립 문서에도 나오는 입력 낱말(예: 최소 터치 영역). 늘 경고만 낸다.
SOFT_DENY = ("터치",)

# 용어표 머리 행에서 칸을 찾는 이름(공백·`*`·`_` 제거, 소문자로 비교)
KEY_HEADERS = ("영문 키", "영문키", "키", "key", "english key", "영문", "용어 키", "용어키")
SYNONYM_HEADERS = ("금지 동의어", "금지동의어", "금지 용어", "금지어", "동의어", "금지 표기",
                   "forbidden synonyms", "forbidden synonym", "forbidden", "banned synonyms")
# 상수표 머리 행
CONST_VALUE_HEADERS = ("값", "value", "기본값", "수치", "val", "default", "상수값",
                       "개수", "수량", "count", "qty", "quantity", "amount")
CONST_UNIT_HEADERS = ("단위", "unit", "units")

# 규칙 필수 항목: 이름 → 같은 뜻으로 인정하는 표기
DEFAULT_RULE_FIELDS = ("근거", "구현 단계", "상태")
FIELD_ALIASES = {
    "근거": ("근거", "evidence", "rationale"),
    "구현 단계": ("구현 단계", "구현단계", "구현_단계", "stage", "impl_stage",
                  "implementation_stage"),
    "상태": ("상태", "status"),
}
# 규칙의 `상태` 값이 시작해야 하는 낱말. 다른 값(상태 이상 설명의 `상태: 젖음`)은 규칙 상태로 보지 않는다.
# 한글은 낱말 뒤에 다른 말이 붙거나(`대기열`) 뜻이 뒤집히면(`확정 전`, `검증 필요`) 인정하지 않는다.
_NOT_YET = r"(?!\s*(?:전|안|못|미|중|필요|예정|아님|아니|대상|불가)(?![가-힣]*\s*[:：]))"
_DONE = r"(?:됨|된|함|했다|됐다|되었다|임|이다|이며|이고|완료)?(?![가-힣])" + _NOT_YET
STATUS_WORDS = (
    # `가설 미검증`·`가설 검증 중`도 가설이다. 아니라고 할 때만 뺀다.
    ("가설", re.compile(r"가설(?:임|이다|이며|이고)?(?![가-힣])(?!\s*아[님니])|hypothesis\b", re.I)),
    # `검증 계획`·`검증 방법`은 끝난 검증이 아니라서 끝났다는 말이 꼭 있어야 한다.
    ("검증됨", re.compile(
        r"검증\s*(?:됨|된|함|했다|됐다|되었다|완료(?:됨|함)?)(?:임|이다|이며|이고)?(?![가-힣])"
        rf"{_NOT_YET}|(?:validated|verified|tested)\b", re.I)),
    ("확정", re.compile(rf"(?:확정|기술\s*기본값){_DONE}|(?:confirmed|decided|accepted|approved|final)\b", re.I)),
    ("대기", re.compile(r"(?:대기|보류)(?:\s*중)?(?:임|이다)?(?![가-힣])(?!\s+(?:시간|화면|상태|동작|자세|줄|칸))"
                      r"|(?:미확정|미결정)(?:임|이다)?(?![가-힣])|(?:pending|open)\b", re.I)),
)
UNDECIDED_STATUS = re.compile(r"미결정")

LAYER_PATTERN = r"^L[01][-_]"
REGISTER_NAME = re.compile(r"decision|register|결정", re.I)
SKIPPABLE = ("range", "synonym", "rule-fields", "const", "contracts", "modules", "links")


@dataclass(frozen=True)
class Module:
    key: str
    title: str
    aliases: Tuple[str, ...] = ()


# 헌장의 모듈 표에 쓰는 이름(references/modules.md와 같은 순서)
MODULES = (
    Module("realtime", "실시간", ("realtime", "real-time")),
    Module("turns", "턴·단계", ("턴", "턴제", "turn", "turns", "turn-based", "turns & phases")),
    Module("space", "공간", ("space", "spatial")),
    Module("opponent", "상대", ("상대·ai", "opponent", "opponents", "enemies", "ai")),
    Module("economy", "진행·경제", ("진행", "경제", "progression", "economy", "progression & economy")),
    Module("narrative", "서사", ("이야기", "narrative", "story")),
    Module("pointer", "포인터·물건 조작", ("포인터", "물건 조작", "pointer", "pointer & items", "drag and drop")),
    Module("sprite2d", "2D 스프라이트", ("2d", "2d sprite", "2d sprites", "sprites")),
    Module("render3d", "3D 표현", ("3d", "3d rendering", "3d presentation")),
    Module("multi", "여럿이", ("multiplayer", "multi", "다인")),
    Module("online", "온라인", ("online", "network", "네트워크")),
    Module("save", "저장", ("세이브", "save", "saving")),
    Module("live", "유료·운영", ("유료", "운영", "monetization", "live ops", "live", "monetization & live ops")),
    Module("analog", "비디지털", ("analog", "tabletop", "non-digital", "physical")),
    Module("remake", "재구현", ("remake", "port", "reimplementation")),
)
MODULE_HEADERS = ("모듈", "module", "modules")
STATE_HEADERS = ("켬·끔", "켬", "on/off", "on", "enabled")
STATE_ON = re.compile(r"켬|켜짐|켠다|on|yes|y|enabled|예|네|[○●✓✔]|o", re.I)
STATE_OFF = re.compile(r"끔|꺼짐|끈다|off|no|n|disabled|아니오|아니요|[✗✘×]|x", re.I)
# 적지 않은 모듈을 한 줄로 끄는 이름
OTHER_MODULES = ("나머지", "others", "other", "the rest")

# 모듈 표가 없을 때만 쓰는 추측: 파일 이름의 낱말 → 역할
CONTRACT_ROLES = {
    "presentation": re.compile(r"present|표현|render|visual(?![\s_-]*novel)|graphic|그래픽|media", re.I),
    "input": re.compile(r"input|입력", re.I),
    "items": re.compile(r"item|아이템|inventory|인벤|가방|equip|장비", re.I),
}


@dataclass(frozen=True)
class Contract:
    """빠지기 쉬운 계약 절. 모듈 표가 있으면 modules, 없으면 role(파일 이름 추측)로 검사할지 정한다.

    Layer 0~1 어느 파일이든 제목·표 머리·굵은 항목 이름에 pattern이 걸리면 있는 것으로 본다.
    없는 것은 경고다(오류가 아니다). role이 없는 계약은 모듈 표가 있을 때만 본다.
    """
    key: str
    title: str
    modules: Tuple[str, ...]
    role: Optional[str]
    pattern: str
    hint: str


CONTRACTS = (
    Contract("draw-order", "그리기 층 순서", ("sprite2d",), "presentation",
             r"그리기\s*(?:층|순서|레이어)|그리는\s*순서|(?:렌더링?|표시|출력)\s*순서|(?:층|레이어)\s*순서"
             r"|draw(?:ing)?\s*order|render(?:ing)?\s*order|z[\s-]?order|layer\s*order",
             "가림막(안개·시야)·효과·투사체·UI 틀의 앞뒤와 월드 창 자르기"),
    Contract("anim-groups", "애니메이션 상태와 그림 그룹", ("sprite2d",), "presentation",
             r"애니메이션|애니|(?<!프로)모션|그림\s*그룹|동작\s*그림|animation",
             "상태마다 그림 그룹·프레임 수·프레임 지속·반복·끝난 뒤 상태"),
    Contract("effect-owner", "효과 소유권", ("sprite2d", "render3d"), "presentation",
             r"(?:효과|이펙트)\s*(?:소유|생성|대응|목록|분리|규칙)|(?:타격|명중|행동별)\s*(?:효과|이펙트)"
             r"|^[\d.\s]*effects?\s*(?:$|[(（:])|effects?\s*(?:owner|ownership|table|rules?|list|mapping)\b"
             r"|(?:hit|attack|action|visual)\s*effects?\b|\bvfx\b",
             "행동 종류마다 생기는 효과·소리와 생기지 않는 효과"),
    Contract("asset-meta", "에셋 기준점·메타데이터", ("sprite2d",), "presentation",
             r"에셋\s*(?:규약|규칙|기준|메타|좌표)|^[\d.\s]*에셋\s*$|보조\s*에셋|자산\s*규약|기준점|피벗|앵커"
             r"|assets?\s*(?:pivots?|anchors?|meta\w*|rules?|conventions?|specs?)\b|\bpivots?\b|\banchors?\b",
             "기준점·좌우 반전 식, 보조 에셋 헤더 값 중 쓰는 것과 무시하는 것"),
    Contract("render-pass", "렌더 순서·가림 처리(3D)", ("render3d",), None,
             r"렌더\s*(?:패스|순서)|오클루전|가림\s*처리|투명체|render\s*pass|occlusion|transparen",
             "불투명·투명·화면 효과의 순서, 시점과 대상 사이 벽의 처리"),
    Contract("anim-blend", "애니메이션 블렌드(3D)", ("render3d",), None,
             r"블렌드|애니메이션|스켈레탈|레이어\s*마스크|animation|blend|skeletal",
             "상태별 클립·전환 시간·상하체 나눔·이동을 애니메이션이 정하는지"),
    Contract("asset-3d", "3D 에셋 스케일·소켓·상세 단계", ("render3d",), None,
             r"스케일|소켓|상세\s*단계|피벗|\blod\b|\bsockets?\b|\bpivots?\b|asset\s*scale",
             "단위 배율·기준점·부착 소켓·상세 단계(LOD)와 예산"),
    Contract("feedback", "상호작용 피드백", ("pointer",), "input",
             r"피드백|호버|마우스\s*오버|포인터\s*오버|(?:오버|선택|대상)\s*(?:강조|표시)"
             r"|강조\s*(?:표시|표|규칙|색|테두리|모양)|하이라이트|hover|highlight|feedback"
             r"|(?:selection|focus)\s*states?\b",
             "대상별 오버·선택·드래그의 시작 조건·모양·층·사라지는 조건·우선순위"),
    Contract("arbitration", "입력 중재", ("pointer",), "input",
             r"입력\s*(?:중재|우선순위|처리\s*순서|영역|차단|해석)|(?:지시|명령)\s*해석|중재|arbitration"
             r"|input\s*(?:priority|priorities|routing|order|precedence)\b",
             "입력 영역, 화면 이동과 월드 명령의 분리, 모달 중 차단, 같은 순간의 처리 순서"),
    Contract("item-handling", "물건 집기·놓기", ("pointer",), "items",
             r"집기|놓기|휴대|드래그|끌어\s*놓|물건\s*조작|아이템\s*조작|carry|drag|pick\s*up",
             "집기·놓기 입력, 집는 순간 원래 칸에서 빠지는지, 커서에 붙는 그림, 놓는 곳별 결과, "
             "들고 있는 동안 막는 입력, 칸 배치, 실패 반응"),
    Contract("save-atomicity", "저장 원자성·손상 복구", ("save",), None,
             r"원자|손상|복구|체크섬|저장\s*(?:정책|안전)|세이브\s*정책|atomic|checksum|corrupt|save\s*recovery",
             "저장 시점·금지 구간, 임시 기록 뒤 바꿔 넣기, 손상 때 백업 복구와 원본 보존"),
    Contract("save-migration", "저장 형식 마이그레이션", ("save",), None,
             r"마이그레이션|스키마\s*(?:버전|변환)|버전\s*(?:호환|변환)|구버전|migration|schema\s*version",
             "버전 번호, 단계 변환(vN → v(N+1)), 변환 전 백업, 더 새로운 버전의 처리"),
    Contract("faucet-sink", "재화 흐름(얻는 곳·쓰는 곳)", ("economy",), None,
             r"생성처|소비처|얻는\s*곳|쓰는\s*곳|유입|유출|(?:재화|자원)\s*흐름|경제\s*순환|faucet|\bsinks?\b",
             "자원별 얻는 곳·쓰는 곳·상한, 사고팔기 역전 금지, 보상이 넘칠 때 처리"),
    Contract("ai-telegraph", "상대의 인지·예고", ("opponent",), None,
             r"인지|예고|어그로|텔레그래프|동시\s*공격|의도\s*(?:표시|공개)|telegraph|aggro|perception|\bintents?\b",
             "인지 조건, 예고 신호와 길이, 함께 공격하는 수의 제한, 쫓기를 그만두는 조건"),
    Contract("net-authority", "네트워크 권한·지연·재접속", ("online",), None,
             r"(?:판정|네트워크|서버|호스트)\s*(?:주체|권한|권위)|동기화|재접속|이탈|롤백"
             r"|authority|reconnect|rollback|netcode",
             "판정 주체, 지연 때 보정, 끊김 유예·대신 두기·다시 들어올 때 맞추기"),
)

# 규모별 필수 절. (이름, 제목·표 머리·굵은 항목·표 첫 칸에서 찾는 정규식)
SEC_PILLAR = ("경험 기둥", r"경험\s*(?:기둥|목표)|기둥|핵심\s*재미|pillar|experience\s*goal")
SEC_LOOP = ("반복 루프", r"루프|반복|loop")
SEC_ACTION = ("플레이어 행동·입력", r"행동|조작|입력|액션|action|control|input")
SEC_RULE = ("핵심 규칙", r"규칙|rules?\b")
SEC_END = ("승패·끝", r"승패|승리|패배|종료|끝|엔딩|\bwin|\blose|victory|ending|end\s*condition|game\s*end")
SEC_SCOPE = ("범위", r"범위|우선순위|scope|priorit")
SEC_TEST = ("가설·플레이테스트", r"가설|플레이테스트|playtest|hypothes")
SEC_AUDIENCE = ("대상 플레이어", r"대상\s*(?:플레이어|과|·|$)|타겟|타깃|세션|audience|target\s*player")
SEC_MODULE = ("모듈 표", "")
SEC_TERMS = ("용어표", r"용어|영문\s*키|glossary")
SEC_DECISION = ("결정 로그·레지스터", r"결정|decision")
SEC_TICK = ("진행 단위와 처리 순서",
            r"진행\s*단위|(?:처리|실행|해결)\s*순서|시간\s*모델|차례|turn\s*(?:order|structure)|tick|sequence")
SEC_ACCEPT = ("수용 테스트", r"수용\s*테스트|acceptance")
SEC_CONTENT = ("콘텐츠 물량", r"콘텐츠|물량|content")
SEC_RISK = ("위험", r"위험|리스크|risk")
SEC_CHANGE = ("변경 기록", r"변경\s*(?:기록|이력)|change\s*log|revision")
SEC_FIRST = ("첫 경험", r"첫\s*(?:경험|판|플레이)|온보딩|튜토리얼|onboarding|tutorial|first\s*(?:session|play)")
SEC_ACCESS = ("접근성", r"접근성|accessib")
STANDARD_SECTIONS = (SEC_PILLAR, SEC_AUDIENCE, SEC_LOOP, SEC_END, SEC_SCOPE, SEC_MODULE, SEC_TERMS,
                     SEC_DECISION, SEC_TICK, SEC_ACTION, SEC_FIRST, SEC_ACCESS, SEC_TEST, SEC_ACCEPT)


@dataclass(frozen=True)
class Scale:
    rule_fields: Tuple[str, ...]
    sections: Tuple[Tuple[str, str], ...]


SCALES = {
    "lite": Scale((), (SEC_PILLAR, SEC_LOOP, SEC_ACTION, SEC_RULE, SEC_END, SEC_SCOPE, SEC_TEST)),
    "standard": Scale(("근거", "상태"), STANDARD_SECTIONS),
    "full": Scale(DEFAULT_RULE_FIELDS, STANDARD_SECTIONS + (SEC_CONTENT, SEC_RISK, SEC_CHANGE)),
}
BOLD_LABEL = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\*\*([^*]+)\*\*")

FENCE_OPEN = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
MARKER = re.compile(r"<!--\s*check_gdd:\s*(ignore-begin|ignore-end|ignore)\s*-->")
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*)$")
HEADING_NUMBER = re.compile(r"^(?:§\s*)?(?:\d+(?:\.\d+)*\.?|[A-Z]\.)\s+")
DELIM_CELL = re.compile(r"^\s*:?-+:?\s*$")
YAML_KEYS = "id|rule_id|test_id|evt_id|event_id|cue_id|state_id|entity_id|data_id|stat_id|action_id"
SPLIT_PIPE = re.compile(r"(?<!\\)\|")
# --final에서 남아 있으면 안 되는 것. (정규식, 심각도, 코드 안에서도 보는가)
# 흔한 낱말과 꺾쇠 자리표시는 오탐이 있어 경고다. 형식을 설명하는 코드 블록·코드 span의 자리표시는 보지 않는다.
FINAL_PATTERNS = (
    (re.compile(r"(?<![A-Za-z0-9_])OPEN_[A-Z0-9][A-Z0-9_]*"), "error", True),
    (re.compile(r"미확정"), "error", True),
    (re.compile(r"(?<![A-Za-z0-9_])TBD(?![A-Za-z0-9_])"), "error", True),
    (re.compile(r"추후\s*(?:결정|작성)"), "error", True),
    (re.compile(r"미정(?!의)"), "warn", True),
    (re.compile(r"(?<![A-Za-z0-9_])(?:TODO|FIXME)(?![A-Za-z0-9_])"), "error", False),
    (re.compile(r"\{\{[^{}]+\}\}"), "error", False),
    (re.compile(r"(?<![A-Za-z0-9_])YYYY-MM-DD(?![A-Za-z0-9_])(?!\s*(?:형식|꼴|format))"), "error", False),
    (re.compile(r"<[가-힣][가-힣A-Za-z0-9 ·/]{0,20}>"), "warn", False),
)
PLACEHOLDER_TAIL = re.compile(r"^(N{2,}|X{2,})$")
_EVIDENCE = "|".join(re.escape(a) for a in FIELD_ALIASES["근거"])
EVIDENCE_LINE = re.compile(
    rf"^\s*(?:(?:[-*+>]\s+)*\**(?:{_EVIDENCE})\**\s*[:：]|\|\s*\**(?:{_EVIDENCE})\**\s*\|)", re.I)
# 헌장(L0-)과 한 장 문서의 `플레이 환경` 항목 줄은 제약을 적는 곳이라 금지어를 보지 않는다.
CHARTER_NAME = re.compile(r"^L0[-_]")
PLATFORM_LINE = re.compile(
    r"^\s*(?:(?:[-*+>]\s+)*\**(?:플레이\s*환경|platforms?)(?:\s*[(（][^)）]*[)）])?\**\s*[:：]"
    r"|\|\s*\**(?:플레이\s*환경|platforms?)(?:\s*[(（][^)）]*[)）])?\**\s*\|)", re.I)
# 한 장 문서(--scale lite)에서 Layer 2로 보는 절 제목
CONTROLS_HEADING = re.compile(r"^(?:조작\s*배치|controls?\s*mapping)\s*(?:[(（].*)?$", re.I)
LINK = re.compile(r"!?\[[^\]]*\]\(\s*<?([^)>\s]+)>?(?:\s+[\"'][^)]*)?\)")
CODE_SPAN = re.compile(r"`[^`]*`")
ANY_ID = re.compile(r"^[A-Z][A-Z0-9]*_[A-Z0-9][A-Z0-9_]*$")
PENDING_WORDS = re.compile(
    r"미확정|미결정|미정|보류|대기|pending|open|tbd|undecided|unconfirmed|unresolved", re.I)
RESOLVED_WORDS = re.compile(r"확정|결정|closed|done|resolved|confirmed|decided|accepted|approved", re.I)
U_CLASS = re.compile(r"^[\s*`]*U(?![A-Za-z])")
TRAILING_DIGITS = re.compile(r"^(.*?)(\d+)$")

# 범위 표기: ID 바로 뒤의 `~`, `～`, `–`, `—`, `..`, `…`와 끝 번호(숫자 · `D13` · `_10` · 전체 ID)
RANGE_SEP = r"(?:~|～|–|—|\.\.\.|\.\.|…)"

# 상수 값: 숫자(천 단위 쉼표·밑줄 허용)와 붙어 있는 영문 단위
NUMBER = r"[+-]?\d+(?:[,_]\d{3})*(?:\.\d+)?"
# 본문의 한글 단위는 아래 낱말만 읽는다. 뒤에 조사가 아닌 한글이 붙으면(`3 초과`, `3 개월`) 단위로 보지 않는다.
HANGUL_UNIT = (r"(?:시간|초|분|턴|장|개|칸)"
               r"(?=$|[^가-힣]|(?:이다|이며|이고|다|이|가|은|는|을|를|로|마다|간|동안|씩|까지|부터|보다|에|와|도|만)"
               r"(?![가-힣]))")
NUMBER_UNIT = re.compile(rf"^({NUMBER})\s*([A-Za-zµ°%/]*|{HANGUL_UNIT})$")
NUMBER_UNIT_PREFIX = re.compile(rf"({NUMBER})(?:\s?([A-Za-zµ°%/]+|{HANGUL_UNIT}))?")
UNIT_SYNONYMS = {"초": "s", "sec": "s", "secs": "s", "seconds": "s", "분": "min", "mins": "min",
                 "minutes": "min", "시간": "h", "hr": "h", "hours": "h", "턴": "turn", "turns": "turn"}
BODY_CONST = re.compile(r"(?<![A-Za-z0-9_])`?(CONST_[A-Z0-9][A-Z0-9_]*[A-Z0-9])`?\s*=(?!=)\s*")
BARE_VALUE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]*")

# 금지 동의어 칸의 항목
NONE_WORDS = re.compile(r"^(?:[—–\-…]+|\.{2,}|없음|해당\s*없음|n/?a|none)$", re.I)
ASCII_TERM = re.compile(r"^[A-Za-z][A-Za-z0-9_.+#'\- ]*[A-Za-z0-9_+#]$")
WORD_TERM = re.compile(r"^[가-힣A-Za-z0-9_]{2,}$")
NOTE_RE = re.compile(r"[(（]([^()（）]*)[)）]")
# 금지 동의어 옆 괄호 주석은 보통 "이 뜻으로만 금지/이 자리는 허용"처럼 범위를 좁힌다. 금지를 되풀이하는 주석만 무조건 금지로 본다.
UNCONDITIONAL_NOTE = re.compile(
    r"금지|쓰지\s*않|사용\s*안|불가|\b(?:forbidden|banned|prohibited)\b|\b(?:do\s+not|don['’]t|never)\s+use\b", re.I)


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
    layer2: List[bool] = field(default_factory=list)  # 한 장 문서의 `조작 배치` 절처럼 Layer 2로 보는 줄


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
    unread_consts: List[Tuple[str, str, int]] = field(default_factory=list)  # 값을 읽지 못한 상수표 행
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


def norm_module(text: str) -> str:
    """모듈 표의 이름 비교용. `턴·단계`와 `턴/단계`처럼 구분 기호만 다른 것을 같게 본다."""
    return re.sub(r"[·ㆍ・/&,+]", "", norm_label(text))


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
    doc.layer2 = [False] * len(lines)
    doc.heading_idx = [h[0] for h in headings]
    doc.heading_level = {h[0]: h[1] for h in headings}
    return doc, None


def mark_controls_section(doc: Doc) -> None:
    """`조작 배치` 제목부터 같거나 높은 수준의 다음 제목 전까지를 Layer 2로 표시한다."""
    for k, (start, level, text) in enumerate(doc.headings):
        if CONTROLS_HEADING.match(HEADING_NUMBER.sub("", text, count=1).strip("*` ")):
            end = next((i for i, lv, _ in doc.headings[k + 1:] if lv <= level), len(doc.lines))
            doc.layer2[start:end] = [True] * (end - start)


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
                    for token in tokens:
                        if cv:
                            ids.consts.setdefault(token, []).append(ConstDef(cv[0], cv[1], doc.rel, lineno))
                        else:
                            ids.unread_consts.append((token, doc.rel, lineno))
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


def status_kind(value: str) -> Optional[str]:
    """규칙 상태 값의 종류(가설·검증됨·확정·대기). 정한 낱말로 시작하지 않으면 None."""
    text = value.strip(" \"'")
    return next((name for name, rx in STATUS_WORDS if rx.match(text)), None)


def extract_fields(doc: Doc, start: int, end: int,
                   specs: Dict[str, Tuple[re.Pattern, Set[str]]]) -> Dict[str, str]:
    """줄 범위 안의 `항목: 값` 줄, 항목 이름 표(세로), 머리 행에 항목 이름이 있는 표(가로), YAML 키를 읽는다.

    `상태`는 값이 정한 낱말로 시작하는 첫 출현만 인정한다.
    """
    found: Dict[str, str] = {}

    def put(name: str, value: str) -> None:
        if name not in found and (name != "상태" or status_kind(value)):
            found[name] = value

    for i in range(start, min(end, len(doc.lines))):
        line = doc.lines[i]
        for name, (rx, _) in specs.items():
            if name not in found:
                for m in rx.finditer(line):
                    put(name, clean_value(line[m.end():]))
    for table in doc.tables[bisect_left(doc.table_rows, start):bisect_left(doc.table_rows, end)]:
        for lineno, cells in table.rows:
            if not (start <= lineno - 1 < end) or not cells:
                continue
            key = norm_label(cells[0])
            for name, (_, aliases) in specs.items():
                if key in aliases:
                    put(name, clean_value(cells[1]) if len(cells) > 1 else "")
        names = [norm_label(c) for c in table.header]
        hits = {name: next(i for i, n in enumerate(names) if n in aliases)
                for name, (_, aliases) in specs.items() if any(n in aliases for n in names)}
        if hits and len(hits) >= min(2, len(specs)) and table.rows:
            row = table.rows[0][1]
            for name, col in hits.items():
                put(name, clean_value(row[col]) if col < len(row) else "")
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
        hint = ". 상태 값은 가설·검증됨·확정·대기 가운데 하나로 시작한다" if "상태" in missing else ""
        findings.append(Finding(
            "rule-fields", rule.doc.rel, rule.line,
            f"{label}: 필수 항목 없음 ({', '.join(missing)}){hint}", "error", rule.token))
    return findings, missing_counts


def count_status(rules: List[RuleInfo]) -> Dict[str, int]:
    counts = {name: 0 for name, _ in STATUS_WORDS}
    for rule in rules:
        kind = status_kind(rule.fields.get("상태", ""))
        if kind:
            counts[kind] += len(rule.tokens)
    return counts


# ---------------------------------------------------------------- 상수 값 불일치

def canon_unit(unit: str) -> str:
    unit = re.sub(r"\s*[(（].*$", "", unit).strip().lower()
    return UNIT_SYNONYMS.get(unit, unit)


def check_consts(consts: Dict[str, List[ConstDef]],
                 unread: Sequence[Tuple[str, str, int]] = ()) -> List[Finding]:
    findings: List[Finding] = []
    for token, rel, line in unread:
        if token not in consts:
            findings.append(Finding(
                "const-value", rel, line,
                f"{token}: 표에서 값을 읽지 못해 불일치를 보지 못함. 머리 행에 `값` 칸을 둔다", "warn", token))
    for token, defs in sorted(consts.items()):
        defs = sorted(defs, key=lambda d: (d.rel, d.line))
        values = {d.value for d in defs}
        units = {canon_unit(d.unit) for d in defs if d.unit}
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


def default_deny_patterns() -> List[re.Pattern]:
    return [term_regex(t, False) for t in DEFAULT_DENY] + [re.compile(p, re.I) for p in DEFAULT_DENY_PATTERNS]


def near_words(text: str, backward: bool) -> List[str]:
    """금지어 바로 앞(뒤)의 영어 낱말을 가까운 순서로 둘까지. 관사는 건너뛰고 문장 끝은 넘지 않는다."""
    part = re.split(r"[.!?]", text)[-1 if backward else 0]
    words = [w for w in re.findall(r"[A-Za-z]+", part) if w.lower() not in ("a", "an", "the")]
    return (words[::-1] if backward else words)[:2]


def is_ambiguous_use(line: str, m: re.Match, header: str = "") -> bool:
    """`Space station`·`# Space`처럼 영어 글 속의 흔한 낱말로 쓰였는가.

    백틱 안, 키를 적는 표(header에 키·버튼, 또는 ACT_ 행), key·press·build 같은 말 곁이면 아니다.
    한글이 섞인 줄은 바로 옆이 영어 낱말일 때만 그렇다고 본다(`Space를 누른다`는 오류).
    """
    if m.group(0) not in AMBIGUOUS_DENY:
        return False
    if any(c.start() < m.start() and m.end() < c.end() for c in CODE_SPAN.finditer(line)):
        return False
    before, after = line[:m.start()], line[m.end():]
    if re.match(r"\s*(?:키|버튼|빌드|엔진)", after):
        return False
    if BINDING_HEADER.search(header) or (line.lstrip().startswith("|") and "ACT_" in line):
        return False
    if re.search(r"[가-힣]", line) and not (re.search(r"[A-Za-z][\s+\-]*$", before)
                                           or re.match(r"[\s+\-]*[A-Za-z]", after)):
        return False
    if not re.search(r"[A-Za-z]", before + after) and not re.match(r"\s*[#|]", line):
        return False  # 제목도 표도 아닌데 낱말만 있는 줄(`- Space`)은 문장이 아니다
    prev, following = near_words(before, True), near_words(after, False)
    return not (any(DENY_CONTEXT.fullmatch(w) for w in prev[:1] + following[:1])
                or any(INPUT_CONTEXT.fullmatch(w) for w in prev[1:]))


def check_deny(layer_docs: List[Doc], default: Sequence[re.Pattern], custom: Sequence[re.Pattern],
               soft: Sequence[re.Pattern], lite: bool, module_rows: Set[Tuple[str, int]]) -> List[Finding]:
    """default는 문맥에 따라 경고로 낮추고, custom(--deny)은 늘 오류, soft는 늘 경고다. 한 장(lite)이면 전부 경고.

    module_rows(파일, 줄)는 모듈 표의 행이다. 첫 칸의 모듈 이름(`Space`)은 보지 않는다.
    """
    findings: List[Finding] = []
    for doc in layer_docs:
        headers = {lineno: " ".join(t.header) for t in doc.tables for lineno, _ in t.rows}
        platform_ok = lite or bool(CHARTER_NAME.match(doc.path.name))
        for idx, line in enumerate(doc.lines):
            if doc.skip[idx] or doc.layer2[idx] or EVIDENCE_LINE.match(line):
                continue
            if platform_ok and PLATFORM_LINE.match(line):
                continue
            if (doc.rel, idx + 1) in module_rows:
                line = "| " + " | ".join(split_cells(line)[1:]) + " |"
            weak: Dict[str, bool] = {}  # 걸린 글 → 경고로 낮추는가
            for pat in default:
                for m in pat.finditer(line):
                    weak[m.group(0)] = weak.get(m.group(0), True) and is_ambiguous_use(
                        line, m, headers.get(idx + 1, ""))
            for pat in soft:
                m = pat.search(line)
                if m:
                    weak.setdefault(m.group(0), True)
            for pat in custom:
                m = pat.search(line)
                if m:
                    weak[m.group(0)] = False
            for hit, is_weak in weak.items():
                label = "금지어일 수 있는 말" if is_weak else "금지어"
                findings.append(Finding(
                    "deny", doc.rel, idx + 1, f"{label} '{hit}': {line.strip()[:70]}",
                    "warn" if is_weak or lite else "error"))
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
    skipped: List[Tuple[str, str]] = field(default_factory=list)  # 해석하지 못해 건너뛴 (말, 이유)
    key_conflicts: List[str] = field(default_factory=list)  # 다른 용어의 키이기도 해서 뺀 말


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


def parse_synonyms(cell: str) -> Tuple[List[Tuple[str, bool]], List[Tuple[str, str]]]:
    """금지 동의어 칸 → ([(용어, 조건부 여부)], [(해석하지 못해 건너뛴 말, 이유)])."""
    out: List[Tuple[str, bool]] = []
    skipped: List[Tuple[str, str]] = []
    for item in split_top_level(cell):
        item = item.strip()
        notes = NOTE_RE.findall(item)
        term = NOTE_RE.sub("", item).replace("`", "").strip().strip("\"'“”‘’").strip()
        if not term or NONE_WORDS.match(term):
            continue
        if len(term) < 2:
            skipped.append((term, "한 글자라 다른 낱말 속에서도 걸림"))
            continue
        if not (ASCII_TERM.match(term) or WORD_TERM.match(term)):
            skipped.append((term, "낱말 하나가 아님"))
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
                result.skipped.extend(skipped)
                for term, cond in terms:
                    pending.append((term, keys[0] if keys else "?", cond))
    seen: Set[str] = set()
    for term, key, cond in pending:
        folded = term.casefold()
        if folded in result.keys:
            result.key_conflicts.append(term)  # 다른 용어의 키이기도 한 말은 본문에서 가를 수 없다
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


def check_synonyms(layer_docs: List[Doc], syn: SynonymTables) -> List[Finding]:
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
    for doc in layer_docs:
        own = table_lines.get(doc.rel, set())
        soft: Dict[str, List[Tuple[int, str]]] = {}
        for idx, line in enumerate(doc.lines):
            if idx in own or doc.skip[idx] or doc.layer2[idx] or EVIDENCE_LINE.match(line):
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
    """제목, 표 머리 행, 굵은 항목 이름(`- **그리기 순서**: ...`). 코드 블록·ignore 줄·Layer 2 절은 뺀다."""
    def usable(idx: int) -> bool:
        return not doc.skip[idx] and not doc.layer2[idx]

    labels = [text for idx, _, text in doc.headings if usable(idx)]
    labels += [" ".join(t.header) for t, row in zip(doc.tables, doc.table_rows) if usable(row)]
    for idx, line in enumerate(doc.lines):
        if not doc.in_fence[idx] and usable(idx):
            m = BOLD_LABEL.match(line)
            if m:
                labels.append(m.group(1))
    return labels


@dataclass
class ModuleTable:
    found: bool = False
    rel: str = ""
    rows: Dict[str, Tuple[bool, str, int]] = field(default_factory=dict)  # 키 → (켬, 파일, 줄)
    others_off: bool = False  # `나머지 | 끔` 줄이 있다
    name_rows: Set[Tuple[str, int]] = field(default_factory=set)  # 이름을 알아본 행 (파일, 줄)
    notes: List[Finding] = field(default_factory=list)

    @property
    def enabled(self) -> List[str]:
        return [key for key, (on, _, _) in self.rows.items() if on]


def read_modules(docs: List[Doc]) -> ModuleTable:
    """머리 행이 `모듈 | 켬·끔 | ...`인 표를 읽는다. 모르는 이름과 읽을 수 없는 켬·끔은 경고한다."""
    result = ModuleTable()
    by_name = {norm_module(n): m for m in MODULES for n in (m.title, *m.aliases)}
    heads = {norm_module(h) for h in MODULE_HEADERS}
    states = {norm_module(h) for h in STATE_HEADERS}
    others = {norm_module(n) for n in OTHER_MODULES}

    def note(doc: Doc, lineno: int, message: str) -> None:
        result.notes.append(Finding("modules", doc.rel, lineno, message, "warn"))

    for doc in docs:
        for table, head_row in zip(doc.tables, doc.table_rows):
            names = [norm_module(c) for c in table.header]
            state_idx = next((i for i, n in enumerate(names) if n in states), None)
            if not names or names[0] not in heads or state_idx is None or doc.skip[head_row]:
                continue
            result.found, result.rel = True, result.rel or doc.rel
            for lineno, cells in table.rows:
                if doc.skip[lineno - 1] or len(cells) <= state_idx:
                    continue
                name = cell_text(NOTE_RE.sub("", cells[0]))
                state = cell_text(cells[state_idx])
                plain = cell_text(NOTE_RE.sub("", state))
                if norm_module(name) in others:
                    if STATE_OFF.fullmatch(plain):
                        result.others_off = True
                    else:
                        note(doc, lineno, f"'{name}' 줄은 끔으로만 쓴다. 켠 모듈은 이름을 적는다")
                    continue
                module = by_name.get(norm_module(name))
                if module is None:
                    note(doc, lineno, f"모르는 모듈 이름 '{name}'. 쓸 수 있는 이름: "
                         + ", ".join(m.title for m in MODULES))
                    continue
                result.name_rows.add((doc.rel, lineno))
                on = bool(STATE_ON.fullmatch(plain))
                if not on and not STATE_OFF.fullmatch(plain):
                    note(doc, lineno, f"{module.title}: '{state}'를 켬·끔으로 읽을 수 없음")
                    continue
                if module.key in result.rows and result.rows[module.key][0] != on:
                    note(doc, lineno, f"{module.title}: 켬·끔이 다른 줄과 다름")
                result.rows.setdefault(module.key, (on, doc.rel, lineno))
    return result


def check_contracts(layer_docs: List[Doc], modules: ModuleTable) -> Tuple[List[Finding], int]:
    """필요한 계약 절 이름이 Layer 0~1 어디에도 없으면 경고. (경고, 본 계약 수)를 돌려준다.

    모듈 표가 있으면 켜진 모듈의 계약만, 없으면 파일 이름으로 추측한 역할의 계약만 본다.
    """
    findings: List[Finding] = []
    owners = {role: next((d for d in layer_docs if rx.search(d.path.name)), None)
              for role, rx in CONTRACT_ROLES.items()}
    labels = [label for d in layer_docs for label in contract_labels(d)]
    checked = 0
    for c in CONTRACTS:
        if modules.found:
            module = next((m for m in MODULES if m.key in c.modules and m.key in modules.enabled), None)
            if module is None:
                continue
            _, rel, line = modules.rows[module.key]
            where = f" (모듈 '{module.title}' 켬)"
        else:
            owner = owners[c.role] if c.role else None
            if owner is None:
                continue
            rel, line, where = owner.rel, 0, ""
        checked += 1
        rx = re.compile(c.pattern, re.I)
        if any(rx.search(label) for label in labels):
            continue
        findings.append(Finding(
            "contracts", rel, line,
            f"{c.title}{where}: 제목·표·항목 이름이 Layer 0~1 어디에도 없음. 정할 것: {c.hint}. "
            f"쓸 것이 없으면 '해당 없음' 절을 둔다", "warn"))
    return findings, checked


# ---------------------------------------------------------------- 규모별 필수 절

def check_scale(name: str, docs: List[Doc], modules: ModuleTable, has_rules: bool,
                severity: str) -> List[Finding]:
    """규모별 필수 절이 제목·표 머리·굵은 항목·표 첫 칸 이름으로 있는지 본다."""
    labels = [label for d in docs for label in contract_labels(d)]
    labels += [cell_text(cells[0]) for d in docs for t in d.tables for lineno, cells in t.rows
               if cells and not d.skip[lineno - 1] and not d.layer2[lineno - 1]]

    def has(title: str, pattern: str) -> bool:
        if title == SEC_MODULE[0]:
            return modules.found
        return any(re.search(pattern, label, re.I) for label in labels)

    missing = [title for title, pattern in SCALES[name].sections if not has(title, pattern)]
    if name != "lite" and not has_rules:
        missing.append("규칙(RULE_ 정의)")
    findings = [Finding("scale", docs[0].rel if docs else ".", 0, f"{name}: '{title}' 절이 없음", severity)
                for title in missing]
    absent = [m.title for m in MODULES if m.key not in modules.rows]
    if name != "lite" and modules.found and absent and not modules.others_off:
        findings.append(Finding(
            "modules", modules.rel, 0,
            "모듈 표에 없는 모듈: " + ", ".join(absent) + ". 쓰지 않으면 끔으로 적거나 `나머지 | 끔` 한 줄로 묶는다", "warn"))
    return findings


# ---------------------------------------------------------------- 상대 링크

def check_links(docs: List[Doc], root: Path) -> List[Finding]:
    """GDD 폴더 안을 가리키는 상대 링크의 파일이 있는지 본다. 폴더 밖·웹·앵커 링크는 보지 않는다."""
    findings: List[Finding] = []
    base = root.resolve()
    for doc in docs:
        for idx, line in enumerate(doc.lines):
            if doc.in_fence[idx] or doc.skip[idx]:
                continue
            for m in LINK.finditer(CODE_SPAN.sub("", line)):
                target = unquote(m.group(1).split("#", 1)[0])
                if not target or re.match(r"[A-Za-z][A-Za-z0-9+.\-]*:|/", target):
                    continue
                full = (doc.path.resolve().parent / target).resolve()
                if base in full.parents and not full.exists():
                    findings.append(Finding("links", doc.rel, idx + 1, f"링크한 파일이 없음: {target}", "warn"))
    return findings


# ---------------------------------------------------------------- 최종본·레지스터·DOMAIN

def check_final(docs: List[Doc], rules: Sequence[RuleInfo]) -> List[Finding]:
    findings: List[Finding] = []
    for doc in docs:
        for idx, line in enumerate(doc.lines):
            if doc.skip[idx]:
                continue
            prose = "" if doc.in_fence[idx] else CODE_SPAN.sub("", line)
            for pat, severity, in_code in FINAL_PATTERNS:
                m = pat.search(line if in_code else prose)
                if m:
                    findings.append(Finding(
                        "final", doc.rel, idx + 1, f"잔존 '{m.group(0)}': {line.strip()[:70]}", severity))
    # `## 미결정`은 모든 파일에 두는 절 이름이라 글 전체가 아니라 규칙의 상태 값에서만 본다.
    for rule in rules:
        status = rule.fields.get("상태", "")
        if UNDECIDED_STATUS.match(status.strip(" \"'")) and not rule.doc.skip[rule.line - 1]:
            findings.append(Finding(
                "final", rule.doc.rel, rule.line, f"{rule.token}: 상태가 '{status}'", "error", rule.token))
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
        domain = "_".join(parts[1:-1])  # `RULE_COMBAT_DAMAGE_001`의 DOMAIN은 COMBAT_DAMAGE
        if parts[0] in ("RULE", "TEST") and domain and domain not in allowed:
            findings.append(Finding(
                "domain", spots[0].rel, spots[0].line,
                f"{token}: DOMAIN '{domain}'이 목록에 없음", id=token))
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
    ("target", "검사 대상 없음"),
    ("scale", "규모별 필수 절"),
    ("id-duplicate", "ID 중복 정의"),
    ("id-undefined", "ID 미정의 참조"),
    ("range", "ID 범위 표기"),
    ("domain", "DOMAIN 목록 밖 ID"),
    ("deny", "Layer 0~1 금지어"),
    ("synonym", "Layer 0~1 금지 동의어"),
    ("rule-fields", "규칙 필수 항목"),
    ("const-conflict", "상수 값 불일치"),
    ("const-value", "상수 값을 읽지 못함"),
    ("trace", "규칙 테스트 연결(--require-tests)"),
    ("modules", "모듈 표"),
    ("contracts", "빠지기 쉬운 계약 절"),
    ("table", "표 열 수 불일치"),
    ("links", "상대 링크"),
    ("final", "최종본 잔존 (OPEN_·미확정·자리표시)"),
    ("register", "결정 레지스터"),
)


class Parser(argparse.ArgumentParser):
    def error(self, message: str):  # 종료 코드를 0/1로 맞춘다
        self.print_usage(sys.stderr)
        sys.stderr.write(f"{self.prog}: 오류: {message}\n")
        sys.exit(1)


def build_parser() -> argparse.ArgumentParser:
    p = Parser(description="GDD 폴더 검사: ID 중복·미정의·범위, Layer 0~1 금지어·금지 동의어, "
                           "규칙 필수 항목, 상수 값 불일치, 표 열 수, 상대 링크, 잔존 표기, 결정 레지스터, "
                           "규모별 필수 절, 켜진 모듈의 빠지기 쉬운 계약 절(경고). "
                           "--trace(규칙↔테스트 연결표)와 --impact(결정 영향 조회)는 단독 실행 모드다.")
    p.add_argument("folder", help="GDD 폴더")
    p.add_argument("--final", action="store_true",
                   help="최종본 검사: OPEN_ ID·'미확정'·TBD 같은 자리표시 잔존, 미확정 U 항목, "
                        "검사 대상 없음, (--scale을 줬으면) 없는 필수 절을 오류로 본다")
    p.add_argument("--scale", choices=tuple(SCALES), metavar="SCALE",
                   help="문서 규모 lite|standard|full. 규모별 필수 절을 보고 규칙 필수 항목 기본값을 정한다. "
                        "lite는 폴더의 모든 문서(README·psm/·L2-* 제외)를 검사 대상으로 보고 금지어를 경고로 낸다")
    p.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                   help="검사에서 뺄 파일·폴더(GDD 폴더 기준 경로, 예: en 또는 old/*.md, 모든 깊이는 **/*.en.md). 여러 번 쓸 수 있다")
    p.add_argument("--json", action="store_true",
                   help='JSON 출력: {"errors":[...],"warnings":[...],"stats":{...}}. '
                        "항목마다 check·file·line·message·id. --trace·--impact와 함께 쓰면 그 결과를 JSON으로 낸다")
    p.add_argument("--deny", action="append", default=[], metavar="FILE",
                   help="추가 금지어 파일(한 줄에 하나, # 주석, re: 로 시작하면 정규식, 대소문자 무시). 여러 번 쓸 수 있다")
    p.add_argument("--no-default-deny", action="store_true", help="기본 금지어 목록을 쓰지 않는다")
    p.add_argument("--layer-pattern", default=None, metavar="REGEX",
                   help=f"금지어·금지 동의어·계약 절을 검사할 파일 이름 정규식(기본 {LAYER_PATTERN}, "
                        "--scale lite에서는 README·psm/·L2-*를 뺀 모든 문서)")
    p.add_argument("--prefixes", default=",".join(DEFAULT_PREFIXES), metavar="LIST",
                   help="미정의 참조를 볼 ID 접두사(쉼표 구분). 기본: " + ",".join(DEFAULT_PREFIXES))
    p.add_argument("--unique-prefixes", default=",".join(DEFAULT_UNIQUE), metavar="LIST",
                   help="중복 정의를 볼 접두사(--prefixes 안에서만). 기본: " + ",".join(DEFAULT_UNIQUE))
    p.add_argument("--domains", default="", metavar="LIST",
                   help="RULE_/TEST_ ID의 DOMAIN 허용 목록(쉼표 구분). 없으면 검사하지 않는다")
    p.add_argument("--rule-fields", default=None, metavar="LIST",
                   help="RULE 정의마다 있어야 하는 항목(쉼표 구분). 기본: " + ",".join(DEFAULT_RULE_FIELDS)
                        + " (--scale lite는 없음, standard는 근거,상태). 빈 문자열이면 검사하지 않는다")
    p.add_argument("--require-tests", action="store_true",
                   help="RULE을 참조하는 TEST가 없으면 오류로 본다(기본은 정보로만 표시)")
    p.add_argument("--trace", action="store_true",
                   help="단독 실행: RULE↔TEST 연결표를 마크다운으로 낸다(--json이면 JSON)")
    p.add_argument("--impact", metavar="ID[,ID]",
                   help="단독 실행: DEC_/REG_ ID를 참조하는 모든 파일:줄과 그 줄의 RULE/TEST/절 제목을 낸다")
    p.add_argument("--skip", default="", metavar="LIST",
                   help="건너뛸 검사(쉼표 구분): " + ",".join(SKIPPABLE))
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


def glob_regex(glob: str) -> re.Pattern:
    """`*`·`?`는 폴더 하나 안에서만, `**`는 여러 폴더에 걸린다. 폴더에 걸리면 그 아래 전부가 걸린다."""
    out = ""
    for part in re.split(r"(\*\*/|\*\*|\*|\?)", glob):
        out += {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}.get(part, re.escape(part))
    return re.compile(out + "(?:/.*)?", re.I)


def is_excluded(rel: str, globs: Sequence[str]) -> bool:
    """`en`·`.\\en`·`en/*`·`en/**`는 폴더 전체, `old/*.md`는 그 폴더의 파일만 뺀다. 대소문자는 가리지 않는다."""
    cleaned = (re.sub(r"^(?:\./)+", "", raw.strip().replace("\\", "/")).strip("/") for raw in globs)
    return any(g not in ("", ".") and glob_regex(g).fullmatch(rel) for g in cleaned)


def load_all(root: Path, exclude: Sequence[str] = ()) -> Tuple[List[Doc], List[Finding], int]:
    """(문서, 읽기·표 항목, --exclude로 뺀 파일 수)를 돌려준다."""
    findings: List[Finding] = []
    docs: List[Doc] = []
    excluded = 0
    for path in sorted(root.rglob("*.md")):
        rel = path.relative_to(root)
        if any(part.startswith(".") for part in rel.parts):
            continue
        if is_excluded(rel.as_posix(), exclude):
            excluded += 1
            continue
        doc, err = load_doc(path, root)
        if err:
            findings.append(err)
            continue
        docs.append(doc)
        findings.extend(scan_tables(doc))
    return docs, findings, excluded


def is_layer2(doc: Doc) -> bool:
    return doc.rel.split("/", 1)[0].lower() == "psm" or bool(re.match(r"(?:psm|L2)[-_]", doc.path.name, re.I))


def is_readme(doc: Doc) -> bool:
    return doc.path.stem.lower() == "readme"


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
    if args.rule_fields is not None:
        field_names: Sequence[str] = split_list(args.rule_fields)
    else:
        field_names = SCALES[args.scale].rule_fields if args.scale else DEFAULT_RULE_FIELDS
    required_fields = list(dict.fromkeys(canonical_field(x) for x in field_names))
    try:
        layer_re = re.compile(args.layer_pattern or LAYER_PATTERN)
        default_deny = [] if args.no_default_deny else default_deny_patterns()
        soft_deny = [] if args.no_default_deny else [term_regex(t, False) for t in SOFT_DENY]
        custom_deny = load_deny_files(args.deny)
    except (re.error, OSError, UnicodeDecodeError) as exc:
        print(f"옵션 오류: {exc}", file=sys.stderr)
        return 1

    docs, findings, excluded = load_all(root, args.exclude)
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
    body_docs = [d for d in docs if not is_layer2(d) and not is_readme(d)]
    if args.scale == "lite":
        for doc in docs:
            mark_controls_section(doc)
    if args.scale == "lite" and args.layer_pattern is None:
        layer_docs = body_docs
    else:
        layer_docs = [d for d in docs if layer_re.search(d.path.name)]
    info_lines: List[str] = []
    if args.exclude:
        info_lines.append(f"--exclude로 뺀 파일: {excluded}개")
    if not layer_docs:
        findings.append(Finding(
            "target", ".", 0,
            "Layer 0~1 파일이 없어 금지어·금지 동의어·계약 절을 검사하지 않음. "
            + ("README와 psm/·L2- 밖에 문서(예: GDD.md)를 둔다" if args.scale == "lite" else
               "한 장 문서면 --scale lite, 파일 이름이 다르면 --layer-pattern을 쓴다"),
            "error" if args.final else "warn"))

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
    modules = read_modules(body_docs)
    findings.extend(check_deny(layer_docs, default_deny, custom_deny, soft_deny, args.scale == "lite",
                               modules.name_rows))
    if "links" not in skip_checks:
        findings.extend(check_links(docs, root))
    summary = ", ".join(
        f"{p} {sum(1 for t in defs if t.startswith(p + '_'))}" for p in prefixes
        if any(t.startswith(p + "_") for t in defs))
    info_lines.append(f"ID 정의: {summary or '없음'}")

    # 금지 동의어
    syn = find_synonym_tables(docs)
    syn_skipped = list(dict.fromkeys(syn.skipped + [(t, "다른 용어의 키와 같음") for t in syn.key_conflicts]))
    if "synonym" not in skip_checks:
        if not syn.tables:
            info_lines.append("금지 동의어: 용어표 없음 (검사 생략)")
        else:
            info_lines.append(
                f"금지 동의어: 용어표 {len(syn.tables)}개, 검사 항목 {len(syn.rules)}개"
                f" (키와 겹쳐 뺀 것 {len(syn.key_conflicts)}개, 해석하지 못해 건너뛴 것 {len(syn.skipped)}개)")
            if syn_skipped:
                info_lines.append("건너뛴 금지 동의어: " + ", ".join(f"'{t}'({why})" for t, why in syn_skipped))
            findings.extend(check_synonyms(layer_docs, syn))

    # 상수
    const_defs = sum(1 for t in defs if t.startswith("CONST_"))
    const_refs = sum(1 for t, _, _ in refs if t.startswith("CONST_"))
    if const_defs or const_refs or idx.consts:
        info_lines.append(f"상수 CONST_: 등록 {const_defs}개, 참조 {const_refs}곳")
    else:
        info_lines.append("상수 CONST_: 등록 없음")
    if "const" not in skip_checks:
        findings.extend(check_consts(idx.consts, idx.unread_consts))

    # 규칙 필수 항목, 규칙↔테스트
    need_rt = all(p in prefixes for p in ("RULE", "TEST"))
    tidx = idx if need_rt else collect_ids(docs, trace_matcher)
    rules = analyze_rules(tidx, field_specs)
    if args.final:
        findings.extend(check_final(docs, rules))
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
    rule_status = count_status(rules)
    if any(rule_status.values()):
        info_lines.append("규칙 상태: " + ", ".join(f"{k} {v}개" for k, v in rule_status.items()))
    if args.require_tests:
        for r in trace.rules_without_tests:
            findings.append(Finding("trace", r["file"], r["line"],
                                    f"{r['id']}: 이 규칙을 참조하는 TEST 없음", "error", r["id"]))

    # 모듈 표, 규모별 필수 절, 빠지기 쉬운 계약 절
    enabled_titles = [m.title for m in MODULES if m.key in modules.enabled]
    if "modules" not in skip_checks:
        findings.extend(modules.notes)
    if modules.found:
        info_lines.append(f"모듈 표: 켬 {len(enabled_titles)}개"
                          + (f" ({', '.join(enabled_titles)})" if enabled_titles else ""))
    if args.scale:
        scale_findings = check_scale(args.scale, [d for d in docs if not is_layer2(d)], modules,
                                     bool(trace.rules), "error" if args.final else "warn")
        findings.extend(f for f in scale_findings if f.check not in skip_checks)
        info_lines.append(f"규모 {args.scale}: 없는 필수 절 "
                          f"{sum(1 for f in scale_findings if f.check == 'scale')}개")
    else:
        info_lines.append("규모: --scale을 주지 않아 필수 절은 보지 않았다")
    contract_missing = 0
    if "contracts" not in skip_checks:
        contract_findings, contracts_checked = check_contracts(layer_docs, modules)
        contract_missing = len(contract_findings)
        findings.extend(contract_findings)
        if contracts_checked:
            info_lines.append(f"계약 절: {contracts_checked}개 중 없는 것 {contract_missing}개")
        elif modules.found:
            info_lines.append("계약 절: 켜진 모듈에 볼 계약 없음")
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
            "excluded": excluded,
            "layer_files": len(layer_docs),
            "scale": args.scale,
            "modules_on": enabled_titles,
            "ids": {p: sum(1 for t in defs if t.startswith(p + "_")) for p in prefixes},
            "errors": len(errors),
            "warnings": len(warns),
            "rules": len(trace.rules),
            "tests": trace.tests,
            "rules_without_tests": len(trace.rules_without_tests),
            "tests_without_rules": len(trace.tests_without_rules),
            "constants": const_defs,
            "synonym_terms": len(syn.rules),
            "synonym_skipped": [{"term": t, "reason": why} for t, why in syn_skipped],
            "rule_fields_missing": dict(missing_counts),
            "rule_status": rule_status,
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
