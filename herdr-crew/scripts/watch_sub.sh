#!/bin/sh
# herdr-crew: 서브 감시. references/resume.md 1·4절.
# usage: watch_sub.sh <task-id> <pane> <agent-name> [--auto-approve]
# env: RUN(기본: crew.py rundir), WATCH_INTERVAL(초, 기본 60),
#      SAFE_RE / DANGER_RE (자동 승인 판단 정규식, grep -E -i)
# 출력 첫 줄: DONE | QUESTION | LIMIT | PROMPT | GONE
t=$1; p=$2; n=$3; auto=0; [ "$4" = "--auto-approve" ] && auto=1
[ -z "$t" ] || [ -z "$p" ] || [ -z "$n" ] && { echo "usage: watch_sub.sh <task-id> <pane> <agent-name> [--auto-approve]" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
RUN=${RUN:-$(python3 "$here/crew.py" rundir 2>/dev/null)}
[ -z "$RUN" ] && { echo "RUN 폴더를 알 수 없다" >&2; exit 2; }
iv=${WATCH_INTERVAL:-60}
SAFE_RE=${SAFE_RE:-'Unity\.exe.*-batchmode|git (add|commit|status|diff|log|show|rev-parse)|dotnet (test|build)|python -m unittest|check_[a-z_]+\.py|Get-ChildItem|Get-Content|Test-Path|Select-String|\.lock|trust this folder'}
DANGER_RE=${DANGER_RE:-'git push|--force|reset --hard|rm -rf|Remove-Item.*-Recurse|taskkill|Stop-Process|Format-|del /s|rmdir /s|Invoke-WebRequest|curl |wget '}
LIMIT_RE='usage limit|rate.?limit|limit reached|hit your limit|5-hour limit|weekly limit|quota exceeded|quota reached|RESOURCE_EXHAUSTED|out of credits|resets at|try again (later|in)'
PROMPT_RE='Run this command\?|Requesting permission|Do you want to (proceed|allow|make)|Allow this|trust this folder|Accessing workspace'
for _lc in "${LC_ALL:-}" C.UTF-8 en_US.UTF-8 UTF-8; do
  [ -n "$_lc" ] && LC_ALL=$_lc grep -q '[[:alnum:]]' 2>/dev/null <<'EOF' && { export LC_ALL="$_lc"; break; }
가
EOF
done
t_re=$(printf '%s' "$t" | sed 's/[.[\\*^$+?(){}|]/\\&/g')
QUESTION_RE="^[^[:alnum:]]*CREW-QUESTION $t_re[[:space:]]*\$"
DONE_RE="^[^[:alnum:]]*CREW-DONE $t_re[[:space:]]*\$"
log="$RUN/$t.approvals.log"; pc=0
while :; do
  [ -f "$RUN/$t.report.md" ] && { sleep 20; echo DONE; exit 0; }
  [ -f "$RUN/$t.question.md" ] && { echo QUESTION; exit 0; }
  out=$(herdr pane read "$p" --source recent-unwrapped --lines 40 2>&1); rc=$?
  [ $rc -ne 0 ] && ! herdr pane list 2>/dev/null | grep -q "\"$p\"" && { echo GONE; exit 0; }
  echo "$out" | grep -qiE "$LIMIT_RE" && { echo LIMIT; echo "$out" | tail -20; exit 0; }
  printf '%s\n' "$out" | grep -qE "$QUESTION_RE" && { echo QUESTION; exit 0; }
  printf '%s\n' "$out" | grep -qE "$DONE_RE" && [ ! -f "$RUN/$t.report.md" ] && { echo DONE; exit 0; }
  if echo "$out" | grep -qE "$PROMPT_RE"; then
    pc=$((pc+1))
    if [ $auto -eq 1 ]; then
      req=$(echo "$out" | tr '\n' ' ')
      if echo "$req" | grep -qiE "$SAFE_RE" && ! echo "$req" | grep -qiE "$DANGER_RE"; then
        echo "$(date '+%F %T') APPROVED $n: $(echo "$req" | sed 's/.*Requesting permission for://' | cut -c1-400)" >> "$log"
        herdr agent send-keys "$n" 1 >/dev/null 2>&1; pc=0; sleep 20; continue
      fi
    fi
    [ $pc -ge 2 ] && { echo PROMPT; echo "$out" | tail -20; exit 0; }
  else
    pc=0
  fi
  sleep "$iv"
done
