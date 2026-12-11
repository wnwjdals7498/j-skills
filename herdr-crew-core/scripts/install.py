#!/usr/bin/env python3
"""herdr-crew 스킬 링크와 세션 시작 훅을 등록한다(Linux·macOS·Windows 공용).

사용: python3 install.py [--dry-run]

- 설치된 도구에만 적용한다. 이미 등록돼 있으면 건너뛴다(다시 실행해도 중복되지 않는다).
- 바꾸는 설정 파일은 먼저 `<파일>.bak-<시각>-herdr-env`로 백업한다.
- Claude 계정 폴더는 crew.py와 같은 설정(seed-tiers.json + ~/.config/herdr-crew/local.json)에서 읽는다.
- Windows: 심볼릭 링크 권한이 없으면 디렉터리 연결(junction)을 쓰고, 텍스트 파일로 받아진
  저장소의 `herdr-crew-*/core` 링크를 junction으로 바꾼 뒤 git에서 숨긴다(skip-worktree, info/exclude).
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
CORE = HERE.parent
REPO = CORE.parent
WINDOWS = os.name == 'nt'
HOSTS = ('claude', 'codex', 'agy')

spec = importlib.util.spec_from_file_location('crew', HERE / 'crew.py')
crew = importlib.util.module_from_spec(spec)
spec.loader.exec_module(crew)


class Stop(Exception):
    pass


class Installer:
    def __init__(self, dry_run):
        self.dry = dry_run
        self.ts = time.strftime('%Y%m%d-%H%M%S')
        self.home = Path.home()

    def say(self, *parts):
        print(('[dry-run] ' if self.dry else '') + ' '.join(str(p) for p in parts), flush=True)

    # ---- 파일 ----
    def backup(self, p):
        if not p.exists():
            return
        b = p.with_name(p.name + f'.bak-{self.ts}-herdr-env')
        n = 1
        while b.exists():
            b = p.with_name(p.name + f'.bak-{self.ts}-{n}-herdr-env')
            n += 1
        if not self.dry:
            shutil.copy2(p, b)
        self.say('backup', b)

    @staticmethod
    def load(p, default):
        if p.exists() and p.read_text(encoding='utf-8').strip():
            return json.loads(p.read_text(encoding='utf-8'))
        return default

    def save(self, p, data):
        if self.dry:
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

    # ---- 링크 ----
    @staticmethod
    def same(a, b):
        return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))

    def make_dir_link(self, dst, src):
        try:
            os.symlink(src, dst, target_is_directory=True)
            return 'symlink'
        except OSError:
            if not WINDOWS:
                raise
        proc = subprocess.run(['cmd', '/c', 'mklink', '/J', str(dst), str(src)], capture_output=True, text=True, check=False)
        if proc.returncode or not self.same(dst, src):
            raise Stop(f'junction 생성 실패 {dst}: {proc.stdout.strip()} {proc.stderr.strip()}')
        return 'junction'

    def link(self, dst, src):
        if os.path.lexists(dst):
            if self.same(dst, src):
                self.say('link ok', dst)
                return
            raise Stop(f'다른 대상이 이미 있음 {dst} -> {os.path.realpath(dst)}')
        if self.dry:
            self.say('link create', dst, '->', src)
            return
        dst.parent.mkdir(parents=True, exist_ok=True)
        kind = self.make_dir_link(dst, src)
        self.say('link created', f'({kind})', dst, '->', src)

    # ---- Windows: 저장소의 core 링크 ----
    def git(self, *args):
        return subprocess.run(['git', '-C', str(REPO)] + list(args), capture_output=True, text=True, check=False)

    def fix_core_links(self):
        if not WINDOWS:
            return
        broken = []
        for host in HOSTS:
            core = REPO / f'herdr-crew-{host}' / 'core'
            if core.is_dir() and self.same(core, CORE):
                self.say('core ok', core)
            elif core.is_file() and core.read_text(encoding='utf-8', errors='replace').strip() == '../herdr-crew-core':
                broken.append(core)
            else:
                raise Stop(f'예상과 다른 core 경로 {core}')
        if not broken:
            return
        if not (REPO / '.git').exists():
            raise Stop('core 링크가 텍스트 파일인데 git 저장소가 아님: ' + str(REPO))
        for core in broken:
            rel = core.relative_to(REPO).as_posix()
            if self.dry:
                self.say('core fix', rel, '(텍스트 파일 → junction, git skip-worktree)')
                continue
            core.unlink()
            kind = self.make_dir_link(core, CORE)
            proc = self.git('update-index', '--skip-worktree', rel)
            if proc.returncode:
                raise Stop('git update-index 실패: ' + proc.stderr.strip())
            self.say('core fixed', f'({kind})', rel)
        exclude = REPO / '.git' / 'info' / 'exclude'
        line = '/herdr-crew-*/core/'
        text = exclude.read_text(encoding='utf-8') if exclude.exists() else ''
        if line not in text.splitlines():
            if not self.dry:
                exclude.parent.mkdir(parents=True, exist_ok=True)
                exclude.write_text(text + ('' if not text or text.endswith('\n') else '\n') + line + '\n', encoding='utf-8')
            self.say('git exclude', line)

    # ---- 훅 ----
    def hook_cmd(self, skill, host):
        if WINDOWS:
            # 공백이 없으면 따옴표를 붙이지 않는다(agy 훅 실행기의 따옴표 처리를 피함).
            script = (CORE / 'hooks' / 'session-start.py').as_posix()
            return f'python3 {script if re.fullmatch(r"[A-Za-z0-9:/._-]+", script) else chr(34) + script + chr(34)} {host}'
        return 'sh ' + shlex.quote(str(skill / 'core' / 'hooks' / 'session-start.sh')) + ' ' + host

    @staticmethod
    def registered(obj):
        return 'herdr-crew' in json.dumps(obj, ensure_ascii=False)

    def claude(self):
        tiers = crew.load_tiers()
        seen = []
        for agent, config in crew.claude_agents(tiers).items():
            d = crew.expand(config.get('config_dir', ''))
            exe = shutil.which(crew.launch_spec(config)[1][0])
            if not config.get('config_dir') or not exe:
                self.say(f'{agent}: 실행 파일 없음, 건너뜀', crew.launch_spec(config)[1][0])
                continue
            if not d.is_dir():
                self.say(f'{agent}: 설정 폴더 없음, 건너뜀', d)
                continue
            if any(self.same(d, s) for s in seen):
                continue
            seen.append(d)
            self.say(f'{agent}: 설정 폴더', d)
            skill = d / 'skills' / 'herdr-crew-claude'
            self.link(skill, REPO / 'herdr-crew-claude')
            p = d / 'settings.json'
            s = self.load(p, {})
            starts = s.setdefault('hooks', {}).setdefault('SessionStart', [])
            if self.registered(starts):
                self.say('hook ok', p)
                continue
            self.backup(p)
            starts.append({'matcher': '^(startup|resume|clear|compact)$',
                           'hooks': [{'type': 'command', 'command': self.hook_cmd(skill, 'claude'), 'timeout': 5}]})
            self.save(p, s)
            self.say('hook added', p)

    def codex(self):
        if not shutil.which('codex'):
            self.say('codex 없음, 건너뜀')
            return
        skill = self.home / '.codex' / 'skills' / 'herdr-crew-codex'
        self.link(skill, REPO / 'herdr-crew-codex')
        p = self.home / '.codex' / 'hooks.json'
        s = self.load(p, {'hooks': {}})
        starts = s.setdefault('hooks', {}).setdefault('SessionStart', [])
        if self.registered(starts):
            self.say('hook ok', p)
            return
        self.backup(p)
        starts.append({'hooks': [{'command': self.hook_cmd(skill, 'codex'), 'timeout': 5, 'type': 'command'}]})
        self.save(p, s)
        self.say('hook added', p)

    def agy(self):
        if not shutil.which('agy'):
            self.say('agy 없음, 건너뜀')
            return
        skill = self.home / '.gemini' / 'config' / 'skills' / 'herdr-crew-agy'
        self.link(skill, REPO / 'herdr-crew-agy')
        p = self.home / '.gemini' / 'config' / 'hooks.json'
        s = self.load(p, {})
        if 'herdr-crew' in s:
            self.say('hook ok', p)
            return
        self.backup(p)
        s['herdr-crew'] = {'SessionStart': [{'type': 'command', 'command': self.hook_cmd(skill, 'agy'), 'timeout': 5}]}
        self.save(p, s)
        self.say('hook added', p)

    def run(self):
        self.fix_core_links()
        self.claude()
        self.codex()
        self.agy()


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description='herdr-crew 스킬 링크와 세션 시작 훅 등록')
    parser.add_argument('--dry-run', action='store_true', help='바꿀 내용만 출력하고 파일을 쓰지 않는다')
    args = parser.parse_args(argv)
    try:
        Installer(args.dry_run).run()
    except (Stop, ValueError) as exc:
        print('STOP:', exc, flush=True)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
