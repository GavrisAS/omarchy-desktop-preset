"""Exercise the native folder picker against a private D-Bus service."""
import importlib.util
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_v2 import v2


FOLDER = "/tmp/folder Ω # %"
URI = Path(FOLDER).as_uri()
PORTAL_XML = """
<node><interface name="org.freedesktop.portal.FileChooser">
  <property name="version" type="u" access="read"/>
  <method name="OpenFile">
    <arg type="s" direction="in"/>
    <arg type="s" direction="in"/>
    <arg type="a{sv}" direction="in"/>
    <arg type="o" direction="out"/>
  </method>
</interface></node>
"""
REQUEST_XML = """
<node><interface name="org.freedesktop.portal.Request">
  <method name="Close"/>
  <signal name="Response"><arg type="u"/><arg type="a{sv}"/></signal>
</interface></node>
"""


def serve(marker):
    from gi.repository import Gio, GLib

    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'RequestName',
                  GLib.Variant('(su)', (v2.PORTAL, 4)), None, Gio.DBusCallFlags.NONE, 1000, None)
    request = Gio.DBusNodeInfo.new_for_xml(REQUEST_XML).interfaces[0]
    chooser = Gio.DBusNodeInfo.new_for_xml(PORTAL_XML).interfaces[0]

    def close(_bus, _sender, _path, _interface, _method, _args, invocation):
        with marker.open('a') as log:
            log.write('closed\n')
        invocation.return_value(GLib.Variant('()', ()))

    def open_file(_bus, sender, _path, _interface, _method, params, invocation):
        parent, title, opts = params.unpack()
        valid = (parent == '' and opts.get('directory') is True and opts.get('multiple') is False
                 and opts.get('accept_label') == 'Select folder'
                 and bytes(opts.get('current_folder', [])) == os.fsencode(FOLDER) + b'\0'
                 and opts.get('handle_token', '').startswith('desktop_preset_'))
        if not valid:
            invocation.return_dbus_error('org.freedesktop.DBus.Error.InvalidArgs', 'invalid options')
            return
        if title == 'missing':
            invocation.return_dbus_error('org.freedesktop.portal.Error.NotAvailable', 'no backend')
            return
        token = 'alternate' if title == 'alternate' else opts['handle_token']
        handle = v2.PORTAL_PATH + '/request/' + sender[1:].replace('.', '_') + '/' + token
        bus.register_object(handle, request, close, None, None)
        if title in ('timeout', 'interrupt'):
            if title == 'interrupt':
                GLib.timeout_add(75, lambda: (os.kill(os.getppid(), signal.SIGINT), False)[1])
        else:
            status = {'cancel': 1, 'error': 2}.get(title, 0)
            results = {'uris': GLib.Variant('as', [] if title == 'bad-result' else [URI])}
            # A quick backend can emit the signal before replying to OpenFile.
            bus.emit_signal(sender, handle, v2.REQUEST, 'Response', GLib.Variant('(ua{sv})', (status, results)))
        invocation.return_value(GLib.Variant('(o)', (handle,)))

    bus.register_object(v2.PORTAL_PATH, chooser, open_file, lambda *args: GLib.Variant('u', 4), None)
    print('ready', flush=True)
    GLib.MainLoop().run()


def exchange():
    with tempfile.TemporaryDirectory() as tmp:
        marker = Path(tmp) / 'calls'
        with subprocess.Popen([sys.executable, __file__, 'serve', str(marker)], stdout=subprocess.PIPE,
                              text=True, stdin=subprocess.DEVNULL) as service:
            try:
                assert service.stdout.readline().strip() == 'ready'
                for title in ('success', 'alternate', 'cancel', 'error', 'bad-result', 'missing', 'timeout',
                              'interrupt', 'success again'):
                    try:
                        print(title, v2.portal_folder(title, FOLDER, timeout=.2), flush=True)
                    except v2.PortalError as exc:
                        print(title, str(exc), flush=True)
                    except KeyboardInterrupt:
                        print(title, 'interrupted', flush=True)
                print('close count', marker.read_text().count('closed'))
            finally:
                service.terminate()


class PortalTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('dbus-run-session') and importlib.util.find_spec('gi'),
                         'optional PyGObject and dbus-run-session required')
    def test_async_dbus_success_cancel_error_timeout_and_cleanup(self):
        result = subprocess.run(['dbus-run-session', '--', sys.executable, __file__, 'exchange'],
                                text=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=12)
        self.assertEqual(result.returncode, 0, result.stderr)
        for expected in [f'success {URI}', f'alternate {URI}', 'cancel None', 'error the folder portal ended',
                         'bad-result the folder portal returned no single folder URI',
                         'missing the system folder portal is unavailable',
                         'timeout the folder portal timed out', 'interrupt interrupted',
                         f'success again {URI}', 'close count 2']:
            self.assertIn(expected, result.stdout)

    def test_native_cancel_does_not_open_optional_fallback(self):
        c = dict(address='0x100', workspace={'id': 1}, **{'class': 'folio'})
        with patch.dict(os.environ, WAYLAND_DISPLAY='disposable'), \
                patch.object(v2, 'portal_folder', return_value=None) as portal, \
                patch.object(v2.shutil, 'which', side_effect=AssertionError('unexpected fallback')):
            self.assertIsNone(v2.LocationPicker(None, True).choose(c, 'w1', [], 'right'))
        self.assertIn('right pane', portal.call_args.args[0])


if __name__ == '__main__':
    if sys.argv[1:] == ['exchange']:
        exchange()
    else:
        serve(Path(sys.argv[2]))
