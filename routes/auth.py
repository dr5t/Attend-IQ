from flask import Blueprint, render_template, redirect, url_for, request, flash, jsonify, session
auth_bp = Blueprint('auth', __name__)

from flask_login import login_user, logout_user, login_required, current_user
from models import User, StaffRegistrationRequest, AuditLog, db
from werkzeug.security import check_password_hash, generate_password_hash
import os
import face_recognition
import hmac
import time
import math
import re
import uuid
from datetime import datetime
from sqlalchemy import or_
from config import TOLERANCE
from utils.face_handler import (
    encrypt_face_embedding,
    extract_face_embedding,
    load_user_face_embedding,
    decrypt_face_embedding,
)


def _csrf_token():
    token = session.get('_csrf_token')
    if not token:
        import secrets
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


def _live_blink(key, user, rgb, location):
    state = session.get(key, {})
    if state.get('id') != user.id or state.get('expires', 0) < time.time():
        state = dict(id=user.id, expires=time.time() + 35, phase='start')
    landmarks = face_recognition.face_landmarks(rgb, [location])
    if not landmarks:
        return 'Eyes not visible. Face the camera in better light.'
    ratio = sum(_eye_aspect_ratio(landmarks[0][side]) for side in ('left_eye', 'right_eye')) / 2
    if state['phase'] == 'start' and ratio > 0.25:
        state['phase'] = 'close'
    elif state['phase'] == 'close' and ratio < 0.21:
        state['phase'] = 'open'
    elif state['phase'] == 'open' and ratio > 0.25:
        session.pop(key, None)
        return None
    session[key] = state
    return 'Close both eyes briefly, then open them.' if state['phase'] == 'close' else 'Open both eyes and look straight ahead.'


def admin_face_login(user, encoding, rgb, location):
    if not user or user.role not in ADMIN_ROLES or user.account_status not in ('active', 'approved'):
        session.pop('admin_blink', None)
        return dict(status='fail', message='Face sign-in unavailable for this account. Use the sign-in form.')
    try:
        known = load_user_face_embedding(user)
        distance = float(face_recognition.face_distance([known], encoding)[0])
        if not math.isfinite(distance) or not distance <= TOLERANCE:
            raise ValueError
        message = _live_blink('admin_blink', user, rgb, location)
    except Exception:
        session.pop('admin_blink', None)
        return dict(status='fail', message='Face could not be verified. Use your password.')
    if message:
        return dict(status='challenge', message=message)
    return dict(status='success', redirect=_admin_login(user, 'Admin live face sign-in'))


def _enroll_admin(user, image_bytes, encoding, location):
    import cv2
    import numpy as np
    if request.form.get('consent') != 'yes':
        return jsonify(status='error', message='Confirm biometric consent first.'), 400
    reference = session.get('camera_reference')
    if reference:
        known = decrypt_face_embedding(bytes.fromhex(reference))
        distance = float(face_recognition.face_distance([known], encoding)[0])
        if not math.isfinite(distance) or not distance <= TOLERANCE:
            session.pop('camera_reference', None)
            session.pop('enroll_blink', None)
            return jsonify(status='fail', message='Face changed. Start again with only your face visible.')
    rgb = cv2.cvtColor(cv2.imdecode(np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
    message = _live_blink('enroll_blink', user, rgb, location)
    if message:
        if not reference and session.get('enroll_blink', {}).get('phase') == 'close':
            session['camera_reference'] = encrypt_face_embedding(encoding).hex()
        return jsonify(status='challenge', message=message)
    if not reference:
        return jsonify(status='error', message='Please restart registration.'), 400
    encrypted = encrypt_face_embedding(encoding)
    changed = User.query.filter_by(id=user.id, role=user.role, account_status=user.account_status,
        registration_method=user.registration_method, face_embedding=None, face_encoding_path=None,
        password_hash=user.password_hash).update(dict(face_embedding=encrypted, registration_method='live_camera',
        registered_at=datetime.utcnow(), biometric_consent=True))
    if changed != 1:
        db.session.rollback()
        return jsonify(status='error', message='Account changed. Sign in again.'), 409
    target = _admin_login(user, 'Admin live face registration')
    from routes import smart_login
    with smart_login.CACHE_LOCK:
        if smart_login.FACE_CACHE:
            smart_login.FACE_CACHE[user.get_id()] = encoding
    return jsonify(status='success', redirect=target)


def _staff_redirect(user):
    if not hasattr(user, 'role'):
        return url_for('student.dashboard')
    if user.role.lower() in ['super admin', 'it admin', 'department admin', 'admin']:
        return url_for('admin.dashboard')
    return url_for('staff.dashboard')


def _eye_aspect_ratio(points):
    import numpy as np
    eye = np.asarray(points, dtype=np.float64)
    horizontal = np.linalg.norm(eye[0] - eye[3])
    if horizontal == 0:
        return 0
    return (np.linalg.norm(eye[1] - eye[5]) + np.linalg.norm(eye[2] - eye[4])) / (2 * horizontal)


def _oversized_image_request():
    return request.content_length is not None and request.content_length > 6 * 1024 * 1024

@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(_staff_redirect(current_user))

    if request.method == 'POST' or request.args.get('cancel'):
        for key in ('camera_reference', 'camera_expiry', 'enroll_blink', 'pending_staff_user_id'):
            session.pop(key, None)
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
        user = User.query.filter(or_(User.username == username, User.email == username.lower())).first()
        if not user or not check_password_hash(user.password_hash, password):
            flash('Invalid username or password.')
        elif user.account_status == 'pending':
            flash('Your registration request is awaiting administrator approval.')
        elif user.account_status == 'needs_correction':
            registration_request = StaffRegistrationRequest.query.filter_by(user_id=user.id).first()
            if registration_request and registration_request.status == 'needs_correction':
                session['pending_correction_user_id'] = user.id
                session['pending_correction_expires_at'] = int(datetime.utcnow().timestamp()) + 600
                return render_template(
                    'registration_correction.html', registration_request=registration_request,
                    applicant=user, csrf_token=_csrf_token()
                )
            flash('Your registration needs correction. Contact an administrator.')
        elif user.account_status == 'rejected':
            registration_request = StaffRegistrationRequest.query.filter_by(user_id=user.id).first()
            reason = registration_request.rejection_reason if registration_request else None
            flash(f'Your staff registration was rejected. {reason or "Contact an administrator for details."}')
        elif user.account_status not in ('active', 'approved'):
            flash('This account is not approved or has been disabled.')
        elif _needs_camera(user):
            pending_user_id = session['pending_staff_user_id'] = user.id
            session['camera_expiry'] = time.time() + 300
        elif user.role in ADMIN_ROLES:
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
                session.pop('pending_staff_user_id', None)
                session['pending_staff_user_id'] = user.id
                session['staff_face_liveness'] = 'await_close'
                session['staff_face_attempts'] = 0
                pending_user_id = user.id
                if user.account_status == 'approved':
                    flash('Your registration has been approved. Complete live face verification to sign in.')

    role_type = request.args.get('role', 'Staff').capitalize()
    if pending_user_id:
        pending_user = db.session.get(User, pending_user_id)
        if not pending_user or pending_user.account_status not in ('active', 'approved'):
            session.pop('pending_staff_user_id', None)
            session.pop('staff_face_liveness', None)
            pending_user_id = None
        else:
            role_type = 'Staff'
    return render_template(
        'login.html', role_type=role_type, csrf_token=_csrf_token(),
        pending_verification=bool(pending_user_id),
        enrolling=bool(pending_user_id and _needs_camera(pending_user)),
        pending_username=pending_user.username if pending_user_id else ''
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
        elif len(password) < 12:
            flash('Password must contain at least 12 characters.')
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
                    registered_at=datetime.utcnow(),
                    account_status='pending',
                    biometric_consent=True,
                )
                db.session.add(user)
                db.session.flush()
                registration_request = StaffRegistrationRequest(
                    request_code=str(uuid.uuid4()),
                    user_id=user.id,
                    status='pending',
                    submitted_at=datetime.utcnow(),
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
            except Exception:
                db.session.rollback()
                flash('Registration could not be completed. Check the server encryption configuration and try again.')

    return render_template('registration.html', csrf_token=_csrf_token())


@auth_bp.route('/registration/correction', methods=['GET', 'POST'])
def registration_correction():
    user_id = session.get('pending_correction_user_id')
    applicant = db.session.get(User, user_id) if user_id else None
    expires_at = session.get('pending_correction_expires_at', 0)
    if not applicant or applicant.role not in ('Faculty', 'Department Staff') or datetime.utcnow().timestamp() > expires_at:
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
            applicant.full_name = full_name
            applicant.email = email
            applicant.employee_id = employee_id
            applicant.department = department
            applicant.username = username
            photo = request.files.get('photo')
            if photo and photo.filename:
                if _oversized_image_request() or os.path.splitext(photo.filename)[1].lower() not in ('.jpg', '.jpeg', '.png'):
                    flash('Choose a JPG, JPEG, or PNG image no larger than 5 MB.')
                    return render_template('registration_correction.html', registration_request=registration_request, csrf_token=_csrf_token())
                try:
                    encoding, _, _, _ = extract_face_embedding(photo.read())
                    applicant.face_embedding = encrypt_face_embedding(encoding)
                    applicant.face_encoding_path = None
                    applicant.registration_method = 'photo_upload'
                except ValueError as error:
                    flash(str(error))
                    return render_template('registration_correction.html', registration_request=registration_request, applicant=applicant, csrf_token=_csrf_token())
            applicant.account_status = 'pending'
            registration_request.status = 'pending'
            registration_request.submitted_at = datetime.utcnow()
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
            db.session.commit()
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
        image_bytes = photo.read()
        encoding, location, width, height = extract_face_embedding(image_bytes)
        if _needs_camera(user):
            return _enroll_admin(user, image_bytes, encoding, location)
        known_encoding = load_user_face_embedding(user)
        distance = float(face_recognition.face_distance([known_encoding], encoding)[0])
        if distance > TOLERANCE:
            attempts = session.get('staff_face_attempts', 0) + 1
            session['staff_face_attempts'] = attempts
            if attempts >= 8:
                session.pop('pending_staff_user_id', None)
                session.pop('staff_face_liveness', None)
                return jsonify(status='error', message='Too many failed attempts. Start sign-in again.'), 401
            return jsonify(status='fail', message='Face did not match. Adjust your position and try again.'), 401

        import cv2
        import numpy as np
        image = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        rgb_image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        landmarks = face_recognition.face_landmarks(rgb_image, [location])
        if not landmarks:
            return jsonify(status='challenge', message='Keep your face centered and blink once.'), 200
        eyes_ratio = (_eye_aspect_ratio(landmarks[0]['left_eye']) + _eye_aspect_ratio(landmarks[0]['right_eye'])) / 2
        phase = session.get('staff_face_liveness', 'await_close')
        if phase == 'await_close' and eyes_ratio < 0.21:
            session['staff_face_liveness'] = 'await_open'
            return jsonify(status='challenge', message='Blink detected. Open your eyes to finish verification.'), 200
        if phase == 'await_open' and eyes_ratio > 0.25:
            session.clear()
            login_user(user, fresh=True)
            session.permanent = True
            try:
                from utils.logger import log_to_db
                log_to_db(user.username, user.role, 'Authorized (Password and Face)')
            except Exception:
                pass
            redirect_url = url_for('auth.re_enroll') if user.requires_reenrollment else _staff_redirect(user)
            return jsonify(status='success', redirect=redirect_url), 200

        message = 'Blink once to verify.' if phase == 'await_close' else 'Open your eyes to finish verification.'
        return jsonify(status='challenge', message=message), 200
    except ValueError as error:
        return jsonify(status='fail', message=str(error)), 400
    except Exception:
        return jsonify(status='error', message='Face verification could not be completed.'), 400

@auth_bp.route('/logout')
@login_required
def logout():
    logout_user()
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
        if file.filename == '':
            return jsonify({'status': 'fail', 'message': 'No photo selected'}), 400
             
        import tempfile
        from werkzeug.utils import secure_filename
        from utils.face_handler import save_face_encoding
        
        if isinstance(current_user, User):
            try:
                encoding, _, _, _ = extract_face_embedding(file.read())
                current_user.face_embedding = encrypt_face_embedding(encoding)
                current_user.face_encoding_path = None
            except ValueError as error:
                return jsonify({'status': 'fail', 'message': str(error)}), 400
        else:
            us_id = current_user.erp_id
            filename = secure_filename(f"{current_user.name}_{us_id}_reenroll.jpg")
            temp_path = os.path.join(tempfile.gettempdir(), filename)
            file.save(temp_path)
            pkl_path = save_face_encoding(temp_path, 'student', f"reenroll_{us_id}")
            if not pkl_path:
                return jsonify({'status': 'fail', 'message': 'Face not detected clearly. Try again.'}), 400
            current_user.face_encoding_path = pkl_path
        current_user.requires_reenrollment = False
        db.session.commit()
        
        try:
            from routes.smart_login import refresh_face_cache
            refresh_face_cache()
        except:
            pass
        
        return jsonify({'status': 'success', 'redirect': url_for('index')})
        
    return render_template('re_enroll.html')

@auth_bp.route('/face_login', methods=['POST'])
def face_login():
    return jsonify({'status': 'fail', 'message': 'Staff sign-in requires both password and live face verification.'}), 403

@auth_bp.route('/photo/<user_type>/<int:user_id>')
@login_required
def get_profile_photo(user_type, user_id):
    path = None
    if user_type == 'student':
        from models import Student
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
        from models import User
        user = db.session.get(User, user_id)
        if user and current_user.get_id() != f"u_{user.id}":
            if not hasattr(current_user, 'has_permission') or not current_user.has_permission('view_users'):
                return "Access Denied", 403
        if user and user.face_encoding_path:
            path = user.face_encoding_path
            
    if path and os.path.exists(path) and os.path.splitext(path)[1].lower() in ('.jpg', '.jpeg', '.png', '.webp'):
        from flask import send_file
        return send_file(os.path.abspath(path))
    
    return redirect(url_for('static', filename='images/default_avatar.png'))
