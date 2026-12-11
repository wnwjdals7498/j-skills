---
name: herdr-crew-claude
description: Claude Code가 herdr 안(HERDR_ENV=1)에서 메인 세션으로 실행될 때 모든 작업 전에 사용한다. 조사·파일 읽기·작성·수정·삭제·명령 실행·위임이 필요한 요청, 세션 시작 문맥의 "[herdr-crew] ... 메인 세션" 문구, 서브 세션·모델 선택·사용량 95%·주간 모델 카탈로그 갱신이 트리거다. HERDR_CREW_ROLE=sub인 서브 세션에서는 쓰지 않는다.
---

# herdr-crew (Claude Code 메인)

`HERDR_CREW_ROLE=sub`이면 여기서 멈추고 받은 지시문을 직접 수행한다.

1. `<이 SKILL.md 폴더>/core/RULES.md`를 처음부터 끝까지 읽고 따른다.
2. RULES.md의 호스트 값은 아래와 같다.

| 항목 | 값 |
|---|---|
| `CREW` | `python3 <이 SKILL.md 폴더>/core/scripts/crew.py --main claude` |
| 메인 에이전트 | `--main claude`를 crew.py가 `CLAUDE_CONFIG_DIR`(없으면 `~/.claude`)와 각 claude 에이전트의 `config_dir`을 비교해 claude-co(회사) 또는 claude-per(개인)로 정한다. 기본값은 claude-co=`~/.claude`, claude-per=`~/.claude-personal`(`claude-per` 래퍼)이고, 호스트마다 다른 값은 `~/.config/herdr-crew/local.json`이 덮어쓴다(`core/INSTALL.md`) |
| 대기 방법 | Bash 도구 `run_in_background: true`로 `herdr agent wait <name> --timeout <ms>; herdr pane wait-output <pane> --match "CREW-DONE <task-id>" --source recent-unwrapped --lines 400 --timeout 3000`을 실행한다. 완료 알림이 오기 전에는 사용자와 소통하거나 다른 서브를 지시한다. 출력 파일을 폴링하지 않는다. |
| 내장 서브에이전트 | `Agent` 도구. RULES.md 5절 마지막 순위다. |

3. 사용자가 이 세션에서 직접 하라고 명시한 작업만 1절 목록 밖이라도 메인이 한다.
