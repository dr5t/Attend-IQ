from flask import Blueprint, render_template, request, redirect, url_for, flash, session, Response
from flask_login import login_user, login_required, logout_user, current_user
from werkzeug.security import check_password_hash
from models import db, Student, AccessLog, Leave, Notification, LocationSettings
from utils.email_sender import send_email_async
from utils.access_control import is_access_allowed
from utils.geo import calculate_distance
from datetime import datetime
import face_recognition
import numpy as np
import os
import json
from config import TOLERANCE
from models import DepartmentRule

student_bp = Blueprint('student', __name__)

@student_bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        allowed, msg = is_access_allowed('student')
        if not allowed:
            flash(msg)
            return redirect(url_for('student.login'))

        erp_id = request.form.get('erp_id')
        password = request.form.get('password')
        
        student = Student.query.filter_by(erp_id=erp_id).first()
        
        if student:
            if password:
                if check_password_hash(student.password_hash, password):
                    login_user(student)
                    try:
                        from utils.logger import log_to_db
                        log_to_db(student.name, 'student', 'Authorized')
                    except: pass
                    
                    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    subject = f"Access Granted (Password): Dr-D ID {student.erp_id[-4:]}"
                    body = f"Hello {student.name},\n\nYour attendance system was accessed successfully via PASSWORD at {now}.\n\nIf this was you, no action is needed."
                    if student.email:
                        send_email_async(student.email, subject, body)
                    
                    
                    if getattr(student, 'requires_reenrollment', False):
                        dest = url_for('auth.re_enroll')
                    else:
                        dest = url_for('student.dashboard')
                        
                    return render_template('success_redirect.html', redirect_url=dest)
                else:
                    flash('Invalid Password')
                    return redirect(url_for('student.login'))

            session['attempting_login_student_id'] = student.id
            session['face_attempts'] = 0
            return redirect(url_for('student.verify_face_page'))
        else:
            flash('Invalid Dr-D ID')
            
    return render_template('student/login_erp.html')

@student_bp.route('/verify', methods=['GET'])
def verify_face_page():
    student_id = session.get('attempting_login_student_id')
    if not student_id:
        return redirect(url_for('student.login'))
    
    student = Student.query.get(student_id)
    return render_template('student/verify_face.html', student=student)

@student_bp.route('/api/check_face', methods=['POST'])
def check_face():
    student_id = session.get('attempting_login_student_id')
    if not student_id:
        return {'status': 'error', 'message': 'Session expired'}, 400

    file = request.files['image']
    student = Student.query.get(student_id)
    if not student.face_encoding_path or not os.path.exists(student.face_encoding_path):
         return {'status': 'fail', 'message': 'Reference photo missing. Contact Admin.'}

    known_image = face_recognition.load_image_file(student.face_encoding_path)
    known_encodings = face_recognition.face_encodings(known_image)
    
    if not known_encodings:
        return {'status': 'fail', 'message': 'Bad reference photo. Contact Admin.'}
    
    known_encoding = known_encodings[0]
    img = face_recognition.load_image_file(file)
    unknown_encodings = face_recognition.face_encodings(img)

    if len(unknown_encodings) > 0:
        match = face_recognition.compare_faces([known_encoding], unknown_encodings[0], tolerance=TOLERANCE)
        if match[0]:
            login_user(student) 
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            subject = f"Access Granted: Dr-D ID {student.erp_id[-4:]}"
            body = f"Hello {student.name},\n\nYour attendance system was accessed successfully via Face Verification at {now}.\n\nIf this was you, no action is needed."
            if student.email:
                send_email_async(student.email, subject, body)
            
            return {'status': 'success', 'redirect': url_for('student.dashboard')}
   
    attempts = session.get('face_attempts', 0) + 1
    session['face_attempts'] = attempts
    
    if attempts >= 3:
        return {'status': 'fallback', 'redirect': url_for('student.login_password')}
        
    return {'status': 'fail', 'attempts': attempts}

@student_bp.route('/login/password', methods=['GET', 'POST'])
def login_password():
    student_id = session.get('attempting_login_student_id')
    if not student_id:
        return redirect(url_for('student.login'))
        
    student = Student.query.get(student_id)

    if request.method == 'POST':
        from utils.access_control import is_access_allowed, get_active_class
        allowed, msg = is_access_allowed('student')
        if not allowed:
            flash(msg)
            return redirect(url_for('student.login_password'))
            
        class_active, class_msg, active_class = get_active_class(student.department or "General")
        if not class_active:
            flash(class_msg)
            return redirect(url_for('student.login_password'))
            
        user_lat = request.form.get('latitude')
        user_lng = request.form.get('longitude')
        
        if not user_lat or not user_lng:
             flash('Location access is required to mark attendance.')
             return redirect(url_for('student.login_password'))
             
        from models import DepartmentRule, GeofenceZone
        from utils.geo import is_point_in_polygon, calculate_distance
        import json

        loc_valid = False
        loc_msg = ""
        
        # 1. Department Rule Priority Check
        if student.department:
            dept_rule = DepartmentRule.query.filter_by(department_name=student.department).first()
            if dept_rule and dept_rule.latitude and dept_rule.longitude:
                try:
                    dist = calculate_distance(float(user_lat), float(user_lng), dept_rule.latitude, dept_rule.longitude)
                    if dist <= dept_rule.radius:
                        loc_valid = True
                        session['current_micro_zone'] = f"{student.department} (Dept)"
                    else:
                        loc_msg = f"Outside {student.department} Anchor. ({int(dist)}m away, {int(dept_rule.radius)}m required)"
                except Exception as e:
                    loc_msg = "Department location processing error."
            else:
                loc_valid = None # Fallback to micro-zones
        else:
            loc_valid = None
            
        # 2. Fallback to General Micro-Zones
        if loc_valid is None:
            zones = GeofenceZone.query.all()
            if zones:
                try:
                    user_lat_f = float(user_lat)
                    user_lng_f = float(user_lng)
                    for zone in zones:
                        poly_points = json.loads(zone.coordinates_json)
                        if is_point_in_polygon(user_lat_f, user_lng_f, poly_points):
                            loc_valid = True
                            session['current_micro_zone'] = zone.name
                            break
                    if not loc_valid:
                        loc_msg = 'Attendance restricted. You are outside all authorized Micro-Zones.'
                except Exception as e:
                    loc_msg = f'Error determining map location: {str(e)}'
            else:
                 loc_valid = True # No rules globally
                 
        if not loc_valid:
            flash(loc_msg)
            return redirect(url_for('student.login_password'))

        password = request.form.get('password')
        entry_type = request.form.get('entry_type', 'IN')
        
        if check_password_hash(student.password_hash, password):
            login_user(student)
            
            rule = DepartmentRule.query.filter_by(department_name=student.department).first() if student.department else None
            if not rule:
                 rule = DepartmentRule.query.filter_by(department_name='General').first()
                 
            flags = []
            current_time_str = datetime.now().strftime("%H:%M")
            if rule:
                 if entry_type == 'IN' and current_time_str > rule.late_time:
                      flags.append('LATE')
                 elif entry_type == 'OUT' and current_time_str < rule.early_exit_time:
                      flags.append('EARLY_EXIT')
                      
            flag_str = ', '.join(flags)

            try:
                from utils.logger import log_to_db
                sub = active_class.subject if active_class else None
                fac = active_class.faculty if active_class else None
                rm = active_class.room if active_class else None
                log_to_db(student.name, 'student', 'Authorized', entry_type=entry_type, flags=flag_str, subject=sub, faculty=fac, room=rm)
            except: pass
            
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            subject = f"Access Granted (Password): Dr-D ID {student.erp_id[-4:]}"
            body = f"Hello {student.name},\n\nYour attendance system was accessed successfully via PASSWORD ({entry_type}) at {now}.\n\nIf this was you, no action is needed."
            if student.email:
                send_email_async(student.email, subject, body)
                
            if 'LATE' in flags:
                subject_late = f"Attendance Alert: Late Entry"
                body_late = f"Hello {student.name},\n\nYou have been marked as LATE today ({current_time_str}). The cutoff time for {student.department or 'General'} is {rule.late_time}."
                if student.email: send_email_async(student.email, subject_late, body_late)
                db.session.add(Notification(student_id=student.id, message=f"Late Entry marked at {current_time_str}."))
                db.session.commit()
                
            elif 'EARLY_EXIT' in flags:
                subject_early = f"Attendance Alert: Early Exit"
                body_early = f"Hello {student.name},\n\nYou have been marked for an EARLY EXIT today ({current_time_str}). You checked out before the required time of {rule.early_exit_time}."
                if student.email: send_email_async(student.email, subject_early, body_early)
                db.session.add(Notification(student_id=student.id, message=f"Early Exit marked at {current_time_str}."))
                db.session.commit()
                
            if getattr(student, 'requires_reenrollment', False):
                flash('Your facial biometric data seems outdated. Please re-enroll your face to continue.', 'warning')
                return redirect(url_for('auth.re_enroll'))
                
            return redirect(url_for('student.dashboard'))
        else:
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            subject = f"SECURITY ALERT: Failed Login Attempt for Dr-D {student.erp_id[-4:]}"
            body = f"Hello {student.name},\n\nSomeone is trying to get access of your system at {now}. \n\nPlease review it.\n\nIf it is you, please ignore the message but if not, please contact management of the system to secure your account."
        
            if student.email:
                send_email_async(student.email, subject, body)
                
            flash('Invalid Password')

    return render_template('student/login_password.html', student=student)

from models import db, Student, AccessLog, Leave, Notification


@student_bp.route('/leave', methods=['GET', 'POST'])
@login_required
def apply_leave():
    if request.method == 'POST':
        start = request.form.get('start_date')
        end = request.form.get('end_date')
        reason = request.form.get('reason')
        
        leave = Leave(student_id=current_user.id, start_date=start, end_date=end, reason=reason)
        db.session.add(leave)
        db.session.commit()
        flash('Leave applied successfully.')
        return redirect(url_for('student.dashboard'))
        
    return render_template('student/leave.html')

@student_bp.route('/leaves')
@login_required
def my_leaves():
    leaves = Leave.query.filter_by(student_id=current_user.id).order_by(Leave.id.desc()).all()
    return render_template('student/my_leaves.html', leaves=leaves)

@student_bp.route('/leave/revoke/<int:leave_id>')
@login_required
def revoke_leave(leave_id):
    leave = Leave.query.get_or_404(leave_id)
    if leave.student_id != current_user.id:
        flash('Unauthorized action.')
        return redirect(url_for('student.dashboard'))
    
    if leave.status in ['Pending', 'Approved']:
        leave.status = 'Revoked'
        db.session.commit()
        flash('Leave application revoked successfully.')
    else:
        flash('Cannot revoke this leave.')
        
    next_page = request.args.get('next_page')
    if next_page == 'my_leaves':
        return redirect(url_for('student.my_leaves'))
        
    return redirect(url_for('student.dashboard'))

@student_bp.route('/dashboard')
@login_required
def dashboard():
    notifications = Notification.query.filter_by(student_id=current_user.id).order_by(Notification.timestamp.desc()).all()
    return render_template('student/dashboard.html', student=current_user, notifications=notifications)
