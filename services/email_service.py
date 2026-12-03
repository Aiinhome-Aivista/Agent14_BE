import os
import smtplib
from email.message import EmailMessage
from utils.logger import get_logger

log = get_logger("email_service")

def send_escalation_email(to_email: str, engineer_name: str, ticket_ref: str, issue: str, escalation_level: int, previous_engineer_name: str = None) -> bool:
    """
    Sends an escalation email to the specified engineer.
    """
    smtp_server = os.getenv("SMTP_SERVER", "smtp.gmail.com")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_email = os.getenv("SMTP_EMAIL")
    smtp_password = os.getenv("SMTP_PASSWORD")
    alert_from = os.getenv("ALERT_FROM_EMAIL", smtp_email)

    if not all([smtp_server, smtp_email, smtp_password]):
        log.error("Missing SMTP credentials in environment variables.")
        return False

    msg = EmailMessage()
    msg['Subject'] = f"Ticket Escalated: {ticket_ref}"
    msg['From'] = alert_from
    msg['To'] = to_email

    body = []
    if escalation_level > 1 and previous_engineer_name:
        body.append(f"Mail has been sent to the {previous_engineer_name} but the issue is still not resolved.")
        body.append("")

    body.append(f"Dear {engineer_name},")
    body.append("")
    body.append(f"Ticket {ticket_ref} requires your attention.")
    body.append(f"Issue: {issue}")
    body.append("")
    body.append("Please log in to APEA to resolve this issue.")

    msg.set_content("\n".join(body))

    try:
        with smtplib.SMTP(smtp_server, smtp_port) as server:
            server.starttls()
            server.login(smtp_email, smtp_password)
            server.send_message(msg)
        log.info(f"Escalation email sent to {to_email} for ticket {ticket_ref}")
        return True
    except Exception as e:
        log.error(f"Failed to send escalation email to {to_email}: {e}")
        return False
