from contextlib import contextmanager
from contextvars import ContextVar

from django.db import connection

_rls_state: ContextVar[dict[str, str]] = ContextVar(
    "csl_rls_state",
    default={
        "user_id": "",
        "role": "",
        "college_id": "",
        "batch_id": "",
        "student_id": "",
    },
)

RLS_SETTING_KEYS = (
    ("user_id", "app.current_user_id"),
    ("role", "app.current_role"),
    ("college_id", "app.current_college_id"),
    ("batch_id", "app.current_batch_id"),
    ("student_id", "app.current_student_id"),
)


def get_active_rls_state() -> dict[str, str]:
    """Return the active RLS context dictionary for diagnostics and testing."""
    return dict(_rls_state.get())


def _apply_pg_settings(state: dict[str, str]) -> None:
    """Apply parameterized PostgreSQL session GUCs safely (no-op on SQLite)."""
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                set_config('app.current_user_id', %s, false),
                set_config('app.current_role', %s, false),
                set_config('app.current_college_id', %s, false),
                set_config('app.current_batch_id', %s, false),
                set_config('app.current_student_id', %s, false)
            """,
            [
                state["user_id"],
                state["role"],
                state["college_id"],
                state["batch_id"],
                state["student_id"],
            ],
        )


def set_rls_context(
    *,
    user_id: str = "",
    role: str = "",
    college_id: str = "",
    batch_id: str = "",
    student_id: str = "",
) -> dict[str, str]:
    state = {
        "user_id": str(user_id or ""),
        "role": str(role or ""),
        "college_id": str(college_id or ""),
        "batch_id": str(batch_id or ""),
        "student_id": str(student_id or ""),
    }
    _rls_state.set(state)
    _apply_pg_settings(state)
    return state


def clear_rls_context() -> dict[str, str]:
    """Reset all PostgreSQL RLS session GUCs so pooled connections never leak context."""
    return set_rls_context()


def set_rls_context_for_user(user) -> dict[str, str]:
    """Derive trusted RLS tenant/ownership context strictly from DB user & profile relations."""
    if not user or not getattr(user, "is_authenticated", False) or not user.is_active:
        return clear_rls_context()

    college_id = ""
    batch_id = ""
    student_id = ""

    if user.role == "STUDENT":
        sp = getattr(user, "student_profile", None)
        if sp is not None:
            student_id = str(sp.id)
            batch_id = str(sp.batch_id)
            college_id = str(sp.batch.department.college_id)
    elif user.role == "COLLEGE_ADMIN":
        cap = getattr(user, "college_admin_profile", None)
        if cap is not None:
            college_id = str(cap.college_id)

    return set_rls_context(
        user_id=str(user.id),
        role=user.role,
        college_id=college_id,
        batch_id=batch_id,
        student_id=student_id,
    )


@contextmanager
def rls_context(
    *,
    user_id: str = "",
    role: str = "",
    college_id: str = "",
    batch_id: str = "",
    student_id: str = "",
):
    """Temporarily set an RLS context and restore the prior state on exit."""
    prev = get_active_rls_state()
    set_rls_context(
        user_id=user_id,
        role=role,
        college_id=college_id,
        batch_id=batch_id,
        student_id=student_id,
    )
    try:
        yield
    finally:
        set_rls_context(**prev)


class RLSContextMiddleware:
    """Clear PostgreSQL RLS session context before and after every HTTP request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        clear_rls_context()
        try:
            response = self.get_response(request)
            return response
        finally:
            clear_rls_context()
