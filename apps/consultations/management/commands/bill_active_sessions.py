from django.core.management.base import BaseCommand

from apps.common.exceptions import DomainError
from apps.consultations.models import ConsultationSession, SessionStatus
from apps.consultations.services import bill_session


class Command(BaseCommand):
    help = (
        "Bill every in-progress session for minutes that have become due. "
        "Intended to run from cron every minute as a stand-in for a background worker."
    )

    def handle(self, *args, **options):
        session_ids = list(
            ConsultationSession.objects.filter(status=SessionStatus.IN_PROGRESS).values_list(
                "id", flat=True
            )
        )
        billed_minutes = 0
        ended = 0
        for session_id in session_ids:
            try:
                result = bill_session(session_id)
            except DomainError:
                continue  # session changed state since the query; nothing to do
            billed_minutes += result.newly_billed_minutes
            if result.session.status == SessionStatus.COMPLETED:
                ended += 1

        self.stdout.write(
            f"Checked {len(session_ids)} in-progress session(s): "
            f"billed {billed_minutes} minute(s), ended {ended} session(s) for insufficient balance."
        )
