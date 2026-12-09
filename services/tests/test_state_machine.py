from django.core.exceptions import ValidationError
from django.test import TestCase

from services.models import ServiceRequest
from services.state_machine import ALLOWED_TRANSITIONS, validate_transition


class StateMachineTests(TestCase):
    def test_allowed_transitions_mapping(self):
        self.assertEqual(
            ALLOWED_TRANSITIONS[ServiceRequest.Status.OPEN],
            [ServiceRequest.Status.ASSIGNED, ServiceRequest.Status.CANCELLED],
        )
        self.assertEqual(
            ALLOWED_TRANSITIONS[ServiceRequest.Status.ASSIGNED],
            [ServiceRequest.Status.ARRIVED, ServiceRequest.Status.IN_PROGRESS, ServiceRequest.Status.CANCELLED],
        )
        self.assertEqual(
            ALLOWED_TRANSITIONS[ServiceRequest.Status.ARRIVED],
            [ServiceRequest.Status.IN_PROGRESS, ServiceRequest.Status.COMPLETED, ServiceRequest.Status.CANCELLED],
        )
        self.assertEqual(
            ALLOWED_TRANSITIONS[ServiceRequest.Status.IN_PROGRESS],
            [ServiceRequest.Status.COMPLETED],
        )
        self.assertEqual(
            ALLOWED_TRANSITIONS[ServiceRequest.Status.COMPLETED],
            [ServiceRequest.Status.REVIEWED],
        )
        self.assertEqual(ALLOWED_TRANSITIONS[ServiceRequest.Status.REVIEWED], [])
        self.assertEqual(ALLOWED_TRANSITIONS[ServiceRequest.Status.CANCELLED], [])

    def test_valid_transitions_succeed(self):
        cases = [
            (ServiceRequest.Status.OPEN, ServiceRequest.Status.ASSIGNED),
            (ServiceRequest.Status.OPEN, ServiceRequest.Status.CANCELLED),
            (ServiceRequest.Status.ASSIGNED, ServiceRequest.Status.ARRIVED),
            (ServiceRequest.Status.ASSIGNED, ServiceRequest.Status.IN_PROGRESS),
            (ServiceRequest.Status.ASSIGNED, ServiceRequest.Status.CANCELLED),
            (ServiceRequest.Status.ARRIVED, ServiceRequest.Status.IN_PROGRESS),
            (ServiceRequest.Status.ARRIVED, ServiceRequest.Status.COMPLETED),
            (ServiceRequest.Status.IN_PROGRESS, ServiceRequest.Status.COMPLETED),
            (ServiceRequest.Status.COMPLETED, ServiceRequest.Status.REVIEWED),
        ]
        for current, new in cases:
            validate_transition(current, new)

    def test_invalid_transitions_raise(self):
        invalid_cases = [
            (ServiceRequest.Status.OPEN, ServiceRequest.Status.IN_PROGRESS),
            (ServiceRequest.Status.OPEN, ServiceRequest.Status.COMPLETED),
            (ServiceRequest.Status.ASSIGNED, ServiceRequest.Status.COMPLETED),
            (ServiceRequest.Status.COMPLETED, ServiceRequest.Status.ASSIGNED),
            (ServiceRequest.Status.REVIEWED, ServiceRequest.Status.COMPLETED),
            (ServiceRequest.Status.CANCELLED, ServiceRequest.Status.OPEN),
        ]
        for current, new in invalid_cases:
            with self.assertRaises(ValidationError):
                validate_transition(current, new)
