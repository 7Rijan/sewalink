from django.core.management.base import BaseCommand

from services.models import ServiceRequest


class Command(BaseCommand):
    help = 'Reconciliation check: lists COMPLETED/REVIEWED requests missing completed_at or a Review.'

    def handle(self, *args, **options):
        completed_missing_at = ServiceRequest.objects.filter(
            status__in=[ServiceRequest.Status.COMPLETED, ServiceRequest.Status.REVIEWED],
            completed_at__isnull=True,
        )
        reviewed_missing_review = ServiceRequest.objects.filter(
            status=ServiceRequest.Status.REVIEWED,
        ).exclude(review__isnull=False)

        ids = list(
            completed_missing_at.values_list('id', flat=True)
        ) + list(reviewed_missing_review.values_list('id', flat=True))
        # de-duplicate while preserving order
        seen = set()
        unique_ids = []
        for pid in ids:
            if pid not in seen:
                seen.add(pid)
                unique_ids.append(pid)

        self.stdout.write(f'Inconsistent requests: {len(unique_ids)}')
        if unique_ids:
            self.stdout.write('IDs: ' + ', '.join(str(i) for i in unique_ids))
