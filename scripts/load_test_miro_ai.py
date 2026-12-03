"""Locust scenario: each virtual user signs in, asks a question and polls until the answer arrives.

locust -f scripts/load_test_miro_ai.py --host <odoo url>
Environment: ODOO_DB, LOAD_TEST_ACCOUNTS (CSV: login,password), LOAD_TEST_QUESTIONS (JSON list).
"""
import csv
import itertools
import json
import os
import random
import time
from pathlib import Path

from locust import HttpUser, between, events, task
from locust.exception import StopUser

POLL_SECONDS = 2
ANSWER_DEADLINE_SECONDS = float(os.getenv('LOAD_TEST_DEADLINE_SECONDS', '600'))
DEFAULT_QUESTIONS = Path(__file__).resolve().parent.parent / 'evaluation' / 'data' / 'load_test_questions.json'

accounts = None
questions = []


@events.test_start.add_listener
def load_inputs(**kwargs):
    global accounts
    with open(os.environ['LOAD_TEST_ACCOUNTS'], newline='', encoding='utf-8') as source:
        accounts = itertools.cycle([row for row in csv.reader(source) if row])
    questions[:] = json.loads(Path(os.getenv('LOAD_TEST_QUESTIONS') or DEFAULT_QUESTIONS).read_text(encoding='utf-8'))


class AssistantUser(HttpUser):
    wait_time = between(10, 30)

    def on_start(self):
        login, password = next(accounts)
        session = self._call('/web/session/authenticate',
                             {'db': os.environ['ODOO_DB'], 'login': login, 'password': password})
        if not (session or {}).get('uid'):
            raise StopUser()

    def _call(self, path, params):
        """Result of an Odoo JSON-RPC route, None on failure (Odoo reports its errors with HTTP 200)."""
        with self.client.post(path, json={'jsonrpc': '2.0', 'params': params}, catch_response=True) as response:
            try:
                body = response.json()
            except ValueError:
                response.failure(f'HTTP {response.status_code}: not a JSON reply')
                return None
            if 'error' in body:
                response.failure(body['error'].get('data', {}).get('message') or 'Odoo error')
                return None
            return body.get('result')

    @task
    def ask(self):
        question = random.choice(questions)
        started = time.monotonic()
        job = self._call('/miro_ai/ask', question) or {}
        reply = job
        if job.get('job_id'):
            reply = {'status': 'pending'}
            while reply.get('status') == 'pending' and time.monotonic() - started < ANSWER_DEADLINE_SECONDS:
                time.sleep(POLL_SECONDS)
                reply = self._call('/miro_ai/ask_result', {'job_id': job['job_id']}) or {}
        answered = reply.get('status') == 'success'
        self.environment.events.request.fire(
            request_type='ANSWER', name=question['source_mode'], response_time=(time.monotonic() - started) * 1000,
            response_length=len(reply.get('answer', '')), context={},
            exception=None if answered else RuntimeError(reply.get('answer') or reply.get('status') or 'no reply'),
        )
