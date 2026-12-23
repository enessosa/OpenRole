"""Email notifier: one plain text email per user and run, sent via SMTP."""

import logging
import smtplib
import ssl
from collections.abc import Callable
from email.message import EmailMessage

from openrole.config import Settings, User
from openrole.notifiers.base import Match

log = logging.getLogger(__name__)


def build_message(user: User, matches: list[Match], sender: str) -> EmailMessage:
    """Subject and body as in the email format of docs/phases/2. Specification.md."""
    count = len(matches)
    message = EmailMessage()
    message["Subject"] = f"OpenRole: {count} new role(s)"
    message["From"] = sender
    message["To"] = user.email
    blocks = [f"{m.company}\n{m.title}\n{m.url}" for m in matches]
    message.set_content(f"OpenRole: Found {count} new role(s):\n\n" + "\n\n".join(blocks) + "\n")
    return message


def connect(settings: Settings) -> smtplib.SMTP:
    """Open an SMTP connection as configured (STARTTLS, SSL or plain) and log in.

    With STARTTLS and SSL the server needs a trusted certificate for `smtp_host`; smtplib
    itself would accept any certificate.
    """
    if not settings.smtp_host:
        raise RuntimeError("SMTP_HOST is not set")
    if settings.smtp_security == "ssl":
        smtp: smtplib.SMTP = smtplib.SMTP_SSL(
            settings.smtp_host,
            settings.smtp_port,
            timeout=30,
            context=ssl.create_default_context(),
        )
    else:
        smtp = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30)
        if settings.smtp_security == "starttls":
            smtp.starttls(context=ssl.create_default_context())
    if settings.smtp_user and settings.smtp_password:
        smtp.login(settings.smtp_user, settings.smtp_password.get_secret_value())
    return smtp


class EmailNotifier:
    def __init__(
        self, settings: Settings, connect: Callable[[Settings], smtplib.SMTP] = connect
    ) -> None:
        self.settings = settings
        self.connect = connect

    def send(self, user: User, matches: list[Match]) -> None:
        sender = self.settings.smtp_from or self.settings.smtp_user
        if not sender:
            raise RuntimeError("SMTP_FROM is not set")
        message = build_message(user, matches, sender)
        log.info("email to %s created with %d role(s)", user.id, len(matches))
        with self.connect(self.settings) as smtp:
            smtp.send_message(message)
        log.info("email to %s sent", user.id)
