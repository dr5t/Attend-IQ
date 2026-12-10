from flask import Blueprint, Response, render_template
from flask_login import login_required, current_user
import cv2

video_bp = Blueprint('video_feed', __name__)

def generate_frames():
    camera = cv2.VideoCapture(0)
    if not camera.isOpened():
        camera.release()
        return
    try:
        while True:
            success, frame = camera.read()
            if not success:
                break
            _, buffer = cv2.imencode('.jpg', frame)
            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + buffer.tobytes() + b'\r\n')
    finally:
        camera.release()

@video_bp.route('/video_feed')
@login_required
def video_feed():
    if not hasattr(current_user, 'role') or not (
        current_user.has_permission('view_students') or current_user.has_permission('system_config')
    ):
        return "Access Denied", 403
    return Response(generate_frames(), mimetype='multipart/x-mixed-replace; boundary=frame')
