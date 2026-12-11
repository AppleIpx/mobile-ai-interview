"""P5: строгие схемы decision/evaluation и snapshot-рубрика."""

from __future__ import annotations

import json

from django.test import SimpleTestCase

from apps.evaluation.llm.errors import LLMSchemaError
from apps.evaluation.llm.schemas import (
    decision_response_schema,
    evaluation_response_schema,
    extract_json_object,
    validate_decision_payload,
    validate_evaluation_payload,
    validate_snapshot_rubric,
)
from tests.p5_support import decision_payload, evaluation_payload, p5_rubric


class JsonExtractionTests(SimpleTestCase):
    def test_plain_and_fenced_json(self):
        self.assertEqual(extract_json_object('{"a": 1}'), {"a": 1})
        self.assertEqual(
            extract_json_object('```json\n{"a": 1}\n```'), {"a": 1}
        )

    def test_invalid_json_and_non_object_rejected(self):
        for value in ("not json", "[1, 2]", "null", ""):
            with self.subTest(value=value):
                with self.assertRaises(LLMSchemaError):
                    extract_json_object(value)


class DecisionValidationTests(SimpleTestCase):
    def test_valid_clarification(self):
        payload = decision_payload(
            need=True,
            criterion_id="correctness",
            uncertainty="Неясно, что именно Optimize",
            question="Что вы имеете в виду под оптимизацией?",
        )
        result = validate_decision_payload(payload)
        self.assertTrue(result["need_clarification"])
        self.assertEqual(result["criterion_id"], "correctness")
        self.assertIsNone(result["evaluation"])

    def test_valid_no_clarification_with_evaluation(self):
        payload = decision_payload(evaluation=evaluation_payload((2, 2, 1, 0)))
        result = validate_decision_payload(payload)
        self.assertFalse(result["need_clarification"])
        self.assertIsNone(result["criterion_id"])
        self.assertIsNone(result["question"])
        self.assertEqual(result["evaluation"]["score"], 80)

    def test_need_clarification_must_be_bool(self):
        for value in ("true", 1, 1.0, None):
            with self.subTest(value=value):
                payload = decision_payload()
                payload["need_clarification"] = value
                with self.assertRaises(LLMSchemaError):
                    validate_decision_payload(payload)

    def test_missing_required_and_extra_fields(self):
        payload = decision_payload()
        payload.pop("need_clarification")
        with self.assertRaises(LLMSchemaError):
            validate_decision_payload(payload)
        payload = decision_payload()
        payload["score"] = 100
        with self.assertRaises(LLMSchemaError):
            validate_decision_payload(payload)

    def test_criterion_outside_rubric_rejected(self):
        payload = decision_payload(
            need=True,
            criterion_id="unknown",
            uncertainty="Неясно",
            question="Что именно неясно?",
        )
        with self.assertRaises(LLMSchemaError):
            validate_decision_payload(payload)

    def test_empty_uncertainty_rejected(self):
        payload = decision_payload(
            need=True,
            criterion_id="correctness",
            uncertainty="   ",
            question="Что именно неясно?",
        )
        with self.assertRaises(LLMSchemaError):
            validate_decision_payload(payload)

    def test_question_must_be_one_sentence_question(self):
        cases = [
            "Не вопрос",
            "Тезис. Что именно?",
            "Тезис! Что именно?",
            "Первый вопрос? Второй?",
            "Вопрос?\nвторая строка",
            "?",
            "Вопрос " + "?" * 2,
            "Вопрос без знака",
            "x" * 301 + "?",
        ]
        for question in cases:
            with self.subTest(question=question):
                payload = decision_payload(
                    need=True,
                    criterion_id="correctness",
                    uncertainty="Неясно",
                    question=question,
                )
                with self.assertRaises(LLMSchemaError):
                    validate_decision_payload(payload)

    def test_valid_question_examples(self):
        for question in (
            "Что такое HTTP 1.1?",
            "Что вы имеете в виду под оптимизацией?",
            "Что именно вы имели в виду, т.е. как это работает?",
        ):
            with self.subTest(question=question):
                payload = decision_payload(
                    need=True,
                    criterion_id="correctness",
                    uncertainty="Неясно",
                    question=question,
                )
                result = validate_decision_payload(payload)
                self.assertEqual(result["question"], question)

    def test_false_requires_null_criterion_and_question(self):
        for criterion, question in (
            ("correctness", None),
            (None, "Что?"),
            ("", "Что?"),
        ):
            with self.subTest(criterion=criterion, question=question):
                payload = decision_payload(
                    criterion_id=criterion, question=question
                )
                with self.assertRaises(LLMSchemaError):
                    validate_decision_payload(payload)

    def test_invalid_attached_evaluation_rejected(self):
        bad = evaluation_payload((2, 1, 0, 1))
        bad["score"] = 100
        payload = decision_payload(evaluation=bad)
        with self.assertRaises(LLMSchemaError):
            validate_decision_payload(payload)


class EvaluationSchemaTests(SimpleTestCase):
    def test_score_and_points_from_model_rejected(self):
        for field, value in (("score", 100), ("points", 40)):
            with self.subTest(field=field):
                payload = evaluation_payload()
                payload[field] = value
                with self.assertRaises(LLMSchemaError):
                    validate_evaluation_payload(payload)

    def test_model_cannot_set_reference(self):
        payload = evaluation_payload()
        payload["reference_answer"] = "модель не задаёт эталон"
        with self.assertRaises(LLMSchemaError):
            validate_evaluation_payload(payload)

    def test_contract_limits(self):
        cases = []
        payload = evaluation_payload()
        payload["criteria"][0]["evidence"] = "x" * 1001
        cases.append(payload)
        payload = evaluation_payload()
        payload["errors"] = [{"issue": "i", "explanation": "x" * 1501}]
        cases.append(payload)
        payload = evaluation_payload()
        payload["strengths"] = ["x" * 501]
        cases.append(payload)
        payload = evaluation_payload()
        payload["recommendations"] = ["r"] * 11
        cases.append(payload)
        for payload in cases:
            with self.assertRaises(LLMSchemaError):
                validate_evaluation_payload(payload)

    def test_levels_and_ids(self):
        for level in (True, 1.5, "1", 3, -1, None):
            with self.subTest(level=level):
                with self.assertRaises(LLMSchemaError):
                    validate_evaluation_payload(evaluation_payload((2, 1, 0, level)))
        wrong_ids = ("correctness", "correctness", "principles", "terminology")
        with self.assertRaises(LLMSchemaError):
            validate_evaluation_payload(evaluation_payload(ids=wrong_ids))


class RubricValidationTests(SimpleTestCase):
    def test_valid_rubric(self):
        validate_snapshot_rubric(p5_rubric())

    def test_wrong_criteria_count(self):
        rubric = p5_rubric()
        rubric["criteria"] = rubric["criteria"][:3]
        with self.assertRaises(LLMSchemaError):
            validate_snapshot_rubric(rubric)

    def test_wrong_weights(self):
        rubric = p5_rubric()
        rubric["criteria"][0]["weight"] = 50
        with self.assertRaises(LLMSchemaError):
            validate_snapshot_rubric(rubric)

    def test_duplicate_or_unknown_criterion(self):
        rubric = p5_rubric()
        rubric["criteria"][1]["id"] = "correctness"
        with self.assertRaises(LLMSchemaError):
            validate_snapshot_rubric(rubric)
        rubric = p5_rubric()
        rubric["criteria"][0]["id"] = "unknown"
        with self.assertRaises(LLMSchemaError):
            validate_snapshot_rubric(rubric)

    def test_max_score_must_be_100(self):
        rubric = p5_rubric()
        rubric["max_score"] = 90
        with self.assertRaises(LLMSchemaError):
            validate_snapshot_rubric(rubric)

    def test_non_dict_rubric(self):
        for value in (None, [], "rubric"):
            with self.subTest(value=value):
                with self.assertRaises(LLMSchemaError):
                    validate_snapshot_rubric(value)


class ResponseSchemaTests(SimpleTestCase):
    def _walk(self, node):
        if isinstance(node, dict):
            yield node
            for value in node.values():
                yield from self._walk(value)
        elif isinstance(node, list):
            for value in node:
                yield from self._walk(value)

    def test_no_refs_and_flat_objects(self):
        for builder in (decision_response_schema, evaluation_response_schema):
            schema = builder()
            text = json.dumps(schema)
            self.assertNotIn("$ref", text)
            self.assertNotIn("$defs", text)
            for node in self._walk(schema):
                self.assertNotIn("$ref", node)
                self.assertNotIn("$defs", node)

    def test_evaluation_schema_forbids_extra_and_score(self):
        schema = evaluation_response_schema()
        self.assertFalse(schema["additionalProperties"])
        props = schema["properties"]
        self.assertNotIn("score", props)
        self.assertNotIn("points", props)
        self.assertNotIn("reference_answer", props)
        self.assertEqual(props["criteria"]["minItems"], 4)
        self.assertEqual(props["criteria"]["maxItems"], 4)
        self.assertEqual(
            props["criteria"]["items"]["properties"]["id"]["enum"],
            ["correctness", "completeness", "principles", "terminology"],
        )

    def test_decision_schema_requires_contract_fields(self):
        schema = decision_response_schema()
        self.assertEqual(
            set(schema["required"]),
            {"need_clarification", "criterion_id", "uncertainty", "question"},
        )
        self.assertEqual(
            schema["properties"]["need_clarification"]["type"], "boolean"
        )
        self.assertFalse(schema["additionalProperties"])
