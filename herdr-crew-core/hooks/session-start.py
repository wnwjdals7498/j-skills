#!/usr/bin/env python3
"""herdr-crew 세션 시작 훅. 사용: session-start.py <claude|codex|agy>

herdr 안(HERDR_ENV=1)일 때만 메인/서브 역할 한 줄을 문맥에 넣는다.
claude·codex는 stdout 텍스트, agy는 injectSteps JSON을 쓴다.
Linux·macOS·Windows 공용이다. 출력은 로캘과 상관없이 UTF-8로 쓴다.
"""
import json
import os
import sys

SKILLS = {'claude': 'herdr-crew-claude', 'codex': 'herdr-crew-codex', 'agy': 'herdr-crew-agy'}


def message(host, env):
    if env.get('HERDR_ENV') != '1':
        return ''
    if env.get('HERDR_CREW_ROLE') == 'sub':
        return ('[herdr-crew] 이 세션은 herdr 서브 세션이다(HERDR_CREW_ROLE=sub). herdr-crew 스킬을 적용하지 않는다. '
                '받은 지시문을 직접 수행하고 다른 에이전트에게 위임하지 않는다.')
    return (f'[herdr-crew] 이 세션은 herdr 안의 메인 세션이다(HERDR_ENV=1). 어떤 작업이든 시작하기 전에 {SKILLS[host]} 스킬을 읽고 따른다. '
            '메인은 판단·서브 지시·사용자 소통만 한다.')


def render(host, env):
    if host not in SKILLS:
        return ''
    msg = message(host, env)
    if host == 'agy':
        return json.dumps({'injectSteps': [{'systemMessage': {'systemMessage': msg}}]} if msg else {}, ensure_ascii=False) + '\n'
    return msg + '\n' if msg else ''


def main(argv):
    out = render(argv[1] if len(argv) > 1 else '', os.environ)
    if out:
        sys.stdout.buffer.write(out.encode('utf-8'))
        sys.stdout.flush()
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
