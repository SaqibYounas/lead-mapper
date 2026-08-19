"""
Building a message, and opening the connection that carries it.

The composition tests are pure -- no socket, no settings -- which is the point of
`mail/compose.py` being separate from `mail/transport.py`. `SendBlockTests` is the one
that matters most: the suite must not be able to open a real SMTP connection, because
real credentials live in `.env` and the line between a failing test and mail leaving
the building should not be a mock somebody forgot.
"""

from __future__ import annotations

import smtplib
from unittest import mock

from django.conf import settings
from django.test import override_settings

from apps.core.testing import SignedIn
from apps.outreach.mail import compose, providers, transport
from apps.outreach.models import EmailDraft
from apps.outreach.services import pipeline as runner

from .factories import make_campaign, make_draft


class MessageTests(SignedIn):
    def test_from_header_is_the_authenticated_address(self):
        message = compose.build_message(
            sender_name="Sam Rivers", sender_email="sam@agency.test",
            to_email="ciao@bella.example", subject="Hello", body="Body text",
        )

        self.assertEqual(message["From"], "Sam Rivers <sam@agency.test>")
        self.assertEqual(message["To"], "ciao@bella.example")
        self.assertEqual(message["Subject"], "Hello")
        self.assertIn("mailto:sam@agency.test", message["List-Unsubscribe"])
        self.assertTrue(message.get_content().startswith("Body text"))
class ReplyLineTests(SignedIn):
    """The standing reply invitation, added to every outgoing email."""

    def _build(self, body):
        return compose.build_message(
            sender_name="Sam Rivers", sender_email="sam@agency.test",
            to_email="ciao@bella.example", subject="Hello", body=body,
        ).get_content()

    def test_every_message_carries_it(self):
        content = self._build("Hi there,\n\nShort note.\n\nSam")

        self.assertIn(compose.REPLY_LINE, content)
        # Its own paragraph at the end, not glued to the sign-off.
        self.assertTrue(content.rstrip().endswith(compose.REPLY_LINE))
        self.assertIn("Sam\n\n" + compose.REPLY_LINE, content)

    def test_it_is_not_added_twice_when_the_body_already_has_it(self):
        body = f"Hi there,\n\n{compose.REPLY_LINE}\n\nSam"
        content = self._build(body)

        self.assertEqual(content.count(compose.REPLY_LINE), 1)
        # And it stays where the user put it.
        self.assertTrue(content.rstrip().endswith("Sam"))

    def test_a_re_wrapped_copy_still_counts_as_present(self):
        wrapped = compose.REPLY_LINE.replace(" and ", " and\n", 1)
        content = self._build(f"Hi there,\n\n{wrapped}\n\nSam")

        self.assertNotIn(f"\n\n{compose.REPLY_LINE}\n", content)

    def test_an_empty_body_still_gets_the_line(self):
        self.assertEqual(compose.with_reply_line(""), compose.REPLY_LINE + "\n")

    def test_it_survives_an_edited_draft(self):
        """Added at send time, so no edit or regeneration can drop it."""
        content = self._build("A hand-written replacement with no CTA at all.")

        self.assertIn(compose.REPLY_LINE, content)
class PasswordNormalisationTests(SignedIn):
    """Gmail shows app passwords spaced but expects them bare."""

    def test_a_spaced_gmail_app_password_is_de_spaced(self):
        self.assertEqual(
            providers.normalise_password("abcd efgh ijkl mnop"), "abcdefghijklmnop")

    def test_an_already_bare_app_password_is_unchanged(self):
        self.assertEqual(
            providers.normalise_password("abcdefghijklmnop"), "abcdefghijklmnop")

    def test_surrounding_whitespace_is_trimmed(self):
        self.assertEqual(providers.normalise_password("  secret  "), "secret")

    def test_a_normal_password_containing_a_space_is_left_alone(self):
        # Only the exact 4x4 app-password shape is de-spaced, so a real
        # passphrase keeps its spaces.
        self.assertEqual(
            providers.normalise_password("correct horse battery staple"),
            "correct horse battery staple",
        )

    def test_case_is_preserved(self):
        self.assertEqual(
            providers.normalise_password("ABCD efgh IJKL mnop"), "ABCDefghIJKLmnop")

    def test_the_session_normalises_what_it_is_given(self):
        session = transport.Session(
            providers.PROVIDERS["gmail"], "sam@agency.test", "abcd efgh ijkl mnop")

        self.assertEqual(session.password, "abcdefghijklmnop")

    def test_empty_stays_empty_and_is_refused(self):
        self.assertEqual(providers.normalise_password("   "), "")
        with self.assertRaises(transport.SendError):
            transport.Session(providers.PROVIDERS["gmail"], "sam@agency.test", "  ")
class SessionTests(SignedIn):
    def test_sender_address_must_match_the_login(self):
        with self.assertRaises(transport.SendError) as caught:
            transport.Session(
                providers.PROVIDERS["gmail"], "boss@bigcorp.test", "pw",
                username="sam@agency.test",
            )

        self.assertIn("spoofing", str(caught.exception))

    def test_matching_address_and_login_is_accepted(self):
        session = transport.Session(
            providers.PROVIDERS["gmail"], "Sam@Agency.test", "pw",
            username="sam@agency.test",
        )

        self.assertEqual(session.host, "smtp.gmail.com")
        self.assertEqual(session.port, 587)

    def test_missing_password_is_refused(self):
        with self.assertRaises(transport.SendError):
            transport.Session(providers.PROVIDERS["gmail"], "sam@agency.test", "")

    def test_custom_provider_needs_a_host(self):
        with self.assertRaises(transport.SendError):
            transport.Session(providers.PROVIDERS["custom"], "sam@agency.test", "pw")

    def test_custom_provider_accepts_an_explicit_host(self):
        session = transport.Session(
            providers.PROVIDERS["custom"], "sam@agency.test", "pw",
            host="mail.agency.test", port=465,
        )

        self.assertEqual((session.host, session.port), ("mail.agency.test", 465))

    def test_every_provider_has_a_delay_and_a_cap(self):
        for key, provider in providers.PROVIDERS.items():
            with self.subTest(provider=key):
                self.assertGreater(provider.delay, 0)
                self.assertGreater(provider.daily_cap, 0)
class SendBlockTests(SignedIn):
    """The suite must not be able to open a real SMTP connection."""

    def test_sending_is_blocked_while_running_tests(self):
        self.assertTrue(
            settings.OUTREACH_BLOCK_SEND,
            "OUTREACH_BLOCK_SEND must be on under `manage.py test` -- real "
            "credentials live in .env and a stray send would mail live people.",
        )

    def test_entering_a_session_refuses_to_connect(self):
        session = transport.Session(
            providers.PROVIDERS["gmail"], "sam@agency.test", "app-password")

        with self.assertRaises(transport.SendError) as caught:
            with session:
                pass

        self.assertIn("blocked", str(caught.exception).lower())

    def test_a_real_send_run_reports_the_block_instead_of_sending(self):
        campaign = make_campaign()
        make_draft(campaign, status=EmailDraft.Status.APPROVED)

        with mock.patch.object(runner.time, "sleep"):
            runner._send_all(campaign, "app-password", "", 0)

        campaign.refresh_from_db()
        self.assertEqual(campaign.counts()["sent"], 0)
        self.assertIn("blocked", campaign.error.lower())
        # The draft is untouched and still sendable for real later.
        self.assertEqual(campaign.counts()["approved"], 1)

    @override_settings(OUTREACH_BLOCK_SEND=False)
    def test_the_block_can_be_lifted_for_real_use(self):
        session = transport.Session(
            providers.PROVIDERS["custom"], "sam@agency.test", "pw",
            host="127.0.0.1", port=1,
        )

        # Not blocked any more, so it gets as far as a connection attempt --
        # which fails, because nothing is listening on that port.
        with self.assertRaises(transport.SendError) as caught:
            with session:
                pass

        self.assertIn("Could not connect", str(caught.exception))
