# herdr-crew 호스트별 값

`references/rules.md`에서 쓰는 호스트별 값이다. `<스킬 폴더>`는 `SKILL.md`가 있는 `herdr-crew` 폴더다.

## claude (Claude Code)

| 항목 | 값 |
|---|---|
| `CREW` | `python3 <스킬 폴더>/scripts/crew.py --main claude` |
| 메인 에이전트 | `--main claude`를 crew.py가 `CLAUDE_CONFIG_DIR`(없으면 `~/.claude`)와 각 claude 에이전트의 `config_dir`을 비교해 claude-co(회사) 또는 claude-per(개인)로 정한다. 기본값은 claude-co=`~/.claude`, claude-per=`~/.claude-personal`(`claude-per` 래퍼)이고, 호스트마다 다른 값은 `~/.config/herdr-crew/local.json`이 덮어쓴다(`INSTALL.md`). |
| 대기 방법 | Bash 도구 `run_in_background: true`로 `herdr agent wait <name> --timeout <ms>; herdr pane wait-output <pane> --regex "(?m)^[^\r\n[:alnum:]]*CREW-DONE <task-id>[ \t\r]*$" --source recent-unwrapped --lines 400 --timeout 3000`을 실행한다. 완료 알림이 오기 전에는 사용자와 소통하거나 다른 서브를 지시한다. 출력 파일을 폴링하지 않는다. |
| 내장 서브에이전트 | `Agent` 도구. `references/rules.md` 5절 마지막 순위다. |

## codex (Codex)

| 항목 | 값 |
|---|---|
| `CREW` | `python3 <스킬 폴더>/scripts/crew.py --main codex` |
| 메인 에이전트 | codex. `pick`은 codex 모델을 다른 모든 에이전트 뒤로 보낸다. |
| 대기 방법 | 셸 명령 `herdr agent wait <name> --timeout 600000`을 실행한다(셸 도구 시간 제한보다 짧게). 시간 초과면 `herdr agent read <name> --source recent-unwrapped --lines 40`으로 진행 여부만 보고 다시 기다린다. 그다음 `herdr pane wait-output <pane> --regex "(?m)^[^\r\n[:alnum:]]*CREW-DONE <task-id>[ \t\r]*$" --source recent-unwrapped --lines 400 --timeout 3000`. |
| 내장 서브에이전트 | Codex 하위 에이전트 기능. `references/rules.md` 5절 마지막 순위다. |

## agy (Antigravity CLI)

| 항목 | 값 |
|---|---|
| `CREW` | `python3 <스킬 폴더>/scripts/crew.py --main agy` |
| 메인 에이전트 | agy. `pick`은 agy 모델(hydrogen, argon 등 agy가 제공하는 모든 모델)을 다른 모든 에이전트 뒤로 보낸다. |
| 대기 방법 | 셸 명령 `herdr agent wait <name> --timeout 600000`을 실행한다. 시간 초과면 `herdr agent read <name> --source recent-unwrapped --lines 40`으로 진행 여부만 보고 다시 기다린다. 그다음 `herdr pane wait-output <pane> --regex "(?m)^[^\r\n[:alnum:]]*CREW-DONE <task-id>[ \t\r]*$" --source recent-unwrapped --lines 400 --timeout 3000`. |
| 내장 서브에이전트 | agy swarm·subagent 기능. `references/rules.md` 5절 마지막 순위다. |
