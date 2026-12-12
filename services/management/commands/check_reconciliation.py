from django.core.management.base import BaseCommand

from services.models import ServiceRequest


class Command(BaseCommand):
    help = 'Reconciliation check: lists COMPLETED requests missing completed_at.'

    def handle(self, *args, **options):
        completed_missing_at = ServiceRequest.objects.filter(
            status=ServiceRequest.Status.COMPLETED,
            completed_at__isnull=True,
        )
        unique_ids = list(completed_missing_at.values_list('id', flat=True))

        if not unique_ids:
            self.stdout.write(self.style.SUCCESS('OK: no mismatches found.'))
            return

        self.stdout.write(
            self.style.WARNING(
                f'Found {len(unique_ids)} request(s) with COMPLETED inconsistencies: {unique_ids}'
            )
        )
