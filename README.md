<div align="center">

<img src="docs/assets/banner.jpg" alt="Attend-IQ Smart Attendance System Banner" width="100%" />

<br />

# <img src="docs/assets/icons/logo.svg" width="32" height="32" align="absmiddle" alt="" /> Attend-IQ Smart Attendance System

**AI-powered attendance management platform featuring real-time facial recognition, liveness verification, geofenced validation, Fernet-encrypted biometric storage, and granular role-based access control.**

<br />

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.x-0F172A?style=for-the-badge&logo=flask&logoColor=22D3EE)
![OpenCV](https://img.shields.io/badge/OpenCV-4.x-5C3EE8?style=for-the-badge&logo=opencv&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/SQLite%20%7C%20PostgreSQL-ORM-06B6D4?style=for-the-badge&logo=sqlite&logoColor=white)
![Fernet AES](https://img.shields.io/badge/Encryption-Fernet%20AES-10B981?style=for-the-badge&logo=letsencrypt&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-F59E0B?style=for-the-badge)

<p align="center">
  <a href="#key-features">Features</a> •
  <a href="#application-screenshots">Screenshots</a> •
  <a href="#system-architecture">Architecture</a> •
  <a href="#tech-stack">Tech Stack</a> •
  <a href="#getting-started">Getting Started</a> •
  <a href="#roles--permissions">Roles</a> •
  <a href="#api--blueprint-reference">Routes</a> •
  <a href="#security--privacy">Security</a>
</p>

</div>

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/compass.svg" width="24" height="24" align="absmiddle" alt="" /> Table of Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [Application Screenshots](#application-screenshots)
- [Visual Pipeline](#visual-pipeline)
- [System Architecture](#system-architecture)
- [Tech Stack](#tech-stack)
- [Getting Started](#getting-started)
- [First-Time Admin Setup](#first-time-admin-setup)
- [Staff Registration & Verification](#staff-registration--verification)
- [Roles & Permissions](#roles--permissions)
- [API & Blueprint Reference](#api--blueprint-reference)
- [Database Schema Overview](#database-schema-overview)
- [Project Structure](#project-structure)
- [Running the Application](#running-the-application)
- [Testing & Verification](#testing--verification)
- [Security & Privacy](#security--privacy)
- [Documentation](#documentation)
- [Contributing](#contributing)
- [License](#license)
- [Contact](#contact)

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/zap.svg" width="24" height="24" align="absmiddle" alt="" /> Overview

**Attend-IQ Smart Attendance System** is a full-stack Flask web application designed for educational institutions and campuses that want fast, touchless, and auditable attendance tracking. It combines webcam-based `dlib` / `face_recognition` matching with blink and pose liveness checks, campus geofencing, department schedules, emergency protocols, automated SMTP alerts, and encrypted biometric embeddings—without retaining raw face photos for registered staff.

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/sparkles.svg" width="24" height="24" align="absmiddle" alt="" /> Key Features

### <img src="docs/assets/icons/camera.svg" width="20" height="20" align="absmiddle" alt="" /> Biometric Face Recognition & Liveness

- **Real-Time Auto-Scan Login** — Live webcam overlay mesh (`static/js/face_auth.js` + `templates/index.html`) powered by `dlib`, `face_recognition`, and OpenCV.
- **Liveness Verification** — Pose challenge and blink verification help defend against static 2D photo spoofing.
- **Configurable Strictness** — Tune matching sensitivity via `FACE_TOLERANCE` (default `0.40`).
- **Face Accuracy Telemetry** — Records Euclidean distance, lighting condition, and camera source in `FaceAccuracyLog` for bias and accuracy diagnostics.

### <img src="docs/assets/icons/map-pin.svg" width="20" height="20" align="absmiddle" alt="" /> Geofencing, Schedules & Attendance Rules

- **Department Anchors & Micro-Zones** — Verify browser GPS coordinates against circular department radiuses or polygon `GeofenceZone` areas.
- **Active Timetable Matching** — Ties check-in / check-out entries to the active `ClassSchedule` (subject, faculty, room).
- **Automated Flagging** — Evaluates `DepartmentRule` cutoffs to flag `LATE` entries and `EARLY_EXIT` check-outs with instant student notifications.
- **Leave Management** — Students can apply, view, and revoke leave requests; Staff and Admins can approve, reject, revoke, or bulk-delete records.

### <img src="docs/assets/icons/shield.svg" width="20" height="20" align="absmiddle" alt="" /> Security, Alerts & Emergency Controls

- **Fernet AES Biometric Encryption** — Sensitive face embeddings are encrypted at rest via `cryptography` (`ENCRYPTION_KEY`); raw staff registration photos are discarded after embedding extraction.
- **Intruder Detection & Capture** — Unknown faces trigger UI intruder mode, local image capture for admin review, and optional SMTP alerts.
- **Automated Email Notifications** — Asynchronous email alerts for password/face sign-ins, failed attempts, late entries, and early exits.
- **Emergency Mode Banner & Export** — Admins can broadcast a sticky emergency alert across all portals and export attendance snapshots on demand.

### <img src="docs/assets/icons/bar-chart.svg" width="20" height="20" align="absmiddle" alt="" /> Analytics, Bulk Enrollment & Cloud Sync

- **Analytics Dashboard** — Attendance trends, CSV/report export, system health checks (`psutil`), anomaly detection API, and bias metrics API.
- **Bulk Student Enrollment (ZIP)** — Upload a `.zip` archive formatted strictly as `ERP_ID-Name-Department.jpg` (e.g., `2024CS01-Alice-Science.jpg`) to enroll students in batch.
- **Background Cloud Sync Daemon** — Periodic background synchronization worker (`utils/cloud_sync.py`) started automatically with the server.
- **Full Audit Trail** — Tracks administrative and security events in `AuditLog` and `AccessLog`.

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/monitor.svg" width="24" height="24" align="absmiddle" alt="" /> Application Screenshots

Real UI captures from running Attend-IQ locally with seeded demo data (users without uploaded photos automatically receive dynamic name-initials SVG avatars).

### <img src="docs/assets/icons/camera.svg" width="20" height="20" align="absmiddle" alt="" /> Entry, Sign-In & Onboarding

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/screenshots/home-scanner.png" alt="Attend-IQ Home Face Scanner Landing Page" width="100%" />
      <br /><sub><b>Live Face Scanner &amp; Portal Hub</b> (<code>/</code>)</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/screenshots/management-login.png" alt="Management and Staff Sign-In Screen" width="100%" />
      <br /><sub><b>Staff &amp; Admin Sign-In</b> (<code>/login</code>)</sub>
    </td>
  </tr>
  <tr>
    <td align="center" colspan="2">
      <img src="docs/assets/screenshots/staff-registration.png" alt="Staff Registration and Face Onboarding Form" width="82%" />
      <br /><sub><b>Staff Registration &amp; Face Onboarding</b> (<code>/register</code>) — photo upload or live webcam capture with explicit biometric consent</sub>
    </td>
  </tr>
</table>

### <img src="docs/assets/icons/layers.svg" width="20" height="20" align="absmiddle" alt="" /> Admin Command Center & Governance

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/screenshots/admin-dashboard.png" alt="Admin Dashboard with all management modules" width="100%" />
      <br /><sub><b>Admin Dashboard</b> (<code>/admin/dashboard</code>) — 13 modular controls &amp; pending count badge</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/screenshots/analytics-dashboard.png" alt="Attendance Analytics and System Health Monitoring" width="100%" />
      <br /><sub><b>Analytics, AI Insights &amp; System Health</b> (<code>/analytics/dashboard</code>)</sub>
    </td>
  </tr>
  <tr>
    <td align="center" colspan="2">
      <img src="docs/assets/screenshots/staff-requests.png" alt="Staff Registration Requests Approval Queue" width="82%" />
      <br /><sub><b>Staff Registration Requests Queue</b> (<code>/admin/staff-requests</code>) — review, approve, reject, or request corrections</sub>
    </td>
  </tr>
</table>

### <img src="docs/assets/icons/users.svg" width="20" height="20" align="absmiddle" alt="" /> Student & Faculty Portals

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/screenshots/student-dashboard.png" alt="Student Dashboard and Virtual ID Card" width="100%" />
      <br /><sub><b>Student Dashboard &amp; Virtual ID</b> (<code>/student/dashboard</code>)</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/screenshots/staff-dashboard.png" alt="Staff Dashboard and Faculty Virtual ID Card" width="100%" />
      <br /><sub><b>Faculty / Staff Dashboard</b> (<code>/staff/dashboard</code>)</sub>
    </td>
  </tr>
</table>

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/activity.svg" width="24" height="24" align="absmiddle" alt="" /> Visual Pipeline

<div align="center">
  <img src="docs/assets/verification-pipeline.jpg" alt="Conceptual illustration of the Attend-IQ three-stage biometric verification pipeline: face landmark scan, blink liveness shield, and geofenced location verification" width="96%" />
  <br />
  <sub><em>Conceptual illustration: Face Landmark Scan → Liveness &amp; Anti-Spoof Shield → Geofenced Policy Verification</em></sub>
</div>

<br />

### <img src="docs/assets/icons/lock.svg" width="20" height="20" align="absmiddle" alt="" /> Authentication & Liveness Flow

<div align="center">
  <img src="docs/assets/auth-flow.svg" alt="Attend-IQ Biometric Authentication and Liveness Verification Flow Diagram" width="100%" />
</div>

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/layers.svg" width="24" height="24" align="absmiddle" alt="" /> System Architecture

<div align="center">
  <img src="docs/assets/architecture.svg" alt="Attend-IQ Smart Attendance System Architecture Diagram showing Client Layer, Flask Blueprints, Core Services, and Storage" width="100%" />
</div>

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/cpu.svg" width="24" height="24" align="absmiddle" alt="" /> Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend** | Python 3.10+, Flask, Flask-Login, Flask-SQLAlchemy |
| **Face AI & Vision** | `face_recognition` (`dlib`), OpenCV (`opencv-python`), NumPy, Pillow |
| **Database** | SQLite (development default) / PostgreSQL (production recommended) |
| **Security & Crypto** | Werkzeug (`scrypt` password hashing), `cryptography` (Fernet AES), CSRF session tokens |
| **Frontend** | Jinja2 Templates, Bootstrap 5, Bootstrap Icons, Vanilla CSS / JavaScript |
| **Notifications & Ops** | SMTP (`smtplib`), `psutil`, `python-dotenv`, `requests` |

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/rocket.svg" width="24" height="24" align="absmiddle" alt="" /> Getting Started

### <img src="docs/assets/icons/terminal.svg" width="20" height="20" align="absmiddle" alt="" /> Prerequisites

- **Python 3.10+**
- `cmake` and `boost` build tools (required to compile `dlib`)
- A working webcam (browser camera APIs require `localhost` or **HTTPS**)

**macOS (Homebrew):**

```bash
brew install cmake boost
```

**Ubuntu / Debian:**

```bash
sudo apt-get update && sudo apt-get install -y cmake libboost-all-dev build-essential
```

### <img src="docs/assets/icons/download.svg" width="20" height="20" align="absmiddle" alt="" /> Installation

```bash
# 1. Clone the repository
git clone https://github.com/dr5t/Attend-IQ.git
cd Attend-IQ

# 2. Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate        # macOS / Linux
# .\.venv\Scripts\Activate.ps1   # Windows PowerShell

# 3. Install Python dependencies
pip install -r requirements.txt

# 4. Create your environment file
cp .env.example .env
# Edit .env with your generated SECRET_KEY, ENCRYPTION_KEY, and SMTP credentials

# 5. Initialize the database and start the server
python app.py
```

### <img src="docs/assets/icons/settings.svg" width="20" height="20" align="absmiddle" alt="" /> Environment Variables

Copy `.env.example` to `.env` and configure the values below:

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `SECRET_KEY` | Yes | Random fallback | Flask session signing key (`python -c "import secrets; print(secrets.token_hex(32))"`) |
| `ENCRYPTION_KEY` | Yes | — | Fernet AES key for biometric embeddings (`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`) |
| `DATABASE_URL` | No | `sqlite:///database.db` | SQLAlchemy connection string (use PostgreSQL in production) |
| `SESSION_COOKIE_SECURE` | No | `0` | Set to `1` when serving over HTTPS |
| `FLASK_DEBUG` | No | `0` | Enable only for local debugging; keep `0` in production |
| `FACE_TOLERANCE` | No | `0.40` | Face distance cutoff (`0.0` strict → `1.0` lenient) |
| `SENDER_EMAIL` | No | Empty | SMTP sender address (leave empty to disable outbound emails) |
| `SENDER_PASSWORD` | No | Empty | SMTP app password |
| `RECEIVER_EMAIL` | No | Empty | Recipient address for security / intruder alerts |
| `GOOGLE_MAPS_API_KEY` | No | Empty | Optional API key used on the Admin location/geofence page |

> **Optional Bootstrap Variables (`create_admin.py`):** `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `ADMIN_FULL_NAME`, `ADMIN_EMAIL`, `ADMIN_EMPLOYEE_ID`, `ADMIN_DEPARTMENT`, `ADMIN_FACE_IMAGE`.
>
> **Important:** Never commit `.env`, `*.db`, `authorized_faces/`, or `logs/` to version control. They are excluded via `.gitignore`.

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/key.svg" width="24" height="24" align="absmiddle" alt="" /> First-Time Admin Setup

After initializing the database, bootstrap the first **Super Admin** account from the CLI:

```bash
python create_admin.py
```

The bootstrap command prompts for:

1. Username and password
2. Full name, official email, employee ID, and department
3. Explicit biometric consent
4. A detectable JPG, JPEG, or PNG face photo (stored as an encrypted embedding only)

- **Existing databases:** Run `python migrate_registration.py` before running `create_admin.py`.
- **Existing admin without a face enrolled:** Run `create_admin.py` using that account's username (`ADMIN_USERNAME`) and password to securely add consent and a face embedding—there is no password-only browser enrollment bypass.

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/user-plus.svg" width="24" height="24" align="absmiddle" alt="" /> Staff Registration & Verification

### <img src="docs/assets/icons/check-circle.svg" width="20" height="20" align="absmiddle" alt="" /> Enrollment & Approval Workflow

The public staff registration portal is served at **`/register`**.

- Faculty and Department Staff can enroll via **JPG/JPEG/PNG upload** or **live webcam capture**—both paths use the same server-side face encoder and save only the encrypted embedding.
- Accounts and a linked `StaffRegistrationRequest` record are created atomically with `pending` status. Public registration cannot create Admin or Super Admin accounts.
- Authorized reviewers open **Admin Dashboard → Staff Registration Requests** to **approve**, **reject with a reason**, **request corrections**, **suspend**, or **reactivate** accounts.
- Applicants asked for corrections can sign in with their password to access a 10-minute correction session only; rejected applicants see their decision reason without receiving an authenticated session.
- Sign-in for approved staff requires account approval, password verification, live face match, and a blink liveness challenge.
- Biometric deletion is available via authorized account deletion in **Admin → Users**.

### <img src="docs/assets/icons/database.svg" width="20" height="20" align="absmiddle" alt="" /> Migrating an Existing Database

Stop the application before running migrations with your configured `.env` and valid `ENCRYPTION_KEY`:

```bash
# macOS / Linux
python migrate_registration.py
python migrate_encryption.py
```

```powershell
# Windows PowerShell
.\.venv\Scripts\python.exe migrate_registration.py
.\.venv\Scripts\python.exe migrate_encryption.py
```

- `migrate_registration.py` creates a timestamped `.pre-registration-*.bak` backup beside your SQLite database, adds registration/request columns, and backfills existing pending requests. For an empty database, run `python migrate_db.py` (or start `python app.py` once) first.
- `migrate_encryption.py` encrypts legacy file-based face encodings. Both migrations are idempotent and safe to re-run.

> **Liveness Note:** The built-in blink check is a basic liveness signal—not production-grade presentation-attack detection. High-risk deployments should pair it with a dedicated anti-spoofing model or hardware-backed depth sensor.

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/users.svg" width="24" height="24" align="absmiddle" alt="" /> Roles & Permissions

| Role | Seeded Permissions | Capabilities |
| :--- | :--- | :--- |
| **Super Admin** | `all` | Full system access across users, students, logs, rules, geofences, emergency mode, and sync |
| **IT Admin** | `system_config`, `view_users`, `view_logs`, `manage_staff_requests` | System configuration, user/log inspection, and staff registration review |
| **Department Admin** | `manage_department`, `view_students`, `view_logs`, `manage_staff_requests` | Department management, student records, logs, and staff request review |
| **Faculty** | `view_students`, `manage_leaves` | Manage students and review leave requests |
| **Department Staff** | `view_students`, `manage_leaves` | Departmental student operations and leave management |
| **Proctor** | `monitor_batch` | Batch monitoring and oversight |
| **Student** | Student Portal | Face/Attend-IQ ID login, view notifications, apply/revoke leave |

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/route.svg" width="24" height="24" align="absmiddle" alt="" /> API & Blueprint Reference

| Blueprint | Prefix | Key Routes |
| :--- | :--- | :--- |
| `auth_bp` | `/` | `/login`, `/register`, `/registration/correction`, `/logout`, `/re_enroll`, `/api/registration/face-check`, `/api/staff-face-verify`, `/api/face-login`, `/api/admin-face-enroll/start`, `/photo/<user_type>/<user_id>` |
| `smart_login_bp` | `/` | `/api/global_face_login`, `/api/refresh_faces` |
| `admin_bp` | `/admin` | `/dashboard`, `/users`, `/staff-requests`, `/students`, `/students/bulk_add`, `/timetable`, `/logs`, `/leaves`, `/intruders`, `/location`, `/rules`, `/privacy`, `/emergency`, `/sync` |
| `staff_bp` | `/staff` | `/dashboard`, `/students`, `/students/add`, `/students/edit/<id>`, `/leaves`, `/logs` |
| `student_bp` | `/student` | `/login`, `/verify`, `/api/check_face`, `/login/password`, `/dashboard`, `/leave`, `/leaves`, `/leave/revoke/<id>` |
| `analytics_bp` | `/analytics` | `/dashboard`, `/export`, `/audit`, `/api/system_health`, `/api/anomalies`, `/api/bias_metrics` |
| `video_bp` | `/` | `/video_feed` |

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/database.svg" width="24" height="24" align="absmiddle" alt="" /> Database Schema Overview

Core SQLAlchemy models defined in [`models.py`](models.py):

| Model | Purpose |
| :--- | :--- |
| `Role`, `Permission` | Many-to-many RBAC definitions (`role_permissions` association table) |
| `User` | Staff & Admin accounts with encrypted `face_embedding`, status, and consent flags |
| `StaffRegistrationRequest` | Approval workflow state (`pending`, approved, rejected, correction) and reviewer metadata |
| `Student` | Student accounts indexed by unique `erp_id` (Attend-IQ ID), department, and contact details |
| `AccessLog` | Check-in/out records with attendance flags, class context, intruder snapshots, and cloud sync flag |
| `ClassSchedule` | Department timetables used to validate active class sessions |
| `DepartmentRule` | Per-department late/early-exit cutoffs, minimum attendance %, and anchor geofence |
| `LocationSettings`, `GeofenceZone` | Campus anchor radius and polygon micro-zone definitions |
| `Leave`, `Notification` | Student leave requests and automated attendance alerts |
| `AuditLog`, `SystemSettings` | Security/admin audit logs and global emergency mode toggle |
| `FaceAccuracyLog` | Biometric match distance, lighting condition, and camera telemetry |

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/folder.svg" width="24" height="24" align="absmiddle" alt="" /> Project Structure

```text
Attend-IQ/
├── app.py                     # Application factory, RBAC seeding & startup hooks
├── main.py                    # Minimal runner entry point
├── config.py                  # Environment & face-recognition configuration
├── models.py                  # SQLAlchemy ORM models
├── requirements.txt           # Python dependencies
├── run.sh                     # Auto-restarting startup shell script
├── create_admin.py            # First-time Super Admin CLI bootstrap
├── migrate_db.py              # Base database initializer
├── migrate_schema.py          # Incremental schema updater
├── migrate_registration.py    # Staff registration migration with SQLite backup
├── migrate_encryption.py      # Encrypt legacy file-based face encodings
│
├── routes/                    # Flask Blueprints
│   ├── auth.py                # Login, staff registration, correction & re-enrollment
│   ├── admin.py               # Admin dashboard, RBAC, geofence, emergency & sync
│   ├── staff.py               # Faculty/staff student & leave management
│   ├── student.py             # Student portal, face verify & leave actions
│   ├── smart_login.py         # Global auto-scan face login & cache refresh API
│   ├── analytics.py           # Reporting, audit logs, anomalies & bias metrics
│   └── video_feed.py          # Live camera streaming endpoint
│
├── utils/                     # Core utility modules
│   ├── face_handler.py        # Face encoding, matching & encryption helpers
│   ├── crypto.py              # Fernet AES helpers
│   ├── auth.py                # Authentication utilities
│   ├── access_control.py      # RBAC decorators & active class lookup
│   ├── email_sender.py        # Asynchronous SMTP alert sender
│   ├── geo.py                 # Distance & point-in-polygon geofence checks
│   ├── cloud_sync.py          # Background sync daemon
│   ├── credentials_logger.py  # Provisioning helper
│   └── logger.py              # Database & audit logger
│
├── templates/                 # Jinja2 HTML portals (admin, staff, student, auth)
├── static/                    # CSS, JS (`face_auth.js`), and background assets
├── tests/                     # Unit tests (registration migration & staff auth)
├── docs/assets/               # README banner, illustrations, diagrams & SVG icons
├── Documents/                 # PRD, Design Document & Tech Stack docs
├── authorized_faces/          # Enrolled face data (gitignored)
└── logs/                      # Application logs (gitignored)
```

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/play.svg" width="24" height="24" align="absmiddle" alt="" /> Running the Application

```bash
# Development server (port 5001)
python app.py

# Or auto-restarting shell loop:
bash run.sh
```

Open **`http://localhost:5001`** or **`http://127.0.0.1:5001`** in a modern browser and grant webcam & location permissions. Plain HTTP on a LAN IP and `file://` URLs are blocked by browser camera APIs—use **HTTPS** in production.

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/check-circle.svg" width="24" height="24" align="absmiddle" alt="" /> Testing & Verification

Run the built-in unit test suite with an isolated in-memory database:

```bash
python -m unittest discover -s tests -v
```

You can also inspect registered Flask routes using:

```bash
python verify_routes.py
```

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/alert.svg" width="24" height="24" align="absmiddle" alt="" /> Security & Privacy

Please read [**SECURITY.md**](SECURITY.md) for the complete security architecture, responsible disclosure process, known risks, and production hardening checklist.

- Passwords are hashed with `scrypt` via Werkzeug.
- Biometric face embeddings are encrypted at rest with Fernet AES (`ENCRYPTION_KEY`)—back up this key securely.
- Sensitive directories (`authorized_faces/`, `intruders/`, `intruder_captures/`, `logs/`, `instance/`) and `.env` / `*.db` files are excluded from Git.
- Always deploy behind **HTTPS** with `SESSION_COOKIE_SECURE=1` and `FLASK_DEBUG=0`, and consider migrating from SQLite to PostgreSQL for concurrent production workloads.

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/book.svg" width="24" height="24" align="absmiddle" alt="" /> Documentation

- [**PROJ_GUIDE.md**](PROJ_GUIDE.md) — Production requirements & strategies for maximizing face recognition accuracy.
- [**SECURITY.md**](SECURITY.md) — Security policy, vulnerability reporting & hardening checklist.
- [**Documents/**](Documents/) — Product Requirements Document (PRD), Design Document, and Tech Stack specifications (`.docx` & `.pdf`).

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/git-branch.svg" width="24" height="24" align="absmiddle" alt="" /> Contributing

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to your branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/file-text.svg" width="24" height="24" align="absmiddle" alt="" /> License

This project is licensed under the **MIT License** — see the [LICENSE](LICENSE) file for details.

<p align="center"><img src="docs/assets/divider.svg" width="100%" alt="" /></p>

## <img src="docs/assets/icons/mail.svg" width="24" height="24" align="absmiddle" alt="" /> Contact

**Shaurya Tiwari** — [@dr5t](https://github.com/dr5t)

Repository: [https://github.com/dr5t/Attend-IQ](https://github.com/dr5t/Attend-IQ)
