import io, os, time, uuid
from datetime import date, datetime
from functools import wraps
from zoneinfo import ZoneInfo
from dotenv import load_dotenv
from flask import Flask, request, jsonify, send_file, g, abort
from flask_cors import CORS
from itsdangerous import URLSafeTimedSerializer, BadSignature
from openpyxl import Workbook
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Table, Paragraph
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash, check_password_hash
load_dotenv()
import face
from mail import notify, deliver
from models import *

url = os.getenv("DATABASE_URL", "sqlite:///attendance.db")
for prefix in ("postgres://", "postgresql://"):
    if url.startswith(prefix):
        url = "postgresql+psycopg://" + url[len(prefix):]
app = Flask(__name__)
app.config.update(SQLALCHEMY_DATABASE_URI=url, MAX_CONTENT_LENGTH=3_000_000,
                  SQLALCHEMY_ENGINE_OPTIONS={"pool_pre_ping": True})
signer = URLSafeTimedSerializer(os.environ["SECRET_KEY"])
CORS(app, origins=os.getenv("FRONTEND_URL", "http://localhost:8000").split(","))
db.init_app(app)

@event.listens_for(Engine, "connect")
def sqlite_keys(conn, _):
    if url.startswith("sqlite"):
        conn.execute("PRAGMA foreign_keys=ON")

with app.app_context():
    db.create_all()
    if not User.query.first():
        db.session.add(User(username=os.environ["ADMIN_USER"], role="admin",
            password=generate_password_hash(os.environ["ADMIN_PASSWORD"])))
        db.session.commit()

def today():
    return datetime.now(ZoneInfo(os.getenv("TIMEZONE", "Asia/Kolkata"))).date()

def fail(msg, code=400):
    abort(app.make_response((jsonify(error=msg), code)))

def auth(*roles):
    def wrap(fn):
        @wraps(fn)
        def inner(*a, **k):
            try:
                uid = signer.loads(request.headers.get("Authorization", "")[7:], max_age=28800)
            except BadSignature:
                fail("Please log in again", 401)
            g.user = db.session.get(User, uid)
            if not g.user or (roles and g.user.role not in roles):
                fail("Not allowed", 403)
            return fn(*a, **k)
        return inner
    return wrap

tries = {}
@app.post("/api/login")
def login():
    d, ip = request.get_json(), request.remote_addr
    recent = [t for t in tries.get(ip, []) if time.time() - t < 300]
    if len(recent) >= 10:
        fail("Too many attempts. Wait 5 minutes.", 429)
    u = User.query.filter_by(username=d.get("username")).first()
    if not u or not check_password_hash(u.password, d.get("password", "")):
        tries[ip] = recent + [time.time()]
        fail("Wrong username or password", 401)
    return jsonify(token=signer.dumps(u.id), role=u.role)

KINDS = {"classes": (Class, ["name"]), "subjects": (Subject, ["name", "class_id"]),
    "students": (Student, ["roll_no", "name", "class_id", "parent_name", "parent_email", "parent_phone", "relation"]),
    "users": (User, ["username", "password", "role"])}

def show(o):
    d = {c.name: getattr(o, c.name) for c in o.__table__.columns if c.name not in ("password", "faces")}
    if isinstance(o, Student):
        d["face_count"] = len(o.faces or [])
    return d

def save(obj, fields):
    data = request.get_json()
    for f in fields:
        v = str(data.get(f, "")).strip()
        if f == "password":
            if v:
                if len(v) < 8: fail("Password needs 8+ characters")
                obj.password = generate_password_hash(v)
            elif not obj.password: fail("Password required")
            continue
        if not v and f in ("name", "class_id", "roll_no", "username"): fail(f + " is required")
        if f == "role" and v not in ("admin", "teacher"): fail("Role must be admin or teacher")
        if f == "parent_email" and v and "@" not in v: fail("Invalid email")
        setattr(obj, f, int(v) if f == "class_id" else v)
    db.session.add(obj)
    db.session.commit()
    return jsonify(show(obj))

@app.errorhandler(IntegrityError)
def clash(_):
    db.session.rollback()
    return jsonify(error="Duplicate value, or this record is still in use"), 400

@app.errorhandler(ValueError)
def bad(e):
    return jsonify(error=str(e)), 400

@app.route("/api/<any(classes,subjects,students,users):kind>", methods=["GET", "POST"])
@app.route("/api/<any(classes,subjects,students,users):kind>/<int:i>", methods=["PUT", "DELETE"])
@auth()
def crud(kind, i=None):
    model, fields = KINDS[kind]
    if (kind == "users" or request.method != "GET") and g.user.role != "admin": fail("Admins only", 403)
    if request.method == "GET": return jsonify([show(o) for o in model.query.order_by(model.id)])
    obj = db.get_or_404(model, i) if i else model()
    if request.method == "DELETE":
        if kind == "users" and obj.id == g.user.id: fail("You cannot delete yourself")
        db.session.delete(obj)
        db.session.commit()
        return jsonify(ok=True)
    return save(obj, fields)

@app.post("/api/students/<int:i>/face")
@auth("admin")
def add_face(i):
    s = db.get_or_404(Student, i)
    found = face.embeddings(request.get_json()["image"])
    if len(found) != 1: fail("Exactly one face must be visible")
    s.faces = ((s.faces or []) + [found[0].tolist()])[-5:]
    db.session.commit()
    return jsonify(count=len(s.faces))

@app.post("/api/recognize")
@auth()
def recognize():
    d = request.get_json()
    sub = db.get_or_404(Subject, int(d["subject_id"]))
    students = Student.query.filter_by(class_id=sub.class_id).all()
    names = []
    for v in face.embeddings(d["image"]):
        s = face.best_match(v, students)
        if not s:
            names.append("Unknown face")
            continue
        row = Attendance.query.filter_by(student_id=s.id, subject_id=sub.id, date=today()).first()
        if not row or row.status != "present":
            row = row or Attendance(student_id=s.id, subject_id=sub.id, date=today())
            row.status = "present"
            db.session.add(row)
            db.session.commit()
            notify(s, "present", f"{sub.id}:{today()}",
                   f"Your child {s.name}, Student ID {s.roll_no}, was marked PRESENT for {sub.name} on {today()}.")
        names.append(f"{s.name}: present")
    return jsonify(results=names)

@app.post("/api/mark-absent")
@auth()
def mark_absent():
    sub = db.get_or_404(Subject, int(request.get_json()["subject_id"]))
    out = []
    for s in Student.query.filter_by(class_id=sub.class_id):
        row = Attendance.query.filter_by(student_id=s.id, subject_id=sub.id, date=today()).first()
        if row and row.status == "present": continue
        if not row:
            db.session.add(Attendance(student_id=s.id, subject_id=sub.id, date=today(), status="absent"))
            db.session.commit()
        mail = notify(s, "absent", f"{sub.id}:{today()}",
            f"This is to inform you that your child {s.name}, Student ID {s.roll_no}, has been marked ABSENT for {sub.name} on {today()}.")
        out.append(f"{s.name}: absent, email {mail}")
    return jsonify(results=out)

def rows(a):
    q = db.session.query(Attendance, Student, Subject).join(Student, Attendance.student_id == Student.id).join(Subject, Attendance.subject_id == Subject.id)
    if a.get("date"): q = q.filter(Attendance.date == date.fromisoformat(a["date"]))
    if a.get("month"):
        y, m = map(int, a["month"].split("-"))
        q = q.filter(Attendance.date >= date(y, m, 1), Attendance.date < date(y + m // 12, m % 12 + 1, 1))
    if a.get("student_id"): q = q.filter(Student.id == int(a["student_id"]))
    return [[str(x.date), s.roll_no, s.name, sub.name, x.status] for x, s, sub in q.order_by(Attendance.date, Student.roll_no)]

HEAD = ["Date", "Roll no", "Name", "Subject", "Status"]
@app.get("/api/report")
@auth()
def report():
    data, fmt = rows(request.args), request.args.get("format")
    if fmt not in ("xlsx", "pdf"): return jsonify(data)
    buf = io.BytesIO()
    if fmt == "xlsx":
        wb = Workbook()
        for r in [HEAD] + data:
            wb.active.append(r)
        for row in wb.active.iter_rows():
            for cell in row: cell.data_type = "s"  # never run names as formulas
        wb.save(buf)
    else:
        table = Table([HEAD] + data, repeatRows=1, style=[("GRID", (0, 0), (-1, -1), .5, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.lightblue)])
        SimpleDocTemplate(buf).build([Paragraph("Attendance report", getSampleStyleSheet()["Title"]), table])
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name="attendance." + fmt)

def stats(month=None):
    totals = {}
    for r in rows({"month": month} if month else {}):
        t = totals.setdefault(r[1], [0, 0])
        t[0] += r[4] == "present"
        t[1] += 1
    return [{"id": s.id, "name": s.name, "present": totals[s.roll_no][0], "total": totals[s.roll_no][1],
             "percent": round(100 * totals[s.roll_no][0] / totals[s.roll_no][1])}
            for s in Student.query.order_by(Student.name) if s.roll_no in totals]

def minimum():
    row = db.session.get(Setting, "minimum")
    return int(row.value) if row else 75

@app.get("/api/dashboard")
@auth()
def dashboard():
    now = rows({"date": str(today())})
    students = stats()
    return jsonify(students=Student.query.count(), present=sum(r[4] == "present" for r in now),
        absent=sum(r[4] == "absent" for r in now), minimum=minimum(), stats=students,
        low=[s for s in students if s["percent"] < minimum()])

@app.route("/api/settings", methods=["GET", "PUT"])
@auth("admin")
def settings():
    names = ["notifications", "present", "absent", "monthly", "low", "minimum"]
    if request.method == "PUT":
        for k, v in request.get_json().items():
            if k in names:
                db.session.merge(Setting(key=k, value=str(int(v))))
        db.session.commit()
    saved = {s.key: s.value for s in Setting.query}
    return jsonify({k: int(saved.get(k, 75 if k == "minimum" else 1)) for k in names})

@app.get("/api/notifications")
@auth("admin")
def history():
    q = db.session.query(Notification, Student).join(Student).order_by(Notification.id.desc()).limit(200)
    return jsonify([{"id": n.id, "name": s.name, "kind": n.kind, "status": n.status, "error": n.error} for n, s in q])

@app.post("/api/notifications/<int:i>/retry")
@auth("admin")
def retry(i):
    n = db.get_or_404(Notification, i)
    if n.status == "sent": fail("Already sent")
    return jsonify(status=deliver(n, db.session.get(Student, n.student_id).parent_email))

@app.post("/api/notify")
@auth("admin")
def send():
    d = request.get_json()
    kind, out = d["kind"], []
    if kind == "manual":
        s = db.get_or_404(Student, int(d["student_id"]))
        if not d.get("message", "").strip(): fail("Write a message")
        out.append(f"{s.name}: {notify(s, kind, uuid.uuid4().hex, d['message'])}")
    elif kind in ("monthly", "low"):
        month = d.get("month") or today().strftime("%Y-%m")
        for x in stats(month):
            if kind == "low" and x["percent"] >= minimum(): continue
            s = db.session.get(Student, x["id"])
            title = "Low attendance warning" if kind == "low" else "Monthly attendance summary"
            text = f"{title} for {s.name} ({s.roll_no}), {month}: present {x['present']} of {x['total']} ({x['percent']}%)."
            out.append(f"{s.name}: {notify(s, kind, month, text)}")
    else: fail("Unknown notification type")
    return jsonify(results=out)

if __name__ == "__main__":
    app.run(port=5000)
