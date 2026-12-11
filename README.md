# J Skills

개인 개발 워크플로에서 재사용하는 Codex·Claude Code용 스킬 모음입니다. 각 스킬은 독립적으로 설치하거나 참조할 수 있으며, 실행 규칙과 검증 기준을 Markdown으로 관리합니다.

## 포함된 스킬

| 스킬 | 용도 | 핵심 산출물 |
| --- | --- | --- |
| [`claude-codex-workflow`](./claude-codex-workflow/SKILL.md) | Claude Fable 계획과 Codex Sol/Terra 구현·검증을 토큰 우선 균형형으로 조정 | 환경 캡슐, 간결 계획, 단계별 검증, 로컬 커밋 |
| [`codex-handoff`](./codex-handoff/SKILL.md) | 계획 태스크를 Codex 실행자에게 인라인 또는 큐 방식으로 전달 | 태스크별 실행·검증 결과와 핸드오프 센티널 |
| [`project-debate`](./project-debate/SKILL.md) | 상충하는 선택지를 A·B·C 역할로 검토하고 근거 기반 결정을 정리 | 회차별 주장·반박 기록과 정량 근거 보고서 |
| [`proj-mgmt-tool-v2`](./proj-mgmt-tool-v2/SKILL.md) | 장기 작업의 상태·결정·검증 기록을 로컬 문서로 관리 | 프로젝트 재개 정보, 작업 이력, 검증 기록 |
| [`ctx-relay`](./ctx-relay/SKILL.md) | opencode + freellmapi처럼 모델이 계속 바뀌는 소형 모델 환경에서 레포 단위로 작업을 이어감 | `.ctx/` STATE·TASKS·LOG, 형식 검사 스크립트, AGENTS.md 트리거 |
| [`public-tech-blog`](./public-tech-blog/SKILL.md) | 사내 조사 자료나 초안을 공개용 기술 블로그 글로 간결·위트·실습형으로 작성 | 블로그 Markdown, 제목 3안·태그 3안, 공개 전 점검 결과 |
| [`game-design-doc`](./game-design-doc/SKILL.md) | 게임 기획서를 엔진과 무관하게 새로 쓰거나 검토·보완. 한 장·표준·본격 규모와 게임에 있는 모듈을 골라 디지털·비디지털 게임에 모두 사용 | 규모별 기획서와 예시 뼈대 3벌, 모듈별 계약 표, 결정 레지스터(U·R·T), 검사 스크립트 `check_gdd.py` |
| [`herdr-crew-claude`](./herdr-crew-claude/SKILL.md) · [`herdr-crew-codex`](./herdr-crew-codex/SKILL.md) · [`herdr-crew-agy`](./herdr-crew-agy/SKILL.md) | herdr 안에서 메인 1개(판단·지시·소통)와 서브 최대 4개(나머지 전부)로 일함. 공통 규칙·스크립트는 [`herdr-crew-core`](./herdr-crew-core/RULES.md) | 주간 모델 카탈로그, 사용량 95% 차단 반영 모델 선택, `subs` 탭 2x2 서브 세션 |
| [`meeting-board-html`](./meeting-board-html/SKILL.md) | 회의 녹취를 요약·다이어그램(draw.io 2배 PNG) 포함 단일 HTML로 만들고 사내 메신저 게시판 허용 인라인 CSS로 변환·검사 (대상: Claude Code 회사계정 전용) | 인라인 CSS 단일 HTML 조각, 정적 검사 스크립트 `check_board_html.py` |

## 원칙

- 외부 사실은 공식 출처, 프로젝트 사실은 코드·설정·테스트 같은 직접 자료로 확인합니다.
- 사실·추정·의견·미확인을 구분합니다.
- 완료는 변경 자체가 아니라 검증 가능한 증거로 판단합니다.

## 빠른 확인

```powershell
python proj-mgmt-tool-v2/scripts/validate_skill.py
python proj-mgmt-tool-v2/scripts/pmt.py --help
python -m unittest discover -s ctx-relay/tests
python -m unittest discover -s public-tech-blog/tests
python -m unittest discover -s game-design-doc/tests
python -m unittest discover -s herdr-crew-core/tests
python -m unittest discover -s meeting-board-html/tests
```

### meeting-board-html 설치(Claude Code 회사계정 전용)

Claude Code 회사계정(`~/.claude/skills/`)에만 심볼릭 링크를 건다. 개인계정(`~/.claude-personal/`)·Codex·Antigravity에는 링크하지 않는다.

```bash
ln -s /data/workspace/github/j-skills/meeting-board-html ~/.claude/skills/meeting-board-html
```

### herdr-crew 설치(Linux)

호스트 스킬 폴더를 각 도구의 스킬 경로에 심볼릭 링크로 걸고, 세션 시작 훅에 `herdr-crew-core/hooks/session-start.sh <claude|codex|agy>`를 등록합니다. 호스트 스킬 안의 `core`는 `../herdr-crew-core`를 가리키는 상대 링크입니다.

| 도구 | 스킬 링크 | 훅 |
| --- | --- | --- |
| Claude Code(회사·개인) | `~/.claude/skills/herdr-crew-claude`, `~/.claude-personal/skills/herdr-crew-claude` | 각 `settings.json`의 `hooks.SessionStart` |
| Codex | `~/.codex/skills/herdr-crew-codex` | `~/.codex/hooks.json`의 `SessionStart` |
| Antigravity(agy) | `~/.gemini/config/skills/herdr-crew-agy` | `~/.gemini/config/hooks.json`의 `herdr-crew.SessionStart` |

## 설계 문서

- [`ai-collaboration-discussion-design.md`](./ai-collaboration-discussion-design.md): 협업 토론 스킬의 초기 설계
- [`project-debate/SKILL.md`](./project-debate/SKILL.md): 현재 실행 규칙
- [`proj-mgmt-tool-v2/SKILL.md`](./proj-mgmt-tool-v2/SKILL.md): 로컬 프로젝트 관리 규칙

## 포트폴리오 페이지 초안

[`portfolio-pages`](./portfolio-pages/)에는 GitHub Pages용 Markdown 초안을 둡니다. 이 폴더를 별도 `username.github.io` 저장소의 루트에 복사한 뒤 Pages를 활성화하면 됩니다.
