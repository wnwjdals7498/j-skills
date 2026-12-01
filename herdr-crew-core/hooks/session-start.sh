#!/bin/sh
# herdr-crew 세션 시작 훅. 사용: session-start.sh <claude|codex|agy>
# herdr 안(HERDR_ENV=1)일 때만 메인/서브 역할 한 줄을 문맥에 넣는다.
# claude·codex는 stdout 텍스트, agy는 injectSteps JSON을 쓴다.
host="${1:-}"
case "$host" in
  claude) skill="herdr-crew-claude" ;;
  codex) skill="herdr-crew-codex" ;;
  agy) skill="herdr-crew-agy" ;;
  *) exit 0 ;;
esac

msg=""
if [ "${HERDR_ENV:-}" = "1" ]; then
  if [ "${HERDR_CREW_ROLE:-}" = "sub" ]; then
    msg="[herdr-crew] 이 세션은 herdr 서브 세션이다(HERDR_CREW_ROLE=sub). herdr-crew 스킬을 적용하지 않는다. 받은 지시문을 직접 수행하고 다른 에이전트에게 위임하지 않는다."
  else
    msg="[herdr-crew] 이 세션은 herdr 안의 메인 세션이다(HERDR_ENV=1). 어떤 작업이든 시작하기 전에 ${skill} 스킬을 읽고 따른다. 메인은 판단·서브 지시·사용자 소통만 한다."
  fi
fi

if [ "$host" = "agy" ]; then
  if [ -z "$msg" ]; then
    printf '{}\n'
  else
    python3 -c 'import json,sys; print(json.dumps({"injectSteps":[{"systemMessage":{"systemMessage":sys.argv[1]}}]}, ensure_ascii=False))' "$msg"
  fi
  exit 0
fi

[ -n "$msg" ] && printf '%s\n' "$msg"
exit 0
