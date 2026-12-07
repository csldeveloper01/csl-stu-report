from django.db import migrations


RLS_TABLES = (
    "students_studentprofile",
    "coding_codingsubmission",
    "coding_dailycodingprogress",
    "courses_batchcourseassignment",
    "courses_studenttopicprogress",
    "courses_studentcoursecompletion",
    "courses_batchtopiccompletion",
    "projects_projectbatchassignment",
    "projects_projectassignment",
    "projects_projectsubmission",
)

_CURRENT_USER_UUID = "NULLIF(current_setting('app.current_user_id', true), '')::uuid"
_CURRENT_ROLE = "COALESCE(current_setting('app.current_role', true), '')"
_CURRENT_COLLEGE_UUID = "NULLIF(current_setting('app.current_college_id', true), '')::uuid"
_CURRENT_BATCH_UUID = "NULLIF(current_setting('app.current_batch_id', true), '')::uuid"
_CURRENT_STUDENT_UUID = "NULLIF(current_setting('app.current_student_id', true), '')::uuid"

_ADMIN_ROLES = f"({_CURRENT_ROLE} IN ('SUPERUSER', 'SYSTEM'))"
_AUTH_OR_ADMIN = f"({_CURRENT_ROLE} IN ('SUPERUSER', 'SYSTEM', 'AUTH_LOOKUP'))"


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


def _build_policy_statements() -> list[str]:
    statements: list[str] = []
    for table in RLS_TABLES:
        statements.append(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        statements.append(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")

    # 1. students_studentprofile
    sp_select = " OR ".join([
        _AUTH_OR_ADMIN,
        f"({_CURRENT_ROLE} = 'STUDENT' AND user_id = {_CURRENT_USER_UUID})",
        _tutor_owns_batch("batch_id"),
        _college_admin_owns_batch("batch_id"),
    ])
    statements.extend([
        "DROP POLICY IF EXISTS csl_studentprofile_select ON students_studentprofile;",
        f"CREATE POLICY csl_studentprofile_select ON students_studentprofile FOR SELECT USING ({sp_select});",
        "DROP POLICY IF EXISTS csl_studentprofile_insert ON students_studentprofile;",
        f"CREATE POLICY csl_studentprofile_insert ON students_studentprofile FOR INSERT WITH CHECK ({_ADMIN_ROLES});",
        "DROP POLICY IF EXISTS csl_studentprofile_update ON students_studentprofile;",
        f"CREATE POLICY csl_studentprofile_update ON students_studentprofile FOR UPDATE USING ({_ADMIN_ROLES}) WITH CHECK ({_ADMIN_ROLES});",
        "DROP POLICY IF EXISTS csl_studentprofile_delete ON students_studentprofile;",
        f"CREATE POLICY csl_studentprofile_delete ON students_studentprofile FOR DELETE USING ({_ADMIN_ROLES});",
    ])

    # 2. coding_codingsubmission & coding_dailycodingprogress
    for tbl, prefix in (
        ("coding_codingsubmission", "codingsubmission"),
        ("coding_dailycodingprogress", "dailycoding"),
    ):
        sel_expr = " OR ".join([
            _ADMIN_ROLES,
            f"({_CURRENT_ROLE} = 'STUDENT' AND student_id = {_CURRENT_STUDENT_UUID})",
            _tutor_owns_batch("batch_id"),
            _college_admin_owns_batch("batch_id"),
        ])
        write_expr = " OR ".join([
            _ADMIN_ROLES,
            f"({_CURRENT_ROLE} = 'STUDENT' AND student_id = {_CURRENT_STUDENT_UUID} AND batch_id = {_CURRENT_BATCH_UUID})",
            _tutor_owns_batch("batch_id"),
        ])
        statements.extend([
            f"DROP POLICY IF EXISTS csl_{prefix}_select ON {tbl};",
            f"CREATE POLICY csl_{prefix}_select ON {tbl} FOR SELECT USING ({sel_expr});",
            f"DROP POLICY IF EXISTS csl_{prefix}_insert ON {tbl};",
            f"CREATE POLICY csl_{prefix}_insert ON {tbl} FOR INSERT WITH CHECK ({write_expr});",
            f"DROP POLICY IF EXISTS csl_{prefix}_update ON {tbl};",
            f"CREATE POLICY csl_{prefix}_update ON {tbl} FOR UPDATE USING ({write_expr}) WITH CHECK ({write_expr});",
            f"DROP POLICY IF EXISTS csl_{prefix}_delete ON {tbl};",
            f"CREATE POLICY csl_{prefix}_delete ON {tbl} FOR DELETE USING ({_ADMIN_ROLES});",
        ])

    # 3. courses_batchcourseassignment
    bca_sel = " OR ".join([
        _ADMIN_ROLES,
        f"({_CURRENT_ROLE} = 'STUDENT' AND batch_id = {_CURRENT_BATCH_UUID})",
        _tutor_owns_batch("batch_id"),
        _college_admin_owns_batch("batch_id"),
    ])
    bca_write = " OR ".join([_ADMIN_ROLES, _tutor_owns_batch("batch_id")])
    statements.extend([
        "DROP POLICY IF EXISTS csl_batchcourse_select ON courses_batchcourseassignment;",
        f"CREATE POLICY csl_batchcourse_select ON courses_batchcourseassignment FOR SELECT USING ({bca_sel});",
        "DROP POLICY IF EXISTS csl_batchcourse_insert ON courses_batchcourseassignment;",
        f"CREATE POLICY csl_batchcourse_insert ON courses_batchcourseassignment FOR INSERT WITH CHECK ({bca_write});",
        "DROP POLICY IF EXISTS csl_batchcourse_update ON courses_batchcourseassignment;",
        f"CREATE POLICY csl_batchcourse_update ON courses_batchcourseassignment FOR UPDATE USING ({bca_write}) WITH CHECK ({bca_write});",
        "DROP POLICY IF EXISTS csl_batchcourse_delete ON courses_batchcourseassignment;",
        f"CREATE POLICY csl_batchcourse_delete ON courses_batchcourseassignment FOR DELETE USING ({_ADMIN_ROLES});",
    ])

    # 4. courses_studenttopicprogress & courses_studentcoursecompletion
    tutor_via_assignment = (
        f"({_CURRENT_ROLE} = 'TUTOR' AND EXISTS ("
        f"SELECT 1 FROM courses_batchcourseassignment bca "
        f"JOIN organisations_tutorbatchassignment tba ON tba.batch_id = bca.batch_id "
        f"WHERE bca.id = assignment_id AND tba.is_active = true "
        f"AND tba.tutor_id = {_CURRENT_USER_UUID}))"
    )
    college_via_assignment = (
        f"({_CURRENT_ROLE} = 'COLLEGE_ADMIN' AND EXISTS ("
        f"SELECT 1 FROM courses_batchcourseassignment bca "
        f"JOIN organisations_batch b ON b.id = bca.batch_id "
        f"JOIN organisations_department d ON d.id = b.department_id "
        f"WHERE bca.id = assignment_id AND d.college_id = {_CURRENT_COLLEGE_UUID}))"
    )
    for tbl, prefix in (
        ("courses_studenttopicprogress", "topicprogress"),
        ("courses_studentcoursecompletion", "coursecompletion"),
    ):
        sel_expr = " OR ".join([
            _ADMIN_ROLES,
            f"({_CURRENT_ROLE} = 'STUDENT' AND student_id = {_CURRENT_STUDENT_UUID})",
            tutor_via_assignment,
            college_via_assignment,
        ])
        write_expr = " OR ".join([
            _ADMIN_ROLES,
            f"({_CURRENT_ROLE} = 'STUDENT' AND student_id = {_CURRENT_STUDENT_UUID})",
            tutor_via_assignment,
        ])
        statements.extend([
            f"DROP POLICY IF EXISTS csl_{prefix}_select ON {tbl};",
            f"CREATE POLICY csl_{prefix}_select ON {tbl} FOR SELECT USING ({sel_expr});",
            f"DROP POLICY IF EXISTS csl_{prefix}_insert ON {tbl};",
            f"CREATE POLICY csl_{prefix}_insert ON {tbl} FOR INSERT WITH CHECK ({write_expr});",
            f"DROP POLICY IF EXISTS csl_{prefix}_update ON {tbl};",
            f"CREATE POLICY csl_{prefix}_update ON {tbl} FOR UPDATE USING ({write_expr}) WITH CHECK ({write_expr});",
            f"DROP POLICY IF EXISTS csl_{prefix}_delete ON {tbl};",
            f"CREATE POLICY csl_{prefix}_delete ON {tbl} FOR DELETE USING ({_ADMIN_ROLES});",
        ])

    # 5. courses_batchtopiccompletion
    btc_sel = " OR ".join([
        _ADMIN_ROLES,
        f"({_CURRENT_ROLE} = 'STUDENT' AND batch_id = {_CURRENT_BATCH_UUID})",
        _tutor_owns_batch("batch_id"),
        _college_admin_owns_batch("batch_id"),
    ])
    btc_write = " OR ".join([
        _ADMIN_ROLES,
        f"({_CURRENT_ROLE} = 'STUDENT' AND batch_id = {_CURRENT_BATCH_UUID})",
        _tutor_owns_batch("batch_id"),
    ])
    statements.extend([
        "DROP POLICY IF EXISTS csl_batchtopic_select ON courses_batchtopiccompletion;",
        f"CREATE POLICY csl_batchtopic_select ON courses_batchtopiccompletion FOR SELECT USING ({btc_sel});",
        "DROP POLICY IF EXISTS csl_batchtopic_insert ON courses_batchtopiccompletion;",
        f"CREATE POLICY csl_batchtopic_insert ON courses_batchtopiccompletion FOR INSERT WITH CHECK ({btc_write});",
        "DROP POLICY IF EXISTS csl_batchtopic_update ON courses_batchtopiccompletion;",
        f"CREATE POLICY csl_batchtopic_update ON courses_batchtopiccompletion FOR UPDATE USING ({btc_write}) WITH CHECK ({btc_write});",
        "DROP POLICY IF EXISTS csl_batchtopic_delete ON courses_batchtopiccompletion;",
        f"CREATE POLICY csl_batchtopic_delete ON courses_batchtopiccompletion FOR DELETE USING ({_ADMIN_ROLES});",
    ])

    # 6. projects_projectbatchassignment
    pba_sel = " OR ".join([
        _ADMIN_ROLES,
        f"({_CURRENT_ROLE} = 'STUDENT' AND batch_id = {_CURRENT_BATCH_UUID})",
        _tutor_owns_batch("batch_id"),
        _college_admin_owns_batch("batch_id"),
    ])
    pba_write = " OR ".join([_ADMIN_ROLES, _tutor_owns_batch("batch_id")])
    statements.extend([
        "DROP POLICY IF EXISTS csl_projbatch_select ON projects_projectbatchassignment;",
        f"CREATE POLICY csl_projbatch_select ON projects_projectbatchassignment FOR SELECT USING ({pba_sel});",
        "DROP POLICY IF EXISTS csl_projbatch_insert ON projects_projectbatchassignment;",
        f"CREATE POLICY csl_projbatch_insert ON projects_projectbatchassignment FOR INSERT WITH CHECK ({pba_write});",
        "DROP POLICY IF EXISTS csl_projbatch_update ON projects_projectbatchassignment;",
        f"CREATE POLICY csl_projbatch_update ON projects_projectbatchassignment FOR UPDATE USING ({pba_write}) WITH CHECK ({pba_write});",
        "DROP POLICY IF EXISTS csl_projbatch_delete ON projects_projectbatchassignment;",
        f"CREATE POLICY csl_projbatch_delete ON projects_projectbatchassignment FOR DELETE USING ({pba_write});",
    ])

    # 7. projects_projectassignment
    pa_sel = " OR ".join([
        _ADMIN_ROLES,
        f"({_CURRENT_ROLE} = 'STUDENT' AND student_id = {_CURRENT_STUDENT_UUID})",
        _tutor_owns_batch("batch_id"),
        _college_admin_owns_batch("batch_id"),
    ])
    pa_write = " OR ".join([
        _ADMIN_ROLES,
        f"({_CURRENT_ROLE} = 'STUDENT' AND student_id = {_CURRENT_STUDENT_UUID})",
        _tutor_owns_batch("batch_id"),
    ])
    pa_del = " OR ".join([_ADMIN_ROLES, _tutor_owns_batch("batch_id")])
    statements.extend([
        "DROP POLICY IF EXISTS csl_projassign_select ON projects_projectassignment;",
        f"CREATE POLICY csl_projassign_select ON projects_projectassignment FOR SELECT USING ({pa_sel});",
        "DROP POLICY IF EXISTS csl_projassign_insert ON projects_projectassignment;",
        f"CREATE POLICY csl_projassign_insert ON projects_projectassignment FOR INSERT WITH CHECK ({pa_write});",
        "DROP POLICY IF EXISTS csl_projassign_update ON projects_projectassignment;",
        f"CREATE POLICY csl_projassign_update ON projects_projectassignment FOR UPDATE USING ({pa_write}) WITH CHECK ({pa_write});",
        "DROP POLICY IF EXISTS csl_projassign_delete ON projects_projectassignment;",
        f"CREATE POLICY csl_projassign_delete ON projects_projectassignment FOR DELETE USING ({pa_del});",
    ])

    # 8. projects_projectsubmission
    ps_student = (
        f"({_CURRENT_ROLE} = 'STUDENT' AND EXISTS ("
        f"SELECT 1 FROM projects_projectassignment pa "
        f"WHERE pa.id = assignment_id AND pa.student_id = {_CURRENT_STUDENT_UUID}))"
    )
    ps_tutor = (
        f"({_CURRENT_ROLE} = 'TUTOR' AND EXISTS ("
        f"SELECT 1 FROM projects_projectassignment pa "
        f"JOIN organisations_tutorbatchassignment tba ON tba.batch_id = pa.batch_id "
        f"WHERE pa.id = assignment_id AND tba.is_active = true "
        f"AND tba.tutor_id = {_CURRENT_USER_UUID}))"
    )
    ps_college = (
        f"({_CURRENT_ROLE} = 'COLLEGE_ADMIN' AND EXISTS ("
        f"SELECT 1 FROM projects_projectassignment pa "
        f"JOIN organisations_batch b ON b.id = pa.batch_id "
        f"JOIN organisations_department d ON d.id = b.department_id "
        f"WHERE pa.id = assignment_id AND d.college_id = {_CURRENT_COLLEGE_UUID}))"
    )
    ps_sel = " OR ".join([_ADMIN_ROLES, ps_student, ps_tutor, ps_college])
    ps_write = " OR ".join([_ADMIN_ROLES, ps_student, ps_tutor])
    statements.extend([
        "DROP POLICY IF EXISTS csl_projsub_select ON projects_projectsubmission;",
        f"CREATE POLICY csl_projsub_select ON projects_projectsubmission FOR SELECT USING ({ps_sel});",
        "DROP POLICY IF EXISTS csl_projsub_insert ON projects_projectsubmission;",
        f"CREATE POLICY csl_projsub_insert ON projects_projectsubmission FOR INSERT WITH CHECK ({ps_write});",
        "DROP POLICY IF EXISTS csl_projsub_update ON projects_projectsubmission;",
        f"CREATE POLICY csl_projsub_update ON projects_projectsubmission FOR UPDATE USING ({ps_write}) WITH CHECK ({ps_write});",
        "DROP POLICY IF EXISTS csl_projsub_delete ON projects_projectsubmission;",
        f"CREATE POLICY csl_projsub_delete ON projects_projectsubmission FOR DELETE USING ({_ADMIN_ROLES});",
    ])
    return statements


def _build_revert_statements() -> list[str]:
    policy_map = {
        "students_studentprofile": "studentprofile",
        "coding_codingsubmission": "codingsubmission",
        "coding_dailycodingprogress": "dailycoding",
        "courses_batchcourseassignment": "batchcourse",
        "courses_studenttopicprogress": "topicprogress",
        "courses_studentcoursecompletion": "coursecompletion",
        "courses_batchtopiccompletion": "batchtopic",
        "projects_projectbatchassignment": "projbatch",
        "projects_projectassignment": "projassign",
        "projects_projectsubmission": "projsub",
    }
    statements: list[str] = []
    for table, prefix in policy_map.items():
        for action in ("select", "insert", "update", "delete"):
            statements.append(f"DROP POLICY IF EXISTS csl_{prefix}_{action} ON {table};")
        statements.append(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
        statements.append(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")
    return statements


POSTGRESQL_RLS_STATEMENTS = _build_policy_statements()
POSTGRESQL_RLS_REVERT_STATEMENTS = _build_revert_statements()


def apply_postgresql_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for sql in POSTGRESQL_RLS_STATEMENTS:
            cursor.execute(sql)


def revert_postgresql_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for sql in POSTGRESQL_RLS_REVERT_STATEMENTS:
            cursor.execute(sql)


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0004_alter_user_email_user_chk_staff_requires_email"),
        ("students", "0002_studentprofile_mobile_number"),
        ("organisations", "0001_initial"),
        ("coding", "0004_codingsubmission_problem_title"),
        ("courses", "0003_batchtopiccompletion_batchtopiccompletionhistory_and_more"),
        ("projects", "0002_projectassignment_assignment_scope_and_more"),
    ]

    operations = [
        migrations.RunPython(apply_postgresql_rls, reverse_code=revert_postgresql_rls),
    ]
