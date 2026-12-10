from flask import Blueprint, Response, render_template
from flask_login import login_required, current_user
import cv2

video_bp = Blueprint('video_feed', __name__)

camera = cv2.VideoCapture(0)

def generate_frames():
    while True:
        success, frame = camera.read()
        if not success:
            break
        else:
            ret, buffer = cv2.imencode('.jpg', frame)
            frame = buffer.tobytes()
            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + frame + b'\r\n')

@video_bp.route('/video_feed')
@login_required
def video_feed():
    if not hasattr(current_user, 'role') or not (
        current_user.has_permission('view_students') or current_user.has_permission('system_config')
    ):
        return "Access Denied", 403
    return Response(generate_frames(), mimetype='multipart/x-mixed-replace; boundary=frame')
