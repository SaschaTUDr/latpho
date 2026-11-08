"""End-to-end sending tests use only a fake Mutt executable, never real email."""

from contextlib import redirect_stdout
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import delivery, mailing, student_pdfs


ROOT = Path(__file__).resolve().parents[1]
FAKE_MUTT = r'''
import hashlib
import json
import os
from pathlib import Path
import signal
import sys
import time

args = sys.argv[1:]
attachment = Path(args[args.index('-a') + 1])
record = {'args': args, 'body': sys.stdin.buffer.read().decode('utf-8'),
          'sha256': hashlib.sha256(attachment.read_bytes()).hexdigest(),
          'filename': attachment.name}
with open(os.environ['FAKE_MUTT_CALLS'], 'a', encoding='utf-8') as stream:
    stream.write(json.dumps(record, ensure_ascii=False) + '\n')
mutate = os.environ.get('FAKE_MUTT_MUTATE')
if mutate:
    Path(mutate).write_bytes(b'%PDF-1.4\nchanged during mailing\n%%EOF\n')
if os.environ.get('FAKE_MUTT_SIGNAL'):
    os.kill(os.getpid(), signal.SIGTERM)
if os.environ.get('FAKE_MUTT_SLEEP'):
    time.sleep(5)
if args[-1] == os.environ.get('FAKE_MUTT_FAIL'):
    sys.stderr.write('simulated transport failure')
    sys.exit(75)
'''


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='vfo fake mail ')
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.bin = self.directory / 'fake bin'
        self.bin.mkdir()
        self.mutt = self.bin / 'mutt'
        self.mutt.write_text('#!' + sys.executable + '\n' + FAKE_MUTT)
        self.mutt.chmod(0o755)
        self.calls = self.directory / 'calls.jsonl'
        self.env = {key: value for key, value in os.environ.items() if not key.startswith('FAKE_MUTT_')}
        self.env.update(PATH=str(self.bin) + os.pathsep + self.env['PATH'],
                        FAKE_MUTT_CALLS=str(self.calls), PYTHONDONTWRITEBYTECODE='1')
        self.batch = self.directory / 'scans with spaces' / 'students'
        self.batch.mkdir(parents=True)
        self.pdfs = []
        for code in ('0001', '9001'):
            path = self.batch / f'{code}-AB.pdf'
            path.write_bytes(b'%PDF-1.4\n' + code.encode() + b'\n%%EOF\n')
            self.pdfs.append(path)
        self.manifest = self.batch / 'manifest.csv'
        student_pdfs.write_manifest(self.manifest, list(zip(('0001', '9001'), self.pdfs)))
        self.contacts = self.directory / 'contacts.csv'
        self.contacts.write_text('student_code,family_name,given_name,email\n'
                                 '0001,Ozoliņš,Mārtiņš,first@example.org\n'
                                 '9001,Example,Second,second@example.org\n')
        self.body = self.directory / 'body template.txt'
        self.body.write_text('Dear {given_name} {family_name},\nYour code is {student_code}.\n'
                             'Attached: {pdf_name} ({problems}).\n')
        self.subject = 'Olympiad — {student_code}'
        self.log = self.directory / 'delivery' / 'moderation.jsonl'

    def run_mail(self, *options, templates=True, env=None):
        args = [sys.executable, '-B', str(ROOT / 'scripts/pipeline.py'), 'mail',
                '--contacts', str(self.contacts), '--manifest', str(self.manifest)]
        if templates:
            args += ['--subject', self.subject, '--body', str(self.body), '--log', str(self.log)]
        return subprocess.run([*args, *map(str, options)], cwd='/tmp', env=env or self.env,
                              capture_output=True, text=True, check=False)

    def recorded_calls(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines()] if self.calls.exists() else []

    def events(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def rendered(self):
        plan = mailing.prepare_mailing(self.contacts, self.manifest)
        return mailing.render_messages(plan, self.subject, self.body.read_text())

    def test_personalized_preview_is_read_only_even_with_log_and_resend(self):
        result = self.run_mail('--resend')
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = list(csv.DictReader(io.StringIO(result.stdout)))
        self.assertEqual(rows[0]['subject'], 'Olympiad — 0001')
        self.assertIn('Mārtiņš Ozoliņš', rows[0]['body'])
        self.assertEqual(rows[0]['status'], 'ready')
        self.assertFalse(self.log.parent.exists())
        self.assertFalse(self.calls.exists())

    def test_mutt_gets_one_recipient_verified_attachment_and_utf8_body(self):
        config = self.directory / 'alternate config.rc'
        config.write_text('# fake configuration; never read by real Mutt')
        originals = {path: path.read_bytes() for path in (self.contacts, self.body, self.manifest, *self.pdfs)}
        result = self.run_mail('--send', '--mutt-config', config)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '')
        calls = self.recorded_calls()
        self.assertEqual(len(calls), 2)
        for call, code, email in zip(calls, ('0001', '9001'), ('first@example.org', 'second@example.org')):
            args = call['args']
            self.assertEqual(args[-2:], ['--', email])
            self.assertEqual(args[args.index('-F') + 1], str(config))
            self.assertEqual(args[args.index('-s') + 1], 'Olympiad — ' + code)
            self.assertEqual(args.count('-a'), 1)
            self.assertIn('set charset=utf-8', args)
            self.assertIn('set sendmail_wait=0', args)
            self.assertEqual(call['filename'], code + '-AB.pdf')
            snapshot = Path(args[args.index('-a') + 1])
            self.assertNotIn(snapshot, self.pdfs)
            self.assertFalse(snapshot.exists())
            expected = next(row.attachment.sha256 for row in self.rendered().messages if row.contact.student_code == code)
            self.assertEqual(call['sha256'], expected)
        self.assertIn('Mārtiņš', calls[0]['body'])
        self.assertEqual([row['event'] for row in self.events()], ['attempt', 'submitted', 'attempt', 'submitted'])
        self.assertEqual(self.log.stat().st_mode & 0o777, 0o600)
        for path, content in originals.items():
            self.assertEqual(path.read_bytes(), content)

    def test_repeat_run_skips_submitted_messages_and_preview_shows_status(self):
        first = self.run_mail('--send')
        self.assertEqual(first.returncode, 0, first.stderr)
        before = self.log.read_bytes()
        result = self.run_mail('--send')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.recorded_calls()), 2)
        self.assertEqual(self.log.read_bytes(), before)
        preview = self.run_mail()
        rows = list(csv.DictReader(io.StringIO(preview.stdout)))
        self.assertEqual([row['status'] for row in rows], ['submitted', 'submitted'])
        self.assertEqual(self.log.read_bytes(), before)

    def test_failed_messages_are_retried_while_successes_are_skipped(self):
        env = dict(self.env, FAKE_MUTT_FAIL='first@example.org')
        first = self.run_mail('--send', env=env)
        self.assertEqual(first.returncode, 1)
        self.assertEqual([row['event'] for row in self.events()], ['attempt', 'failed', 'attempt', 'submitted'])
        second = self.run_mail('--send')
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual([row['args'][-1] for row in self.recorded_calls()],
                         ['first@example.org', 'second@example.org', 'first@example.org'])

    def test_changed_message_or_recipient_needs_explicit_resend(self):
        self.assertEqual(self.run_mail('--send').returncode, 0)
        self.contacts.write_text(self.contacts.read_text().replace('first@example.org', 'new@example.org'))
        self.body.write_text('Updated message for {given_name}.\n')
        result = self.run_mail('--send')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.recorded_calls()), 2)
        self.assertIn('recipient/message changed', result.stderr)
        result = self.run_mail('--send', '--resend', '--only', '0001')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.recorded_calls()), 3)
        self.assertEqual(self.recorded_calls()[-1]['args'][-1], 'new@example.org')

    def test_failed_resend_does_not_erase_an_earlier_success(self):
        self.assertEqual(self.run_mail('--send').returncode, 0)
        env = dict(self.env, FAKE_MUTT_FAIL='first@example.org')
        self.assertEqual(self.run_mail('--send', '--resend', '--only', '0001', env=env).returncode, 1)
        self.assertEqual(self.run_mail('--send').returncode, 0)
        self.assertEqual(len(self.recorded_calls()), 3)

    def test_shared_address_still_gets_separate_student_messages(self):
        self.contacts.write_text(self.contacts.read_text().replace('second@example.org', 'first@example.org'))
        result = self.run_mail('--send')
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.recorded_calls()
        self.assertEqual([call['args'][-1] for call in calls], ['first@example.org'] * 2)
        self.assertEqual([call['filename'] for call in calls], ['0001-AB.pdf', '9001-AB.pdf'])
        self.assertIn('Shared email address', result.stderr)

    def test_execution_errors_are_logged_as_failed_and_can_be_retried(self):
        with patch.dict(os.environ, self.env):
            with patch.object(delivery.subprocess, 'run', side_effect=FileNotFoundError('simulated missing executable')):
                summary = delivery.submit_messages(self.rendered().messages, self.log)
        self.assertEqual(summary.failed, 2)
        self.assertFalse(self.calls.exists())
        self.assertEqual([row['event'] for row in self.events()], ['attempt', 'failed', 'attempt', 'failed'])
        result = self.run_mail('--send')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.recorded_calls()), 2)

    def test_timeouts_and_signal_termination_are_uncertain_and_stop_batch(self):
        for option in ('FAKE_MUTT_SLEEP', 'FAKE_MUTT_SIGNAL'):
            with self.subTest(option=option):
                self.log.unlink(missing_ok=True)
                self.calls.unlink(missing_ok=True)
                result = self.run_mail('--send', '--timeout', '0.2', env=dict(self.env, **{option: '1'}))
                self.assertEqual(result.returncode, 1)
                self.assertIn('uncertain', result.stderr)
                self.assertEqual([row['event'] for row in self.events()], ['attempt', 'uncertain'])
                count = len(self.recorded_calls())
                result = self.run_mail('--send')
                self.assertEqual(result.returncode, 1)
                self.assertIn('Uncertain previous outcomes', result.stderr)
                self.assertEqual(len(self.recorded_calls()), count)
                # Other students can be selected without retrying the uncertain one.
                self.assertEqual(self.run_mail('--send', '--only', '9001').returncode, 0)
                self.assertEqual(self.run_mail('--send', '--resend', '--only', '0001').returncode, 0)

    def test_keyboard_interrupt_is_recorded_as_uncertain(self):
        with patch.dict(os.environ, self.env):
            with patch.object(delivery.subprocess, 'run', side_effect=KeyboardInterrupt):
                with self.assertRaisesRegex(delivery.MailingError, 'interrupted'):
                    delivery.submit_messages(self.rendered().messages, self.log)
        self.assertEqual([row['event'] for row in self.events()], ['attempt', 'uncertain'])
        self.assertFalse(self.calls.exists())

    def test_log_failure_after_submission_leaves_attempt_pending_and_blocks_retry(self):
        original = delivery.append_record

        def fail_result(stream, history, record):
            if record['event'] == 'submitted':
                raise OSError('simulated log write failure')
            return original(stream, history, record)

        with patch.dict(os.environ, self.env):
            with patch.object(delivery, 'append_record', side_effect=fail_result):
                with self.assertRaisesRegex(OSError, 'log write failure'):
                    delivery.submit_messages(self.rendered().messages, self.log)
        self.assertEqual(len(self.recorded_calls()), 1)
        self.assertEqual([row['event'] for row in self.events()], ['attempt'])
        retry = self.run_mail('--send')
        self.assertEqual(retry.returncode, 1)
        self.assertIn('Uncertain', retry.stderr)
        self.assertEqual(len(self.recorded_calls()), 1)

    def test_log_failure_before_start_prevents_mutt_invocation(self):
        with patch.dict(os.environ, self.env):
            with patch.object(delivery, 'append_record', side_effect=OSError('simulated log failure')):
                with self.assertRaises(OSError):
                    delivery.submit_messages(self.rendered().messages, self.log)
        self.assertFalse(self.calls.exists())

    def test_concurrent_runs_cannot_use_the_same_log(self):
        with delivery.open_delivery_log(self.log):
            result = self.run_mail('--send')
            self.assertEqual(result.returncode, 1)
            self.assertIn('in use', result.stderr)
            result = self.run_mail()
            self.assertEqual(result.returncode, 1)
            self.assertIn('in use', result.stderr)
        self.assertFalse(self.calls.exists())

    def test_malformed_or_truncated_logs_are_never_silently_retried(self):
        self.log.parent.mkdir()
        for contents in ('not json\n', '{"event":"attempt"}\n', '{"version":1}',
                         '{"version":2,"event":"attempt"}\n'):
            with self.subTest(contents=contents):
                self.log.write_text(contents)
                result = self.run_mail('--send')
                self.assertEqual(result.returncode, 1)
                self.assertIn('Delivery log', result.stderr)
                self.assertNotIn('Traceback', result.stderr)
                self.assertEqual(self.log.read_text(), contents)
                self.assertFalse(self.calls.exists())

    def test_template_errors_block_all_submissions_before_log_creation(self):
        for text in ('Dear {unknown}', '{given_name.__class__}', '{student_code!r}',
                     '{student_code:>8}', 'unmatched {', '\0invalid', '   '):
            with self.subTest(text=text):
                self.body.write_text(text)
                result = self.run_mail('--send')
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
                self.assertFalse(self.log.exists())
                self.assertFalse(self.calls.exists())

    def test_subject_controls_and_shell_metacharacters(self):
        self.subject = 'Bad\nBcc: other@example.org'
        self.assertEqual(self.run_mail('--send').returncode, 1)
        self.assertFalse(self.calls.exists())
        sentinel = self.directory / 'must-not-exist'
        self.subject = f'Hello $(touch {sentinel}); {{student_code}}'
        result = self.run_mail('--send', '--only', '0001')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(sentinel.exists())
        self.assertIn('$(touch', self.recorded_calls()[0]['args'][self.recorded_calls()[0]['args'].index('-s') + 1])

    def test_invalid_options_and_selection_do_not_invoke_mutt(self):
        for options in (('--send', '--only', '9999'), ('--send', '--only', '0001', '0001'),
                        ('--send', '--timeout', '0'), ('--send', '--timeout', 'nan')):
            with self.subTest(options=options):
                result = self.run_mail(*options)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.calls.exists())
        result = self.run_mail('--send', templates=False)
        self.assertEqual(result.returncode, 2)

    def test_attachment_change_during_batch_never_changes_the_snapshot_sent(self):
        expected = self.rendered().messages[0].attachment.sha256
        result = self.run_mail('--send', env=dict(self.env, FAKE_MUTT_MUTATE=str(self.pdfs[0])))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.recorded_calls()[0]['sha256'], expected)

    def test_later_attachment_changed_during_batch_is_not_submitted(self):
        result = self.run_mail('--send', env=dict(self.env, FAKE_MUTT_MUTATE=str(self.pdfs[1])))
        self.assertEqual(result.returncode, 1)
        self.assertIn('PDF changed before submission', result.stderr)
        self.assertEqual(len(self.recorded_calls()), 1)
        self.assertEqual([row['event'] for row in self.events()], ['attempt', 'submitted'])


if __name__ == '__main__':
    unittest.main()
