from apps.organisations.models import TutorBatchAssignment


def get_tutor_active_batch_ids(user):
    """Return queryset of Batch IDs currently assigned to the tutor."""
    return TutorBatchAssignment.objects.filter(tutor=user, is_active=True).values_list("batch_id", flat=True)
