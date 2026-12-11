"""Регрессии порядка блокировок Answer → Job и области FOR UPDATE.

``cancel_pending_work_for_user`` и ``finish_interview`` должны блокировать
все Answer, связанные с активными Job, до самих Job. Job-запрос не должен
через JOIN неявно блокировать Answer: используется ``FOR UPDATE OF`` только
для таблицы Job.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading
import time

from django.db import connections, transaction
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import User
from apps.interviews.models import Answer, Interview, InterviewItem, Job
from apps.interviews.services import (
    cancel_pending_work_for_user,
    finish_interview,
    lock_user,
)
from tests.support import bootstrap, new_key


def make_pending_work_fixture():
    """Создаёт активный decision-Job и черновик уточнения у текущего item."""
    _catalog, email, _tokens, client, interview = bootstrap(
        mode="interview", question_count=2, questions=3
    )
    item = interview["items"][0]
    main = client.post(
        f"/api/v1/items/{item['id']}/answers",
        {"kind": "main", "text": "Основной ответ."},
        format="json",
        HTTP_IDEMPOTENCY_KEY=new_key(),
    ).json()
    submitted = client.post(
        f"/api/v1/answers/{main['id']}/submit",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )
    assert submitted.status_code == 202, submitted.content
    # Переводим item в состояние без processing, чтобы finish не был
    # заблокирован, но pending decision-Job и черновик оставались.
    InterviewItem.objects.filter(pk=item["id"]).update(
        state="awaiting_clarification", clarification="Уточните критерий."
    )
    clarification = client.post(
        f"/api/v1/items/{item['id']}/answers",
        {"kind": "clarification", "text": "Черновик уточнения."},
        format="json",
        HTTP_IDEMPOTENCY_KEY=new_key(),
    ).json()
    user = User.objects.get(email=email)
    job = Job.objects.get(answer_id=main["id"], stage="decision")
    return {
        "user_id": user.pk,
        "interview_id": interview["id"],
        "main_answer_id": main["id"],
        "clarification_answer_id": clarification["id"],
        "job_id": job.pk,
    }


def _answer_lock_queries(captured):
    return [
        (index, entry)
        for index, entry in enumerate(captured.captured_queries)
        if 'FROM "interviews_answer"' in entry["sql"]
        and "FOR UPDATE" in entry["sql"]
        and 'FROM "interviews_job"' not in entry["sql"]
    ]


def _job_lock_queries(captured):
    return [
        (index, entry)
        for index, entry in enumerate(captured.captured_queries)
        if 'FROM "interviews_job"' in entry["sql"]
        and 'FOR UPDATE OF "interviews_job"' in entry["sql"]
    ]


def _entry_contains_id(entry, resource_id) -> bool:
    """UUID может быть в params или инлайн-литералом без дефисов."""
    normalized = str(resource_id).replace("-", "").lower()
    if normalized in entry["sql"].replace("-", "").lower():
        return True
    return any(
        str(value).replace("-", "").lower() == normalized
        for value in entry.get("params", ())
    )


class LockQueryShapeTests(TestCase):
    """SQL-порядок и область блокировок при отмене работы."""

    def setUp(self):
        self.fixture = make_pending_work_fixture()

    def assert_answer_before_job(self, captured, expected_answer_ids):
        answer_queries = _answer_lock_queries(captured)
        self.assertEqual(
            len(answer_queries),
            1,
            [entry["sql"] for entry in captured.captured_queries],
        )
        answer_index, answer_entry = answer_queries[0]
        job_queries = _job_lock_queries(captured)
        self.assertEqual(
            len(job_queries),
            1,
            [entry["sql"] for entry in captured.captured_queries],
        )
        job_index, job_entry = job_queries[0]

        # Answer блокируются раньше Job и в стабильном порядке PK.
        self.assertLess(answer_index, job_index)
        self.assertIn(
            'ORDER BY "interviews_answer"."id" ASC', answer_entry["sql"]
        )
        # values_list("pk") нумерует ORDER BY как 1; это тот же PK.
        self.assertRegex(
            job_entry["sql"], r'ORDER BY (1|"interviews_job"\."id") ASC'
        )
        # Джойн в фильтре Job допустим, но блокируется только таблица Job.
        self.assertNotIn("JOIN", job_entry["sql"])
        self.assertNotIn("interviews_answer", job_entry["sql"])

        for answer_id in expected_answer_ids:
            self.assertTrue(
                _entry_contains_id(answer_entry, answer_id),
                (answer_id, answer_entry["sql"]),
            )
            self.assertTrue(
                _entry_contains_id(job_entry, answer_id),
                (answer_id, job_entry["sql"]),
            )

    def test_finish_locks_answers_before_jobs_and_only_jobs(self):
        user = User.objects.get(pk=self.fixture["user_id"])
        with CaptureQueriesContext(connections["default"]) as captured:
            finish_interview(user, self.fixture["interview_id"])

        self.assert_answer_before_job(
            captured,
            [
                self.fixture["main_answer_id"],
                self.fixture["clarification_answer_id"],
            ],
        )
        self.assertEqual(
            Job.objects.get(pk=self.fixture["job_id"]).state, "cancelled"
        )
        self.assertEqual(
            Answer.objects.get(
                pk=self.fixture["clarification_answer_id"]
            ).state,
            "cancelled",
        )

    def test_cancel_pending_work_locks_answers_before_jobs_and_only_jobs(self):
        with transaction.atomic():
            user = lock_user(self.fixture["user_id"])
            with CaptureQueriesContext(connections["default"]) as captured:
                cancel_pending_work_for_user(user, timezone.now())

        self.assert_answer_before_job(
            captured,
            [
                self.fixture["main_answer_id"],
                self.fixture["clarification_answer_id"],
            ],
        )
        self.assertEqual(
            Job.objects.get(pk=self.fixture["job_id"]).state, "cancelled"
        )
        self.assertEqual(
            Answer.objects.get(
                pk=self.fixture["clarification_answer_id"]
            ).state,
            "cancelled",
        )


class LockOrderConcurrencyTests(TransactionTestCase):
    """Удержание чужой транзакцией Answer не приводит к deadlock/hang."""

    reset_sequences = True

    def setUp(self):
        self.fixture = make_pending_work_fixture()

    def test_finish_waits_for_held_answer_instead_of_deadlocking(self):
        holder_locked_answer = threading.Event()
        finisher_started = threading.Event()
        fixture = self.fixture

        def hold_answer_then_job():
            try:
                with transaction.atomic():
                    with connections["default"].cursor() as cursor:
                        cursor.execute("SET LOCAL lock_timeout = '5s'")
                    Answer.objects.select_for_update().get(
                        pk=fixture["main_answer_id"]
                    )
                    holder_locked_answer.set()
                    self.assertTrue(finisher_started.wait(5))
                    # Даём finish дойти до блокировки Answer, затем берём Job.
                    time.sleep(0.5)
                    list(
                        Job.objects.select_for_update().filter(
                            pk=fixture["job_id"]
                        )
                    )
                return "holder-ok"
            finally:
                connections.close_all()

        def run_finish():
            try:
                self.assertTrue(holder_locked_answer.wait(5))
                finisher_started.set()
                user = User.objects.get(pk=fixture["user_id"])
                finish_interview(user, fixture["interview_id"])
                return "finish-ok"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            holder = pool.submit(hold_answer_then_job)
            finisher = pool.submit(run_finish)
            self.assertEqual(holder.result(timeout=20), "holder-ok")
            self.assertEqual(finisher.result(timeout=20), "finish-ok")

        self.assertEqual(
            Interview.objects.get(pk=fixture["interview_id"]).state,
            "cancelled",
        )
        self.assertEqual(
            Job.objects.get(pk=fixture["job_id"]).state, "cancelled"
        )
