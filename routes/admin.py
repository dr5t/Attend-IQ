from flask import Blueprint, render_template, request, redirect, url_for, flash, session, abort
from flask_login import login_required, current_user
from werkzeug.security import generate_password_hash
import os
import zipfile
import shutil
import tempfile
import hmac
import re
from datetime import datetime
from sqlalchemy import or_
from werkzeug.utils import secure_filename
from models import db, User, Student, AccessLog, LocationSettings, DepartmentRule, GeofenceZone, StaffRegistrationRequest, AuditLog
from utils.logger import log_to_db, log_audit
from utils.face_handler import save_face_encoding, extract_face_embedding, encrypt_face_embedding, load_user_face_embedding
from utils.credentials_logger import log_new_credentials
from config import TOLERANCE

admin_bp = Blueprint('admin', __name__)


def _csrf_valid():
    expected = session.get('_csrf_token', '')
    supplied = request.form.get('csrf_token', '')
    return bool(expected and supplied and hmac.compare_digest(expected, supplied))


def _global_student_admin():
    return current_user.role in ('Super Admin', 'IT Admin')


def _scoped_students():
    query = Student.query
    if current_user.role in ('Faculty', 'Department Staff', 'Department Admin'):
        if not current_user.department:
            return query.filter(Student.id == -1)
        return query.filter(Student.department == current_user.department)
    return query


def _can_access_student(student):
    return _global_student_admin() or (
        current_user.role in ('Faculty', 'Department Staff', 'Department Admin')
        and current_user.department
        and student.department == current_user.department
    )


def _can_review_staff_requests():
    role = getattr(current_user, 'role', None)
    return role == 'Super Admin' or (
        role is not None and current_user.has_permission('manage_staff_requests')
    )


def _can_review_request(registration_request):
    if not _can_review_staff_requests():
        return False
    if getattr(current_user, 'role', None) in ('Super Admin', 'IT Admin'):
        return True
    return bool(current_user.department and current_user.department == registration_request.user.department)


def _registration_audit(action, registration_request, details=''):
    db.session.add(AuditLog(
        user_name=current_user.username,
        role=current_user.role,
        action=action,
        details=f"Request {registration_request.request_code}; applicant {registration_request.user.username}. {details}".strip(),
    ))


def _registration_request_or_404(request_id):
    registration_request = db.session.get(StaffRegistrationRequest, request_id)
    if registration_request is None:
        abort(404)
    return registration_request

@admin_bp.route('/dashboard')
@login_required
def dashboard():
    if current_user.role not in ['Super Admin', 'IT Admin', 'Department Admin']:

        return "Access Denied", 403
    pending_request_count = 0
    if _can_review_staff_requests():
        request_query = StaffRegistrationRequest.query.filter_by(status='pending').join(
            User, StaffRegistrationRequest.user_id == User.id
        )
        if current_user.role not in ('Super Admin', 'IT Admin'):
            request_query = request_query.filter(User.department == current_user.department)
        pending_request_count = request_query.count()
    return render_template('admin/dashboard.html', pending_request_count=pending_request_count)
@admin_bp.route('/users')
@login_required
def manage_users():
    if not current_user.has_permission('view_users'):

        return "Access Denied", 403
    users = User.query.order_by(User.account_status.desc(), User.username.asc()).all()
    return render_template('admin/users.html', users=users)


@admin_bp.route('/staff-requests')
@login_required
def staff_registration_requests():
    if not _can_review_staff_requests():
        return 'Access Denied', 403
    status_filter = request.args.get('status', 'pending')
    if status_filter not in ('pending', 'approved', 'rejected', 'needs_correction', 'suspended', 'all'):
        status_filter = 'pending'
    search = request.args.get('q', '').strip()[:100]
    query = StaffRegistrationRequest.query.join(User, StaffRegistrationRequest.user_id == User.id)
    if current_user.role not in ('Super Admin', 'IT Admin'):
        query = query.filter(User.department == current_user.department) if current_user.department else query.filter(User.id == -1)
    if status_filter != 'all':
        query = query.filter(StaffRegistrationRequest.status == status_filter)
    if search:
        like = f'%{search}%'
        query = query.filter(or_(
            User.full_name.ilike(like), User.username.ilike(like), User.email.ilike(like),
            User.employee_id.ilike(like), User.department.ilike(like)
        ))
    requests_list = query.order_by(StaffRegistrationRequest.submitted_at.desc()).all()
    counts_query = StaffRegistrationRequest.query.join(User, StaffRegistrationRequest.user_id == User.id)
    if current_user.role not in ('Super Admin', 'IT Admin'):
        counts_query = counts_query.filter(User.department == current_user.department) if current_user.department else counts_query.filter(User.id == -1)
    counts = {
        status: counts_query.filter(StaffRegistrationRequest.status == status).count()
        for status in ('pending', 'approved', 'rejected', 'needs_correction', 'suspended')
    }
    return render_template(
        'admin/staff_requests.html', requests=requests_list, counts=counts,
        status_filter=status_filter, search=search
    )


@admin_bp.route('/staff-requests/<int:request_id>')
@login_required
def staff_registration_request_detail(request_id):
    registration_request = _registration_request_or_404(request_id)
    if not _can_review_request(registration_request):
        return 'Access Denied', 403
    return render_template('admin/staff_request_detail.html', registration_request=registration_request)


@admin_bp.route('/staff-requests/<int:request_id>/approve', methods=['POST'])
@login_required
def approve_staff_registration_request(request_id):
    if not _csrf_valid():
        abort(400, description='Invalid CSRF token')
    registration_request = _registration_request_or_404(request_id)
    applicant = registration_request.user
    if not _can_review_request(registration_request):
        return 'Access Denied', 403
    if applicant.id == current_user.id:
        return 'Cannot approve your own registration request', 403
    if registration_request.status != 'pending' or applicant.account_status != 'pending':
        return 'Request is not pending', 409
    if applicant.designation not in ('Faculty', 'Department Staff') or not applicant.full_name or not applicant.email or not applicant.employee_id or not applicant.department:
        return 'Registration details are incomplete or invalid', 400
    try:
        if load_user_face_embedding(applicant) is None:
            return 'A valid registered face is required before approval', 400
    except Exception:
        return 'Registered face could not be verified', 400

    try:
        applicant.role = applicant.designation
        applicant.account_status = 'approved'
        registration_request.status = 'approved'
        registration_request.reviewed_by_admin_id = current_user.id
        registration_request.reviewed_at = datetime.utcnow()
        _registration_audit('Staff registration approved', registration_request)
        db.session.commit()
    except Exception:
        db.session.rollback()
        return 'Approval could not be saved', 500
    flash('Staff registration approved.')
    return redirect(url_for('admin.staff_registration_requests', status='approved'))


@admin_bp.route('/staff-requests/<int:request_id>/reject', methods=['POST'])
@login_required
def reject_staff_registration_request(request_id):
    if not _csrf_valid():
        abort(400, description='Invalid CSRF token')
    registration_request = _registration_request_or_404(request_id)
    applicant = registration_request.user
    if not _can_review_request(registration_request):
        return 'Access Denied', 403
    if applicant.id == current_user.id:
        return 'Cannot reject your own registration request', 403
    reason = request.form.get('reason', '').strip()
    if registration_request.status != 'pending' or applicant.account_status != 'pending':
        return 'Request is not pending', 409
    if not reason or len(reason) > 2000:
        return 'A rejection reason between 1 and 2000 characters is required', 400
    try:
        applicant.account_status = 'rejected'
        registration_request.status = 'rejected'
        registration_request.rejection_reason = reason
        registration_request.reviewed_by_admin_id = current_user.id
        registration_request.reviewed_at = datetime.utcnow()
        _registration_audit('Staff registration rejected', registration_request, reason)
        db.session.commit()
    except Exception:
        db.session.rollback()
        return 'Rejection could not be saved', 500
    flash('Staff registration rejected.')
    return redirect(url_for('admin.staff_registration_requests', status='rejected'))


@admin_bp.route('/staff-requests/<int:request_id>/correction', methods=['POST'])
@login_required
def request_staff_registration_correction(request_id):
    if not _csrf_valid():
        abort(400, description='Invalid CSRF token')
    registration_request = _registration_request_or_404(request_id)
    applicant = registration_request.user
    if not _can_review_request(registration_request):
        return 'Access Denied', 403
    if applicant.id == current_user.id:
        return 'Cannot request correction on your own account', 403
    message = request.form.get('message', '').strip()
    if registration_request.status != 'pending' or applicant.account_status != 'pending':
        return 'Request is not pending', 409
    if not message or len(message) > 2000:
        return 'A correction message between 1 and 2000 characters is required', 400
    try:
        applicant.account_status = 'needs_correction'
        registration_request.status = 'needs_correction'
        registration_request.correction_message = message
        registration_request.reviewed_by_admin_id = current_user.id
        registration_request.reviewed_at = datetime.utcnow()
        _registration_audit('Staff registration correction requested', registration_request, message)
        db.session.commit()
    except Exception:
        db.session.rollback()
        return 'Correction request could not be saved', 500
    flash('Correction requested. The applicant will see this message after entering their password.')
    return redirect(url_for('admin.staff_registration_requests', status='needs_correction'))


@admin_bp.route('/staff-requests/<int:request_id>/suspend', methods=['POST'])
@login_required
def suspend_staff_account(request_id):
    if not _csrf_valid():
        abort(400, description='Invalid CSRF token')
    registration_request = _registration_request_or_404(request_id)
    applicant = registration_request.user
    if not _can_review_request(registration_request):
        return 'Access Denied', 403
    if applicant.id == current_user.id:
        return 'Cannot suspend your own account', 403
    if registration_request.status != 'approved' or applicant.account_status != 'approved':
        return 'Only approved staff can be suspended', 409
    try:
        applicant.account_status = 'suspended'
        registration_request.status = 'suspended'
        registration_request.reviewed_by_admin_id = current_user.id
        registration_request.reviewed_at = datetime.utcnow()
        _registration_audit('Staff account suspended', registration_request, request.form.get('reason', '').strip())
        db.session.commit()
    except Exception:
        db.session.rollback()
        return 'Suspension could not be saved', 500
    flash('Staff account suspended.')
    return redirect(url_for('admin.staff_registration_requests', status='suspended'))


@admin_bp.route('/staff-requests/<int:request_id>/reactivate', methods=['POST'])
@login_required
def reactivate_staff_account(request_id):
    if not _csrf_valid():
        abort(400, description='Invalid CSRF token')
    registration_request = _registration_request_or_404(request_id)
    applicant = registration_request.user
    if not _can_review_request(registration_request):
        return 'Access Denied', 403
    if applicant.id == current_user.id:
        return 'Cannot reactivate your own account', 403
    if registration_request.status != 'suspended' or applicant.account_status != 'suspended':
        return 'Only suspended staff can be reactivated', 409
    try:
        applicant.account_status = 'approved'
        registration_request.status = 'approved'
        registration_request.reviewed_by_admin_id = current_user.id
        registration_request.reviewed_at = datetime.utcnow()
        _registration_audit('Staff account reactivated', registration_request, request.form.get('reason', '').strip())
        db.session.commit()
    except Exception:
        db.session.rollback()
        return 'Reactivation could not be saved', 500
    flash('Staff account reactivated.')
    return redirect(url_for('admin.staff_registration_requests', status='approved'))


@admin_bp.route('/users/add', methods=['POST'])
@login_required
def add_user():
    if not current_user.has_permission('view_users'):

        return "Access Denied", 403
    
    if not _csrf_valid():
        abort(400, description='Invalid CSRF token')
    username = request.form.get('username', '').strip()
    password = request.form.get('password', '')
    role = request.form.get('role', 'Faculty')
    elevated_roles = ('Super Admin', 'IT Admin', 'Department Admin')
    if role not in ('Faculty', 'Department Staff', 'Proctor') + elevated_roles:
        return "Invalid role", 400
    if role in elevated_roles and current_user.role != 'Super Admin':
        return "Only a Super Admin can create administrator accounts", 403
    if len(password) < 12:
        flash('Password must contain at least 12 characters.')
        return redirect(url_for('admin.manage_users'))
    full_name = request.form.get('full_name', '').strip()
    email = request.form.get('email', '').strip().lower()
    employee_id = request.form.get('employee_id', '').strip()
    department = request.form.get('department', '').strip()
    if not all((full_name, email, employee_id, department, username)) or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        flash('Full name, valid email, employee ID, and department are required.')
        return redirect(url_for('admin.manage_users'))
    if User.query.filter(or_(User.username == username, User.email == email, User.employee_id == employee_id)).first():
        flash('Username, email, or employee ID is already registered.')
        return redirect(url_for('admin.manage_users'))
    enroll = role in elevated_roles
    encrypted_embedding = None
    if not enroll:
        if request.form.get('biometric_consent') != 'on':
            flash('Biometric consent is required before face registration.')
            return redirect(url_for('admin.manage_users'))

        file = request.files.get('photo')
        if not file or not file.filename or os.path.splitext(file.filename)[1].lower() not in ('.jpg', '.jpeg', '.png'):
            flash('Upload a JPG, JPEG, or PNG face photo.')
            return redirect(url_for('admin.manage_users'))
        if request.content_length and request.content_length > 6 * 1024 * 1024:
            flash('Image upload must be no larger than 5 MB.')
            return redirect(url_for('admin.manage_users'))
        try:
            encoding, _, _, _ = extract_face_embedding(file.read())
            encrypted_embedding = encrypt_face_embedding(encoding)
        except ValueError as error:
            flash(str(error))
            return redirect(url_for('admin.manage_users'))
        except Exception:
            flash('Face processing failed. Check the encryption configuration.')
            return redirect(url_for('admin.manage_users'))

    new_user = User(
        username=username,
        password_hash=generate_password_hash(password),
        role=role,
        full_name=full_name,
        email=email,
        employee_id=employee_id,
        department=department,
        designation=role,
        face_embedding=encrypted_embedding,
        registration_method='awaiting_camera' if enroll else 'photo_upload',
        registered_at=datetime.utcnow(),
        account_status='active',
        biometric_consent=not enroll,
    )
    db.session.add(new_user)
    db.session.commit()

    log_audit(current_user.username, current_user.role, f"Created User: {username} ({role})")
    flash('Admin created. Sign in with the assigned password to register a live face.' if enroll else 'User added successfully.')
    return redirect(url_for('admin.manage_users'))

@admin_bp.route('/users/delete/<int:user_id>', methods=['POST'])
@login_required
def delete_user(user_id):
    if not current_user.has_permission('view_users'):
        return 'Access Denied', 403
    if not _csrf_valid():
        abort(400, description='Invalid CSRF token')
    user = User.query.get_or_404(user_id)
    if user.id == current_user.id:
        return 'Cannot delete the currently signed-in account', 400
    if user.role in ('Super Admin', 'IT Admin', 'Department Admin') and current_user.role != 'Super Admin':
        return 'Only a Super Admin can delete administrator accounts', 403
    if user.face_encoding_path and os.path.exists(user.face_encoding_path):
        try:
            os.remove(user.face_encoding_path)
        except Exception as error:
            print(f'Failed to delete face file locally: {error}')
    db.session.delete(user)
    db.session.commit()
    log_audit(current_user.username, current_user.role, f'Deleted User: {user.username}')
    flash('User deleted entirely, including local biometric data.')
    return redirect(url_for('admin.manage_users'))

@admin_bp.route('/users/edit/<int:user_id>', methods=['GET', 'POST'])
@login_required
def edit_user(user_id):
    if not current_user.has_permission('view_users'):

        return "Access Denied", 403
    
    user = User.query.get_or_404(user_id)
    
    if request.method == 'POST':
        if not _csrf_valid():
            abort(400, description='Invalid CSRF token')
        username = request.form.get('username', '').strip()
        password = request.form.get('password')
        role = request.form.get('role')
        elevated_roles = ('Super Admin', 'IT Admin', 'Department Admin')
        if role not in ('Faculty', 'Department Staff', 'Proctor') + elevated_roles:
            return "Invalid role", 400
        if (user.role in elevated_roles or role in elevated_roles) and current_user.role != 'Super Admin':
            return "Only a Super Admin can assign administrator roles", 403
        if password and len(password) < 12:
            flash('Password must contain at least 12 characters.')
            return redirect(url_for('admin.edit_user', user_id=user.id))
        existing_user = User.query.filter_by(username=username).first()
        if existing_user and existing_user.id != user.id:
             flash('Username not available or taken, try different username. If facing any issue please contact owner or management.')
             return redirect(url_for('admin.manage_users'))

        user.username = username
        user.role = role
        if password: 
            user.password_hash = generate_password_hash(password)
        file = request.files.get('photo')
        if file and file.filename and role in elevated_roles:
            return 'Administrator face registration requires a live camera.', 400
        if file and file.filename != '':
             if user.face_encoding_path and os.path.exists(user.face_encoding_path):
                 try:
                     os.remove(user.face_encoding_path)
                 except:
                     pass
             
             filename = secure_filename(f"{role}_{username}.jpg")
             temp_path = os.path.join(tempfile.gettempdir(), filename)
             file.save(temp_path)
             
             target_folder = 'admin' if 'Admin' in role else 'staff'
             pkl_path = save_face_encoding(temp_path, target_folder, f"{role}_{username}")
             
             if pkl_path:
                 user.face_encoding_path = pkl_path
                 user.face_embedding = None
                 user.registration_method = 'photo_upload'
                 user.registered_at = datetime.utcnow()
             else:
                 flash('Upload skipped. No face detected in the updated photo.')
 
            
        db.session.commit()
        log_audit(current_user.username, current_user.role, f"Updated User: {username}")
        flash('User updated successfully.')
        return redirect(url_for('admin.manage_users'))
        
    return render_template('admin/edit_user.html', user=user)

@admin_bp.route('/timetable', methods=['GET', 'POST'])
@login_required
def manage_timetable():
    if current_user.role not in ['Super Admin', 'Department Admin', 'IT Admin']:
        return "Access Denied", 403
    if current_user.role == 'Department Admin' and not current_user.department:
        return "Access Denied", 403
        
    from models import ClassSchedule, DepartmentRule
    
    if request.method == 'POST':
        if not _csrf_valid():
            abort(400, description='Invalid CSRF token')
        action = request.form.get('action')
        
        if action == 'add':
            dept = current_user.department if current_user.role == 'Department Admin' else request.form.get('department')
            subj = request.form.get('subject')
            fac = request.form.get('faculty')
            room = request.form.get('room')
            day = int(request.form.get('day_of_week'))
            st = request.form.get('start_time')
            et = request.form.get('end_time')
            
            new_class = ClassSchedule(
                department=dept, subject=subj, faculty=fac,
                room=room, day_of_week=day, start_time=st, end_time=et
            )
            db.session.add(new_class)
            db.session.commit()
            flash('Class schedule added successfully.', 'success')
            
        elif action == 'edit':
            class_id = request.form.get('class_id')
            c = ClassSchedule.query.get(class_id)
            if c and current_user.role == 'Department Admin' and c.department != current_user.department:
                return "Access Denied", 403
            if c:
                c.department = current_user.department if current_user.role == 'Department Admin' else request.form.get('department')
                c.subject = request.form.get('subject')
                c.faculty = request.form.get('faculty')
                c.room = request.form.get('room')
                c.day_of_week = int(request.form.get('day_of_week'))
                c.start_time = request.form.get('start_time')
                c.end_time = request.form.get('end_time')
                db.session.commit()
                flash('Class schedule updated successfully.', 'success')
                
        elif action == 'delete':
            class_id = request.form.get('class_id')
            c = ClassSchedule.query.get(class_id)
            if c and current_user.role == 'Department Admin' and c.department != current_user.department:
                return "Access Denied", 403
            if c:
                department_name = c.department
                subject = c.subject
                db.session.delete(c)
                db.session.commit()
                
                from utils.logger import log_to_db
                log_to_db(current_user.username, current_user.role, f"Deleted timetable schedule: {subject} ({department_name})")
                flash('Class schedule deleted.', 'success')
                
        return redirect(url_for('admin.manage_timetable'))
        
    depts = [current_user.department] if current_user.role == 'Department Admin' else [r.department_name for r in DepartmentRule.query.all()]
    if not depts: depts = ["General", "BCA", "BBA", "B.Tech"]
        
    schedules_query = ClassSchedule.query
    if current_user.role == 'Department Admin':
        schedules_query = schedules_query.filter_by(department=current_user.department)
    schedules = schedules_query.order_by(ClassSchedule.day_of_week, ClassSchedule.start_time).all()
    return render_template('admin/timetable.html', schedules=schedules, departments=depts)

@admin_bp.route('/students')
@login_required
def manage_students():
    if not current_user.has_permission('view_students'):

        return "Access Denied", 403
    students = _scoped_students().all()
    return render_template('admin/students.html', students=students)

@admin_bp.route('/students/add', methods=['POST'])
@login_required
def add_student():
    if not current_user.has_permission('view_students'):

        return "Access Denied", 403
    if not _csrf_valid():
        abort(400, description='Invalid CSRF token')
    
    name = request.form.get('name')
    email = request.form.get('email')
    erp_id = request.form.get('erp_id') 
    password = request.form.get('password') 
    if Student.query.filter_by(erp_id=erp_id).first():
        flash('ERP ID not available or taken, try different ID. If facing any issue please contact owner or management.')
        return redirect(url_for('admin.manage_students'))
    if 'photo' not in request.files:
        flash('No photo uploaded')
        return redirect(url_for('admin.manage_students'))
    
    file = request.files['photo']
    if file.filename == '':
        flash('No photo selected')
        return redirect(url_for('admin.manage_students'))

    if file:
        filename = secure_filename(f"{name}_erp{erp_id}.jpg")
        temp_path = os.path.join(tempfile.gettempdir(), filename)
        file.save(temp_path) 
        
        pkl_path = save_face_encoding(temp_path, "student", f"{name}_erp{erp_id}")
        if not pkl_path:
            flash('No face detected in photo. Registration failed.', 'error')
            return redirect(url_for('admin.manage_students'))
            
        new_student = Student(
            name=name.strip(), 
            email=email, 
            erp_id=erp_id.strip(),
            password_hash=generate_password_hash(password.strip()),
            face_encoding_path=pkl_path,
            department=current_user.department if current_user.role in ('Faculty', 'Department Staff', 'Department Admin') else request.form.get('department'),
            parent_name=request.form.get('parent_name'),
            mobile_number=request.form.get('mobile_number'),
            address=request.form.get('address')
        )
        db.session.add(new_student)
        db.session.commit()  # Fixed missing commit
        
        # Log credentials to file
        log_new_credentials(name.strip(), erp_id.strip(), password.strip(), 'Student')
        
        try:
            from routes.smart_login import refresh_face_cache
            refresh_face_cache()
        except:
             pass
             
        log_audit(current_user.username, current_user.role, f"Created Student: {name} ({erp_id})")
        flash('Student added. Face recognition updated.')
    
    return redirect(url_for('admin.manage_students'))

@admin_bp.route('/students/bulk_add', methods=['POST'])
@login_required
def bulk_add_students():
    if not current_user.has_permission('view_students'):

        return "Access Denied", 403
    if not _global_student_admin():
        return "Access Denied", 403
    if not _csrf_valid():
        abort(400, description='Invalid CSRF token')
        
    if 'zipfile' not in request.files:
        flash('No ZIP file uploaded', 'error')
        return redirect(url_for('admin.manage_students'))
        
    file = request.files['zipfile']
    if file.filename == '':
        flash('No file selected', 'error')
        return redirect(url_for('admin.manage_students'))
        
    if not file.filename.lower().endswith('.zip'):
        flash('Invalid file format. Please upload a .zip file.', 'error')
        return redirect(url_for('admin.manage_students'))
        
    success_count = 0
    failure_count = 0
    fail_reasons = []
    
    with tempfile.TemporaryDirectory() as temp_dir:
        zip_path = os.path.join(temp_dir, secure_filename(file.filename))
        file.save(zip_path)
        
        try:
            with zipfile.ZipFile(zip_path, 'r') as zip_ref:
                zip_ref.extractall(temp_dir)
        except zipfile.BadZipFile:
            flash('The uploaded file is not a valid ZIP archive.', 'error')
            return redirect(url_for('admin.manage_students'))
            
        student_dir = os.path.join("authorized_faces", "student")
        if not os.path.exists(student_dir):
            os.makedirs(student_dir)
            
        def process_directory(directory):
            nonlocal success_count, failure_count
            for item in os.listdir(directory):
                item_path = os.path.join(directory, item)
                
                if os.path.isdir(item_path):
                     process_directory(item_path)
                     continue
                     
                if not item.lower().endswith(('.png', '.jpg', '.jpeg')):
                    continue
                base_name = os.path.splitext(item)[0]
                parts = base_name.split('-')
                
                if len(parts) < 2:
                     failure_count += 1
                     fail_reasons.append(f"{item}: Invalid format (needs ERP-Name)")
                     continue
                     
                erp_id = parts[0].strip()
                name = parts[1].strip()
                dept = parts[2].strip() if len(parts) >= 3 else "General"
                if Student.query.filter_by(erp_id=erp_id).first():
                    failure_count += 1
                    fail_reasons.append(f"{erp_id}: ERP ID already registered")
                    continue
                identifier = f"{name}_erp{erp_id}"
                pkl_path = save_face_encoding(item_path, "student", identifier)
                
                if not pkl_path:
                     failure_count += 1
                     fail_reasons.append(f"{item}: No face detected")
                     continue
                new_student = Student(
                    name=name,
                    erp_id=erp_id,
                    department=dept,
                    password_hash=generate_password_hash(erp_id),
                    face_encoding_path=pkl_path
                )
                db.session.add(new_student)
                success_count += 1
                
                # Log credentials to file (default password is ERP ID in bulk add)
                log_new_credentials(name, erp_id, erp_id, 'Student')
        process_directory(temp_dir)
        db.session.commit()
    if success_count > 0:
         try:
             from routes.smart_login import refresh_face_cache
             refresh_face_cache()
         except: pass
         log_audit(current_user.username, current_user.role, f"Bulk Enrolled {success_count} students from ZIP")
         
    if failure_count > 0:
         flash(f'Success: {success_count}. Failed: {failure_count}. Check reasons below.', 'warning')
         for r in fail_reasons[:5]: 
             flash(f'Failed File: {r}', 'danger')
         if len(fail_reasons) > 5:
             flash(f'... and {len(fail_reasons) - 5} more failures.', 'danger')
    elif success_count > 0:
         flash(f'Successfully enrolled {success_count} students!', 'success')
    else:
         flash('No valid images found in the ZIP archive matching the required naming pattern.', 'info')
         
    return redirect(url_for('admin.manage_students'))

@admin_bp.route('/students/delete/<int:student_id>', methods=['POST'])
@login_required
def delete_student(student_id):
    if not current_user.has_permission('view_students'):

        return "Access Denied", 403
    if not _csrf_valid():
        abort(400, description='Invalid CSRF token')
    
    student = Student.query.get_or_404(student_id)
    if not _can_access_student(student):
        return "Access Denied", 403
    if student:
        if student.face_encoding_path and os.path.exists(student.face_encoding_path):
            try:
                os.remove(student.face_encoding_path)
            except:
                pass
        db.session.delete(student)
        db.session.commit()
        log_audit(current_user.username, current_user.role, f"Deleted Student: {student.name}")
        flash('Student deleted.')
    return redirect(url_for('admin.manage_students'))
@admin_bp.route('/logs')
@login_required
def view_logs():
    if not current_user.has_permission('view_logs') or current_user.role not in ('Super Admin', 'IT Admin'):
        return "Access Denied", 403
    
    from models import AccessLog, AuditLog
    from datetime import datetime, date
    
    today_start = datetime.combine(date.today(), datetime.min.time())
    
    role_counts = {
        'Student': AccessLog.query.filter(AccessLog.timestamp >= today_start, AccessLog.role == 'student', AccessLog.entry_type == 'IN').count(),
        'Staff': AccessLog.query.filter(AccessLog.timestamp >= today_start, AccessLog.role == 'staff', AccessLog.entry_type == 'IN').count(),
        'Admin': AccessLog.query.filter(AccessLog.timestamp >= today_start, AccessLog.role.in_(['admin', 'Super Admin', 'IT Admin', 'Department Admin']), AccessLog.entry_type == 'IN').count()
    }
    
    access_logs = AccessLog.query.order_by(AccessLog.timestamp.desc()).limit(100).all()
    audit_logs = AuditLog.query.order_by(AuditLog.timestamp.desc()).limit(100).all()
    
    return render_template('admin/logs.html', access_logs=access_logs, audit_logs=audit_logs, role_counts=role_counts)

from models import Leave, Notification

@admin_bp.route('/leaves')
@login_required
def manage_leaves():
    if not current_user.has_permission('manage_department'):

        return "Access Denied", 403
    
    query = Leave.query.join(Student)
    if current_user.role == 'Department Admin':
        if not current_user.department:
            query = query.filter(Student.id == -1)
        else:
            query = query.filter(Student.department == current_user.department)
    leaves = query.order_by(Leave.id.desc()).all()
    return render_template('admin/leaves.html', leaves=leaves)

@admin_bp.route('/leaves/update/<int:leave_id>/<string:status>', methods=['POST'])
@login_required
def update_leave_status(leave_id, status):
    if not current_user.has_permission('manage_department'):

        return "Access Denied", 403
        
    if not _csrf_valid():
        abort(400, description='Invalid CSRF token')
    leave = Leave.query.get_or_404(leave_id)
    if not _can_access_student(leave.student):
        return "Access Denied", 403
    if status in ['Approved', 'Rejected']:
        leave.status = status
        db.session.commit()
        log_audit(current_user.username, current_user.role, f"Leave {status}: {leave.student.name}")
        flash(f'Leave {status}.')
    
    return redirect(url_for('admin.manage_leaves'))

@admin_bp.route('/leaves/revoke/<int:leave_id>', methods=['POST'])
@login_required
def revoke_leave(leave_id):
    if not current_user.has_permission('manage_department'):

        return "Access Denied", 403
    if not _csrf_valid():
        abort(400, description='Invalid CSRF token')
        
    reason = request.form.get('revocation_reason')
    leave = Leave.query.get_or_404(leave_id)
    if not _can_access_student(leave.student):
        return "Access Denied", 403
    
    if leave.status == 'Approved':
        leave.status = 'Revoked'
       
        notif = Notification(
            student_id=leave.student_id,
            message=f"NOTICE FROM MANAGEMENT: Your leave (Start: {leave.start_date}) has been REVOKED. Reason: {reason}",
            sender_role='Admin'
        )
        db.session.add(notif)
        db.session.commit()
        
        log_audit(current_user.username, current_user.role, f"Revoked Leave for: {leave.student.name}")
        flash('Leave revoked and student notified.')
        
    return redirect(url_for('admin.manage_leaves'))

@admin_bp.route('/leaves/delete/<int:leave_id>', methods=['POST'])
@login_required
def delete_leave(leave_id):
    if current_user.role not in ['Super Admin', 'Department Admin', 'IT Admin']:
        return "Access Denied: Admins only", 403
    if not _csrf_valid():
        abort(400, description='Invalid CSRF token')
        
    leave = Leave.query.get_or_404(leave_id)
    if not _can_access_student(leave.student):
        return "Access Denied", 403
    student_name = leave.student.name
    date = leave.start_date
    db.session.delete(leave)
    db.session.commit()
    
    log_audit(current_user.username, current_user.role, f"Permanently Deleted Leave: {student_name} ({date})")
    flash('Leave record permanently deleted.')
    return redirect(url_for('admin.manage_leaves'))

@admin_bp.route('/leaves/bulk_delete', methods=['POST'])
@login_required
def bulk_delete_leaves():
    if current_user.role not in ['Super Admin', 'IT Admin']:
        return "Access Denied: Admins only", 403
    if not _csrf_valid():
        abort(400, description='Invalid CSRF token')
        
    from models import Student
    delete_type = request.form.get('delete_type')
    delete_value = request.form.get('delete_value')
    
    count = 0
    if delete_type == 'student':
        leaves = Leave.query.join(Student).filter(Student.erp_id == delete_value).all()
        for l in leaves:
            db.session.delete(l)
            count += 1
        db.session.commit()
        log_audit(current_user.username, current_user.role, f"Bulk Deleted {count} Leaves for Student ERP: {delete_value}")
        flash(f'Permanently deleted {count} leave records for student ERP {delete_value}.')
        
    elif delete_type == 'department':
        leaves = Leave.query.join(Student).filter(Student.department == delete_value).all()
        for l in leaves:
            db.session.delete(l)
            count += 1
        db.session.commit()
        log_audit(current_user.username, current_user.role, f"Bulk Deleted {count} Leaves for Department: {delete_value}")
        flash(f'Permanently deleted {count} leave records for department {delete_value}.')
        
    return redirect(url_for('admin.manage_leaves'))
@admin_bp.route('/intruders')
@login_required
def intruders():
    if not current_user.has_permission('view_logs') or current_user.role not in ('Super Admin', 'IT Admin'):

        return "Access Denied", 403
    
    intruder_files = []
    intruders_dir = "intruders"
    
    if os.path.exists(intruders_dir):
        files = sorted(os.listdir(intruders_dir), reverse=True)
        for f in files:
            if f.startswith('intruder_') and f.endswith('.jpg'):
                try:
                    timestamp = int(f.split('_')[1].split('.')[0])
                    from datetime import datetime
                    dt = datetime.fromtimestamp(timestamp)
                    intruder_files.append({
                        'filename': f,
                        'date': dt.strftime('%Y-%m-%d'),
                        'time': dt.strftime('%H:%M:%S')
                    })
                except:
                    pass
                    
    return render_template('admin/intruders.html', intruders=intruder_files)

from flask import send_from_directory

@admin_bp.route('/intruders/image/<filename>')
@login_required
def get_intruder_image(filename):
    if not current_user.has_permission('view_logs') or current_user.role not in ('Super Admin', 'IT Admin'):

        return "Access Denied", 403
    return send_from_directory(os.path.abspath("intruders"), filename)

@admin_bp.route('/location', methods=['GET', 'POST'])
@login_required
def manage_location():
    if not current_user.has_permission('system_config'):
        return "Access Denied", 403
    
    if request.method == 'POST':
        action = request.form.get('action')
        
        if action == 'add':
            zone_name = request.form.get('zone_name')
            zone_type = request.form.get('zone_type', 'Classroom')
            coords = request.form.get('coordinates')
            
            if not zone_name or not coords:
                flash('Zone Name and Polygon Coordinates are required.', 'error')
                return redirect(url_for('admin.manage_location'))
            
            try:
                import json
                json.loads(coords)
                new_zone = GeofenceZone(name=zone_name, zone_type=zone_type, coordinates_json=coords)
                db.session.add(new_zone)
                db.session.commit()
                log_audit(current_user.username, current_user.role, "Created Micro-Zone", f"Zone: {zone_name}")
                flash(f'Micro-Zone ({zone_name}) saved successfully!', 'success')
            except Exception as e:
                flash(f'Error saving zone: {str(e)}', 'error')
                
        elif action == 'delete':
            zone_id = request.form.get('zone_id')
            zone = GeofenceZone.query.get(zone_id)
            if zone:
                db.session.delete(zone)
                db.session.commit()
                log_audit(current_user.username, current_user.role, "Deleted Micro-Zone", f"Zone ID: {zone_id}")
                flash('Micro-Zone deleted.', 'success')
                
        return redirect(url_for('admin.manage_location'))
        
    zones = GeofenceZone.query.all()
    return render_template('admin/location.html', zones=zones, api_key=os.environ.get('GOOGLE_MAPS_API_KEY', ''))

@admin_bp.route('/rules', methods=['GET', 'POST'])
@login_required
def manage_rules():
    if not current_user.has_permission('manage_department'):

        return "Access Denied", 403
    if current_user.role == 'Department Admin' and not current_user.department:
        return "Access Denied", 403
    
    if request.method == 'POST':
        if not _csrf_valid():
            abort(400, description='Invalid CSRF token')
        action = request.form.get('action')
        
        if action == 'add' or action == 'edit':
            rule_id = request.form.get('rule_id')
            dept_name = request.form.get('department_name', '').strip()
            if current_user.role == 'Department Admin' and dept_name != current_user.department:
                return "Access Denied", 403
            late_time = request.form.get('late_time')
            early_exit = request.form.get('early_exit_time')
            min_att = float(request.form.get('min_attendance_percent'))
            
            lat_str = request.form.get('latitude')
            lng_str = request.form.get('longitude')
            radius_str = request.form.get('radius')
            
            rule = None
            if rule_id:
                rule = DepartmentRule.query.get(rule_id)
                if rule and current_user.role == 'Department Admin' and rule.department_name != current_user.department:
                    return "Access Denied", 403
                
            if not rule:
                rule = DepartmentRule.query.filter_by(department_name=dept_name).first()
                if not rule:
                    rule = DepartmentRule(department_name=dept_name)
                    db.session.add(rule)
            
            rule.department_name = dept_name
                
            rule.late_time = late_time
            rule.early_exit_time = early_exit
            rule.min_attendance_percent = min_att
            try:
                if lat_str and lng_str:
                    rule.latitude = float(lat_str)
                    rule.longitude = float(lng_str)
                if radius_str:
                    rule.radius = float(radius_str)
            except ValueError:
                pass 

            db.session.commit()
            flash(f'Rules for {dept_name} saved successfully.', 'success')
            
        elif action == 'delete':
            rule_id = request.form.get('rule_id')
            rule = DepartmentRule.query.get(rule_id)
            if rule:
                if current_user.role == 'Department Admin' and rule.department_name != current_user.department:
                    return "Access Denied", 403
                db.session.delete(rule)
                db.session.commit()
                flash('Rule deleted.', 'success')
                
        return redirect(url_for('admin.manage_rules'))
        
    rules_query = DepartmentRule.query
    if current_user.role == 'Department Admin':
        rules_query = rules_query.filter_by(department_name=current_user.department)
    rules = rules_query.all()
    return render_template('admin/rules.html', rules=rules)

@admin_bp.route('/privacy')
@login_required
def privacy_policy():
    if current_user.role not in ['Super Admin', 'IT Admin', 'Department Admin']:

        return "Access Denied", 403
    return render_template('admin/privacy.html')

@admin_bp.route('/emergency', methods=['GET'])
@login_required
def emergency_dashboard():
    if current_user.role not in ['Super Admin', 'IT Admin', 'Department Admin']:
        return "Access Denied", 403
    
    from models import SystemSettings, AccessLog, Student
    from datetime import datetime
    
    settings = SystemSettings.query.first()
    today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    latest_logs_subquery = db.session.query(
        AccessLog.student_name,
        db.func.max(AccessLog.timestamp).label('latest_time')
    ).filter(AccessLog.timestamp >= today_start).group_by(AccessLog.student_name).subquery()
    
    present_logs = db.session.query(AccessLog).join(
        latest_logs_subquery,
        db.and_(
            AccessLog.student_name == latest_logs_subquery.c.student_name,
            AccessLog.timestamp == latest_logs_subquery.c.latest_time
        )
    ).filter(AccessLog.entry_type == 'IN').all()
    
    return render_template('admin/emergency.html', settings=settings, present_logs=present_logs)

@admin_bp.route('/emergency/toggle', methods=['POST'])
@login_required
def toggle_emergency():
    if current_user.role not in ['Super Admin', 'IT Admin', 'Department Admin']:
        return "Access Denied", 403
        
    from models import SystemSettings
    from utils.logger import log_audit
    
    settings = SystemSettings.query.first()
    
    action = request.form.get('action')
    if action == 'enable':
        settings.emergency_mode = True
        settings.emergency_message = request.form.get('emergency_message', 'EMERGENCY: Please follow emergency protocols immediately.')
        log_audit(current_user.username, current_user.role, "Enabled Emergency Mode", settings.emergency_message)
        flash('CRITICAL: Emergency Mode is now ACTIVE. Attendance is locked.', 'danger')
    elif action == 'disable':
        settings.emergency_mode = False
        log_audit(current_user.username, current_user.role, "Disabled Emergency Mode")
        flash('Emergency Mode deactivated. Normal operations resumed.', 'success')
        
    db.session.commit()
    return redirect(url_for('admin.emergency_dashboard'))

@admin_bp.route('/emergency/export', methods=['GET'])
@login_required
def export_emergency_list():
    if current_user.role not in ['Super Admin', 'IT Admin', 'Department Admin']:
        return "Access Denied", 403
        
    import io
    import csv
    from flask import Response
    from models import AccessLog
    from datetime import datetime
    
    today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    
    latest_logs_subquery = db.session.query(
        AccessLog.student_name,
        db.func.max(AccessLog.timestamp).label('latest_time')
    ).filter(AccessLog.timestamp >= today_start).group_by(AccessLog.student_name).subquery()
    
    present_logs = db.session.query(AccessLog).join(
        latest_logs_subquery,
        db.and_(
            AccessLog.student_name == latest_logs_subquery.c.student_name,
            AccessLog.timestamp == latest_logs_subquery.c.latest_time
        )
    ).filter(AccessLog.entry_type == 'IN').all()
    
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Name', 'Role', 'Status', 'Last Check-In Time'])
    
    for log in present_logs:
        writer.writerow([
            log.student_name,
            log.role,
            log.status,
            log.timestamp.strftime('%Y-%m-%d %H:%M:%S')
        ])
        
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-disposition": f"attachment; filename=emergency_roster_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"}
    )
    
@admin_bp.route('/sync', methods=['GET', 'POST'])
@login_required
def manual_sync():
    if current_user.role not in ['Super Admin', 'IT Admin']:
        return "Access Denied", 403
        
    from models import AccessLog
    from utils.cloud_sync import sync_offline_logs, has_internet_connection
    
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'sync_now':
            if has_internet_connection():
                from flask import current_app
                sync_offline_logs(current_app._get_current_object())
                flash('Manual Cloud Sync triggered successfully!', 'success')
            else:
                flash('Sync failed: No active internet connection detected.', 'danger')
        return redirect(url_for('admin.manual_sync'))
    offline_logs = AccessLog.query.filter_by(synced_to_cloud=False).order_by(AccessLog.timestamp.desc()).all()
    connected = has_internet_connection()
    
    return render_template('admin/sync.html', pending_logs=offline_logs, is_connected=connected)
