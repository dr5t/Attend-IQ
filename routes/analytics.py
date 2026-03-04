from flask import Blueprint, jsonify, render_template, Response
import csv
import os
from models import db, AccessLog, Leave, Student, DepartmentRule, Notification
from sqlalchemy import func, cast, String
import json
from datetime import datetime, date, timedelta
analytics_bp = Blueprint('analytics', __name__)

@analytics_bp.route('/dashboard')
def dashboard():
    
    total_scans = AccessLog.query.count()
    student_scans = AccessLog.query.filter(AccessLog.role.ilike('%student%')).count()
    staff_scans = AccessLog.query.filter(AccessLog.role.ilike('%staff%')).count()
    admin_scans = AccessLog.query.filter(AccessLog.role.ilike('%admin%')).count()
    unknown_scans = AccessLog.query.filter(
        (AccessLog.role == 'intruder') | (AccessLog.role == 'unknown') | (AccessLog.status == 'Unauthorized')
    ).count()

    pending_leaves = Leave.query.filter_by(status='Pending').count()
    today = date.today()
    last_7_days = [today - timedelta(days=i) for i in range(6, -1, -1)]
    labels_7d = [d.strftime('%b %d') for d in last_7_days]
    
    student_trend = [0] * 7
    staff_trend = [0] * 7
    admin_trend = [0] * 7
    intruder_trend = [0] * 7
    start_date = datetime.combine(last_7_days[0], datetime.min.time())
    recent_logs = AccessLog.query.filter(AccessLog.timestamp >= start_date).all()
    
    peak_hours = [0] * 24
    dept_counts = {}
    
    for log in recent_logs:
        day_idx = (log.timestamp.date() - last_7_days[0]).days
        if 0 <= day_idx < 7:
            r = log.role.lower() if log.role else ""
            if "student" in r: student_trend[day_idx] += 1
            elif "staff" in r: staff_trend[day_idx] += 1
            elif "admin" in r: admin_trend[day_idx] += 1
            elif "intruder" in r or log.status == "Unauthorized": intruder_trend[day_idx] += 1
        peak_hours[log.timestamp.hour] += 1
    students = Student.query.all()
    for s in students:
        d = s.department or "General"
        dept_counts[d] = dept_counts.get(d, 0) + 1
        
    dept_labels = list(dept_counts.keys())
    dept_values = list(dept_counts.values())

    return render_template('admin/analytics.html', 
                           total_count=total_scans,
                           student_count=student_scans,
                           staff_count=staff_scans,
                           admin_count=admin_scans,
                           unknown_count=unknown_scans,
                           pending_leaves=pending_leaves,
                           labels_7d=json.dumps(labels_7d),
                           student_trend=json.dumps(student_trend),
                           staff_trend=json.dumps(staff_trend),
                           admin_trend=json.dumps(admin_trend),
                           intruder_trend=json.dumps(intruder_trend),
                           peak_hours=json.dumps(peak_hours),
                           dept_labels=json.dumps(dept_labels),
                           dept_values=json.dumps(dept_values)
                           )

@analytics_bp.route('/export')
def export_csv():
    import io
    output = io.StringIO()
    writer = csv.writer(output)
   
    writer.writerow(['ID', 'Timestamp', 'Name', 'Role', 'Status', 'Image Path', 'Subject', 'Faculty', 'Room'])
    

    logs = AccessLog.query.order_by(AccessLog.timestamp.desc()).all()
    for log in logs:
        writer.writerow([log.id, log.timestamp, log.student_name, log.role, log.status, log.snapshot_path, log.subject, log.faculty, log.room])
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-disposition": "attachment; filename=access_logs.csv"}
    )

@analytics_bp.route('/audit', methods=['GET'])
def run_audit():
    students = Student.query.all()
    flag_count = 0
    
    total_system_days = db.session.query(func.date(AccessLog.timestamp)).distinct().count()
    if total_system_days == 0:
         from flask import flash, redirect, url_for
         flash("Cannot run audit: No attendance data exists yet.", "warning")
         return redirect(url_for('admin.dashboard'))
    
    for student in students:
        rule = DepartmentRule.query.filter_by(department_name=student.department).first() if student.department else None
        if not rule:
             rule = DepartmentRule.query.filter_by(department_name='General').first()
        
        required_percent = rule.min_attendance_percent if rule else 75.0
        days_present = db.session.query(func.date(AccessLog.timestamp)).filter_by(student_name=student.name, status='Authorized').distinct().count()
        attendance_percent = (days_present / total_system_days) * 100.0 if total_system_days > 0 else 0
        
        if attendance_percent < required_percent:
            flag_count += 1
            msg = f"WARNING: Your attendance is currently {attendance_percent:.1f}%. This is below the {student.department or 'General'} department requirement of {required_percent}%."
            notif = Notification(student_id=student.id, message=msg, sender_role='Admin Audit')
            db.session.add(notif)
            if student.email:
                from utils.email_sender import send_email_async
                send_email_async(
                    student.email, 
                    "Low Attendance Warning", 
                    f"Hello {student.name},\n\n{msg}\n\nPlease contact administration."
                )
                
    db.session.commit()
    from flask import flash, redirect, url_for
    flash(f"Audit Complete! {flag_count} students were flagged for low attendance.", "success")
    return redirect(url_for('admin.manage_rules'))

@analytics_bp.route('/api/system_health')
def system_health():
    import psutil
    import time
    from routes.smart_login import FACE_CACHE
    
    cpu_usage = psutil.cpu_percent(interval=None)
    mem_info = psutil.virtual_memory()
    mem_usage = mem_info.percent
    pid = os.getpid()
    p = psutil.Process(pid)
    process_uptime = time.time() - p.create_time()
    uptime_hours = round(process_uptime / 3600, 2)
    uptime_mins = round(process_uptime / 60, 1)
    
    time_str = f"{uptime_hours} hrs" if uptime_hours >= 1.0 else f"{uptime_mins} mins"
    
    return jsonify({
        'cpu': cpu_usage,
        'memory': mem_usage,
        'uptime': time_str,
        'cache': len(FACE_CACHE)
    })

@analytics_bp.route('/api/anomalies')
def detect_anomalies():
    from collections import defaultdict
    today = date.today()
    
    anomalies = []
    
    # 1. Suspicious Simultaneous Check-ins (Multiple password check-ins in exact same second)
    today_start = datetime.combine(today, datetime.min.time())
    suspicious_logs = db.session.query(
        AccessLog.timestamp, func.count(AccessLog.id)
    ).filter(
        AccessLog.timestamp >= today_start,
        AccessLog.status == 'Authorized',
        AccessLog.entry_type == 'IN',
        AccessLog.role == 'student'
    ).group_by(AccessLog.timestamp).having(func.count(AccessLog.id) > 1).all()
    
    for log_time, count in suspicious_logs:
        users = AccessLog.query.filter_by(timestamp=log_time, entry_type='IN').all()
        names = [u.student_name for u in users]
        anomalies.append({
            'type': 'danger',
            'title': 'Suspicious Simultaneous Check-in',
            'message': f"{count} students ({', '.join(names)}) checked in at the exact same second ({log_time.strftime('%H:%M:%S')}). Possible credential sharing."
        })

    # 2. Sudden Department Drops (> 30% drop from 7-day average)
    last_7_days_start = today - timedelta(days=7)
    students = Student.query.all()
    
    dept_today = defaultdict(int)
    dept_history = defaultdict(list)
    
    # Get today's unique checkins by dept
    today_logs = db.session.query(AccessLog.student_name).filter(
        AccessLog.timestamp >= today_start, AccessLog.entry_type == 'IN'
    ).distinct().all()
    today_names = [l[0] for l in today_logs]
    
    for s in students:
        dept = s.department or "General"
        if s.name in today_names:
            dept_today[dept] += 1
            
    # Get historical checkins
    hist_logs = db.session.query(
        func.date(AccessLog.timestamp).label("d"), 
        AccessLog.student_name
    ).filter(
        AccessLog.timestamp >= datetime.combine(last_7_days_start, datetime.min.time()),
        AccessLog.timestamp < today_start,
        AccessLog.entry_type == 'IN'
    ).distinct().all()
    
    hist_counts_by_day = defaultdict(lambda: defaultdict(int))
    for d, s_name in hist_logs:
        student_obj = next((s for s in students if s.name == s_name), None)
        if student_obj:
            dept = student_obj.department or "General"
            hist_counts_by_day[d][dept] += 1
            
    for dept in set([s.department or "General" for s in students]):
        daily_counts = [hist_counts_by_day[d].get(dept, 0) for d in hist_counts_by_day]
        avg = sum(daily_counts) / max(1, len(daily_counts))
        if avg > 2 and dept_today.get(dept, 0) < (avg * 0.7):
            drop_pct = int((1 - (dept_today.get(dept, 0) / avg)) * 100)
            anomalies.append({
                'type': 'warning',
                'title': 'Sudden Attendance Drop',
                'message': f"{dept} Department attendance is down {drop_pct}% today compared to its 7-day average."
            })
            
    # 3. Unusual Absence Patterns (3+ consecutive absences ending yesterday)
    total_system_days = db.session.query(func.date(AccessLog.timestamp)).distinct().count()
    if total_system_days >= 3:
        for s in students:
            # Check last 3 active system days
            recent_days = db.session.query(func.date(AccessLog.timestamp)).filter(
                AccessLog.timestamp < today_start
            ).distinct().order_by(AccessLog.timestamp.desc()).limit(3).all()
            
            absent_count = 0
            for row in recent_days:
                d = row[0]
                present = db.session.query(AccessLog).filter(
                    func.date(AccessLog.timestamp) == cast(d, String),
                    AccessLog.student_name == s.name,
                    AccessLog.entry_type == 'IN'
                ).first()
                if not present: absent_count += 1
                
            if absent_count == 3:
                # Did they have a leave?
                active_leave = Leave.query.filter(
                    Leave.student_id == s.id, 
                    Leave.status == 'Approved'
                ).filter(
                    # simplified leave check
                    Leave.start_date <= (today - timedelta(days=1)).strftime('%Y-%m-%d'),
                    Leave.end_date >= (today - timedelta(days=3)).strftime('%Y-%m-%d')
                ).first()
                if not active_leave:
                    anomalies.append({
                        'type': 'info',
                        'title': 'Unusual Absence Pattern',
                        'message': f"Student '{s.name}' ({s.erp_id}) has been absent for 3 consecutive days without an approved leave."
                    })

    # 4. At-Risk Forecast (Predicting < 75%)
    if total_system_days > 5:
        for s in students:
            rule = DepartmentRule.query.filter_by(department_name=s.department).first() if s.department else None
            req_pct = rule.min_attendance_percent if rule else 75.0
            
            days_present = db.session.query(func.date(AccessLog.timestamp)).filter_by(student_name=s.name, status='Authorized').distinct().count()
            current_pct = (days_present / total_system_days) * 100.0
            
            # If they miss the next 3 days, where will they be?
            projected_days = total_system_days + 3
            projected_pct = (days_present / projected_days) * 100.0
            
            if current_pct >= req_pct and projected_pct < req_pct:
                anomalies.append({
                    'type': 'warning',
                    'title': 'At-Risk Student Forecast',
                    'message': f"Forecast: '{s.name}' ({current_pct:.1f}%) will drop below the {req_pct}% threshold if they miss the next 3 days."
                })
    return jsonify(anomalies)

@analytics_bp.route('/api/bias_metrics')
def bias_metrics():
    from models import FaceAccuracyLog
    from sqlalchemy import func
    
    lighting_stats = db.session.query(
        FaceAccuracyLog.lighting_condition,
        func.avg(FaceAccuracyLog.euclidean_distance).label('avg_dist')
    ).group_by(FaceAccuracyLog.lighting_condition).all()
    
    chart_labels = []
    chart_data = []
    for row in lighting_stats:
        chart_labels.append(row[0] or 'Unknown')
        chart_data.append(round(row[1], 3) if row[1] else 0)
        
    return jsonify({
        'labels': chart_labels,
        'data': chart_data
    })
