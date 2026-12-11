#!/usr/bin/env python3
"""herdr-crew 스킬 링크와 세션 시작 훅을 등록한다(Linux·macOS·Windows 공용).

사용: python3 install.py [--dry-run]

- 설치된 도구에만 적용한다. 이미 등록돼 있으면 건너뛴다(다시 실행해도 중복되지 않는다).
- 바꾸는 설정 파일은 먼저 `<파일>.bak-<시각>-herdr-env`로 백업한다.
- Claude 계정 폴더는 crew.py와 같은 설정(seed-tiers.json + ~/.config/herdr-crew/local.json)에서 읽는다.
- 이전 버전(herdr-crew-claude/-codex/-agy/-core)의 링크·훅을 단일 `herdr-crew` 구조로 이전한다.
- Windows: 심볼릭 링크 권한이 없으면 디렉터리 연결(junction)을 쓴다.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
SKILL_DIR = HERE.parent
REPO = SKILL_DIR.parent
WINDOWS = os.name == 'nt'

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

    @staticmethod
    def is_link(p):
        if os.path.islink(p):
            return True
        isjunction = getattr(os.path, 'isjunction', None)
        if isjunction and isjunction(p):
            return True
        if WINDOWS:
            try:
                st = os.lstat(p)
            except OSError:
                return False
            tag = getattr(st, 'st_reparse_tag', 0)
            if tag and tag == getattr(stat, 'IO_REPARSE_TAG_MOUNT_POINT', -1):
                return True
        return False

    @staticmethod
    def path_basename(raw):
        cleaned = str(raw).rstrip('/\\')
        return re.split(r'[\\/]', cleaned)[-1] if cleaned else ''

    @staticmethod
    def remove_link(p):
        try:
            os.unlink(p)
        except PermissionError:
            if not WINDOWS:
                raise
            os.rmdir(p)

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

    def remove_old_link(self, old, old_name):
        if not os.path.lexists(old):
            return
        if not self.is_link(old):
            raise Stop(f'이전 스킬 경로가 링크가 아님 {old}')
        try:
            target = os.readlink(old)
        except OSError as exc:
            raise Stop(f'이전 스킬 링크 대상을 읽을 수 없음 {old}: {exc}') from exc
        if os.path.normcase(self.path_basename(target)) != os.path.normcase(old_name):
            raise Stop(f'이전 스킬 링크 대상이 다름 {old} -> {target}')
        if self.dry:
            self.say('old link remove', old, '->', target)
            return
        self.remove_link(old)
        self.say('old link removed', old, '->', target)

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

    def migrate_link(self, skills_dir, old_name):
        old = skills_dir / old_name
        new = skills_dir / 'herdr-crew'
        if os.path.lexists(new) and not self.same(new, SKILL_DIR):
            raise Stop(f'다른 대상이 이미 있음 {new} -> {os.path.realpath(new)}')
        self.remove_old_link(old, old_name)
        self.link(new, SKILL_DIR)
        return new

    # ---- 이전 설치 잔여 정리 ----
    def cleanup_git_exclude(self):
        git_dir = REPO / '.git'
        if not git_dir.is_dir():
            return
        exclude = git_dir / 'info' / 'exclude'
        if not exclude.is_file():
            return
        text = exclude.read_text(encoding='utf-8')
        lines = text.splitlines(keepends=True)
        kept = [ln for ln in lines if ln.strip() != '/herdr-crew-*/core/']
        if len(kept) == len(lines):
            return
        if not self.dry:
            exclude.write_text(''.join(kept), encoding='utf-8')
        self.say('git exclude removed', '/herdr-crew-*/core/')

    # ---- 훅 ----
    def hook_cmd(self, skill, host):
        if WINDOWS:
            # 공백이 없으면 따옴표를 붙이지 않는다(agy 훅 실행기의 따옴표 처리를 피함).
            script = (SKILL_DIR / 'hooks' / 'session-start.py').as_posix()
            return f'python3 {script if re.fullmatch(r"[A-Za-z0-9:/._-]+", script) else chr(34) + script + chr(34)} {host}'
        return 'sh ' + shlex.quote(str(skill / 'hooks' / 'session-start.sh')) + ' ' + host

    @staticmethod
    def is_crew_hook_cmd(cmd):
        return isinstance(cmd, str) and 'herdr-crew' in cmd and 'session-start.' in cmd

    @classmethod
    def update_nested_hooks(cls, entries, new_cmd):
        found = False
        changed = False
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            hooks = entry.get('hooks')
            if not isinstance(hooks, list):
                continue
            for hook in hooks:
                if isinstance(hook, dict) and cls.is_crew_hook_cmd(hook.get('command')):
                    found = True
                    if hook['command'] != new_cmd:
                        hook['command'] = new_cmd
                        changed = True
        if not found:
            return 'none'
        return 'updated' if changed else 'ok'

    @classmethod
    def update_flat_hooks(cls, hooks, new_cmd):
        found = False
        changed = False
        for hook in hooks:
            if isinstance(hook, dict) and cls.is_crew_hook_cmd(hook.get('command')):
                found = True
                if hook['command'] != new_cmd:
                    hook['command'] = new_cmd
                    changed = True
        if not found:
            return 'none'
        return 'updated' if changed else 'ok'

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
            skill = self.migrate_link(d / 'skills', 'herdr-crew-claude')
            p = d / 'settings.json'
            s = self.load(p, {})
            starts = s.setdefault('hooks', {}).setdefault('SessionStart', [])
            cmd = self.hook_cmd(skill, 'claude')
            state = self.update_nested_hooks(starts, cmd)
            if state == 'ok':
                self.say('hook ok', p)
                continue
            self.backup(p)
            if state == 'none':
                starts.append({'matcher': '^(startup|resume|clear|compact)$',
                               'hooks': [{'type': 'command', 'command': cmd, 'timeout': 5}]})
                state = 'added'
            self.save(p, s)
            self.say('hook updated', p, '->', cmd) if state == 'updated' else self.say('hook added', p)

    def codex(self):
        if not shutil.which('codex'):
            self.say('codex 없음, 건너뜀')
            return
        skill = self.migrate_link(self.home / '.codex' / 'skills', 'herdr-crew-codex')
        p = self.home / '.codex' / 'hooks.json'
        s = self.load(p, {'hooks': {}})
        starts = s.setdefault('hooks', {}).setdefault('SessionStart', [])
        cmd = self.hook_cmd(skill, 'codex')
        state = self.update_nested_hooks(starts, cmd)
        if state == 'ok':
            self.say('hook ok', p)
            return
        self.backup(p)
        if state == 'none':
            starts.append({'hooks': [{'command': cmd, 'timeout': 5, 'type': 'command'}]})
            state = 'added'
        self.save(p, s)
        self.say('hook updated', p, '->', cmd) if state == 'updated' else self.say('hook added', p)

    def agy(self):
        if not shutil.which('agy'):
            self.say('agy 없음, 건너뜀')
            return
        skill = self.migrate_link(self.home / '.gemini' / 'config' / 'skills', 'herdr-crew-agy')
        p = self.home / '.gemini' / 'config' / 'hooks.json'
        s = self.load(p, {})
        cmd = self.hook_cmd(skill, 'agy')
        if 'herdr-crew' in s:
            entry = s['herdr-crew']
            starts = entry.get('SessionStart') if isinstance(entry, dict) else None
            if isinstance(starts, list):
                state = self.update_flat_hooks(starts, cmd)
                if state == 'ok':
                    self.say('hook ok', p)
                    return
                if state == 'none':
                    starts.append({'type': 'command', 'command': cmd, 'timeout': 5})
                    state = 'added'
            else:
                s['herdr-crew'] = {'SessionStart': [{'type': 'command', 'command': cmd, 'timeout': 5}]}
                state = 'updated'
            self.backup(p)
            self.save(p, s)
            self.say('hook updated', p, '->', cmd) if state == 'updated' else self.say('hook added', p)
            return
        self.backup(p)
        s['herdr-crew'] = {'SessionStart': [{'type': 'command', 'command': cmd, 'timeout': 5}]}
        self.save(p, s)
        self.say('hook added', p)

    def run(self):
        self.cleanup_git_exclude()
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
