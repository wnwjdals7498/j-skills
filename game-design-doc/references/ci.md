# 자동 검사 예시 (pre-commit 훅 · CI)

`check_gdd.py`는 표준 라이브러리만 쓰고 종료 코드가 0(오류 없음) 또는 1(오류 있음)이라 어느 CI에도 한 줄로 걸린다. 아래 경로(`docs/gdd`, `tools/game-design-doc/scripts/check_gdd.py`)는 예시다. 저장소에 맞게 바꾼다. 검사 항목과 JSON 형식은 [checker.md](checker.md)에 있다.

## 목차

- [시점별 옵션](#시점별-옵션)
- [pre-commit 훅 (git)](#pre-commit-훅-git)
- [GitHub Actions](#github-actions)
- [다른 CI (GitLab CI, Jenkins, 일반 셸)](#다른-ci-gitlab-ci-jenkins-일반-셸)
- [처음 걸 때](#처음-걸-때)

## 시점별 옵션

아래 예제는 본격 규모(`--scale full`)다. 표준이면 `--scale standard`, 한 장이면 `--scale lite`로 바꾸고 `--require-tests`를 뺀다.

| 시점 | 명령 | 이유 |
| --- | --- | --- |
| 커밋 전(작업 중) | `check_gdd.py docs/gdd --scale full` | 미확정 U, 없는 필수 절, 조건부 금지 동의어는 경고로만 보인다 |
| 풀 리퀘스트 | `check_gdd.py docs/gdd --scale full --require-tests --json` | 테스트 없는 RULE을 오류로 막는다. JSON은 주석 만들기용 |
| 최종본·릴리스 | `check_gdd.py docs/gdd --scale full --final --require-tests` | 남은 `OPEN_`·`미확정`·`TBD`, 미확정 U, 없는 필수 절도 오류 |
| 이미 쓴 문서에 처음 거는 날 | `check_gdd.py docs/gdd --rule-fields 근거 --skip synonym` | 한꺼번에 막히지 않게 검사를 줄이고, 고친 만큼 다시 켠다 |

번역본이 있으면 `--exclude en`처럼 빼고, 번역 폴더는 따로 한 번 더 검사한다(`check_gdd.py docs/gdd/en`).

## pre-commit 훅 (git)

`.git/hooks/pre-commit`에 두고 실행 권한을 준다. 스테이징된 GDD 파일이 있을 때만 돌고, 작업 트리가 아니라 **스테이징된 내용**을 검사한다(고쳐 놓고 `git add`를 잊은 경우를 막는다).

```bash
#!/usr/bin/env bash
# .git/hooks/pre-commit: 스테이징된 docs/gdd/*.md 를 검사한다.
set -euo pipefail

GDD_DIR="docs/gdd"
CHECK="tools/game-design-doc/scripts/check_gdd.py"
PYTHON="${PYTHON:-python3}"   # Windows의 Git Bash 에서는 PYTHON=python

if ! git diff --cached --name-only --diff-filter=ACMR -- "$GDD_DIR" | grep -q '\.md$'; then
  exit 0
fi

snapshot="$(mktemp -d)"
trap 'rm -rf "$snapshot"' EXIT
git ls-files -z -- "$GDD_DIR" | git checkout-index -z --stdin --prefix="$snapshot/"

if ! "$PYTHON" "$CHECK" "$snapshot/$GDD_DIR" --scale full --require-tests; then
  echo "GDD 검사 실패: 위 오류를 고친다. 일부러 남기는 줄은 <!-- check_gdd: ignore --> 로 뺀다." >&2
  exit 1
fi
```

[pre-commit](https://pre-commit.com) 프레임워크를 쓰면 로컬 훅 하나로 같은 일을 한다(작업 트리 기준).

```yaml
# .pre-commit-config.yaml
repos:
  - repo: local
    hooks:
      - id: check-gdd
        name: GDD 검사
        entry: python3 tools/game-design-doc/scripts/check_gdd.py docs/gdd --scale full --require-tests
        language: system
        pass_filenames: false
        files: ^docs/gdd/.*\.md$
```

## GitHub Actions

풀 리퀘스트마다 검사하고, 오류와 경고를 변경 파일의 줄에 주석으로 단다. 주석 스크립트는 아래 `gdd_annotate.py`를 `.github/scripts/`에 둔다.

```yaml
# .github/workflows/gdd-check.yml
name: gdd-check
on:
  pull_request:
    paths: ["docs/gdd/**", "tools/game-design-doc/**"]
  push:
    branches: [main]
    paths: ["docs/gdd/**"]

jobs:
  gdd:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.x"
      - name: GDD 검사
        env:
          GDD_DIR: docs/gdd
        run: |
          python tools/game-design-doc/scripts/check_gdd.py "$GDD_DIR" --scale full --require-tests --json > gdd-report.json || status=$?
          python .github/scripts/gdd_annotate.py < gdd-report.json
          exit "${status:-0}"
```

`.github/scripts/gdd_annotate.py`: JSON을 읽어 GitHub 워크플로 명령(`::error`, `::warning`)으로 바꾼다.

```python
import json
import os
import sys

sys.stdin.reconfigure(encoding="utf-8")    # Windows 러너의 cp949 입출력에서도 한글이 깨지지 않게
sys.stdout.reconfigure(encoding="utf-8")


def esc(text):
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


gdd_dir = os.environ.get("GDD_DIR", "docs/gdd").rstrip("/")
report = json.load(sys.stdin)
for level, items in (("error", report["errors"]), ("warning", report["warnings"])):
    for item in items:
        line = f",line={item['line']}" if item["line"] else ""
        print(f"::{level} file={gdd_dir}/{item['file']}{line},title={esc(item['check'])}::{esc(item['message'])}")
stats = report["stats"]
print(f"GDD 검사: 오류 {stats['errors']}건, 경고 {stats['warnings']}건, "
      f"RULE {stats['rules']}개 중 테스트 없는 것 {stats['rules_without_tests']}개")
```

릴리스 브랜치에는 같은 워크플로의 명령만 `--final`로 바꾼다.

```yaml
      - name: GDD 최종본 검사
        if: startsWith(github.ref, 'refs/heads/release/')
        run: python tools/game-design-doc/scripts/check_gdd.py docs/gdd --scale full --final --require-tests
```

## 다른 CI (GitLab CI, Jenkins, 일반 셸)

의존성이 없어서 이미지에 파이썬만 있으면 된다. 실패하면 단계가 실패한다.

```yaml
# .gitlab-ci.yml
gdd-check:
  image: python:3
  script:
    - python tools/game-design-doc/scripts/check_gdd.py docs/gdd --scale full --require-tests
  rules:
    - changes: ["docs/gdd/**/*"]
```

```bash
# 일반 셸: 결과를 파일로 남기고 실패하면 비정상 종료
python3 tools/game-design-doc/scripts/check_gdd.py docs/gdd --scale full --require-tests --json > gdd-report.json
```

## 처음 걸 때

- 규칙 항목이 아직 일부만 있으면 `--rule-fields 근거`처럼 필수 항목을 줄여 시작한다. 빈 문자열(`--rule-fields ""`)은 이 검사를 끈다.
- 용어표의 금지 동의어가 `type`, `level` 같은 흔한 영어 낱말이면 데이터 필드 이름과 겹쳐 오탐이 많다. 용어표에 `level(문장 중)`처럼 괄호 주석을 달면 경고 하나로 묶인다. 의도한 줄은 `<!-- check_gdd: ignore -->`로 뺀다.
- `--skip`에 쉼표로 이어 적어 검사를 하나씩 끌 수 있다. 쓸 수 있는 이름은 `range,synonym,rule-fields,const,contracts,modules,links`다. 끈 검사는 고친 뒤 다시 켠다.
- 파일 이름이 `L0-`·`L1-`로 시작하지 않으면 "검사 대상 없음"이 나온다. `--layer-pattern`으로 알려 준다.
