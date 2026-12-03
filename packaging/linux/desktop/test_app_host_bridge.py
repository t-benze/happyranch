"""Main Connection admission through the actual native dispatch boundary."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from gi.repository import GLib
import app_scheme_webkit as native
import test_app_events as events
import test_client_model as clients


class MainHostTests(unittest.TestCase):
    def test_enable_consumes_production_trace(self):
        import host_bridge
        from test_connection_cli import Bus, terminal_frame
        target = os.environ.get("ENABLE_PREPARATION_TRACE")
        trace = json.loads(Path(target).read_text()) if target else None
        with tempfile.TemporaryDirectory() as directory:
            prefix = Path(directory)
            desktop = prefix / 'share/happyranch/desktop'
            desktop.mkdir(parents=True)
            (desktop / 'native-connection-bridge.v1.json').write_bytes(
                (Path(__file__).parents[3] / 'protocol/native-connection-bridge.v1.json').read_bytes())
            (desktop / 'native-connection-bridge.v2.json').write_bytes(
                (Path(__file__).parents[3] / 'protocol/native-connection-bridge.v2.json').read_bytes())
            client = SimpleNamespace(prompt=None, model=SimpleNamespace(confirming_target=False, host_prompt_document=None))
            bridge = self.app.host_adapter = host_bridge.HostBridge(client, prefix, lambda en, zh: en)
            bus = bridge.connection = Bus()
            bus.terminal_frames = [trace["signal"]["raw"] if trace else terminal_frame()]
            bus.early = True
            parent = SimpleNamespace(get_display=lambda: SimpleNamespace(is_closed=lambda: False), get_visible=lambda: True)
            self.app.view.get_toplevel = lambda: parent
            self.subscribe("host.enableFinished")
            outcomes = self.call("host.enable")
            context = GLib.MainContext.default()
            while context.pending():
                context.iteration(False)
            self.assertEqual(len(outcomes), 1)
            self.assertTrue(outcomes[0][0])
            deliveries = [entry for entry in self.delivered if entry.get("event") == "host.enableFinished"]
            self.assertEqual(len(deliveries), 1)
            event = json.loads(deliveries[0]["raw"])
            self.assertEqual(event["operationId"], outcomes[0][1]["operationId"])
            self.assertEqual(event["error"], dict(code="enablePreparationFailed", category="inventory",
                                                 effect="unknown", recovery="nativeRecovery"))
            self.assertEqual([call[3] for call in bus.calls], ["Enable"])
            self.subscribe("host.enableFinished", False)
            if trace:
                trace["nativeAdmission"] = outcomes[0][1]
                trace["nativeEvent"] = deliveries[0]["raw"]
                Path(target).write_text(json.dumps(trace, sort_keys=True) + "\n")

    def test_enable_main_terminal_projection(self):
        from test_connection_cli import PREPARATION_TOKENS
        for category in PREPARATION_TOKENS:
            with self.subTest(category=category):
                self.app.host_adapter = SimpleNamespace(host_request=lambda method, finish, **kw: finish(
                    None, dict(code="enablePreparationFailed", category=category), "unknown", "nativeRecovery"))
                self.assertEqual(self.call("host.enable"), [(False, dict(code="enablePreparationFailed",
                    category=category, effect="unknown", recovery="nativeRecovery"))])

    def main_bridge(self):
        import host_bridge
        from test_connection_cli import Bus
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        desktop = Path(scratch.name) / 'share/happyranch/desktop'
        desktop.mkdir(parents=True)
        for version in ('v1', 'v2'):
            (desktop / f'native-connection-bridge.{version}.json').write_bytes(
                (Path(__file__).parents[3] / f'protocol/native-connection-bridge.{version}.json').read_bytes())
        client = SimpleNamespace(prompt=None, dialog=lambda *args: args[-1](True),
                                 model=SimpleNamespace(confirming_target=False, host_prompt_document=None))
        bridge = self.app.host_adapter = host_bridge.HostBridge(client, Path(scratch.name), lambda en, zh: en)
        bus = bridge.connection = Bus()
        parent = SimpleNamespace(get_display=lambda: SimpleNamespace(is_closed=lambda: False))
        self.app.view.get_toplevel = lambda: parent
        def javascript(*args):
            self.delivered.append(args[2].unpack())
            if args[6] is not None:
                args[6](self.app.view, object(), None)
        self.app.view.call_async_javascript_function = javascript
        self.app.view.call_async_javascript_function_finish = lambda _result: SimpleNamespace(
            is_boolean=lambda: True, to_boolean=lambda: True)
        self.addCleanup(bridge.detach, self.app)
        return bridge, bus, desktop

    @staticmethod
    def drain():
        context = GLib.MainContext.default()
        while context.pending():
            context.iteration(False)

    def test_main_actions_terminal_and_new_attempt(self):
        from test_connection_cli import terminal_frame
        pairs = [('host.cancelInvite', 'CancelInvite', 'cancelInviteCompleted'),
                 ('host.retryPolicyRenewal', 'RetryPolicyRenewal', 'policyRenewalCompleted'),
                 ('host.recoverInvite', 'RecoverInvite', 'recoverInviteCompleted'),
                 ('host.replaceFailed', 'ReplaceFailed', 'replaceFailedCompleted'),
                 ('host.refreshHomeAddress', 'RefreshHomeAddress', 'refreshHomeAddressCompleted')]
        for command, method, code in pairs:
            for category in ((None, 'refused', 'rolled_back', 'uncertain') if method == 'RefreshHomeAddress'
                             else (None, 'failed', 'refused', 'partial_cleanup', 'uncertain')):
                with self.subTest(command=command, category=category):
                    bridge, bus, _ = self.main_bridge()
                    replies = self.call(command)
                    self.drain()
                    self.assertEqual(replies, [], 'accepted is not terminal')
                    self.assertTrue(bridge.busy)
                    self.assertIs(bridge.client.model.host_prompt_document, self.app)
                    observer = bridge.enable_observer
                    self.assertEqual(observer.deadline - observer.started, 482 if method in ('ReplaceFailed', 'RefreshHomeAddress') else 122)
                    self.assertEqual(observer.cutoff - observer.started, 480 if method in ('ReplaceFailed', 'RefreshHomeAddress') else 120)
                    data = dict(method=method, correlation=dict(serial=17, owner=':1.100'),
                                outcome='completed' if category is None else 'failed')
                    if category is not None:
                        data['category'] = category
                    bus.signal(json.dumps(data))
                    self.drain()
                    expected = (True, dict(schema=2, command=command, code=code, effect='unknown', recovery='refresh'))
                    if category:
                        expected = (False, dict(code='outcomeUnknown', effect='unknown', recovery='nativeRecovery')
                            if category == 'uncertain' else dict(code='lifecycleFailed', category=category,
                                effect='unknown', recovery='nativeRecovery'))
                    self.assertEqual(replies, [expected])
                    self.assertFalse(bridge.busy)
                    self.assertIsNone(bridge.client.model.host_prompt_document)
                    self.assertEqual(bridge.host_epoch, 2)
                    self.assertEqual([entry[3] for entry in bus.calls], [method])
                    self.assertEqual(bus.calls[0][4:6], (None, '(s)'))
                    self.assertEqual(bus.calls[0][7], 122000)
                    self.assertFalse(bus.filters or bus.subscriptions or bus.handlers)
                    # A separate user intent gets a new serial. The old signal
                    # cannot settle it or change its original cutoff.
                    next_reply = self.call('host.recoverInvite')
                    self.drain()
                    next_observer = bridge.enable_observer
                    self.assertEqual(next_observer.message.get_serial(), 18)
                    original_deadline = next_observer.deadline
                    bus.signal(json.dumps(data))
                    self.drain()
                    self.assertEqual(next_reply, [])
                    self.assertEqual(next_observer.deadline, original_deadline)
                    bus.signal(json.dumps(dict(method='RecoverInvite', correlation=dict(serial=18, owner=':1.100'), outcome='completed')))
                    self.drain()
                    self.assertEqual(next_reply, [(True, dict(schema=2, command='host.recoverInvite',
                        code='recoverInviteCompleted', effect='unknown', recovery='refresh'))])
                    self.assertEqual([entry[3] for entry in bus.calls], [method, 'RecoverInvite'])

    def test_replace_failed_native_confirmation(self):
        from client_ui import ClientUI
        class Widget:
            def __init__(self, **values):
                self.values, self.buttons, self.handlers = values, [], {}
            def __getattr__(self, name):
                return lambda *args: None
            def add_button(self, label, response):
                self.buttons.append((label, response))
            def set_default_response(self, response):
                self.default = response
            def get_content_area(self):
                return self
            def add(self, label):
                self.text = label.values['label']
            def connect(self, event, callback):
                self.handlers[event] = callback
            def response(self, value):
                self.handlers['response'](self, value)
        for method in ('ReplaceFailed', 'RefreshHomeAddress'):
            for locale in ('en', 'zh-CN'):
                for answer in (False, True, 'retired'):
                    with self.subTest(locale=locale, answer=answer):
                        bridge, bus, _ = self.main_bridge()
                        bridge.tr = bridge.client.tr = lambda en, zh: zh if locale == 'zh-CN' else en
                        bridge.client.Gtk = SimpleNamespace(Dialog=Widget, Label=Widget,
                            ResponseType=SimpleNamespace(CANCEL=0, OK=1))
                        bridge.client.parent = self.app.view.get_toplevel()
                        bridge.client.dialog = lambda *args: ClientUI.dialog(bridge.client, *args)
                        replies = self.call('host.refreshHomeAddress' if method == 'RefreshHomeAddress' else 'host.replaceFailed')
                        dialog = bridge.client.prompt
                        self.assertEqual(bus.calls, [])
                        self.assertTrue(bridge.busy)
                        self.assertEqual(dialog.default, 0)
                        self.assertEqual(dialog.buttons[0], ('取消' if locale == 'zh-CN' else 'Cancel', 0))
                        self.assertEqual(dialog.text,
                            ('远程设备会短暂断开。尚未使用的邀请将失效。已批准的设备仍会保持批准状态。' if locale == 'zh-CN' else
                             'Remote devices will disconnect briefly. Unused invites will stop working. Approved devices will stay approved.') if method == 'RefreshHomeAddress' else
                            '替换失败的远程访问设置；现有配对将丢失' if locale == 'zh-CN' else
                            'Replace failed remote access; existing pairings will be lost')
                        if answer == 'retired':
                            bridge.detach(self.app)
                        dialog.response(1 if answer is True else 0)
                        self.drain()
                        self.assertEqual([call[3] for call in bus.calls], [method] if answer is True else [])
                        if answer is False:
                            self.assertEqual(replies, [(False, dict(code='permissionDenied', effect='none', recovery='nativePermission'))])
                        if answer is True:
                            self.assertEqual(bus.calls[0][7], 122000)

    def test_main_actions_admission(self):
        bridge, bus, desktop = self.main_bridge()
        for command in ('host.cancelInvite', 'host.retryPolicyRenewal', 'host.recoverInvite', 'host.replaceFailed', 'host.refreshHomeAddress'):
            for data in (' { }', '{"schema":2}', 'null', '[]', '{"x":1,"x":2}', '{', '"{}"', ' ' * 1025):
                with self.subTest(command=command, data=data[:24]):
                    self.assertEqual(self.call(command, data), [(False, dict(code='invalidRequest', effect='none', recovery='refresh'))])
            self.assertEqual(self.call(command, token='stale')[0][1]['code'], 'invalidRequest')
        self.assertEqual(bus.calls, [])
        for prompt in ('prompt', 'confirming_target', 'host_prompt_document', 'display'):
            if prompt == 'prompt':
                bridge.client.prompt = object()
            elif prompt == 'display':
                self.app.view.get_toplevel = lambda: SimpleNamespace(get_display=lambda: None)
            else:
                setattr(bridge.client.model, prompt, True)
            result = self.call('host.cancelInvite')
            self.assertEqual(result[0][1]['code'], 'unavailable' if prompt == 'display' else 'busy')
            bridge.client.prompt = None
            bridge.client.model.confirming_target = False
            bridge.client.model.host_prompt_document = None
        self.assertEqual(bus.calls, [])
        bridge.main_protocol = None
        self.assertEqual(self.call('host.recoverInvite'), [(False, dict(code='unavailable', effect='none', recovery='refresh'))])
        self.assertEqual(bus.calls, [])

    def test_main_actions_installed_resource_admission(self):
        import host_bridge
        from test_connection_cli import Bus
        bridge, _, desktop = self.main_bridge()
        resource = desktop / "native-connection-bridge.v2.json"
        original = resource.read_bytes()
        for mode in ("missing", "corrupt", "aliased"):
            with self.subTest(mode=mode):
                resource.unlink()
                if mode == "corrupt":
                    resource.write_text("{")
                elif mode == "aliased":
                    resource.symlink_to(Path(__file__).resolve().parents[3] / "protocol/native-connection-bridge.v2.json")
                try:
                    actual = self.app.host_adapter = host_bridge.HostBridge(bridge.client, desktop.parents[2], lambda en, zh: en)
                    actual.connection = Bus()
                    self.assertIsNone(actual.main_protocol)
                    self.assertEqual(self.call("host.recoverInvite"), [(False, dict(code="unavailable", effect="none", recovery="refresh"))])
                    self.assertEqual(actual.connection.calls, [])
                finally:
                    if resource.exists() or resource.is_symlink():
                        resource.unlink()
                    resource.write_bytes(original)

    def test_main_status_projection_reaches_wire(self):
        from datetime import datetime, timezone
        import time
        from unittest.mock import patch
        import host_bridge
        bridge, bus, _ = self.main_bridge()
        traces = []
        now = int(time.time())
        for setup in ("ready", "renewal_failed"):
            legacy = "ready" if setup == "ready" else "paused"
            bus.snapshot = dict(phase=legacy, ready=legacy == "ready", devices=[], pending=None, selected=None)
            fallback = dict(setup=legacy, runtime="available" if legacy == "ready" else "offline",
                observation="known", devices=[], pending=None, selected=None, inviteState="unknown", expiresAt=None)
            for age in (0, 30, 31):
                for ports in ("absent", "valid", "malformed"):
                    detail = dict(version=2, **{name: dict(state="unknown", age_seconds=None)
                        for name in ("setup", "runtime", "invite", "address", "policy", "cleanup")})
                    detail["setup"] = dict(state=setup, age_seconds=age)
                    detail["invite"] = dict(state="cancelled", age_seconds=0, deadline_utc_seconds=None)
                    if ports != "absent":
                        detail["firewall"] = dict(state="clear", age_seconds=0, ports={
                            "28443/tcp": "added", "23478/udp": "added" if ports == "valid" else "malformed"})
                    bus.status_detail = detail
                    before = len(bus.calls)
                    result = self.call("host.status")
                    self.drain()
                    expected = dict(fallback)
                    if age <= 30 and ports != "malformed":
                        expected.update(inviteState="cancelled")
                        if setup == "renewal_failed":
                            expected.update(setup="renewal_failed", devices=None)
                        if ports == "valid":
                            expected.update(firewallWarning="clear", firewallPorts={"28443/tcp": "added", "23478/udp": "added"})
                    self.assertEqual(result, [(True, expected)], (setup, age, ports))
                    self.assertEqual([row[3] for row in bus.calls[before:]], ["Status", "StatusV2"])
                    traces.append(dict(case=setup+"-"+str(age)+"-"+ports, raw=self.wire[-1][1], expected=expected))
        bus.snapshot = dict(phase="ready", ready=True, devices=[], pending=None, selected=None)
        detail.pop("firewall", None)
        detail["setup"] = dict(state="ready", age_seconds=0)
        for invite_age in (0, 30, 31):
            detail["invite"] = dict(state="cancelled", age_seconds=invite_age, deadline_utc_seconds=None)
            bus.status_detail = detail
            result = self.call("host.status")
            self.drain()
            self.assertEqual(result[0][1]["inviteState"], "cancelled" if invite_age <= 30 else "unknown")
        for state, expiry, expected_state in (("consumed", None, "used"), ("pending_approval", now+120, "issued"),
                                             ("issued", now-1, "expired"), ("issued", now, "expired"),
                                             ("issued", None, "unknown"), ("issued", True, "unknown"),
                                             ("issued", "invalid", "unknown"), ("cancelled", now+120, "unknown")):
            detail["invite"] = dict(state=state, age_seconds=0, deadline_utc_seconds=expiry)
            bus.status_detail = detail
            with patch.object(host_bridge._contract.time, "time", return_value=now):
                result = self.call("host.status")
                self.drain()
            self.assertEqual(result[0][1]["inviteState"], expected_state)
            self.assertEqual(result[0][1]["expiresAt"], datetime.fromtimestamp(expiry, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                if expected_state == "issued" else None)
        for setup in ('ready', 'setup_unverified', 'runtime_unavailable', 'partial_cleanup'):
            for address in ('changed', 'uncertain', 'refreshing', 'current', 'failed', 'unknown'):
                bus.snapshot = dict(phase='ready' if setup == 'ready' else 'failed', ready=setup == 'ready',
                                    devices=[], pending=None, selected=None)
                bus.status_detail = dict(version=2, **{name: dict(state='unknown', age_seconds=None)
                    for name in ('setup', 'runtime', 'invite', 'address', 'policy', 'cleanup')})
                bus.status_detail['invite']['deadline_utc_seconds'] = None
                bus.status_detail['setup'] = dict(state=setup, age_seconds=0)
                bus.status_detail['address'] = dict(state=address, age_seconds=0 if address != 'unknown' else None)
                result = self.call('host.status')
                self.drain()
                expected = result[0][1]
                self.assertEqual(expected['setup'], setup)
                self.assertEqual(expected.get('addressState'), address if address != 'unknown' else None)
                traces.append(dict(case='address-'+setup+'-'+address, raw=self.wire[-1][1], expected=expected))
        target = os.environ.get("MAIN_HOST_STATUS_TRACE")
        if target:
            Path(target).write_text(json.dumps(traces, ensure_ascii=False, indent=2) + "\n")

    def test_main_actions_malformed_projection_is_unknown_and_secret_free(self):
        bridge, bus, _ = self.main_bridge()
        for result, error in ((dict(secret="SYNTHETIC_PRIVATE_CANARY"), None),
                              (None, dict(secret="SYNTHETIC_PRIVATE_CANARY")),
                              (None, dict(code="lifecycleFailed", category="partial_cleanup", effect="none", recovery="nativeRecovery"))):
            bridge.host_request = lambda _method, finish, **kwargs: finish(result, error)
            output = self.call("host.recoverInvite")
            self.assertEqual(output, [(False, dict(code="unavailable", effect="unknown", recovery="nativeRecovery"))])
            self.assertNotIn("SYNTHETIC_PRIVATE_CANARY", json.dumps(output))
        self.assertEqual(bus.calls, [])

    def test_main_action_reply_fence_failure_is_unknown(self):
        for mode in ("async", "missing", "sync"):
            with self.subTest(mode=mode):
                bridge, bus, _ = self.main_bridge()
                def fence(*args):
                    if mode == "sync":
                        raise GLib.Error("synthetic retired relay")
                    args[6](self.app.view, object(), None)
                def finish(_result):
                    if mode == "async":
                        raise GLib.Error("synthetic retired relay")
                    return SimpleNamespace(is_boolean=lambda: True, to_boolean=lambda: False)
                self.app.view.call_async_javascript_function = fence
                self.app.view.call_async_javascript_function_finish = finish
                result = self.call("host.recoverInvite")
                self.drain()
                bus.signal(json.dumps(dict(method="RecoverInvite", correlation=dict(serial=17, owner=":1.100"),
                                           outcome="completed")))
                self.drain()
                self.assertEqual(result, [(False, dict(code="documentChanged", effect="unknown", recovery="nativeRecovery"))])
                self.assertFalse(bridge.busy)
                self.assertEqual([call[3] for call in bus.calls], ["RecoverInvite"])

    def test_main_actions_pending_ownership(self):
        bridge, bus, _ = self.main_bridge()
        old_events = []
        bridge.subscribers[self.app] = dict(current=lambda: True, emit=old_events.append)
        bridge.observe_host(bridge.protocol.host_unavailable())
        replies = self.call('host.recoverInvite')
        self.drain()
        self.assertEqual(old_events, [], 'queued old-epoch status is retired at the mutation boundary')
        self.assertEqual(self.call('host.cancelInvite'), [(False, dict(code='busy', effect='none', recovery='refresh'))])
        self.assertEqual(len(bus.calls), 1)
        for correlation in (dict(serial=16, owner=':1.100'), dict(serial=17, owner=':1.999')):
            bus.signal(json.dumps(dict(method='RecoverInvite', correlation=correlation, outcome='completed')))
        self.drain()
        self.assertEqual(replies, [])
        observer = bridge.enable_observer
        GLib.source_remove(observer.timer)
        observer._expired()
        self.assertEqual(replies, [(False, dict(code='outcomeUnknown', effect='unknown', recovery='nativeRecovery'))])
        self.assertFalse(bridge.busy)
        self.assertEqual(bridge.host_epoch, 2)
        self.assertFalse(bus.filters or bus.subscriptions or bus.handlers)

    def test_main_action_survives_enable_unsubscribe(self):
        bridge, bus, _ = self.main_bridge()
        self.subscribe("host.enableFinished")
        enabled = self.call("host.enable")
        self.drain()
        self.assertEqual(len(enabled), 1)
        self.assertEqual(self.call("host.cancelInvite")[0][1]["code"], "busy")
        bus.signal(json.dumps(dict(method="Enable", correlation=dict(serial=17, owner=":1.100"), outcome="completed")))
        self.drain()
        self.assertTrue(bridge.enable_observer.closed)
        recovered = self.call("host.recoverInvite")
        self.drain()
        observer = bridge.enable_observer
        self.subscribe("host.enableFinished", False)  # Dialog unmount, not document retirement.
        self.assertFalse(observer.closed)
        self.assertTrue(bridge.busy)
        self.assertEqual(recovered, [])
        bus.signal(json.dumps(dict(method="RecoverInvite", correlation=dict(serial=18, owner=":1.100"), outcome="completed")))
        self.drain()
        self.assertEqual(recovered, [(True, dict(schema=2, command="host.recoverInvite",
            code="recoverInviteCompleted", effect="unknown", recovery="refresh"))])

    def test_invite_sheet_close_only_clears_local_presentation(self):
        from host_bridge import InviteSheet
        changes, sends = [], []
        sheet = InviteSheet.__new__(InviteSheet)
        sheet.closed, sheet.copied, sheet.text = False, False, "hrinvite2:synthetic_close_canary"
        sheet.source = GLib.timeout_add(60000, lambda: False)
        sheet.label = SimpleNamespace(set_text=lambda value: changes.append(("text", value)))
        sheet.copy = SimpleNamespace(set_sensitive=lambda value: changes.append(("copy", value)))
        sheet.dialog = SimpleNamespace(destroy=lambda: changes.append(("destroy", True)))
        sheet.owner = SimpleNamespace(GLib=GLib, invite_sheet=sheet,
            host_request=lambda *args, **kwargs: sends.append(args),
            Gtk=SimpleNamespace(ResponseType=SimpleNamespace(APPLY=1, CLOSE=2)))
        sheet.response(None, 2)
        self.assertTrue(sheet.closed)
        self.assertEqual(sheet.text, "")
        self.assertIsNone(sheet.source)
        self.assertIsNone(sheet.owner.invite_sheet)
        self.assertEqual(changes, [("text", ""), ("copy", False), ("destroy", True)])
        self.assertEqual(sends, [])

    def setUp(self):
        events.EventTests.setUp(self)
        self.wire = []
        self.app.connection_protocol = native._contract.Protocol(Path(__file__).parents[3] /
            'protocol/native-connection-bridge.v1.json')
        self.app.view.get_toplevel = lambda: SimpleNamespace(get_visible=lambda: True)
    subscribe = events.EventTests.subscribe

    def call(self, command, data="{}", token=None):
        outcomes = []
        def receive(ok, raw):
            self.wire.append((ok, raw))
            outcomes.append((ok, json.loads(raw)))
        reply = SimpleNamespace(return_value=lambda raw: receive(True, raw),
            return_error_message=lambda raw: receive(False, raw))
        value = SimpleNamespace(is_string=lambda: True, get_context=lambda: None,
            to_string=lambda: json.dumps(dict(token=token or self.app.bridge_token, command=command, data=data)))
        self.app.bridge_message(self.app.controller, value, reply)
        return outcomes

    def test_host_routing_closed_arguments_and_document_fence(self):
        calls = []
        snapshot = native._contract.Protocol(__import__('pathlib').Path(__file__).parents[3] /
            'protocol/native-connection-bridge.v1.json').host_unavailable()
        def request(method, finish, **kwargs):
            calls.append(method)
            finish(snapshot)
        self.app.host_adapter = SimpleNamespace(host_request=request)
        self.assertEqual(self.call('host.status'), [(True, snapshot)])
        self.assertEqual(calls, ['Status'])
        for data, token, uri in (('{"extra":1}', None, native.ORIGIN + '/'),
                                 ('{}', 'retired', native.ORIGIN + '/'),
                                 ('{}', None, native.ORIGIN + '/api/v1/health'),
                                 ('{}', None, 'https://example.invalid/')):
            self.uri = uri
            self.assertEqual(self.call('host.status', data, token)[0][1]['code'], 'invalidRequest')
        self.assertEqual(calls, ['Status'])

    def test_host_errors_preserve_effect_recovery_and_validate_results(self):
        def request(method, finish, **kwargs):
            finish(None, 'outcomeUnknown', 'unknown', 'nativeRecovery')
        self.app.host_adapter = SimpleNamespace(host_request=request)
        self.assertEqual(self.call('host.enable'), [(False, dict(code='outcomeUnknown', effect='unknown',
                                                               recovery='nativeRecovery'))])
        self.app.host_adapter.host_request = lambda method, finish, **kwargs: finish(None, 'hostStateUnrecognized')
        self.assertEqual(self.call('host.status'), [(False, dict(code='hostStateUnrecognized', effect='none',
                                                               recovery='refresh'))])
        for category in ('residue', 'owner', 'provenance', 'custody', 'inventory', 'quiescence', 'timeout', 'status_unavailable', 'invite_rate_limited', 'unknown'):
            with self.subTest(category=category):
                self.app.host_adapter.host_request = lambda method, finish, **kwargs: finish(
                    None, dict(code='hostStateUnrecognized', category=category))
                self.assertEqual(self.call('host.status'), [(False, dict(code='hostStateUnrecognized',
                    category=category, effect='none', recovery='refresh'))])
        self.app.host_adapter.host_request = lambda method, finish, **kwargs: finish({'secret': 'synthetic'})
        result = self.call('host.status')
        self.assertFalse(result[0][0])
        self.assertNotIn('secret', result[0][1])

    def test_subscription_snapshot_and_document_teardown(self):
        subscriptions, removals = [], []
        self.app.host_adapter = SimpleNamespace(
            host_epoch=0,
            subscribe=lambda owner, **kwargs: subscriptions.append((owner, kwargs)),
            unsubscribe=lambda owner: removals.append(owner), detach=lambda owner: removals.append(owner))
        self.subscribe('host.stateChanged')
        self.assertEqual(self.errors, [], 'Main admits Host events')
        self.assertEqual(len(subscriptions), 1)
        callback = subscriptions[0][1]['emit']
        callback('{"snapshot":"first"}')
        self.assertEqual(self.delivered[-1]['event'], 'host.stateChanged')
        self.subscribe('host.stateChanged', False)
        self.assertEqual(removals, [self.app])
        self.subscribe('host.stateChanged')
        callback = subscriptions[-1][1]['emit']
        self.app.invalidate_document()
        count = len(self.delivered)
        self.app.bridge_token = 'new-document'
        self.subscribe('host.stateChanged')
        callback('{"snapshot":"late"}')
        self.assertEqual(len(self.delivered), count)
        self.app.timer = GLib.timeout_add_seconds(60, lambda: False)
        self.app.close()
        self.assertFalse(self.app.host_subscribed)
        self.assertIs(removals[-1], self.app)

    def summary(self, **counts):
        data = dict(dirty=0, failed=0, pending=0, unknown=0)
        data.update(counts)
        blocking = 'hold' if data['pending'] or data['unknown'] else 'prompt' if data['dirty'] or data['failed'] else 'none'
        return dict(schema=2, blocking=blocking, counts=data)

    def test_owners_admission_malformed_refusal_and_retirement(self):
        clean = self.summary()
        self.assertEqual(self.call('app.ownersChanged', json.dumps(clean)), [(True, {})])
        self.assertEqual(self.app.owner_snapshot(), ())
        invalid = [dict(clean, extra=True), dict(clean, schema=True), dict(clean, blocking='hold'),
                   dict(clean, counts=dict(clean['counts'], pending=True)),
                   dict(clean, counts=dict(clean['counts'], unknown=256)),
                   dict(clean, gate=dict(requestId='unissued', decision='keep'))]
        for item in invalid:
            self.call('app.ownersChanged', json.dumps(clean))
            self.assertEqual(self.call('app.ownersChanged', json.dumps(item))[0][1]['code'], 'invalidRequest')
            self.assertIsNone(self.app.owner_snapshot(), 'bad current summary retires clearance')
        self.call('app.ownersChanged', json.dumps(clean))
        self.assertEqual(self.call('app.ownersChanged', '{"schema":2,"schema":2}')[0][1]['code'], 'invalidRequest')
        self.assertIsNone(self.app.owner_snapshot())
        self.call('app.ownersChanged', json.dumps(clean))
        self.call('app.ownersChanged', json.dumps(self.summary(unknown=1)), token='stale')
        self.assertEqual(self.app.owner_snapshot(), (), 'foreign input cannot retire current evidence')
        self.app.invalidate_document()
        self.assertIsNone(self.app.owner_snapshot())

    def test_owner_refusal_order_and_retained_uncertainty(self):
        for counts, expected in ((dict(dirty=1, pending=1, unknown=1), 'owner_save_unknown'),
                                 (dict(dirty=1, pending=1), 'owner_save_pending'),
                                 (dict(failed=1), 'owner_edits_pending'),
                                 (dict(dirty=1), 'owner_edits_pending')):
            self.assertEqual(self.call('app.ownersChanged', json.dumps(self.summary(**counts))), [(True, {})])
            self.assertEqual(self.app.select_target(None, owner_saves=self.app.owner_snapshot()), expected)
        self.call('app.ownersChanged', json.dumps(self.summary(pending=1)))
        self.app.invalidate_document()
        self.app.bridge_token = 'next-document'
        self.call('app.ownersChanged', json.dumps(self.summary()))
        self.assertEqual(self.app.select_target(None, owner_saves=self.app.owner_snapshot()), 'owner_save_unknown')

    def test_commit_and_disconnect_consume_the_admitted_summary(self):
        for command in ('client.commitSwitch', 'client.disconnect'):
            for counts, code in ((dict(unknown=1, pending=1, dirty=1), 'owner_save_unknown'),
                                 (dict(pending=1, dirty=1), 'owner_save_pending'),
                                 (dict(dirty=1), 'owner_edits_pending'),
                                 (dict(failed=1), 'owner_edits_pending')):
                ui = clients.UI()
                model = ui.model
                model.main = self.app
                self.app.client_dispatch = model.dispatch
                model.stage = 'connected'
                if command == 'client.commitSwitch':
                    model.session = model.candidate_target = object()
                    model.switch_candidate = {'phase': 'ready_to_switch'}
                else:
                    model.active_session = object()
                before = self.app.generation
                self.assertEqual(self.call('app.ownersChanged', json.dumps(self.summary(**counts))), [(True, {})])
                outcomes = self.call(command)
                if command == 'client.disconnect':
                    self.assertEqual(outcomes, [], 'disconnect still requires native confirmation')
                    ui.confirmed(True)
                self.assertEqual(outcomes[0][1], dict(code=code, effect='none', recovery='refresh'))
                self.assertEqual(self.app.generation, before)


class SharedHostTests(unittest.TestCase):
    def test_enable_observer_survives_admission(self):
        for old_setup in ('off', 'ready'):
            for old_reply_first in (False, True):
                for fresh_setup in ('off', 'ready', 'failed'):
                    with self.subTest(old_setup=old_setup, old_reply_first=old_reply_first,
                                      fresh_setup=fresh_setup):
                        self.assert_enable_observer_survives_admission(
                            old_setup, old_reply_first, fresh_setup)

    def assert_enable_observer_survives_admission(self, old_setup: str, old_reply_first: bool,
                                                fresh_setup: str) -> None:
        import host_bridge
        from test_connection_cli import Bus, terminal_frame
        with tempfile.TemporaryDirectory() as directory:
            prefix = Path(directory)
            desktop = prefix / 'share/happyranch/desktop'
            desktop.mkdir(parents=True)
            (desktop / 'native-connection-bridge.v1.json').write_bytes(
                (Path(__file__).parents[3] / 'protocol/native-connection-bridge.v1.json').read_bytes())
            (desktop / 'native-connection-bridge.v2.json').write_bytes(
                (Path(__file__).parents[3] / 'protocol/native-connection-bridge.v2.json').read_bytes())
            client = SimpleNamespace(prompt=None, model=SimpleNamespace(confirming_target=False, host_prompt_document=None))
            bridge = host_bridge.HostBridge(client, prefix, lambda en, zh: en)
            bus = bridge.connection = Bus()
            bus.snapshot = dict(phase=old_setup, ready=old_setup == 'ready', devices=[], pending=None, selected=None)
            bus.setup_state = old_setup
            bus.hold = True
            parent = SimpleNamespace(get_display=lambda: SimpleNamespace(is_closed=lambda: False))
            owner, other = object(), object()
            current, events, strangers, admissions = [True], [], [], []
            fresh, joined, before, before_joined = [], [], [], []
            def terminal(raw):
                events.append(raw)
                # The real GUI asks for Status from terminal delivery. Both
                # direct callers must receive a genuinely post-terminal read.
                bridge.host_request('Status', lambda *a: fresh.append(a), owner=owner,
                                    current=lambda: current[0], window=parent)
                bridge.host_request('Status', lambda *a: joined.append(a), owner=other,
                                    current=lambda: current[0], window=parent)
            bridge.subscribe_enable(owner, current=lambda: current[0], emit=terminal)
            bridge.subscribe_enable(other, current=lambda: True, emit=strangers.append)
            self.addCleanup(bridge.unsubscribe_enable, owner)
            self.addCleanup(bridge.unsubscribe_enable, other)
            self.addCleanup(bridge.unsubscribe, other)
            context = GLib.MainContext.default()
            def drain():
                while bus.held:
                    bus.held.pop(0)()
                while context.pending():
                    context.iteration(False)
            def request():
                bridge.host_request('Enable', lambda *a: admissions.append(a), owner=owner,
                                    current=lambda: current[0], window=parent)
                drain()
            request()
            self.assertEqual(len(admissions), 1)
            self.assertIsNone(bridge.active_operation)
            operation_id = admissions[-1][0]["operationId"]
            state_events = []
            bridge.subscribe(other, current=lambda: True, visible=lambda: False, emit=state_events.append, window=parent)
            while context.pending():
                context.iteration(False)
            state_events.clear()
            # A separate Status may own the active operation at terminal arrival.
            bridge.host_request('Status', lambda *a: before.append(a), owner=other, current=lambda: True, window=parent)
            bridge.host_request('Status', lambda *a: before_joined.append(a), owner=other,
                                current=lambda: True, window=parent)
            old_operation = bridge.active_operation
            old_reply = bus.held.pop(0)
            def old_observation():
                old_reply()
                self.assertEqual(bus.calls[-1][3], 'StatusV2')
                self.assertEqual(before, [], 'v1 alone cannot finish the native observation')
                self.assertTrue(bridge.busy)
                # Capture the old detail before the next physical read changes.
                bus.setup_state = fresh_setup
                bus.held.pop(0)()
            # Bus captured the older bytes at dispatch. Change only the next
            # physical read's IO result, never the production projection.
            bus.snapshot = dict(phase=fresh_setup, ready=fresh_setup == 'ready', devices=[], pending=None, selected=None)
            if fresh_setup == 'failed':
                bus.status_error = 'ai.happyranch.RemoteAccess1.Error.unavailable'
            bus.signal(terminal_frame())
            if old_reply_first:
                old_observation()
            while context.pending():
                context.iteration(False)
            self.assertEqual(len(events), 1)
            self.assertEqual(json.loads(events[0])["operationId"], operation_id)
            self.assertEqual(json.loads(events[0])["error"]["effect"], "unknown")
            self.assertEqual(strangers, [])
            self.assertEqual(len(admissions), 1)
            self.assertEqual(fresh, [], 'terminal refresh must await a new native read')
            self.assertEqual(joined, [])
            if not old_reply_first:
                self.assertIs(bridge.active_operation, old_operation)
                self.assertEqual([call[3] for call in bus.calls], ['Enable', 'Status'])
                old_observation()
            self.assertEqual(fresh, [], 'an older Status cannot satisfy the post-terminal direct caller')
            self.assertEqual(joined, [], 'an older Status cannot satisfy a post-terminal coalescing waiter')
            self.assertEqual(before, before_joined)
            self.assertEqual(len(before), 1)
            if not old_reply_first:
                self.assertEqual(before, [(None, 'unavailable')])
            else:
                self.assertEqual(before[0][0]['setup'], old_setup)
            self.assertEqual([call[3] for call in bus.calls], ['Enable', 'Status', 'StatusV2', 'Status'])
            self.assertEqual([call[7] for call in bus.calls if call[3] == 'Status'], [3000, 3000])
            self.assertEqual(len(bus.held), 1, 'new-epoch callers still share one native Status operation')
            self.assertTrue(bridge.busy)
            self.assertIsNot(bridge.active_operation, old_operation)
            self.assertEqual(bridge.host_snapshot['observation'], 'unavailable')
            self.assertEqual(state_events, [], "a Status begun before terminal cannot publish fresh state")
            drain()
            self.assertEqual([call[3] for call in bus.calls],
                ['Enable', 'Status', 'StatusV2', 'Status'] + ([] if fresh_setup == 'failed' else ['StatusV2']))
            self.assertTrue(all(call[7] == 3000 for call in bus.calls if call[3] == 'StatusV2'))
            self.assertEqual(len(fresh), 1)
            self.assertEqual(fresh, joined)
            self.assertEqual(len(state_events), 1)
            if fresh_setup == 'failed':
                self.assertEqual(fresh, [(None, dict(code='hostStateUnrecognized', category='status_unavailable'))])
                self.assertEqual(bridge.host_snapshot['observation'], 'unavailable')
                self.assertEqual(bridge.host_snapshot['setup'], 'unknown')
            else:
                self.assertEqual(fresh[0][0]['observation'], 'known')
                self.assertEqual(fresh[0][0]['setup'], fresh_setup)
                self.assertEqual(bridge.host_snapshot, fresh[0][0])
            self.assertEqual(json.loads(state_events[0])['snapshot'], bridge.host_snapshot)
            self.assertFalse(bridge.busy)
            bus.signal(terminal_frame())
            while context.pending():
                context.iteration(False)
            self.assertEqual(len(events), 1)
            # Unsubscribe/reattach has no replay. Queued old observation is dead.
            bridge.unsubscribe_enable(owner)
            bridge.subscribe_enable(owner, current=lambda: True, emit=events.append)
            request()
            bus.signal(terminal_frame())
            bridge.unsubscribe_enable(owner)
            while context.pending():
                context.iteration(False)
            self.assertEqual(len(events), 1)
            self.assertEqual([call[3] for call in bus.calls].count('Enable'), 2)
            bridge.unsubscribe(other)

    def test_one_slot_status_waiters_poll_and_subscription_fence(self):
        import host_bridge
        from test_connection_cli import Bus
        with tempfile.TemporaryDirectory() as directory:
            prefix = Path(directory)
            desktop = prefix / 'share/happyranch/desktop'
            desktop.mkdir(parents=True)
            (desktop / 'native-connection-bridge.v1.json').write_bytes(
                (Path(__file__).parents[3] / 'protocol/native-connection-bridge.v1.json').read_bytes())
            (desktop / 'native-connection-bridge.v2.json').write_bytes(
                (Path(__file__).parents[3] / 'protocol/native-connection-bridge.v2.json').read_bytes())
            client = SimpleNamespace(prompt=None, model=SimpleNamespace(confirming_target=False, host_prompt_document=None))
            main = host_bridge.shared_bridge(client, prefix, lambda en, zh: en)
            window = host_bridge.shared_bridge(client, prefix, lambda en, zh: en)
            self.assertIs(main, window)
            bus = main.connection = Bus()
            bus.hold = True
            parent = SimpleNamespace(get_display=lambda: SimpleNamespace(is_closed=lambda: False))
            owner = object()
            outcomes = []
            request = lambda bridge, method: bridge.host_request(method, lambda *args: outcomes.append(args),
                owner=owner, current=lambda: True, window=parent)
            request(main, 'Enable')
            request(window, 'Status')
            request(main, 'Status')
            request(window, 'Disable')
            self.assertEqual(outcomes, [(None, 'busy')] * 3)
            self.assertEqual([call[3] for call in bus.calls], ['Enable'])
            while bus.held:
                bus.held.pop(0)()
            outcomes.clear()
            request(window, 'Status')
            request(main, 'Status')
            self.assertEqual([call[3] for call in bus.calls], ['Enable', 'Status'])
            while bus.held:
                bus.held.pop(0)()
            self.assertEqual(len(outcomes), 2)
            self.assertEqual(outcomes[0], outcomes[1])
            events = []
            visible = [False]
            main.subscribe(owner, current=lambda: True, visible=lambda: visible[0], emit=events.append, window=parent)
            timer = main.host_timer
            main.subscribe(owner, current=lambda: True, visible=lambda: True, emit=events.append, window=parent)
            self.assertEqual(main.host_timer, timer)
            context = GLib.MainContext.default()
            while context.pending():
                context.iteration(False)
            self.assertEqual(json.loads(events[-1])['snapshot']['setup'], 'ready')
            count = len(bus.calls)
            main.poll_host()
            self.assertEqual(len(bus.calls), count, 'hidden Main does not poll')
            visible[0] = True
            main.poll_host()
            self.assertEqual(bus.calls[-1][3], 'Status')
            main.unsubscribe(owner)
            self.assertIsNone(main.host_timer)
            count = len(events)
            while bus.held:
                bus.held.pop(0)()
            while context.pending():
                context.iteration(False)
            self.assertEqual(len(events), count, 'late observation cannot reach a retired subscriber')


class DispatchTests(unittest.TestCase):
    def test_new_client_commands_use_existing_paths_and_retry_refusal(self):
        ui = clients.UI()
        model = ui.model
        calls, results = [], []
        model.health = lambda finish: (calls.append('health'), finish({'health': 'synthetic'}))
        model.remove_saved = lambda ref, document, finish: (calls.append((ref, document)), finish({'removed': True}))
        model.save = lambda token, finish: (calls.append(('save', token)), finish({'saved': True}))
        finish = lambda *args: results.append(args)
        model.dispatch('client.health', 7, finish)
        self.assertEqual(calls, ['health'])
        model.dispatch('client.removeSaved', 7, finish, computerRef='opaque')
        self.assertEqual(calls[-1], ('opaque', 7))
        model.dispatch('client.retrySave', 7, finish)
        self.assertEqual(results[-1], (None, 'stateChanged'))
        model.stage, model.saved_access = 'connected', 'failed'
        model.dispatch('client.retrySave', 7, finish)
        self.assertEqual(calls[-1], ('save', model.token))


if __name__ == '__main__':
    unittest.main()
