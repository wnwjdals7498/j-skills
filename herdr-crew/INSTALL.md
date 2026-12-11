# herdr-crew 설치 (Linux·macOS·Windows)

전제: herdr, python3 3.8 이상, 쓰려는 CLI(`claude`, `codex`, `agy`)가 설치돼 있고 각 CLI에 한 번 로그인해 설정 폴더가 있다.

## 1. 저장소

```bash
git clone https://github.com/wnwjdals7498/j-skills.git
python3 j-skills/herdr-crew/scripts/install.py --dry-run   # 바꿀 내용만 출력
python3 -m unittest discover -s j-skills/herdr-crew/tests
```

## 2. 호스트별 계정 설정(필요할 때만)

`seed-tiers.json`의 기본값은 아래와 같다. 이 호스트가 같으면 이 단계를 건너뛴다.

| 에이전트 | 계정 | 실행 | 설정 폴더 |
|---|---|---|---|
| `claude-co` | 회사 | `env -u CLAUDE_CONFIG_DIR claude` | `~/.claude` |
| `claude-per` | 개인 | `claude-per`(래퍼, `CLAUDE_CONFIG_DIR=~/.claude-personal`) | `~/.claude-personal` |

다르면 `~/.config/herdr-crew/local.json`에 바뀐 값만 적는다. `tiers.json`의 같은 에이전트 항목에 덮어쓴다(주간 갱신과 무관하게 유지된다).

```json
{
  "agents": {
    "claude-co":  {"command": "claude", "config_dir": "~/.claude-company", "env": {"CLAUDE_CONFIG_DIR": "~/.claude-company"}},
    "claude-per": {"command": "claude", "config_dir": "~/.claude",         "env": {"CLAUDE_CONFIG_DIR": null}}
  }
}
```

- `command`: 실행 파일과 인자. 셸 문법을 쓰지 않는다(앞쪽 `env -u X`·`K=V`만 해석한다).
- `env`: 서브를 띄울 때 넣을 환경변수. `null`은 지운다. `~`로 시작하는 값은 절대경로로 바꾼다.
- `config_dir`: 메인 계정 판별(`CLAUDE_CONFIG_DIR`, 없으면 `~/.claude`와 비교)과 사용량 캐시 위치에 쓴다.

crew.py는 서브 패널의 셸(PowerShell, cmd, POSIX 셸)을 `herdr pane process-info`로 보고 그 문법으로 실행 줄을 만든다.

## 3. 스킬 링크와 세션 시작 훅

```bash
python3 j-skills/herdr-crew/scripts/install.py
```

- Claude: `local.json`까지 반영한 claude 에이전트마다 `<설정 폴더>/skills/herdr-crew` 링크와 `settings.json`의 SessionStart 훅.
- Codex: `~/.codex/skills/herdr-crew`, `~/.codex/hooks.json`. agy: `~/.gemini/config/skills/herdr-crew`, `~/.gemini/config/hooks.json`.
- 훅 명령: POSIX는 `sh <스킬>/hooks/session-start.sh <host>`, Windows는 `python3 <스킬>/hooks/session-start.py <host>`(경로에 공백이 있으면 큰따옴표로 감싼다). 둘 다 같은 문구를 낸다.
- 바꾸는 파일은 `<파일>.bak-<시각>-herdr-env`로 백업한다. 다른 대상을 가리키는 링크가 있으면 `STOP:`을 내고 멈춘다.

### Windows에서 다른 점

- 심볼릭 링크 권한(개발자 모드)이 없으면 디렉터리 연결(junction)을 만든다.
- 단일 스킬 폴더 구조라 저장소 안에 심볼릭 링크가 없으므로 `core.symlinks` 설정과 무관하게 바로 동작한다.
- herdr 통합 훅은 `.ps1`이고 패널 셸은 기본이 Windows PowerShell이다.

## 4. 이전 버전(herdr-crew-claude/-codex/-agy/-core)에서 옮기기

이전 버전은 호스트별 스킬 폴더(`herdr-crew-claude`, `herdr-crew-codex`, `herdr-crew-agy`)와 `herdr-crew-core`로 나뉘어 있었다.

- **작업 중단 후 이전:** 진행 중인 herdr-crew 세션은 옛 경로(`crew.py`, `RULES.md` 등)를 쓰므로 진행 중인 작업을 끝낸 뒤 옮긴다. `git pull`부터 `install.py` 실행 사이에는 세션 시작 훅이 사라진 경로를 가리키므로 새 세션을 열지 않는다.

### Linux·macOS (및 Windows `core.symlinks=true`)

```bash
git -C j-skills pull
python3 j-skills/herdr-crew/scripts/install.py --dry-run   # 옮길 옛 링크·훅 확인
python3 j-skills/herdr-crew/scripts/install.py
```

### Windows에서 이전 `install.py`로 설치한 경우 (`herdr-crew-*/core` junction + `skip-worktree`)

이전 `install.py`가 `herdr-crew-*/core`를 디렉터리 연결(junction)과 `skip-worktree`로 바꾼 저장소에서는 `git pull`이 아래 오류로 거부된다.

```text
error: Your local changes to the following files would be overwritten by merge: herdr-crew-agy/core, herdr-crew-claude/core, herdr-crew-codex/core
```

PowerShell을 저장소의 상위 폴더에서 열어 `git pull` 전에 junction과 `skip-worktree`를 먼저 푼다(`cmd /c rmdir`에 `/s`를 붙이지 않는다).

```powershell
Set-Location j-skills
git status --porcelain          # 출력이 없어야 한다
foreach ($n in 'claude','codex','agy') {
  $p = "herdr-crew-$n\core"
  if ((Get-Item $p -Force).LinkType -ne 'Junction') { "STOP not a junction: $p"; return }
  cmd /c rmdir $p               # 링크만 지운다. /s 를 붙이지 않는다
  git update-index --no-skip-worktree "herdr-crew-$n/core"
  git checkout -- "herdr-crew-$n/core"
}
git pull
python3 herdr-crew/scripts/install.py --dry-run
python3 herdr-crew/scripts/install.py
```

### `install.py`가 이전하는 항목과 주의

- 옛 링크(`herdr-crew-claude`, `herdr-crew-codex`, `herdr-crew-agy`)가 링크(또는 junction)이고 대상의 마지막 이름이 일치하면(대상이 사라진 끊긴 링크 포함) 새 `herdr-crew` 링크를 먼저 만든 뒤 옛 링크 자체만 지운다. 대상 폴더 내용이나 실제 폴더·파일은 건드리지 않으며, 사전 검사에서 하나라도 조건에 맞지 않으면 아무것도 바꾸지 않고 `STOP:`을 내고 멈춘다.
- 각 도구의 세션 시작 훅 설정에서 옛 경로(`herdr-crew-core`, `herdr-crew-<host>/core`) 명령을 새 경로로 그 자리에서 바꾼다. 같은 파일의 다른 훅은 순서와 내용까지 유지하며, 바꾸기 전 백업을 만든다.
- 이전 설치가 저장소 `.git/info/exclude`에 남긴 `/herdr-crew-*/core/` 줄이 있으면 함께 지운다.
- **Codex 훅 재승인:** Codex는 세션 시작 훅 명령이 바뀌면 Codex에서 `/hooks`를 열어 SessionStart 훅을 다시 승인해야 할 수 있다.

## 5. 사용량

claude 사용률은 `<설정 폴더>/plugins/oh-my-claudecode/.usage-cache-anthropic.json`(oh-my-claudecode HUD)과 `~/.hud/cache/claude-usage-<해시>.json`(직접 만든 `hud.mjs` 상태줄) 중 더 최근 것을 쓴다. 둘 다 없으면 unknown이고 95% 차단이 적용되지 않는다. Codex는 `~/.codex/sessions` 로그를 읽는다.

## 6. 확인

```bash
CREW="python3 j-skills/herdr-crew/scripts/crew.py --main claude"
$CREW refresh --dry-run    # error·missing·untiered 확인
$CREW pick lookup          # 첫 실행은 종료 코드 3(STALE)이 정상
$CREW status
```
