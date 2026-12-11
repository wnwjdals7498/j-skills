#!/usr/bin/env python3
"""Select and manage a small crew of herdr agents."""
import argparse
import datetime as dt
import hashlib
import json
import mmap
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
from typing import Any

PERF = {'S': 1, 'M': 2, 'L': 3}
SHELLS = {'bash', 'zsh', 'sh', 'fish', 'dash', 'pwsh', 'powershell', 'cmd', 'nu'}
SEED = Path(__file__).resolve().parent.parent / 'seed-tiers.json'
WINDOWS = os.name == 'nt'
TEXT = {'text': True, 'encoding': 'utf-8', 'errors': 'replace'}


def expand(value):
    return Path(os.path.expandvars(str(value))).expanduser()


def same_path(a, b):
    try:
        return os.path.normcase(os.path.realpath(expand(a))) == os.path.normcase(os.path.realpath(expand(b)))
    except (OSError, ValueError):
        return False


def process_name(value):
    name = re.split(r'[\\/]', str(value))[-1].lower()
    return name[:-4] if name.endswith('.exe') else name


def now():
    return dt.datetime.now().astimezone()


def parse_time(value):
    if value is None:
        return None
    try:
        if isinstance(value, (int, float)):
            return dt.datetime.fromtimestamp(value, dt.timezone.utc)
        result = dt.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return result if result.tzinfo else result.astimezone()
    except (ValueError, OverflowError, OSError):
        return None


def home():
    return Path(os.environ.get('HERDR_CREW_HOME', str(Path.home() / '.config/herdr-crew'))).expanduser()


def read_json(path, default):
    try:
        with path.open(encoding='utf-8') as stream:
            return json.load(stream)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def load_tiers(create=False):
    path = home() / 'tiers.json'
    if not path.exists():
        if create:
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SEED, path)
        else:
            path = SEED
    with path.open(encoding='utf-8') as stream:
        tiers = json.load(stream)
    # 호스트별 덮어쓰기(local.json): 계정 폴더·실행 명령처럼 서버마다 다른 값만 둔다.
    local = read_json(home() / 'local.json', {})
    for agent, override in (local.get('agents', {}) if isinstance(local, dict) else {}).items():
        if isinstance(override, dict) and agent in tiers.get('agents', {}):
            tiers['agents'][agent] = dict(tiers['agents'][agent], **override)
    return tiers


def claude_agents(tiers):
    return {a: c for a, c in tiers.get('agents', {}).items() if c.get('kind') == 'claude'}


def main_agent(value=None, tiers=None):
    value = value or os.environ.get('HERDR_CREW_MAIN')
    if value == 'claude':
        config = os.environ.get('CLAUDE_CONFIG_DIR') or str(Path.home() / '.claude')
        for agent, entry in claude_agents(tiers or load_tiers()).items():
            if entry.get('config_dir') and same_path(config, entry['config_dir']):
                return agent
        return 'claude-co'
    return value


def launch_spec(config):
    """claude 계열 실행 정의를 (환경 변경, argv)로 푼다. command 앞의 `env -u X`·`K=V`도 해석한다."""
    tokens = shlex.split(config.get('command', 'claude'))
    env = {}
    if tokens and tokens[0] == 'env':
        tokens = tokens[1:]
        while tokens:
            if tokens[0] == '-u' and len(tokens) > 1:
                env[tokens[1]] = None; tokens = tokens[2:]
            elif re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*=.*', tokens[0]):
                key, val = tokens[0].split('=', 1); env[key] = val; tokens = tokens[1:]
            else:
                break
    for key, val in (config.get('env') or {}).items():
        env[key] = None if val is None else str(expand(val)) if str(val).startswith('~') else str(val)
    return env, tokens or ['claude']


def ps_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def shell_command(shell, config, model):
    """서브 패널 셸 문법에 맞춘 claude 실행 줄. posix는 기존 형식을 그대로 유지한다."""
    env, argv = launch_spec(config)
    if shell == 'posix':
        if config.get('env'):
            prefix = ['env'] + [x for k, v in env.items() for x in (['-u', k] if v is None else [k + '=' + v])]
            return 'HERDR_CREW_ROLE=sub ' + shlex.join(prefix + argv) + ' --model ' + shlex.quote(model)
        return 'HERDR_CREW_ROLE=sub ' + config['command'] + ' --model ' + shlex.quote(model)
    if shell == 'cmd':
        parts = ['set "HERDR_CREW_ROLE=sub"'] + ['set "' + k + '=' + ('' if v is None else v) + '"' for k, v in env.items()]
        return ' && '.join(parts + [subprocess.list2cmdline(argv + ['--model', model])])
    parts = ["$env:HERDR_CREW_ROLE='sub'"]
    for key, val in env.items():
        parts.append(f'Remove-Item Env:{key} -ErrorAction SilentlyContinue' if val is None else f'$env:{key}={ps_quote(val)}')
    return '; '.join(parts + ['& ' + ' '.join(ps_quote(x) for x in argv + ['--model', model])])


def pane_shell(herdr, pane):
    try:
        info = herdr.run(['pane', 'process-info', '--pane', pane])
        info = info.get('result', info) if isinstance(info, dict) else {}
        info = info.get('process_info', info)
        names = [process_name(p.get('name', '') if isinstance(p, dict) else p) for p in info.get('foreground_processes', [])]
    except (RuntimeError, AttributeError):
        names = []
    for name in names:
        if name in ('pwsh', 'powershell'): return 'powershell'
        if name == 'cmd': return 'cmd'
        if name in SHELLS: return 'posix'
    return 'powershell' if WINDOWS else 'posix'


def normalized_window(percent, reset, current=None):
    reset_time = parse_time(reset)
    if reset_time and reset_time <= (current or now()):
        return 0
    return percent


def claude_usage(data, current=None):
    current = current or now()
    payload = data.get('data', {})
    timestamp = data.get('timestamp')
    age = max(0, current.timestamp() - timestamp / 1000) if isinstance(timestamp, (int, float)) else None
    result = {'five': normalized_window(payload.get('fiveHourPercent'), payload.get('fiveHourResetsAt'), current),
              'week': normalized_window(payload.get('weeklyPercent'), payload.get('weeklyResetsAt'), current),
              'five_reset': payload.get('fiveHourResetsAt'), 'week_reset': payload.get('weeklyResetsAt'),
              'scoped': {}, 'age_seconds': age, 'stale_cache': age is not None and age > 21600, 'source': 'claude cache'}
    for bucket in payload.get('scopedWeeklyBuckets', []):
        result['scoped'][bucket.get('id')] = normalized_window(bucket.get('percent'), bucket.get('resetsAt'), current)
    return result


def find_rates(obj):
    if isinstance(obj, dict):
        if isinstance(obj.get('rate_limits'), dict):
            return obj['rate_limits']
        for value in obj.values():
            found = find_rates(value)
            if found is not None:
                return found
    if isinstance(obj, list):
        for value in obj:
            found = find_rates(value)
            if found is not None:
                return found
    return None


def codex_usage(lines, current=None):
    rates = None
    for line in lines:
        try:
            found = find_rates(json.loads(line))
            if found is not None:
                rates = found
        except (ValueError, TypeError):
            continue
    result: dict[str, Any] = {'source': 'codex session', 'scoped': {}}
    for window in (rates or {}).get('primary', {}), (rates or {}).get('secondary', {}):
        if not isinstance(window, dict) or not isinstance(window.get('window_minutes'), (int, float)):
            continue
        key = 'week' if window['window_minutes'] >= 1440 else 'five'
        result[key] = normalized_window(window.get('used_percent'), window.get('resets_at'), current)
        reset = parse_time(window.get('resets_at'))
        result[key + '_reset'] = reset.isoformat() if reset else None
    return result


def hud_usage(data, current=None):
    """~/.hud/hud.mjs 캐시(/api/oauth/usage 원본)를 claude_usage 형식으로 바꾼다."""
    payload = data.get('data') or {}
    scoped = []
    for key, value in payload.items():
        if key.startswith('seven_day_') and isinstance(value, dict) and isinstance(value.get('utilization'), (int, float)):
            scoped.append({'id': key[len('seven_day_'):], 'percent': value['utilization'], 'resetsAt': value.get('resets_at')})
    for limit in payload.get('limits') or []:
        scope = (limit or {}).get('scope') or {}
        model = scope.get('model') if isinstance(scope, dict) else None
        if isinstance(model, dict) and limit.get('group') != 'session' and isinstance(limit.get('percent'), (int, float)):
            name = str(model.get('id') or model.get('display_name') or '').lower()
            scoped.append({'id': next((a for a in ('haiku', 'sonnet', 'opus', 'fable') if a in name), name), 'percent': limit['percent'], 'resetsAt': limit.get('resets_at')})
    five, week = payload.get('five_hour') or {}, payload.get('seven_day') or {}
    converted = {'timestamp': data.get('fetchedAt'), 'data': {
        'fiveHourPercent': five.get('utilization'), 'fiveHourResetsAt': five.get('resets_at'),
        'weeklyPercent': week.get('utilization'), 'weeklyResetsAt': week.get('resets_at'), 'scopedWeeklyBuckets': scoped}}
    return dict(claude_usage(converted, current), source='hud cache')


def hud_cache_path(config_dir):
    # hud.mjs: sha1(path.resolve(dir).toLowerCase()).slice(0, 10)
    digest = hashlib.sha1(os.path.abspath(expand(config_dir)).lower().encode('utf-8')).hexdigest()[:10]
    return Path(os.environ.get('HERDR_CREW_HUD_DIR', str(Path.home() / '.hud'))).expanduser() / 'cache' / f'claude-usage-{digest}.json'


def claude_dir_usage(config_dir):
    found = []
    omc = expand(config_dir) / 'plugins/oh-my-claudecode/.usage-cache-anthropic.json'
    if omc.exists():
        found.append(claude_usage(read_json(omc, {})))
    hud = hud_cache_path(config_dir)
    data = read_json(hud, {}) if hud.exists() else {}
    if isinstance(data.get('data'), dict) and isinstance(data.get('fetchedAt'), (int, float)):
        found.append(hud_usage(data))
    found = [u for u in found if u.get('age_seconds') is not None] or found
    return min(found, key=lambda u: u.get('age_seconds') if u.get('age_seconds') is not None else float('inf')) if found else {'source': 'unknown'}


def usages(tiers=None):
    result = {}
    for agent, config in claude_agents(tiers or load_tiers()).items():
        result[agent] = claude_dir_usage(config['config_dir']) if config.get('config_dir') else {'source': 'unknown'}
    files = list((Path.home() / '.codex/sessions').glob('*/*/*/*.jsonl'))
    if files:
        try:
            path = max(files, key=lambda p: p.stat().st_mtime)
            with path.open(encoding='utf-8') as stream:
                result['codex'] = codex_usage(stream)
            result['codex']['age_seconds'] = max(0, time.time() - path.stat().st_mtime)
        except OSError:
            result['codex'] = {'source': 'unknown'}
    else:
        result['codex'] = {'source': 'unknown'}
    result.update({'agy': {'source': 'unknown'}, 'opencode': {'source': 'unknown'}})
    return result


def rank(tiers, models, task, secret=False, avoid=(), allow_user_only=False):
    if task not in tiers['tasks']:
        raise ValueError('unknown task: ' + task)
    representatives: dict[str, tuple[tuple[Any, ...], dict[str, Any]]] = {}
    for index, (key, info) in enumerate(tiers['tiers'].items()):
        agent, model = key.split(':', 1)
        config = tiers['agents'].get(agent, {})
        if models is not None and not config.get('volatile_models') and (agent not in models or (models[agent] and model not in models[agent])):
            continue
        if (PERF[info['perf']] < PERF[tiers['tasks'][task]['min_perf']] or
                (info.get('user_only') and not allow_user_only) or agent in avoid or
                (secret and config.get('external_free')) or
                ('interactive_models' in config and model not in config['interactive_models'])):
            continue
        candidate = dict(info, agent=agent, model=model, key=key, index=index)
        score = (info['cost'], -PERF[info['perf']], index)
        if agent not in representatives or score < representatives[agent][0]:
            representatives[agent] = (score, candidate)
    order = tiers.get('tie_order', [])
    return sorted((v[1] for v in representatives.values()), key=lambda c: (c['cost'], -PERF[c['perf']], order.index(c['agent']) if c['agent'] in order else len(order)))


def handoff_status():
    try:
        proc = subprocess.run([shutil.which('handoff') or 'handoff', 'status'], capture_output=True, timeout=10, check=False, **TEXT)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return {m.group(1): m.group(2) for line in proc.stdout.splitlines() if (m := re.match(r'^\s*\d+\.\s+(\S+)\s+(\S+)', line))}


def select_candidates(candidates, main, usage, state, handoff, current=None, live_models=None):
    current = current or now()
    for c in candidates:
        if c['agent'].startswith('_'):
            continue
        u = usage.get(c['agent'], {})
        c['effective_cost'] = c['cost']
        reset = parse_time(u.get('week_reset'))
        if reset and 0 < (reset - current).total_seconds() <= 86400 and isinstance(u.get('week'), (int, float)) and u['week'] <= 50 and c['cost'] < 3:
            c['effective_cost'] = 0.5
        reasons = []
        if live_models is not None and c['agent'] in live_models and c['model'] not in live_models[c['agent']]:
            reasons.append('not-listed')
        for label, value in [('5h', u.get('five')), ('week', u.get('week')), ('scoped', u.get('scoped', {}).get(c['model']))]:
            if isinstance(value, (int, float)) and value >= 95:
                reasons.append(label + '>=95%')
        until = parse_time(state.get(c['agent'], {}).get('until'))
        if until and until > current:
            reasons.append('cooldown')
        if c['agent'] in ('agy', 'codex') and handoff.get(c['agent']) in ('cooldown', 'login_required', 'disabled'):
            reasons.append('handoff:' + handoff[c['agent']])
        c['reasons'] = reasons
    candidates[:] = [c for c in candidates if not c['agent'].startswith('_')]
    candidates.sort(key=lambda c: (c['agent'] == main, c['effective_cost'], -PERF[c['perf']]))
    selected = next((c for c in candidates if not c['reasons']), None)
    fallback = bool(selected and selected['agent'] == main and any(c['agent'] != main for c in candidates))
    return selected, fallback


def binary_aliases(path):
    names = ('haiku', 'sonnet', 'opus', 'fable')
    with open(os.path.realpath(path), 'rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as mapped:
        # 2.1.339 이후 실행 파일은 JS 문자열을 따옴표 없이 묶어 두므로, 에이전트 도구의 모델 별칭 안내문을 먼저 본다.
        listed = re.search(rb'Model override \(((?:`[a-z]+`, )+)or a full ID\)', mapped)
        if listed:
            return [name for name in names if b'`' + name.encode() + b'`' in listed.group(1)]
        return [name for name in names if mapped.find(('"' + name + '"').encode()) != -1]


def extract_models(tiers):
    models: dict[str, list[str]] = {}
    errors = {}
    for agent, config in tiers['agents'].items():
        if config.get('kind') == 'claude':
            executable = shutil.which(launch_spec(config)[1][0])
            if executable and config.get('config_dir') and not expand(config['config_dir']).is_dir():
                executable = None
        else:
            executable = shutil.which(agent)
        if not executable or (agent == 'opencode' and config.get('hosts') and socket.gethostname() not in config['hosts']):
            continue
        models[agent] = []
        try:
            if agent.startswith('claude-'):
                binary = shutil.which('claude')
                if not binary:
                    raise OSError('claude executable not found')
                models[agent] = binary_aliases(binary)
            else:
                args = {'agy': ['agy', 'models'], 'codex': ['codex', 'debug', 'models'], 'opencode': ['opencode', 'models']}[agent]
                result = subprocess.run([executable] + args[1:], capture_output=True, timeout=90, check=True, **TEXT)
                if agent == 'codex':
                    models[agent] = [m['slug'] for m in json.loads(result.stdout)['models'] if m.get('visibility') == 'list']
                elif agent == 'agy':
                    models[agent] = [line.split('\t')[0].strip() for line in result.stdout.splitlines() if '\t' in line and line.split('\t')[0].strip() and not line.lower().startswith('fetching')]
                else:
                    models[agent] = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            errors[agent] = str(exc)
    return models, errors


def get_live_models(tiers, candidates, state, current=None):
    current = current or now()
    cache = state.get('_live_models', {})
    if not isinstance(cache, dict):
        cache = {}
    result = {}
    changed = False
    for agent in dict.fromkeys(c['agent'] for c in candidates):
        config = tiers['agents'].get(agent, {})
        if not config.get('volatile_models'):
            continue
        entry = cache.get(agent, {})
        at = parse_time(entry.get('at')) if isinstance(entry, dict) else None
        age = (current - at).total_seconds() if at else None
        if age is not None and 0 <= age < 900 and isinstance(entry.get('models'), list):
            result[agent] = entry['models']
            continue
        models, errors = extract_models({'agents': {agent: config}})
        if agent not in errors and agent in models:
            result[agent] = models[agent]
            cache[agent] = {'at': current.isoformat(), 'models': models[agent]}
            changed = True
    if changed:
        state['_live_models'] = cache
        write_json(home() / 'state.json', state)
    return result


def make_catalog(tiers, models, errors):
    installed = {a + ':' + m for a, entries in models.items() for m in entries}
    known = set(tiers['tiers'])
    tasks = {}
    for task in tiers['tasks']:
        ranked = rank(tiers, models, task)
        tasks[task] = {'per_agent': {c['agent']: c['model'] for c in ranked}, 'priority': [c['key'] for c in ranked]}
    return {'updated_at': now().isoformat(), 'models': models, 'untiered': sorted(installed - known),
            'missing': sorted(known - installed), 'tasks': tasks, 'errors': errors}


class HerdrError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


class Herdr:
    def run(self, args):
        try:
            result = subprocess.run([shutil.which('herdr') or 'herdr'] + args, capture_output=True, check=False, **TEXT)
        except OSError as exc:
            raise RuntimeError(str(exc)) from exc
        if result.returncode:
            message = result.stderr.strip() or result.stdout.strip() or 'herdr failed'
            code = None
            for output in (result.stderr, result.stdout):
                try:
                    data = json.loads(output)
                    error = data.get('error', {}) if isinstance(data, dict) else {}
                    if isinstance(error, dict) and error.get('code'):
                        code = error['code']
                        break
                except ValueError:
                    pass
            raise HerdrError(message, code)
        try:
            return json.loads(result.stdout) if result.stdout.strip() else {}
        except ValueError:
            return result.stdout.strip()


def items(data, key):
    data = data.get('result', data) if isinstance(data, dict) else data
    return data if isinstance(data, list) else data.get(key, [])


def workspace():
    value = os.environ.get('HERDR_WORKSPACE_ID')
    if not value:
        raise RuntimeError('HERDR_WORKSPACE_ID is required')
    return value


def subs_panes(herdr, wid):
    tabs = items(herdr.run(['tab', 'list', '--workspace', wid]), 'tabs')
    tab = next((t for t in tabs if t.get('label') == 'subs'), None)
    if not tab:
        return None, []
    tid = tab.get('tab_id', tab.get('id'))
    panes = items(herdr.run(['pane', 'list', '--workspace', wid]), 'panes')
    return tab, [p for p in panes if p.get('tab_id') == tid]


def pane_id(pane):
    return pane.get('pane_id', pane.get('id'))


def split_direction(width, height):
    return 'right' if width / 2 >= height else 'down'


def generate_name(wid, pane, agent):
    name = (wid.lower() + '-' + pane.rsplit(':', 1)[-1].lower() + '-' + agent.lower())[:32]
    validate_name(name)
    return name


def validate_name(name):
    if not re.fullmatch(r'[a-z][a-z0-9_-]{0,31}', name):
        raise ValueError('invalid agent name: ' + name)


def emit(data, json_output=False):
    print(json.dumps(data, ensure_ascii=False, indent=2) if json_output else data)


def add_common(parser, suppress=False):
    default = argparse.SUPPRESS if suppress else None
    parser.add_argument('--main', choices=['claude', 'claude-co', 'claude-per', 'codex', 'agy', 'opencode'], default=default)
    parser.add_argument('--json', action='store_true', default=argparse.SUPPRESS if suppress else False)


def parser_build():
    p = argparse.ArgumentParser(description=__doc__)
    add_common(p)
    subs = p.add_subparsers(dest='cmd', required=True)
    for name in ['status', 'models', 'refresh', 'pick', 'slot', 'launch', 'release', 'cooldown', 'rundir']:
        sub = subs.add_parser(name)
        add_common(sub, True)
        if name == 'refresh': sub.add_argument('--dry-run', action='store_true')
        if name == 'pick':
            sub.add_argument('task'); sub.add_argument('--secret', action='store_true'); sub.add_argument('--avoid', action='append', default=[])
            sub.add_argument('--allow-stale', action='store_true'); sub.add_argument('--allow-user-only', action='store_true')
        # Windows(Git Bash)의 PWD는 /d/... 형식이라 herdr.exe가 못 읽는다.
        if name == 'slot': sub.add_argument('--cwd', default=str(Path.cwd()) if WINDOWS else os.environ.get('PWD', str(Path.cwd())))
        if name == 'launch':
            sub.add_argument('agent'); sub.add_argument('model'); sub.add_argument('--pane', required=True); sub.add_argument('--name'); sub.add_argument('--effort'); sub.add_argument('--timeout', type=int, default=60000)
        if name == 'release': sub.add_argument('target')
        if name == 'cooldown':
            sub.add_argument('agent', nargs='?'); sub.add_argument('--minutes', type=int); sub.add_argument('--reason', default=''); sub.add_argument('--clear', metavar='AGENT')
    return p


def run(args, herdr=None):
    herdr = herdr or Herdr()
    tiers = load_tiers(create=args.cmd == 'refresh' and not args.dry_run)
    main = main_agent(args.main, tiers)
    if args.cmd == 'models':
        models, errors = extract_models(tiers)
        if args.json: emit({'models': models, 'errors': errors}, True)
        else:
            for agent in tiers['agents']: print(f"{agent}: {len(models.get(agent, []))} {errors.get(agent, '')}")
    elif args.cmd == 'refresh':
        models, errors = extract_models(tiers)
        catalog = make_catalog(tiers, models, errors)
        old = read_json(home() / 'catalog.json', {})
        changes = {task: {'before': old.get('tasks', {}).get(task, {}).get('priority', []), 'after': value['priority']} for task, value in catalog['tasks'].items() if old.get('tasks', {}).get(task, {}).get('priority', []) != value['priority']}
        if not args.dry_run: write_json(home() / 'catalog.json', catalog)
        if args.json: emit(dict(catalog, changes=changes), True)
        else:
            print('untiered:', ', '.join(catalog['untiered']) or '-')
            print('missing:', ', '.join(catalog['missing']) or '-')
            for task, value in catalog['tasks'].items(): print(task + ': ' + ', '.join(value['priority']))
            print('changes:', json.dumps(changes, ensure_ascii=False))
            for agent, error in errors.items(): print(f'error {agent}: {error}')
    elif args.cmd == 'pick':
        if main not in tiers['agents']: raise ValueError('main agent is required')
        catalog = read_json(home() / 'catalog.json', None)
        updated = parse_time(catalog.get('updated_at')) if isinstance(catalog, dict) else None
        stale = not updated or (now() - updated).total_seconds() >= 168 * 3600
        if stale and not args.allow_stale:
            emit({'error': 'STALE'} if args.json else 'STALE: refresh catalog', args.json); return 3
        if stale and not args.json: print('STALE: using available catalog or seed')
        ranked = rank(tiers, catalog.get('models') if catalog else None, args.task, args.secret, args.avoid, args.allow_user_only)
        usage = usages(tiers)
        state = read_json(home() / 'state.json', {})
        live_models = get_live_models(tiers, ranked, state)
        selected, fallback = select_candidates(ranked, main, usage, state, handoff_status(), live_models=live_models)
        if args.json:
            emit({'selected': selected, 'main_fallback': fallback, 'stale': stale, 'candidates': ranked}, True)
        elif selected:
            u = usage.get(selected['agent'], {})
            print(f"PICK {selected['key']} cost={selected['effective_cost']} perf={selected['perf']} 5h={u.get('five', 'unknown')}% week={u.get('week', 'unknown')}% reset={u.get('week_reset') or 'unknown'} reason={'MAIN_FALLBACK' if fallback else 'available'}")
            print('crew.py launch ' + shlex.quote(selected['agent']) + ' ' + shlex.quote(selected['model']) + ' --pane <pane>')
            for c in ranked: print(f"{c['key']}: {'selected' if c is selected else ','.join(c['reasons']) or 'lower priority'}")
        else: print('ALL_GATED')
        return 0 if selected else 4
    elif args.cmd == 'status':
        catalog = read_json(home() / 'catalog.json', {})
        updated = parse_time(catalog.get('updated_at'))
        summary = {'main': main, 'updated_at': catalog.get('updated_at'), 'catalog_age_seconds': max(0, (now() - updated).total_seconds()) if updated else None, 'usage': usages(tiers), 'panes': []}
        if os.environ.get('HERDR_WORKSPACE_ID'):
            try: summary['panes'] = subs_panes(herdr, workspace())[1]
            except RuntimeError as exc: summary['herdr_error'] = str(exc)
        if args.json: emit(summary, True)
        else:
            print('main:', main or 'unknown', 'catalog:', summary['updated_at'] or 'unknown', 'age_seconds:', summary['catalog_age_seconds'])
            for agent, u in summary['usage'].items(): print(f"{agent}: 5h={u.get('five', 'unknown')} week={u.get('week', 'unknown')} reset={u.get('five_reset', 'unknown')}/{u.get('week_reset', 'unknown')} source={u.get('source')} age={u.get('age_seconds', 'unknown')} stale_cache={u.get('stale_cache', False)}")
            names = {}
            if summary['panes']:
                try:
                    names = {pane_id(a): a.get('name') for a in items(herdr.run(['agent', 'list']), 'agents')}
                except RuntimeError:
                    pass
            for pane in summary['panes']:
                name = pane.get('name') or names.get(pane_id(pane)) or '-'
                agent = pane.get('agent') or 'shell'
                print(f"sub {pane_id(pane)} name={name} agent={agent} status={pane.get('agent_status') or '-'}")
    elif args.cmd == 'slot':
        wid = workspace(); tab, panes = subs_panes(herdr, wid)
        if tab is None:
            data = herdr.run(['tab', 'create', '--workspace', wid, '--cwd', args.cwd, '--label', 'subs', '--no-focus', '--env', 'HERDR_CREW_ROLE=sub'])
            result = data['result']['root_pane']['pane_id']
        else:
            result = None
            for pane in panes:
                if 'agent' in pane: continue
                info = herdr.run(['pane', 'process-info', '--pane', pane_id(pane)])
                info = info.get('result', info)
                info = info.get('process_info', info)
                processes = info.get('foreground_processes', [])
                if processes and all(process_name(p.get('name', '') if isinstance(p, dict) else p) in SHELLS for p in processes):
                    result = pane_id(pane); break
            if result is None and len(panes) < 4 and panes:
                layout = herdr.run(['pane', 'layout', '--pane', pane_id(panes[0])])
                layout = layout.get('result', layout)
                rectangles = items(layout.get('layout', layout), 'panes')
                candidates = [p for p in rectangles if pane_id(p) in {pane_id(x) for x in panes}]
                chosen = max(candidates, key=lambda p: p['rect']['width'] * p['rect']['height'])
                rect = chosen['rect']
                data = herdr.run(['pane', 'split', pane_id(chosen), '--direction', split_direction(rect['width'], rect['height']), '--cwd', args.cwd, '--no-focus', '--env', 'HERDR_CREW_ROLE=sub'])
                result = data['result']['pane']['pane_id']
            if result is None:
                emit({'error': 'NO_SLOT', 'panes': panes} if args.json else 'NO_SLOT ' + json.dumps(panes, ensure_ascii=False), args.json); return 4
        emit({'pane': result} if args.json else result, args.json)
    elif args.cmd == 'launch':
        agent = args.agent
        if agent not in tiers['agents']: raise ValueError('unknown agent')
        config = tiers['agents'][agent]
        if agent == 'opencode' and args.model not in config.get('interactive_models', []): raise ValueError('model is not interactive')
        name = args.name or generate_name(workspace(), args.pane, agent); validate_name(name)
        if args.timeout < 0: raise ValueError('invalid timeout')
        commands = []
        def execute(cmd):
            commands.append('herdr ' + shlex.join(cmd))
            if not args.json: print(commands[-1], flush=True)
            return herdr.run(cmd)
        if agent.startswith('claude-'):
            execute(['pane', 'run', args.pane, shell_command(pane_shell(herdr, args.pane), config, args.model)])
            deadline = time.monotonic() + args.timeout / 1000
            while True:
                try: execute(['agent', 'get', args.pane]); break
                except RuntimeError:
                    if time.monotonic() >= deadline: raise
                    time.sleep(min(1, max(0, deadline - time.monotonic())))
            execute(['agent', 'rename', args.pane, name])
            waited = execute(['agent', 'wait', name, '--until', 'idle', '--until', 'blocked', '--timeout', '60000'])
            if isinstance(waited, dict) and waited.get('result', {}).get('agent', {}).get('agent_status') == 'blocked':
                emit({'blocked': name, 'pane': args.pane} if args.json else f'BLOCKED {name} {args.pane}', args.json)
                return 4
        else:
            cmd = ['agent', 'start', name, '--kind', config['kind'], '--pane', args.pane]
            if agent == 'agy': cmd += ['--', '--model', args.model]
            if agent == 'codex': cmd += ['--', '-m', args.model, '-c', 'model_reasoning_effort=' + (args.effort or config.get('effort', 'high'))]
            try:
                execute(cmd)
            except HerdrError as exc:
                if exc.code != 'agent_not_ready':
                    raise
                emit({'blocked': name, 'pane': args.pane} if args.json else f'BLOCKED {name} {args.pane}', args.json)
                return 4
        emit({'ready': name, 'pane': args.pane, 'commands': commands} if args.json else f'READY {name} {args.pane}', args.json)
    elif args.cmd == 'release':
        _, panes = subs_panes(herdr, workspace())
        match = next((p for p in panes if pane_id(p) == args.target), None)
        if match is None:
            agents = items(herdr.run(['agent', 'list']), 'agents')
            named = next((a for a in agents if a.get('name') == args.target), None)
            match = next((p for p in panes if named and pane_id(p) == pane_id(named)), None)
        if match is None: raise ValueError('target is not in subs')
        herdr.run(['pane', 'close', pane_id(match)])
        emit({'closed': pane_id(match)} if args.json else 'CLOSED ' + pane_id(match), args.json)
    elif args.cmd == 'cooldown':
        agent = args.clear or args.agent
        if agent not in tiers['agents'] or (args.clear and (args.agent or args.minutes is not None)) or (not args.clear and (args.minutes is None or args.minutes <= 0)):
            raise ValueError('specify an agent and positive --minutes, or --clear agent')
        state = read_json(home() / 'state.json', {})
        if args.clear: state.pop(agent, None)
        else: state[agent] = {'until': (now() + dt.timedelta(minutes=args.minutes)).isoformat(), 'reason': args.reason}
        write_json(home() / 'state.json', state)
        emit(state if args.json else f'cooldown {agent}: ' + ('cleared' if args.clear else state[agent]['until']), args.json)
    elif args.cmd == 'rundir':
        wid = workspace()
        if wid in ('.', '..') or '/' in wid or '\\' in wid: raise ValueError('invalid workspace id')
        path = Path(os.environ.get('XDG_STATE_HOME', str(Path.home() / '.local/state'))).expanduser() / 'herdr-crew' / wid
        path.mkdir(parents=True, exist_ok=True)
        emit({'path': str(path)} if args.json else str(path), args.json)
    return 0


def main_cli(argv=None):
    args = parser_build().parse_args(argv)
    try:
        return run(args)
    except (ValueError, KeyError) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr); return 2
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr); return 5


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    sys.exit(main_cli())
