import os, smtplib
from email.message import EmailMessage
from html import escape
from sqlalchemy.exc import IntegrityError
from models import db, Notification, Setting

def enabled(name):
    row = db.session.get(Setting, name)
    return (row.value if row else "1") == "1"

def deliver(n, to):
    try:
        if not to:
            raise ValueError("No parent email registered")
        m = EmailMessage()
        m["Subject"], m["To"] = n.subject, to
        m["From"] = os.environ["MAIL_FROM"]
        m.set_content(n.body)
        m.add_alternative('<div style="font-family:Arial;border-top:6px solid #1f4e79;padding:16px">'
                          + escape(n.body).replace("\n", "<br>") + "</div>", subtype="html")
        with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", 587)), timeout=15) as s:
            s.starttls()
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.send_message(m)
        n.status, n.error = "sent", None
    except Exception as e:
        n.status, n.error = "failed", str(e)[:300]
    db.session.commit()
    return n.status

def notify(student, kind, key, text):
    if not enabled("notifications") or (kind != "manual" and not enabled(kind)):
        return "disabled"
    n = Notification(student_id=student.id, kind=kind, key=key, subject="Student Attendance Notification",
        body=f"Dear {student.parent_name or 'Parent'},\n\n{text}\n\nPlease contact the institution "
             "for further information.\n\nRegards,\nSchool Administration.")
    db.session.add(n)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return "duplicate"
    return deliver(n, student.parent_email)
