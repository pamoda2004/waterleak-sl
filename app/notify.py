"""Status notifications to citizens (FR-16, Could-have).

* Email: sent for real if SMTP settings are given (SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_FROM).
* SMS: needs a paid SMS gateway, so SMS messages are only saved in the `notifications` table
  (the "outbox"), which the admin can see. A gateway can be plugged into send_sms() later.
"""
import os
import smtplib
from email.message import EmailMessage

from .auth import now


def send_email(to, subject, body):
    host = os.environ.get("SMTP_HOST")
    if not host:
        return False
    msg = EmailMessage()
    msg["From"] = os.environ.get("SMTP_FROM", os.environ.get("SMTP_USER", "waterleak@example.com"))
    msg["To"], msg["Subject"] = to, subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", 587)), timeout=10) as s:
            s.starttls()
            if os.environ.get("SMTP_USER"):
                s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
            s.send_message(msg)
        return True
    except Exception:
        return False


def send_sms(phone, text):
    return False  # no SMS gateway in the pilot - message stays in the outbox


def notify_reporters(db, incident, status):
    """Tell everyone who reported this incident (and left contact details) about the new status."""
    text = f"WaterLeak SL: your report {incident['tracking_id']} is now '{status}'."
    # Every different phone number / email that was given for this incident
    contacts = set()
    for report in db.all("SELECT contact FROM reports WHERE incident_id = ?", (incident["id"],)):
        if report["contact"]:
            contacts.add(report["contact"])
    for contact in contacts:
        if "@" in contact:
            channel, sent = "email", send_email(contact, "Leak report update", text)
        else:
            channel, sent = "sms", send_sms(contact, text)
        db.run("INSERT INTO notifications(incident_id, contact, channel, message, sent, created_at) "
               "VALUES(?,?,?,?,?,?)", (incident["id"], contact, channel, text, int(sent), now()))
