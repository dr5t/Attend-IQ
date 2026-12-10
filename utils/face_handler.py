import face_recognition
import os
import cv2
import pickle
import io
import numpy as np
from PIL import Image, UnidentifiedImageError
from utils.crypto import encrypt_data, decrypt_data

AUTHORIZED_DIR = "authorized_faces"
ROLES = ["admin", "staff", "student"]
MAX_FACE_IMAGE_BYTES = 5 * 1024 * 1024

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
