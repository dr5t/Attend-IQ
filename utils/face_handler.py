import face_recognition
import os
import cv2
import pickle
import io
import time
import threading
import hashlib
import numpy as np
from PIL import Image, UnidentifiedImageError
from utils.crypto import encrypt_data, decrypt_data

AUTHORIZED_DIR = "authorized_faces"
ROLES = ["admin", "staff", "student"]
MAX_FACE_IMAGE_BYTES = 5 * 1024 * 1024

ADMIN_ROLES = ('Super Admin', 'IT Admin', 'Department Admin')
MIN_FACE_PX = 140
MAX_FACE_RATIO = 0.62
MIN_FACE_RATIO = 0.12
MIN_BRIGHTNESS = 55
MAX_BRIGHTNESS = 205
MIN_SHARPNESS = 45
CENTER_TOLERANCE = 0.22
PROCESS_WIDTH = 640
DUPLICATE_TOLERANCE = 0.5
FRAME_MAX_AGE = 20
CACHE_TTL = 300

FACE_CACHE = {}
CACHE_LOCK = threading.Lock()
CACHE_VERSION = {'value': os.getpid()}


def bump_face_cache_version():
    CACHE_VERSION['value'] = time.time_ns()


def face_cache_version():
    return CACHE_VERSION['value']


def load_active_admin(user_id):
    from models import User, db
    db.session.expire_all()
    user = db.session.get(User, user_id)
    if user is None or user.role not in ADMIN_ROLES or user.account_status not in ('active', 'approved'):
        return None
    return user


def _recover_encodings(rgb, location):
    height, width = rgb.shape[:2]
    top, right, bottom, left = location
    pad = int(max(right - left, bottom - top) * 0.2)
    y1, y2 = max(0, top - pad), min(height, bottom + pad)
    x1, x2 = max(0, left - pad), min(width, right + pad)
    crop = np.ascontiguousarray(rgb[y1:y2, x1:x2])
    if crop.shape[0] < 40 or crop.shape[1] < 40:
        return []
    boxes = face_recognition.face_locations(crop, 1, 'hog')
    found = []
    for (t, r, b, l) in boxes:
        enc = face_recognition.face_encodings(crop, [(t, r, b, l)], num_jitters=1)
        if enc:
            found.append(((t + y1, r + x1, b + y1, l + x1), enc[0]))
    if not any(abs(b[0] - top) <= 12 and abs(b[3] - left) <= 12 for b, _ in found):
        enc = face_recognition.face_encodings(rgb, [location])
        if enc:
            found.append((location, enc[0]))
    return found


def decode_fresh_frame(image_bytes, max_age=FRAME_MAX_AGE):
    if not image_bytes or len(image_bytes) > MAX_FACE_IMAGE_BYTES:
        raise ValueError('Camera frame must be no larger than 5 MB.')
    raw = np.frombuffer(image_bytes, dtype=np.uint8)
    if raw.size < 4 or raw[0] != 0xFF or raw[1] != 0xD8:
        raise ValueError('Camera frame could not be read.')
    image = cv2.imdecode(raw, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError('Camera frame could not be read.')
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


def fresh_frame(image_bytes, captured_at):
    try:
        age = time.time() - float(captured_at) / 1000
    except (TypeError, ValueError):
        raise ValueError('Camera frame is missing its capture time. Retry.')
    if not 0 <= age <= FRAME_MAX_AGE:
        raise ValueError('Camera frame expired. Retry.')
    return decode_fresh_frame(image_bytes)


def assess_frame(rgb):
    height, width = rgb.shape[:2]
    if width > PROCESS_WIDTH:
        scale = PROCESS_WIDTH / width
        rgb = cv2.resize(rgb, (PROCESS_WIDTH, int(height * scale)), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    brightness = float(gray.mean())
    if brightness < MIN_BRIGHTNESS:
        return None, 'Insufficient lighting. Move to a brighter spot.', rgb, None
    if brightness > MAX_BRIGHTNESS:
        return None, 'Lighting is too harsh. Reduce glare on your face.', rgb, None
    locations = face_recognition.face_locations(rgb, 0, 'hog')
    if not locations:
        return None, 'No face detected. Look straight at the camera.', rgb, None
    if len(locations) > 1:
        return None, 'Multiple faces detected. Only you should be in view.', rgb, locations
    top, right, bottom, left = locations[0]
    face_w, face_h = right - left, bottom - top
    if face_w < MIN_FACE_PX or face_h < MIN_FACE_PX:
        return None, 'Face too far away. Move closer to the camera.', rgb, locations
    face_h_ratio = face_h / height
    if face_h_ratio > MAX_FACE_RATIO or face_w / width > 0.8:
        return None, 'Face too close. Move back from the camera.', rgb, locations
    if face_h_ratio < MIN_FACE_RATIO:
        return None, 'Face too far away. Move closer to the camera.', rgb, locations
    face_gray = gray[top:bottom, left:right]
    if face_gray.size == 0 or cv2.Laplacian(face_gray, cv2.CV_64F).var() < MIN_SHARPNESS:
        return None, 'Blurry image. Hold still and steady the camera.', rgb, locations
    center_x, center_y = (left + right) / 2 / width, (top + bottom) / 2 / height
    if abs(center_x - 0.5) > CENTER_TOLERANCE or abs(center_y - 0.5) > CENTER_TOLERANCE:
        return None, 'Face not centered. Align your face inside the guide.', rgb, locations
    encodings = face_recognition.face_encodings(rgb, locations)
    if len(encodings) != 1:
        return None, 'Face could not be read. Adjust the lighting and retry.', rgb, locations
    return encodings[0], None, rgb, locations[0]


def face_box_ratio(location, rgb):
    height, width = rgb.shape[:2]
    top, right, bottom, left = location
    return (right - left) * (bottom - top) / float(width * height)


def find_duplicate(encoding, exclude_id=None):
    from models import User
    query = User.query.filter(User.face_embedding.isnot(None))
    if exclude_id:
        query = query.filter(User.id != exclude_id)
    matches = []
    for candidate in query.with_entities(User.id, User.face_embedding).all():
        try:
            known = decrypt_face_embedding(bytes(candidate.face_embedding))
        except Exception:
            continue
        if float(face_recognition.face_distance([known], encoding)[0]) <= DUPLICATE_TOLERANCE:
            matches.append(candidate.id)
    return matches


def face_cache():
    global FACE_CACHE
    from models import User
    with CACHE_LOCK:
        if not FACE_CACHE or time.time() - FACE_CACHE['loaded_at'] > CACHE_TTL:
            rows = User.query.filter(
                User.account_status.in_(('active', 'approved')),
                User.role.in_(ADMIN_ROLES),
                User.face_embedding.isnot(None),
            ).with_entities(User.id, User.face_embedding).all()
            entries = {}
            for row in rows:
                try:
                    entries[row.id] = decrypt_face_embedding(bytes(row.face_embedding))
                except Exception:
                    continue
            FACE_CACHE = {'loaded_at': time.time(), 'version': face_cache_version(), 'entries': entries}
        return FACE_CACHE['entries']


def invalidate_face_cache():
    global FACE_CACHE
    bump_face_cache_version()
    with CACHE_LOCK:
        FACE_CACHE = {}


def embedding_digest(encoding):
    return hashlib.sha256(np.asarray(encoding, dtype=np.float64).tobytes()).hexdigest()


def extract_face_embedding(image_bytes):
    if not image_bytes or len(image_bytes) > MAX_FACE_IMAGE_BYTES:
        raise ValueError("Image must be no larger than 5 MB.")

    try:
        with Image.open(io.BytesIO(image_bytes)) as image_file:
            if image_file.format not in ("JPEG", "PNG"):
                raise ValueError("Choose a JPG, JPEG, or PNG image.")
            width, height = image_file.size
            if width > 6000 or height > 6000 or width * height > 20_000_000:
                raise ValueError("Image dimensions exceed the allowed limit.")
            image_file.verify()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise ValueError("Please upload a valid JPG or PNG image.") from error

    image = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Please upload a valid JPG or PNG image.")

    rgb_image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    locations = face_recognition.face_locations(rgb_image, model="hog")
    if not locations:
        raise ValueError("No face detected. Move closer and light your face from the front.")
    if len(locations) > 1:
        raise ValueError("Multiple faces detected. Only one person should be in view.")

    encodings = face_recognition.face_encodings(rgb_image, locations)
    if len(encodings) != 1:
        raise ValueError("The face could not be encoded. Try a clearer, front-facing photo.")

    return np.asarray(encodings[0], dtype=np.float64), locations[0], image.shape[1], image.shape[0]

def encrypt_face_embedding(encoding):
    vector = np.asarray(encoding, dtype=np.float64)
    if vector.shape != (128,) or not np.isfinite(vector).all():
        raise ValueError("Invalid face embedding.")
    return encrypt_data(vector.tobytes())

def decrypt_face_embedding(encrypted_embedding):
    vector = np.frombuffer(decrypt_data(bytes(encrypted_embedding)), dtype=np.float64)
    if vector.shape != (128,) or not np.isfinite(vector).all():
        raise ValueError("Stored face embedding is invalid.")
    return vector

def load_user_face_embedding(user):
    if user.face_embedding:
        return decrypt_face_embedding(user.face_embedding)
    if not user.face_encoding_path or not os.path.exists(user.face_encoding_path):
        return None

    path = user.face_encoding_path
    if path.lower().endswith('.pkl'):
        with open(path, 'rb') as face_file:
            data = face_file.read()
        try:
            encoding = pickle.loads(data)
        except Exception:
            encoding = pickle.loads(decrypt_data(data))
    else:
        image = face_recognition.load_image_file(path)
        encodings = face_recognition.face_encodings(image)
        encoding = encodings[0] if encodings else None
    return np.asarray(encoding, dtype=np.float64) if encoding is not None else None

def load_directory_faces():
    
    structured_faces = {role: [] for role in ROLES}

    print("[INFO] Loading faces from directory structure...")

    if not os.path.exists(AUTHORIZED_DIR):
        os.makedirs(AUTHORIZED_DIR)
        for role in ROLES:
            os.makedirs(os.path.join(AUTHORIZED_DIR, role), exist_ok=True)
        print(f"[WARNING] Created missing '{AUTHORIZED_DIR}' and subdirectories.")
        return structured_faces

    for role in ROLES:
        role_dir = os.path.join(AUTHORIZED_DIR, role)
        if not os.path.exists(role_dir):
            os.makedirs(role_dir)
            continue

        files = os.listdir(role_dir)
        for file in files:
            path = os.path.join(role_dir, file)
            name = os.path.splitext(file)[0]
            
            if file.lower().endswith('.pkl'):
                try:
                    with open(path, 'rb') as f:
                        data = f.read()
                    try:
                        encoding = pickle.loads(data)
                    except Exception:
                        try:
                            from utils.crypto import decrypt_data
                            decrypted_data = decrypt_data(data)
                            encoding = pickle.loads(decrypted_data)
                            print(f"  - [{role.upper()}] Loaded encrypted PKL: {name}")
                        except Exception:
                            raise
                    structured_faces[role].append({
                        'name': name,
                        'encoding': encoding,
                        'path': path
                    })
                    print(f"  - [{role.upper()}] Loaded PKL: {name}")
                except Exception as e:
                    print(f"  - [ERROR] Could not load PKL {role}/{file}: {e}")
                    
            elif file.lower().endswith(('.png', '.jpg', '.jpeg')):
                try:
                    image = face_recognition.load_image_file(path)
                    encodings = face_recognition.face_encodings(image)
                    
                    if len(encodings) > 0:
                        pkl_path = os.path.join(role_dir, f"{name}.pkl")
                        with open(pkl_path, 'wb') as f:
                            pickle.dump(encodings[0], f)
                            
                        structured_faces[role].append({
                            'name': name,
                            'encoding': encodings[0],
                            'path': pkl_path
                        })
                        print(f"  - [{role.upper()}] Automated GDPR Conversion (IMG->PKL): {name}")
                        try:
                            os.remove(path)
                        except Exception as e:
                            print(f"  - [WARNING] Could not delete original image {path}: {e}")
                    else:
                        print(f"  - [SKIP] No face found in {role}/{file}. Trashing file.")
                        try: os.remove(path)
                        except: pass
                except Exception as e:
                    print(f"  - [ERROR] Could not process {role}/{file}: {e}")

    total_loaded = sum(len(v) for v in structured_faces.values())
    print(f"[INFO] Total directory faces loaded: {total_loaded}")
    return structured_faces

def load_known_faces():
    
    structured = load_directory_faces()
    encodings = []
    names = []
    
    for role, faces in structured.items():
        for face in faces:
            encodings.append(face['encoding'])
            
            names.append(f"{face['name']} ({role})")
            
    return encodings, names

def save_face_encoding(temp_image_path, role, identifier):
    try:
        image = face_recognition.load_image_file(temp_image_path)
        encodings = face_recognition.face_encodings(image)
        try:
            os.remove(temp_image_path)
        except Exception as e:
            print(f"[WARNING] Could not securely destroy {temp_image_path}: {e}")
            
        if len(encodings) > 0:
            role_dir = os.path.join(AUTHORIZED_DIR, role if role in ROLES else 'student')
            if not os.path.exists(role_dir):
                os.makedirs(role_dir)
                
            pkl_path = os.path.join(role_dir, f"{identifier}.pkl")
            with open(pkl_path, 'wb') as f:
                f.write(encrypt_data(pickle.dumps(encodings[0])))
            return pkl_path
            
        return None
        
    except Exception as e:
        print(f"[ERROR] processing face encoding for {identifier}: {e}")
        try: os.remove(temp_image_path)
        except: pass
        return None
