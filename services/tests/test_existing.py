from datetime import date

from django.test import TestCase
from django.urls import reverse

from accounts.models import HandymanProfile, User

from ..geo import haversine_km
from ..models import ServiceRequest


class ServiceRequestFlowTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='customer1',
            password='Password123!',
            role=User.Role.CUSTOMER,
        )
        self.other_customer = User.objects.create_user(
            username='customer2',
            password='Password123!',
            role=User.Role.CUSTOMER,
        )
        self.handyman_user = User.objects.create_user(
            username='handyman1',
            password='Password123!',
            role=User.Role.HANDYMAN,
        )
        self.other_handyman_user = User.objects.create_user(
            username='handyman2',
            password='Password123!',
            role=User.Role.HANDYMAN,
        )
        self.handyman_profile = HandymanProfile.objects.get(user=self.handyman_user)
        self.other_handyman_profile = HandymanProfile.objects.get(user=self.other_handyman_user)

    def test_haversine_distance_calculation(self):
        self.assertAlmostEqual(haversine_km(27.7172, 85.3240, 27.7172, 85.3240), 0.0, places=5)
        # Roughly 1 degree of latitude is ~111.19 km
        self.assertAlmostEqual(haversine_km(0.0, 0.0, 1.0, 0.0), 111.19, delta=0.2)

    def test_anonymous_homepage_hides_open_requests(self):
        ServiceRequest.objects.create(
            customer=self.customer,
            title='Fix leaking pipe',
            description='Kitchen sink is dripping',
            location_text='Jhamsikhel',
            preferred_date_from=date(2026, 12, 10),
        )
        response = self.client.get(reverse('services:home'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Fix leaking pipe')

    def test_public_pages_link_to_support(self):
        response = self.client.get(reverse('services:home'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Need Help?')
        self.assertContains(response, 'mailto:support@sewalink.com')
        self.assertNotContains(response, 'data-help-widget')

    def test_for_providers_section_on_home_between_how_it_works_and_faq(self):
        response = self.client.get(reverse('services:home'))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode('utf-8')
        how_pos = html.find('id="how-it-works"')
        providers_pos = html.find('id="for-providers"')
        faq_pos = html.find('id="faq-title"')
        self.assertNotEqual(how_pos, -1)
        self.assertNotEqual(providers_pos, -1)
        self.assertNotEqual(faq_pos, -1)
        self.assertLess(how_pos, providers_pos)
        self.assertLess(providers_pos, faq_pos)
        self.assertContains(response, f'href="{reverse("services:home")}#for-providers"')
        self.assertContains(response, 'Are you a skilled handyman?')
        self.assertContains(response, 'Become a Provider')

    def test_customer_can_create_request_with_coords_and_handyman_cannot(self):
        self.client.force_login(self.handyman_user)
        resp_forbidden = self.client.get(reverse('services:create_request'))
        self.assertEqual(resp_forbidden.status_code, 403)

        self.client.force_login(self.customer)
        resp_create = self.client.post(
            reverse('services:create_request'),
            {
                'title': 'Install ceiling fan',
                'skill_type': 'Electrical',
                'description': 'Need a ceiling fan mounted in living room.',
                'location_text': 'Sanepa, Lalitpur',
                'latitude': '27.6820',
                'longitude': '85.3080',
                'preferred_date_from': '2026-12-12',
            },
        )
        req = ServiceRequest.objects.get(title='Install ceiling fan')
        self.assertRedirects(resp_create, reverse('services:request_detail', args=[req.pk]))
        self.assertEqual(req.customer, self.customer)
        self.assertEqual(req.skill_type, 'Electrical')
        self.assertAlmostEqual(req.latitude, 27.6820)
        self.assertAlmostEqual(req.longitude, 85.3080)
        self.assertEqual(req.status, ServiceRequest.Status.OPEN)
        self.assertIsNone(req.assigned_handyman)

    def test_create_request_page_offers_current_location(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse('services:create_request'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Use my current location')
        self.assertContains(response, 'data-use-geolocation')

    def test_request_detail_map_and_permissions(self):
        req = ServiceRequest.objects.create(
            customer=self.customer,
            title='Unclog bathroom drain',
            skill_type='Plumbing',
            description='Slow drain in main bathroom.',
            location_text='Patan Dhoka',
            latitude=27.6744,
            longitude=85.3210,
            preferred_date_from=date(2026, 12, 14),
        )

        # Anonymous visitor is redirected to login rather than crashing
        anon_resp = self.client.get(reverse('services:request_detail', args=[req.pk]))
        self.assertEqual(anon_resp.status_code, 302)
        self.assertIn(reverse('accounts:login'), anon_resp['Location'])

        # Other customer cannot view
        self.client.force_login(self.other_customer)
        self.assertEqual(
            self.client.get(reverse('services:request_detail', args=[req.pk])).status_code,
            403,
        )

        # Owner sees detail page with Leaflet map container and coordinates JSON
        self.client.force_login(self.customer)
        resp = self.client.get(reverse('services:request_detail', args=[req.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="request-map"')
        self.assertContains(resp, 'id="request-coords-data"')
        self.assertContains(resp, '27.6744')

        # Handyman sees OPEN detail page with calculated distance
        self.handyman_profile.latitude = 27.7172
        self.handyman_profile.longitude = 85.3240
        self.handyman_profile.save()
        self.client.force_login(self.handyman_user)
        handyman_resp = self.client.get(reverse('services:request_detail', args=[req.pk]))
        self.assertEqual(handyman_resp.status_code, 200)
        self.assertIsNotNone(handyman_resp.context['distance_km'])
        self.assertContains(handyman_resp, 'km from you')

    def test_handyman_dashboard_sorts_by_distance_and_filters_by_skill(self):
        self.handyman_profile.latitude = 27.7172
        self.handyman_profile.longitude = 85.3240
        self.handyman_profile.skills = 'Plumbing, Electrical'
        self.handyman_profile.save()

        far_req = ServiceRequest.objects.create(
            customer=self.customer,
            title='Paint outer gate',
            skill_type='Painting',
            description='Need weatherproof paint on metal gate.',
            location_text='Bhaktapur',
            latitude=27.6710,
            longitude=85.4298,
            preferred_date_from=date(2026, 12, 18),
        )
        near_req = ServiceRequest.objects.create(
            customer=self.customer,
            title='Fix leaking faucet',
            skill_type='Plumbing',
            description='Bathroom tap dripping continuously.',
            location_text='Durbar Marg',
            latitude=27.7117,
            longitude=85.3177,
            preferred_date_from=date(2026, 12, 18),
        )
        no_coords_req = ServiceRequest.objects.create(
            customer=self.customer,
            title='Plumbing pipe check',
            skill_type='Plumbing',
            description='Check outdoor pipe pressure.',
            location_text='Baluwatar',
            preferred_date_from=date(2026, 12, 18),
        )

        self.client.force_login(self.handyman_user)
        resp = self.client.get(reverse('services:home'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Available Jobs')
        self.assertContains(resp, 'Accepted Jobs')
        self.assertNotContains(resp, 'Jobs near you')

        ordered_ids = [r.pk for r in resp.context['open_requests']]
        self.assertEqual(ordered_ids, [near_req.pk, far_req.pk, no_coords_req.pk])

        # Filter by skill type "Plumbing"
        filtered_resp = self.client.get(reverse('services:home'), {'skill': 'Plumbing'})
        filtered_ids = [r.pk for r in filtered_resp.context['open_requests']]
        self.assertEqual(filtered_ids, [near_req.pk, no_coords_req.pk])

    def test_handyman_views_and_accepts_open_request_only_once(self):
        req = ServiceRequest.objects.create(
            customer=self.customer,
            title='Repair wooden door',
            description='Hinges are loose.',
            location_text='Baneshwor',
            preferred_date_from=date(2026, 12, 15),
        )

        # Customer cannot accept a request
        self.client.force_login(self.customer)
        resp_cust_accept = self.client.post(reverse('services:accept_request', args=[req.pk]))
        self.assertRedirects(resp_cust_accept, reverse('services:home'))

        # Handyman sees the OPEN request on homepage and accepts it
        self.client.force_login(self.handyman_user)
        home_resp = self.client.get(reverse('services:home'))
        self.assertContains(home_resp, 'Repair wooden door')

        accept_resp = self.client.post(reverse('services:accept_request', args=[req.pk]))
        self.assertRedirects(accept_resp, reverse('services:home'))
        req.refresh_from_db()
        self.assertEqual(req.status, ServiceRequest.Status.ASSIGNED)
        self.assertEqual(req.assigned_handyman, self.handyman_profile)

        # Another handyman cannot steal the already-assigned request
        self.client.force_login(self.other_handyman_user)
        second_accept = self.client.post(reverse('services:accept_request', args=[req.pk]))
        self.assertRedirects(second_accept, reverse('services:home'))
        req.refresh_from_db()
        self.assertEqual(req.assigned_handyman, self.handyman_profile)

    def test_assigned_request_can_be_completed_by_owner_or_assigned_handyman(self):
        req = ServiceRequest.objects.create(
            customer=self.customer,
            title='Fix breaker switch',
            description='Main switch trips.',
            location_text='Thamel',
            preferred_date_from=date(2026, 12, 20),
            status=ServiceRequest.Status.ASSIGNED,
            assigned_handyman=self.handyman_profile,
        )

        # Unrelated handyman cannot complete
        self.client.force_login(self.other_handyman_user)
        resp_other = self.client.post(reverse('services:complete_request', args=[req.pk]))
        self.assertRedirects(resp_other, reverse('services:home'))

        # Assigned handyman starts then completes
        self.client.force_login(self.handyman_user)
        self.client.post(reverse('services:start_request', args=[req.pk]))
        resp_ok = self.client.post(reverse('services:complete_request', args=[req.pk]))
        self.assertRedirects(resp_ok, reverse('services:home'))
        req.refresh_from_db()
        self.assertEqual(req.status, ServiceRequest.Status.COMPLETED)

    def test_handyman_dashboard_only_shown_for_handymen(self):
        # Guest sees public homepage, not handyman dashboard
        guest_resp = self.client.get(reverse('services:home'))
        self.assertEqual(guest_resp.status_code, 200)
        self.assertNotContains(guest_resp, 'class="hm-shell"')

        # Customer sees customer dashboard, not handyman dashboard
        self.client.force_login(self.customer)
        cust_resp = self.client.get(reverse('services:home'))
        self.assertEqual(cust_resp.status_code, 200)
        self.assertNotContains(cust_resp, 'Available Jobs')
        self.assertContains(cust_resp, 'Popular Services')
        self.assertContains(cust_resp, 'Recent Requests')
        self.assertContains(cust_resp, 'hm-help-details')
        self.assertContains(cust_resp, 'hm-sidebar-bottom')
        self.assertContains(cust_resp, 'Need Help?')
        self.assertNotContains(cust_resp, 'data-help-widget')
        cust_toggle = self.client.post(reverse('accounts:toggle_availability'))
        self.assertEqual(cust_toggle.status_code, 403)

        # Handyman sees the dashboard and can toggle Online/Offline
        self.client.force_login(self.handyman_user)
        hm_resp = self.client.get(reverse('services:home'))
        self.assertEqual(hm_resp.status_code, 200)
        self.assertContains(hm_resp, 'class="hm-shell"')
        self.assertContains(hm_resp, 'Available Jobs')
        self.assertContains(hm_resp, 'Accepted Jobs')
        self.assertContains(hm_resp, 'hm-help-details')
        self.assertContains(hm_resp, 'hm-sidebar-bottom')
        self.assertContains(hm_resp, 'Contact Support')
        self.assertNotContains(hm_resp, 'data-help-widget')

        initial_status = self.handyman_profile.is_available
        toggle_resp = self.client.post(reverse('accounts:toggle_availability'))
        self.assertRedirects(toggle_resp, reverse('services:home'))
        self.handyman_profile.refresh_from_db()
        self.assertEqual(self.handyman_profile.is_available, not initial_status)
