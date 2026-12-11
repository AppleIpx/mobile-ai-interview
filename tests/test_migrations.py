"""Миграции с нуля на отдельной временной БД и отсутствие pending-миграций."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
import os
import subprocess
import sys
import unittest
import uuid

import psycopg
from django.conf import settings


class MigrationsFromScratchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.db = dict(settings.DATABASES["default"])
        cls.temp_name = f"aiinterview_migtest_{uuid.uuid4().hex[:12]}"
        cls.admin = psycopg.connect(
            dbname="postgres",
            host=cls.db["HOST"],
            port=cls.db["PORT"],
            user=cls.db["USER"],
            password=cls.db["PASSWORD"],
            autocommit=True,
            connect_timeout=10,
        )
        cls.admin.execute(f'CREATE DATABASE "{cls.temp_name}"')

    @classmethod
    def tearDownClass(cls):
        try:
            cls.admin.execute(
                f'DROP DATABASE IF EXISTS "{cls.temp_name}" WITH (FORCE)'
            )
        finally:
            cls.admin.close()
            super().tearDownClass()

    def _run(self, *args):
        return self._run_on(self.temp_name, *args)

    def _run_on(self, dbname, *args):
        env = os.environ.copy()
        env["POSTGRES_DB"] = dbname
        env.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
        return subprocess.run(
            [sys.executable, "manage.py", *args],
            cwd=str(settings.BASE_DIR),
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )

    def _connect(self):
        return self._connect_db(self.temp_name)

    def _connect_db(self, dbname):
        return psycopg.connect(
            dbname=dbname,
            host=self.db["HOST"],
            port=self.db["PORT"],
            user=self.db["USER"],
            password=self.db["PASSWORD"],
            connect_timeout=10,
        )

    def test_migrate_empty_database_applies_all_apps(self):
        result = self._run("migrate", "--noinput")
        self.assertEqual(result.returncode, 0, result.stderr)

        with self._connect() as connection:
            applied = connection.execute(
                "SELECT count(*) FROM django_migrations"
            ).fetchone()[0]
            self.assertGreater(applied, 0)
            for table in (
                "accounts_user",
                "accounts_devicesession",
                "catalog_question",
                "interviews_interview",
                "interviews_interviewitem",
                "interviews_answer",
                "interviews_job",
                "evaluation_evaluation",
                "common_idempotencyrecord",
            ):
                exists = connection.execute(
                    "SELECT to_regclass(%s)", (f"public.{table}",)
                ).fetchone()[0]
                self.assertIsNotNone(exists, f"missing table {table}")

            constraints = {
                row[0]
                for row in connection.execute(
                    "SELECT indexname FROM pg_indexes WHERE indexname IN "
                    "('uniq_active_interview_owner', 'uniq_user_email_ci', "
                    "'uniq_answer_item_kind', "
                    "'uniq_revision_question_id', "
                    "'uniq_account_deletion_user', "
                    "'uniq_idempotency_owner_method_path_key')"
                ).fetchall()
            }
            self.assertEqual(
                constraints,
                {
                    "uniq_active_interview_owner",
                    "uniq_user_email_ci",
                    "uniq_answer_item_kind",
                    "uniq_revision_question_id",
                    "uniq_account_deletion_user",
                    "uniq_idempotency_owner_method_path_key",
                },
            )

            pg_constraints = {
                row[0]
                for row in connection.execute(
                    "SELECT conname FROM pg_constraint WHERE conname IN "
                    "('fk_question_active_revision_owned', "
                    "'evaluation_score_0_100', 'uniq_account_deletion_user')"
                ).fetchall()
            }
            self.assertIn(
                "fk_question_active_revision_owned", pg_constraints
            )
            self.assertIn("evaluation_score_0_100", pg_constraints)

        check = self._run("migrate", "--check", "--noinput")
        self.assertEqual(check.returncode, 0, check.stderr)

    def test_upgrade_existing_schema_to_latest(self):
        for args in (
            ("migrate", "accounts", "0002", "--noinput"),
            ("migrate", "catalog", "0001", "--noinput"),
            ("migrate", "interviews", "0001", "--noinput"),
            ("migrate", "evaluation", "0001", "--noinput"),
        ):
            result = self._run(*args)
            self.assertEqual(
                result.returncode, 0, (result.stdout or "") + (result.stderr or "")
            )
        result = self._run("migrate", "--noinput")
        self.assertEqual(result.returncode, 0, result.stderr)
        with self._connect() as connection:
            conname = connection.execute(
                "SELECT conname FROM pg_constraint "
                "WHERE conname = 'fk_question_active_revision_owned'"
            ).fetchone()
            self.assertIsNotNone(conname)

    def test_no_pending_model_migrations(self):
        result = self._run("makemigrations", "--check", "--dry-run")
        self.assertEqual(
            result.returncode,
            0,
            (result.stdout or "") + (result.stderr or ""),
        )


class MigrationBackfillTests(unittest.TestCase):
    """Миграционные backfill-сценарии на заполненной схеме предыдущей версии."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.db = dict(settings.DATABASES["default"])
        cls.admin = psycopg.connect(
            dbname="postgres",
            host=cls.db["HOST"],
            port=cls.db["PORT"],
            user=cls.db["USER"],
            password=cls.db["PASSWORD"],
            autocommit=True,
            connect_timeout=10,
        )

    @classmethod
    def tearDownClass(cls):
        cls.admin.close()
        super().tearDownClass()

    def _new_db(self):
        name = f"aiinterview_backfill_{uuid.uuid4().hex[:12]}"
        self.admin.execute(f'CREATE DATABASE "{name}"')
        self.addCleanup(
            self.admin.execute,
            f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)',
        )
        return name

    def _run_on(self, dbname, *args):
        env = os.environ.copy()
        env["POSTGRES_DB"] = dbname
        env.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
        return subprocess.run(
            [sys.executable, "manage.py", *args],
            cwd=str(settings.BASE_DIR),
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )

    def _connect(self, dbname):
        return psycopg.connect(
            dbname=dbname,
            host=self.db["HOST"],
            port=self.db["PORT"],
            user=self.db["USER"],
            password=self.db["PASSWORD"],
            connect_timeout=10,
        )

    def _migrate_old_interviews_schema(self, dbname):
        for args in (
            ("migrate", "accounts", "0002", "--noinput"),
            ("migrate", "catalog", "0001", "--noinput"),
            ("migrate", "interviews", "0002", "--noinput"),
        ):
            result = self._run_on(dbname, *args)
            self.assertEqual(
                result.returncode, 0, (result.stdout or "") + (result.stderr or "")
            )

    def test_catalog_migration_nulls_foreign_revision_and_keeps_snapshot(self):
        dbname = self._new_db()
        result = self._run_on(
            dbname,
            "migrate",
            "accounts",
            "0002",
            "--noinput",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        for args in (
            ("migrate", "catalog", "0001", "--noinput"),
            ("migrate", "interviews", "0001", "--noinput"),
        ):
            result = self._run_on(dbname, *args)
            self.assertEqual(result.returncode, 0, result.stderr)

        spec = str(uuid.uuid4())
        technology = str(uuid.uuid4())
        topic = str(uuid.uuid4())
        q1, q2 = str(uuid.uuid4()), str(uuid.uuid4())
        r1, r2 = str(uuid.uuid4()), str(uuid.uuid4())
        user = str(uuid.uuid4())
        interview = str(uuid.uuid4())
        item = str(uuid.uuid4())
        snapshot = '{"text": "исторический snapshot", "revision_id": "%s"}' % r2
        with self._connect(dbname) as connection:
            connection.execute(
                "INSERT INTO accounts_user "
                "(id,password,is_superuser,email,name,theme,is_active,is_staff,date_joined) "
                "VALUES (%s,'x',false,'old@example.com','Old','system',true,false,now())",
                (user,),
            )
            connection.execute(
                "INSERT INTO catalog_specialization (id,slug,name) VALUES (%s,'backend','Backend')",
                (spec,),
            )
            connection.execute(
                "INSERT INTO catalog_technology (id,slug,name) VALUES (%s,'python','Python')",
                (technology,),
            )
            connection.execute(
                "INSERT INTO catalog_topic (id,slug,name,technology_id) "
                "VALUES (%s,'types','Types',%s)",
                (topic, technology),
            )
            for qid in (q1, q2):
                connection.execute(
                    "INSERT INTO catalog_question "
                    "(id,level,created_at,specialization_id,topic_id) "
                    "VALUES (%s,'junior',now(),%s,%s)",
                    (qid, spec, topic),
                )
            for revision_id, question_id, text in (
                (r1, q1, "revision q1"),
                (r2, q2, "revision q2"),
            ):
                connection.execute(
                    "INSERT INTO catalog_questionrevision "
                    "(id,revision,text,reference_answer,accepted_alternatives,rubric,"
                    "max_score,verified,created_at,question_id) "
                    "VALUES (%s,1,%s,'ref','[]','{}',100,true,now(),%s)",
                    (revision_id, text, question_id),
                )
            connection.execute(
                "UPDATE catalog_question SET active_revision_id=%s WHERE id=%s",
                (r1, q1),
            )
            # Некорректная ссылка: q2 ссылается на ревизию q1.
            connection.execute(
                "UPDATE catalog_question SET active_revision_id=%s WHERE id=%s",
                (r1, q2),
            )
            connection.execute(
                "INSERT INTO interviews_interview "
                "(id,level,mode,state,question_count,clarifications_used,generation,"
                "created_at,owner_id,specialization_id) "
                "VALUES (%s,'junior','training','active',1,0,0,now(),%s,%s)",
                (interview, user, spec),
            )
            connection.execute(
                "INSERT INTO interviews_interviewitem "
                "(id,ordinal,snapshot,state,created_at,updated_at,interview_id,"
                "topic_id,question_id) "
                "VALUES (%s,1,%s::jsonb,'awaiting_main',now(),now(),%s,%s,%s)",
                (item, snapshot, interview, topic, q2),
            )
            connection.commit()

        result = self._run_on(dbname, "migrate", "--noinput")
        self.assertEqual(
            result.returncode, 0, (result.stdout or "") + (result.stderr or "")
        )
        with self._connect(dbname) as connection:
            valid = connection.execute(
                "SELECT active_revision_id FROM catalog_question WHERE id=%s",
                (q1,),
            ).fetchone()[0]
            invalid = connection.execute(
                "SELECT active_revision_id FROM catalog_question WHERE id=%s",
                (q2,),
            ).fetchone()[0]
            self.assertEqual(str(valid), r1)
            self.assertIsNone(invalid)
            self.assertEqual(
                connection.execute(
                    "SELECT count(*) FROM catalog_question"
                ).fetchone()[0],
                2,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT count(*) FROM catalog_questionrevision"
                ).fetchone()[0],
                2,
            )
            stored_snapshot = connection.execute(
                "SELECT snapshot FROM interviews_interviewitem WHERE id=%s",
                (item,),
            ).fetchone()[0]
            self.assertEqual(stored_snapshot["text"], "исторический snapshot")
            self.assertEqual(stored_snapshot["revision_id"], r2)

    def test_interviews_backfill_only_unambiguous_error_job(self):
        dbname = self._new_db()
        self._migrate_old_interviews_schema(dbname)
        user = str(uuid.uuid4())
        spec = str(uuid.uuid4())
        topic = str(uuid.uuid4())
        technology = str(uuid.uuid4())
        interview = str(uuid.uuid4())
        item_clear = str(uuid.uuid4())
        item_ambiguous = str(uuid.uuid4())
        answer_clear = str(uuid.uuid4())
        answer_ambiguous = str(uuid.uuid4())
        job_clear = str(uuid.uuid4())
        job_amb_one = str(uuid.uuid4())
        job_amb_two = str(uuid.uuid4())
        with self._connect(dbname) as connection:
            connection.execute(
                "INSERT INTO accounts_user "
                "(id,password,is_superuser,email,name,theme,is_active,is_staff,date_joined) "
                "VALUES (%s,'x',false,'backfill@example.com','Old','system',true,false,now())",
                (user,),
            )
            connection.execute(
                "INSERT INTO catalog_specialization (id,slug,name) VALUES (%s,'backend','Backend')",
                (spec,),
            )
            connection.execute(
                "INSERT INTO catalog_technology (id,slug,name) VALUES (%s,'python','Python')",
                (technology,),
            )
            connection.execute(
                "INSERT INTO catalog_topic (id,slug,name,technology_id) "
                "VALUES (%s,'types','Types',%s)",
                (topic, technology),
            )
            connection.execute(
                "INSERT INTO interviews_interview "
                "(id,level,mode,state,question_count,clarifications_used,generation,"
                "created_at,owner_id,specialization_id) "
                "VALUES (%s,'junior','training','active',2,0,2,now(),%s,%s)",
                (interview, user, spec),
            )
            for item_id, ordinal in ((item_clear, 1), (item_ambiguous, 2)):
                connection.execute(
                    "INSERT INTO interviews_interviewitem "
                    "(id,ordinal,snapshot,state,created_at,updated_at,interview_id,topic_id) "
                    "VALUES (%s,%s,'{}'::jsonb,'failed',now(),now(),%s,%s)",
                    (item_id, ordinal, interview, topic),
                )
            for answer_id, item_id in (
                (answer_clear, item_clear),
                (answer_ambiguous, item_ambiguous),
            ):
                connection.execute(
                    "INSERT INTO interviews_answer "
                    "(id,kind,input_type,state,created_at,updated_at,item_id) "
                    "VALUES (%s,'main','text','failed',now(),now(),%s)",
                    (answer_id, item_id),
                )
            for job_id, answer_id, attempt in (
                (job_clear, answer_clear, 1),
                (job_amb_one, answer_ambiguous, 1),
                (job_amb_two, answer_ambiguous, 2),
            ):
                connection.execute(
                    "INSERT INTO interviews_job "
                    "(id,stage,attempt,state,generation,error_code,created_at,updated_at,answer_id) "
                    "VALUES (%s,'evaluation',%s,'failed',2,'',now(),now(),%s)",
                    (job_id, attempt, answer_id),
                )
            connection.commit()

        result = self._run_on(dbname, "migrate", "--noinput")
        self.assertEqual(
            result.returncode, 0, (result.stdout or "") + (result.stderr or "")
        )
        with self._connect(dbname) as connection:
            clear = connection.execute(
                "SELECT error_job_id FROM interviews_answer WHERE id=%s",
                (answer_clear,),
            ).fetchone()[0]
            ambiguous = connection.execute(
                "SELECT error_job_id FROM interviews_answer WHERE id=%s",
                (answer_ambiguous,),
            ).fetchone()[0]
            self.assertEqual(str(clear), job_clear)
            self.assertIsNone(ambiguous)

    def test_queue_deadline_backfill_preserves_processing_deadline(self):
        dbname = self._new_db()
        result = self._run_on(
            dbname, "migrate", "interviews", "0007", "--noinput"
        )
        self.assertEqual(
            result.returncode, 0, (result.stdout or "") + (result.stderr or "")
        )

        user = str(uuid.uuid4())
        spec = str(uuid.uuid4())
        topic = str(uuid.uuid4())
        technology = str(uuid.uuid4())
        interview = str(uuid.uuid4())
        item = str(uuid.uuid4())
        answer = str(uuid.uuid4())
        job_old = str(uuid.uuid4())
        job_recent = str(uuid.uuid4())
        job_processing = str(uuid.uuid4())
        with self._connect(dbname) as connection:
            connection.execute(
                "INSERT INTO accounts_user "
                "(id,password,is_superuser,email,name,theme,is_active,is_staff,date_joined) "
                "VALUES (%s,'x',false,'queue@example.com','Old','system',true,false,now())",
                (user,),
            )
            connection.execute(
                "INSERT INTO catalog_specialization (id,slug,name) "
                "VALUES (%s,'backend','Backend')",
                (spec,),
            )
            connection.execute(
                "INSERT INTO catalog_technology (id,slug,name) "
                "VALUES (%s,'python','Python')",
                (technology,),
            )
            connection.execute(
                "INSERT INTO catalog_topic (id,slug,name,technology_id) "
                "VALUES (%s,'types','Types',%s)",
                (topic, technology),
            )
            connection.execute(
                "INSERT INTO interviews_interview "
                "(id,level,mode,state,question_count,clarifications_used,generation,"
                "created_at,owner_id,specialization_id) "
                "VALUES (%s,'junior','training','active',3,0,0,now(),%s,%s)",
                (interview, user, spec),
            )
            connection.execute(
                "INSERT INTO interviews_interviewitem "
                "(id,ordinal,snapshot,state,created_at,updated_at,interview_id,topic_id) "
                "VALUES (%s,1,'{}'::jsonb,'main_processing',now(),now(),%s,%s)",
                (item, interview, topic),
            )
            connection.execute(
                "INSERT INTO interviews_answer "
                "(id,kind,input_type,state,created_at,updated_at,item_id) "
                "VALUES (%s,'main','audio','transcribing',now(),now(),%s)",
                (answer, item),
            )
            rows = (
                (job_old, 1, "pending", "now() - interval '2 hours'", None),
                (job_recent, 2, "pending", "now() - interval '5 minutes'", None),
                (
                    job_processing,
                    3,
                    "processing",
                    "now() - interval '40 minutes'",
                    datetime(2030, 1, 1, tzinfo=dt_timezone.utc),
                ),
            )
            for job_id, attempt, state, created, deadline in rows:
                connection.execute(
                    "INSERT INTO interviews_job "
                    "(id,stage,attempt,state,generation,physical_attempts,"
                    "oauth_attempts,schema_retries,republish_count,error_code,"
                    "created_at,updated_at,answer_id,deadline) "
                    f"VALUES (%s,'transcription',%s,%s,0,0,0,0,0,'',"
                    f"{created},{created},%s,%s)",
                    (job_id, attempt, state, answer, deadline),
                )
            connection.commit()

        result = self._run_on(dbname, "migrate", "--noinput")
        self.assertEqual(
            result.returncode, 0, (result.stdout or "") + (result.stderr or "")
        )
        with self._connect(dbname) as connection:
            stored = {
                str(job_id): connection.execute(
                    "SELECT state, created_at, deadline, queue_deadline "
                    "FROM interviews_job WHERE id=%s",
                    (job_id,),
                ).fetchone()
                for job_id in (job_old, job_recent, job_processing)
            }

        for name in (job_old, job_recent):
            state, created_at, deadline, queue_deadline = stored[name]
            self.assertEqual(state, "pending")
            self.assertIsNone(deadline)
            self.assertEqual(
                queue_deadline - created_at, timedelta(hours=1)
            )

        state, created_at, deadline, queue_deadline = stored[job_processing]
        self.assertEqual(state, "processing")
        self.assertIsNone(queue_deadline)
        self.assertEqual(deadline.year, 2030)
        self.assertEqual(queue_deadline, None)

    def test_clear_unsupported_error_job_keeps_history_and_supported_links(self):
        dbname = self._new_db()
        self._migrate_old_interviews_schema(dbname)
        user = str(uuid.uuid4())
        spec = str(uuid.uuid4())
        topic = str(uuid.uuid4())
        technology = str(uuid.uuid4())
        interview = str(uuid.uuid4())
        stages = {
            "clarification_existing": "clarification",
            "clarification_unlinked": "clarification",
            "transcription": "transcription",
            "decision": "decision",
            "evaluation": "evaluation",
        }
        items = {name: str(uuid.uuid4()) for name in stages}
        answers = {name: str(uuid.uuid4()) for name in stages}
        jobs = {name: str(uuid.uuid4()) for name in stages}
        with self._connect(dbname) as connection:
            connection.execute(
                "INSERT INTO accounts_user "
                "(id,password,is_superuser,email,name,theme,is_active,is_staff,date_joined) "
                "VALUES (%s,'x',false,'stage@example.com','Old','system',true,false,now())",
                (user,),
            )
            connection.execute(
                "INSERT INTO catalog_specialization (id,slug,name) VALUES (%s,'backend','Backend')",
                (spec,),
            )
            connection.execute(
                "INSERT INTO catalog_technology (id,slug,name) VALUES (%s,'python','Python')",
                (technology,),
            )
            connection.execute(
                "INSERT INTO catalog_topic (id,slug,name,technology_id) "
                "VALUES (%s,'types','Types',%s)",
                (topic, technology),
            )
            connection.execute(
                "INSERT INTO interviews_interview "
                "(id,level,mode,state,question_count,clarifications_used,generation,"
                "created_at,owner_id,specialization_id) "
                "VALUES (%s,'junior','training','active',5,0,2,now(),%s,%s)",
                (interview, user, spec),
            )
            for ordinal, name in enumerate(stages, start=1):
                connection.execute(
                    "INSERT INTO interviews_interviewitem "
                    "(id,ordinal,snapshot,state,created_at,updated_at,interview_id,topic_id) "
                    "VALUES (%s,%s,'{}'::jsonb,'failed',now(),now(),%s,%s)",
                    (items[name], ordinal, interview, topic),
                )
                connection.execute(
                    "INSERT INTO interviews_answer "
                    "(id,kind,input_type,state,created_at,updated_at,item_id) "
                    "VALUES (%s,'main','text','failed',now(),now(),%s)",
                    (answers[name], items[name]),
                )
                connection.execute(
                    "INSERT INTO interviews_job "
                    "(id,stage,attempt,state,generation,error_code,created_at,updated_at,answer_id) "
                    "VALUES (%s,%s,1,'failed',2,'',now(),now(),%s)",
                    (jobs[name], stages[name], answers[name]),
                )
            # Ссылки, которые мог заполнить старый backfill.
            for name in ("clarification_existing", "decision", "evaluation"):
                connection.execute(
                    "UPDATE interviews_answer SET error_job_id=%s WHERE id=%s",
                    (jobs[name], answers[name]),
                )
            connection.commit()

        # Применяем 0003 отдельно: новый backfill не должен угадывать
        # неподдерживаемую стадию clarification.
        result = self._run_on(
            dbname, "migrate", "interviews", "0003", "--noinput"
        )
        self.assertEqual(
            result.returncode, 0, (result.stdout or "") + (result.stderr or "")
        )
        with self._connect(dbname) as connection:
            self.assertIsNone(
                connection.execute(
                    "SELECT error_job_id FROM interviews_answer WHERE id=%s",
                    (answers["clarification_unlinked"],),
                ).fetchone()[0]
            )
            self.assertEqual(
                str(
                    connection.execute(
                        "SELECT error_job_id FROM interviews_answer WHERE id=%s",
                        (answers["transcription"],),
                    ).fetchone()[0]
                ),
                jobs["transcription"],
            )

        # 0004 безопасна на БД, где 0003 уже применена.
        result = self._run_on(dbname, "migrate", "--noinput")
        self.assertEqual(
            result.returncode, 0, (result.stdout or "") + (result.stderr or "")
        )
        with self._connect(dbname) as connection:
            stored = {
                name: connection.execute(
                    "SELECT error_job_id FROM interviews_answer WHERE id=%s",
                    (answers[name],),
                ).fetchone()[0]
                for name in stages
            }
            self.assertIsNone(stored["clarification_existing"])
            self.assertIsNone(stored["clarification_unlinked"])
            for name in ("transcription", "decision", "evaluation"):
                self.assertEqual(str(stored[name]), jobs[name])
            self.assertEqual(
                connection.execute(
                    "SELECT count(*) FROM interviews_answer"
                ).fetchone()[0],
                len(stages),
            )
            self.assertEqual(
                connection.execute(
                    "SELECT count(*) FROM interviews_job"
                ).fetchone()[0],
                len(stages),
            )
            for name in stages:
                self.assertIsNotNone(
                    connection.execute(
                        "SELECT id FROM interviews_job WHERE id=%s",
                        (jobs[name],),
                    ).fetchone()
                )
