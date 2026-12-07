"""Conservative Folio capture, ordered pane data and partial restore."""
import copy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_v2 import FakeHypr, FakeNautilus, node, preset, rectangles, v2, window


class FolioTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / 'test.preset'
        self.left = self.root / 'first' / "-same Ω ' # %"
        self.right = self.root / 'second' / self.left.name
        self.left.mkdir(parents=True)
        self.right.mkdir(parents=True)
        self.nautilus = FakeNautilus()
        self.hypr = FakeHypr(self.nautilus)
        self.rt = v2.Runtime(self.root / 'runtime')

    def make_window(self, ws=1):
        self.hypr.active = ws
        self.hypr.popen(['folio'])
        self.hypr.clients()
        c = self.hypr.clients()[-1]
        tree = self.hypr.trees.get(ws)
        self.hypr.trees[ws] = self.hypr.insert(tree, next(iter(rectangles(tree)), None), c['address'])
        self.hypr.render(ws)
        return self.hypr.get(c['address'])

    def save(self, overrides=None, picker=None, modes=None):
        return v2.save(self.path, 1, True, overrides or {}, self.hypr, self.rt,
                       self.nautilus, picker=picker, modes=modes)

    def test_exact_detection_and_auxiliary_windows_excluded(self):
        with patch.object(self.nautilus, 'snapshot', side_effect=AssertionError('Nautilus API used for Folio')):
            normal = self.make_window()
            for cls in ('folio-chooser', 'folio-preview'):
                c = self.make_window()
                self.hypr.get(c['address'])['class'] = cls
                self.hypr.get(c['address'])['initialClass'] = cls
                self.hypr.get(c['address'])['floating'] = True
                self.hypr.trees[1] = self.hypr.remove(self.hypr.trees[1], c['address'])
            self.hypr.render(1)
            data = self.save()
        self.assertTrue(v2.Folio.ordinary(normal))
        self.assertFalse(v2.Folio.ordinary({'class': 'Folio'}))
        self.assertFalse(v2.Folio.ordinary({'class': 'folio', 'initialClass': 'folio-chooser'}))
        self.assertEqual(len(data['windows']), 1)
        self.assertEqual(data['windows'][0]['desktop_id'], 'folio.desktop')

    def test_same_pid_distinct_pid_and_virtual_titles_do_not_claim_locations(self):
        clients = [self.make_window() for _ in range(3)]
        self.hypr.get(clients[1]['address']).update(pid=clients[0]['pid'])
        self.hypr.get(clients[2]['address']).update(title='Recents')
        with patch.object(v2.os, 'readlink', side_effect=AssertionError('CWD used')):
            data = self.save()
        self.assertEqual(len(data['windows']), 3)
        for w in data['windows']:
            self.assertIsNone(w['uri'])
            self.assertEqual(w['folio']['mode'], 'unknown')
            self.assertEqual(w['location_confidence'], 'unknown')
        self.assertFalse(self.hypr.dispatches)

    def test_same_paths_in_distinct_ordered_panes(self):
        addr = self.make_window()['address']
        data = self.save({addr + ':left': str(self.left), addr + ':right': self.left.as_uri()},
                         modes={addr: 'dual'})
        w, = data['windows']
        self.assertEqual(data['tree'], {'id': w['id']})
        self.assertEqual([(p['side'], p['uri'], p['location_confidence']) for p in w['folio']['panes']],
                         [('left', self.left.as_uri(), 'user-confirmed'),
                          ('right', self.left.as_uri(), 'user-confirmed')])
        self.assertIsNone(w['uri'])

    def test_unresolved_pane_picked_and_cancel_keeps_other_pane(self):
        c = self.make_window()
        addr = c['address']
        picker = Mock()
        picker.choose.return_value = None
        w, = self.save({addr + ':right': self.right.as_uri()}, picker, {addr: 'dual'})['windows']
        left, right = w['folio']['panes']
        picker.choose.assert_called_once_with(c, 'w1', [], 'left')
        picker.choose_mode.assert_not_called()
        self.assertIsNone(left['uri'])
        self.assertEqual(right['uri'], self.right.as_uri())

    def test_distinct_modes_round_trip(self):
        one, two = self.make_window()['address'], self.make_window()['address']
        data = self.save({one: str(self.left), two + ':left': str(self.left), two + ':right': str(self.right)},
                         modes={one: 'single', two: 'dual'})
        actual = v2.validate(json.loads(self.path.read_text()))
        self.assertEqual(actual, data)
        by_mode = {w['folio']['mode']: w for w in actual['windows']}
        self.assertEqual(by_mode['single']['uri'], self.left.as_uri())
        self.assertEqual(by_mode['dual']['folio']['panes'][1]['uri'], self.right.as_uri())

    def test_invalid_folio_pane_shapes_and_selectors(self):
        addr = self.make_window()['address']
        with self.assertRaisesRegex(v2.PresetError, 'pane overrides require'):
            self.save({addr + ':right': self.right.as_uri()})
        with self.assertRaisesRegex(v2.PresetError, 'separate left/right'):
            self.save({addr: self.right.as_uri()}, modes={addr: 'dual'})
        data = self.save(modes={addr: 'dual'})
        data['windows'][0]['folio']['panes'].reverse()
        with self.assertRaisesRegex(v2.PresetError, 'ordered left/right'):
            v2.validate(data)

    def test_existing_bytes_survive_interrupt_and_identity_change(self):
        c = self.make_window()
        self.path.write_bytes(b'old preset')
        picker = Mock()
        picker.choose.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.save(picker=picker, modes={c['address']: 'single'})

        def replace_window(*args):
            self.hypr.get(c['address'])['stableId'] = 'replacement'
            return str(self.left)

        picker.choose.side_effect = replace_window
        with patch.object(v2.time, 'monotonic', side_effect=[0, 2]):
            with self.assertRaisesRegex(v2.PresetError, 'inventory changed'):
                self.save(picker=picker, modes={c['address']: 'single'})
        self.assertEqual(self.path.read_bytes(), b'old preset')
        self.assertEqual(list(self.root.glob('*.bak.*')), [])

    def test_v2_old_folio_and_local_target_validation(self):
        w = window('a', 'folio')
        old = preset([w], {'id': 'a'})
        self.assertEqual(v2.validate(old), old)
        symlink = self.root / 'symlink'
        symlink.symlink_to(self.left, target_is_directory=True)
        for uri in (symlink.as_uri(), self.left.as_uri().replace('file:///', 'file://localhost/')):
            self.assertIsNone(v2.Folio.target(uri)[1])
        for uri in (None, 'file:///bad%00path', 'sftp://example.invalid/same', str(self.root / 'missing')):
            target, reason = v2.Folio.target(uri)
            self.assertEqual(target, Path.home().as_uri())
            self.assertTrue(reason)
        with patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.root)):
            target, reason = v2.Folio.target((self.root / 'gvfs' / 'share').as_uri())
        self.assertEqual(target, Path.home().as_uri())
        self.assertIn('GVfs', reason)

    def test_legacy_and_dual_restore_preserve_geometry_and_foreign_address(self):
        foreign = self.make_window(9)['address']
        old = window('a', 'folio')
        dual = window('b', 'folio')
        dual['folio'] = {'mode': 'dual', 'panes': [
            {'side': 'left', **v2.Folio.location(self.left.as_uri())},
            {'side': 'right', **v2.Folio.location(self.right.as_uri())}]}
        data = preset([old, dual], node('x', .5, 'a', 'b'))
        v2.atomic_json(self.path, data)
        original = self.path.read_bytes()
        stderr = io.StringIO()
        with patch.object(v2.subprocess, 'Popen', side_effect=self.hypr.popen), \
                patch.object(v2.Loader, 'check_folio'), patch.object(v2, 'notify_fallback'), \
                patch.object(v2.Loader, 'restore_folio_panes') as restore, \
                patch.object(v2.sys, 'stderr', stderr), \
                patch.object(v2, 'portal_folder', side_effect=AssertionError('GUI on load')), \
                patch('builtins.input', side_effect=AssertionError('stdin on load')):
            for _ in range(2):
                v2.Loader(self.hypr, self.rt, self.nautilus).load(self.path, 1)
        self.assertEqual([argv for argv, _ in self.hypr.launches[1:]], [
            ['folio', Path.home().as_uri()], ['folio', self.left.as_uri()]])
        restore.assert_called_once()
        self.assertEqual(restore.call_args.args[0]['_folio_right_uri'], self.right.as_uri())
        self.assertIn('current folder and pane mode are unverified', stderr.getvalue())
        self.assertEqual(self.hypr.get(foreign)['workspace']['id'], 9)
        self.assertEqual(self.path.read_bytes(), original)

    def test_validate_reports_order_and_fallback_without_writing(self):
        addr = self.make_window()['address']
        data = self.save({addr + ':right': str(self.right)}, modes={addr: 'dual'})
        original = copy.deepcopy(data)
        out = io.StringIO()
        with patch.object(v2.sys, 'stdout', out):
            v2.location_report(data)
        left, right = [json.loads(line) for line in out.getvalue().splitlines() if line.startswith('{')]
        self.assertEqual((left['side'], left['target_uri']), ('left', Path.home().as_uri()))
        self.assertEqual((right['side'], right['target_uri'], right['restore']),
                         ('right', self.right.as_uri(), 'requires accessibility verification'))
        self.assertEqual(data, original)

    def test_missing_folio_is_an_application_error(self):
        v2.atomic_json(self.path, preset([window('a', 'folio')], {'id': 'a'}))
        with patch.object(v2.shutil, 'which', return_value=None):
            with self.assertRaisesRegex(v2.PresetError, 'executable is unavailable'):
                v2.Loader(self.hypr, self.rt, self.nautilus).load(self.path, 1)
        self.assertFalse(self.hypr.dispatches)

    def test_desktop_launch_with_uri_and_special_workspace_without_numeric_id(self):
        dual = window('a', 'folio')
        dual.update(desktop_id='folio.desktop', uri=None, folio={'mode': 'dual', 'panes': [
            {'side': 'left', 'uri': None}, {'side': 'right', 'uri': self.right.as_uri()}]})
        v2.atomic_json(self.path, preset([dual, window('b')], node('x', .5, 'a', 'b')))
        app = Mock()
        launcher = v2.Loader(self.hypr, self.rt, self.nautilus)
        launch = self.hypr.popen
        clients = self.hypr.clients

        def modern_clients():
            result = clients()
            for c in result:
                if c['workspace']['name'].startswith('special:'):
                    c['workspace'].pop('id')
            return result

        def launch_desktop(_app, _token, uris, accessibility):
            self.assertEqual(uris, [Path.home().as_uri()])
            self.assertTrue(accessibility)
            p = launch(['folio', *uris])
            return {(p.pid, 'started')}

        with patch.object(launcher.desktop, 'get', return_value=app), \
                patch.object(launcher.desktop, 'launch', side_effect=launch_desktop), \
                patch.object(launcher.desktop, 'owner_pid', return_value=None), \
                patch.object(v2, 'process_chain', side_effect=lambda pid, _: [((pid, 'started'), {})]), \
                patch.object(self.hypr, 'clients', side_effect=modern_clients), \
                patch.object(v2.subprocess, 'Popen', side_effect=launch), \
                patch.object(v2, 'notify_fallback'), patch.object(launcher, 'restore_folio_panes') as restore:
            launcher.load(self.path, 1)
        self.assertEqual(restore.call_args.args[0]['_folio_launch_uri'], Path.home().as_uri())
        self.assertEqual(restore.call_args.args[0]['_folio_right_uri'], self.right.as_uri())

    def test_helper_failure_reports_partial_and_keeps_launch(self):
        launcher = v2.Loader(self.hypr, self.rt, self.nautilus)
        launch = {'id': 'w1', '_folio_launch_uri': self.left.as_uri(), '_folio_right_uri': self.right.as_uri()}
        result = Mock(returncode=1, stderr='new Folio window lost focus or changed identity')
        with patch.object(v2.subprocess, 'run', return_value=result) as worker, patch.object(v2, 'warn') as warn:
            launcher.restore_folio_panes(launch, {'address': '0x100'}, [100, '123', 'folio'], 1)
        self.assertIn('partial Folio restore', warn.call_args.args[0])
        self.assertIn('lost focus', warn.call_args.args[0])
        self.assertEqual(worker.call_args.kwargs['stdin'], v2.subprocess.DEVNULL)
        self.assertLess(worker.call_args.kwargs['timeout'], 10)


class PaneGuardTests(unittest.TestCase):
    def test_ui_helper_accepts_only_local_file_uris(self):
        module = v2.module_at('foliopanes', Path(v2.__file__).with_name('desktop-preset-folio-panes'))
        self.assertEqual(module.local_folder('file:///tmp/%CE%A9%20%23'), Path('/tmp/Ω #'))
        for uri in ('sftp://example.invalid/path', 'file://example.invalid/path', 'file:///tmp/%00'):
            with self.assertRaises(module.PaneError):
                module.local_folder(uri)

    def test_focus_and_process_start_must_match_before_a_shortcut(self):
        module = v2.module_at('foliopanes', Path(v2.__file__).with_name('desktop-preset-folio-panes'))
        guard = object.__new__(module.Panes)
        guard.address, guard.pid, guard.start, guard.stable_id, guard.workspace = '0x100', 100, '1', 20, 1
        focus = {'address': '0x100', 'pid': 100, 'class': 'folio', 'initialClass': 'folio',
                 'stableId': 20, 'workspace': {'id': 1}}
        for snapshot, start in (({}, '1'), (dict(focus, stableId=21), '1'), (focus, '2')):
            with patch.object(module, 'query', return_value=snapshot), \
                    patch.object(module, 'start_time', return_value=start), \
                    patch.object(module.subprocess, 'check_output', side_effect=AssertionError('unexpected key')):
                with self.assertRaisesRegex(module.PaneError, 'lost focus or changed identity'):
                    guard.press('CTRL', 'L')
