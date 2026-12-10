import smtplib
from email.message import EmailMessage
from config import SENDER_EMAIL, SENDER_PASSWORD, RECEIVER_EMAIL
import threading
import ssl

import os

def send_email(to_email, subject, body, attachment_path=None, delete_attachment=False):
    if not SENDER_EMAIL or not SENDER_PASSWORD:
        print("[WARN] Email delivery skipped: SENDER_EMAIL/SENDER_PASSWORD not configured.")
        return
    try:
        msg = EmailMessage()
        msg['Subject'] = subject
        msg['From'] = SENDER_EMAIL
        msg['To'] = to_email
        msg.set_content(body)

        if attachment_path:
            with open(attachment_path, 'rb') as f:
                file_data = f.read()
                file_name = attachment_path.split('/')[-1]
                msg.add_attachment(file_data, maintype='image', subtype='jpeg', filename=file_name)

        context = ssl.create_default_context()
        with smtplib.SMTP_SSL('smtp.gmail.com', 465, context=context) as server:
            server.login(SENDER_EMAIL, SENDER_PASSWORD)
            server.send_message(msg)
        print(f"[INFO] Email sent to {to_email}")
        
        if delete_attachment and attachment_path and os.path.exists(attachment_path):
            os.remove(attachment_path)
            print(f"[INFO] Deleted attachment: {attachment_path}")
            
    except Exception as e:
        print(f"[ERROR] Failed to send email: {e}")

def send_email_async(to, subject, body, attachment_path=None, delete_attachment=False):
    thread = threading.Thread(target=send_email, args=(to, subject, body, attachment_path, delete_attachment))
    thread.start()
    
def send_intruder_alert(image_path, timestamp):
    to_email = RECEIVER_EMAIL or SENDER_EMAIL
    if not to_email:
        return
    subject = f"Security Alert: Unknown Face Detected at {timestamp}"
    body = f"Unknown face recognized in system please check for this \nTimestamp: {timestamp}"
    
    send_email_async(to_email, subject, body, image_path, delete_attachment=True)
