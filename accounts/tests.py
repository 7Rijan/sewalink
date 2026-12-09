import io
import shutil
import tempfile
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .models import HandymanDocument, HandymanProfile, User


def photo_upload(name: str = 'avatar.png') -> SimpleUploadedFile:
    buffer = io.BytesIO()
    Image.new('RGB', (4, 4), (174, 10, 2)).save(buffer, format='PNG')
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/png')


class SignupFlowTests(TestCase):
    def setUp(self):
        self._media_dir = tempfile.mkdtemp()
        self._override = override_settings(MEDIA_ROOT=self._media_dir)
        self._override.enable()
        self.addCleanup(self._override.disable)
        self.addCleanup(shutil.rmtree, self._media_dir, True)

    def start_signup(self, role: str, mobile: str, terms: bool = True):
        return self.client.post(
            reverse('signup:start'),
            {
                'role': role,
                'mobile_number': mobile,
                'terms_accepted': terms,
            },
        )

    def fill_general(self, role: str, **overrides):
        data = {
            'first_name': 'Asha',
            'last_name': 'Shrestha',
            'email': 'asha@example.com',
            'password1': 'StrongPass123!',
            'password2': 'StrongPass123!',
        }
        if role == User.Role.HANDYMAN:
            data['skills'] = 'Plumbing, Electrical'
        data.update(overrides)
        url_name = (
            'signup:handyman_general'
            if role == User.Role.HANDYMAN
            else 'signup:customer_general'
        )
        return self.client.post(reverse(url_name), data)

    def fill_address(self, role: str, **overrides):
        data = {
            'address_text': 'Jhamsikhel, Lalitpur',
            'latitude': '27.6766',
            'longitude': '85.3119',
        }
        data.update(overrides)
        url_name = (
            'signup:handyman_address'
            if role == User.Role.HANDYMAN
            else 'signup:customer_address'
        )
        return self.client.post(reverse(url_name), data)

    def test_customer_full_signup_flow(self):
        response = self.start_signup(User.Role.CUSTOMER, '9800000001')
        self.assertRedirects(response, reverse('signup:customer_general'))

        response = self.fill_general(
            User.Role.CUSTOMER,
            profile_photo=photo_upload(),
        )
        self.assertRedirects(response, reverse('signup:customer_address'))

        response = self.fill_address(User.Role.CUSTOMER)
        self.assertRedirects(response, reverse('signup:customer_overview'))

        overview = self.client.get(reverse('signup:customer_overview'))
        self.assertContains(overview, 'Asha Shrestha')
        self.assertContains(overview, 'Jhamsikhel, Lalitpur')
        self.assertContains(overview, '9800000001')
        self.assertNotContains(overview, 'Documents')

        response = self.client.post(reverse('signup:customer_overview'))
        self.assertRedirects(response, reverse('services:home'))

        user = User.objects.get(mobile_number='9800000001')
        self.assertTrue(user.is_customer)
        self.assertEqual(user.first_name, 'Asha')
        self.assertEqual(user.last_name, 'Shrestha')
        self.assertEqual(user.email, 'asha@example.com')
        self.assertEqual(user.address_text, 'Jhamsikhel, Lalitpur')
        self.assertTrue(user.profile_photo)
        self.assertTrue(user.has_usable_password())
        self.assertTrue(user.check_password('StrongPass123!'))
        self.assertEqual(
            int(self.client.session['_auth_user_id']),
            user.pk,
        )
        self.assertFalse(HandymanProfile.objects.filter(user=user).exists())
        self.assertNotIn('signup_role', self.client.session)
        self.assertNotIn('signup_general', self.client.session)

    def test_handyman_full_signup_flow(self):
        response = self.start_signup(User.Role.HANDYMAN, '9800000002')
        self.assertRedirects(response, reverse('signup:handyman_general'))

        response = self.fill_general(
            User.Role.HANDYMAN,
            profile_photo=photo_upload('handyman.png'),
        )
        self.assertRedirects(response, reverse('signup:handyman_address'))

        response = self.fill_address(User.Role.HANDYMAN)
        self.assertRedirects(response, reverse('signup:handyman_documents'))

        response = self.client.post(
            reverse('signup:handyman_documents'),
            {
                'documents': [
                    SimpleUploadedFile('citizenship.pdf', b'%PDF-1.4 test'),
                    SimpleUploadedFile('certificate.jpg', b'jpeg content', content_type='image/jpeg'),
                ]
            },
        )
        self.assertRedirects(response, reverse('signup:handyman_overview'))

        overview = self.client.get(reverse('signup:handyman_overview'))
        self.assertContains(overview, 'Plumbing')
        self.assertContains(overview, 'Electrical')
        self.assertContains(overview, 'citizenship.pdf')
        self.assertContains(overview, 'certificate.jpg')

        response = self.client.post(reverse('signup:handyman_overview'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.url,
            f"{reverse('services:home')}#open-requests",
        )

        user = User.objects.get(mobile_number='9800000002')
        self.assertTrue(user.is_handyman)
        self.assertTrue(user.profile_photo)
        self.assertTrue(user.has_usable_password())
        self.assertTrue(user.check_password('StrongPass123!'))

        profile = HandymanProfile.objects.get(user=user)
        self.assertEqual(profile.skills, 'Plumbing, Electrical')
        self.assertEqual(profile.location, 'Jhamsikhel, Lalitpur')
        self.assertAlmostEqual(profile.latitude, 27.6766)
        self.assertAlmostEqual(profile.longitude, 85.3119)
        self.assertTrue(profile.is_available)

        documents = HandymanDocument.objects.filter(user=user)
        self.assertEqual(documents.count(), 2)
        for document in documents:
            self.assertTrue(document.file.storage.exists(document.file.name))

        self.assertEqual(int(self.client.session['_auth_user_id']), user.pk)

    def test_duplicate_mobile_number_is_rejected(self):
        User.objects.create_user(
            username='existing',
            password='Password123!',
            mobile_number='9800000003',
        )

        response = self.start_signup(User.Role.CUSTOMER, '9800000003')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'already exists')
        self.assertNotIn('signup_role', self.client.session)

    def test_terms_and_mobile_validation(self):
        response = self.start_signup(User.Role.CUSTOMER, '9800000004', terms=False)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Please accept the Terms of Service')

        response = self.start_signup(User.Role.CUSTOMER, '12345678901234567')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('signup_role', self.client.session)

    def test_steps_cannot_be_skipped(self):
        response = self.client.get(reverse('signup:handyman_documents'))
        self.assertRedirects(response, reverse('signup:start'))

        self.start_signup(User.Role.HANDYMAN, '9800000005')
        response = self.client.get(reverse('signup:handyman_address'))
        self.assertRedirects(response, reverse('signup:handyman_general'))

        self.fill_general(User.Role.HANDYMAN)
        response = self.client.get(reverse('signup:handyman_documents'))
        self.assertRedirects(response, reverse('signup:handyman_address'))

        self.fill_address(User.Role.HANDYMAN)
        response = self.client.get(reverse('signup:handyman_overview'))
        self.assertRedirects(response, reverse('signup:handyman_documents'))

    def test_customer_cannot_open_handyman_steps(self):
        self.start_signup(User.Role.CUSTOMER, '9800000006')
        response = self.client.get(reverse('signup:handyman_general'))
        self.assertRedirects(response, reverse('signup:start'))

    def test_back_navigation_preserves_general_and_location(self):
        self.start_signup(User.Role.HANDYMAN, '9800000007')
        self.fill_general(User.Role.HANDYMAN)

        page = self.client.get(reverse('signup:handyman_general'))
        self.assertContains(page, 'value="Asha"')
        self.assertContains(page, 'value="asha@example.com"')
        self.assertContains(page, 'name="skills"')
        self.assertContains(page, 'value="Plumbing, Electrical"')
        self.assertContains(page, 'list="skill-suggestions"')

        self.fill_address(User.Role.HANDYMAN)
        page = self.client.get(reverse('signup:handyman_address'))
        self.assertContains(page, 'value="Jhamsikhel, Lalitpur"')
        self.assertContains(page, 'value="27.6766"')
        self.assertContains(page, 'value="85.3119"')

    def test_resubmitting_general_keeps_existing_photo(self):
        self.start_signup(User.Role.CUSTOMER, '9800000008')
        self.fill_general(User.Role.CUSTOMER, profile_photo=photo_upload())
        saved_path = self.client.session['signup_general']['profile_photo']
        self.assertTrue(saved_path)

        self.fill_general(
            User.Role.CUSTOMER,
            first_name='Asha',
            last_name='Shrestha',
            email='asha@example.com',
        )
        self.assertEqual(
            self.client.session['signup_general']['profile_photo'],
            saved_path,
        )

    def test_role_change_clears_saved_data_and_files(self):
        self.start_signup(User.Role.HANDYMAN, '9800000009')
        self.fill_general(User.Role.HANDYMAN, profile_photo=photo_upload())
        self.fill_address(User.Role.HANDYMAN)
        self.client.post(
            reverse('signup:handyman_documents'),
            {'documents': [SimpleUploadedFile('id.pdf', b'%PDF-1.4')]},
        )
        photo_path = self.client.session['signup_general']['profile_photo']
        document_path = self.client.session['signup_documents'][0]

        response = self.start_signup(User.Role.CUSTOMER, '9800000009')
        self.assertRedirects(response, reverse('signup:customer_general'))

        self.assertEqual(self.client.session['signup_role'], User.Role.CUSTOMER)
        self.assertEqual(self.client.session['signup_mobile'], '9800000009')
        self.assertNotIn('signup_general', self.client.session)
        self.assertNotIn('signup_location', self.client.session)
        self.assertNotIn('signup_documents', self.client.session)
        self.assertFalse(HandymanProfile.objects.exists())
        self.assertFalse(HandymanDocument.objects.exists())

        from django.core.files.storage import default_storage

        self.assertFalse(default_storage.exists(photo_path))
        self.assertFalse(default_storage.exists(document_path))

    def test_documents_require_one_to_three_files(self):
        self.start_signup(User.Role.HANDYMAN, '9800000011')
        self.fill_general(User.Role.HANDYMAN)
        self.fill_address(User.Role.HANDYMAN)

        response = self.client.post(reverse('signup:handyman_documents'), {})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Upload at least one document')

        response = self.client.post(
            reverse('signup:handyman_documents'),
            {
                'documents': [
                    SimpleUploadedFile(f'file{i}.pdf', b'%PDF-1.4')
                    for i in range(4)
                ]
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'at most 3 documents')
        self.assertNotIn('signup_documents', self.client.session)

    def test_legacy_register_url_redirects_to_wizard(self):
        response = self.client.get(
            f"{reverse('accounts:register')}?role=HANDYMAN"
        )
        self.assertRedirects(
            response,
            f"{reverse('signup:start')}?role=HANDYMAN",
        )


class AccountFlowTests(TestCase):
    def test_handyman_profile_update_and_customer_restriction(self):
        customer = User.objects.create_user(
            username='cust1',
            password='Password123!',
            role=User.Role.CUSTOMER,
        )
        handyman = User.objects.create_user(
            username='handy1',
            password='Password123!',
            role=User.Role.HANDYMAN,
        )

        self.client.force_login(customer)
        resp_forbidden = self.client.get(reverse('accounts:profile'))
        self.assertEqual(resp_forbidden.status_code, 403)

        self.client.force_login(handyman)
        resp_update = self.client.post(
            reverse('accounts:profile'),
            {
                'skills': 'Electrical, Appliance Repair',
                'hourly_rate': '30.00',
                'location': 'Kathmandu',
                'latitude': '27.7172',
                'longitude': '85.3240',
                'is_available': False,
            },
        )
        self.assertRedirects(resp_update, reverse('accounts:profile'))
        profile = HandymanProfile.objects.get(user=handyman)
        self.assertEqual(profile.skills, 'Electrical, Appliance Repair')
        self.assertEqual(profile.hourly_rate, Decimal('30.00'))
        self.assertEqual(profile.location, 'Kathmandu')
        self.assertAlmostEqual(profile.latitude, 27.7172)
        self.assertAlmostEqual(profile.longitude, 85.3240)
        self.assertFalse(profile.is_available)


class LoginViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='loginuser',
            email='loginuser@example.com',
            mobile_number='9800000099',
            password='Password123!',
            role=User.Role.CUSTOMER,
        )

    def test_login_page_renders_updated_layout(self):
        response = self.client.get(reverse('accounts:login'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Welcome')
        self.assertContains(response, 'back!')
        self.assertContains(response, 'Login to access your account and continue')
        self.assertContains(response, 'Remember me')
        self.assertContains(response, 'or continue with')
        self.assertContains(response, 'Back to Home')

    def test_remember_me_controls_session_expiry(self):
        resp_remember = self.client.post(
            reverse('accounts:login'),
            {
                'username': '9800000099',
                'password': 'Password123!',
                'remember_me': 'on',
            },
        )
        self.assertRedirects(resp_remember, reverse('services:home'))
        self.assertFalse(self.client.session.get_expire_at_browser_close())

        self.client.logout()

        resp_no_remember = self.client.post(
            reverse('accounts:login'),
            {
                'username': 'loginuser@example.com',
                'password': 'Password123!',
            },
        )
        self.assertRedirects(resp_no_remember, reverse('services:home'))
        self.assertTrue(self.client.session.get_expire_at_browser_close())
