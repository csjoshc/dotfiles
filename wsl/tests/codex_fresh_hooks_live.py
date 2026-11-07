# live: linux-only (reads /proc through the WSL terminal target)
"""Fresh native Codex prompt ownership; private localhost provider and tmux only."""
import json
import os
import re
import threading
import time
import unittest
from typing import Any

import codex_hooks_live as support
from codex_completion_live import response_events


class CodexFreshFixture(support.CodexHookFixture):
    def check_fresh_prompt(self):
        self.seed_state(self.first)
        neighbor = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 90').strip()
        self.seed_state(neighbor)
        fresh = self.tmux('new-window', '-P', '-F', '#{pane_id}', '-c', str(self.lease),
            self.binary, '--no-daemon', '--no-alt-screen').strip()
        self.ready(fresh, self.lease)
        self.seed_state(fresh)
        os.write(self.master, b'/status')
        self.pump(.3)
        os.write(self.master, b'\r')
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            self.pump(.1)
            screen = self.tmux('capture-pane', '-p', '-t', fresh)
            match = re.search(r'Session(?: ID)?:\s*([0-9a-f-]{36})', screen)
            if match:
                session = match.group(1)
                break
        else:
            self.fail('fresh native /status did not identify its session: ' + screen[-2400:])
        self.assertNotIn(session, [thread['id'] for thread in self.threads])
        self.assertFalse(self.events.exists(), '/status must not submit a model prompt')
        self.assertFalse(any('responses' in path for _method, path in self.requests))
        # /status renders inline. Sending an unnecessary Escape here dropped
        # the first following character in the native fixture.
        self.pump(.5)
        prompt = 'private fresh hook ownership proof'
        self.submit(fresh, prompt, 1)
        records = [json.loads(line) for line in self.events.read_text().splitlines()]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]['session_id'], session)
        self.assertEqual(records[0]['hook_event_name'], 'UserPromptSubmit')
        self.assertEqual(records[0]['prompt'], prompt)
        self.assertEqual(records[0]['probe_pane'], fresh)
        self.assertEqual(self.state(fresh), 'processing')
        self.assertNotEqual(self.state(fresh, '@bootstrap_agent_since'), '123')
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not any('responses' in path for _method, path in self.requests):
            self.pump(.1)
        self.assertTrue(any('responses' in path for _method, path in self.requests))
        for other in (self.first, neighbor):
            self.assertEqual(self.state(other), 'idle')
            self.assertEqual(self.state(other, '@bootstrap_agent_since'), '123')
        return fresh, records[0], neighbor


class CodexFreshPrompt(CodexFreshFixture):
    def test_fresh_session_prompt_marks_only_its_actual_foreground_pane(self):
        self.check_fresh_prompt()


class CodexFreshInterrupt(CodexFreshFixture):
    observer_events = ('UserPromptSubmit', 'Interrupt')

    def test_escape_in_fresh_session_clears_only_its_active_turn(self):
        fresh, submitted, neighbor = self.check_fresh_prompt()
        os.write(self.master, b'\x1b')
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            self.pump(.1)
            records = [json.loads(line) for line in self.events.read_text().splitlines()]
            interrupted = [event for event in records if event['hook_event_name'] == 'Interrupt']
            if interrupted:
                break
        else:
            self.fail('actual fresh-session Interrupt event absent')
        self.assertEqual(len(interrupted), 1)
        self.assertEqual(interrupted[0]['session_id'], submitted['session_id'])
        self.assertEqual(interrupted[0]['turn_id'], submitted['turn_id'])
        self.assertEqual(interrupted[0]['probe_pane'], fresh)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and self.state(fresh) != '':
            self.pump(.1)
        self.assertEqual(self.state(fresh), '', 'actual fresh Interrupt must clear processing')
        self.assertEqual(self.state(fresh, '@bootstrap_agent_since'), '')
        self.pump(.5)
        self.assertEqual(self.state(fresh), '')
        for other in (self.first, neighbor):
            self.assertEqual(self.state(other), 'idle')
            self.assertEqual(self.state(other, '@bootstrap_agent_since'), '123')


class CodexFreshCompletion(CodexFreshFixture):
    observer_events = ('UserPromptSubmit', 'Stop')
    answer = 'Private fresh Codex completion fixture'
    model_requests: list[dict[str, Any]]
    title_requests: list[dict[str, Any]]

    def configure_gateway(self):
        self.response_gate = threading.Event()
        self.request_ready = threading.Event()
        self.addCleanup(self.response_gate.set)
        self.model_requests = []
        self.title_requests = []
        owner, original = self, self.http.RequestHandlerClass

        class FixedResponse(original):  # type: ignore[misc, valid-type]  # the base is the fixture's live handler class
            def do_POST(handler):
                owner.requests.append(('POST', handler.path))
                body = json.loads(handler.rfile.read(int(handler.headers.get('Content-Length', 0))))
                texts = [part.get('text', '') for item in body.get('input', []) if item.get('role') == 'user'
                         for part in item.get('content', []) if part.get('type') == 'input_text']
                # Native fresh threads may request an automatic title in parallel.
                # Keep that real auxiliary request separate from the main turn.
                title = bool(texts and texts[-1].startswith('Generate a concise, single-line task title')
                             and texts[-1].endswith('\nprivate fresh hook ownership proof'))
                if title:
                    owner.title_requests.append(body)
                else:
                    owner.model_requests.append(body)
                    owner.request_ready.set()
                    owner.response_gate.wait(timeout=30)
                try:
                    payload = response_events(body['model'], 'Verify private hook ownership' if title else owner.answer)
                    handler.send_response(200)
                    handler.send_header('Content-Type', 'text/event-stream')
                    handler.send_header('Content-Length', str(len(payload)))
                    handler.end_headers()
                    handler.wfile.write(payload)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # A failed assertion cancels this private request during cleanup.

        self.http.RequestHandlerClass = FixedResponse

    def test_successful_fresh_session_stop_marks_only_its_source_done(self):
        fresh, submitted, neighbor = self.check_fresh_prompt()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not self.request_ready.is_set():
            self.pump(.1)
        self.assertTrue(self.request_ready.is_set())
        self.assertEqual(len(self.model_requests), 1)
        texts = [part.get('text') for item in self.model_requests[0].get('input', [])
                 if item.get('role') == 'user' for part in item.get('content', [])
                 if part.get('type') == 'input_text']
        self.assertIn(submitted['prompt'], texts)
        processing_since = self.state(fresh, '@bootstrap_agent_since')
        self.response_gate.set()
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            self.pump(.1)
            records = [json.loads(line) for line in self.events.read_text().splitlines()]
            stopped = [event for event in records if event['hook_event_name'] == 'Stop']
            if stopped:
                break
        else:
            self.fail('actual fresh-session successful Stop event absent')
        self.assertEqual(len(stopped), 1)
        self.assertEqual(stopped[0]['session_id'], submitted['session_id'])
        self.assertEqual(stopped[0]['turn_id'], submitted['turn_id'])
        self.assertEqual(stopped[0]['probe_pane'], fresh)
        self.assertEqual(stopped[0]['last_assistant_message'], self.answer)
        self.assertFalse(stopped[0]['stop_hook_active'])
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and self.state(fresh) != 'done':
            self.pump(.1)
        self.assertEqual(self.state(fresh), 'done', 'actual successful fresh Stop must leave processing')
        self.assertNotEqual(self.state(fresh, '@bootstrap_agent_since'), processing_since)
        self.assertIn(self.answer, self.tmux('capture-pane', '-p', '-t', fresh))
        self.assertEqual(len(self.model_requests), 1)
        for other in (self.first, neighbor):
            self.assertEqual(self.state(other), 'idle')
            self.assertEqual(self.state(other, '@bootstrap_agent_since'), '123')


if __name__ == '__main__':
    unittest.main()
