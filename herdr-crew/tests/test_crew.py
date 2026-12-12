import datetime as dt
import importlib.util
import io
import json
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('crew', Path(__file__).resolve().parents[1] / 'scripts/crew.py')
crew = importlib.util.module_from_spec(spec)
spec.loader.exec_module(crew)


class CrewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # Windows의 Path.home()은 HOME이 아니라 USERPROFILE을 본다. SYSTEMROOT는 Windows 하위 프로세스에 필요하다.
        env = {'HOME': self.tmp.name, 'USERPROFILE': self.tmp.name, 'HERDR_CREW_HOME': self.tmp.name + '/config'}
        env.update({k: os.environ[k] for k in ('PATH', 'SYSTEMROOT') if k in os.environ})
        self.env = patch.dict(os.environ, env, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.now = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
        self.tiers = crew.load_tiers()

    def test_claude_usage(self):
        data = {'timestamp': (self.now.timestamp() - 25000) * 1000, 'data': {'fiveHourPercent': 99, 'fiveHourResetsAt': '2025-12-31T23:00:00Z', 'weeklyPercent': 70, 'weeklyResetsAt': '2026-01-02T00:00:00Z', 'scopedWeeklyBuckets': [{'id': 'fable', 'percent': 99, 'resetsAt': '2025-12-31T00:00:00Z'}]}}
        result = crew.claude_usage(data, self.now)
        self.assertEqual((result['five'], result['week'], result['scoped']['fable']), (0, 70, 0))
        self.assertTrue(result['stale_cache'])

    def test_codex_last_recursive(self):
        lines = [json.dumps({'rate_limits': {'primary': {'used_percent': 1, 'window_minutes': 300}}}), 'bad', json.dumps({'payload': {'rate_limits': {'primary': {'used_percent': 42, 'window_minutes': 10080, 'resets_at': self.now.timestamp() + 200}, 'secondary': {'used_percent': 90, 'window_minutes': 300, 'resets_at': self.now.timestamp() - 1}}}})]
        result = crew.codex_usage(lines, self.now)
        self.assertEqual((result['week'], result['five']), (42, 0))

    def test_rank_and_filters(self):
        models = {'agy': [], 'codex': [], 'claude-per': [], 'claude-co': [], 'opencode': []}
        result = crew.rank(self.tiers, models, 'lookup')
        self.assertEqual([c['agent'] for c in result], ['opencode', 'agy', 'codex', 'claude-per', 'claude-co'])
        filtered = crew.rank(self.tiers, models, 'hard', secret=True, avoid=['codex'])
        self.assertEqual([c['key'] for c in filtered], ['agy:gemini-4-argon-high'])
        self.tiers['tiers']['opencode:noninteractive'] = {'cost': 0, 'perf': 'L'}
        self.assertNotIn('opencode', [c['agent'] for c in crew.rank(self.tiers, models, 'hard')])
        self.assertIn('claude-per', [c['agent'] for c in crew.rank(self.tiers, models, 'hard', allow_user_only=True)])

    def test_perf_and_tie(self):
        tiers = {'agents': {a: {} for a in 'abc'}, 'tasks': {'x': {'min_perf': 'S'}}, 'tie_order': ['c', 'b', 'a'], 'tiers': {'a:one': {'cost': 1, 'perf': 'S'}, 'b:one': {'cost': 1, 'perf': 'M'}, 'c:one': {'cost': 1, 'perf': 'M'}}}
        self.assertEqual([x['agent'] for x in crew.rank(tiers, None, 'x')], ['c', 'b', 'a'])

    def test_selection_gating_fallback(self):
        ranked = crew.rank(self.tiers, {'agy': [], 'codex': []}, 'lookup')
        selected, fallback = crew.select_candidates(ranked, 'codex', {'agy': {'week': 95}}, {}, {}, self.now)
        self.assertEqual(selected['agent'], 'codex'); self.assertTrue(fallback)
        selected, _ = crew.select_candidates(ranked, 'codex', {'agy': {'week': 95}, 'codex': {'five': 95}}, {}, {}, self.now)
        self.assertIsNone(selected)
        ranked = crew.rank(self.tiers, {'agy': [], 'codex': []}, 'lookup')
        selected, _ = crew.select_candidates(ranked, 'agy', {}, {}, {}, self.now)
        self.assertEqual(selected['agent'], 'codex')

    def test_discount(self):
        ranked = crew.rank(self.tiers, {'agy': [], 'codex': []}, 'lookup')
        usage = {'codex': {'week': 50, 'week_reset': (self.now + dt.timedelta(hours=20)).isoformat()}}
        selected, _ = crew.select_candidates(ranked, 'claude-co', usage, {}, {}, self.now)
        self.assertEqual((selected['agent'], selected['effective_cost']), ('codex', 0.5))
        candidate = [{'agent': 'agy', 'model': 'x', 'cost': 3, 'perf': 'L'}]
        crew.select_candidates(candidate, 'codex', {'agy': usage['codex']}, {}, {}, self.now)
        self.assertEqual(candidate[0]['effective_cost'], 3)

    def test_stale(self):
        path = crew.home() / 'catalog.json'
        crew.write_json(path, {'updated_at': (crew.now() - dt.timedelta(hours=168, seconds=1)).isoformat(), 'models': {'agy': []}})
        with patch.object(crew, 'usages', return_value={}), patch.object(crew, 'handoff_status', return_value={}), patch.object(crew, 'extract_models', return_value=({'agy': ['gemini-4-hydrogen-high']}, {})):
            self.assertEqual(crew.main_cli(['pick', 'lookup', '--main', 'codex']), 3)
            self.assertEqual(crew.main_cli(['pick', 'lookup', '--main', 'codex', '--allow-stale']), 0)

    def test_binary_aliases(self):
        path = Path(self.tmp.name) / 'binary'
        path.write_bytes(b'prefix "sonnet" middle "opus" suffix')
        self.assertEqual(crew.binary_aliases(path), ['sonnet', 'opus'])

    def test_binary_aliases_from_model_list_text(self):
        # 최신 Claude Code는 JS 문자열을 따옴표 없이 묶어 두므로 따옴표 탐색이 통하지 않는다. 모델 별칭 안내문을 쓴다.
        path = Path(self.tmp.name) / 'binary'
        decoy = b'[{"name": "x", "anthropicFamilyTier": "opus"}]'
        path.write_bytes(decoy + b'Model override (`haiku`, `sonnet`, `opus`, `fable`, or a full ID). Use `inherit`')
        self.assertEqual(crew.binary_aliases(path), ['haiku', 'sonnet', 'opus', 'fable'])
        # 안내문에 없는 별칭은 내지 않는다. 문서 예시에 우연히 들어 있는 "opus"도 별칭 근거가 아니다.
        path.write_bytes(decoy + b'Model override (`haiku`, `sonnet`, or a full ID). Use `inherit`')
        self.assertEqual(crew.binary_aliases(path), ['haiku', 'sonnet'])

    def test_volatile_rank_live_cache_and_cooldown(self):
        ranked = crew.rank(self.tiers, {'agy': ['other'], 'codex': ['gpt-6.2-astra']}, 'hard')
        self.assertIn('agy:gemini-4-argon-high', [c['key'] for c in ranked])
        self.assertIn('agy:gemini-4-argon-high', [c['key'] for c in crew.rank(self.tiers, {}, 'hard')])
        state = {}
        with patch.object(crew, 'extract_models', return_value=({'agy': ['other']}, {})) as extract:
            live = crew.get_live_models(self.tiers, ranked, state, self.now)
            selected, _ = crew.select_candidates(ranked, 'claude-co', {}, state, {}, self.now, live)
            agy = next(c for c in ranked if c['agent'] == 'agy')
            self.assertIn('not-listed', agy['reasons'])
            self.assertEqual(selected['agent'], 'codex')
            self.assertEqual(crew.get_live_models(self.tiers, ranked, state, self.now + dt.timedelta(minutes=14)), live)
            self.assertEqual(extract.call_count, 1)
            crew.get_live_models(self.tiers, ranked, state, self.now + dt.timedelta(minutes=15))
            self.assertEqual(extract.call_count, 2)
        with patch.object(crew, 'extract_models', return_value=({'agy': []}, {'agy': 'failed'})):
            self.assertEqual(crew.get_live_models(self.tiers, ranked, {}, self.now), {})
        self.assertEqual(crew.main_cli(['cooldown', 'agy', '--minutes', '1']), 0)
        self.assertIn('_live_models', crew.read_json(crew.home() / 'state.json', {}))
        self.assertEqual(crew.main_cli(['cooldown', '--clear', 'agy']), 0)
        self.assertIn('_live_models', crew.read_json(crew.home() / 'state.json', {}))

    def test_pick_live_not_listed(self):
        crew.write_json(crew.home() / 'catalog.json', {'updated_at': crew.now().isoformat(), 'models': {'agy': ['other'], 'codex': ['gpt-6.2-astra']}})
        with patch.object(crew, 'usages', return_value={}), patch.object(crew, 'handoff_status', return_value={}), patch.object(crew, 'extract_models', return_value=({'agy': ['other']}, {})), patch.object(crew, 'emit') as emit:
            self.assertEqual(crew.main_cli(['pick', 'hard', '--main', 'claude-co', '--json']), 0)
            result = emit.call_args.args[0]
            self.assertEqual(result['selected']['agent'], 'codex')
            self.assertIn('not-listed', next(c for c in result['candidates'] if c['agent'] == 'agy')['reasons'])

    def test_sub_environment(self):
        class Fake:
            def __init__(self, existing): self.existing, self.calls = existing, []
            def run(self, args):
                self.calls.append(args)
                if args[:2] == ['tab', 'list']:
                    return {'result': {'tabs': [{'tab_id': 't', 'label': 'subs'}] if self.existing else []}}
                if args[:2] == ['tab', 'create']: return {'result': {'root_pane': {'pane_id': 'p1'}}}
                if args[:2] == ['pane', 'list']: return {'result': {'panes': [{'pane_id': 'p1', 'tab_id': 't', 'agent': 'codex'}]}}
                if args[:2] == ['pane', 'layout']: return {'result': {'layout': {'panes': [{'pane_id': 'p1', 'rect': {'width': 122, 'height': 34}}]}}}
                if args[:2] == ['pane', 'split']: return {'result': {'pane': {'pane_id': 'p2'}}}
                if args[:2] == ['pane', 'process-info']: return {'result': {'process_info': {'foreground_processes': [{'name': 'bash'}]}}}
                return {}
        os.environ['HERDR_WORKSPACE_ID'] = 'wy'
        for existing, operation in [(False, ['tab', 'create']), (True, ['pane', 'split'])]:
            fake = Fake(existing)
            self.assertEqual(crew.run(crew.parser_build().parse_args(['slot']), fake), 0)
            call = next(c for c in fake.calls if c[:2] == operation)
            self.assertEqual(call[call.index('--env') + 1], 'HERDR_CREW_ROLE=sub')
        fake = Fake(True)
        self.assertEqual(crew.run(crew.parser_build().parse_args(['launch', 'claude-co', 'sonnet', '--pane', 'p1']), fake), 0)
        call = next(c for c in fake.calls if c[:2] == ['pane', 'run'])
        self.assertTrue(call[-1].startswith('HERDR_CREW_ROLE=sub env -u CLAUDE_CONFIG_DIR claude '))

    def test_launch_blocked_start_and_wait(self):
        class Fake:
            def __init__(self, start_blocked): self.start_blocked, self.calls = start_blocked, []
            def run(self, args):
                self.calls.append(args)
                if args[:2] == ['agent', 'start'] and self.start_blocked:
                    raise crew.HerdrError('trust prompt', 'agent_not_ready')
                if args[:2] == ['agent', 'wait']:
                    return {'result': {'agent': {'agent_status': 'blocked', 'name': 'x', 'pane_id': 'wY:p4'}}}
                return {}
        os.environ['HERDR_WORKSPACE_ID'] = 'wy'
        for agent, model, start_blocked in [('codex', 'gpt-6.2-sol', True), ('claude-co', 'sonnet', False)]:
            for json_output in (False, True):
                fake, output = Fake(start_blocked), io.StringIO()
                argv = ['launch', agent, model, '--pane', 'wY:p4'] + (['--json'] if json_output else [])
                with redirect_stdout(output):
                    self.assertEqual(crew.run(crew.parser_build().parse_args(argv), fake), 4)
                expected = f'wy-p4-{agent}'
                if json_output:
                    self.assertEqual(json.loads(output.getvalue()), {'blocked': expected, 'pane': 'wY:p4'})
                else:
                    self.assertIn(f'BLOCKED {expected} wY:p4', output.getvalue())
                if not start_blocked:
                    self.assertIn(['agent', 'wait', expected, '--until', 'idle', '--until', 'blocked', '--timeout', '60000'], fake.calls)

    def test_herdr_error_code(self):
        for stderr, stdout in [('{"error":{"code":"agent_not_ready"}}', ''), ('failure', '{"error":{"code":"agent_not_ready"}}')]:
            process = subprocess.CompletedProcess([], 1, stdout=stdout, stderr=stderr)
            with patch.object(crew.subprocess, 'run', return_value=process):
                with self.assertRaises(crew.HerdrError) as error:
                    crew.Herdr().run(['agent', 'start'])
                self.assertEqual(error.exception.code, 'agent_not_ready')
        process = subprocess.CompletedProcess([], 1, stdout='', stderr='other failure')
        with patch.object(crew.subprocess, 'run', return_value=process):
            with self.assertRaises(crew.HerdrError) as error:
                crew.Herdr().run(['agent', 'start'])
            self.assertIsNone(error.exception.code)

    def test_status_sub_lines(self):
        class Fake:
            def run(self, args):
                if args[:2] == ['tab', 'list']: return {'result': {'tabs': [{'tab_id': 't', 'label': 'subs'}]}}
                if args[:2] == ['pane', 'list']:
                    return {'result': {'panes': [{'pane_id': 'p1', 'tab_id': 't', 'agent': 'codex', 'agent_status': 'working'}, {'pane_id': 'p2', 'tab_id': 't'}]}}
                if args[:2] == ['agent', 'list']: return {'result': {'agents': [{'pane_id': 'p1', 'name': 'worker'}]}}
                return {}
        os.environ['HERDR_WORKSPACE_ID'] = 'wy'
        fake, output = Fake(), io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(crew.run(crew.parser_build().parse_args(['status']), fake), 0)
        self.assertIn('sub p1 name=worker agent=codex status=working\n', output.getvalue())
        self.assertIn('sub p2 name=- agent=shell status=-\n', output.getvalue())
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(crew.run(crew.parser_build().parse_args(['status', '--json']), fake), 0)
        self.assertEqual(json.loads(output.getvalue())['panes'][0]['agent'], 'codex')

    def test_names_and_direction(self):
        self.assertEqual(crew.split_direction(122, 34), 'right')
        self.assertEqual(crew.split_direction(61, 34), 'down')
        self.assertEqual(crew.generate_name('WY', 'p3', 'codex'), 'wy-p3-codex')
        self.assertEqual(crew.generate_name('wY', 'wY:p3', 'codex'), 'wy-p3-codex')
        with self.assertRaises(ValueError): crew.validate_name('3wrong')
        self.assertEqual(len(crew.generate_name('w' * 30, 'p3', 'codex')), 32)

    def test_main_claude(self):
        self.assertEqual(crew.main_agent('claude'), 'claude-co')
        os.environ['CLAUDE_CONFIG_DIR'] = self.tmp.name + '/.claude-personal'
        self.assertEqual(crew.main_agent('claude'), 'claude-per')

    def test_slot_and_release(self):
        class Fake:
            def __init__(self): self.calls = []
            def run(self, args):
                self.calls.append(args)
                if args[:2] == ['tab', 'list']: return {'result': {'tabs': [{'tab_id': 't', 'label': 'subs'}]}}
                if args[:2] == ['pane', 'list']: return {'result': {'panes': [{'pane_id': 'p1', 'tab_id': 't'}]}}
                if args[:2] == ['pane', 'process-info']: return {'result': {'process_info': {'foreground_processes': [{'name': 'bash'}]}}}
                return {}
        os.environ['HERDR_WORKSPACE_ID'] = 'wy'
        fake = Fake()
        self.assertEqual(crew.run(crew.parser_build().parse_args(['slot']), fake), 0)
        self.assertEqual(crew.run(crew.parser_build().parse_args(['release', 'p1']), fake), 0)
        self.assertIn(['pane', 'close', 'p1'], fake.calls)
        with self.assertRaises(ValueError): crew.run(crew.parser_build().parse_args(['release', 'p2']), fake)

    def write_local(self):
        # Windows PC 예: 회사=~/.claude-company, 개인=~/.claude(기본 claude)
        crew.write_json(crew.home() / 'local.json', {'agents': {
            'claude-co': {'command': 'claude', 'config_dir': '~/.claude-company', 'env': {'CLAUDE_CONFIG_DIR': '~/.claude-company'}},
            'claude-per': {'command': 'claude', 'config_dir': '~/.claude', 'env': {'CLAUDE_CONFIG_DIR': None}}}})

    def test_local_override_and_main(self):
        self.write_local()
        tiers = crew.load_tiers()
        self.assertEqual(tiers['agents']['claude-co']['config_dir'], '~/.claude-company')
        self.assertEqual(tiers['agents']['claude-co']['kind'], 'claude')
        self.assertEqual(crew.main_agent('claude', tiers), 'claude-per')
        os.environ['CLAUDE_CONFIG_DIR'] = os.path.join(self.tmp.name, '.claude-company')
        self.assertEqual(crew.main_agent('claude', tiers), 'claude-co')
        self.assertEqual(crew.main_agent('codex', tiers), 'codex')

    def test_shell_command(self):
        seed = crew.load_tiers()['agents']
        self.assertEqual(crew.shell_command('posix', seed['claude-co'], 'sonnet'), 'HERDR_CREW_ROLE=sub env -u CLAUDE_CONFIG_DIR claude --model sonnet')
        self.assertEqual(crew.shell_command('posix', seed['claude-per'], 'haiku'), 'HERDR_CREW_ROLE=sub claude-per --model haiku')
        self.assertEqual(crew.shell_command('powershell', seed['claude-co'], 'sonnet'),
                         "$env:HERDR_CREW_ROLE='sub'; Remove-Item Env:CLAUDE_CONFIG_DIR -ErrorAction SilentlyContinue; & 'claude' '--model' 'sonnet'")
        self.write_local()
        local = crew.load_tiers()['agents']
        company = str(Path(self.tmp.name) / '.claude-company')
        self.assertEqual(crew.shell_command('powershell', local['claude-co'], "it's"),
                         f"$env:HERDR_CREW_ROLE='sub'; $env:CLAUDE_CONFIG_DIR='{company}'; & 'claude' '--model' 'it''s'")
        self.assertEqual(crew.shell_command('cmd', local['claude-per'], 'sonnet'), 'set "HERDR_CREW_ROLE=sub" && set "CLAUDE_CONFIG_DIR=" && claude --model sonnet')
        import shlex
        self.assertEqual(shlex.split(crew.shell_command('posix', local['claude-co'], 'sonnet')),
                         ['HERDR_CREW_ROLE=sub', 'env', 'CLAUDE_CONFIG_DIR=' + company, 'claude', '--model', 'sonnet'])

    def test_pane_shell_and_launch_powershell(self):
        class Fake:
            def __init__(self, name): self.name, self.calls = name, []
            def run(self, args):
                self.calls.append(args)
                if args[:2] == ['pane', 'process-info']:
                    return {'result': {'process_info': {'foreground_processes': [{'name': self.name}]}}} if self.name else {}
                return {}
        for name, expected in [('powershell.exe', 'powershell'), ('C:\\Windows\\pwsh.exe', 'powershell'), ('cmd.exe', 'cmd'), ('zsh', 'posix')]:
            self.assertEqual(crew.pane_shell(Fake(name), 'p1'), expected)
        self.assertEqual(crew.pane_shell(Fake(None), 'p1'), 'powershell' if os.name == 'nt' else 'posix')
        self.assertIn(crew.process_name('C:\\x\\PowerShell.EXE'), crew.SHELLS)
        os.environ['HERDR_WORKSPACE_ID'] = 'wy'
        fake = Fake('powershell.exe')
        self.assertEqual(crew.run(crew.parser_build().parse_args(['launch', 'claude-per', 'sonnet', '--pane', 'p1']), fake), 0)
        call = next(c for c in fake.calls if c[:2] == ['pane', 'run'])
        self.assertEqual(call[-1], "$env:HERDR_CREW_ROLE='sub'; & 'claude-per' '--model' 'sonnet'")

    def test_hud_usage(self):
        current = self.now
        ms = lambda t: t.timestamp() * 1000
        cache = {'ok': True, 'fetchedAt': ms(current - dt.timedelta(minutes=5)), 'data': {
            'five_hour': {'utilization': 96, 'resets_at': '2026-01-01T03:00:00+00:00'},
            'seven_day': {'utilization': 28, 'resets_at': '2026-01-05T00:00:00+00:00'},
            'seven_day_opus': {'utilization': 97, 'resets_at': '2026-01-05T00:00:00+00:00'}, 'seven_day_sonnet': None,
            'limits': [{'group': 'weekly', 'percent': 99, 'resets_at': '2026-01-05T00:00:00+00:00', 'scope': {'model': {'display_name': 'Fable 5'}}},
                       {'group': 'session', 'percent': 50, 'scope': None}]}}
        usage = crew.hud_usage(cache, current)
        self.assertEqual((usage['five'], usage['week'], usage['source']), (96, 28, 'hud cache'))
        self.assertEqual(usage['scoped'], {'opus': 97, 'fable': 99})
        self.assertFalse(usage['stale_cache'])
        config_dir = Path(self.tmp.name) / '.claude-company'
        hud = crew.hud_cache_path(config_dir)
        self.assertEqual(hud.parent, Path(self.tmp.name) / '.hud' / 'cache')
        crew.write_json(hud, dict(cache, fetchedAt=crew.now().timestamp() * 1000))
        omc = config_dir / 'plugins/oh-my-claudecode/.usage-cache-anthropic.json'
        crew.write_json(omc, {'timestamp': (crew.now().timestamp() - 3600) * 1000, 'data': {'fiveHourPercent': 1, 'weeklyPercent': 1}})
        self.assertEqual(crew.claude_dir_usage(config_dir)['source'], 'hud cache')
        crew.write_json(omc, {'timestamp': crew.now().timestamp() * 1000 + 1000, 'data': {'fiveHourPercent': 1, 'weeklyPercent': 1}})
        self.assertEqual(crew.claude_dir_usage(config_dir)['source'], 'claude cache')
        self.write_local()
        self.assertEqual(set(crew.usages(crew.load_tiers())) >= {'claude-co', 'claude-per', 'codex', 'agy'}, True)


class HookTest(unittest.TestCase):
    HOOKS = Path(__file__).resolve().parents[1] / 'hooks'

    def run_hook(self, args, env):
        base = {k: os.environ[k] for k in ('PATH', 'SYSTEMROOT') if k in os.environ}
        return subprocess.run(args, capture_output=True, env=dict(base, **env), check=True).stdout.decode('utf-8')

    def test_session_start(self):
        import sys
        script = str(self.HOOKS / 'session-start.py')
        main = self.run_hook([sys.executable, script, 'claude'], {'HERDR_ENV': '1'})
        self.assertTrue(main.startswith('[herdr-crew] 이 세션은 herdr 안의 메인 세션이다(HERDR_ENV=1).'))
        self.assertIn('호스트: claude', main)
        self.assertIn('herdr-crew 스킬을 읽고 따른다', main)
        codex = self.run_hook([sys.executable, script, 'codex'], {'HERDR_ENV': '1'})
        self.assertIn('호스트: codex', codex)
        sub = self.run_hook([sys.executable, script, 'codex'], {'HERDR_ENV': '1', 'HERDR_CREW_ROLE': 'sub'})
        self.assertIn('서브 세션', sub)
        self.assertEqual(self.run_hook([sys.executable, script, 'claude'], {}), '')
        self.assertEqual(self.run_hook([sys.executable, script, 'nope'], {'HERDR_ENV': '1'}), '')
        agy = json.loads(self.run_hook([sys.executable, script, 'agy'], {'HERDR_ENV': '1'}))
        agy_msg = agy['injectSteps'][0]['systemMessage']['systemMessage']
        self.assertTrue(agy_msg.startswith('[herdr-crew] 이 세션은 herdr 안의 메인 세션이다(HERDR_ENV=1).'))
        self.assertIn('호스트: agy', agy_msg)
        self.assertIn('herdr-crew 스킬을 읽고 따른다', agy_msg)
        self.assertEqual(json.loads(self.run_hook([sys.executable, script, 'agy'], {})), {})


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = {'HOME': self.tmp.name, 'USERPROFILE': self.tmp.name, 'HERDR_CREW_HOME': self.tmp.name + '/config'}
        env.update({k: os.environ[k] for k in ('PATH', 'SYSTEMROOT', 'COMSPEC') if k in os.environ})
        patcher = patch.dict(os.environ, env, clear=True); patcher.start(); self.addCleanup(patcher.stop)
        spec = importlib.util.spec_from_file_location('install', Path(__file__).resolve().parents[1] / 'scripts/install.py')
        self.install = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.install)

    def make_home_dirs(self, home):
        for d in ('.claude', '.claude-personal', '.codex', '.gemini/config'):
            (home / d).mkdir(parents=True, exist_ok=True)

    def make_link(self, dst, src):
        dst.parent.mkdir(parents=True, exist_ok=True)
        self.install.Installer(False).make_dir_link(dst, src)

    def test_register_idempotent(self):
        home = Path(self.tmp.name)
        self.make_home_dirs(home)
        (home / '.claude' / 'settings.json').write_text('{"model": "sonnet"}', encoding='utf-8')
        fake_which = lambda name: '/bin/' + name if name in ('claude', 'claude-per', 'codex', 'agy') else None
        with patch.object(self.install.shutil, 'which', fake_which), patch.object(self.install.Installer, 'cleanup_git_exclude', lambda self: None), redirect_stdout(io.StringIO()) as out:
            self.install.Installer(True).run()
            self.assertFalse((home / '.claude' / 'skills').exists())
            self.install.Installer(False).run()
            self.install.Installer(False).run()
        text = '\n'.join(line for line in out.getvalue().splitlines() if not line.startswith('[dry-run]'))
        self.assertEqual(text.count('hook added'), 4, text)
        self.assertEqual(text.count('hook ok'), 4, text)
        settings = json.loads((home / '.claude' / 'settings.json').read_text(encoding='utf-8'))
        self.assertEqual(settings['model'], 'sonnet')
        self.assertEqual(len(settings['hooks']['SessionStart']), 1)
        command = settings['hooks']['SessionStart'][0]['hooks'][0]['command']
        self.assertTrue(command.endswith(' claude'))
        self.assertIn('session-start.py' if os.name == 'nt' else 'session-start.sh', command)
        self.assertEqual(len(list((home / '.claude').glob('settings.json.bak-*-herdr-env'))), 1)
        for link in ('.claude/skills/herdr-crew', '.claude-personal/skills/herdr-crew',
                     '.codex/skills/herdr-crew', '.gemini/config/skills/herdr-crew'):
            self.assertTrue(self.install.Installer.same(home / link, self.install.SKILL_DIR), link)
        self.assertIn('herdr-crew', json.loads((home / '.gemini/config/hooks.json').read_text(encoding='utf-8')))

    def test_migrate_old_links_and_broken_links(self):
        home = Path(self.tmp.name)
        self.make_home_dirs(home)
        old_repo = home / 'old-repo'
        for name in ('herdr-crew-claude', 'herdr-crew-codex', 'herdr-crew-agy'):
            d = old_repo / name
            d.mkdir(parents=True)
            (d / 'keep.txt').write_text('keep', encoding='utf-8')
        # 살아 있는 옛 링크(claude, agy)와 대상이 사라진 끊긴 옛 링크(codex)
        self.make_link(home / '.claude' / 'skills' / 'herdr-crew-claude', old_repo / 'herdr-crew-claude')
        self.make_link(home / '.codex' / 'skills' / 'herdr-crew-codex', old_repo / 'herdr-crew-codex')
        self.make_link(home / '.gemini' / 'config' / 'skills' / 'herdr-crew-agy', old_repo / 'herdr-crew-agy')
        (old_repo / 'herdr-crew-codex' / 'keep.txt').unlink()
        (old_repo / 'herdr-crew-codex').rmdir()
        self.assertTrue(os.path.lexists(home / '.codex' / 'skills' / 'herdr-crew-codex'))
        self.assertFalse((home / '.codex' / 'skills' / 'herdr-crew-codex').exists())
        fake_which = lambda name: '/bin/' + name if name in ('claude', 'codex', 'agy') else None
        with patch.object(self.install.shutil, 'which', fake_which), patch.object(self.install.Installer, 'cleanup_git_exclude', lambda self: None), redirect_stdout(io.StringIO()) as out:
            # dry-run은 아무것도 바꾸지 않는다
            self.install.Installer(True).run()
            self.assertTrue(os.path.lexists(home / '.claude' / 'skills' / 'herdr-crew-claude'))
            self.assertTrue(os.path.lexists(home / '.codex' / 'skills' / 'herdr-crew-codex'))
            self.assertFalse(os.path.lexists(home / '.claude' / 'skills' / 'herdr-crew'))
            # 실제 실행
            self.install.Installer(False).run()
            # 두 번째 실행은 변화 없음
            self.install.Installer(False).run()
        for old in ('.claude/skills/herdr-crew-claude', '.codex/skills/herdr-crew-codex', '.gemini/config/skills/herdr-crew-agy'):
            self.assertFalse(os.path.lexists(home / old), old)
        for new in ('.claude/skills/herdr-crew', '.codex/skills/herdr-crew', '.gemini/config/skills/herdr-crew'):
            self.assertTrue(self.install.Installer.same(home / new, self.install.SKILL_DIR), new)
        # 링크 대상 폴더의 내용은 그대로 남아 있어야 한다
        self.assertEqual((old_repo / 'herdr-crew-claude' / 'keep.txt').read_text(encoding='utf-8'), 'keep')
        self.assertEqual((old_repo / 'herdr-crew-agy' / 'keep.txt').read_text(encoding='utf-8'), 'keep')
        text = '\n'.join(line for line in out.getvalue().splitlines() if not line.startswith('[dry-run]'))
        self.assertEqual(text.count('old link removed'), 3, text)
        self.assertEqual(text.count('link created'), 3, text)
        self.assertEqual(text.count('link ok'), 3, text)

    def test_migrate_old_hooks_preserves_other_hooks_and_idempotent(self):
        home = Path(self.tmp.name)
        self.make_home_dirs(home)
        claude_cfg = {
            'model': 'sonnet',
            'hooks': {
                'SessionStart': [
                    {'matcher': '.*', 'hooks': [{'type': 'command', 'command': 'echo before', 'timeout': 3}]},
                    {'matcher': '^(startup|resume|clear|compact)$', 'hooks': [{'type': 'command', 'command': 'sh /old/herdr-crew-claude/core/hooks/session-start.sh claude', 'timeout': 5}]},
                    {'matcher': '.*', 'hooks': [{'type': 'command', 'command': 'echo after', 'timeout': 4}]},
                ],
                'Stop': [{'hooks': [{'type': 'command', 'command': 'echo stop'}]}],
            },
        }
        codex_cfg = {
            'hooks': {
                'SessionStart': [
                    {'hooks': [{'command': 'echo codex-first', 'timeout': 2, 'type': 'command'}]},
                    {'hooks': [{'command': 'python3 /old/herdr-crew-core/hooks/session-start.py codex', 'timeout': 5, 'type': 'command'}]},
                    {'hooks': [{'command': 'echo codex-last', 'timeout': 2, 'type': 'command'}]},
                ],
            },
        }
        agy_cfg = {
            'other-hook': {'SessionStart': [{'type': 'command', 'command': 'echo other'}]},
            'herdr-crew': {
                'SessionStart': [
                    {'type': 'command', 'command': 'echo agy-before', 'timeout': 2},
                    {'type': 'command', 'command': 'python3 /old/herdr-crew-core/hooks/session-start.py agy', 'timeout': 5},
                    {'type': 'command', 'command': 'echo agy-after', 'timeout': 2},
                ],
            },
        }
        claude_p = home / '.claude' / 'settings.json'
        codex_p = home / '.codex' / 'hooks.json'
        agy_p = home / '.gemini' / 'config' / 'hooks.json'
        claude_p.write_text(json.dumps(claude_cfg), encoding='utf-8')
        codex_p.write_text(json.dumps(codex_cfg), encoding='utf-8')
        agy_p.write_text(json.dumps(agy_cfg), encoding='utf-8')
        orig_texts = {p: p.read_text(encoding='utf-8') for p in (claude_p, codex_p, agy_p)}
        fake_which = lambda name: '/bin/' + name if name in ('claude', 'codex', 'agy') else None
        with patch.object(self.install.shutil, 'which', fake_which), patch.object(self.install.Installer, 'cleanup_git_exclude', lambda self: None), redirect_stdout(io.StringIO()) as out:
            # dry-run은 파일을 바꾸지 않고 백업도 만들지 않는다
            self.install.Installer(True).run()
            for p, orig in orig_texts.items():
                self.assertEqual(p.read_text(encoding='utf-8'), orig)
                self.assertEqual(list(p.parent.glob(p.name + '.bak-*-herdr-env')), [])
            # 1차 실행: 옛 훅을 제자리 교체
            self.install.Installer(False).run()
            after_first = {p: p.read_text(encoding='utf-8') for p in (claude_p, codex_p, agy_p)}
            # 2차 실행: 변화 없음, 추가 백업 없음
            self.install.Installer(False).run()
        for p, first in after_first.items():
            self.assertEqual(p.read_text(encoding='utf-8'), first)
            self.assertEqual(len(list(p.parent.glob(p.name + '.bak-*-herdr-env'))), 1, p)
        text = '\n'.join(line for line in out.getvalue().splitlines() if not line.startswith('[dry-run]'))
        self.assertEqual(text.count('hook updated'), 3, text)
        self.assertEqual(text.count('hook ok'), 3, text)
        self.assertEqual(text.count('hook added'), 0, text)
        # 순서와 다른 훅 보존 확인
        c_data = json.loads(claude_p.read_text(encoding='utf-8'))
        c_starts = c_data['hooks']['SessionStart']
        self.assertEqual(len(c_starts), 3)
        self.assertEqual(c_starts[0]['hooks'][0]['command'], 'echo before')
        self.assertIn('herdr-crew/hooks/session-start.', c_starts[1]['hooks'][0]['command'].replace('\\', '/'))
        self.assertNotIn('herdr-crew-claude', c_starts[1]['hooks'][0]['command'])
        self.assertEqual(c_starts[2]['hooks'][0]['command'], 'echo after')
        self.assertEqual(c_data['hooks']['Stop'], claude_cfg['hooks']['Stop'])

        x_data = json.loads(codex_p.read_text(encoding='utf-8'))
        x_starts = x_data['hooks']['SessionStart']
        self.assertEqual(len(x_starts), 3)
        self.assertEqual(x_starts[0]['hooks'][0]['command'], 'echo codex-first')
        self.assertIn('herdr-crew/hooks/session-start.', x_starts[1]['hooks'][0]['command'].replace('\\', '/'))
        self.assertNotIn('herdr-crew-core', x_starts[1]['hooks'][0]['command'])
        self.assertEqual(x_starts[2]['hooks'][0]['command'], 'echo codex-last')

        a_data = json.loads(agy_p.read_text(encoding='utf-8'))
        self.assertEqual(list(a_data.keys()), ['other-hook', 'herdr-crew'])
        self.assertEqual(a_data['other-hook'], agy_cfg['other-hook'])
        a_starts = a_data['herdr-crew']['SessionStart']
        self.assertEqual(len(a_starts), 3)
        self.assertEqual(a_starts[0]['command'], 'echo agy-before')
        self.assertIn('herdr-crew/hooks/session-start.', a_starts[1]['command'].replace('\\', '/'))
        self.assertNotIn('herdr-crew-core', a_starts[1]['command'])
        self.assertEqual(a_starts[2]['command'], 'echo agy-after')

    def test_old_name_real_dir_or_wrong_target_stops(self):
        home = Path(self.tmp.name)
        real_dir = home / '.codex' / 'skills' / 'herdr-crew-codex'
        real_dir.mkdir(parents=True)
        (real_dir / 'data.txt').write_text('important', encoding='utf-8')
        fake_which = lambda name: '/bin/codex' if name == 'codex' else None
        with patch.object(self.install.shutil, 'which', fake_which), patch.object(self.install.Installer, 'cleanup_git_exclude', lambda self: None), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.install.main([]), 2)
        self.assertIn('STOP:', out.getvalue())
        self.assertEqual((real_dir / 'data.txt').read_text(encoding='utf-8'), 'important')
        # 링크라도 대상 마지막 이름이 다르면 STOP
        other = home / 'other-skill'
        other.mkdir()
        (real_dir / 'data.txt').unlink()
        real_dir.rmdir()
        self.make_link(real_dir, other)
        with patch.object(self.install.shutil, 'which', fake_which), patch.object(self.install.Installer, 'cleanup_git_exclude', lambda self: None), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.install.main([]), 2)
        self.assertIn('STOP:', out.getvalue())
        self.assertTrue(os.path.lexists(real_dir))

    def test_conflicting_new_link_stops(self):
        home = Path(self.tmp.name)
        (home / '.codex' / 'skills' / 'herdr-crew').mkdir(parents=True)
        fake_which = lambda name: '/bin/codex' if name == 'codex' else None
        with patch.object(self.install.shutil, 'which', fake_which), patch.object(self.install.Installer, 'cleanup_git_exclude', lambda self: None), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.install.main([]), 2)
        self.assertIn('STOP:', out.getvalue())

    def test_cleanup_git_exclude(self):
        fake_repo = Path(self.tmp.name) / 'repo'
        exclude = fake_repo / '.git' / 'info' / 'exclude'
        exclude.parent.mkdir(parents=True)
        exclude.write_text('# comment\n/herdr-crew-*/core/\nkeep-me/\n', encoding='utf-8')
        with patch.object(self.install, 'REPO', fake_repo), redirect_stdout(io.StringIO()):
            self.install.Installer(True).cleanup_git_exclude()
            self.assertIn('/herdr-crew-*/core/', exclude.read_text(encoding='utf-8'))
            self.install.Installer(False).cleanup_git_exclude()
            self.assertEqual(exclude.read_text(encoding='utf-8'), '# comment\nkeep-me/\n')

    def test_is_crew_hook_cmd_and_user_hook_preserved(self):
        match = self.install.Installer.is_crew_hook_cmd
        for cmd in (
            'python3 /repo/herdr-crew/hooks/session-start.py claude',
            'python3 "/path with space/herdr-crew/hooks/session-start.py" claude',
            r'python3 C:\repo\herdr-crew-core\hooks\session-start.py codex',
            r'python3 "C:\path with space\herdr-crew-core\hooks\session-start.py" agy',
            'sh /home/u/.claude/skills/herdr-crew-claude/core/hooks/session-start.sh claude',
            "sh '/home/u/dir space/herdr-crew-codex/core/hooks/session-start.sh' codex",
            'sh ~/.gemini/config/skills/herdr-crew-agy/core/hooks/session-start.sh agy',
            'sh herdr-crew/hooks/session-start.sh claude',
            r'python3 herdr-crew-claude\core\hooks\session-start.py claude',
        ):
            self.assertTrue(match(cmd), cmd)
        for cmd in (
            'sh ~/my-herdr-crew-tools/session-start.sh --notify',
            'sh ~/my-herdr-crew/hooks/session-start.sh claude',
            'sh ~/herdr-crew-custom/hooks/session-start.sh claude',
            'sh ~/herdr-crew-claude/hooks/session-start.sh claude',
            'sh ~/herdr-crew-other/core/hooks/session-start.sh other',
            'sh ~/herdr-crew/hooks/session-start.sh.bak claude',
            'sh ~/herdr-crew/session-start.sh claude',
        ):
            self.assertFalse(match(cmd), cmd)
        # 사용자 훅은 덮어쓰지 않고 유지하며 crew 훅을 별도로 추가한다
        home = Path(self.tmp.name)
        (home / '.claude').mkdir(parents=True)
        user_cmd = 'sh ~/my-herdr-crew-tools/session-start.sh --notify'
        settings_p = home / '.claude' / 'settings.json'
        settings_p.write_text(json.dumps({'hooks': {'SessionStart': [{'matcher': '.*', 'hooks': [{'type': 'command', 'command': user_cmd}]}]}}), encoding='utf-8')
        fake_which = lambda name: '/bin/claude' if name == 'claude' else None
        with patch.object(self.install.shutil, 'which', fake_which), patch.object(self.install.Installer, 'cleanup_git_exclude', lambda self: None), redirect_stdout(io.StringIO()):
            self.assertEqual(self.install.main([]), 0)
        starts = json.loads(settings_p.read_text(encoding='utf-8'))['hooks']['SessionStart']
        self.assertEqual(len(starts), 2)
        self.assertEqual(starts[0]['hooks'][0]['command'], user_cmd)
        self.assertIn('herdr-crew/hooks/session-start.', starts[1]['hooks'][0]['command'].replace('\\', '/'))

    def test_preflight_prevents_partial_apply_on_bad_json_bom_and_readonly(self):
        import stat
        home = Path(self.tmp.name)
        self.make_home_dirs(home)
        old_repo = home / 'old-repo'
        for name in ('herdr-crew-claude', 'herdr-crew-codex', 'herdr-crew-agy'):
            (old_repo / name).mkdir(parents=True)
        self.make_link(home / '.claude' / 'skills' / 'herdr-crew-claude', old_repo / 'herdr-crew-claude')
        self.make_link(home / '.codex' / 'skills' / 'herdr-crew-codex', old_repo / 'herdr-crew-codex')
        self.make_link(home / '.gemini' / 'config' / 'skills' / 'herdr-crew-agy', old_repo / 'herdr-crew-agy')
        claude_p = home / '.claude' / 'settings.json'
        codex_p = home / '.codex' / 'hooks.json'
        agy_p = home / '.gemini' / 'config' / 'hooks.json'
        claude_orig = json.dumps({'hooks': {'SessionStart': [{'hooks': [{'type': 'command', 'command': 'sh /old/herdr-crew-core/hooks/session-start.sh claude'}]}]}})
        agy_orig = json.dumps({'herdr-crew': {'SessionStart': [{'type': 'command', 'command': 'python3 /old/herdr-crew-core/hooks/session-start.py agy'}]}})
        claude_p.write_text(claude_orig, encoding='utf-8')
        agy_p.write_text(agy_orig, encoding='utf-8')
        fake_which = lambda name: '/bin/' + name if name in ('claude', 'codex', 'agy') else None

        def assert_untouched():
            self.assertTrue(os.path.lexists(home / '.claude' / 'skills' / 'herdr-crew-claude'))
            self.assertFalse(os.path.lexists(home / '.claude' / 'skills' / 'herdr-crew'))
            self.assertTrue(os.path.lexists(home / '.codex' / 'skills' / 'herdr-crew-codex'))
            self.assertFalse(os.path.lexists(home / '.codex' / 'skills' / 'herdr-crew'))
            self.assertTrue(os.path.lexists(home / '.gemini' / 'config' / 'skills' / 'herdr-crew-agy'))
            self.assertFalse(os.path.lexists(home / '.gemini' / 'config' / 'skills' / 'herdr-crew'))
            self.assertEqual(claude_p.read_text(encoding='utf-8'), claude_orig)
            self.assertEqual(agy_p.read_text(encoding='utf-8'), agy_orig)

        # 1) codex JSON 후행 쉼표 오류 -> claude·codex·agy 모두 무변경 STOP
        codex_p.write_text('{"hooks": {},}', encoding='utf-8')
        with patch.object(self.install.shutil, 'which', fake_which), patch.object(self.install.Installer, 'cleanup_git_exclude', lambda self: None), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.install.main([]), 2)
        self.assertIn('STOP:', out.getvalue())
        assert_untouched()

        # 2) codex UTF-8 BOM -> 모두 무변경 STOP
        codex_p.write_bytes(b'\xef\xbb\xbf{"hooks": {}}')
        with patch.object(self.install.shutil, 'which', fake_which), patch.object(self.install.Installer, 'cleanup_git_exclude', lambda self: None), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.install.main([]), 2)
        self.assertIn('STOP:', out.getvalue())
        assert_untouched()

        # 3) 읽기 전용 codex hooks.json -> traceback 없이 STOP(rc=2), 모두 무변경
        codex_p.write_text('{"hooks": {}}', encoding='utf-8')
        os.chmod(codex_p, stat.S_IREAD)
        self.addCleanup(lambda: os.chmod(codex_p, stat.S_IREAD | stat.S_IWRITE) if codex_p.exists() else None)
        with patch.object(self.install.shutil, 'which', fake_which), patch.object(self.install.Installer, 'cleanup_git_exclude', lambda self: None), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.install.main([]), 2)
        self.assertIn('STOP:', out.getvalue())
        assert_untouched()

    def test_new_link_created_before_old_link_removed_and_oserror_stops(self):
        home = Path(self.tmp.name)
        (home / '.codex').mkdir(parents=True)
        old_target = home / 'old-repo' / 'herdr-crew-codex'
        old_target.mkdir(parents=True)
        old_link = home / '.codex' / 'skills' / 'herdr-crew-codex'
        self.make_link(old_link, old_target)
        fake_which = lambda name: '/bin/codex' if name == 'codex' else None

        # 새 링크 생성에서 OSError가 나면 STOP(rc=2)이고 옛 링크가 살아 있어야 한다
        def fail_link(inst, dst, src):
            raise OSError('simulated link failure')

        with patch.object(self.install.shutil, 'which', fake_which), patch.object(self.install.Installer, 'cleanup_git_exclude', lambda self: None), patch.object(self.install.Installer, 'make_dir_link', fail_link), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.install.main([]), 2)
        self.assertIn('STOP:', out.getvalue())
        self.assertTrue(os.path.lexists(old_link))
        self.assertFalse(os.path.lexists(home / '.codex' / 'skills' / 'herdr-crew'))

        # 정상 실행 시 새 링크 생성이 옛 링크 제거보다 먼저 호출된다
        order = []
        orig_make = self.install.Installer.make_dir_link
        orig_remove = self.install.Installer.remove_link

        def trace_make(inst, dst, src):
            order.append('make_new')
            return orig_make(inst, dst, src)

        def trace_remove(p):
            order.append('remove_old')
            return orig_remove(p)

        with patch.object(self.install.shutil, 'which', fake_which), patch.object(self.install.Installer, 'cleanup_git_exclude', lambda self: None), patch.object(self.install.Installer, 'make_dir_link', trace_make), patch.object(self.install.Installer, 'remove_link', staticmethod(trace_remove)), redirect_stdout(io.StringIO()):
            self.assertEqual(self.install.main([]), 0)
        self.assertEqual(order, ['make_new', 'remove_old'])

    def test_agy_preserves_other_keys_and_rejects_non_dict(self):
        home = Path(self.tmp.name)
        self.make_home_dirs(home)
        agy_p = home / '.gemini' / 'config' / 'hooks.json'
        # 1) herdr-crew 항목에 SessionStart가 없으면 다른 키를 보존하고 SessionStart만 추가
        agy_p.write_text(json.dumps({
            'other': {'SessionStart': [{'type': 'command', 'command': 'echo other'}]},
            'herdr-crew': {'enabled': False, 'PreInvocation': [{'type': 'command', 'command': 'echo pre'}]},
        }), encoding='utf-8')
        fake_which = lambda name: '/bin/agy' if name == 'agy' else None
        with patch.object(self.install.shutil, 'which', fake_which), patch.object(self.install.Installer, 'cleanup_git_exclude', lambda self: None), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.install.main([]), 0)
            self.assertEqual(self.install.main([]), 0)
        data = json.loads(agy_p.read_text(encoding='utf-8'))
        self.assertEqual(data['other'], {'SessionStart': [{'type': 'command', 'command': 'echo other'}]})
        self.assertIs(data['herdr-crew']['enabled'], False)
        self.assertEqual(data['herdr-crew']['PreInvocation'], [{'type': 'command', 'command': 'echo pre'}])
        self.assertEqual(len(data['herdr-crew']['SessionStart']), 1)
        self.assertIn('herdr-crew/hooks/session-start.', data['herdr-crew']['SessionStart'][0]['command'].replace('\\', '/'))
        self.assertEqual(out.getvalue().count('hook added'), 1, out.getvalue())
        self.assertEqual(out.getvalue().count('hook ok'), 1, out.getvalue())

        # 2) herdr-crew 항목 자체가 객체가 아니면 아무것도 바꾸지 않고 STOP
        agy_p.write_text(json.dumps({'herdr-crew': 'invalid'}), encoding='utf-8')
        claude_p = home / '.claude' / 'settings.json'
        claude_p.write_text('{"model": "sonnet"}', encoding='utf-8')
        fake_both = lambda name: '/bin/' + name if name in ('claude', 'agy') else None
        with patch.object(self.install.shutil, 'which', fake_both), patch.object(self.install.Installer, 'cleanup_git_exclude', lambda self: None), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.install.main([]), 2)
        self.assertIn('STOP:', out.getvalue())
        self.assertFalse(os.path.lexists(home / '.claude' / 'skills' / 'herdr-crew'))
        self.assertEqual(claude_p.read_text(encoding='utf-8'), '{"model": "sonnet"}')

    def test_shared_skills_folder_migration(self):
        home = Path(self.tmp.name)
        for d in ('.claude/skills', '.claude-company', '.codex', '.gemini/config'):
            (home / d).mkdir(parents=True, exist_ok=True)
        # .claude-company/skills 와 .codex/skills 모두 .claude/skills 를 공유한다
        shared = home / '.claude' / 'skills'
        self.make_link(home / '.claude-company' / 'skills', shared)
        self.make_link(home / '.codex' / 'skills', shared)
        crew.write_json(crew.home() / 'local.json', {'agents': {
            'claude-co': {'command': 'claude', 'config_dir': '~/.claude-company', 'env': {'CLAUDE_CONFIG_DIR': '~/.claude-company'}},
            'claude-per': {'command': 'claude', 'config_dir': '~/.claude', 'env': {'CLAUDE_CONFIG_DIR': None}},
        }})
        old_repo = home / 'old-repo'
        for name in ('herdr-crew-claude', 'herdr-crew-codex', 'herdr-crew-agy'):
            d = old_repo / name
            d.mkdir(parents=True)
            (d / 'keep.txt').write_text('keep', encoding='utf-8')
        # .claude 와 .claude-company 가 같은 herdr-crew-claude 링크를 공유
        self.make_link(shared / 'herdr-crew-claude', old_repo / 'herdr-crew-claude')
        self.make_link(shared / 'herdr-crew-codex', old_repo / 'herdr-crew-codex')
        self.make_link(home / '.gemini' / 'config' / 'skills' / 'herdr-crew-agy', old_repo / 'herdr-crew-agy')
        hook_files = {
            home / '.claude' / 'settings.json': {'hooks': {'SessionStart': [{'matcher': '.*', 'hooks': [{'type': 'command', 'command': 'python3 /old/herdr-crew-core/hooks/session-start.py claude', 'timeout': 5}]}]}},
            home / '.claude-company' / 'settings.json': {'hooks': {'SessionStart': [{'matcher': '.*', 'hooks': [{'type': 'command', 'command': 'python3 /old/herdr-crew-core/hooks/session-start.py claude', 'timeout': 5}]}]}},
            home / '.codex' / 'hooks.json': {'hooks': {'SessionStart': [{'hooks': [{'type': 'command', 'command': 'python3 /old/herdr-crew-core/hooks/session-start.py codex', 'timeout': 5}]}]}},
            home / '.gemini' / 'config' / 'hooks.json': {'herdr-crew': {'SessionStart': [{'type': 'command', 'command': 'python3 /old/herdr-crew-core/hooks/session-start.py agy', 'timeout': 5}]}},
        }
        for p, data in hook_files.items():
            p.write_text(json.dumps(data), encoding='utf-8')
        fake_which = lambda name: '/bin/' + name if name in ('claude', 'codex', 'agy') else None
        with patch.object(self.install.shutil, 'which', fake_which), patch.object(self.install.Installer, 'cleanup_git_exclude', lambda self: None), redirect_stdout(io.StringIO()) as out1:
            self.assertEqual(self.install.main([]), 0)
        self.assertEqual(out1.getvalue().count('hook updated'), 4, out1.getvalue())
        after_first = {p: p.read_text(encoding='utf-8') for p in hook_files}
        for p, text in after_first.items():
            self.assertIn('herdr-crew/hooks/session-start.', text.replace('\\', '/'), p)
            self.assertNotIn('herdr-crew-core', text, p)
        for link in ('.claude/skills/herdr-crew', '.claude-company/skills/herdr-crew',
                     '.codex/skills/herdr-crew', '.gemini/config/skills/herdr-crew'):
            self.assertTrue(self.install.Installer.same(home / link, self.install.SKILL_DIR), link)
        for old in ('.claude/skills/herdr-crew-claude', '.claude-company/skills/herdr-crew-claude',
                    '.codex/skills/herdr-crew-codex', '.gemini/config/skills/herdr-crew-agy'):
            self.assertFalse(os.path.lexists(home / old), old)
        for name in ('herdr-crew-claude', 'herdr-crew-codex', 'herdr-crew-agy'):
            self.assertEqual((old_repo / name / 'keep.txt').read_text(encoding='utf-8'), 'keep')
        # 두 번째 실행: 종료 코드 0, 모든 파일·백업 무변경
        with patch.object(self.install.shutil, 'which', fake_which), patch.object(self.install.Installer, 'cleanup_git_exclude', lambda self: None), redirect_stdout(io.StringIO()) as out2:
            self.assertEqual(self.install.main([]), 0)
        self.assertEqual(out2.getvalue().count('link ok'), 4, out2.getvalue())
        self.assertEqual(out2.getvalue().count('hook ok'), 4, out2.getvalue())
        for p, first in after_first.items():
            self.assertEqual(p.read_text(encoding='utf-8'), first, p)
            self.assertEqual(len(list(p.parent.glob(p.name + '.bak-*-herdr-env'))), 1, p)
        # 적용 시점에 다른 대상이 생겼으면 STOP
        conflict = home / 'other-dir'
        conflict.mkdir()
        inst = self.install.Installer(False)
        plan = {'new': conflict, 'new_action': 'create', 'old_action': None}
        with self.assertRaises(self.install.Stop):
            inst.apply_links(plan)


class WatchSubTest(unittest.TestCase):
    SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/watch_sub.sh'

    @staticmethod
    def find_sh():
        sh = shutil.which('sh')
        extra = []
        if not sh:
            git = shutil.which('git')
            if git:
                root = Path(git).resolve().parents[1]
                cand = root / 'bin' / 'sh.exe'
                if cand.exists():
                    sh = str(cand)
                    extra = [str(root / 'bin'), str(root / 'usr' / 'bin')]
        return sh, extra

    def run_watch(self, screen_text, task='t', count_on_second_gone=False, extra_env=None):
        sh, extra_path = self.find_sh()
        if not sh:
            self.skipTest('sh not available')
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            stub_dir = tmp_p / 'bin'
            stub_dir.mkdir()
            herdr_stub = stub_dir / 'herdr'
            herdr_stub.write_text(
                '#!/bin/sh\n'
                'if [ "$1" = "pane" ] && [ "$2" = "read" ]; then\n'
                '  if [ -n "${FAKE_READ_COUNT_FILE:-}" ]; then\n'
                '    c=0; [ -f "$FAKE_READ_COUNT_FILE" ] && c=$(cat "$FAKE_READ_COUNT_FILE")\n'
                '    c=$((c + 1)); printf "%s" "$c" > "$FAKE_READ_COUNT_FILE"\n'
                '    if [ "$c" -ge 2 ]; then echo "not found" >&2; exit 1; fi\n'
                '  fi\n'
                '  cat "$FAKE_SCREEN_FILE"; exit 0\n'
                'fi\n'
                'if [ "$1" = "pane" ] && [ "$2" = "list" ]; then\n'
                '  if [ -n "${FAKE_READ_COUNT_FILE:-}" ] && [ -f "$FAKE_READ_COUNT_FILE" ] && [ "$(cat "$FAKE_READ_COUNT_FILE")" -ge 2 ]; then exit 0; fi\n'
                '  echo \'{"result":{"panes":[{"pane_id":"p1"}]}}\'; exit 0\n'
                'fi\n'
                'exit 0\n',
                encoding='utf-8', newline='\n',
            )
            os.chmod(herdr_stub, 0o755)
            screen_file = tmp_p / 'screen.txt'
            screen_file.write_text(screen_text, encoding='utf-8', newline='\n')
            run_dir = tmp_p / 'run'
            run_dir.mkdir()
            path_parts = [str(stub_dir)] + extra_path + ([os.environ['PATH']] if 'PATH' in os.environ else [])
            env = {
                'PATH': os.pathsep.join(path_parts),
                'RUN': str(run_dir),
                'WATCH_INTERVAL': '1',
                'FAKE_SCREEN_FILE': str(screen_file),
            }
            for k in ('SYSTEMROOT', 'TMP', 'TEMP'):
                if k in os.environ:
                    env[k] = os.environ[k]
            if count_on_second_gone:
                env['FAKE_READ_COUNT_FILE'] = str(tmp_p / 'count.txt')
            if extra_env:
                env.update(extra_env)
            proc = subprocess.run([sh, str(self.SCRIPT), task, 'p1', 'agent1'], env=env, capture_output=True, timeout=10)
            return proc.returncode, proc.stdout.decode('utf-8', 'replace').strip()

    def test_marker_requires_standalone_line(self):
        # (a) 지시문 줄/접두 텍스트/접미 텍스트/유사 task-id만 있는 화면은 DONE·QUESTION이 아니다
        prompt_only = (
            '> ...brief.md 파일을 읽고 그대로 수행해. 끝나면 보고서를 쓰고 CREW-DONE t 를 출력해.\n'
            '지시문 CREW-DONE t\n'
            'CREW-DONE t extra\n'
            'CREW-DONE t2\n'
            '> 끝나면 CREW-QUESTION t 를 출력해.\n'
            '지시문 CREW-QUESTION t\n'
        )
        rc, out = self.run_watch(prompt_only, count_on_second_gone=True, extra_env={'LC_ALL': 'C'})
        self.assertEqual((rc, out), (0, 'GONE'))

        # (b) TUI 글머리(●, ⏺, •) 뒤 단독 마커 -> DONE
        for bullet in ('●', '⏺', '•'):
            rc, out = self.run_watch(f'{prompt_only}{bullet} CREW-DONE t\n')
            self.assertEqual((rc, out), (0, 'DONE'), bullet)

        # (c) 단독 줄 마커 -> DONE / QUESTION
        rc, out = self.run_watch(f'{prompt_only}CREW-DONE t  \n')
        self.assertEqual((rc, out), (0, 'DONE'))
        rc, out = self.run_watch(f'{prompt_only}● CREW-QUESTION t\n')
        self.assertEqual((rc, out), (0, 'QUESTION'))


if __name__ == '__main__': unittest.main()
