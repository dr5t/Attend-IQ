import face_recognition
import os
import cv2
import pickle

AUTHORIZED_DIR = "authorized_faces"
ROLES = ["admin", "staff", "student"]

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
                        # Fallback: file might be AES-encrypted from before
                        try:
                            from utils.crypto import decrypt_data
                            decrypted_data = decrypt_data(data)
                            encoding = pickle.loads(decrypted_data)
                            # Re-save as plain pickle so it works next time
                            with open(path, 'wb') as fw:
                                pickle.dump(encoding, fw)
                            print(f"  - [{role.upper()}] Migrated encrypted PKL to plain: {name}")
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
                pickle.dump(encodings[0], f)
            return pkl_path
            
        return None
        
    except Exception as e:
        print(f"[ERROR] processing face encoding for {identifier}: {e}")
        try: os.remove(temp_image_path)
        except: pass
        return None
