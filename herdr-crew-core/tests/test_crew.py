import datetime as dt
import importlib.util
import io
import json
import os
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
        self.env = patch.dict(os.environ, {'HOME': self.tmp.name, 'HERDR_CREW_HOME': self.tmp.name + '/config'}, clear=True)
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


if __name__ == '__main__': unittest.main()
