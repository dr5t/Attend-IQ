# 🎓 SmartAttend AI

<div align="center">

![Python](https://img.shields.io/badge/Python-3.10%2B-blue?style=for-the-badge&logo=python)
![Flask](https://img.shields.io/badge/Flask-3.x-black?style=for-the-badge&logo=flask)
![OpenCV](https://img.shields.io/badge/OpenCV-4.x-green?style=for-the-badge&logo=opencv)
![SQLite](https://img.shields.io/badge/SQLite-3-blue?style=for-the-badge&logo=sqlite)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge)

**AI-powered attendance management system with real-time face recognition, liveness detection, and role-based access control.**

</div>

---

## 🌟 Features

- 🤖 **Face Recognition Login** — Real-time face detection powered by `dlib` + `face_recognition`
- 🔐 **Liveness Detection** — Pose challenge & blink detection to prevent photo spoofing
- 👥 **Role-Based Access Control** — Super Admin, IT Admin, Department Admin, Faculty, Proctor, Student
- 📍 **Geolocation Verification** — Browser-based geolocation to verify attendance location
- 📊 **Analytics Dashboard** — Attendance trends, student reports, and export tools
- 🔔 **Intruder Detection** — Captures and flags unknown faces attempting login
- 📧 **Email Alerts** — Automated alerts via SMTP for security events
- 🔒 **Encrypted Data** — Credentials and face data stored with AES encryption
- 🔄 **Cloud Sync Daemon** — Background sync for distributed deployments

---

## 🛠️ Tech Stack

| Layer | Technology |
|---|---|
| **Backend** | Python 3.10+, Flask, Flask-Login, Flask-SQLAlchemy |
| **Face AI** | `face_recognition` (dlib), OpenCV |
| **Database** | SQLite (dev) / PostgreSQL (prod) |
| **Security** | Werkzeug password hashing, `cryptography` (Fernet AES) |
| **Frontend** | Jinja2 Templates, Vanilla CSS/JS |
| **Email** | SMTP via `smtplib` |

---

## 🚀 Getting Started

### Prerequisites

- Python 3.10+
- `cmake` and `dlib` build dependencies (for face recognition)
- A working webcam

**Install system dependencies (macOS):**
```bash
brew install cmake boost
```

**Install system dependencies (Ubuntu/Debian):**
```bash
sudo apt-get install cmake libboost-all-dev
```

### Installation

```bash
# 1. Clone the repository
git clone https://github.com/dr5t/attendance.git
cd attendance

# 2. Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Set up environment variables
cp .env.example .env
# Edit .env with your values (see Environment Variables section below)

# 5. Initialize the database
python app.py
```

### Environment Variables

Copy `.env.example` to `.env` and fill in your values:

```env
# Flask Secret Key (generate a strong random string)
SECRET_KEY=your_strong_secret_key_here

# Database (optional — defaults to SQLite)
DATABASE_URL=sqlite:///database.db

# Email Alerts
SENDER_EMAIL=your_email@gmail.com
SENDER_PASSWORD=your_app_password_here
RECEIVER_EMAIL=alerts_recipient@gmail.com

# AES Encryption Key (generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
ENCRYPTION_KEY=your_fernet_key_here

# JWT (optional, for API tokens)
JWT_SECRET_KEY=your_jwt_secret_here

# Face Recognition Tolerance (0.0 strict → 1.0 lenient, recommended: 0.40)
FACE_TOLERANCE=0.40

# Google Maps (for location features)
GOOGLE_MAPS_API_KEY=your_google_maps_api_key_here
```

> ⚠️ **Never commit your `.env` file.** It is already excluded by `.gitignore`.

---

## 📁 Project Structure

```
attendance/
├── app.py                  # Application factory & entry point
├── main.py                 # Minimal runner
├── config.py               # Configuration loader
├── models.py               # SQLAlchemy database models
├── requirements.txt        # Python dependencies
├── run.sh                  # Shell startup script
│
├── routes/                 # Flask Blueprints
│   ├── auth.py             # Authentication routes
│   ├── admin.py            # Admin dashboard routes
│   ├── staff.py            # Staff/Faculty routes
│   ├── student.py          # Student portal routes
│   ├── smart_login.py      # Face recognition login API
│   ├── analytics.py        # Analytics & reporting routes
│   └── video_feed.py       # Live video stream routes
│
├── utils/                  # Utility modules
│   ├── face_handler.py     # Face encoding & matching
│   ├── crypto.py           # AES encryption helpers
│   ├── auth.py             # Auth helper functions
│   ├── access_control.py   # RBAC decorators
│   ├── email_sender.py     # Email alert sender
│   ├── geo.py              # Geolocation utilities
│   ├── cloud_sync.py       # Background sync daemon
│   └── logger.py           # Application logger
│
├── templates/              # Jinja2 HTML templates
├── static/                 # CSS, JS, and image assets
├── authorized_faces/       # Enrolled face encodings (gitignored)
├── Documents/              # Project design & PRD documents
└── logs/                   # Application logs (gitignored)
```

---

## 👤 Roles & Permissions

| Role | Permissions |
|---|---|
| **Super Admin** | Full system access |
| **IT Admin** | System config, view users & logs |
| **Department Admin** | Manage department, view students & logs |
| **Faculty** | View students, manage leaves |
| **Proctor** | Monitor batch |
| **Student** | Face login, view own attendance, apply for leave |

---

## 🔑 First-Time Admin Setup

```bash
# After initializing the DB, create the first Super Admin:
python create_admin.py
```

The bootstrap command prompts for the administrator's name, official email, employee ID, department, explicit biometric consent, and a JPG/JPEG/PNG face photo. Use `ADMIN_USERNAME`, `ADMIN_PASSWORD`, and optionally `ADMIN_FULL_NAME`, `ADMIN_EMAIL`, `ADMIN_EMPLOYEE_ID`, `ADMIN_DEPARTMENT`, and `ADMIN_FACE_IMAGE` to provide these values from the environment. Existing databases must run `migrate_registration.py` before `create_admin.py`.

For an existing administrator account with no registered face, run `create_admin.py` with that account's username (or `ADMIN_USERNAME`) and password. It verifies the account is already an administrator, then asks for consent and a detectable face photo; it does not offer a password-only browser enrollment path.

## 🧑‍💼 Staff Registration and Face Verification

The staff registration page is available at `/register`. Faculty and Department Staff can enroll using a JPG, JPEG, or PNG upload or a webcam capture. Both options use the same server-side face encoder; only the encrypted embedding is stored. New accounts and a unique request record are created atomically with `pending` status. Authorized reviewers use **Admin Dashboard → Staff Registration Requests** to approve, reject with a reason, or request corrections. Public registration cannot create Admin or Super Admin accounts.

Before enabling registration on an existing database, stop the app and run these commands from the project directory using the configured `.env` and a valid `ENCRYPTION_KEY`:

```powershell
.\.venv\Scripts\python.exe migrate_registration.py
.\.venv\Scripts\python.exe migrate_encryption.py
```

The first command adds registration metadata and the request/audit workflow table to the configured SQLite database, and backfills existing pending faculty/staff requests. Before any schema change, it creates a timestamped `.pre-registration-*.bak` SQLite backup beside the database and prints its path. It refuses to create or alter an empty database. If the configured database has not been initialized yet, run `python migrate_db.py` (or start `python app.py` once) first. Confirm `DATABASE_URL` points to the database containing your current users; Flask resolves a relative `sqlite:///database.db` to `instance/database.db`. The second command encrypts existing file-based face encodings. These migrations are safe to run again. Install dependencies with `pip install -r requirements.txt` (`Pillow` is now a direct dependency for safe image validation).

Run the app with `.\.venv\Scripts\python.exe app.py`, then open `http://127.0.0.1:5001/register` or `http://localhost:5001/register` in a current browser and allow camera access. Browser camera APIs require localhost or HTTPS; plain HTTP on a LAN address and `file://` pages are not supported. Set `SESSION_COOKIE_SECURE=1` when deploying behind HTTPS.

Sign-in requires approval, the account password, a live face match, and a blink challenge. Applicants with a correction request can enter their password to access only their correction form; the correction session expires after 10 minutes. Rejected applicants see the decision/reason after password entry but receive no authenticated session. The blink check is a basic liveness signal, not production-grade presentation-attack detection; high-risk deployments should add a tested anti-spoofing model or hardware-backed liveness provider. Biometric deletion is available through authorized account deletion in **Admin → Users**. Original face photos are not retained, so the Admin portal reports enrollment presence but does not serve a face photo.

---

## 🏃 Running the App

```bash
# Development server (port 5001)
python app.py

# Or using the shell script:
bash run.sh
```

Visit `http://localhost:5001` in your browser.

---

## 🛡️ Security

Please read [SECURITY.md](SECURITY.md) for our full security policy, responsible disclosure guidelines, and known hardening recommendations.

---

## 📜 License

This project is licensed under the **MIT License** — see the [LICENSE](LICENSE) file for details.

---

## 🤝 Contributing

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/AmazingFeature`)
3. Commit your changes (`git commit -m 'Add some AmazingFeature'`)
4. Push to the branch (`git push origin feature/AmazingFeature`)
5. Open a Pull Request

---

## 📞 Contact

**Shaurya Tiwari** — [@dr5t](https://github.com/dr5t)

Project Link: [https://github.com/dr5t/attendance](https://github.com/dr5t/attendance)
