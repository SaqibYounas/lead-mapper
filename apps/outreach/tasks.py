"""
What runs unattended, as plain functions.

There is no Celery here and no Redis. Background work in this project is a management
command on a timer -- cron, a systemd timer, Task Scheduler -- or a daemon thread in the
web process for the supervised `--loop` shapes. That is a deliberate choice: the jobs are
minutes apart, not milliseconds, and a broker is a second thing to run, monitor and
restart for no benefit at this size.

What that choice cost, until this module existed, was a clean way to *call* a job.
Each one lived inside a `BaseCommand`, so the automation runner reached a follow-up by
instantiating a command class and calling an underscore method on it. This module is the
fix: one place that names the three unattended jobs, each a function with a structured
return, callable from a command, from a thread, or from a test without a terminal
anywhere in the picture.

    prepare_followups   every 15 minutes -- draft what is due, send nothing
    run_audits          every few minutes -- work the submitted-URL queue
    check_replies       every 15 minutes -- read the mailbox for replies and bounces

Each one holds no business logic of its own. They select the work, call the service that
knows what to do with it, and hand back what happened; the deciding is one layer down in
`services/`, where it can be tested without pretending to be a background run.

**Nothing here sends an email that a person has not approved.** `prepare_followups`
writes drafts and stops. `run_audits` produces a report and a draft and stops. The only
sending job is a campaign the person configured and started, and that one lives in
`services/automation/runner.py` behind its own set of refusals.
"""

from __future__ import annotations

import logging

from apps.outreach.services import followups as followup_service
from apps.outreach.services import websiteaudit

log = logging.getLogger(__name__)


def prepare_followups(*, owner=None, limit: int = 100,
                      dry_run: bool = False) -> list[followup_service.Outcome]:
    """Draft every follow-up whose window has opened. Send none of them.

    With no `owner`, every account that has ever sent something -- the rest cannot have
    a follow-up due. Returns one `Outcome` per lead considered, so the caller can print
    them, log them, or count them with `followups.counts`.

    Bounded by `limit` per owner on purpose: a backlog is worked through over several
    runs rather than one run that holds a connection open for an hour.
    """
    owners = [owner] if owner is not None else followup_service.owners_with_history()
    outcomes: list[followup_service.Outcome] = []
    for account in owners:
        for lead in followup_service.due_leads(account, limit):
            outcomes.append(
                followup_service.prepare_one(account, lead, dry_run=dry_run))
    return outcomes


def run_audits(*, owner=None, limit: int = 5):
    """Work the website-audit queue: crawl, analyse, draft, stop.

    One line, because the queue logic is already a service and wrapping it in anything
    more would be decoration. It is here so that "what runs in the background" is one
    file to read rather than three command modules to notice.

    The submitted-URL workflow never sends by itself, whoever asks. The job leaves a
    finished report and an unsent draft, and a person decides whether it goes.
    """
    return websiteaudit.run_pending(owner=owner, limit=limit)


def check_replies(*, owner, password: str, days: int = 14):
    """Read the mailbox and mark the leads who answered.

    Read-only against IMAP. It matters because it is what stops a follow-up going to
    somebody who has already replied, or to an address that bounced.

    The password is a parameter rather than something this function reads from the
    environment: a job that fetches its own credentials is a job that cannot be called
    with a different mailbox, and the caller already knows which one it means. Raises
    `inbox.InboxError` if the mailbox cannot be opened.
    """
    from apps.outreach.mail import inbox

    return inbox.check(password=password, owner=owner, days=days)
