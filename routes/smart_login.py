from flask import Blueprint, request, jsonify, url_for, session
from flask_login import login_user
from models import User, Student, db, LocationSettings, DepartmentRule, GeofenceZone, FaceAccuracyLog, Notification
from config import TOLERANCE, HIGH_CONFIDENCE_THRESHOLD
from utils.access_control import is_access_allowed, get_active_class
from utils.face_handler import load_directory_faces
from utils.geo import calculate_distance, is_point_in_polygon
from utils.logger import log_to_db
from utils.email_sender import send_intruder_alert, send_email_async
import face_recognition
import os
import numpy as np
import datetime
import threading
import json
import time
import cv2
import gc

smart_login_bp = Blueprint('smart_login', __name__)

FACE_CACHE = {}
CACHE_LOCK = threading.Lock()

def refresh_face_cache():
    global FACE_CACHE
    
    with CACHE_LOCK:
        if len(FACE_CACHE) > 0:
            print(f"[DEBUG] Cache already has {len(FACE_CACHE)} faces. Skipping reload.")
            return

        print("[INFO] Refreshing Face Cache...")
        temp_cache = {}
        
        try:
            students = Student.query.filter(Student.face_encoding_path.isnot(None)).all()
            for student in students:
                if student.face_encoding_path and os.path.exists(student.face_encoding_path):
                    try:
                        path_lower = student.face_encoding_path.lower()
                        if path_lower.endswith('.pkl'):
                            import pickle
                            with open(student.face_encoding_path, 'rb') as f:
                                encs = [pickle.load(f)]
                        else:
                            img = face_recognition.load_image_file(student.face_encoding_path)
                            encs = face_recognition.face_encodings(img)
                            
                        if encs:
                            temp_cache[f"s_{student.id}"] = encs[0]
                    except Exception as e:
                        print(f"Error loading face for Student {student.name}: {e}")

            users = User.query.filter(User.face_encoding_path.isnot(None)).all()
            for user in users:
                if user.face_encoding_path and os.path.exists(user.face_encoding_path):
                    try:
                        path_lower = user.face_encoding_path.lower()
                        if path_lower.endswith('.pkl'):
                            import pickle
                            with open(user.face_encoding_path, 'rb') as f:
                                encs = [pickle.load(f)]
                        else:
                            img = face_recognition.load_image_file(user.face_encoding_path)
                            encs = face_recognition.face_encodings(img)
                            
                        if encs:
                            temp_cache[f"u_{user.id}"] = encs[0]
                    except Exception as e:
                        print(f"Error loading face for User {user.username}: {e}")

            directory_faces = load_directory_faces()
            for role, faces in directory_faces.items():
                for face in faces:
                    key = f"file:{role}:{face['name']}"
                    temp_cache[key] = face['encoding']
            
            FACE_CACHE = temp_cache
            print(f"[INFO] Face Cache Refreshed: {len(FACE_CACHE)} faces loaded.")
            
        except Exception as e:
            print(f"[CRITICAL] Error in refresh_face_cache: {e}")


def get_head_pose(landmarks):
    def get_centroid(points):
        x = sum(p[0] for p in points) / len(points)
        y = sum(p[1] for p in points) / len(points)
        return np.array([x, y])

    nose = get_centroid(landmarks['nose_tip'])
    left_eye = get_centroid(landmarks['left_eye'])
    right_eye = get_centroid(landmarks['right_eye'])
    chin = get_centroid(landmarks['chin'])
    
    lx = nose[0] - left_eye[0]
    rx = right_eye[0] - nose[0]
    
    if rx == 0: rx = 0.001
    yaw_ratio = lx / rx
    
    avg_eye_y = (left_eye[1] + right_eye[1]) / 2
    nose_y = nose[1]
    chin_y = chin[1]
    
    eye_to_nose = nose_y - avg_eye_y
    nose_to_chin = chin_y - nose_y
    
    if nose_to_chin == 0: nose_to_chin = 0.001
    pitch_ratio = eye_to_nose / nose_to_chin
    
    pose = 'center'
    if yaw_ratio > 2.0:
        pose = 'left' 
    elif yaw_ratio < 0.5:
        pose = 'right' 
    elif pitch_ratio < 0.30:
        pose = 'up'
    elif pitch_ratio > 0.9: 
        pose = 'down'
        
    return pose, yaw_ratio, pitch_ratio

def calculate_ear(eye):
    A = np.linalg.norm(np.array(eye[1]) - np.array(eye[5]))
    B = np.linalg.norm(np.array(eye[2]) - np.array(eye[4]))
    C = np.linalg.norm(np.array(eye[0]) - np.array(eye[3]))
    return (A + B) / (2.0 * C)

@smart_login_bp.route('/api/global_face_login', methods=['POST'])
def global_face_login():
    if not FACE_CACHE:
        refresh_face_cache()
    
    if 'image' not in request.files:
        return {'status': 'error', 'message': 'No image uploaded'}, 400
        
    user_lat = request.form.get('latitude')
    user_lng = request.form.get('longitude')
    entry_type = request.form.get('entry_type', 'IN')
    session['current_entry_type'] = entry_type
    if not user_lat or not user_lng:
         return {'status': 'fail', 'message': 'Location permissions required for attendance.'}

    def validate_location(role, department=None):
        if role == 'Super Admin':
            return True, ""
            
        zones = GeofenceZone.query.all()
        if zones:
            try:
                user_lat_f = float(user_lat)
                user_lng_f = float(user_lng)
                for zone in zones:
                    poly_points = json.loads(zone.coordinates_json)
                    if is_point_in_polygon(user_lat_f, user_lng_f, poly_points):
                        session['current_micro_zone'] = zone.name
                        return True, ""
                return False, 'Outside all Authorized Micro-Zones. GNSS Lock Failed.'
            except Exception as e:
                return False, f'Micro-Zone validation error: {str(e)}'
        return True, ""

    file = request.files['image']
    try:
        from config import FRAME_RESIZE
        # Save image temporarily
        temp_img_path = "temp_face.jpg"
        file.save(temp_img_path)
        
        # Optimize: Resize image to reduce memory and CPU usage
        img = cv2.imread(temp_img_path)
        if img is None:
            return {'status': 'error', 'message': 'Invalid image uploaded'}, 400
            
        small_img = cv2.resize(img, (0, 0), fx=FRAME_RESIZE, fy=FRAME_RESIZE)
        rgb_small_img = cv2.cvtColor(small_img, cv2.COLOR_BGR2RGB)
        
        # Store for intruder alert (original resolution)
        unknown_image = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        
        face_locations = face_recognition.face_locations(rgb_small_img)
        if not face_locations:
             # Cleanup
             if os.path.exists(temp_img_path): os.remove(temp_img_path)
             return {'status': 'fail', 'message': 'Align face in frame...'}

        unknown_encodings = face_recognition.face_encodings(rgb_small_img, face_locations)
    except Exception as e:
        print(f"DEBUG: Image processing error: {e}")
        if os.path.exists(temp_img_path): os.remove(temp_img_path)
        return {'status': 'error', 'message': f'Processing error: {str(e)}'}, 400
    
    if not unknown_encodings:
         if os.path.exists(temp_img_path): os.remove(temp_img_path)
         return {'status': 'fail', 'message': 'Align face in frame...'}
    
    unknown_encoding = unknown_encodings[0]
    pending_user_id = session.get('pending_user_type_id')
    current_step = session.get('challenge_step', None)
    
    if not pending_user_id:
        with CACHE_LOCK:
            known_ids = list(FACE_CACHE.keys())
            known_encodings = list(FACE_CACHE.values())
        
        if not known_encodings:
             return {'status': 'fail', 'message': 'No registered faces.'}

        current_tolerance = float(os.environ.get('FACE_TOLERANCE', TOLERANCE))
        face_distances = face_recognition.face_distance(known_encodings, unknown_encoding)
        best_match_index = np.argmin(face_distances)
        min_dist = face_distances[best_match_index]
        
        if len(face_distances) > 1:
            sorted_dists = np.sort(face_distances)
            if (sorted_dists[1] - sorted_dists[0]) < 0.05:
                return {'status': 'fail', 'message': 'Ambiguous match. Please stand alone.'}
        
        if min_dist <= current_tolerance:
            session.pop('unknown_start', None)
            session.pop('alert_sent', None)
            
            matched_id = known_ids[best_match_index]
            matched_distance = float(face_distances[best_match_index])
            brightness = np.mean(unknown_image)
            lighting = "Normal"
            if brightness < 60: lighting = "Dim"
            elif brightness > 190: lighting = "Bright"
            
            if matched_distance > (current_tolerance - 0.05):
                session['drift_count'] = session.get('drift_count', 0) + 1
            else:
                session.pop('drift_count', None) 
                
            session['pending_user_type_id'] = matched_id
            session['challenge_step'] = 'blink'
            session['target_blinks'] = 1 
            session['blink_count'] = 0
            session['eye_state'] = 'open' 
            
            display_name = "User"
            if matched_id.startswith('u_'):
                u = User.query.get(int(matched_id.split('_')[1]))
                if u: 
                    display_name = u.username
                    if session.get('drift_count', 0) >= 3:
                        u.requires_reenrollment = True
                        db.session.commit()
                log_entry = FaceAccuracyLog(user_type='staff_admin', user_name=display_name, euclidean_distance=matched_distance, lighting_condition=lighting)
                db.session.add(log_entry)
                db.session.commit()
                
            elif matched_id.startswith('s_'):
                s = Student.query.get(int(matched_id.split('_')[1]))
                if s: 
                    display_name = s.name
                    if session.get('drift_count', 0) >= 3:
                        s.requires_reenrollment = True
                        db.session.commit()
                log_entry = FaceAccuracyLog(user_type='student', user_name=display_name, euclidean_distance=matched_distance, lighting_condition=lighting)
                db.session.add(log_entry)
                db.session.commit()
                
            elif matched_id.startswith('file:'):
                 parts = matched_id.split(':')
                 if len(parts) >= 3: display_name = parts[2]
            
            return {
                'status': 'challenge', 
                'message': f"Hi {display_name}. Blink {session.get('target_blinks', 1)} time to verify.",
                'step': 'blink'
            }
        
        unknown_start = session.get('unknown_start')
        now = time.time()
        if unknown_start is None:
            session['unknown_start'] = now
            session['last_unknown_time'] = now
            elapsed = 0
        else:
            last_time = session.get('last_unknown_time', now)
            if now - float(last_time) > 5.0:
                 session['unknown_start'] = now
                 session['alert_sent'] = False
                 unknown_start = now 
            session['last_unknown_time'] = now
            elapsed = now - float(unknown_start)
            
            if elapsed > 15:
                if not session.get('alert_sent'):
                    try:
                        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        filename = f"intruder_{int(time.time())}.jpg"
                        intruder_dir = "intruders"
                        if not os.path.exists(intruder_dir): os.makedirs(intruder_dir)
                        save_path = os.path.join(intruder_dir, filename)
                        
                        bgr_image = cv2.cvtColor(unknown_image, cv2.COLOR_RGB2BGR)
                        cv2.imwrite(save_path, bgr_image)
                        send_intruder_alert(save_path, timestamp)
                        session['alert_sent'] = True
                        log_to_db("Unknown Person", "intruder", "Unauthorized", save_path)
                    except Exception as e:
                        print(f"[ERROR] Failed to send intruder alert: {e}")

        custom_msg = "Verifying face..."
        status_code = 'verifying_face'
        if elapsed > 15:
             custom_msg = "INTRUDER DETECTED! ACCESS DENIED."
             status_code = 'unknown_face'
        
        return {
            'status': 'fail', 
            'message': custom_msg, 
            'code': status_code,
            'intruder_alert': (elapsed > 15),
            'elapsed': int(elapsed)
        }

    # Liveness Check / Challenge Step
    # Landmarks need to be based on the same image used for encodings (rgb_small_img)
    face_landmarks_list = face_recognition.face_landmarks(rgb_small_img, face_locations)
    if not face_landmarks_list:
        return {'status': 'challenge', 'message': "Keep face in frame..."}
    
    landmarks = face_landmarks_list[0]
    pose, yaw, pitch = get_head_pose(landmarks)

    msg = ""
    target_blinks = session.get('target_blinks', 1)
    
    if current_step == 'blink':
        left_eye = landmarks['left_eye']
        right_eye = landmarks['right_eye']
        ear = (calculate_ear(left_eye) + calculate_ear(right_eye)) / 2.0
        
        previous_state = session.get('eye_state', 'open')
        current_state = 'closed' if ear < 0.22 else 'open'
        current_blink_count = session.get('blink_count', 0)
        
        if previous_state == 'closed' and current_state == 'open':
            current_blink_count += 1
            session['blink_count'] = current_blink_count
        
        session['eye_state'] = current_state
        
        if current_blink_count >= target_blinks:
            matched_id = pending_user_id
            session.pop('pending_user_type_id', None)
            session.pop('challenge_step', None)
            session.pop('target_blinks', None)
            session.pop('blink_count', None)
            
            if matched_id.startswith('u_'):
                user = User.query.get(int(matched_id.split('_')[1]))
                if user:
                    loc_valid, loc_msg = validate_location(user.role, getattr(user, 'department', None))
                    if not loc_valid: return {'status': 'fail', 'message': f'Location constraint failed: {loc_msg}'}
                    
                    log_to_db(user.username, user.role, 'Authorized', entry_type=session.get('current_entry_type', 'IN'))
                    login_user(user)
                    dest = url_for('admin.dashboard') if user.role in ['Super Admin', 'IT Admin', 'Department Admin'] else url_for('staff.dashboard')
                    return {'status': 'success', 'redirect': dest}

            elif matched_id.startswith('s_'):
                student = Student.query.get(int(matched_id.split('_')[1]))
                if student:
                    allowed, msg = is_access_allowed('student')
                    if not allowed: return {'status': 'fail', 'message': msg}
                    
                    class_active, class_msg, active_class = get_active_class(student.department or "General")
                    if not class_active: return {'status': 'fail', 'message': class_msg}
                    
                    loc_valid, loc_msg = validate_location('Student', student.department)
                    if not loc_valid: return {'status': 'fail', 'message': f'Location constraint failed: {loc_msg}'}
                    
                    login_user(student)
                    entry_type = session.get('current_entry_type', 'IN')
                    rule = DepartmentRule.query.filter_by(department_name=student.department).first() or DepartmentRule.query.filter_by(department_name='General').first()
                          
                    flags = []
                    current_time_str = datetime.datetime.now().strftime("%H:%M")
                    if rule:
                         if entry_type == 'IN' and current_time_str > rule.late_time:
                              flags.append('LATE')
                         elif entry_type == 'OUT' and current_time_str < rule.early_exit_time:
                              flags.append('EARLY_EXIT')
                    
                    flag_str = ', '.join(flags)
                    sub = active_class.subject if active_class else None
                    fac = active_class.faculty if active_class else None
                    rm = active_class.room if active_class else None
                    log_to_db(student.name, 'student', 'Authorized', entry_type=entry_type, flags=flag_str, subject=sub, faculty=fac, room=rm)
                    
                    if 'LATE' in flags:
                        subj = "Attendance Alert: Late Entry"
                        body = f"Hello {student.name},\n\nYou have been marked as LATE today ({current_time_str}). Cutoff was {rule.late_time}."
                        if student.email: send_email_async(student.email, subj, body)
                        db.session.add(Notification(student_id=student.id, message=f"Late Entry marked at {current_time_str}."))
                        db.session.commit()
                    elif 'EARLY_EXIT' in flags:
                        subj = "Attendance Alert: Early Exit"
                        body = f"Hello {student.name},\n\nYou have been marked for an EARLY EXIT today ({current_time_str}). Required time was {rule.early_exit_time}."
                        if student.email: send_email_async(student.email, subj, body)
                        db.session.add(Notification(student_id=student.id, message=f"Early Exit marked at {current_time_str}."))
                        db.session.commit()

                    return {'status': 'success', 'redirect': url_for('student.dashboard')}
            
            elif matched_id.startswith('file:'):
                 parts = matched_id.split(':')
                 role, name = parts[1], parts[2]
                 if role == 'student':
                     s = Student.query.filter_by(name=name).first()
                     if s:
                        allowed, msg = is_access_allowed('student')
                        if not allowed: return {'status': 'fail', 'message': msg}
                        class_active, class_msg, active_class = get_active_class(s.department or "General")
                        if not class_active: return {'status': 'fail', 'message': class_msg}
                        login_user(s)
                        log_to_db(s.name, 'student', 'Authorized (File)', entry_type=session.get('current_entry_type', 'IN'), 
                                  subject=active_class.subject if active_class else None,
                                  faculty=active_class.faculty if active_class else None,
                                  room=active_class.room if active_class else None)
                        return {'status': 'success', 'redirect': url_for('student.dashboard')}
                 elif role in ['staff', 'admin']:
                     u = User.query.filter_by(username=name).first()
                     if u: 
                        login_user(u)
                        log_to_db(u.username, u.role, 'Authorized (File)', entry_type=session.get('current_entry_type', 'IN'))
                        dest = url_for('admin.dashboard') if u.role in ['Super Admin', 'IT Admin', 'Department Admin'] else url_for('staff.dashboard')
                        return {'status': 'success', 'redirect': dest}
            return {'status': 'fail', 'message': "Login Error"}
        else:
            msg = f"Blink {target_blinks} times ({current_blink_count}/{target_blinks})"

    # Cleanup memory
    if os.path.exists(temp_img_path):
        os.remove(temp_img_path)
    gc.collect()

    return {'status': 'challenge', 'message': msg, 'step': current_step}

@smart_login_bp.route('/api/refresh_faces', methods=['GET'])
def trigger_refresh_faces():
    global FACE_CACHE
    FACE_CACHE = {}
    refresh_face_cache()
    return {'status': 'success', 'message': 'Cache reloaded'}
