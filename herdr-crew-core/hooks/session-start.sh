#!/bin/sh
# herdr-crew 세션 시작 훅. 사용: session-start.sh <claude|codex|agy>
# 문구와 출력 형식은 session-start.py 한 곳에 둔다(Linux·macOS·Windows 공용).
# 이 파일은 기존에 `sh .../session-start.sh <host>`로 등록한 훅을 위한 진입점이다.
exec python3 "$(dirname "$0")/session-start.py" "$@"
