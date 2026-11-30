import os
import secrets
import sqlite3
import time
import uuid
from functools import wraps
from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
import requests
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.security import generate_password_hash
from werkzeug.utils import secure_filename

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "hub.db")
DEFAULT_UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")

ALLOWED_EXTENSIONS = {
    "pdf",
    "png",
    "jpg",
    "jpeg",
    "webp",
    "doc",
    "docx",
    "ppt",
    "pptx",
    "txt",
}

DEFAULT_SUBJECTS = [
    ("Operating Systems", "BCA501", "Sem 5"),
    ("Computer Networks", "BCA502", "Sem 5"),
    ("Database Management Systems", "BCA503", "Sem 5"),
    ("Python Programming", "BCA504", "Sem 5"),
    ("Data Structures", "BCA505", "Sem 5"),
]

OTP_TTL_SECONDS = 600
BREVO_SEND_EMAIL_URL = "https://api.brevo.com/v3/smtp/email"

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get(
    "FLASK_SECRET_KEY", "dev-secret-key-change-in-production"
)
app.config["DATABASE_PATH"] = os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)
app.config["UPLOAD_FOLDER"] = os.environ.get(
    "UPLOAD_FOLDER", DEFAULT_UPLOAD_FOLDER
)
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024  # 25 MB limit


def get_db() -> sqlite3.Connection:
  if "db" not in g:
    db_path = app.config["DATABASE_PATH"]
    db_dir = os.path.dirname(db_path)
    if db_dir:
      os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    g.db = conn
  return g.db


@app.teardown_appcontext
def close_db(error=None) -> None:
  db = g.pop("db", None)
  if db is not None:
    db.close()


def init_db() -> None:
  db_path = app.config["DATABASE_PATH"]
  upload_folder = app.config["UPLOAD_FOLDER"]
  db_dir = os.path.dirname(db_path)
  if db_dir:
    os.makedirs(db_dir, exist_ok=True)
  os.makedirs(upload_folder, exist_ok=True)

  schema_path = os.path.join(BASE_DIR, "schema.sql")
  with sqlite3.connect(db_path) as conn:
    conn.execute("PRAGMA foreign_keys = ON;")
    with open(schema_path, "r", encoding="utf-8") as f:
      conn.executescript(f.read())

    count = conn.execute("SELECT COUNT(*) FROM subjects").fetchone()[0]
    if count == 0:
      conn.executemany(
          "INSERT INTO subjects (name, code, semester) VALUES (?, ?, ?)",
          DEFAULT_SUBJECTS,
      )
    conn.commit()


def is_admin_logged_in() -> bool:
  return bool(session.get("is_admin")) or session.get("user_role") == "admin"


def admin_required(view_func):
  @wraps(view_func)
  def wrapped_view(*args, **kwargs):
    if not is_admin_logged_in():
      flash(
          "Please log in as an administrator to perform this action.", "error"
      )
      return redirect(url_for("admin_login", next=request.path))
    return view_func(*args, **kwargs)

  return wrapped_view


def allowed_file(filename: str) -> bool:
  if "." not in filename:
    return False
  ext = filename.rsplit(".", 1)[1].lower()
  return ext in ALLOWED_EXTENSIONS


def generate_otp(ttl_seconds: int = OTP_TTL_SECONDS) -> tuple[str, int]:
  code = f"{secrets.randbelow(1_000_000):06d}"
  expires_at = int(time.time()) + ttl_seconds
  return code, expires_at


def send_otp_email(to_email: str, name: str, otp_code: str) -> None:
  api_key = os.environ.get("BREVO_API_KEY", "").strip()
  sender_email = (
      os.environ.get("MAIL_SENDER_EMAIL")
      or os.environ.get("MAIL_USERNAME")
      or "manjunatha65564@gmail.com"
  ).strip()
  sender_name = os.environ.get("MAIL_SENDER_NAME", "Notes & PYQ Hub").strip()

  if not api_key:
    raise RuntimeError("BREVO_API_KEY must be configured in environment variables.")
  if not sender_email:
    raise RuntimeError(
        "MAIL_SENDER_EMAIL or MAIL_USERNAME must be configured in environment"
        " variables."
    )

  headers = {
      "accept": "application/json",
      "api-key": api_key,
      "content-type": "application/json",
  }
  payload = {
      "sender": {
          "name": sender_name,
          "email": sender_email,
      },
      "to": [
          {
              "email": to_email,
              "name": name,
          }
      ],
      "subject": "Your Verification Code — Notes & PYQ Hub",
      "textContent": (
          f"Hi {name},\n\n"
          f"Your 6-digit account verification code is: {otp_code}\n"
          f"This code expires in 10 minutes.\n\n"
          f"If you did not request this account, you can ignore this email."
      ),
      "htmlContent": (
          f"<p>Hi {name},</p>"
          f"<p>Your 6-digit account verification code is:"
          f" <strong>{otp_code}</strong></p>"
          f"<p>This code expires in 10 minutes.</p>"
          f"<p>If you did not request this account, you can ignore this"
          f" email.</p>"
      ),
  }

  try:
    response = requests.post(
        BREVO_SEND_EMAIL_URL,
        json=payload,
        headers=headers,
        timeout=15,
    )
  except requests.RequestException as exc:
    raise RuntimeError(f"Failed to reach Brevo email API: {exc}") from exc

  if response.status_code not in (200, 201, 202):
    raise RuntimeError(
        f"Brevo API error ({response.status_code}): {response.text}"
    )


@app.errorhandler(RequestEntityTooLarge)
def handle_large_file(error):
  flash("File is too large. Maximum allowed size is 25 MB.", "error")
  return redirect(request.referrer or url_for("index"))


@app.context_processor
def inject_globals():
  return {
      "is_admin": is_admin_logged_in(),
      "current_user_name": session.get("user_name"),
  }


@app.route("/")
def index():
  db = get_db()
  q = (request.args.get("q") or "").strip()
  subject_id = (request.args.get("subject_id") or "").strip()
  res_type = (request.args.get("type") or "").strip()
  year = (request.args.get("year") or "").strip()
  sort = (request.args.get("sort") or "newest").strip()

  subjects = db.execute("SELECT * FROM subjects ORDER BY name ASC").fetchall()
  years_rows = db.execute(
      "SELECT DISTINCT year FROM resources WHERE year IS NOT NULL ORDER BY year"
      " DESC"
  ).fetchall()
  years = [row["year"] for row in years_rows]

  stats_row = db.execute(
      """
        SELECT
            COUNT(*) AS total_count,
            SUM(CASE WHEN resource_type = 'Notes' THEN 1 ELSE 0 END) AS notes_count,
            SUM(CASE WHEN resource_type = 'PYQ' THEN 1 ELSE 0 END) AS pyq_count
        FROM resources
        """
  ).fetchone()

  query = """
        SELECT
            r.*,
            s.name AS subject_name,
            s.code AS subject_code,
            s.semester AS subject_semester
        FROM resources r
        JOIN subjects s ON r.subject_id = s.id
        WHERE 1=1
    """
  params = []

  if q:
    like_q = f"%{q}%"
    query += """
            AND (
                r.title LIKE ?
                OR r.description LIKE ?
                OR r.original_filename LIKE ?
                OR s.name LIKE ?
                OR s.code LIKE ?
            )
        """
    params.extend([like_q, like_q, like_q, like_q, like_q])

  if subject_id.isdigit():
    query += " AND r.subject_id = ?"
    params.append(int(subject_id))

  if res_type in ("Notes", "PYQ"):
    query += " AND r.resource_type = ?"
    params.append(res_type)

  if year.isdigit():
    query += " AND r.year = ?"
    params.append(int(year))

  sort_map = {
      "newest": "r.created_at DESC, r.id DESC",
      "oldest": "r.created_at ASC, r.id ASC",
      "upvotes": "r.upvotes DESC, r.created_at DESC",
  }
  query += f" ORDER BY {sort_map.get(sort, sort_map['newest'])}"

  resources = db.execute(query, params).fetchall()

  return render_template(
      "index.html",
      resources=resources,
      subjects=subjects,
      years=years,
      stats=stats_row,
      filters={
          "q": q,
          "subject_id": subject_id,
          "type": res_type,
          "year": year,
          "sort": sort,
      },
  )


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
  next_url = request.args.get("next") or request.form.get("next") or url_for("index")
  if request.method == "POST":
    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""

    expected_user = os.environ.get("ADMIN_USERNAME", "admin")
    expected_pass = os.environ.get("ADMIN_PASSWORD", "admin123")

    if username == expected_user and password == expected_pass:
      session["is_admin"] = True
      session["user_name"] = username
      session["user_role"] = "admin"
      flash("Logged in as Administrator.", "success")
      return redirect(next_url)

    flash("Invalid administrator credentials.", "error")

  return render_template("admin_login.html", next_url=next_url)


@app.route("/admin/logout", methods=["POST"])
def admin_logout():
  session.pop("is_admin", None)
  session.pop("user_id", None)
  session.pop("user_name", None)
  session.pop("user_role", None)
  flash("You have been logged out.", "success")
  return redirect(url_for("index"))


@app.route("/signup", methods=["GET", "POST"])
def signup():
  if request.method == "POST":
    name = (request.form.get("name") or "").strip()
    email = (request.form.get("email") or "").strip().lower()
    password = request.form.get("password") or ""

    if not name or not email or len(password) < 6:
      flash(
          "Please enter your name, a valid email, and a password (at least 6"
          " characters).",
          "error",
      )
      return render_template("signup.html", name=name, email=email)

    otp_code, expires_at = generate_otp()
    pw_hash = generate_password_hash(password)

    db = get_db()
    existing = db.execute(
        "SELECT id, is_verified FROM users WHERE email = ?", (email,)
    ).fetchone()

    if existing and existing["is_verified"] == 1:
      flash("An account with this email is already verified.", "error")
      return render_template("signup.html", name=name, email=email)

    try:
      if existing:
        db.execute(
            """
                    UPDATE users
                    SET name = ?, password_hash = ?, otp_code = ?, otp_expires_at = ?
                    WHERE id = ?
                    """,
            (name, pw_hash, otp_code, expires_at, existing["id"]),
        )
      else:
        db.execute(
            """
                    INSERT INTO users (name, email, password_hash, role, is_verified, otp_code, otp_expires_at)
                    VALUES (?, ?, ?, 'student', 0, ?, ?)
                    """,
            (name, email, pw_hash, otp_code, expires_at),
        )
      db.commit()
      send_otp_email(email, name, otp_code)
    except Exception as exc:
      flash(f"Could not send verification email: {exc}", "error")
      return render_template("signup.html", name=name, email=email)

    session["pending_email"] = email
    flash("We sent a 6-digit verification code to your email.", "success")
    return redirect(url_for("verify_otp"))

  return render_template("signup.html")


@app.route("/verify-otp", methods=["GET", "POST"])
def verify_otp():
  email = session.get("pending_email")
  if not email:
    flash("Please complete the signup form first.", "error")
    return redirect(url_for("signup"))

  if request.method == "POST":
    entered_otp = (request.form.get("otp") or "").strip()
    db = get_db()
    user = db.execute(
        "SELECT id, name, email, role, otp_code, otp_expires_at FROM users WHERE"
        " email = ?",
        (email,),
    ).fetchone()

    now = int(time.time())
    if not user or not user["otp_code"] or not user["otp_expires_at"]:
      flash("No active verification code found. Request a new code.", "error")
      return render_template("verify_otp.html", email=email)

    if now > int(user["otp_expires_at"]):
      flash(
          "Verification code has expired. Click Resend Code for a new one.",
          "error",
      )
      return render_template("verify_otp.html", email=email)

    if not secrets.compare_digest(entered_otp, str(user["otp_code"])):
      flash(
          "Invalid verification code. Please check and try again.", "error"
      )
      return render_template("verify_otp.html", email=email)

    db.execute(
        "UPDATE users SET is_verified = 1, otp_code = NULL, otp_expires_at ="
        " NULL WHERE id = ?",
        (user["id"],),
    )
    db.commit()

    session.pop("pending_email", None)
    session["user_id"] = user["id"]
    session["user_name"] = user["name"]
    session["user_role"] = user["role"]
    flash("Email verified! Your student account is now active.", "success")
    return redirect(url_for("index"))

  return render_template("verify_otp.html", email=email)


@app.route("/resend-otp", methods=["POST"])
def resend_otp():
  email = session.get("pending_email")
  if not email:
    return redirect(url_for("signup"))

  db = get_db()
  user = db.execute(
      "SELECT id, name, is_verified FROM users WHERE email = ?", (email,)
  ).fetchone()
  if not user or user["is_verified"] == 1:
    return redirect(url_for("signup"))

  otp_code, expires_at = generate_otp()
  try:
    db.execute(
        "UPDATE users SET otp_code = ?, otp_expires_at = ? WHERE id = ?",
        (otp_code, expires_at, user["id"]),
    )
    db.commit()
    send_otp_email(email, user["name"], otp_code)
    flash("A new 6-digit verification code has been sent.", "success")
  except Exception as exc:
    flash(f"Failed to resend verification code: {exc}", "error")

  return redirect(url_for("verify_otp"))


@app.route("/add", methods=["GET", "POST"])
@admin_required
def add_resource():
  db = get_db()
  subjects = db.execute("SELECT * FROM subjects ORDER BY name ASC").fetchall()

  if request.method == "POST":
    title = (request.form.get("title") or "").strip()
    subject_id_raw = (request.form.get("subject_id") or "").strip()
    res_type = (request.form.get("resource_type") or "").strip()
    year_raw = (request.form.get("year") or "").strip()
    description = (request.form.get("description") or "").strip()
    uploaded_file = request.files.get("file")

    if not title or not subject_id_raw.isdigit() or res_type not in ("Notes", "PYQ"):
      flash(
          "Please provide a valid title, subject, and resource type (Notes or"
          " PYQ).",
          "error",
      )
      return render_template("add_resource.html", subjects=subjects)

    if not uploaded_file or not uploaded_file.filename:
      flash("Please choose a file to upload.", "error")
      return render_template("add_resource.html", subjects=subjects)

    if not allowed_file(uploaded_file.filename):
      flash(
          "Unsupported file type. Allowed: PDF, PNG, JPG, JPEG, WEBP, DOC,"
          " DOCX, PPT, PPTX, TXT.",
          "error",
      )
      return render_template("add_resource.html", subjects=subjects)

    subject_row = db.execute(
        "SELECT id FROM subjects WHERE id = ?", (int(subject_id_raw),)
    ).fetchone()
    if not subject_row:
      flash("Selected subject does not exist.", "error")
      return render_template("add_resource.html", subjects=subjects)

    year_val = int(year_raw) if year_raw.isdigit() else None
    clean_original = secure_filename(uploaded_file.filename) or "resource_file"
    ext = (
        clean_original.rsplit(".", 1)[1].lower()
        if "." in clean_original
        else "bin"
    )
    stored_name = f"{uuid.uuid4().hex}.{ext}"

    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    dest_path = os.path.join(app.config["UPLOAD_FOLDER"], stored_name)
    uploaded_file.save(dest_path)

    db.execute(
        """
            INSERT INTO resources (
                subject_id, title, resource_type, year, description, file_path, original_filename
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
        (
            subject_row["id"],
            title,
            res_type,
            year_val,
            description,
            stored_name,
            clean_original,
        ),
    )
    db.commit()

    flash("Resource uploaded successfully!", "success")
    return redirect(url_for("index"))

  return render_template("add_resource.html", subjects=subjects)


@app.route("/add-subject", methods=["GET", "POST"])
@admin_required
def add_subject():
  if request.method == "POST":
    name = (request.form.get("name") or "").strip()
    code = (request.form.get("code") or "").strip()
    semester = (request.form.get("semester") or "").strip()

    if not name:
      flash("Subject name is required.", "error")
      return render_template("add_subject.html")

    db = get_db()
    try:
      db.execute(
          "INSERT INTO subjects (name, code, semester) VALUES (?, ?, ?)",
          (name, code, semester),
      )
      db.commit()
      flash(f"Subject '{name}' added.", "success")
      return redirect(url_for("index"))
    except sqlite3.IntegrityError:
      flash(f"Subject '{name}' already exists.", "error")

  return render_template("add_subject.html")


@app.route("/upvote/<int:resource_id>", methods=["POST"])
def upvote_resource(resource_id: int):
  db = get_db()
  db.execute(
      "UPDATE resources SET upvotes = upvotes + 1 WHERE id = ?",
      (resource_id,),
  )
  db.commit()
  return redirect(request.referrer or url_for("index"))


@app.route("/delete/<int:resource_id>", methods=["POST"])
@admin_required
def delete_resource(resource_id: int):
  db = get_db()
  row = db.execute(
      "SELECT file_path FROM resources WHERE id = ?", (resource_id,)
  ).fetchone()
  if row:
    safe_name = os.path.basename(row["file_path"])
    file_full_path = os.path.join(app.config["UPLOAD_FOLDER"], safe_name)
    if os.path.isfile(file_full_path):
      try:
        os.remove(file_full_path)
      except OSError:
        pass
    db.execute("DELETE FROM resources WHERE id = ?", (resource_id,))
    db.commit()
    flash("Resource deleted.", "success")
  else:
    flash("Resource not found.", "error")

  return redirect(request.referrer or url_for("index"))


@app.route("/files/<path:filename>")
def serve_file(filename: str):
  safe_name = os.path.basename(filename)
  full_path = os.path.join(app.config["UPLOAD_FOLDER"], safe_name)
  if not os.path.isfile(full_path):
    flash("Requested file was not found.", "error")
    return redirect(url_for("index"))

  as_download = request.args.get("download") == "1"
  return send_from_directory(
      app.config["UPLOAD_FOLDER"],
      safe_name,
      as_attachment=as_download,
  )


init_db()

if __name__ == "__main__":
  port = int(os.environ.get("PORT", 5000))
  app.run(host="0.0.0.0", port=port, debug=True)
