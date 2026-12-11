---
name: herdr-crew
description: Claude Code·Codex·Antigravity CLI(agy)가 herdr 안(HERDR_ENV=1)에서 메인 세션으로 실행될 때 모든 작업 전에 사용한다. 조사·파일 읽기·작성·수정·삭제·명령 실행·위임이 필요한 요청, 세션 시작 문맥의 "[herdr-crew] ... 메인 세션" 문구, 서브 세션·모델 선택·사용량 95%·주간 모델 카탈로그 갱신이 트리거다. HERDR_CREW_ROLE=sub인 서브 세션에서는 쓰지 않는다.
---

# herdr-crew

`HERDR_CREW_ROLE=sub`이면 여기서 멈추고 받은 지시문을 직접 수행한다.

1. `<이 SKILL.md 폴더>/references/rules.md`를 처음부터 끝까지 읽고 따른다.
2. 호스트(`claude`·`codex`·`agy`)는 세션 시작 문맥의 `[herdr-crew] ... 호스트: <host>` 문구를 우선해 정하고, 없으면 지금 실행 중인 도구가 무엇인지로 정한다. 호스트별 값(`CREW`, 메인 에이전트, 대기 방법, 내장 서브에이전트)은 `<이 SKILL.md 폴더>/references/hosts.md`의 해당 호스트 절을 따른다.
3. 사용자가 이 세션에서 직접 하라고 명시한 작업만 1절 목록 밖이라도 메인이 한다.
