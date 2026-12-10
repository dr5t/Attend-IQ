from flask import Blueprint, render_template, request, redirect, url_for, flash, session, abort
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash
import os
import hmac
from models import db, Student
from utils.logger import log_to_db

staff_bp = Blueprint('staff', __name__)


def _is_department_scoped():
    return current_user.role in ('Faculty', 'Department Staff', 'Department Admin')


def _students_for_user():
    query = Student.query
    if _is_department_scoped():
        if not current_user.department:
            return query.filter(Student.id == -1)
        return query.filter(Student.department == current_user.department)
    return query


def _can_access_student(student):
    return not _is_department_scoped() or (
        current_user.department and student.department == current_user.department
    )


def _csrf_valid():
    expected = session.get('_csrf_token', '')
    supplied = request.form.get('csrf_token', '')
    return bool(expected and supplied and hmac.compare_digest(expected, supplied))

@staff_bp.route('/dashboard')
@login_required
def dashboard():
    if not (current_user.has_permission('view_students') or current_user.has_permission('monitor_batch')):
        return "Access Denied", 403
    return render_template('staff/dashboard.html')

@staff_bp.route('/students')
@login_required
def manage_students():
    if not current_user.has_permission('view_students'):
        return "Access Denied", 403
    students = _students_for_user().all()
    return render_template('staff/students.html', students=students)

@staff_bp.route('/students/add', methods=['POST'])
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
        return redirect(url_for('staff.manage_students'))
    
    if 'photo' not in request.files:
        flash('No photo uploaded')
        return redirect(url_for('staff.manage_students'))
    
    file = request.files['photo']
    if file.filename == '':
        flash('No photo selected')
        return redirect(url_for('staff.manage_students'))

    if file:
        filename = secure_filename(f"{name}_erp{erp_id}.jpg")
        photo_path = os.path.join("authorized_faces", filename)
        file.save(photo_path)

        new_student = Student(
            name=name, 
            email=email, 
            erp_id=erp_id,
            password_hash=generate_password_hash(password),
            face_encoding_path=photo_path,
            department=current_user.department if _is_department_scoped() else request.form.get('department'),
            parent_name=request.form.get('parent_name'),
            mobile_number=request.form.get('mobile_number'),
            address=request.form.get('address')
        )
        db.session.add(new_student)
        db.session.commit()
        log_to_db(current_user.username, current_user.role, f"Created Student: {name} ({erp_id})")
        flash('Student added. Restart server for face rec changes.')
    
    return redirect(url_for('staff.manage_students'))

@staff_bp.route('/students/delete/<int:student_id>', methods=['POST'])
@login_required
def delete_student(student_id):
    if not current_user.has_permission('view_students'):
        return "Access Denied", 403
    if not _csrf_valid():
        abort(400, description='Invalid CSRF token')
    
    student = db.session.get(Student, student_id)
    if not student:
        abort(404)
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
        log_to_db(current_user.username, current_user.role, f"Deleted Student: {student.name}")
        flash('Student deleted.')
    return redirect(url_for('staff.manage_students'))

@staff_bp.route('/students/edit/<int:student_id>', methods=['GET', 'POST'])
@login_required
def edit_student(student_id):
    if not current_user.has_permission('view_students'):
        return "Access Denied", 403
        
    student = db.session.get(Student, student_id)
    if not student:
        abort(404)
    if not _can_access_student(student):
        return "Access Denied", 403
    
    if request.method == 'POST':
        if not _csrf_valid():
            abort(400, description='Invalid CSRF token')
        student.name = request.form.get('name')
        student.email = request.form.get('email')
        
        file = request.files.get('photo')
        if file and file.filename != '':
            if student.face_encoding_path and os.path.exists(student.face_encoding_path):
                try:
                    os.remove(student.face_encoding_path)
                except:
                    pass
            filename = secure_filename(f"{student.name}.jpg")
            photo_path = os.path.join("authorized_faces", filename)
            file.save(photo_path)
            student.face_encoding_path = photo_path
            flash('Photo updated. Server restart required for face recognition changes.')
            
        db.session.commit()
        log_to_db(current_user.username, current_user.role, f"Updated Student: {student.name}")
        flash('Student record updated.')
        return redirect(url_for('staff.manage_students'))

    return render_template('staff/edit_student.html', student=student)

from models import Leave, Notification

@staff_bp.route('/leaves')
@login_required
def manage_leaves():
    if not current_user.has_permission('manage_leaves'):
        return "Access Denied", 403
    
    query = Leave.query.join(Student)
    if _is_department_scoped():
        if not current_user.department:
            query = query.filter(Student.id == -1)
        else:
            query = query.filter(Student.department == current_user.department)
    leaves = query.order_by(Leave.id.desc()).all()
    return render_template('staff/leaves.html', leaves=leaves)

@staff_bp.route('/leaves/update/<int:leave_id>/<string:status>', methods=['POST'])
@login_required
def update_leave_status(leave_id, status):
    if not current_user.has_permission('manage_leaves'):
        return "Access Denied", 403
        
    if not _csrf_valid():
        abort(400, description='Invalid CSRF token')
    leave = Leave.query.get_or_404(leave_id)
    if not _can_access_student(leave.student):
        return "Access Denied", 403
    if status in ['Approved', 'Rejected']:
        leave.status = status
        db.session.commit()
        log_to_db(current_user.username, current_user.role, f"Leave {status}: {leave.student.name}")
        flash(f'Leave {status}.')
    
    return redirect(url_for('staff.manage_leaves'))

@staff_bp.route('/leaves/revoke/<int:leave_id>', methods=['POST'])
@login_required
def revoke_leave(leave_id):
    if not current_user.has_permission('manage_leaves'):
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
            sender_role='Staff'
        )
        db.session.add(notif)
        db.session.commit()
        
        log_to_db(current_user.username, current_user.role, f"Revoked Leave for: {leave.student.name}")
        flash('Leave revoked and student notified.')
        
    return redirect(url_for('staff.manage_leaves'))

@staff_bp.route('/logs')
@login_required
def view_logs():
    if not current_user.has_permission('view_logs'):
        return "Access Denied", 403
    if current_user.role not in ('Super Admin', 'IT Admin'):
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
