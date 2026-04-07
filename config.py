import os
from dotenv import load_dotenv

load_dotenv()

ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY")
SENDER_EMAIL = os.getenv("SENDER_EMAIL", "tiwarishaurya395@gmail.com")
SENDER_PASSWORD = os.getenv("SENDER_PASSWORD", "hueo kdky oomy nehj")
RECEIVER_EMAIL = os.getenv("RECEIVER_EMAIL", "shauryatiwari347@gmail.com")
TOLERANCE = float(os.getenv("FACE_TOLERANCE", "0.40"))
HIGH_CONFIDENCE_THRESHOLD = 0.35
FRAME_RESIZE = 0.25 
UNKNOWN_THRESHOLD = 10 
