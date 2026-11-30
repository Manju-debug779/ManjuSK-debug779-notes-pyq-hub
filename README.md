# Notes & PYQ Hub

A Flask + SQLite web application for organizing, searching, filtering, upvoting, and downloading college study notes and Previous Year Question Papers (PYQs), with administrator upload/delete controls and email OTP signup verification.

## Quick Start (Local)

```bash
python -m venv .venv
source .venv/bin/activate   # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000` in your browser.

## Environment Variables

* `FLASK_SECRET_KEY`: Secret key for Flask sessions
* `ADMIN_USERNAME`: Administrator login username
* `ADMIN_PASSWORD`: Administrator login password
* `MAIL_USERNAME`: Sender email address (for 6-digit OTP verification)
* `MAIL_PASSWORD`: SMTP / Gmail App Password
* `MAIL_SENDER_NAME`: Optional sender display name (defaults to `Notes & PYQ Hub`)
* `DATABASE_PATH`: Optional custom SQLite path
* `UPLOAD_FOLDER`: Optional custom uploads directory
