import jwt
from functools import wraps
from flask import request, jsonify
import datetime
import os
from config import JWT_SECRET_KEY

def generate_token(user_id, role):
    if not JWT_SECRET_KEY:
        raise ValueError("JWT_SECRET_KEY is missing from environment.")
        
    payload = {
        'exp': datetime.datetime.utcnow() + datetime.timedelta(hours=24),
        'iat': datetime.datetime.utcnow(),
        'sub': str(user_id),
        'role': role
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm='HS256')

def token_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        token = None
        if 'Authorization' in request.headers:
            auth_header = request.headers['Authorization']
            if auth_header.startswith('Bearer '):
                token = auth_header.split(" ")[1]
                
        if not token:
            return jsonify({'status': 'error', 'message': 'Token is missing!'}), 401
            
        try:
            if not JWT_SECRET_KEY:
                return jsonify({'status': 'error', 'message': 'JWT Secret misconfigured.'}), 500
            data = jwt.decode(token, JWT_SECRET_KEY, algorithms=['HS256'])
            current_user = data['sub']
        except jwt.ExpiredSignatureError:
            return jsonify({'status': 'error', 'message': 'Token has expired!'}), 401
        except jwt.InvalidTokenError:
            return jsonify({'status': 'error', 'message': 'Invalid token!'}), 401
            
        return f(current_user, *args, **kwargs)
    return decorated
