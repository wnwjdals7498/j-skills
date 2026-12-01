#!/usr/bin/env python3
"""Select and manage a small crew of herdr agents."""
import argparse
import datetime as dt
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
SHELLS = {'bash', 'zsh', 'sh', 'fish', 'dash'}
SEED = Path(__file__).resolve().parent.parent / 'seed-tiers.json'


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
        return json.load(stream)


def main_agent(value=None):
    value = value or os.environ.get('HERDR_CREW_MAIN')
    if value == 'claude':
        config = os.environ.get('CLAUDE_CONFIG_DIR', '')
        personal = Path.home() / '.claude-personal'
        return 'claude-per' if config and Path(config).expanduser().resolve() == personal.resolve() else 'claude-co'
    return value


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


def usages():
    result = {}
    for agent, dirname in [('claude-co', '.claude'), ('claude-per', '.claude-personal')]:
        path = Path.home() / dirname / 'plugins/oh-my-claudecode/.usage-cache-anthropic.json'
        result[agent] = claude_usage(read_json(path, {})) if path.exists() else {'source': 'unknown'}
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
        proc = subprocess.run(['handoff', 'status'], capture_output=True, text=True, timeout=10, check=False)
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
    with open(os.path.realpath(path), 'rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as mapped:
        return [name for name in ('haiku', 'sonnet', 'opus', 'fable')
                if mapped.find(('"' + name + '"').encode()) != -1]


def extract_models(tiers):
    models: dict[str, list[str]] = {}
    errors = {}
    for agent, config in tiers['agents'].items():
        command = 'claude' if agent == 'claude-co' else agent
        executable = shutil.which(command)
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
                result = subprocess.run(args, capture_output=True, text=True, timeout=90, check=True)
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
            result = subprocess.run(['herdr'] + args, capture_output=True, text=True, check=False)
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
        if name == 'slot': sub.add_argument('--cwd', default=os.environ.get('PWD', str(Path.cwd())))
        if name == 'launch':
            sub.add_argument('agent'); sub.add_argument('model'); sub.add_argument('--pane', required=True); sub.add_argument('--name'); sub.add_argument('--effort'); sub.add_argument('--timeout', type=int, default=60000)
        if name == 'release': sub.add_argument('target')
        if name == 'cooldown':
            sub.add_argument('agent', nargs='?'); sub.add_argument('--minutes', type=int); sub.add_argument('--reason', default=''); sub.add_argument('--clear', metavar='AGENT')
    return p


def run(args, herdr=None):
    herdr = herdr or Herdr()
    tiers = load_tiers(create=args.cmd == 'refresh' and not args.dry_run)
    main = main_agent(args.main)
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
        usage = usages()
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
        summary = {'main': main, 'updated_at': catalog.get('updated_at'), 'catalog_age_seconds': max(0, (now() - updated).total_seconds()) if updated else None, 'usage': usages(), 'panes': []}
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
                if processes and all(os.path.basename(p.get('name', '') if isinstance(p, dict) else p) in SHELLS for p in processes):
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
            execute(['pane', 'run', args.pane, 'HERDR_CREW_ROLE=sub ' + config['command'] + ' --model ' + shlex.quote(args.model)])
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
    sys.exit(main_cli())
