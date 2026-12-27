import logging
import smtplib
from email.message import EmailMessage

from app.settings import Settings

log = logging.getLogger("tacticlens.mail")


def send_link(settings: Settings, to: str, subject: str, text: str, link: str) -> None:
    """Runs after the answer was sent. A failure is logged; the user can ask for a new link."""
    if not settings.smtp_host:
        if settings.log_email_links:
            log.warning("E-mail to %s (%s): %s", to, subject, link)
        else:
            log.error("E-mail not sent (%s): SMTP_HOST is not set", subject)
        return
    message = EmailMessage()
    message["From"] = settings.smtp_from or settings.smtp_user
    message["To"] = to
    message["Subject"] = subject
    message.set_content(f"{text}\n\n{link}\n")
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as server:
            server.starttls()
            if settings.smtp_user:
                server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(message)
    except (OSError, smtplib.SMTPException):
        log.exception("E-mail not sent (%s)", subject)
