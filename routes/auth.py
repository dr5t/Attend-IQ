from flask import Blueprint, render_template, redirect, url_for, request, flash, jsonify
auth_bp = Blueprint('auth', __name__)

from flask_login import login_user, logout_user, login_required, current_user
from models import User, db
from werkzeug.security import check_password_hash, generate_password_hash
import os
import face_recognition
import time
import cv2
import numpy as np
import gc
from config import TOLERANCE, FRAME_RESIZE
from routes.smart_login import FACE_CACHE, refresh_face_cache, CACHE_LOCK

@auth_bp.route('/login', methods=['GET', 'POST'])
def login():

    if current_user.is_authenticated:
        logout_user()
        
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()

        user = User.query.filter_by(username=username).first()
        if not user:
            found_role = None
            found_path = None
            
            for ext in ['.jpg', '.jpeg', '.png']:
                path = os.path.join("authorized_faces", "admin", f"{username}{ext}")
                if os.path.exists(path):
                    found_role = 'Super Admin'
                    found_path = path
                    break
            if not found_role:
                for ext in ['.jpg', '.jpeg', '.png']:
                    path = os.path.join("authorized_faces", "staff", f"{username}{ext}")
                    if os.path.exists(path):
                        found_role = 'Faculty'
                        found_path = path
                        break
            
            if found_role and found_path:
                try:
                    hashed_pw = generate_password_hash("1234")
                    user = User(username=username, role=found_role, password_hash=hashed_pw, face_encoding_path=found_path)
                    db.session.add(user)
                    db.session.commit()
                    
                    # Log credentials to file (default password is "1234")
                    from utils.credentials_logger import log_new_credentials
                    log_new_credentials(username, username, "1234", found_role)
                    
                    print(f"[INFO] Auto-created DB user for manual login: {username} ({found_role})")
                except Exception as e:
                    print(f"[ERROR] Failed to create user during manual login: {e}")

        if user and check_password_hash(user.password_hash, password):
            if 'face_image' in request.files and request.files['face_image'].filename != '':
                face_file = request.files['face_image']
                try:
                    # Optimize: Resize image to reduce memory usage
                    img = cv2.imdecode(np.frombuffer(face_file.read(), np.uint8), cv2.IMREAD_COLOR)
                    if img is not None:
                        small_img = cv2.resize(img, (0, 0), fx=FRAME_RESIZE, fy=FRAME_RESIZE)
                        rgb_small_img = cv2.cvtColor(small_img, cv2.COLOR_BGR2RGB)
                        unknown_encodings = face_recognition.face_encodings(rgb_small_img)
                        
                        if unknown_encodings:
                            unknown_encoding = unknown_encodings[0]
                            
                            # Use cache instead of loading from disk
                            cache_key = f"u_{user.id}"
                            with CACHE_LOCK:
                                known_encoding = FACE_CACHE.get(cache_key)
                                
                                if known_encoding is None:
                                    # Try file-based cache key if standard ID key fails
                                    for k in FACE_CACHE:
                                        if k.startswith('file:') and user.username in k:
                                            known_encoding = FACE_CACHE[k]
                                            break
                            
                            if known_encoding is not None:
                                results = face_recognition.compare_faces([known_encoding], unknown_encoding, tolerance=TOLERANCE)
                                if not results[0]:
                                    print(f"[WARNING] Face mismatch for {user.username}. capturing intruder...")
                                    try:
                                        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                                        filename = f"intruder_login_{int(time.time())}.jpg"
                                        intruder_dir = "intruders"
                                        if not os.path.exists(intruder_dir):
                                            os.makedirs(intruder_dir)
                                        
                                        save_path = os.path.join(intruder_dir, filename)
                                        bgr_image = cv2.cvtColor(unknown_image, cv2.COLOR_RGB2BGR)
                                        cv2.imwrite(save_path, bgr_image)
                                        
                                        from utils.email_sender import send_intruder_alert
                                        send_intruder_alert(save_path, timestamp)
                                    except Exception as ex:
                                        print(f"Intruder capture error: {ex}")
                            else:
                                print(f"[WARNING] No face encoding found for user {user.username}")
                        else:
                            print(f"[WARNING] No face path for user {user.username}")
                    else:
                        print("[WARNING] No face detected in uploaded image.")
                except Exception as e:
                    print(f"Face verification error: {e}")
            else:
                    print("[INFO] Login proceeded without face verification (Camera unavailable/skipped).")
            
            # Memory cleanup
            gc.collect()
            

            login_user(user)
            try:
                from utils.logger import log_to_db
                log_to_db(user.username, user.role, 'Authorized')
            except Exception as e:
                print(f"Logging failed: {e}")
                
            if getattr(user, 'requires_reenrollment', False):
                dest = url_for('auth.re_enroll')
                return render_template('success_redirect.html', redirect_url=dest)
                
            if user.role.lower() in ['super admin', 'it admin', 'department admin', 'admin']:
                dest = url_for('admin.dashboard')
            else:
                dest = url_for('staff.dashboard')
            return render_template('success_redirect.html', redirect_url=dest)
        else:
            flash('Invalid username or password. Note: Students should use "Student Portal".')

    role_type = request.args.get('role', 'Staff').capitalize()
    return render_template('login.html', role_type=role_type)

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
        if 'photo' not in request.files:
            return jsonify({'status': 'fail', 'message': 'No photo provided.'}), 400
            
        file = request.files['photo']
        if file.filename == '':
            return jsonify({'status': 'fail', 'message': 'No photo selected'}), 400
             
        import tempfile
        from werkzeug.utils import secure_filename
        from utils.face_handler import save_face_encoding
        
        us_type = 'student' if hasattr(current_user, 'erp_id') else 'staff'
        us_id = current_user.erp_id if hasattr(current_user, 'erp_id') else current_user.username
        
        filename = secure_filename(f"{getattr(current_user, 'name', current_user.username)}_{us_id}_reenroll.jpg")
        temp_path = os.path.join(tempfile.gettempdir(), filename)
        file.save(temp_path)
        
        pkl_path = save_face_encoding(temp_path, us_type, f"reenroll_{us_id}")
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
    if 'face_image' not in request.files:
        return jsonify({'status': 'fail', 'message': 'No image received'})
    
    file = request.files['face_image']
    username_hint = request.form.get('username')
    role = request.form.get('role', 'staff')
    
    try:
        # Optimize: Resize image to reduce memory usage
        img = cv2.imdecode(np.frombuffer(file.read(), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return jsonify({'status': 'fail', 'message': 'Invalid image'})
            
        small_img = cv2.resize(img, (0, 0), fx=FRAME_RESIZE, fy=FRAME_RESIZE)
        rgb_small_img = cv2.cvtColor(small_img, cv2.COLOR_BGR2RGB)
        
        unknown_encodings = face_recognition.face_encodings(rgb_small_img)
        
        if not unknown_encodings:
            return jsonify({'status': 'fail', 'message': 'No face detected'})
        
        unknown_encoding = unknown_encodings[0]
        
        candidates = []
        if username_hint:
            u = User.query.filter_by(username=username_hint).first()
            if u:
                candidates.append(u)
        else:
            if role == 'management':
                candidates = User.query.all()
            else:
                candidates = User.query.filter(User.role == role).all()
             
        from routes.smart_login import FACE_CACHE, refresh_face_cache, CACHE_LOCK
        if not FACE_CACHE:
            refresh_face_cache()
            
        with CACHE_LOCK:
            known_ids = list(FACE_CACHE.keys())
            known_encodings = list(FACE_CACHE.values())
        
        if not known_encodings:
             return jsonify({'status': 'fail', 'message': 'No registered faces found in cache.'})

        best_match_user = None
        best_distance = 1.0
        second_best_distance = 1.0
        from config import TOLERANCE
        
        distances = face_recognition.face_distance(known_encodings, unknown_encoding)
        if len(distances) > 0:
            best_match_idx = np.argmin(distances)
            best_distance = distances[best_match_idx]
            
            if best_distance <= TOLERANCE:
                matched_id = known_ids[best_match_idx]
                
                # Accuracy Improvement: Check for ambiguity
                if len(distances) > 1:
                    sorted_dists = np.sort(distances)
                    second_best_distance = sorted_dists[1]
                    if (second_best_distance - best_distance) < 0.05:
                         return jsonify({'status': 'fail', 'message': 'Ambiguous match. Please stand alone or align better.'})

                if matched_id.startswith('u_'):
                    user_id = int(matched_id.split('_')[1])
                    best_match_user = User.query.get(user_id)
                elif matched_id.startswith('file:admin:') or matched_id.startswith('file:staff:'):
                    username = matched_id.split(':')[-1]
                    best_match_user = User.query.filter_by(username=username).first()
                              
        if best_match_user:
            # Accuracy Improvement: Check for ambiguity
            if (second_best_distance - best_distance) < 0.05:
                return jsonify({'status': 'fail', 'message': 'Ambiguous match. Please align better or try manual login.'})
                  
            login_user(best_match_user)
            gc.collect()
            try:
                from utils.logger import log_to_db
                log_to_db(best_match_user.username, best_match_user.role, 'Authorized (Face Login)')
            except:
                pass
            
            if best_match_user.role.lower() in ['super admin', 'it admin', 'department admin', 'admin']:
                dest = url_for('admin.dashboard')
            else:
                dest = url_for('staff.dashboard')
            return jsonify({'status': 'success', 'redirect': dest})

        # Intruder alert logic if no match
        try:
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            filename = f"intruder_facelogin_{int(time.time())}.jpg"
            intruder_dir = "intruders"
            if not os.path.exists(intruder_dir):
                os.makedirs(intruder_dir)
            
            save_path = os.path.join(intruder_dir, filename)
            bgr_image = cv2.cvtColor(unknown_image, cv2.COLOR_RGB2BGR)
            cv2.imwrite(save_path, bgr_image)
            
            from utils.email_sender import send_intruder_alert
            send_intruder_alert(save_path, timestamp)
        except Exception as e:
            print(f"Intruder alert error: {e}")

        return jsonify({'status': 'fail', 'message': 'Face authentication failed.'})
        
    except Exception as e:
        print(f"Face Login Error: {e}")
        return jsonify({'status': 'error', 'message': 'Server error processing face'})

@auth_bp.route('/photo/<user_type>/<int:user_id>')
@login_required
def get_profile_photo(user_type, user_id):
    path = None
    if user_type == 'student':
        from models import Student
        user = Student.query.get(user_id)
        if user and user.face_encoding_path:
            path = user.face_encoding_path
    elif user_type == 'user':
        from models import User
        user = User.query.get(user_id)
        if user and user.face_encoding_path:
            path = user.face_encoding_path
            
    if path and os.path.exists(path):
        from flask import send_file
        return send_file(os.path.abspath(path))
    
    return redirect(url_for('static', filename='images/default_avatar.png'))
