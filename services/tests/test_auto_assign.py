from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from accounts.models import HandymanProfile, User
from services.models import ServiceRequest
from services.services import auto_assign_request


class AutoAssignTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='customer1', password='Password123!', role=User.Role.CUSTOMER
        )
        self.near_handyman = User.objects.create_user(
            username='handyman_near', password='Password123!', role=User.Role.HANDYMAN
        )
        self.far_handyman = User.objects.create_user(
            username='handyman_far', password='Password123!', role=User.Role.HANDYMAN
        )
        self.unavailable_handyman = User.objects.create_user(
            username='handyman_unavailable', password='Password123!', role=User.Role.HANDYMAN
        )
        self.wrong_skill_handyman = User.objects.create_user(
            username='handyman_wrong_skill', password='Password123!', role=User.Role.HANDYMAN
        )

        self.near_profile = HandymanProfile.objects.get(user=self.near_handyman)
        self.near_profile.skills = 'Plumbing'
        self.near_profile.latitude = 27.7117
        self.near_profile.longitude = 85.3177
        self.near_profile.is_available = True
        self.near_profile.save()

        self.far_profile = HandymanProfile.objects.get(user=self.far_handyman)
        self.far_profile.skills = 'Plumbing'
        self.far_profile.latitude = 27.6710
        self.far_profile.longitude = 85.4298
        self.far_profile.is_available = True
        self.far_profile.save()

        self.unavailable_profile = HandymanProfile.objects.get(user=self.unavailable_handyman)
        self.unavailable_profile.skills = 'Plumbing'
        self.unavailable_profile.latitude = 27.7117
        self.unavailable_profile.longitude = 85.3177
        self.unavailable_profile.is_available = False
        self.unavailable_profile.save()

        self.wrong_skill_profile = HandymanProfile.objects.get(user=self.wrong_skill_handyman)
        self.wrong_skill_profile.skills = 'Electrical'
        self.wrong_skill_profile.latitude = 27.7117
        self.wrong_skill_profile.longitude = 85.3177
        self.wrong_skill_profile.is_available = True
        self.wrong_skill_profile.save()

    def _create_open_request(self, customer=None, latitude=27.7117, longitude=85.3177, skill_type='Plumbing'):
        return ServiceRequest.objects.create(
            customer=customer or self.customer,
            title='Fix leaking pipe',
            description='Kitchen sink is dripping.',
            location_text='Durbar Marg',
            latitude=latitude,
            longitude=longitude,
            skill_type=skill_type,
            preferred_date=timezone.now().date() + timezone.timedelta(days=1),
        )

    def test_auto_assign_picks_nearest_handyman(self):
        req = self._create_open_request()
        result = auto_assign_request(request_id=req.pk)
        req.refresh_from_db()
        self.assertEqual(result.status, ServiceRequest.Status.ASSIGNED)
        self.assertEqual(req.assigned_handyman, self.near_profile)
        self.assertIsNotNone(req.assigned_at)

    def test_auto_assign_skips_unavailable_handyman(self):
        # Near handyman is unavailable, far one should be picked
        req = self._create_open_request()
        HandymanProfile.objects.filter(user=self.near_handyman).update(is_available=False)
        result = auto_assign_request(request_id=req.pk)
        self.assertEqual(result.assigned_handyman, self.far_profile)

    def test_auto_assign_skips_wrong_skill(self):
        # Only wrong skill handyman is available
        HandymanProfile.objects.filter(user=self.near_handyman).update(is_available=False)
        HandymanProfile.objects.filter(user=self.far_handyman).update(is_available=False)
        req = self._create_open_request()
        with self.assertRaises(ValidationError):
            auto_assign_request(request_id=req.pk)

    def test_auto_assign_requires_coordinates(self):
        req = ServiceRequest.objects.create(
            customer=self.customer,
            title='No coords request',
            description='No location.',
            location_text='Unknown',
            skill_type='Plumbing',
            preferred_date=timezone.now().date() + timezone.timedelta(days=1),
            latitude=None,
            longitude=None,
        )
        with self.assertRaises(ValidationError):
            auto_assign_request(request_id=req.pk)

    def test_auto_assign_non_open_request_raises(self):
        req = self._create_open_request()
        auto_assign_request(request_id=req.pk)
        # Already assigned, cannot auto-assign again
        with self.assertRaises(ValidationError):
            auto_assign_request(request_id=req.pk)

    def test_auto_assign_transitions_to_assigned(self):
        req = self._create_open_request()
        result = auto_assign_request(request_id=req.pk)
        self.assertEqual(result.status, ServiceRequest.Status.ASSIGNED)
        self.assertIsNotNone(result.assigned_at)
