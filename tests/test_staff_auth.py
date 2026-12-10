import io
import unittest
from unittest.mock import patch

import numpy as np
import cv2
from werkzeug.security import generate_password_hash

from app import create_app
from models import db, Permission, Role, Student, User
from utils.face_handler import decrypt_face_embedding


class StaffAuthenticationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI='sqlite://')

    def setUp(self):
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.drop_all()
        db.create_all()
        permission = Permission(name='view_students')
        faculty_role = Role(name='Faculty', permissions=[permission])
        staff_role = Role(name='Department Staff', permissions=[permission])
        db.session.add_all([faculty_role, staff_role])
        db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        self.app_context.pop()

    def _csrf(self, route):
        self.client.get(route)
        with self.client.session_transaction() as browser_session:
            return browser_session['_csrf_token']

    def _register_payload(self, username, method, csrf_token):
        return {
            'csrf_token': csrf_token,
            'full_name': 'Test Faculty',
            'email': f'{username}@college.example',
            'employee_id': f'EMP-{username}',
            'department': 'Engineering',
            'designation': 'Faculty',
            'username': username,
            'password': 'Long-test-password-2026',
            'confirm_password': 'Long-test-password-2026',
            'registration_method': method,
            'biometric_consent': 'on',
            'photo': (io.BytesIO(b'image-bytes'), 'face.jpg'),
        }

    def test_photo_and_camera_registration_store_encrypted_pending_faces(self):
        csrf_token = self._csrf('/register')
        with patch('routes.auth.extract_face_embedding', return_value=(np.zeros(128), (1, 9, 9, 1), 10, 10)):
            for username, method in (('photo_user', 'photo_upload'), ('camera_user', 'live_camera')):
                response = self.client.post(
                    '/register', data=self._register_payload(username, method, csrf_token),
                    content_type='multipart/form-data'
                )
                self.assertEqual(response.status_code, 302)
                user = User.query.filter_by(username=username).one()
                self.assertEqual(user.account_status, 'pending')
                self.assertEqual(user.registration_method, method)
                self.assertTrue(user.biometric_consent)
                self.assertIsNone(user.face_encoding_path)
                self.assertTrue(np.array_equal(decrypt_face_embedding(user.face_embedding), np.zeros(128)))

    def test_password_alone_does_not_create_authenticated_session(self):
        user = User(
            username='faculty', password_hash=generate_password_hash('Long-test-password-2026'),
            role='Faculty', department='Engineering', face_embedding=b'encrypted-reference',
            account_status='active'
        )
        db.session.add(user)
        db.session.commit()
        csrf_token = self._csrf('/login')

        with patch('routes.auth.load_user_face_embedding', return_value=np.zeros(128)):
            response = self.client.post('/login', data={
                'csrf_token': csrf_token,
                'username': 'faculty',
                'password': 'Long-test-password-2026',
            })

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Face Verification', response.data)
        with self.client.session_transaction() as browser_session:
            self.assertEqual(browser_session.get('pending_staff_user_id'), user.id)
            self.assertNotIn('_user_id', browser_session)
        self.assertIn(self.client.get('/staff/dashboard').status_code, (302, 401))

    def test_face_only_login_is_rejected(self):
        response = self.client.post('/face_login', data={'face_image': (io.BytesIO(b'image'), 'face.jpg')})
        self.assertEqual(response.status_code, 403)
        with self.client.session_transaction() as browser_session:
            self.assertNotIn('_user_id', browser_session)

    def test_face_verification_requires_a_blink_after_password(self):
        user = User(
            username='faculty', password_hash=generate_password_hash('Long-test-password-2026'),
            role='Faculty', department='Engineering', face_embedding=b'encrypted-reference',
            account_status='active'
        )
        db.session.add(user)
        db.session.commit()
        csrf_token = self._csrf('/login')
        with patch('routes.auth.load_user_face_embedding', return_value=np.zeros(128)):
            self.client.post('/login', data={
                'csrf_token': csrf_token,
                'username': 'faculty',
                'password': 'Long-test-password-2026',
            })

        _, encoded_image = cv2.imencode('.jpg', np.zeros((16, 16, 3), dtype=np.uint8))
        image_bytes = encoded_image.tobytes()
        closed_eye = [(0, 0), (1, 0), (2, 0), (4, 0), (3, 0), (1, 0)]
        open_eye = [(0, 0), (1, -1), (2, -1), (4, 0), (3, 1), (1, 1)]
        closed_landmarks = {'left_eye': closed_eye, 'right_eye': closed_eye}
        open_landmarks = {'left_eye': open_eye, 'right_eye': open_eye}
        with patch('routes.auth.extract_face_embedding', return_value=(np.zeros(128), (1, 9, 9, 1), 16, 16)), \
             patch('routes.auth.load_user_face_embedding', return_value=np.zeros(128)), \
             patch('routes.auth.face_recognition.face_landmarks', side_effect=[[closed_landmarks], [open_landmarks]]):
            closed_response = self.client.post(
                '/api/staff-face-verify',
                data={'photo': (io.BytesIO(image_bytes), 'frame.jpg')},
                headers={'X-CSRF-Token': csrf_token},
                content_type='multipart/form-data'
            )
            self.assertEqual(closed_response.get_json()['status'], 'challenge')
            with self.client.session_transaction() as browser_session:
                self.assertNotIn('_user_id', browser_session)

            open_response = self.client.post(
                '/api/staff-face-verify',
                data={'photo': (io.BytesIO(image_bytes), 'frame.jpg')},
                headers={'X-CSRF-Token': csrf_token},
                content_type='multipart/form-data'
            )

        self.assertEqual(open_response.get_json()['status'], 'success')
        with self.client.session_transaction() as browser_session:
            self.assertEqual(browser_session.get('_user_id'), f'u_{user.id}')

    def test_pending_staff_cannot_sign_in_until_approved(self):
        user = User(
            username='waiting', password_hash=generate_password_hash('Long-test-password-2026'),
            role='Faculty', account_status='pending'
        )
        db.session.add(user)
        db.session.commit()
        csrf_token = self._csrf('/login')
        response = self.client.post('/login', data={
            'csrf_token': csrf_token,
            'username': 'waiting',
            'password': 'Long-test-password-2026',
        })
        self.assertEqual(response.status_code, 200)
        with self.client.session_transaction() as browser_session:
            self.assertNotIn('pending_staff_user_id', browser_session)
            self.assertNotIn('_user_id', browser_session)

    def test_faculty_cannot_access_another_department_student(self):
        faculty = User(
            username='faculty', password_hash=generate_password_hash('unused'), role='Faculty',
            department='Engineering', account_status='active'
        )
        engineering_student = Student(erp_id='E-1', password_hash='hash', name='Eng Student', department='Engineering')
        science_student = Student(erp_id='S-1', password_hash='hash', name='Science Student', department='Science')
        db.session.add_all([faculty, engineering_student, science_student])
        db.session.commit()
        with self.client.session_transaction() as browser_session:
            browser_session['_user_id'] = f'u_{faculty.id}'
            browser_session['_fresh'] = True
            browser_session['_csrf_token'] = 'test-token'

        listing = self.client.get('/staff/students')
        self.assertEqual(listing.status_code, 200)
        self.assertIn(b'Eng Student', listing.data)
        self.assertNotIn(b'Science Student', listing.data)
        denied = self.client.get(f'/staff/students/edit/{science_student.id}')
        self.assertEqual(denied.status_code, 403)
        deleted = self.client.post(
            f'/staff/students/delete/{science_student.id}', data={'csrf_token': 'test-token'}
        )
        self.assertEqual(deleted.status_code, 403)
        self.assertIsNotNone(db.session.get(Student, science_student.id))


if __name__ == '__main__':
    unittest.main()