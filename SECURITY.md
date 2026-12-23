# Security Policy

## 🛡️ Attend-IQ Smart Attendance System — Security Guidelines

This document outlines the security architecture, policies, and practices for the Attend-IQ Smart Attendance System. It is intended for administrators, developers, and contributors who operate or maintain this system.

---

## ✅ Supported Versions

| Version | Supported |
|---|---|
| `main` (latest) | ✅ Actively maintained |
| Older branches | ❌ No security fixes |

---

## 🚨 Reporting a Vulnerability

**Do NOT open a public GitHub issue for security vulnerabilities.**

Please report security issues privately:

1. **Email**: [shauryatiwari347@gmail.com](mailto:shauryatiwari347@gmail.com)
2. **Subject line**: `[SECURITY] Attend-IQ Smart Attendance System - <brief description>`
3. Include:
   - A description of the vulnerability
   - Steps to reproduce
   - Potential impact
   - Any suggested fix (optional but appreciated)

We will acknowledge your report within **48 hours** and aim to release a patch within **7 days** for critical issues.

---

## 🔐 Security Architecture

### 1. Authentication

- **Password Hashing**: All passwords are hashed using `scrypt` via Werkzeug's `generate_password_hash`. Plaintext passwords are **never stored** in the database.
- **Session Management**: Flask-Login manages user sessions with a cryptographically signed `SECRET_KEY`.
- **Role-Based Access Control (RBAC)**: Every route is protected by decorators that enforce role permissions. Unauthorized access returns HTTP 403.

### 2. Face Recognition Security

- **Anti-Spoofing (Liveness Detection)**: The system implements blink detection and pose challenge verification to prevent 2D photo-based spoofing attacks.
- **Strict Tolerance**: Face matching uses a configurable tolerance (`FACE_TOLERANCE`, default `0.40`) — lower values mean stricter matching.
- **Intruder Capture**: Unrecognized faces are captured and flagged for administrator review.
- **Encrypted Face Encodings**: Face encoding files (`.pkl`) are stored only locally and are excluded from version control.

### 3. Data Encryption

- **AES Encryption (Fernet)**: Sensitive fields are encrypted at rest using the `cryptography` library's Fernet symmetric encryption.
- **Encryption Key**: The `ENCRYPTION_KEY` environment variable is required for decryption. Loss of this key means permanent data loss — **back it up securely**.

### 4. Environment & Secrets Management

- All secrets (`SECRET_KEY`, `ENCRYPTION_KEY`, `SENDER_PASSWORD`, API keys) **must** be stored in `.env` and never hardcoded.
- The `.env` file is excluded from version control by `.gitignore`.
- Use strong, randomly generated keys. For Flask's `SECRET_KEY`:
  ```bash
  python -c "import secrets; print(secrets.token_hex(32))"
  ```
- For the Fernet `ENCRYPTION_KEY`:
  ```bash
  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  ```

### 5. Database Security

- Database files (`.db`) are excluded from version control.
- For production deployments, migrate from SQLite to **PostgreSQL** with:
  - TLS-encrypted connections
  - A dedicated, least-privilege database user
  - Regular automated backups

### 6. Network Security

- Always run the application behind **HTTPS** in production (use Nginx + Let's Encrypt).
- Geolocation API requires HTTPS to function correctly.
- Bind the Flask server to `0.0.0.0` only in trusted network environments; restrict to `127.0.0.1` behind a reverse proxy.

### 7. File & Upload Security

- Face images and encodings are stored in `authorized_faces/` — this directory is excluded from Git.
- Intruder captures are stored in `intruder_captures/` and `intruders/` — also excluded from Git.

---

## ⚠️ Known Risks & Mitigations

| Risk | Mitigation |
|---|---|
| Stolen session cookie | Set `SESSION_COOKIE_SECURE=True` and `SESSION_COOKIE_HTTPONLY=True` in production |
| Brute-force login | Implement `Flask-Limiter` for rate limiting on `/login` routes |
| Photo spoofing attack | Liveness detection is enabled; for high-security, add 3D depth sensing |
| SQL Injection | SQLAlchemy ORM is used throughout — raw SQL is avoided |
| XSS | Jinja2 auto-escaping is enabled by default |
| CSRF | Add `Flask-WTF` CSRF protection to all state-changing forms |
| Exposed credentials file | `Uid and passwords.csh` is excluded from Git via `.gitignore` |

---

## 🔒 Production Hardening Checklist

Before deploying to production, ensure all of the following are completed:

- [ ] `SECRET_KEY` is a random 256-bit value (not the development default)
- [ ] `ENCRYPTION_KEY` is securely backed up offline
- [ ] `DEBUG=False` is set (never run Flask with `debug=True` in production)
- [ ] HTTPS is enforced via Nginx or a load balancer
- [ ] Database migrated from SQLite to PostgreSQL with TLS
- [ ] `authorized_faces/` is backed up securely and not exposed via the web server
- [ ] `logs/` directory is monitored for anomalies
- [ ] Rate limiting is enabled on authentication endpoints
- [ ] CSRF protection is enabled on all POST forms
- [ ] Email sender uses an **App Password** (not your primary account password)
- [ ] Server firewall allows only ports 80, 443, and your SSH port

---

## 📋 Sensitive Files (Never Commit These)

The following are **explicitly excluded** from version control:

```
.env                    # All secrets and API keys
*.db                    # SQLite database files
Uid and passwords.csh   # Credential recovery log
*.csh                   # Any credential shell files
authorized_faces/       # Biometric face encodings
intruders/              # Intruder capture images
intruder_captures/      # Intruder capture images
logs/                   # Application logs
instance/               # Flask instance folder
```

---

## 📜 License

This security policy applies to the Attend-IQ Smart Attendance System project, licensed under the [MIT License](LICENSE).
