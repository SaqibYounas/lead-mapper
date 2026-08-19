"""
The email has to read like a consultant wrote it after actually looking.

The failure mode is not a wrong fact — the evidence rules handle that. It is an
email that is *correct and unsendable*: "I recently conducted a comprehensive
analysis of your digital ecosystem and identified opportunities to unlock your
online potential." Every claim in it could be true and no business owner would
reply.

So the style rules are checked in code as well as asked for in the prompt. The list
is long enough that a model drifts back into consultant-speak on its own, and a
draft that has drifted is worth one rewrite.

**This suite was rewritten when the brief changed.** It previously enforced a
90–150 word email that offered to send a write-up and was forbidden from suggesting
a call. The current brief asks for a 250–500 word consultative note ending in a
15-minute call, so the bounds and the CTA rules here are the opposite of what they
were, on instruction. The honesty rules did not change, and the last test in this
file is there to prove the rewrite did not loosen them.
"""

from __future__ import annotations

from unittest import mock

from django.test import TestCase

from apps import ai
from apps.ai.base import Finding, GeneratedEmail
from apps.core.testing import EMAIL_BODY, SignedIn
from apps.outreach.mail import compose, transport
from apps.outreach.models import EmailDraft
from apps.outreach.services import pipeline as runner
from apps.outreach.tests.factories import make_campaign, make_draft

GOOD_SUBJECT = "A few things I noticed on your website"


def email(body=EMAIL_BODY, subject=GOOD_SUBJECT,
          observation="no obvious way to get in touch from the homepage",
          used=("AUD-001",)) -> GeneratedEmail:
    return GeneratedEmail(subject, body, observation, list(used))


def finding(issue="No obvious way to get in touch from the homepage",
            finding_id="AUD-001") -> Finding:
    row = Finding(issue, "cta_count=0 on the homepage",
                  "A visitor ready to enquire has to go looking",
                  "Add a phone link and an enquiry button above the fold",
                  "calls to action", "high", "",
                  "Could make it easier for people to get in touch.")
    row.finding_id = finding_id
    return row


class GoodDraftTests(TestCase):
    def test_a_draft_that_follows_the_brief_passes_every_check(self):
        self.assertEqual(ai.style_problem(email()), "")
        self.assertEqual(ai.draft_problem(email(), [finding()]), "")

    def test_it_lands_inside_the_word_budget(self):
        """250-500, and nearer 300 than 500."""
        count = len(EMAIL_BODY.split())

        self.assertGreaterEqual(count, ai.EMAIL_MIN_WORDS)
        self.assertLessEqual(count, ai.EMAIL_MAX_WORDS)
        self.assertLess(count, 400)

    def test_the_reply_line_still_fits_after_it(self):
        delivered = len(EMAIL_BODY.split()) + len(compose.REPLY_LINE.split())

        self.assertLess(delivered, 600)


class BannedWordingTests(TestCase):
    """The phrases that give a mass-sent or machine-written email away."""

    def _with(self, sentence: str) -> GeneratedEmail:
        """The good body with one sentence spliced into it."""
        return email(body=EMAIL_BODY.replace(
            "I had a look through your website this week.",
            f"I had a look through your website this week. {sentence}"))

    def test_the_template_openings_are_caught(self):
        for opener in ("I hope this email finds you well.",
                       "Hope you're doing well.",
                       "I wanted to reach out about your site.",
                       "I came across your website last week.",
                       "Dear business owner,",
                       "To whom it may concern,"):
            with self.subTest(opener=opener):
                self.assertIn("mass-sent",
                              ai.style_problem(self._with(opener)))

    def test_the_consultant_speak_from_section_nine_is_caught(self):
        for phrase in ("Your digital ecosystem needs work.",
                       "This could strengthen your digital presence.",
                       "We can unlock your online potential.",
                       "I recently conducted a comprehensive analysis.",
                       "This is a holistic approach to growth.",
                       "Time for a digital transformation.",
                       "Here is the potential business benefit.",
                       "This creates a seamless digital experience.",
                       "It will drive meaningful results."):
            with self.subTest(phrase=phrase[:34]):
                self.assertIn("mass-sent",
                              ai.style_problem(self._with(phrase)))

    def test_the_corporate_filler_is_caught(self):
        for word in ("leverage", "optimize", "enhance", "utilise",
                     "comprehensive", "maximise", "elevate", "seamless",
                     "robust"):
            with self.subTest(word=word):
                self.assertIn("mass-sent", ai.style_problem(
                    self._with(f"We could {word} the pages for you.")))

    def test_inflections_are_caught_not_only_the_base_word(self):
        """"optimized" is the form a model actually writes."""
        for word in ("optimized", "optimising", "leveraging", "enhanced",
                     "maximising", "streamlined"):
            with self.subTest(word=word):
                self.assertIn("mass-sent", ai.style_problem(
                    self._with(f"The pages could be {word} further.")))

    def test_saying_a_machine_wrote_it_is_caught(self):
        for phrase in ("I used AI to review the site.",
                       "Our automated scan found this.",
                       "Our system checked your website.",
                       "This was generated by our tool.",
                       "Our crawler read four pages."):
            with self.subTest(phrase=phrase):
                self.assertIn("mass-sent",
                              ai.style_problem(self._with(phrase)))

    def test_a_trade_word_that_looks_like_filler_is_allowed(self):
        """These leads are local businesses; their own trade words turn up.

        A lift company's "elevator servicing" and a locksmith's "unlocking
        service" are not corporate filler, and rewriting a draft for using one
        would be the check getting in the way.
        """
        for sentence in ("Your elevator servicing page has no pricing on it.",
                         "Your unlocking service page has no phone number."):
            with self.subTest(sentence=sentence[:30]):
                self.assertEqual(ai.style_problem(self._with(sentence)), "")

    def test_ordinary_words_containing_ai_are_not_caught(self):
        """Word boundaries: "email", "detail", "said", "available", "maintain"."""
        sentence = ("I said I would email the detail, and the notes are "
                    "available whenever you want to maintain the site.")

        self.assertEqual(ai.style_problem(self._with(sentence)), "")

    def test_the_subject_line_is_checked_too(self):
        problem = ai.style_problem(
            email(subject="Unlock your website's potential"))

        self.assertIn("mass-sent", problem)

    def test_the_subject_lines_the_brief_prefers_pass(self):
        for subject in ("A few things I noticed on Bella Cucina's website",
                        "Quick website feedback for Bella Cucina",
                        "Had a look at your website",
                        "Website feedback — Bella Cucina"):
            with self.subTest(subject=subject):
                self.assertEqual(ai.style_problem(email(subject=subject)), "")


class CallToActionTests(TestCase):
    """The CTA the brief asks for is allowed; the hard sell is not.

    This is the rule that reversed. The previous brief banned call-based CTAs and
    asked for "shall I send it over"; section 18 of the current one asks for a
    15-minute call. What did not reverse is the pressure: no deadlines, no
    discounts, no "book now".
    """

    def test_the_fifteen_minute_call_is_allowed(self):
        self.assertIn("15-minute call", EMAIL_BODY)
        self.assertEqual(ai.style_problem(email()), "")

    def test_the_hard_sell_closes_are_still_caught(self):
        for close in ("Book your free consultation today.",
                      "Act now before this offer ends.",
                      "Limited time only.",
                      "Book a call now."):
            with self.subTest(close=close):
                body = EMAIL_BODY.replace(
                    "Would you be open to a short call this week?", close)
                self.assertIn("mass-sent", ai.style_problem(email(body=body)))

    def test_the_alternative_soft_closes_are_allowed(self):
        for close in ("If you'd like, I can walk you through the specific "
                      "points I found and what I'd recommend changing.",
                      "Happy to show you the areas I noticed if you'd like to "
                      "take a look."):
            with self.subTest(close=close[:34]):
                body = EMAIL_BODY.replace(
                    "Would you be open to a short call this week?", close)
                self.assertEqual(ai.style_problem(email(body=body)), "")


class ToneTests(TestCase):
    def test_flattery_is_caught(self):
        """Nobody who only read a website can call it beautiful and mean it."""
        for word in ("beautiful", "gorgeous", "stunning", "impressive"):
            with self.subTest(word=word):
                body = EMAIL_BODY.replace("your website this week",
                                          f"your {word} website this week")
                self.assertIn("flattery", ai.style_problem(email(body=body)))

    def test_pretending_to_be_a_fan_is_caught(self):
        body = EMAIL_BODY.replace("Hi there,",
                                  "Hi there,\n\nBig fan of what you do.")

        self.assertIn("flattery", ai.style_problem(email(body=body)))

    def test_shouting_is_caught(self):
        body = EMAIL_BODY.replace("no obvious way", "NO obvious WAY")

        self.assertIn("capitals", ai.style_problem(email(body=body)))

    def test_an_acronym_a_business_writes_itself_is_allowed(self):
        for acronym in ("VAT", "FAQ", "GDPR", "CEO"):
            with self.subTest(acronym=acronym):
                body = EMAIL_BODY.replace(
                    "no phone number on it",
                    f"no phone number and no {acronym} details on it")
                self.assertEqual(ai.style_problem(email(body=body)), "")

    def test_an_exclamation_mark_is_caught(self):
        body = EMAIL_BODY.replace("gives up.", "gives up!")

        self.assertIn("exclamation", ai.style_problem(email(body=body)))

    def test_a_long_email_is_caught(self):
        body = EMAIL_BODY + " " + (
            "There is also no booking link on the contact page, which could "
            "make it harder for someone to reach you. " * 20)

        self.assertIn("words", ai.style_problem(email(body=body)))

    def test_a_short_email_is_now_a_defect(self):
        """The floor came back with the longer brief.

        The email has to carry two or three findings *and* explain why each
        matters. 120 words cannot, so a short draft means the explanations were
        skipped -- which is the whole value of this email.
        """
        short = ("Hi there,\n\nI had a look at your site and there's no booking "
                 "link on the homepage. Happy to talk it through.\n\nSam")

        problem = ai.style_problem(email(body=short))

        self.assertIn("not enough to explain", problem)


class CombinedVerdictTests(TestCase):
    """One note, so a draft with several problems costs one rewrite, not three."""

    def test_every_problem_is_reported_together(self):
        bad = ("Hi there,\n\nI noticed some issues with your website that we "
               "could help you optimize.\n\nBook a call now.\n\nSam")

        problem = ai.draft_problem(email(body=bad), [finding()])

        self.assertIn("tells the reader nothing", problem)   # vague
        self.assertIn("mass-sent", problem)                  # corporate

    def test_an_untraceable_claim_is_reported(self):
        problem = ai.draft_problem(
            email(used=["AUD-404", "The colour scheme feels dated"]),
            [finding()])

        self.assertIn("does not match any verified finding", problem)

    def test_a_good_draft_produces_no_note(self):
        self.assertEqual(ai.draft_problem(email(), [finding()]), "")


class RewriteTests(SignedIn):
    """The checks have to reach the pipeline, not just exist."""

    def setUp(self):
        self.campaign = make_campaign()
        self.draft = make_draft(
            self.campaign, subject="", body="",
            status=EmailDraft.Status.ANALYSED,
            pages_read=[{"url": "https://bella.example/", "kind": "home",
                         "facts": {"cta_count": 0, "platform": "WordPress",
                                   "load_ms": 900, "viewport_meta": True}}],
            findings=[finding().as_dict()])

    def test_a_corporate_draft_is_rewritten_once(self):
        corporate = email(body=EMAIL_BODY.replace(
            "I had a look through your website this week.",
            "I hope this email finds you well. I conducted a comprehensive "
            "analysis of your digital ecosystem."))

        with mock.patch.object(ai, "generate",
                               side_effect=[corporate, email()]) as gen:
            written = runner.generate_draft(self.draft, self.campaign)

        self.draft.refresh_from_db()
        self.assertTrue(written)
        self.assertEqual(gen.call_count, 2)
        self.assertIn("mass-sent", gen.call_args.kwargs["retry_hint"])
        self.assertEqual(self.draft.body, EMAIL_BODY)

    def test_a_good_draft_is_written_once(self):
        with mock.patch.object(ai, "generate", return_value=email()) as gen:
            runner.generate_draft(self.draft, self.campaign)

        self.assertEqual(gen.call_count, 1)

    def test_a_draft_that_stays_wrong_is_still_saved_for_review(self):
        """Two attempts, then a person reads it. Better than sending nothing."""
        bad = email(body=EMAIL_BODY.replace(
            "I had a look through your website this week.",
            "We can optimize your digital presence."))

        with mock.patch.object(ai, "generate", side_effect=[bad, bad]) as gen:
            written = runner.generate_draft(self.draft, self.campaign)

        self.draft.refresh_from_db()
        self.assertTrue(written)
        self.assertEqual(gen.call_count, 2)
        self.assertEqual(self.draft.status, EmailDraft.Status.GENERATED)


class PromptRulesTests(TestCase):
    """The rules the brief spells out, present in the prompt that enforces them."""

    def setUp(self):
        self.flat = " ".join(ai.SYSTEM.split())

    def test_the_banned_phrases_are_named_in_the_prompt(self):
        for phrase in ("I hope this message finds you well",
                       "I wanted to reach out", "I came across your website",
                       "leverage", "optimize", "comprehensive", "elevate"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.flat)

    def test_the_prompt_forbids_mentioning_how_the_email_was_written(self):
        self.assertIn('never use the words "AI"', self.flat)
        self.assertIn("never mention how the email was written",
                      self.flat.lower())

    def test_the_prompt_asks_for_the_consultative_structure(self):
        for rule in ("as a customer, and for the business, search and technical",
                     "strongest first",
                     "one honest summary sentence"):
            with self.subTest(rule=rule[:34]):
                self.assertIn(rule, self.flat)

    def test_the_prompt_forbids_audit_report_labels(self):
        self.assertIn('Do not label them "Issue" and "Impact"', self.flat)

    def test_the_prompt_asks_for_the_fifteen_minute_call(self):
        self.assertIn("quick 15-minute call", self.flat)
        self.assertIn("Would you be open to a short call this week?", self.flat)

    def test_the_prompt_still_forbids_the_hard_sell(self):
        self.assertIn("book your free consultation today", self.flat)
        self.assertIn("no deadline, no discount", self.flat)

    def test_the_prompt_targets_the_longer_word_range(self):
        self.assertIn("250-500 words", self.flat)
        self.assertIn("closer to 300", self.flat)

    def test_the_prompt_forbids_recommending_a_newer_platform(self):
        """Section 13: WordPress that works is the right answer."""
        self.assertIn("never recommend replacing a platform", self.flat)
        self.assertIn("WordPress is the right answer", self.flat)

    def test_the_honesty_rules_survived_the_rewrite(self):
        """The style brief must not have loosened what may be claimed."""
        for rule in ("Never state anything you were not given",
                     "no problems beyond the supplied findings",
                     "ONE to THREE of the supplied findings",
                     "NEVER write a vague version of a finding"):
            with self.subTest(rule=rule[:34]):
                self.assertIn(rule, self.flat)
