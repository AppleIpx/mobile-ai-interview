"""State machine интервью, восстановление сессии и запрет недопустимых переходов."""

from __future__ import annotations

import uuid
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Consent
from apps.evaluation.models import Evaluation
from apps.evaluation.scoring import validate_payload
from apps.interviews.models import (
    Answer,
    AnswerState,
    Interview,
    InterviewItem,
    InterviewState,
    ItemState,
    Job,
    JobState,
)
from tests.support import (
    CONSENT_VERSION,
    accept_consent,
    create_interview,
    login_user,
    make_catalog,
    new_key,
    register_user,
)


class InterviewFlowTests(TestCase):
    def setUp(self):
        self.catalog = make_catalog(questions=5)
        self.client = APIClient()
        self.email, _ = register_user(self.client)
        tokens = login_user(self.client, self.email)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        accept_consent(self.client)

    def make(self, mode="training", count=1):
        response = create_interview(
            self.client, self.catalog, mode=mode, question_count=count
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def answer(self, item_id, text="Ответ.", kind="main"):
        response = self.client.post(
            f"/api/v1/items/{item_id}/answers",
            {"kind": kind, "text": text},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def submit(self, answer_id):
        return self.client.post(
            f"/api/v1/answers/{answer_id}/submit",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )

    def skip(self, item_id):
        return self.client.post(
            f"/api/v1/items/{item_id}/skip",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )

    def finish(self, interview_id):
        return self.client.post(
            f"/api/v1/interviews/{interview_id}/finish",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )

    def add_evaluation(self, item_id, levels=(2, 1, 0, 1)):
        payload = {
            "criteria": [
                {"id": criterion_id, "level": level, "evidence": "evidence"}
                for criterion_id, level in zip(
                    ("correctness", "completeness", "principles", "terminology"),
                    levels,
                )
            ]
        }
        normalized = validate_payload(payload)
        Evaluation.objects.update_or_create(
            item_id=item_id,
            defaults={
                "score": normalized["score"],
                "status": "completed",
                "raw": normalized,
            },
        )
        InterviewItem.objects.filter(pk=item_id).update(state=ItemState.EVALUATED)
        return normalized

    def test_active_recovery_returns_full_snapshot(self):
        interview = self.make(count=2)
        response = self.client.get("/api/v1/interviews/active")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["id"], interview["id"])
        self.assertEqual(body["state"], "active")
        self.assertIsNone(body["summary"])
        self.assertEqual(len(body["items"]), 2)
        self.assertEqual([item["ordinal"] for item in body["items"]], [1, 2])
        self.assertTrue(all(item["question"] for item in body["items"]))
        self.assertEqual(body["topic_ids"], [str(self.catalog.topic.pk)])
        self.assertEqual(len({item["question"] for item in body["items"]}), 2)

    def test_creation_rejects_insufficient_and_second_active(self):
        too_many = create_interview(
            self.client, self.catalog, question_count=6
        )
        self.assertEqual(too_many.status_code, 409)
        self.assertEqual(
            too_many.json()["error"]["code"], "STATE_CONFLICT"
        )

        interview = self.make()
        second = create_interview(self.client, self.catalog)
        self.assertEqual(second.status_code, 409)
        self.assertEqual(
            second.json()["error"]["code"], "ACTIVE_INTERVIEW"
        )
        self.assertTrue(
            Interview.objects.filter(pk=interview["id"], state="active").exists()
        )

    def test_text_answer_patch_submit_training(self):
        interview = self.make()
        item_id = interview["items"][0]["id"]
        answer = self.answer(item_id, "Индекс ускоряет поиск.")
        self.assertEqual(answer["state"], "transcript_ready")
        self.assertEqual(answer["input_type"], "text")

        patched = self.client.patch(
            f"/api/v1/answers/{answer['id']}",
            {"text": "Индекс ускоряет поиск, но занимает место."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(patched.status_code, 200)
        self.assertIn("место", patched.json()["transcript"])

        submitted = self.submit(answer["id"])
        self.assertEqual(submitted.status_code, 202)
        self.assertEqual(submitted.json()["item_state"], "evaluation_pending")
        self.assertEqual(submitted.json()["answer"]["state"], "submitted")

        self.assertEqual(self.submit(answer["id"]).status_code, 409)
        self.assertEqual(
            self.client.patch(
                f"/api/v1/answers/{answer['id']}",
                {"text": "Правка после submit."},
                format="json",
                HTTP_IDEMPOTENCY_KEY=new_key(),
            ).status_code,
            409,
        )
        self.assertEqual(self.finish(interview["id"]).status_code, 409)
        self.assertEqual(Answer.objects.filter(item_id=item_id).count(), 1)

    def test_interview_mode_decision_pending_blocks_finish(self):
        interview = self.make(mode="interview")
        item_id = interview["items"][0]["id"]
        answer = self.answer(item_id)
        submitted = self.submit(answer["id"])
        self.assertEqual(submitted.status_code, 202)
        self.assertEqual(submitted.json()["item_state"], "decision_pending")

        self.assertEqual(self.finish(interview["id"]).status_code, 409)
        self.assertEqual(self.skip(item_id).status_code, 409)
        another = self.client.post(
            f"/api/v1/items/{item_id}/answers",
            {"kind": "main", "text": "Второй основной."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(another.status_code, 409)

    def test_clarification_skip_refuses_draft_and_schedules_evaluation(self):
        interview = self.make(mode="interview")
        item_id = interview["items"][0]["id"]
        main = self.answer(item_id, "Основной ответ.")
        self.assertEqual(self.submit(main["id"]).status_code, 202)

        InterviewItem.objects.filter(pk=item_id).update(
            state=ItemState.AWAITING_CLARIFICATION,
            clarification="Что именно вы имеете в виду?",
        )
        Interview.objects.filter(pk=interview["id"]).update(clarifications_used=1)

        clarification = self.answer(
            item_id, "Черновик уточнения.", kind="clarification"
        )
        skipped = self.skip(item_id)
        self.assertEqual(skipped.status_code, 200)
        body = skipped.json()
        self.assertEqual(body["items"][0]["state"], "evaluation_pending")
        self.assertEqual(
            body["items"][0]["clarification_answer"]["state"], "cancelled"
        )
        self.assertEqual(
            body["items"][0]["main_answer"]["state"], "submitted"
        )
        self.assertEqual(body["clarifications_used"], 1)
        self.assertTrue(
            Job.objects.filter(
                answer_id=main["id"], stage="evaluation", state="pending"
            ).exists()
        )

        self.add_evaluation(item_id)
        finished = self.finish(interview["id"])
        self.assertEqual(finished.status_code, 200)
        self.assertEqual(finished.json()["state"], "completed")
        self.assertIsNotNone(finished.json()["items"][0]["evaluation"])

    def test_skip_main_and_last_skip_cancels(self):
        interview = self.make()
        skipped = self.skip(interview["items"][0]["id"])
        self.assertEqual(skipped.status_code, 200)
        body = skipped.json()
        self.assertEqual(body["state"], "cancelled")
        self.assertEqual(body["items"][0]["state"], "skipped")
        summary = body["summary"]
        self.assertEqual(summary["evaluated_count"], 0)
        self.assertEqual(summary["skipped_count"], 1)
        self.assertEqual(summary["failed_count"], 0)
        self.assertEqual(summary["unanswered_count"], 0)
        self.assertEqual(summary["max_score"], 0)
        self.assertIsNone(summary["percentage"])

        repeat = self.finish(interview["id"])
        self.assertEqual(repeat.status_code, 200)
        self.assertEqual(repeat.json()["state"], "cancelled")
        self.assertEqual(
            repeat.json()["completed_at"], body["completed_at"]
        )

    def test_evaluation_hidden_in_active_interview_and_shown_after_finish(self):
        interview = self.make(mode="interview")
        item_id = interview["items"][0]["id"]
        answer = self.answer(item_id)
        self.submit(answer["id"])
        self.add_evaluation(item_id)

        active = self.client.get(f"/api/v1/interviews/{interview['id']}").json()
        self.assertEqual(active["state"], "active")
        self.assertIsNone(active["items"][0]["evaluation"])

        finished = self.finish(interview["id"])
        self.assertEqual(finished.status_code, 200)
        body = finished.json()
        self.assertEqual(body["state"], "completed")
        self.assertIsNotNone(body["items"][0]["evaluation"])
        self.assertEqual(body["summary"]["score"], 60)
        self.assertEqual(body["summary"]["max_score"], 100)
        self.assertEqual(body["summary"]["percentage"], 60.0)
        self.assertEqual(body["summary"]["evaluated_count"], 1)

    def test_training_evaluation_visible_while_active(self):
        interview = self.make()
        item_id = interview["items"][0]["id"]
        answer = self.answer(item_id)
        self.submit(answer["id"])
        self.add_evaluation(item_id)
        active = self.client.get("/api/v1/interviews/active").json()
        self.assertEqual(active["state"], "active")
        self.assertIsNotNone(active["items"][0]["evaluation"])

    def test_retry_failed_answer_restores_stage(self):
        interview = self.make()
        item_id = interview["items"][0]["id"]
        answer = self.answer(item_id)
        self.submit(answer["id"])

        Answer.objects.filter(pk=answer["id"]).update(state=AnswerState.FAILED)
        InterviewItem.objects.filter(pk=item_id).update(state=ItemState.FAILED)
        failed_job = Job.objects.filter(answer_id=answer["id"]).first()
        Job.objects.filter(pk=failed_job.pk).update(state=JobState.FAILED)
        Answer.objects.filter(pk=answer["id"]).update(error_job=failed_job)

        retried = self.client.post(
            f"/api/v1/answers/{answer['id']}/retry",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(retried.status_code, 202)
        self.assertEqual(retried.json()["item_state"], "evaluation_pending")
        self.assertEqual(retried.json()["answer"]["state"], "submitted")
        stored = Answer.objects.get(pk=answer["id"])
        self.assertIsNone(stored.error_job)
        self.assertIsNone(stored.error)

        again = self.client.post(
            f"/api/v1/answers/{answer['id']}/retry",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(again.status_code, 409)

    def test_invalid_inputs_and_transitions(self):
        interview = self.make()
        item_id = interview["items"][0]["id"]

        clarification = self.client.post(
            f"/api/v1/items/{item_id}/answers",
            {"kind": "clarification", "text": "Нельзя без уточнения."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(clarification.status_code, 409)

        empty = self.client.post(
            f"/api/v1/items/{item_id}/answers",
            {"kind": "main", "text": ""},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(empty.status_code, 400)

        too_long = self.client.post(
            f"/api/v1/items/{item_id}/answers",
            {"kind": "main", "text": "x" * 8001},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(too_long.status_code, 400)

        missing = self.client.post(
            f"/api/v1/items/{uuid.uuid4()}/answers",
            {"kind": "main", "text": "Нет такого item."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["error"]["code"], "NOT_FOUND")

        self.assertEqual(
            self.client.post(
                f"/api/v1/answers/{uuid.uuid4()}/submit",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY=new_key(),
            ).status_code,
            404,
        )
        self.assertEqual(
            self.finish(str(uuid.uuid4())).status_code, 404
        )

    def test_duplicate_topic_ids_rejected(self):
        response = self.client.post(
            "/api/v1/interviews",
            {
                "mode": "training",
                "specialization_id": str(self.catalog.specialization.pk),
                "level": "junior",
                "topic_ids": [
                    str(self.catalog.topic.pk),
                    str(self.catalog.topic.pk),
                ],
                "question_count": 1,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(response.status_code, 400)

    def test_summary_counts_mixed_evaluated_and_skipped(self):
        interview = self.make(count=2)
        first, second = interview["items"]
        answer = self.answer(first["id"])
        self.submit(answer["id"])
        self.add_evaluation(first["id"], levels=(2, 2, 2, 2))

        self.assertEqual(self.skip(second["id"]).status_code, 200)
        finished = self.finish(interview["id"])
        self.assertEqual(finished.status_code, 200)
        body = finished.json()
        self.assertEqual(body["state"], "completed")
        summary = body["summary"]
        self.assertEqual(summary["score"], 100)
        self.assertEqual(summary["max_score"], 100)
        self.assertEqual(summary["percentage"], 100.0)
        self.assertEqual(summary["evaluated_count"], 1)
        self.assertEqual(summary["skipped_count"], 1)
        self.assertEqual(summary["failed_count"], 0)
        self.assertEqual(summary["unanswered_count"], 0)

        repeat = self.finish(interview["id"])
        self.assertEqual(repeat.status_code, 200)
        self.assertEqual(repeat.json()["state"], "completed")
        self.assertEqual(repeat.json()["completed_at"], body["completed_at"])

    def test_submit_without_current_consent_is_403(self):
        client = APIClient()
        email, _ = register_user(client)
        tokens = login_user(client, email)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        interview = create_interview(client, self.catalog).json()
        item_id = interview["items"][0]["id"]
        answer = client.post(
            f"/api/v1/items/{item_id}/answers",
            {"kind": "main", "text": "Ответ без согласия."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        ).json()
        response = client.post(
            f"/api/v1/answers/{answer['id']}/submit",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(response.status_code, 403)
        body = response.json()
        self.assertEqual(body["error"]["code"], "CONSENT_REQUIRED")
        self.assertEqual(
            body["error"]["details"]["consent_version"], CONSENT_VERSION
        )

    def test_list_pagination_cursor(self):
        for _ in range(3):
            interview = self.make()
            self.assertEqual(
                self.skip(interview["items"][0]["id"]).status_code, 200
            )

        first = self.client.get("/api/v1/interviews?limit=1").json()
        self.assertEqual(len(first["items"]), 1)
        self.assertIsNotNone(first["next_cursor"])
        second = self.client.get(
            f"/api/v1/interviews?limit=1&cursor={first['next_cursor']}"
        ).json()
        self.assertEqual(len(second["items"]), 1)
        self.assertNotEqual(first["items"][0]["id"], second["items"][0]["id"])

        invalid = self.client.get("/api/v1/interviews?limit=0")
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(
            invalid.json()["error"]["code"], "INVALID_INPUT"
        )
        bad_cursor = self.client.get("/api/v1/interviews?cursor=not-base64")
        self.assertEqual(bad_cursor.status_code, 400)
        self.assertEqual(
            bad_cursor.json()["error"]["code"], "INVALID_INPUT"
        )

    def test_finish_cancels_drafts_and_closes(self):
        interview = self.make(count=2)
        item_id = interview["items"][0]["id"]
        answer = self.answer(item_id)
        finished = self.finish(interview["id"])
        self.assertEqual(finished.status_code, 200)
        body = finished.json()
        self.assertEqual(body["state"], "cancelled")
        self.assertEqual(body["items"][0]["main_answer"]["state"], "cancelled")
        self.assertEqual(
            Answer.objects.get(pk=answer["id"]).state, AnswerState.CANCELLED
        )
        self.assertIsNotNone(body["completed_at"])

    def _mark_failed(self, answer_id, item_id):
        Answer.objects.filter(pk=answer_id).update(state=AnswerState.FAILED)
        InterviewItem.objects.filter(pk=item_id).update(state=ItemState.FAILED)
        job = Job.objects.filter(answer_id=answer_id).first()
        Job.objects.filter(pk=job.pk).update(state=JobState.FAILED)
        Answer.objects.filter(pk=answer_id).update(error_job=job)
        return job

    def test_retry_without_current_consent_is_403(self):
        interview = self.make()
        item_id = interview["items"][0]["id"]
        answer = self.answer(item_id)
        self.submit(answer["id"])
        job = self._mark_failed(answer["id"], item_id)
        Consent.objects.filter(user__email=self.email).delete()

        response = self.client.post(
            f"/api/v1/answers/{answer['id']}/retry",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"]["code"], "CONSENT_REQUIRED")
        self.assertEqual(
            Job.objects.filter(answer_id=answer["id"]).count(), 1
        )
        self.assertEqual(
            Answer.objects.get(pk=answer["id"]).error_job_id, job.pk
        )

    def test_retry_uses_current_error_job_not_latest_attempt(self):
        interview = self.make(mode="interview")
        item_id = interview["items"][0]["id"]
        answer = self.answer(item_id)
        self.submit(answer["id"])
        decision_job = Job.objects.get(answer_id=answer["id"], stage="decision")
        Job.objects.filter(pk=decision_job.pk).update(state=JobState.FAILED)

        # Старая ошибка другой стадии с большим attempt не должна выбираться.
        old_eval = Job.objects.create(
            answer_id=answer["id"],
            stage="evaluation",
            attempt=2,
            state=JobState.FAILED,
            generation=Interview.objects.get(pk=interview["id"]).generation,
        )
        Answer.objects.filter(pk=answer["id"]).update(
            state=AnswerState.FAILED, error_job=decision_job
        )
        InterviewItem.objects.filter(pk=item_id).update(state=ItemState.FAILED)

        retried = self.client.post(
            f"/api/v1/answers/{answer['id']}/retry",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(retried.status_code, 202, retried.content)
        self.assertEqual(retried.json()["item_state"], "decision_pending")
        self.assertFalse(
            Job.objects.filter(answer_id=answer["id"], stage="evaluation")
            .exclude(pk=old_eval.pk)
            .exists()
        )
        self.assertTrue(
            Job.objects.filter(
                answer_id=answer["id"], stage="decision", attempt=2
            ).exists()
        )

    def test_clarification_refusal_without_draft_is_idempotent(self):
        interview = self.make(mode="interview")
        item_id = interview["items"][0]["id"]
        main = self.answer(item_id, "Основной ответ.")
        self.submit(main["id"])
        InterviewItem.objects.filter(pk=item_id).update(
            state=ItemState.AWAITING_CLARIFICATION,
            clarification="Уточните критерий.",
        )
        Interview.objects.filter(pk=interview["id"]).update(clarifications_used=1)

        key = new_key()
        first = self.client.post(
            f"/api/v1/items/{item_id}/skip",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(first.status_code, 200, first.content)
        body = first.json()
        self.assertEqual(body["items"][0]["state"], "evaluation_pending")
        self.assertIsNone(body["items"][0]["clarification_answer"])
        self.assertEqual(body["items"][0]["main_answer"]["state"], "submitted")
        self.assertEqual(body["clarifications_used"], 1)
        self.assertIsNotNone(
            InterviewItem.objects.get(pk=item_id).clarification_declined_at
        )
        self.assertEqual(
            Job.objects.filter(
                answer_id=main["id"], stage="evaluation", state="pending"
            ).count(),
            1,
        )

        replay = self.client.post(
            f"/api/v1/items/{item_id}/skip",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json(), body)
        self.assertEqual(
            Job.objects.filter(answer_id=main["id"], stage="evaluation").count(),
            1,
        )
        self.assertEqual(
            Interview.objects.get(pk=interview["id"]).clarifications_used, 1
        )

    def test_clarification_refusal_without_consent_is_403(self):
        interview = self.make(mode="interview")
        item_id = interview["items"][0]["id"]
        main = self.answer(item_id)
        self.submit(main["id"])
        InterviewItem.objects.filter(pk=item_id).update(
            state=ItemState.AWAITING_CLARIFICATION
        )
        Consent.objects.filter(user__email=self.email).delete()
        response = self.skip(item_id)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"]["code"], "CONSENT_REQUIRED")
        self.assertEqual(
            InterviewItem.objects.get(pk=item_id).state,
            ItemState.AWAITING_CLARIFICATION,
        )

    def test_partial_after_failed_item(self):
        interview = self.make(count=2)
        first, second = interview["items"]
        answer = self.answer(first["id"])
        self.submit(answer["id"])
        self.add_evaluation(first["id"])
        second_answer = self.answer(second["id"])
        self.submit(second_answer["id"])
        self._mark_failed(second_answer["id"], second["id"])
        finished = self.finish(interview["id"])
        self.assertEqual(finished.status_code, 200)
        body = finished.json()
        self.assertEqual(body["state"], "partial")
        self.assertEqual(body["items"][0]["evaluation"]["score"], 60)
        self.assertEqual(body["summary"]["evaluated_count"], 1)
        self.assertEqual(body["summary"]["failed_count"], 1)

    def test_audio_transcript_can_be_patched_but_not_non_current_item(self):
        interview = self.make(count=2)
        first, second = interview["items"]
        audio = Answer.objects.create(
            item_id=first["id"],
            kind="main",
            input_type="audio",
            state=AnswerState.TRANSCRIPT_READY,
            transcript="Черновой транскрипт.",
        )
        patched = self.client.patch(
            f"/api/v1/answers/{audio.pk}",
            {"text": "Исправленный транскрипт термина."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(patched.status_code, 200, patched.content)
        self.assertEqual(patched.json()["input_type"], "audio")
        self.assertIn("термина", patched.json()["transcript"])

        other = Answer.objects.create(
            item_id=second["id"],
            kind="main",
            input_type="text",
            state=AnswerState.TRANSCRIPT_READY,
            transcript="Не текущий вопрос.",
        )
        rejected = self.client.patch(
            f"/api/v1/answers/{other.pk}",
            {"text": "Нельзя."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(rejected.status_code, 409)


class RetryConsentAndAmbiguityTests(TestCase):
    """Согласие нужно только LLM-стадиям; неоднозначную ошибку не угадываем."""

    def setUp(self):
        self.catalog = make_catalog(questions=5)
        self.client = APIClient()
        self.email, _ = register_user(self.client)
        tokens = login_user(self.client, self.email)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        accept_consent(self.client)

    def make(self, mode="training", count=1):
        response = create_interview(
            self.client, self.catalog, mode=mode, question_count=count
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def answer(self, item_id, text="Ответ.", kind="main"):
        response = self.client.post(
            f"/api/v1/items/{item_id}/answers",
            {"kind": kind, "text": text},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def submit(self, answer_id):
        return self.client.post(
            f"/api/v1/answers/{answer_id}/submit",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )

    def finish(self, interview_id):
        return self.client.post(
            f"/api/v1/interviews/{interview_id}/finish",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )

    def test_transcription_retry_does_not_require_consent(self):
        interview = self.make()
        item_id = interview["items"][0]["id"]
        # P4: повтор требует реально сохранённый приватный файл, иначе
        # корректно возвращается AUDIO_UNAVAILABLE.
        root = Path(settings.PRIVATE_MEDIA_ROOT)
        root.mkdir(parents=True, exist_ok=True)
        audio_name = uuid.uuid4().hex + ".audio"
        audio_file = root / audio_name
        audio_file.write_bytes(b"stored-audio")
        self.addCleanup(lambda: audio_file.unlink(missing_ok=True))
        job = Job.objects.create(
            answer=Answer.objects.create(
                item_id=item_id,
                kind="main",
                input_type="audio",
                state=AnswerState.FAILED,
                audio_path=audio_name,
            ),
            stage="transcription",
            attempt=1,
            state=JobState.FAILED,
            generation=Interview.objects.get(pk=interview["id"]).generation,
        )
        Answer.objects.filter(item_id=item_id).update(error_job=job)
        InterviewItem.objects.filter(pk=item_id).update(state=ItemState.FAILED)
        Consent.objects.filter(user__email=self.email).delete()

        response = self.client.post(
            f"/api/v1/answers/{job.answer_id}/retry",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(response.status_code, 202, response.content)
        self.assertEqual(response.json()["item_state"], "main_processing")
        self.assertEqual(response.json()["answer"]["state"], "transcribing")

    def test_retry_requires_item_failed(self):
        interview = self.make()
        item_id = interview["items"][0]["id"]
        answer = self.answer(item_id)
        self.submit(answer["id"])
        failed_job = Job.objects.get(answer_id=answer["id"])
        Job.objects.filter(pk=failed_job.pk).update(state=JobState.FAILED)
        Answer.objects.filter(pk=answer["id"]).update(
            state=AnswerState.FAILED, error_job=failed_job
        )
        # item остаётся decision_pending/evaluation_pending, не failed.
        response = self.client.post(
            f"/api/v1/answers/{answer['id']}/retry",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "STATE_CONFLICT")

    def test_ambiguous_failed_job_is_not_guessed_and_finish_works(self):
        interview = self.make()
        item_id = interview["items"][0]["id"]
        answer = self.answer(item_id)
        self.submit(answer["id"])
        Job.objects.filter(answer_id=answer["id"]).update(state=JobState.FAILED)
        Answer.objects.filter(pk=answer["id"]).update(
            state=AnswerState.FAILED, error_job=None
        )
        InterviewItem.objects.filter(pk=item_id).update(state=ItemState.FAILED)

        retried = self.client.post(
            f"/api/v1/answers/{answer['id']}/retry",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(retried.status_code, 409)
        finished = self.finish(interview["id"])
        self.assertEqual(finished.status_code, 200)
        self.assertIn(finished.json()["state"], ("cancelled", "partial"))

    def test_historical_clarification_retry_is_409_without_changes(self):
        interview = self.make(mode="interview")
        item_id = interview["items"][0]["id"]
        answer = self.answer(item_id)
        job = Job.objects.create(
            answer_id=answer["id"],
            stage="clarification",
            attempt=1,
            state=JobState.FAILED,
            generation=Interview.objects.get(pk=interview["id"]).generation,
        )
        Answer.objects.filter(pk=answer["id"]).update(
            state=AnswerState.FAILED, error_job=job
        )
        InterviewItem.objects.filter(pk=item_id).update(state=ItemState.FAILED)
        # Неподдерживаемая стадия должна давать 409 до проверки согласия.
        Consent.objects.filter(user__email=self.email).delete()
        jobs_before = Job.objects.filter(answer_id=answer["id"]).count()

        retried = self.client.post(
            f"/api/v1/answers/{answer['id']}/retry",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        self.assertEqual(retried.status_code, 409)
        self.assertEqual(retried.json()["error"]["code"], "STATE_CONFLICT")
        self.assertEqual(
            Job.objects.filter(answer_id=answer["id"]).count(), jobs_before
        )
        stored_answer = Answer.objects.get(pk=answer["id"])
        self.assertEqual(stored_answer.state, AnswerState.FAILED)
        self.assertEqual(stored_answer.error_job_id, job.pk)
        self.assertEqual(
            InterviewItem.objects.get(pk=item_id).state, ItemState.FAILED
        )
        self.assertEqual(
            Interview.objects.get(pk=interview["id"]).generation,
            job.generation,
        )

        # finish для исторического failed-интервью продолжает работать.
        finished = self.finish(interview["id"])
        self.assertEqual(finished.status_code, 200)
        self.assertIn(finished.json()["state"], ("cancelled", "partial"))
