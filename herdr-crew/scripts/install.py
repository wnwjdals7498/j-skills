#!/usr/bin/env python3
"""herdr-crew 스킬 링크와 세션 시작 훅을 등록한다(Linux·macOS·Windows 공용).

사용: python3 install.py [--dry-run]

- 설치된 도구에만 적용한다. 이미 등록돼 있으면 건너뛴다(다시 실행해도 중복되지 않는다).
- 바꾸는 설정 파일은 먼저 `<파일>.bak-<시각>-herdr-env`로 백업한다.
- Claude 계정 폴더는 crew.py와 같은 설정(seed-tiers.json + ~/.config/herdr-crew/local.json)에서 읽는다.
- 이전 버전(herdr-crew-claude/-codex/-agy/-core)의 링크·훅을 단일 `herdr-crew` 구조로 이전한다.
- 모든 대상 도구의 링크·설정 파일·쓰기 가능 여부를 먼저 검사해 하나라도 걸리면 아무것도 바꾸지 않고 STOP한다.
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
CREW_HOOK_RE = re.compile(
    r'(?:^|[\s"\'/\\])'
    r'(?:herdr-crew|herdr-crew-core|herdr-crew-(?:claude|codex|agy)[/\\]core)'
    r'[/\\]hooks[/\\]session-start\.(?:py|sh)'
    r'(?=$|[\s"\'])'
)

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

    # ---- 파일·권한 ----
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
        if p.exists():
            try:
                raw = p.read_text(encoding='utf-8')
            except (OSError, UnicodeDecodeError) as exc:
                raise Stop(f'설정 파일 읽기 실패 {p}: {exc}') from exc
            if raw.strip():
                try:
                    data = json.loads(raw)
                except ValueError as exc:
                    raise Stop(f'설정 JSON 오류 {p}: {exc}') from exc
                if not isinstance(data, dict):
                    raise Stop(f'설정 파일 최상위가 JSON 객체가 아님 {p}')
                return data
        return json.loads(json.dumps(default))

    def save(self, p, data):
        if self.dry:
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

    @staticmethod
    def nearest_existing(path):
        cur = Path(path)
        while not cur.exists():
            if cur.parent == cur:
                break
            cur = cur.parent
        return cur

    def check_dir_writable(self, path):
        cur = self.nearest_existing(path)
        if not cur.is_dir():
            raise Stop(f'디렉터리가 아님 {cur}')
        if not os.access(cur, os.W_OK):
            raise Stop(f'쓰기 권한 없음 {cur}')

    def check_file_writable(self, path):
        self.check_dir_writable(path.parent)
        if path.exists():
            if not path.is_file():
                raise Stop(f'파일이 아님 {path}')
            if not os.access(path, os.W_OK):
                raise Stop(f'쓰기 권한 없음 {path}')
            if not self.dry:
                try:
                    with open(path, 'r+b'):
                        pass
                except OSError as exc:
                    raise Stop(f'쓰기 권한 없음 {path}: {exc}') from exc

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
        proc = subprocess.run(['cmd', '/c', 'mklink', '/J', str(dst), str(src)],
                              capture_output=True, text=True, errors='replace', check=False)
        if proc.returncode or not self.same(dst, src):
            raise Stop(f'junction 생성 실패 {dst}: {proc.stdout.strip()} {proc.stderr.strip()}')
        return 'junction'

    def plan_links(self, skills_dir, old_name):
        new = skills_dir / 'herdr-crew'
        old = skills_dir / old_name
        if os.path.lexists(new):
            if self.same(new, SKILL_DIR):
                new_action = 'ok'
            else:
                raise Stop(f'다른 대상이 이미 있음 {new} -> {os.path.realpath(new)}')
        else:
            self.check_dir_writable(skills_dir)
            new_action = 'create'
        old_action = None
        if os.path.lexists(old):
            if not self.is_link(old):
                raise Stop(f'이전 스킬 경로가 링크가 아님 {old}')
            try:
                target = os.readlink(old)
            except OSError as exc:
                raise Stop(f'이전 스킬 링크 대상을 읽을 수 없음 {old}: {exc}') from exc
            if os.path.normcase(self.path_basename(target)) != os.path.normcase(old_name):
                raise Stop(f'이전 스킬 링크 대상이 다름 {old} -> {target}')
            self.check_dir_writable(skills_dir)
            old_action = (old, target)
        return {'new': new, 'new_action': new_action, 'old_action': old_action}

    def apply_links(self, link_plan):
        new = link_plan['new']
        if self.dry:
            if link_plan['new_action'] == 'ok':
                self.say('link ok', new)
            else:
                self.say('link create', new, '->', SKILL_DIR)
        elif os.path.lexists(new):
            if self.same(new, SKILL_DIR):
                self.say('link ok', new)
            else:
                raise Stop(f'다른 대상이 이미 있음 {new} -> {os.path.realpath(new)}')
        else:
            new.parent.mkdir(parents=True, exist_ok=True)
            kind = self.make_dir_link(new, SKILL_DIR)
            self.say('link created', f'({kind})', new, '->', SKILL_DIR)
        if link_plan['old_action']:
            old, target = link_plan['old_action']
            if self.dry:
                self.say('old link remove', old, '->', target)
            elif os.path.lexists(old):
                self.remove_link(old)
                self.say('old link removed', old, '->', target)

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
        self.check_file_writable(exclude)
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
        return isinstance(cmd, str) and bool(CREW_HOOK_RE.search(cmd))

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

    def plan_nested_hook(self, path, default, cmd, new_entry):
        data = self.load(path, default)
        if 'hooks' in data and not isinstance(data['hooks'], dict):
            raise Stop(f'hooks 항목이 JSON 객체가 아님 {path}')
        hooks = data.setdefault('hooks', {})
        if 'SessionStart' in hooks and not isinstance(hooks['SessionStart'], list):
            raise Stop(f'SessionStart 항목이 배열이 아님 {path}')
        starts = hooks.setdefault('SessionStart', [])
        state = self.update_nested_hooks(starts, cmd)
        if state == 'none':
            starts.append(new_entry)
            state = 'added'
        if state != 'ok':
            self.check_file_writable(path)
        return {'path': path, 'data': data, 'state': state, 'cmd': cmd}

    def plan_agy_hook(self, path, cmd):
        data = self.load(path, {})
        if 'herdr-crew' not in data:
            data['herdr-crew'] = {'SessionStart': [{'type': 'command', 'command': cmd, 'timeout': 5}]}
            state = 'added'
        else:
            entry = data['herdr-crew']
            if not isinstance(entry, dict):
                raise Stop(f'herdr-crew 항목이 JSON 객체가 아님 {path}')
            if 'SessionStart' not in entry:
                entry['SessionStart'] = [{'type': 'command', 'command': cmd, 'timeout': 5}]
                state = 'added'
            else:
                starts = entry['SessionStart']
                if not isinstance(starts, list):
                    raise Stop(f'SessionStart 항목이 배열이 아님 {path}')
                state = self.update_flat_hooks(starts, cmd)
                if state == 'none':
                    starts.append({'type': 'command', 'command': cmd, 'timeout': 5})
                    state = 'added'
        if state != 'ok':
            self.check_file_writable(path)
        return {'path': path, 'data': data, 'state': state, 'cmd': cmd}

    def apply_hook(self, hook_plan):
        p = hook_plan['path']
        state = hook_plan['state']
        if state == 'ok':
            self.say('hook ok', p)
            return
        self.backup(p)
        self.save(p, hook_plan['data'])
        if state == 'updated':
            self.say('hook updated', p, '->', hook_plan['cmd'])
        else:
            self.say('hook added', p)

    def plan_claude(self):
        actions = []
        tiers = crew.load_tiers()
        seen = []
        for agent, config in crew.claude_agents(tiers).items():
            d = crew.expand(config.get('config_dir', ''))
            exe = shutil.which(crew.launch_spec(config)[1][0])
            if not config.get('config_dir') or not exe:
                actions.append({'kind': 'note', 'parts': (f'{agent}: 실행 파일 없음, 건너뜀', crew.launch_spec(config)[1][0])})
                continue
            if not d.is_dir():
                actions.append({'kind': 'note', 'parts': (f'{agent}: 설정 폴더 없음, 건너뜀', d)})
                continue
            if any(self.same(d, s) for s in seen):
                continue
            seen.append(d)
            link_plan = self.plan_links(d / 'skills', 'herdr-crew-claude')
            cmd = self.hook_cmd(link_plan['new'], 'claude')
            entry = {'matcher': '^(startup|resume|clear|compact)$',
                     'hooks': [{'type': 'command', 'command': cmd, 'timeout': 5}]}
            hook_plan = self.plan_nested_hook(d / 'settings.json', {}, cmd, entry)
            actions.append({'kind': 'target', 'header': (f'{agent}: 설정 폴더', d), 'links': link_plan, 'hook': hook_plan})
        return actions

    def plan_codex(self):
        if not shutil.which('codex'):
            return [{'kind': 'note', 'parts': ('codex 없음, 건너뜀',)}]
        link_plan = self.plan_links(self.home / '.codex' / 'skills', 'herdr-crew-codex')
        cmd = self.hook_cmd(link_plan['new'], 'codex')
        entry = {'hooks': [{'command': cmd, 'timeout': 5, 'type': 'command'}]}
        hook_plan = self.plan_nested_hook(self.home / '.codex' / 'hooks.json', {'hooks': {}}, cmd, entry)
        return [{'kind': 'target', 'header': None, 'links': link_plan, 'hook': hook_plan}]

    def plan_agy(self):
        if not shutil.which('agy'):
            return [{'kind': 'note', 'parts': ('agy 없음, 건너뜀',)}]
        link_plan = self.plan_links(self.home / '.gemini' / 'config' / 'skills', 'herdr-crew-agy')
        cmd = self.hook_cmd(link_plan['new'], 'agy')
        hook_plan = self.plan_agy_hook(self.home / '.gemini' / 'config' / 'hooks.json', cmd)
        return [{'kind': 'target', 'header': None, 'links': link_plan, 'hook': hook_plan}]

    def run(self):
        # 1단계(사전 검사): 어떤 링크·파일도 바꾸기 전에 모든 대상의 JSON·구조·권한·링크 조건을 검사한다.
        actions = self.plan_claude() + self.plan_codex() + self.plan_agy()
        # 2단계(적용): 사전 검사를 통과한 뒤에만 변경을 적용한다.
        self.cleanup_git_exclude()
        for action in actions:
            if action['kind'] == 'note':
                self.say(*action['parts'])
                continue
            if action['header']:
                self.say(*action['header'])
            self.apply_links(action['links'])
            self.apply_hook(action['hook'])


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description='herdr-crew 스킬 링크와 세션 시작 훅 등록')
    parser.add_argument('--dry-run', action='store_true', help='바꿀 내용만 출력하고 파일을 쓰지 않는다')
    args = parser.parse_args(argv)
    try:
        Installer(args.dry_run).run()
    except (Stop, ValueError, OSError) as exc:
        print('STOP:', exc, flush=True)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
