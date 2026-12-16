"""Outgoing email for one-time codes.

If SMTP is configured in .env, codes are emailed. If it is not configured and the app is NOT
in production, the code is printed to the backend log instead, and the API reports
delivery="console" so the UI can say so. KATHAN never claims an email was sent when it was not.
"""

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr
from typing import Literal

from app.core.config import get_settings
from app.core.errors import ServiceUnavailable

Delivery = Literal["email", "console"]


def _message(to: str, name: str, code: str, purpose: str, minutes: int, case_number: str | None = None) -> EmailMessage:
    s = get_settings()
    action = {
        "signup": "create your KATHAN investigator account",
        "pw_reset": "choose a new KATHAN password",
        "login": "sign in to KATHAN",
        "case_del": f"move case {case_number} to Deleted cases",
        "case_wipe": f"PERMANENTLY delete case {case_number} and its evidence files",
    }[purpose]
    ignore = "If you did not request it, you can ignore this email."
    if case_number:
        ignore = "If you did not request it, do not share this code: someone may be using your KATHAN session."
    msg = EmailMessage()
    msg["Subject"] = f"{code} is your KATHAN verification code"
    msg["From"] = formataddr((s.smtp_from_name, s.email_sender))
    msg["To"] = to
    msg.set_content(
        f"Hello {name},\n\n"
        f"Use this code to {action}:\n\n    {code}\n\n"
        f"It expires in {minutes} minutes and can be used once.\n"
        f"{ignore}\n\n"
        "— KATHAN investigation support"
    )
    msg.add_alternative(
        f"""<div style="font-family:Inter,Segoe UI,Arial,sans-serif;color:#1d2327;max-width:460px">
  <p style="font-weight:700;letter-spacing:.16em;color:#0f766e;margin:0 0 24px">KATHAN</p>
  <p>Hello {name},</p>
  <p>Use this code to {action}:</p>
  <p style="font-size:30px;font-weight:700;letter-spacing:.3em;background:#e7f3f1;color:#0b5f58;
            padding:14px 18px;border-radius:10px;display:inline-block;margin:8px 0">{code}</p>
  <p style="color:#6b747b;font-size:13px">It expires in {minutes} minutes and can be used once.
     {ignore}</p>
</div>""",
        subtype="html",
    )
    return msg


def send_otp(to: str, name: str, code: str, purpose: str, case_number: str | None = None) -> Delivery:
    s = get_settings()
    if not s.email_configured:
        if s.is_production:
            raise ServiceUnavailable("Email delivery is not configured on this server (SMTP settings in .env).")
        # Development only: clearly labelled, never presented to the user as an email.
        print(f"[KATHAN DEV — EMAIL NOT CONFIGURED] {purpose} code for {to}: {code}", flush=True)
        return "console"

    msg = _message(to, name, code, purpose, s.otp_expiry_minutes, case_number)
    password = s.smtp_password.get_secret_value()
    try:
        if s.smtp_security == "ssl":
            with smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, context=ssl.create_default_context(), timeout=20) as smtp:
                smtp.login(s.smtp_username, password)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
                if s.smtp_security == "starttls":
                    smtp.starttls(context=ssl.create_default_context())
                smtp.login(s.smtp_username, password)
                smtp.send_message(msg)
    except smtplib.SMTPAuthenticationError as exc:
        raise ServiceUnavailable("The email server rejected KATHAN's login. Check SMTP_USERNAME and SMTP_PASSWORD.") from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise ServiceUnavailable(f"The verification email could not be sent ({type(exc).__name__}). Try again shortly.") from exc
    return "email"
