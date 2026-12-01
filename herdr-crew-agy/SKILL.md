---
name: herdr-crew-agy
description: Antigravity CLI(agy)가 herdr 안(HERDR_ENV=1)에서 메인 세션으로 실행될 때 모든 작업 전에 사용한다. 조사·파일 읽기·작성·수정·삭제·명령 실행·위임이 필요한 요청, 세션 시작 문맥의 "[herdr-crew] ... 메인 세션" 문구, 서브 세션·모델 선택·사용량 95%·주간 모델 카탈로그 갱신이 트리거다. HERDR_CREW_ROLE=sub인 서브 세션에서는 쓰지 않는다.
---

# herdr-crew (Antigravity 메인)

`HERDR_CREW_ROLE=sub`이면 여기서 멈추고 받은 지시문을 직접 수행한다.

1. `<이 SKILL.md 폴더>/core/RULES.md`를 처음부터 끝까지 읽고 따른다.
2. RULES.md의 호스트 값은 아래와 같다.

| 항목 | 값 |
|---|---|
| `CREW` | `python3 <이 SKILL.md 폴더>/core/scripts/crew.py --main agy` |
| 메인 에이전트 | agy. `pick`은 agy 모델(hydrogen, argon 등 agy가 제공하는 모든 모델)을 다른 모든 에이전트 뒤로 보낸다. |
| 대기 방법 | 셸 명령 `herdr agent wait <name> --timeout 600000`을 실행한다. 시간 초과면 `herdr agent read <name> --source recent-unwrapped --lines 40`으로 진행 여부만 보고 다시 기다린다. 그다음 `herdr pane wait-output <pane> --match "CREW-DONE <task-id>" --source recent-unwrapped --lines 400 --timeout 3000`. |
| 내장 서브에이전트 | agy swarm·subagent 기능. RULES.md 5절 마지막 순위다. |

3. 사용자가 이 세션에서 직접 하라고 명시한 작업만 1절 목록 밖이라도 메인이 한다.
