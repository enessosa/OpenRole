import smtplib

import pytest

from openrole.config import Settings
from openrole.notifiers.base import Match
from openrole.notifiers.email import EmailNotifier, build_message

from .conftest import make_config

USER = make_config().users[0]
MATCHES = [
    Match("Acme", "Werkstudent Einkauf", "https://acme.example/1"),
    Match("Globex", "Werkstudent Logistik", "https://globex.example/2"),
]


def test_message_format() -> None:
    message = build_message(USER, MATCHES, "openrole@example.com")
    assert message["Subject"] == "OpenRole: 2 new role(s)"
    assert message["To"] == "a@example.com"
    assert message.get_content() == (
        "OpenRole: Found 2 new role(s):\n\n"
        "Acme\nWerkstudent Einkauf\nhttps://acme.example/1\n\n"
        "Globex\nWerkstudent Logistik\nhttps://globex.example/2\n"
    )


class FakeSMTP:
    sent: list = []

    def __enter__(self) -> FakeSMTP:
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def send_message(self, message: object) -> None:
        self.sent.append(message)


def test_notifier_sends_one_message() -> None:
    smtp = FakeSMTP()
    smtp.sent = []
    settings = Settings(_env_file=None, smtp_host="mail.example", smtp_from="o@example.com")
    EmailNotifier(settings, connect=lambda _settings: smtp).send(USER, MATCHES)  # type: ignore[arg-type,return-value]
    assert len(smtp.sent) == 1
    assert smtp.sent[0]["From"] == "o@example.com"


def test_missing_smtp_settings_raise() -> None:
    notifier = EmailNotifier(Settings(_env_file=None, smtp_host=None, smtp_from="o@example.com"))
    with pytest.raises(RuntimeError, match="SMTP_HOST"):
        notifier.send(USER, MATCHES)


def test_smtp_errors_reach_the_caller() -> None:
    def broken(_settings: Settings) -> smtplib.SMTP:
        raise smtplib.SMTPConnectError(421, "down")

    settings = Settings(_env_file=None, smtp_host="mail.example", smtp_from="o@example.com")
    with pytest.raises(smtplib.SMTPConnectError):
        EmailNotifier(settings, connect=broken).send(USER, MATCHES)
