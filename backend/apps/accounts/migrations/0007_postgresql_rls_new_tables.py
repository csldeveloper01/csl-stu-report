from django.db import migrations


NEW_RLS_TABLES = (
    "accounts_notification",
    "coding_batchproblem",
    "coding_studentproblemassignment",
    "attendance_attendancesession",
    "attendance_studentattendance",
    "assessments_assessment",
    "assessments_assessmentresult",
    "assessments_assessmentresulthistory",
)

_CURRENT_USER_UUID = "NULLIF(current_setting('app.current_user_id', true), '')::uuid"
_CURRENT_ROLE = "COALESCE(current_setting('app.current_role', true), '')"
_CURRENT_COLLEGE_UUID = "NULLIF(current_setting('app.current_college_id', true), '')::uuid"
_CURRENT_BATCH_UUID = "NULLIF(current_setting('app.current_batch_id', true), '')::uuid"
_CURRENT_STUDENT_UUID = "NULLIF(current_setting('app.current_student_id', true), '')::uuid"

_ADMIN_ROLES = f"({_CURRENT_ROLE} IN ('SUPERUSER', 'SYSTEM'))"


def _tutor_owns_batch(batch_expr: str) -> str:
    return (
        f"({_CURRENT_ROLE} = 'TUTOR' AND EXISTS ("
        f"SELECT 1 FROM organisations_tutorbatchassignment tba "
        f"WHERE tba.batch_id = {batch_expr} AND tba.is_active = true "
        f"AND tba.tutor_id = {_CURRENT_USER_UUID}))"
    )


def _college_admin_owns_batch(batch_expr: str) -> str:
    return (
        f"({_CURRENT_ROLE} = 'COLLEGE_ADMIN' AND EXISTS ("
        f"SELECT 1 FROM organisations_batch b "
        f"JOIN organisations_department d ON d.id = b.department_id "
        f"WHERE b.id = {batch_expr} AND d.college_id = {_CURRENT_COLLEGE_UUID}))"
    )


def _build_statements() -> list[str]:
    stmts: list[str] = []
    for tbl in NEW_RLS_TABLES:
        stmts.append(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")
        stmts.append(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;")

    # 1. accounts_notification (strictly recipient-scoped)
    notif_expr = f"({_ADMIN_ROLES} OR recipient_id = {_CURRENT_USER_UUID})"
    stmts.extend([
        "DROP POLICY IF EXISTS csl_notif_select ON accounts_notification;",
        f"CREATE POLICY csl_notif_select ON accounts_notification FOR SELECT USING ({notif_expr});",
        "DROP POLICY IF EXISTS csl_notif_insert ON accounts_notification;",
        f"CREATE POLICY csl_notif_insert ON accounts_notification FOR INSERT WITH CHECK ({_CURRENT_ROLE} IN ('SUPERUSER', 'SYSTEM', 'TUTOR'));",
        "DROP POLICY IF EXISTS csl_notif_update ON accounts_notification;",
        f"CREATE POLICY csl_notif_update ON accounts_notification FOR UPDATE USING ({notif_expr}) WITH CHECK ({notif_expr});",
        "DROP POLICY IF EXISTS csl_notif_delete ON accounts_notification;",
        f"CREATE POLICY csl_notif_delete ON accounts_notification FOR DELETE USING ({_ADMIN_ROLES});",
    ])

    # 2. coding_batchproblem
    bp_sel = " OR ".join([_ADMIN_ROLES, _tutor_owns_batch("batch_id"), _college_admin_owns_batch("batch_id")])
    bp_write = " OR ".join([_ADMIN_ROLES, _tutor_owns_batch("batch_id")])
    stmts.extend([
        "DROP POLICY IF EXISTS csl_batchproblem_select ON coding_batchproblem;",
        f"CREATE POLICY csl_batchproblem_select ON coding_batchproblem FOR SELECT USING ({bp_sel});",
        "DROP POLICY IF EXISTS csl_batchproblem_insert ON coding_batchproblem;",
        f"CREATE POLICY csl_batchproblem_insert ON coding_batchproblem FOR INSERT WITH CHECK ({bp_write});",
        "DROP POLICY IF EXISTS csl_batchproblem_update ON coding_batchproblem;",
        f"CREATE POLICY csl_batchproblem_update ON coding_batchproblem FOR UPDATE USING ({bp_write}) WITH CHECK ({bp_write});",
        "DROP POLICY IF EXISTS csl_batchproblem_delete ON coding_batchproblem;",
        f"CREATE POLICY csl_batchproblem_delete ON coding_batchproblem FOR DELETE USING ({_ADMIN_ROLES});",
    ])

    # 3. coding_studentproblemassignment
    spa_sel = " OR ".join([
        _ADMIN_ROLES,
        f"({_CURRENT_ROLE} = 'STUDENT' AND student_id = {_CURRENT_STUDENT_UUID})",
        _tutor_owns_batch("batch_id"),
        _college_admin_owns_batch("batch_id"),
    ])
    spa_write = " OR ".join([_ADMIN_ROLES, _tutor_owns_batch("batch_id")])
    stmts.extend([
        "DROP POLICY IF EXISTS csl_studprob_select ON coding_studentproblemassignment;",
        f"CREATE POLICY csl_studprob_select ON coding_studentproblemassignment FOR SELECT USING ({spa_sel});",
        "DROP POLICY IF EXISTS csl_studprob_insert ON coding_studentproblemassignment;",
        f"CREATE POLICY csl_studprob_insert ON coding_studentproblemassignment FOR INSERT WITH CHECK ({spa_write});",
        "DROP POLICY IF EXISTS csl_studprob_update ON coding_studentproblemassignment;",
        f"CREATE POLICY csl_studprob_update ON coding_studentproblemassignment FOR UPDATE USING ({spa_write}) WITH CHECK ({spa_write});",
        "DROP POLICY IF EXISTS csl_studprob_delete ON coding_studentproblemassignment;",
        f"CREATE POLICY csl_studprob_delete ON coding_studentproblemassignment FOR DELETE USING ({_ADMIN_ROLES});",
    ])

    # 4. attendance_attendancesession & assessments_assessment (batch_id)
    for tbl, prefix in (
        ("attendance_attendancesession", "attsess"),
        ("assessments_assessment", "assess"),
    ):
        sel_expr = " OR ".join([
            _ADMIN_ROLES,
            f"({_CURRENT_ROLE} = 'STUDENT' AND batch_id = {_CURRENT_BATCH_UUID})",
            _tutor_owns_batch("batch_id"),
            _college_admin_owns_batch("batch_id"),
        ])
        write_expr = " OR ".join([_ADMIN_ROLES, _tutor_owns_batch("batch_id")])
        stmts.extend([
            f"DROP POLICY IF EXISTS csl_{prefix}_select ON {tbl};",
            f"CREATE POLICY csl_{prefix}_select ON {tbl} FOR SELECT USING ({sel_expr});",
            f"DROP POLICY IF EXISTS csl_{prefix}_insert ON {tbl};",
            f"CREATE POLICY csl_{prefix}_insert ON {tbl} FOR INSERT WITH CHECK ({write_expr});",
            f"DROP POLICY IF EXISTS csl_{prefix}_update ON {tbl};",
            f"CREATE POLICY csl_{prefix}_update ON {tbl} FOR UPDATE USING ({write_expr}) WITH CHECK ({write_expr});",
            f"DROP POLICY IF EXISTS csl_{prefix}_delete ON {tbl};",
            f"CREATE POLICY csl_{prefix}_delete ON {tbl} FOR DELETE USING ({_ADMIN_ROLES});",
        ])

    # 5. attendance_studentattendance (session_id -> attendance_attendancesession.batch_id)
    sa_tutor = (
        f"({_CURRENT_ROLE} = 'TUTOR' AND EXISTS ("
        f"SELECT 1 FROM attendance_attendancesession s "
        f"JOIN organisations_tutorbatchassignment tba ON tba.batch_id = s.batch_id "
        f"WHERE s.id = session_id AND tba.is_active = true AND tba.tutor_id = {_CURRENT_USER_UUID}))"
    )
    sa_college = (
        f"({_CURRENT_ROLE} = 'COLLEGE_ADMIN' AND EXISTS ("
        f"SELECT 1 FROM attendance_attendancesession s "
        f"JOIN organisations_batch b ON b.id = s.batch_id "
        f"JOIN organisations_department d ON d.id = b.department_id "
        f"WHERE s.id = session_id AND d.college_id = {_CURRENT_COLLEGE_UUID}))"
    )
    sa_sel = " OR ".join([
        _ADMIN_ROLES,
        f"({_CURRENT_ROLE} = 'STUDENT' AND student_id = {_CURRENT_STUDENT_UUID})",
        sa_tutor,
        sa_college,
    ])
    sa_write = " OR ".join([_ADMIN_ROLES, sa_tutor])
    stmts.extend([
        "DROP POLICY IF EXISTS csl_studatt_select ON attendance_studentattendance;",
        f"CREATE POLICY csl_studatt_select ON attendance_studentattendance FOR SELECT USING ({sa_sel});",
        "DROP POLICY IF EXISTS csl_studatt_insert ON attendance_studentattendance;",
        f"CREATE POLICY csl_studatt_insert ON attendance_studentattendance FOR INSERT WITH CHECK ({sa_write});",
        "DROP POLICY IF EXISTS csl_studatt_update ON attendance_studentattendance;",
        f"CREATE POLICY csl_studatt_update ON attendance_studentattendance FOR UPDATE USING ({sa_write}) WITH CHECK ({sa_write});",
        "DROP POLICY IF EXISTS csl_studatt_delete ON attendance_studentattendance;",
        f"CREATE POLICY csl_studatt_delete ON attendance_studentattendance FOR DELETE USING ({_ADMIN_ROLES});",
    ])

    # 6. assessments_assessmentresult & assessments_assessmentresulthistory (assessment_id -> assessments_assessment.batch_id)
    for tbl, prefix in (
        ("assessments_assessmentresult", "assessres"),
        ("assessments_assessmentresulthistory", "assesshist"),
    ):
        ar_tutor = (
            f"({_CURRENT_ROLE} = 'TUTOR' AND EXISTS ("
            f"SELECT 1 FROM assessments_assessment a "
            f"JOIN organisations_tutorbatchassignment tba ON tba.batch_id = a.batch_id "
            f"WHERE a.id = assessment_id AND tba.is_active = true AND tba.tutor_id = {_CURRENT_USER_UUID}))"
        )
        ar_college = (
            f"({_CURRENT_ROLE} = 'COLLEGE_ADMIN' AND EXISTS ("
            f"SELECT 1 FROM assessments_assessment a "
            f"JOIN organisations_batch b ON b.id = a.batch_id "
            f"JOIN organisations_department d ON d.id = b.department_id "
            f"WHERE a.id = assessment_id AND d.college_id = {_CURRENT_COLLEGE_UUID}))"
        )
        sel_expr = " OR ".join([
            _ADMIN_ROLES,
            f"({_CURRENT_ROLE} = 'STUDENT' AND student_id = {_CURRENT_STUDENT_UUID})",
            ar_tutor,
            ar_college,
        ])
        write_expr = " OR ".join([_ADMIN_ROLES, ar_tutor])
        stmts.extend([
            f"DROP POLICY IF EXISTS csl_{prefix}_select ON {tbl};",
            f"CREATE POLICY csl_{prefix}_select ON {tbl} FOR SELECT USING ({sel_expr});",
            f"DROP POLICY IF EXISTS csl_{prefix}_insert ON {tbl};",
            f"CREATE POLICY csl_{prefix}_insert ON {tbl} FOR INSERT WITH CHECK ({write_expr});",
            f"DROP POLICY IF EXISTS csl_{prefix}_update ON {tbl};",
            f"CREATE POLICY csl_{prefix}_update ON {tbl} FOR UPDATE USING ({write_expr}) WITH CHECK ({write_expr});",
            f"DROP POLICY IF EXISTS csl_{prefix}_delete ON {tbl};",
            f"CREATE POLICY csl_{prefix}_delete ON {tbl} FOR DELETE USING ({_ADMIN_ROLES});",
        ])

    return stmts


def _build_revert() -> list[str]:
    map_prefixes = {
        "accounts_notification": "notif",
        "coding_batchproblem": "batchproblem",
        "coding_studentproblemassignment": "studprob",
        "attendance_attendancesession": "attsess",
        "attendance_studentattendance": "studatt",
        "assessments_assessment": "assess",
        "assessments_assessmentresult": "assessres",
        "assessments_assessmentresulthistory": "assesshist",
    }
    stmts = []
    for tbl, prefix in map_prefixes.items():
        for action in ("select", "insert", "update", "delete"):
            stmts.append(f"DROP POLICY IF EXISTS csl_{prefix}_{action} ON {tbl};")
        stmts.append(f"ALTER TABLE {tbl} NO FORCE ROW LEVEL SECURITY;")
        stmts.append(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY;")
    return stmts


POSTGRESQL_NEW_RLS_STATEMENTS = _build_statements()
POSTGRESQL_NEW_RLS_REVERT = _build_revert()


def apply_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for sql in POSTGRESQL_NEW_RLS_STATEMENTS:
            cursor.execute(sql)


def revert_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for sql in POSTGRESQL_NEW_RLS_REVERT:
            cursor.execute(sql)


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0006_notification"),
        ("organisations", "0003_sync_existing_batch_lifecycle"),
        ("coding", "0005_problempoolimportjob_batchproblem_and_more"),
        ("attendance", "0001_initial"),
        ("assessments", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(apply_rls, reverse_code=revert_rls),
    ]
