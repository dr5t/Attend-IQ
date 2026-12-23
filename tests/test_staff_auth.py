import io
import os
import stat

os.environ.setdefault('ENCRYPTION_KEY', 'MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=')
os.environ.setdefault('SECRET_KEY', 'unit-test-only-secret-key')
import unittest
import uuid
from unittest.mock import patch

import numpy as np
import cv2
from flask import g
from werkzeug.security import generate_password_hash

from app import create_app
from models import db, AuditLog, Permission, Role, StaffRegistrationRequest, Student, User
from routes.video_feed import generate_frames
from utils.face_handler import decrypt_face_embedding


class StaffAuthenticationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {'DATABASE_URL': 'sqlite://'}):
            cls.app = create_app()
        cls.app.config.update(TESTING=True)

    def setUp(self):
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.drop_all()
        db.create_all()
        student_permission = Permission(name='view_students')
        review_permission = Permission(name='manage_staff_requests')
        faculty_role = Role(name='Faculty', permissions=[student_permission])
        staff_role = Role(name='Department Staff', permissions=[student_permission])
        dept_admin_role = Role(name='Department Admin', permissions=[student_permission, review_permission])
        it_admin_role = Role(name='IT Admin', permissions=[review_permission])
        db.session.add_all([faculty_role, staff_role, dept_admin_role, it_admin_role])
        db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        self.app_context.pop()

    def _csrf(self, route):
        self.client.get(route)
        with self.client.session_transaction() as browser_session:
            return browser_session['_csrf_token']

    def test_test_app_uses_in_memory_database(self):
        self.assertEqual(str(db.engine.url), 'sqlite://')

    def _create_request(self, username='waiting', role='Faculty', department='Engineering', status='pending', account_status=None, face_embedding=b'encrypted-reference'):
        user = User(
            username=username,
            password_hash=generate_password_hash('Long-test-password-2026'),
            role=role,
            designation=role,
            full_name='Test Staff',
            email=f'{username}@college.example',
            employee_id=f'EMP-{username}',
            department=department,
            face_embedding=face_embedding,
            account_status=account_status or status,
            biometric_consent=True,
            registration_method='photo_upload',
            registered_at=__import__('datetime').datetime.utcnow(),
        )
        db.session.add(user)
        db.session.flush()
        registration_request = StaffRegistrationRequest(
            request_code=str(uuid.uuid4()), user_id=user.id, status=status
        )
        db.session.add(registration_request)
        db.session.commit()
        return user, registration_request

    def test_changed_templates_compile(self):
        templates = (
            'login.html', 'registration.html', 'base.html', 'admin/users.html',
            'admin/edit_user.html', 'admin/students.html', 'admin/leaves.html',
            'admin/timetable.html', 'admin/rules.html', 'admin/dashboard.html',
            'admin/staff_requests.html', 'admin/staff_request_detail.html', 'registration_correction.html',
            'staff/students.html', 'staff/edit_student.html', 'staff/leaves.html',
            're_enroll.html',
        )
        for template in templates:
            with self.subTest(template=template):
                self.app.jinja_env.get_template(template)

    def test_video_feed_releases_camera_after_stream_and_open_failure(self):
        class FakeCamera:
            def __init__(self, opened):
                self.opened = opened
                self.read_count = 0
                self.released = False

            def isOpened(self):
                return self.opened

            def read(self):
                self.read_count += 1
                if self.read_count == 1:
                    return True, np.zeros((8, 8, 3), dtype=np.uint8)
                return False, None

            def release(self):
                self.released = True

        camera = FakeCamera(opened=True)
        with patch('routes.video_feed.cv2.VideoCapture', return_value=camera):
            self.assertEqual(len(list(generate_frames())), 1)
        self.assertTrue(camera.released)

        unavailable_camera = FakeCamera(opened=False)
        with patch('routes.video_feed.cv2.VideoCapture', return_value=unavailable_camera):
            self.assertEqual(list(generate_frames()), [])
        self.assertTrue(unavailable_camera.released)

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
                registration_request = StaffRegistrationRequest.query.filter_by(user_id=user.id).one()
                self.assertEqual(user.account_status, 'pending')
                self.assertEqual(registration_request.status, 'pending')
                self.assertTrue(registration_request.request_code)
                self.assertEqual(user.registration_method, method)
                self.assertTrue(user.biometric_consent)
                self.assertIsNone(user.face_encoding_path)
                self.assertTrue(np.array_equal(decrypt_face_embedding(user.face_embedding), np.zeros(128)))

    def test_face_detection_api_requires_explicit_consent(self):
        csrf_token = self._csrf('/register')
        response = self.client.post(
            '/api/registration/face-check',
            data={'photo': (io.BytesIO(b'image'), 'face.jpg')},
            headers={'X-CSRF-Token': csrf_token},
            content_type='multipart/form-data'
        )
        self.assertEqual(response.status_code, 403)

        with patch('routes.auth.extract_face_embedding', return_value=(np.zeros(128), (1, 9, 9, 1), 10, 10)):
            consented_response = self.client.post(
                '/api/registration/face-check',
                data={'biometric_consent': 'on', 'photo': (io.BytesIO(b'image'), 'face.jpg')},
                headers={'X-CSRF-Token': csrf_token},
                content_type='multipart/form-data'
            )
        self.assertEqual(consented_response.status_code, 200)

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

    def test_approved_staff_still_requires_face_verification(self):
        user = User(
            username='approved-faculty',
            password_hash=generate_password_hash('Long-test-password-2026'),
            role='Faculty', department='Engineering', face_embedding=b'encrypted-reference',
            account_status='approved'
        )
        db.session.add(user)
        db.session.commit()
        csrf_token = self._csrf('/login')
        with patch('routes.auth.load_user_face_embedding', return_value=np.zeros(128)):
            response = self.client.post('/login', data={
                'csrf_token': csrf_token,
                'username': 'approved-faculty',
                'password': 'Long-test-password-2026',
            })
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Face Verification', response.data)
        with self.client.session_transaction() as browser_session:
            self.assertEqual(browser_session.get('pending_staff_user_id'), user.id)
            self.assertNotIn('_user_id', browser_session)

    def test_face_only_login_is_rejected(self):
        response = self.client.post('/face_login', data={'face_image': (io.BytesIO(b'image'), 'face.jpg')})
        self.assertEqual(response.status_code, 403)
        with self.client.session_transaction() as browser_session:
            self.assertNotIn('_user_id', browser_session)

    def test_incorrect_password_does_not_start_face_verification(self):
        db.session.add(User(
            username='faculty', password_hash=generate_password_hash('Long-test-password-2026'),
            role='Faculty', face_embedding=b'encrypted-reference', account_status='active'
        ))
        db.session.commit()
        csrf_token = self._csrf('/login')
        response = self.client.post('/login', data={
            'csrf_token': csrf_token, 'username': 'faculty', 'password': 'wrong-password'
        })
        self.assertEqual(response.status_code, 200)
        with self.client.session_transaction() as browser_session:
            self.assertNotIn('pending_staff_user_id', browser_session)
            self.assertNotIn('_user_id', browser_session)

    def test_disabled_account_cannot_start_face_verification(self):
        db.session.add(User(
            username='disabled', password_hash=generate_password_hash('Long-test-password-2026'),
            role='Faculty', face_embedding=b'encrypted-reference', account_status='disabled'
        ))
        db.session.commit()
        csrf_token = self._csrf('/login')
        response = self.client.post('/login', data={
            'csrf_token': csrf_token, 'username': 'disabled', 'password': 'Long-test-password-2026'
        })
        self.assertEqual(response.status_code, 200)
        with self.client.session_transaction() as browser_session:
            self.assertNotIn('pending_staff_user_id', browser_session)
            self.assertNotIn('_user_id', browser_session)

    def test_face_verification_requires_liveness_challenge_after_password(self):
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
        with self.client.session_transaction() as browser_session:
            self.assertNotIn('_user_id', browser_session)

        location = (0, 10, 10, 0)
        with patch('routes.auth.fresh_frame', return_value=np.zeros((16, 16, 3), dtype=np.uint8)), \
             patch('routes.auth.assess_frame', return_value=(np.zeros(128), None, None, location)), \
             patch('routes.auth.load_user_face_embedding', return_value=np.zeros(128)), \
             patch('routes.auth._live_challenge', side_effect=[('challenge', 'Turn your head left.'), ('verified', '')]):
            closed_response = self.client.post(
                '/api/staff-face-verify',
                data={'photo': (io.BytesIO(b'frame'), 'frame.jpg')},
                headers={'X-CSRF-Token': csrf_token},
                content_type='multipart/form-data'
            )
            self.assertEqual(closed_response.get_json()['status'], 'challenge')
            with self.client.session_transaction() as browser_session:
                self.assertNotIn('_user_id', browser_session)

            open_response = self.client.post(
                '/api/staff-face-verify',
                data={'photo': (io.BytesIO(b'frame'), 'frame.jpg')},
                headers={'X-CSRF-Token': csrf_token},
                content_type='multipart/form-data'
            )

        self.assertEqual(open_response.get_json()['status'], 'success')
        with self.client.session_transaction() as browser_session:
            self.assertEqual(browser_session.get('_user_id'), f'u_{user.id}')

    def test_frame_quality_gate_rejects_dark_frames(self):
        from utils.face_handler import assess_frame

        encoding, issue, _, _ = assess_frame(np.zeros((120, 120, 3), dtype=np.uint8))
        self.assertIsNone(encoding)
        self.assertIn('lighting', issue.lower())

    def test_provisioning_log_never_records_a_password(self):
        import inspect
        import tempfile
        from utils import credentials_logger

        self.assertEqual(
            list(inspect.signature(credentials_logger.log_new_credentials).parameters),
            ['name', 'uid', 'role']
        )
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, 'provisioning.log')
            with patch.object(credentials_logger, '_path', return_value=target):
                credentials_logger.log_new_credentials('Faculty One', 'EMP-1', 'Faculty')
            with open(target) as handle:
                content = handle.read()
            self.assertIn('EMP-1', content)
            self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o600)

    def test_incorrect_face_does_not_authenticate(self):
        user = User(
            username='faculty', password_hash=generate_password_hash('Long-test-password-2026'),
            role='Faculty', face_embedding=b'encrypted-reference', account_status='active'
        )
        db.session.add(user)
        db.session.commit()
        csrf_token = self._csrf('/login')
        with patch('routes.auth.load_user_face_embedding', return_value=np.zeros(128)):
            self.client.post('/login', data={
                'csrf_token': csrf_token, 'username': 'faculty', 'password': 'Long-test-password-2026'
            })

        _, encoded_image = cv2.imencode('.jpg', np.zeros((16, 16, 3), dtype=np.uint8))
        with patch('routes.auth.extract_face_embedding', return_value=(np.ones(128), (1, 9, 9, 1), 16, 16)), \
             patch('routes.auth.load_user_face_embedding', return_value=np.zeros(128)), \
             patch('routes.auth.face_recognition.face_distance', return_value=np.array([0.75])):
            response = self.client.post(
                '/api/staff-face-verify',
                data={'photo': (io.BytesIO(encoded_image.tobytes()), 'wrong-face.jpg')},
                headers={'X-CSRF-Token': csrf_token},
                content_type='multipart/form-data'
            )

        self.assertEqual(response.get_json()['status'], 'fail')
        with self.client.session_transaction() as browser_session:
            self.assertNotIn('_user_id', browser_session)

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

    def test_pending_rejected_and_disabled_sessions_cannot_access_protected_urls(self):
        for status in ('pending', 'rejected', 'disabled'):
            with self.subTest(status=status):
                user = User(
                    username=f'blocked-{status}',
                    password_hash=generate_password_hash('Long-test-password-2026'),
                    role='Faculty', account_status=status,
                )
                db.session.add(user)
                db.session.commit()
                with self.client.session_transaction() as browser_session:
                    browser_session['_user_id'] = f'u_{user.id}'
                    browser_session['_fresh'] = True

                g.pop('_login_user', None)
                dashboard = self.client.get('/staff/dashboard')
                self.assertEqual(dashboard.status_code, 302)
                g.pop('_login_user', None)
                self.assertEqual(self.client.get('/admin/students').status_code, 302)
                g.pop('_login_user', None)
                self.assertEqual(self.client.get('/analytics/dashboard').status_code, 302)
                with self.client.session_transaction() as browser_session:
                    self.assertNotIn('_user_id', browser_session)

    def test_pending_request_is_visible_and_counted_on_admin_dashboard(self):
        admin = User(
            username='root', password_hash=generate_password_hash('Long-test-password-2026'),
            role='Super Admin', account_status='active'
        )
        pending, _ = self._create_request()
        db.session.add(admin)
        db.session.commit()
        with self.client.session_transaction() as browser_session:
            browser_session['_user_id'] = f'u_{admin.id}'
            browser_session['_fresh'] = True
        dashboard = self.client.get('/admin/dashboard')
        self.assertIn(b'Staff Registration Requests', dashboard.data)
        self.assertIn(b'>1</span>', dashboard.data)
        requests_page = self.client.get('/admin/staff-requests?status=pending')
        self.assertEqual(requests_page.status_code, 200)
        self.assertIn(b'waiting@college.example', requests_page.data)
        self.assertIn(b'EMP-waiting', requests_page.data)
        detail_page = self.client.get(f'/admin/staff-requests/{pending.staff_registration_request.id}')
        self.assertEqual(detail_page.status_code, 200)
        self.assertIn(b'Encrypted embedding stored', detail_page.data)
        self.assertNotIn(b'encrypted-reference', detail_page.data)

    def test_super_admin_approval_records_admin_and_audit(self):
        admin = User(
            username='root', password_hash=generate_password_hash('Long-test-password-2026'),
            role='Super Admin', account_status='active'
        )
        pending, registration_request = self._create_request()
        db.session.add(admin)
        db.session.commit()
        with self.client.session_transaction() as browser_session:
            browser_session['_user_id'] = f'u_{admin.id}'
            browser_session['_fresh'] = True
            browser_session['_csrf_token'] = 'approval-token'

        with patch('routes.admin.load_user_face_embedding', return_value=np.zeros(128)):
            response = self.client.post(
                f'/admin/staff-requests/{registration_request.id}/approve',
                data={'csrf_token': 'approval-token'}
            )
        self.assertEqual(response.status_code, 302)
        db.session.refresh(pending)
        db.session.refresh(registration_request)
        self.assertEqual(pending.account_status, 'approved')
        self.assertEqual(registration_request.status, 'approved')
        self.assertEqual(registration_request.reviewed_by_admin_id, admin.id)
        self.assertIsNotNone(registration_request.reviewed_at)
        self.assertTrue(AuditLog.query.filter_by(action='Staff registration approved').first())

    def test_admin_cannot_approve_own_request(self):
        admin, registration_request = self._create_request(
            username='self-admin', role='Super Admin', status='pending', account_status='pending'
        )
        admin.account_status = 'active'
        db.session.commit()
        with self.client.session_transaction() as browser_session:
            browser_session['_user_id'] = f'u_{admin.id}'
            browser_session['_fresh'] = True
            browser_session['_csrf_token'] = 'self-token'
        with patch('routes.admin.load_user_face_embedding', return_value=np.zeros(128)):
            response = self.client.post(
                f'/admin/staff-requests/{registration_request.id}/approve', data={'csrf_token': 'self-token'}
            )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(db.session.get(User, admin.id).account_status, 'active')

    def test_admin_rejection_is_transactional_audited_and_blocks_user(self):
        admin = User(
            username='root', password_hash=generate_password_hash('Long-test-password-2026'),
            role='Super Admin', account_status='active'
        )
        applicant, registration_request = self._create_request()
        db.session.add(admin)
        db.session.commit()
        with self.client.session_transaction() as browser_session:
            browser_session['_user_id'] = f'u_{admin.id}'
            browser_session['_fresh'] = True
            browser_session['_csrf_token'] = 'reject-token'

        response = self.client.post(
            f'/admin/staff-requests/{registration_request.id}/reject',
            data={'csrf_token': 'reject-token', 'reason': 'Official email could not be verified.'}
        )
        self.assertEqual(response.status_code, 302)
        db.session.refresh(applicant)
        db.session.refresh(registration_request)
        self.assertEqual(applicant.account_status, 'rejected')
        self.assertEqual(registration_request.status, 'rejected')
        self.assertEqual(registration_request.rejection_reason, 'Official email could not be verified.')
        self.assertEqual(registration_request.reviewed_by_admin_id, admin.id)
        self.assertTrue(AuditLog.query.filter_by(action='Staff registration rejected').first())

    def test_admin_correction_action_requires_message_and_sets_blocked_state(self):
        admin = User(
            username='root', password_hash=generate_password_hash('Long-test-password-2026'),
            role='Super Admin', account_status='active'
        )
        applicant, registration_request = self._create_request()
        db.session.add(admin)
        db.session.commit()
        with self.client.session_transaction() as browser_session:
            browser_session['_user_id'] = f'u_{admin.id}'
            browser_session['_fresh'] = True
            browser_session['_csrf_token'] = 'correction-token'

        response = self.client.post(
            f'/admin/staff-requests/{registration_request.id}/correction',
            data={'csrf_token': 'correction-token', 'message': 'Please use your official department email.'}
        )
        self.assertEqual(response.status_code, 302)
        db.session.refresh(applicant)
        db.session.refresh(registration_request)
        self.assertEqual(applicant.account_status, 'needs_correction')
        self.assertEqual(registration_request.status, 'needs_correction')
        self.assertEqual(registration_request.reviewed_by_admin_id, admin.id)
        self.assertTrue(AuditLog.query.filter_by(action='Staff registration correction requested').first())

    def test_admin_can_suspend_and_reactivate_approved_staff(self):
        admin = User(
            username='root', password_hash=generate_password_hash('Long-test-password-2026'),
            role='Super Admin', account_status='active'
        )
        applicant, registration_request = self._create_request(status='approved', account_status='approved')
        db.session.add(admin)
        db.session.commit()
        with self.client.session_transaction() as browser_session:
            browser_session['_user_id'] = f'u_{admin.id}'
            browser_session['_fresh'] = True
            browser_session['_csrf_token'] = 'lifecycle-token'

        suspended = self.client.post(
            f'/admin/staff-requests/{registration_request.id}/suspend',
            data={'csrf_token': 'lifecycle-token', 'reason': 'Leave of absence.'}
        )
        self.assertEqual(suspended.status_code, 302)
        db.session.refresh(applicant)
        db.session.refresh(registration_request)
        self.assertEqual(applicant.account_status, 'suspended')
        self.assertEqual(registration_request.status, 'suspended')
        self.assertTrue(AuditLog.query.filter_by(action='Staff account suspended').first())

        reactivated = self.client.post(
            f'/admin/staff-requests/{registration_request.id}/reactivate',
            data={'csrf_token': 'lifecycle-token', 'reason': 'Returned to duty.'}
        )
        self.assertEqual(reactivated.status_code, 302)
        db.session.refresh(applicant)
        db.session.refresh(registration_request)
        self.assertEqual(applicant.account_status, 'approved')
        self.assertEqual(registration_request.status, 'approved')
        self.assertTrue(AuditLog.query.filter_by(action='Staff account reactivated').first())

    def test_faculty_cannot_review_staff_requests(self):
        faculty = User(
            username='faculty', password_hash=generate_password_hash('unused'), role='Faculty',
            department='Engineering', account_status='active'
        )
        pending, registration_request = self._create_request()
        db.session.add(faculty)
        db.session.commit()
        with self.client.session_transaction() as browser_session:
            browser_session['_user_id'] = f'u_{faculty.id}'
            browser_session['_fresh'] = True
            browser_session['_csrf_token'] = 'faculty-token'
        self.assertEqual(self.client.get('/admin/staff-requests').status_code, 403)
        response = self.client.post(
            f'/admin/staff-requests/{registration_request.id}/approve', data={'csrf_token': 'faculty-token'}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(db.session.get(User, pending.id).account_status, 'pending')

    def test_rejected_staff_remain_blocked_and_see_reason(self):
        applicant, registration_request = self._create_request(status='rejected', account_status='rejected')
        registration_request.rejection_reason = 'Official department email could not be verified.'
        db.session.commit()
        csrf_token = self._csrf('/login')
        response = self.client.post('/login', data={
            'csrf_token': csrf_token,
            'username': applicant.username,
            'password': 'Long-test-password-2026',
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Official department email could not be verified.', response.data)
        with self.client.session_transaction() as browser_session:
            self.assertNotIn('_user_id', browser_session)
            self.assertNotIn('pending_staff_user_id', browser_session)
        self.assertEqual(self.client.get('/staff/dashboard').status_code, 302)

    def test_correction_resubmission_returns_to_pending(self):
        applicant, registration_request = self._create_request(
            status='needs_correction', account_status='needs_correction'
        )
        registration_request.correction_message = 'Please use your official department email.'
        db.session.commit()
        csrf_token = self._csrf('/login')
        login_response = self.client.post('/login', data={
            'csrf_token': csrf_token,
            'username': applicant.username,
            'password': 'Long-test-password-2026',
        })
        self.assertEqual(login_response.status_code, 200)
        self.assertIn(b'Please use your official department email.', login_response.data)
        with self.client.session_transaction() as browser_session:
            self.assertNotIn('_user_id', browser_session)
            self.assertEqual(browser_session.get('pending_correction_user_id'), applicant.id)

        response = self.client.post('/registration/correction', data={
            'csrf_token': csrf_token,
            'full_name': 'Corrected Staff Name',
            'email': applicant.email,
            'employee_id': applicant.employee_id,
            'department': applicant.department,
            'username': applicant.username,
        })
        self.assertEqual(response.status_code, 302)
        db.session.refresh(applicant)
        db.session.refresh(registration_request)
        self.assertEqual(applicant.account_status, 'pending')
        self.assertEqual(registration_request.status, 'pending')
        self.assertIsNone(registration_request.correction_message)
        self.assertTrue(AuditLog.query.filter_by(action='Resubmitted staff registration correction').first())
        with self.client.session_transaction() as browser_session:
            self.assertNotIn('pending_correction_user_id', browser_session)
            self.assertNotIn('_user_id', browser_session)

    def test_duplicate_email_employee_and_username_are_rejected(self):
        self._create_request(username='existing_staff')
        csrf_token = self._csrf('/register')
        for duplicate_field, duplicate_value in (
            ('email', 'existing_staff@college.example'),
            ('employee_id', 'EMP-existing_staff'),
            ('username', 'existing_staff'),
        ):
            with self.subTest(field=duplicate_field):
                payload = self._register_payload(f'new_{duplicate_field}', 'photo_upload', csrf_token)
                payload[duplicate_field] = duplicate_value
                with patch('routes.auth.extract_face_embedding') as extract:
                    response = self.client.post('/register', data=payload, content_type='multipart/form-data')
                self.assertEqual(response.status_code, 200)
                extract.assert_not_called()
        self.assertEqual(User.query.count(), 1)
        self.assertEqual(StaffRegistrationRequest.query.count(), 1)

    def test_department_admin_sees_and_reviews_only_their_department(self):
        reviewer = User(
            username='dept-admin', password_hash=generate_password_hash('Long-test-password-2026'),
            role='Department Admin', department='Engineering', account_status='active'
        )
        in_department, same_department_request = self._create_request(username='eng-staff', department='Engineering')
        out_department, other_request = self._create_request(username='science-staff', department='Science')
        db.session.add(reviewer)
        db.session.commit()
        with self.client.session_transaction() as browser_session:
            browser_session['_user_id'] = f'u_{reviewer.id}'
            browser_session['_fresh'] = True
            browser_session['_csrf_token'] = 'department-token'

        listing = self.client.get('/admin/staff-requests?status=pending')
        self.assertEqual(listing.status_code, 200)
        self.assertIn(b'eng-staff@college.example', listing.data)
        self.assertNotIn(b'science-staff@college.example', listing.data)
        denied = self.client.post(
            f'/admin/staff-requests/{other_request.id}/approve', data={'csrf_token': 'department-token'}
        )
        self.assertEqual(denied.status_code, 403)
        with patch('routes.admin.load_user_face_embedding', return_value=np.zeros(128)):
            approved = self.client.post(
                f'/admin/staff-requests/{same_department_request.id}/approve', data={'csrf_token': 'department-token'}
            )
        self.assertEqual(approved.status_code, 302)
        self.assertEqual(db.session.get(User, in_department.id).account_status, 'approved')
        self.assertEqual(db.session.get(User, out_department.id).account_status, 'pending')

    def test_public_registration_cannot_create_an_admin(self):
        csrf_token = self._csrf('/register')
        payload = self._register_payload('unapproved_admin', 'photo_upload', csrf_token)
        payload['designation'] = 'Super Admin'
        response = self.client.post('/register', data=payload, content_type='multipart/form-data')
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(User.query.filter_by(username='unapproved_admin').first())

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
        admin_listing = self.client.get('/admin/students')
        self.assertEqual(admin_listing.status_code, 200)
        self.assertIn(b'Eng Student', admin_listing.data)
        self.assertNotIn(b'Science Student', admin_listing.data)
        denied = self.client.get(f'/staff/students/edit/{science_student.id}')
        self.assertEqual(denied.status_code, 403)
        photo_denied = self.client.get(f'/photo/student/{science_student.id}')
        self.assertEqual(photo_denied.status_code, 403)
        deleted = self.client.post(
            f'/staff/students/delete/{science_student.id}', data={'csrf_token': 'test-token'}
        )
        self.assertEqual(deleted.status_code, 403)
        self.assertIsNotNone(db.session.get(Student, science_student.id))

    def test_faculty_cannot_access_admin_urls_or_analytics(self):
        faculty = User(
            username='faculty', password_hash=generate_password_hash('unused'),
            role='Faculty', department='Engineering', account_status='active'
        )
        db.session.add(faculty)
        db.session.commit()
        with self.client.session_transaction() as browser_session:
            browser_session['_user_id'] = f'u_{faculty.id}'
            browser_session['_fresh'] = True

        self.assertEqual(self.client.get('/admin/dashboard').status_code, 403)
        self.assertEqual(self.client.get('/admin/users').status_code, 403)
        self.assertEqual(self.client.get('/analytics/dashboard').status_code, 403)

    def test_login_face_query_uses_login_camera_role(self):
        response = self.client.get('/login?face=1')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'data-camera-role="login"', response.data)

    def test_needs_correction_form_posts_to_correction_route(self):
        applicant, registration_request = self._create_request(
            status='needs_correction', account_status='needs_correction'
        )
        registration_request.correction_message = 'Fix your email.'
        db.session.commit()
        csrf_token = self._csrf('/login')
        response = self.client.post('/login', data={
            'csrf_token': csrf_token,
            'username': applicant.username,
            'password': 'Long-test-password-2026',
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'action="/registration/correction"', response.data)

    def test_admin_face_login_allows_pose_tolerance_and_rejects_face_changed(self):
        import time
        from routes import auth as auth_module

        admin = User(
            username='face-admin', password_hash=generate_password_hash('Long-test-password-2026'),
            role='Super Admin', department='Administration',
            face_embedding=b'encrypted-reference', account_status='active'
        )
        db.session.add(admin)
        db.session.commit()

        known = np.zeros(128)
        turned = np.zeros(128)
        turned[0] = 0.45  # > TOLERANCE (0.40) but <= 0.50 during active pose challenge
        rgb = np.zeros((16, 16, 3), dtype=np.uint8)
        location = (0, 10, 10, 0)

        with self.app.test_request_context('/api/face-login', method='POST', data={'start': '1'}):
            from flask import session as flask_session
            flask_session['face_challenge'] = {
                'id': 'c1', 'user': admin.id, 'poses': ['left', 'right'],
                'step': 1, 'expires': time.time() + 45, 'encoding': '00',
            }
            with patch('routes.auth.load_active_admin', return_value=admin), \
                 patch('routes.auth.load_user_face_embedding', return_value=known), \
                 patch('routes.auth._live_challenge', return_value=('challenge', 'Turn your head left.')):
                res = auth_module.admin_face_login(admin.id, turned, rgb, location)
            self.assertEqual(res['status'], 'challenge')

            flask_session['face_challenge'] = {
                'id': 'c2', 'user': admin.id, 'poses': ['left', 'right'],
                'step': 1, 'expires': time.time() + 45, 'encoding': '00',
            }
            with patch('routes.auth.load_active_admin', return_value=admin), \
                 patch('routes.auth.load_user_face_embedding', return_value=known), \
                 patch('routes.auth._live_challenge', return_value=('fail', 'Face changed during verification. Start again.')):
                fail_res = auth_module.admin_face_login(admin.id, turned, rgb, location)
            self.assertEqual(fail_res['status'], 'fail')
            self.assertEqual(fail_res['code'], 'face_changed')

    def test_re_enroll_updates_user_face_embedding_without_redirect_loop(self):
        admin = User(
            username='reenroll-admin', password_hash=generate_password_hash('Long-test-password-2026'),
            role='Super Admin', department='Administration',
            account_status='active', requires_reenrollment=True,
        )
        db.session.add(admin)
        db.session.commit()
        csrf_token = self._csrf('/login')
        g.pop('_login_user', None)
        with self.client.session_transaction() as browser_session:
            browser_session['_user_id'] = f'u_{admin.id}'
            browser_session['_fresh'] = True

        page = self.client.get('/re_enroll')
        self.assertEqual(page.status_code, 200)

        new_vec = np.full(128, 0.1)
        with patch('routes.auth.extract_face_embedding', return_value=(new_vec, (1, 9, 9, 1), 10, 10)), \
             patch('routes.auth.find_duplicate', return_value=[]):
            res = self.client.post(
                '/re_enroll',
                data={'photo': (io.BytesIO(b'fake-jpeg'), 'face.jpg')},
                headers={'X-CSRF-Token': csrf_token},
                content_type='multipart/form-data',
            )
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(body['status'], 'success')
        self.assertEqual(body['redirect'], '/admin/dashboard')
        db.session.refresh(admin)
        self.assertFalse(admin.requires_reenrollment)
        self.assertTrue(np.allclose(decrypt_face_embedding(admin.face_embedding), new_vec))

    def test_student_with_matching_id_cannot_start_admin_face_enroll(self):
        admin = User(
            username='id-match-admin', password_hash=generate_password_hash('Long-test-password-2026'),
            role='Super Admin', department='Administration', account_status='active',
        )
        student = Student(
            erp_id='2024ID01', password_hash=generate_password_hash('Long-test-password-2026'),
            name='Student One', department='Engineering',
        )
        db.session.add_all([admin, student])
        db.session.commit()
        self.assertEqual(admin.id, student.id)
        csrf_token = self._csrf('/login')
        g.pop('_login_user', None)
        with self.client.session_transaction() as browser_session:
            browser_session['_user_id'] = f's_{student.id}'
            browser_session['_fresh'] = True
        res = self.client.post(
            '/api/admin-face-enroll/start',
            data={'consent': 'yes'},
            headers={'X-CSRF-Token': csrf_token},
        )
        self.assertEqual(res.status_code, 403)


if __name__ == '__main__':
    unittest.main()