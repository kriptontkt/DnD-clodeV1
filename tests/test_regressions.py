"""Run: python -m unittest discover -s tests -v (no network or real saves)."""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dndapp import game as app  # noqa: E402
from dndapp import web  # noqa: E402


class RegressionTests(unittest.TestCase):
    def setUp(self):
        self.patches = []
        for name, value in {
            'players': {'host-token': {'id': 'h', 'name': 'Host', 'host': True},
                        'player-token': {'id': 'p', 'name': 'Player', 'host': False}},
            'state': app.new_state(), 'busy': {'api': False},
            'config': {'host_key': 'test-key', 'mode': 'manual', 'api_key': '',
                       'model': 'test', 'system': '', 'campaign': 'Test'},
            'save': Mock(), 'save_config': Mock(), 'write_turn_file': Mock(),
            'broadcast_state': Mock(), 'campaign_text': Mock(return_value=''),
        }.items():
            p = patch.object(app, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_offline_identity_cannot_be_claimed_by_name(self):
        for name in ('Host', 'Player'):
            with self.subTest(name=name), self.assertRaises(app.ApiError) as err:
                app.handle_api('join', {'name': name})
            self.assertEqual(err.exception.code, 409)

    def test_existing_token_and_host_recovery_work(self):
        self.assertEqual(app.handle_api('join', {'token': 'player-token'})['token'], 'player-token')
        self.assertEqual(app.handle_api('join', {'name': 'Host', 'host_key': 'test-key'})['token'], 'host-token')

    def test_invalid_session_types_return_client_errors(self):
        for payload in ({'token': []}, {'token': {'x': 1}}, {'host_key': ['x']}):
            # Empty values mean no session; use a nonempty list for this case.
            if payload == {'token': []}:
                payload = {'token': ['x']}
            with self.assertRaises(app.ApiError):
                app.handle_api('join', payload)

    def test_unicode_host_key_is_not_a_server_error(self):
        result = app.handle_api('join', {'name': 'New', 'host_key': 'не ключ'})
        self.assertFalse(app.players[result['token']]['host'])

    def test_vote_only_accepts_existing_options(self):
        app.state['messages'] = [{'id': 1, 'kind': 'poll', 'text': 'Q', 'opts': ['A', 'B']},
                                 {'id': 2, 'kind': 'action', 'text': 'Action'}]
        for msg_id, opt in ((1, 2), (1, -1), (2, 0)):
            with self.assertRaises(app.ApiError):
                app.handle_api('vote', {'token': 'player-token', 'id': msg_id, 'opt': opt})
        app.handle_api('vote', {'token': 'player-token', 'id': 1, 'opt': 1})
        self.assertEqual(app.state['messages'][0]['votes'], {'1': ['Player']})

    def test_master_inline_poll_still_works(self):
        app.state['messages'] = [{'id': 1, 'kind': 'gm', 'text': '[[vote: A | | B]]'}]
        app.handle_api('vote', {'token': 'player-token', 'id': 1, 'opt': 1})
        self.assertEqual(app.state['messages'][0]['votes'], {'1': ['Player']})

    def test_stale_api_reply_is_ignored_after_next_turn_or_reset(self):
        for reset in (False, True):
            with self.subTest(reset=reset):
                app.state.update(phase='gm', round=1, messages=[], pending_turn='old')
                response = io.BytesIO(json.dumps({'content': [{'type': 'text', 'text': 'old reply'}]}).encode())
                with patch.object(app.threading, 'Thread') as thread, patch.object(app.urllib.request, 'urlopen', return_value=response), patch.object(app, 'gm_reply') as reply:
                    app.start_api_call()
                    work = thread.call_args.kwargs['target']
                    if reset:
                        app.state.update(app.new_state())
                        app.state.update(phase='gm', pending_turn='new')
                    else:
                        app.state.update(round=2, pending_turn='new')
                    work()
                    reply.assert_not_called()
                    self.assertFalse(app.busy['api'])

    def test_current_api_reply_is_published(self):
        app.state.update(phase='gm', pending_turn='current')
        response = io.BytesIO(b'{"content":[{"type":"text","text":"reply"}]}')
        with patch.object(app.threading, 'Thread') as thread, patch.object(app.urllib.request, 'urlopen', return_value=response), patch.object(app, 'gm_reply') as reply:
            app.start_api_call()
            thread.call_args.kwargs['target']()
            reply.assert_called_once_with('reply')

    def test_private_files_are_not_served(self):
        with tempfile.TemporaryDirectory() as root:
            Path(root, '99_private').mkdir()
            Path(root, '99_private', 'secret.txt').write_text('secret')
            Path(root, 'campaign.md').write_text('private instructions')
            Path(root, 'public.txt').write_text('public')
            Path(root, 'public.json').write_text('["public.txt"]')
            with patch.object(app, 'world_root', return_value=root):
                for rel in ('99_private/secret.txt', '99_private\\secret.txt', 'campaign.md', '../server.py'):
                    self.assertEqual(web._world_file(rel), (None, None), rel)
                full, _ = web._world_file('public.txt')
                self.assertEqual(Path(full).read_text(), 'public')


if __name__ == '__main__':
    unittest.main()
