"""Closed-output secret commands. Consume get inside the command needing it."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

from cli.client.client import OpcClient
from runtime.org_secrets.names import MAX_SECRETS, MAX_VALUE_BYTES, SecretError, validate_name, validate_value


class SecretParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # argparse's usual message includes untrusted argument values.
        self.exit(2, 'Secret request refused\n')


def _refuse(code: int, name: str | None, *, listing: bool) -> None:
    if listing:
        message = {2: 'Secret list request refused', 4: 'Secret list unavailable', 5: 'Daemon unavailable'}[code]
    else:
        message = {2: 'Secret request refused', 3: 'Secret unavailable',
                   4: 'Secret store unavailable', 5: 'Daemon unavailable'}[code]
        if name is not None:
            message += ': ' + name
    print(message, file=sys.stderr)
    raise SystemExit(code)


def _pairs(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError()
        result[key] = value
    return result


def cmd_secrets(args: argparse.Namespace) -> None:
    listing = args.secret_command == 'list'
    name = None
    if not listing:
        raw = args.name
        if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,127}', raw):
            name = raw
        try:
            validate_name(raw)
        except SecretError:
            _refuse(2, name, listing=False)
    # An explicitly supplied empty/stale proof never falls back to the env.
    sid = args.session_id if args.session_id is not None else os.environ.get('HAPPYRANCH_RUNTIME_SESSION_ID')
    body = dict(session_id=sid, org=args.org, invocation_token=args.invocation_token)
    if not listing:
        body['name'] = name
    try:
        client = OpcClient.from_env()
        try:
            response = client.post('/api/v1/secrets/' + ('list' if listing else 'get'), json=body)
        finally:
            client._client.close()
    except Exception:
        _refuse(5, name, listing=listing)
    if response.status_code in (401, 403):
        _refuse(2, name, listing=listing)
    if response.status_code != 200:
        try:
            envelope = json.loads(response.content, object_pairs_hook=_pairs)
            error = envelope['detail']['code']
            if not isinstance(error, str):
                raise ValueError()
        except Exception:
            _refuse(5, name, listing=listing)
        status = response.status_code
        code = {(422, 'invalid_request'): 2, (422, 'invalid_name'): 2, (422, 'reserved_name'): 2,
                (409, 'binding_refused'): 2, (404, 'unknown_name'): 3,
                (423, 'key_locked'): 4, (503, 'store_unavailable'): 4,
                (503, 'audit_unavailable'): 4}.get((status, error), 5)
        if listing and code == 3:
            code = 5
        _refuse(code, name, listing=listing)
    try:
        if response.headers.get('cache-control') != 'no-store':
            raise ValueError()
        if listing:
            if response.headers.get('content-type') != 'application/json':
                raise ValueError()
            doc = json.loads(response.content, object_pairs_hook=_pairs)
            if (not isinstance(doc, dict) or set(doc) != {'names'} or not isinstance(doc['names'], list)
                    or len(doc['names']) > MAX_SECRETS):
                raise ValueError()
            names = doc['names']
            for item in names:
                validate_name(item)
            if names != sorted(set(names)):
                raise ValueError()
            output = ''.join(item + '\n' for item in names).encode('ascii')
        else:
            if response.headers.get('content-type') != 'application/octet-stream' or len(response.content) > MAX_VALUE_BYTES:
                raise ValueError()
            validate_value(response.content.decode('utf-8'))
            output = response.content
    except Exception:
        _refuse(5, name, listing=listing)
    sys.stdout.buffer.write(output)
    sys.stdout.buffer.flush()


def _verbs(parser: argparse.ArgumentParser) -> None:
    verbs = parser.add_subparsers(dest='secret_command', required=True, parser_class=SecretParser)
    for verb in ('get', 'list'):
        command = verbs.add_parser(verb, help='Read a value inside its consumer' if verb == 'get' else 'List names only')
        if verb == 'get':
            command.add_argument('name')
        command.add_argument('--org', default=None, help='Assert the verified session org')
        command.add_argument('--session-id', default=None, help='Current runtime session; overrides ambient proof')
        command.add_argument('--invocation-token', default=None, help='Optional live thread invocation proof')
        command.set_defaults(func=cmd_secrets)


def register(sub: argparse._SubParsersAction) -> None:
    _verbs(sub.add_parser('secrets', help='Use org secrets in a live agent session'))


def main(argv: list[str]) -> None:
    parser = SecretParser(prog='happyranch secrets', description='Consume get inside a command; never print its value.')
    _verbs(parser)
    args = parser.parse_args(argv)
    args.func(args)
