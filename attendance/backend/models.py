from datetime import datetime, timezone
from flask_sqlalchemy import SQLAlchemy
db = SQLAlchemy()
C, S, I, F = db.Column, db.String, db.Integer, db.ForeignKey

class User(db.Model):
    id = C(I, primary_key=True)
    username = C(S(50), unique=True, nullable=False)
    password = C(S(255), nullable=False)
    role = C(S(10), nullable=False, default="teacher")

class Class(db.Model):
    id = C(I, primary_key=True)
    name = C(S(50), unique=True, nullable=False)

class Subject(db.Model):
    id = C(I, primary_key=True)
    name = C(S(80), nullable=False)
    class_id = C(I, F("class.id"), nullable=False)

class Student(db.Model):
    id = C(I, primary_key=True)
    roll_no = C(S(30), unique=True, nullable=False)
    name = C(S(80), nullable=False)
    class_id = C(I, F("class.id"), nullable=False)
    parent_name = C(S(80))
    parent_email = C(S(120))
    parent_phone = C(S(20))
    relation = C(S(30))
    faces = C(db.JSON, default=list)  # numbers only, no photos

class Attendance(db.Model):
    id = C(I, primary_key=True)
    student_id = C(I, F("student.id", ondelete="CASCADE"), nullable=False)
    subject_id = C(I, F("subject.id"), nullable=False)
    date = C(db.Date, nullable=False)
    status = C(S(10), nullable=False)
    __table_args__ = (db.UniqueConstraint("student_id", "subject_id", "date"),)

class Notification(db.Model):
    id = C(I, primary_key=True)
    student_id = C(I, F("student.id", ondelete="CASCADE"), nullable=False)
    kind = C(S(20), nullable=False)
    key = C(S(100), nullable=False)  # stops duplicate emails
    subject = C(S(200))
    body = C(db.Text)
    status = C(S(10), default="pending")
    error = C(S(300))
    created = C(db.DateTime, default=lambda: datetime.now(timezone.utc))
    __table_args__ = (db.UniqueConstraint("student_id", "kind", "key"),)

class Setting(db.Model):
    key = C(S(30), primary_key=True)
    value = C(S(30), nullable=False)
