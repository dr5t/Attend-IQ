import hashlib
import hmac
import html
import math
import os
import random
import re
import secrets
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any

import face_recognition
import numpy as np
from flask import (
    Blueprint,
    Response,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from config import TOLERANCE
from models import AuditLog, StaffRegistrationRequest, Student, User, db
from utils.face_handler import (
    assess_frame,
    decrypt_face_embedding,
    encrypt_face_embedding,
    extract_face_embedding,
    face_cache,
    find_duplicate,
    fresh_frame,
    invalidate_face_cache,
    load_active_admin,
    load_user_face_embedding,
    save_face_encoding,
)

auth_bp = Blueprint('auth', __name__)


def _utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _utc_timestamp():
    return datetime.now(timezone.utc).timestamp()


def _csrf_token():
    token = session.get('_csrf_token')
    if not token:
        token = secrets.token_urlsafe(32)
        session['_csrf_token'] = token
    return token


def _valid_csrf_token():
    expected = session.get('_csrf_token', '')
    supplied = request.headers.get('X-CSRF-Token') or request.form.get('csrf_token', '')
    return bool(expected and supplied and hmac.compare_digest(expected, supplied))


ADMIN_ROLES = ('Super Admin', 'IT Admin', 'Department Admin')


def _needs_camera(user):
    return (user.role in ADMIN_ROLES and user.registration_method in (None, 'awaiting_camera')
            and not user.face_embedding and not user.face_encoding_path)


def _admin_login(user, method):
    session.clear()
    login_user(user, fresh=True)
    session.permanent = True
    db.session.add(AuditLog(user_name=user.username, role=user.role, action=method))
    db.session.commit()
    return url_for('auth.re_enroll') if user.requires_reenrollment else _staff_redirect(user)


AUTH_RATE = {}
AUTH_LOCK = threading.Lock()
AUTH_WINDOW = 900
AUTH_LOCKOUT = 300
AUTH_MAX_FAILURES = 5


def _rate_blocked(key):
    now = time.time()
    with AUTH_LOCK:
        failures, locked_until = AUTH_RATE.get(key, ([], 0))
        failures = [stamp for stamp in failures if now - stamp < AUTH_WINDOW]
        if locked_until > now:
            AUTH_RATE[key] = (failures, locked_until)
            return int(locked_until - now)
        AUTH_RATE[key] = (failures, 0)
        return 0


def _rate_failure(key):
    now = time.time()
    with AUTH_LOCK:
        failures, _ = AUTH_RATE.get(key, ([], 0))
        failures = [stamp for stamp in failures if now - stamp < AUTH_WINDOW] + [now]
        AUTH_RATE[key] = (failures, now + AUTH_LOCKOUT if len(failures) >= AUTH_MAX_FAILURES else 0)
        return AUTH_RATE[key][1] > now


def _rate_reset(key):
    with AUTH_LOCK:
        AUTH_RATE.pop(key, None)


def _client_key(scope):
    forwarded = request.headers.get('X-Forwarded-For', '')
    return f"{scope}:{(forwarded.split(',')[0].strip() or request.remote_addr)}"


CHALLENGE_KINDS = ('left', 'right', 'up', 'down')
POSE_PROMPTS = {'front': 'look straight ahead', 'left': 'turn your head left', 'right': 'turn your head right', 'up': 'look up', 'down': 'look down'}


def _live_challenge(encoding, rgb, location, kind, user_id):
    state = session.get(f'{kind}_challenge')
    if not state or state.get('user') != user_id:
        return 'error', 'Verification session expired. Retry.'
    if state.get('expires', 0) < time.time():
        session.pop(f'{kind}_challenge', None)
        return 'error', 'Verification timed out. Retry the camera.'
    if state['step'] > 0:
        try:
            stored = decrypt_face_embedding(bytes.fromhex(state['encoding']))
        except Exception:
            session.pop(f'{kind}_challenge', None)
            return 'error', 'Verification session expired. Retry.'
        if float(face_recognition.face_distance([stored], encoding)[0]) > max(0.5, TOLERANCE):
            session.pop(f'{kind}_challenge', None)
            return 'fail', 'Face changed during verification. Start again.'
    current = 'front' if state['step'] == 0 else state['poses'][state['step'] - 1]
    landmarks = face_recognition.face_landmarks(rgb, [location])
    if not landmarks:
        return 'challenge', f"Keep your face in view and {POSE_PROMPTS[current]}."
    if not _pose_matches(landmarks[0], current):
        return 'challenge', f"{POSE_PROMPTS[current].capitalize()}, keeping your whole face inside the guide."
    state['step'] += 1
    if state['step'] > len(state['poses']):
        session.pop(f'{kind}_challenge', None)
        return 'verified', ''
    session[f'{kind}_challenge'] = state
    next_pose = state['poses'][state['step'] - 1]
    if state['step'] == len(state['poses']):
        return 'challenge', f"Good. Now {POSE_PROMPTS[next_pose]} to finish."
    return 'challenge', f"Centered. Now {POSE_PROMPTS[next_pose]}."


def _start_challenge(kind, user_id, encoding):
    poses = random.sample(CHALLENGE_KINDS, 2)
    session[f'{kind}_challenge'] = {
        'id': secrets.token_hex(16), 'user': user_id, 'poses': poses, 'step': 0,
        'expires': time.time() + 45, 'encoding': encrypt_face_embedding(encoding).hex(),
    }
    return 'Hold still and look straight ahead.'


def _pose_matches(landmarks, pose):
    nose = np.mean(landmarks['nose_tip'], axis=0)
    left_eye = np.mean(landmarks['left_eye'], axis=0)
    right_eye = np.mean(landmarks['right_eye'], axis=0)
    chin = np.mean(landmarks['chin'], axis=0)
    span = float(right_eye[0] - left_eye[0]) or 1.0
    yaw = float((nose[0] - left_eye[0]) - (right_eye[0] - nose[0])) / span
    eye_to_nose = float(nose[1] - (left_eye[1] + right_eye[1]) / 2)
    nose_to_chin = float(chin[1] - nose[1]) or 1.0
    pitch = eye_to_nose / nose_to_chin
    if pose == 'left':
        return yaw > 0.18
    if pose == 'right':
        return yaw < -0.18
    if pose == 'up':
        return pitch < 0.48
    if pose == 'down':
        return pitch > 0.95
    return abs(yaw) < 0.18 and 0.5 < pitch < 0.95


def admin_face_login(user_id, encoding, rgb, location) -> dict[str, Any]:
    user = load_active_admin(user_id)
    if user is None:
        session.pop('face_challenge', None)
        session.pop('face_match_id', None)
        return dict(status='error', code='account_blocked', message='This account cannot sign in. Use the sign-in form.')
    state = session.get('face_challenge')
    active_challenge = bool(state and state.get('user') == user.id and state.get('expires', 0) >= time.time())
    known = load_user_face_embedding(user)
    allowed_distance = max(0.5, TOLERANCE) if active_challenge else TOLERANCE
    if known is None or float(face_recognition.face_distance([known], encoding)[0]) > allowed_distance:
        session.pop('face_challenge', None)
        session.pop('face_match_id', None)
        return dict(status='fail', code='not_found', message='Face not recognized. Retry or use password login.')
    if not active_challenge:
        if request.form.get('start') != '1':
            session['face_match_id'] = user.id
            return dict(status='redirect', url=url_for('auth.login', face=1))
        prompt = _start_challenge('face', user.id, encoding)
        return dict(status='challenge', step='liveness', message=prompt)
    result, message = _live_challenge(encoding, rgb, location, 'face', user.id)
    if result == 'error':
        return dict(status='error', code='timeout', message=message)
    if result == 'fail':
        return dict(status='fail', code='face_changed', message=message)
    if result == 'challenge':
        return dict(status='challenge', step='liveness', message=message)
    if result != 'verified':
        return dict(status='fail', code='verification_failed', message='Verification could not be completed. Retry.')
    return dict(status='success', redirect=_admin_login(user, 'Admin live face sign-in'))


def _enroll_admin(user, encoding, rgb, location) -> tuple[dict[str, Any], int]:
    if request.form.get('consent') != 'yes':
        return dict(status='error', message='Confirm biometric consent first.'), 400
    if not session.get('enroll_challenge') or session['enroll_challenge'].get('user') != user.id:
        _start_challenge('enroll', user.id, encoding)
    result, message = _live_challenge(encoding, rgb, location, 'enroll', user.id)
    if result == 'error':
        session.pop('enroll_challenge', None)
        return dict(status='error', message=message), 400
    if result == 'fail':
        session.pop('enroll_challenge', None)
        return dict(status='fail', code='face_changed', message=message), 400
    if result == 'challenge':
        return dict(status='challenge', step='liveness', message=message), 200
    if result != 'verified':
        session.pop('enroll_challenge', None)
        return dict(status='error', message='Verification could not be completed. Retry.'), 400
    duplicates = find_duplicate(encoding, exclude_id=user.id)
    if duplicates:
        session.pop('enroll_challenge', None)
        return dict(status='error', code='duplicate', message='This face is already registered to another account. Contact the Super Admin.'), 409
    encrypted = encrypt_face_embedding(encoding)
    changed = User.query.filter_by(id=user.id, face_embedding=None, face_encoding_path=None,
                                   password_hash=user.password_hash, account_status=user.account_status) \
        .update({
            User.face_embedding: encrypted,
            User.registration_method: 'live_camera',
            User.registered_at: _utc_now(),
            User.biometric_consent: True,
        })
    if changed != 1:
        db.session.rollback()
        return dict(status='error', message='Account changed. Sign in again.'), 409
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        return dict(status='error', message='This face is already registered to another account.'), 409
    invalidate_face_cache()
    return dict(status='success', redirect=_admin_login(user, 'Admin live face registration')), 200


def _staff_redirect(user):
    if not hasattr(user, 'role'):
        return url_for('student.dashboard')
    if user.role.lower() in ['super admin', 'it admin', 'department admin', 'admin']:
        return url_for('admin.dashboard')
    return url_for('staff.dashboard')


def _oversized_image_request():
    return request.content_length is not None and request.content_length > 6 * 1024 * 1024

@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(_staff_redirect(current_user))

    if request.method == 'POST' or request.args.get('cancel'):
        for key in ('camera_reference', 'camera_expiry', 'enroll_blink', 'pending_staff_user_id', 'face_challenge', 'enroll_challenge', 'face_match_id', 'staff_challenge'):
            session.pop(key, None)
    if request.args.get('face'):
        session.pop('face_challenge', None)
        session.pop('face_match_id', None)
    pending_user_id = session.get('pending_staff_user_id')
    if request.method == 'POST':
        if not _valid_csrf_token():
            flash('Your sign-in form expired. Please try again.')
            return render_template('login.html', role_type='Staff', csrf_token=_csrf_token())
        session.pop('pending_staff_user_id', None)
        session.pop('staff_face_liveness', None)
        session.pop('staff_face_attempts', None)
        session.pop('pending_correction_user_id', None)
        session.pop('pending_correction_expires_at', None)
        pending_user_id = None

        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        rate_key = _client_key('password')
        wait = _rate_blocked(rate_key)
        if wait:
            flash(f'Too many failed attempts. Try again in {wait} seconds.')
            return render_template('login.html', role_type='Staff', csrf_token=_csrf_token()), 429
        user = User.query.filter(or_(User.username == username, User.email == username.lower())).first()
        if not user or not check_password_hash(user.password_hash, password):
            if _rate_failure(rate_key):
                db.session.add(AuditLog(user_name=(username or 'unknown')[:150], role='unknown',
                                        action='Password sign-in locked', details='Repeated failed attempts'))
                db.session.commit()
            flash('Invalid username or password.')
        elif user.account_status == 'pending':
            _rate_reset(rate_key)
            flash('Your registration request is awaiting administrator approval.')
        elif user.account_status == 'needs_correction':
            _rate_reset(rate_key)
            registration_request = StaffRegistrationRequest.query.filter_by(user_id=user.id).first()
            if registration_request and registration_request.status == 'needs_correction':
                session['pending_correction_user_id'] = user.id
                session['pending_correction_expires_at'] = int(_utc_timestamp()) + 600
                return render_template(
                    'registration_correction.html', registration_request=registration_request,
                    applicant=user, csrf_token=_csrf_token()
                )
            flash('Your registration needs correction. Contact an administrator.')
        elif user.account_status == 'rejected':
            _rate_reset(rate_key)
            registration_request = StaffRegistrationRequest.query.filter_by(user_id=user.id).first()
            reason = registration_request.rejection_reason if registration_request else None
            flash(f'Your staff registration was rejected. {reason or "Contact an administrator for details."}')
        elif user.account_status not in ('active', 'approved'):
            _rate_reset(rate_key)
            flash('This account is not approved or has been disabled.')
        elif _needs_camera(user):
            _rate_reset(rate_key)
            session['pending_staff_user_id'] = user.id
            session['camera_expiry'] = time.time() + 300
            pending_user_id = user.id
        elif user.role in ADMIN_ROLES:
            _rate_reset(rate_key)
            return redirect(_admin_login(user, 'Admin password sign-in'))
        elif not user.face_embedding and not user.face_encoding_path:
            flash('No face is registered for this account. Contact an authorized administrator.')
        else:
            try:
                if load_user_face_embedding(user) is None:
                    raise ValueError('Missing face embedding')
            except Exception:
                flash('The registered face is unavailable. Contact an authorized administrator.')
            else:
                _rate_reset(rate_key)
                session.pop('pending_staff_user_id', None)
                session['pending_staff_user_id'] = user.id
                session['staff_face_liveness'] = 'await_close'
                session['staff_face_attempts'] = 0
                pending_user_id = user.id
                if user.account_status == 'approved':
                    flash('Your registration has been approved. Complete live face verification to sign in.')

    role_type = request.args.get('role', 'Staff').capitalize()
    pending_user = None
    if pending_user_id and request.args.get('enroll'):
        pending_user = db.session.get(User, pending_user_id)
        if pending_user and _needs_camera(pending_user):
            return render_template('login.html', role_type='Staff', csrf_token=_csrf_token(),
                                   pending_verification=True, enrolling=True,
                                   pending_username=pending_user.username)
    if pending_user_id:
        pending_user = db.session.get(User, pending_user_id)
        if not pending_user or pending_user.account_status not in ('active', 'approved'):
            session.pop('pending_staff_user_id', None)
            session.pop('staff_face_liveness', None)
            pending_user_id = None
            pending_user = None
        else:
            role_type = 'Staff'
    return render_template(
        'login.html', role_type=role_type, csrf_token=_csrf_token(),
        pending_verification=bool(pending_user_id),
        enrolling=bool(pending_user and _needs_camera(pending_user)),
        pending_username=pending_user.username if pending_user else ''
    )


@auth_bp.route('/register', methods=['GET', 'POST'])
def register_staff():
    if current_user.is_authenticated:
        return redirect(_staff_redirect(current_user))
    if request.method == 'POST':
        if _oversized_image_request():
            flash('Image upload must be no larger than 5 MB.')
            return render_template('registration.html', csrf_token=_csrf_token()), 413
        if not _valid_csrf_token():
            flash('Your registration form expired. Please try again.')
            return render_template('registration.html', csrf_token=_csrf_token())

        full_name = request.form.get('full_name', '').strip()
        email = request.form.get('email', '').strip().lower()
        employee_id = request.form.get('employee_id', '').strip()
        department = request.form.get('department', '').strip()
        designation = request.form.get('designation', '').strip()
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')
        method = request.form.get('registration_method', '')
        photo = request.files.get('photo')

        if designation not in ('Faculty', 'Department Staff'):
            flash('Admin accounts can only be created by an authorized administrator.')
        elif not all((full_name, email, employee_id, department, username)):
            flash('Complete all required profile fields.')
        elif len(full_name) > 150 or len(email) > 254 or len(employee_id) > 80 or len(department) > 100 or len(username) > 150:
            flash('One or more fields exceed the allowed length.')
        elif not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            flash('Enter a valid official email address.')
        elif len(password) < 8:
            flash('Password must contain at least 8 characters.')
        elif password != confirm_password:
            flash('Passwords do not match.')
        elif request.form.get('biometric_consent') != 'on':
            flash('Consent is required to collect and verify your face embedding.')
        elif method not in ('photo_upload', 'live_camera') or not photo or not photo.filename:
            flash('Upload a photo or capture a face using the camera.')
        elif os.path.splitext(photo.filename)[1].lower() not in ('.jpg', '.jpeg', '.png'):
            flash('Choose a JPG, JPEG, or PNG image.')
        elif User.query.filter((User.username == username) | (User.email == email) | (User.employee_id == employee_id)).first():
            flash('Username, email, or employee ID is already registered.')
        else:
            try:
                image_bytes = photo.read()
                encoding, _, _, _ = extract_face_embedding(image_bytes)
                encrypted_embedding = encrypt_face_embedding(encoding)
                user = User(
                    username=username,
                    password_hash=generate_password_hash(password),
                    role=designation,
                    full_name=full_name,
                    email=email,
                    employee_id=employee_id,
                    department=department,
                    designation=designation,
                    face_embedding=encrypted_embedding,
                    registration_method=method,
                    registered_at=_utc_now(),
                    account_status='pending',
                    biometric_consent=True,
                )
                db.session.add(user)
                db.session.flush()
                registration_request = StaffRegistrationRequest(
                    request_code=str(uuid.uuid4()),
                    user_id=user.id,
                    status='pending',
                    submitted_at=_utc_now(),
                )
                db.session.add(registration_request)
                db.session.add(AuditLog(
                    user_name=user.username,
                    role=user.role,
                    action='Staff registration submitted',
                    details=f'Request {registration_request.request_code}',
                ))
                db.session.commit()
                flash('Your registration request has been submitted successfully. Please wait for Admin approval.')
                return redirect(url_for('auth.login'))
            except ValueError as error:
                db.session.rollback()
                flash(str(error))
            except IntegrityError:
                db.session.rollback()
                flash('Username, email, or employee ID is already registered.')
            except Exception:
                db.session.rollback()
                flash('Registration could not be completed. Check the server encryption configuration and try again.')

    return render_template('registration.html', csrf_token=_csrf_token())


@auth_bp.route('/registration/correction', methods=['GET', 'POST'])
def registration_correction():
    user_id = session.get('pending_correction_user_id')
    applicant = db.session.get(User, user_id) if user_id else None
    expires_at = session.get('pending_correction_expires_at', 0)
    if not applicant or applicant.role not in ('Faculty', 'Department Staff') or _utc_timestamp() > expires_at:
        session.pop('pending_correction_user_id', None)
        session.pop('pending_correction_expires_at', None)
        return redirect(url_for('auth.login'))
    registration_request = StaffRegistrationRequest.query.filter_by(user_id=applicant.id).first_or_404()
    if applicant.account_status != 'needs_correction' or registration_request.status != 'needs_correction':
        return 'No correction is currently requested', 409

    if request.method == 'POST':
        if not _valid_csrf_token():
            return 'Invalid CSRF token', 400
        full_name = request.form.get('full_name', '').strip()
        email = request.form.get('email', '').strip().lower()
        employee_id = request.form.get('employee_id', '').strip()
        department = request.form.get('department', '').strip()
        username = request.form.get('username', '').strip()
        if not all((full_name, email, employee_id, department, username)):
            flash('Complete all required fields.')
        elif not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            flash('Enter a valid official email address.')
        elif len(full_name) > 150 or len(email) > 254 or len(employee_id) > 80 or len(department) > 100 or len(username) > 150:
            flash('One or more fields exceed the allowed length.')
        elif User.query.filter(or_(
            (User.username == username) & (User.id != applicant.id),
            (User.email == email) & (User.id != applicant.id),
            (User.employee_id == employee_id) & (User.id != applicant.id),
        )).first():
            flash('Username, email, or employee ID is already in use.')
        else:
            photo = request.files.get('photo')
            new_embedding = None
            if photo and photo.filename:
                if _oversized_image_request() or os.path.splitext(photo.filename)[1].lower() not in ('.jpg', '.jpeg', '.png'):
                    flash('Choose a JPG, JPEG, or PNG image no larger than 5 MB.')
                    return render_template('registration_correction.html', registration_request=registration_request, applicant=applicant, csrf_token=_csrf_token())
                try:
                    encoding, _, _, _ = extract_face_embedding(photo.read())
                    new_embedding = encrypt_face_embedding(encoding)
                except ValueError as error:
                    flash(str(error))
                    return render_template('registration_correction.html', registration_request=registration_request, applicant=applicant, csrf_token=_csrf_token())
                except Exception:
                    flash('Could not process the uploaded image. Try again.')
                    return render_template('registration_correction.html', registration_request=registration_request, applicant=applicant, csrf_token=_csrf_token())
            applicant.full_name = full_name
            applicant.email = email
            applicant.employee_id = employee_id
            applicant.department = department
            applicant.username = username
            if new_embedding is not None:
                applicant.face_embedding = new_embedding
                applicant.face_encoding_path = None
                applicant.registration_method = 'photo_upload'
            applicant.account_status = 'pending'
            registration_request.status = 'pending'
            registration_request.submitted_at = _utc_now()
            registration_request.reviewed_by_admin_id = None
            registration_request.reviewed_at = None
            registration_request.correction_message = None
            db.session.add(applicant)
            db.session.add(registration_request)
            db.session.add(AuditLog(
                user_name=applicant.username,
                role=applicant.role,
                action='Resubmitted staff registration correction',
                details=f'Request {registration_request.request_code}',
            ))
            try:
                db.session.commit()
            except Exception:
                db.session.rollback()
                flash('Could not save your correction. Username, email, or employee ID may already be in use.')
                return render_template('registration_correction.html', registration_request=registration_request, applicant=applicant, csrf_token=_csrf_token())
            session.pop('pending_correction_user_id', None)
            session.pop('pending_correction_expires_at', None)
            flash('Your corrected registration request has been resubmitted for Admin approval.')
            return redirect(url_for('auth.login'))

    return render_template('registration_correction.html', registration_request=registration_request, applicant=applicant, csrf_token=_csrf_token())


@auth_bp.route('/api/registration/face-check', methods=['POST'])
def registration_face_check():
    if not _valid_csrf_token():
        return jsonify(status='error', message='Form expired. Reload the page and try again.'), 400
    if request.form.get('biometric_consent') != 'on':
        return jsonify(status='error', message='Consent is required before face image processing.'), 403
    if _oversized_image_request():
        return jsonify(status='error', message='Image upload must be no larger than 5 MB.'), 413
    photo = request.files.get('photo')
    if not photo:
        return jsonify(status='error', message='No image received.'), 400
    try:
        _, location, width, height = extract_face_embedding(photo.read())
        top, right, bottom, left = location
        return jsonify(status='success', face_count=1, box=[left, top, right, bottom], width=width, height=height)
    except ValueError as error:
        return jsonify(status='fail', face_count=0, message=str(error)), 400
    except Exception:
        return jsonify(status='error', message='Could not process the image.'), 400


@auth_bp.route('/api/staff-face-verify', methods=['POST'])
def verify_staff_face():
    if not _valid_csrf_token():
        return jsonify(status='error', message='Verification expired. Reload the page.'), 400
    if _oversized_image_request():
        return jsonify(status='error', message='Camera frame is too large.'), 413
    user_id = session.get('pending_staff_user_id')
    user = db.session.get(User, user_id) if user_id else None
    if not user or user.account_status not in ('active', 'approved'):
        return jsonify(status='error', message='Sign in with your password first.'), 401
    if session.get('camera_expiry') or _needs_camera(user):
        if not _needs_camera(user) or session.get('camera_expiry', 0) < time.time():
            session.clear()
            return jsonify(status='error', message='Registration expired. Sign in again.'), 401
    photo = request.files.get('photo')
    if not photo:
        return jsonify(status='fail', message='No camera image received.'), 400

    try:
        captured_at = request.form.get('captured_at')
        rgb_image = fresh_frame(photo.read(), captured_at)
        encoding, issue, _, location = assess_frame(rgb_image)
        if issue or encoding is None or location is None:
            return jsonify(status='fail', code='quality', message=issue or 'Face could not be detected.'), 200
        top, right, bottom, left = location
        box = [left, top, right, bottom]
        if _needs_camera(user):
            reply = _enroll_admin(user, encoding, rgb_image, location)
        else:
            staff_state = session.get('staff_challenge')
            active_challenge = bool(
                staff_state and staff_state.get('user') == user.id and staff_state.get('expires', 0) >= time.time()
            )
            allowed_distance = max(0.5, TOLERANCE) if active_challenge else TOLERANCE
            known_encoding = load_user_face_embedding(user)
            if known_encoding is None or float(face_recognition.face_distance([known_encoding], encoding)[0]) > allowed_distance:
                attempts = session.get('staff_face_attempts', 0) + 1
                session['staff_face_attempts'] = attempts
                if attempts >= 8:
                    session.pop('pending_staff_user_id', None)
                    session.pop('staff_face_liveness', None)
                    session.pop('staff_challenge', None)
                    session.pop('staff_face_attempts', None)
                    return jsonify(status='error', message='Too many failed attempts. Start sign-in again.'), 401
                return jsonify(status='fail', message='Face did not match. Adjust your position and try again.'), 200
            reply = None
        if reply is not None:
            body, code = reply if isinstance(reply, tuple) else (reply, 200)
            body['box'] = box
            return jsonify(body), code

        if not session.get('staff_challenge') or session['staff_challenge'].get('user') != user.id:
            _start_challenge('staff', user.id, encoding)
        result, message = _live_challenge(encoding, rgb_image, location, 'staff', user.id)
        if result == 'challenge':
            return jsonify(status='challenge', message=message, box=box), 200
        if result == 'fail':
            session.pop('staff_challenge', None)
            session.pop('pending_staff_user_id', None)
            return jsonify(status='fail', code='face_changed', message=message, box=box), 200
        if result != 'verified':
            return jsonify(status='error', message=message or 'Verification could not be completed. Retry.', box=box), 200
        session.clear()
        login_user(user, fresh=True)
        session.permanent = True
        db.session.add(AuditLog(user_name=user.username, role=user.role, action='Password and live face sign-in'))
        db.session.commit()
        redirect_url = url_for('auth.re_enroll') if user.requires_reenrollment else _staff_redirect(user)
        return jsonify(status='success', redirect=redirect_url, box=box), 200
    except ValueError as error:
        return jsonify(status='fail', message=str(error)), 200
    except Exception:
        return jsonify(status='error', message='Face verification could not be completed.'), 400

@auth_bp.route('/api/face-login', methods=['POST'])
def api_face_login():
    if not _valid_csrf_token():
        return jsonify(status='error', message='Session expired. Reload this page.'), 400
    if current_user.is_authenticated:
        return jsonify(status='success', redirect=_staff_redirect(current_user)), 200
    if _oversized_image_request():
        return jsonify(status='error', message='Camera frame is too large.'), 413
    rate_key = _client_key('face')
    wait = _rate_blocked(rate_key)
    if wait:
        return jsonify(status='error', code='locked', message=f'Too many attempts. Try again in {wait} seconds.'), 429
    photo = request.files.get('photo')
    if not photo:
        return jsonify(status='fail', message='No camera frame received.'), 400
    try:
        rgb = fresh_frame(photo.read(), request.form.get('captured_at'))
        encoding, issue, _, location = assess_frame(rgb)
        if issue or encoding is None or location is None:
            return jsonify(status='fail', code='quality', message=issue or 'Face could not be detected.'), 200
    except ValueError as error:
        return jsonify(status='fail', message=str(error)), 200
    except Exception:
        return jsonify(status='error', message='Face verification could not be completed.'), 400

    entries = face_cache()
    matched_id = None
    if entries:
        ids = list(entries)
        distances = face_recognition.face_distance([entries[i] for i in ids], encoding)
        room = session.get('face_match_id')
        state = session.get('face_challenge')
        if room and state and state.get('user') == room and room in ids and float(distances[ids.index(room)]) <= max(0.5, TOLERANCE):
            matched_id = room
        else:
            order = np.argsort(distances)
            if not math.isfinite(float(distances[order[0]])) or float(distances[order[0]]) > TOLERANCE:
                if _rate_failure(rate_key):
                    return jsonify(status='error', code='locked', message='Too many attempts. Try again later.'), 429
                return jsonify(status='fail', code='not_found', message='Face not recognized. Retry or use password login.'), 200
            if len(order) > 1 and float(distances[order[1]]) - float(distances[order[0]]) < 0.05:
                return jsonify(status='fail', code='ambiguous', message='Multiple possible matches. Use password login instead.'), 200
            matched_id = ids[int(order[0])]

    if matched_id is None:
        if _rate_failure(rate_key):
            return jsonify(status='error', code='locked', message='Too many attempts. Try again later.'), 429
        return jsonify(status='fail', code='not_found', message='Face not recognized. Retry or use password login.'), 200

    top, right, bottom, left = location
    box = [left, top, right, bottom]
    result = admin_face_login(matched_id, encoding, rgb, location)
    result['box'] = box
    if result.get('status') == 'fail':
        if _rate_failure(rate_key):
            return jsonify(status='error', code='locked', message='Too many attempts. Try again later.'), 429
    elif result.get('status') == 'success':
        _rate_reset(rate_key)
    return jsonify(result), 200


@auth_bp.route('/api/admin-face-enroll/start', methods=['POST'])
@login_required
def api_admin_enroll_start():
    if not _valid_csrf_token():
        return jsonify(status='error', message='Session expired. Reload this page.'), 400
    if not isinstance(current_user, User):
        return jsonify(status='error', message='This account cannot re-register.'), 403
    user = load_active_admin(current_user.id)
    if user is None:
        return jsonify(status='error', message='This account cannot re-register.'), 403
    if request.form.get('consent') != 'yes':
        return jsonify(status='error', message='Confirm biometric consent first.'), 400
    return jsonify(status='success', message='Place your face inside the guide.'), 200


@auth_bp.route('/logout')
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for('index'))

@auth_bp.route('/re_enroll', methods=['GET', 'POST'])
@login_required
def re_enroll():
    if not getattr(current_user, 'requires_reenrollment', False):
        if hasattr(current_user, 'role'):
            if current_user.role.lower() in ['super admin', 'it admin', 'department admin', 'admin']:
                return redirect(url_for('admin.dashboard'))
            else:
                return redirect(url_for('staff.dashboard'))
        return redirect(url_for('student.dashboard'))

    if request.method == 'POST':
        if not _valid_csrf_token():
            return jsonify({'status': 'fail', 'message': 'Invalid security token. Reload the page.'}), 400
        if _oversized_image_request():
            return jsonify({'status': 'fail', 'message': 'Image upload must be no larger than 5 MB.'}), 413
        if 'photo' not in request.files:
            return jsonify({'status': 'fail', 'message': 'No photo provided.'}), 400

        file = request.files['photo']
        if not file or not file.filename:
            return jsonify({'status': 'fail', 'message': 'No photo selected'}), 400
        if os.path.splitext(file.filename)[1].lower() not in ('.jpg', '.jpeg', '.png'):
            return jsonify({'status': 'fail', 'message': 'Choose a JPG, JPEG, or PNG image.'}), 400

        if isinstance(current_user, User):
            try:
                encoding, _, _, _ = extract_face_embedding(file.read())
                if find_duplicate(encoding, exclude_id=current_user.id):
                    return jsonify({'status': 'fail', 'code': 'duplicate', 'message': 'This face is already registered to another account. Contact the Super Admin.'}), 409
                encrypted_embedding = encrypt_face_embedding(encoding)
                current_user.face_embedding = encrypted_embedding
                current_user.face_encoding_path = None
                current_user.registration_method = 'live_camera'
                current_user.biometric_consent = True
                current_user.requires_reenrollment = False
                current_user.registered_at = _utc_now()
                db.session.add(AuditLog(
                    user_name=current_user.username,
                    role=current_user.role,
                    action='Face re-enrollment completed',
                ))
                db.session.commit()
                invalidate_face_cache()
            except ValueError as error:
                db.session.rollback()
                return jsonify({'status': 'fail', 'message': str(error)}), 400
            except Exception:
                db.session.rollback()
                return jsonify({'status': 'error', 'message': 'Face re-enrollment could not be completed.'}), 400
        else:
            us_id = current_user.erp_id
            filename = secure_filename(f"{current_user.name}_{us_id}_reenroll.jpg")
            temp_path = os.path.join(tempfile.gettempdir(), filename)
            try:
                file.save(temp_path)
                pkl_path = save_face_encoding(temp_path, 'student', f"reenroll_{us_id}")
                if not pkl_path:
                    return jsonify({'status': 'fail', 'message': 'Face not detected clearly. Try again.'}), 400
                current_user.face_encoding_path = pkl_path
                current_user.requires_reenrollment = False
                db.session.commit()
            except Exception:
                db.session.rollback()
                if os.path.exists(temp_path):
                    try:
                        os.remove(temp_path)
                    except OSError:
                        pass
                return jsonify({'status': 'error', 'message': 'Face re-enrollment could not be completed.'}), 400

        try:
            from routes.smart_login import refresh_face_cache
            refresh_face_cache()
        except Exception:
            pass

        return jsonify({'status': 'success', 'redirect': _staff_redirect(current_user)})

    return render_template('re_enroll.html')

@auth_bp.route('/face_login', methods=['POST'])
def face_login():
    return jsonify({'status': 'fail', 'message': 'Staff sign-in requires both password and live face verification.'}), 403

_AVATAR_GRADIENTS = (
    ('#06b6d4', '#6366f1'),
    ('#10b981', '#0ea5e9'),
    ('#8b5cf6', '#ec4899'),
    ('#3b82f6', '#06b6d4'),
    ('#f59e0b', '#ef4444'),
    ('#6366f1', '#14b8a6'),
)

_HONORIFICS = {'dr', 'prof', 'mr', 'mrs', 'ms', 'mx'}


def _extract_initials(name):
    tokens = [t for t in re.split(r'[\s_.-]+', (name or '').strip()) if t]
    while len(tokens) > 1 and tokens[0].lower() in _HONORIFICS:
        tokens.pop(0)
    if not tokens:
        return 'U'
    if len(tokens) == 1:
        return tokens[0][:2].upper()
    return (tokens[0][0] + tokens[-1][0]).upper()


def _generate_initials_avatar_svg(name, seed=''):
    initials = html.escape(_extract_initials(name))
    digest = hashlib.sha256(f'{seed}:{name}'.encode('utf-8')).digest()
    c1, c2 = _AVATAR_GRADIENTS[digest[0] % len(_AVATAR_GRADIENTS)]
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="240" height="240" viewBox="0 0 240 240" role="img" '
        f'aria-label="{initials}">'
        '<defs><linearGradient id="avatarGrad" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0%" stop-color="{c1}"/><stop offset="100%" stop-color="{c2}"/>'
        '</linearGradient></defs>'
        '<rect width="240" height="240" fill="url(#avatarGrad)"/>'
        '<circle cx="120" cy="120" r="108" fill="none" stroke="#ffffff" stroke-opacity="0.16" stroke-width="2"/>'
        f'<text x="120" y="122" text-anchor="middle" dominant-baseline="central" fill="#ffffff" '
        'font-family="ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, sans-serif" '
        f'font-size="88" font-weight="700" letter-spacing="2">{initials}</text>'
        '</svg>'
    )
    return Response(svg, mimetype='image/svg+xml', headers={'Cache-Control': 'private, max-age=300'})


@auth_bp.route('/photo/<user_type>/<int:user_id>')
@login_required
def get_profile_photo(user_type, user_id):
    path = None
    user = None
    if user_type == 'student':
        user = db.session.get(Student, user_id)
        if user and hasattr(current_user, 'erp_id') and current_user.id != user.id:
            return "Access Denied", 403
        if user and hasattr(current_user, 'role') and current_user.role in ('Faculty', 'Department Staff', 'Department Admin'):
            if not current_user.department or current_user.department != user.department:
                return "Access Denied", 403
        if user and hasattr(current_user, 'role') and current_user.role not in ('Super Admin', 'IT Admin', 'Department Admin', 'Faculty', 'Department Staff') and not current_user.has_permission('view_students'):
            return "Access Denied", 403
        if user and user.face_encoding_path:
            path = user.face_encoding_path
    elif user_type == 'user':
        user = db.session.get(User, user_id)
        if user and current_user.get_id() != f"u_{user.id}":
            if not hasattr(current_user, 'has_permission') or not current_user.has_permission('view_users'):
                return "Access Denied", 403
        if user and user.face_encoding_path:
            path = user.face_encoding_path
    else:
        return "Not Found", 404

    if path and os.path.exists(path) and os.path.splitext(path)[1].lower() in ('.jpg', '.jpeg', '.png', '.webp'):
        return send_file(os.path.abspath(path))

    if not user:
        return "Not Found", 404

    display_name = getattr(user, 'display_name', None) or getattr(user, 'full_name', None) or getattr(user, 'name', None) or getattr(user, 'username', 'User')
    return _generate_initials_avatar_svg(display_name, seed=f"{user_type}:{user_id}")
