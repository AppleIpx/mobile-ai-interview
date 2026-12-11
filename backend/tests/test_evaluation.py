"""Детерминированная рубрика: веса, уровни, уникальность и баллы."""

from __future__ import annotations

from django.test import SimpleTestCase

from apps.evaluation.scoring import (
    WEIGHTS,
    EvaluationValidationError,
    compute_points,
    compute_score,
    validate_criteria,
    validate_payload,
)

ID_ORDER = ("correctness", "completeness", "principles", "terminology")


def payload(levels, ids=ID_ORDER):
    return {
        "criteria": [
            {"id": criterion_id, "level": level, "evidence": "e"}
            for criterion_id, level in zip(ids, levels)
        ]
    }


class ScoringTests(SimpleTestCase):
    def test_weights_are_fixed(self):
        self.assertEqual(
            WEIGHTS,
            {
                "correctness": 40,
                "completeness": 30,
                "principles": 20,
                "terminology": 10,
            },
        )

    def test_deterministic_points_and_score(self):
        result = validate_payload(payload((2, 1, 0, 1)))
        self.assertEqual(
            [criterion["points"] for criterion in result["criteria"]],
            [40, 15, 0, 5],
        )
        self.assertEqual(result["score"], 60)
        self.assertEqual(
            [criterion["id"] for criterion in result["criteria"]],
            list(ID_ORDER),
        )

    def test_boundaries_zero_and_max(self):
        self.assertEqual(validate_payload(payload((0, 0, 0, 0)))["score"], 0)
        self.assertEqual(validate_payload(payload((2, 2, 2, 2)))["score"], 100)
        self.assertEqual(compute_points(40, 2), 40)
        self.assertEqual(compute_points(40, 1), 20)
        self.assertEqual(compute_points(10, 1), 5)

    def test_compute_score_matches_sum(self):
        criteria = validate_criteria(payload((2, 2, 1, 0))["criteria"])
        self.assertEqual(compute_score(criteria), 40 + 30 + 10 + 0)

    def test_duplicate_criterion_rejected(self):
        with self.assertRaises(EvaluationValidationError):
            validate_payload(payload((2, 1, 0, 1), ids=(
                "correctness",
                "correctness",
                "principles",
                "terminology",
            )))

    def test_unknown_or_missing_criterion_rejected(self):
        with self.assertRaises(EvaluationValidationError):
            validate_payload(payload((2, 1, 0, 1), ids=(
                "correctness",
                "completeness",
                "principles",
                "unknown",
            )))
        with self.assertRaises(EvaluationValidationError):
            validate_payload({"criteria": payload((2, 1, 0))["criteria"]})
        extra = payload((2, 1, 0, 1))["criteria"] + [
            {"id": "correctness", "level": 2, "evidence": ""}
        ]
        with self.assertRaises(EvaluationValidationError):
            validate_payload({"criteria": extra})

    def test_invalid_levels_rejected(self):
        for bad_level in (3, -1, True, 1.5, "1", None):
            with self.assertRaises(EvaluationValidationError):
                validate_payload(payload((2, 1, 0, bad_level)))

    def test_evidence_length_limit(self):
        invalid = payload((2, 1, 0, 1))
        invalid["criteria"][0]["evidence"] = "x" * 1001
        with self.assertRaises(EvaluationValidationError):
            validate_payload(invalid)

    def test_non_object_payload_rejected(self):
        for invalid in (None, [], "text", 42):
            with self.assertRaises(EvaluationValidationError):
                validate_payload(invalid)

    def test_unhashable_criterion_id_rejected_without_type_error(self):
        broken = payload((2, 1, 0, 1))
        broken["criteria"][0]["id"] = ["correctness"]
        with self.assertRaises(EvaluationValidationError):
            validate_payload(broken)
        broken["criteria"][0]["id"] = {"x": 1}
        with self.assertRaises(EvaluationValidationError):
            validate_payload(broken)

    def test_missing_and_extra_fields_rejected(self):
        missing_evidence = payload((2, 1, 0, 1))
        missing_evidence["criteria"][0].pop("evidence")
        with self.assertRaises(EvaluationValidationError):
            validate_payload(missing_evidence)

        extra_criterion = payload((2, 1, 0, 1))
        extra_criterion["criteria"][0]["points"] = 100
        with self.assertRaises(EvaluationValidationError):
            validate_payload(extra_criterion)

        extra_top = payload((2, 1, 0, 1))
        extra_top["reference_answer"] = "модель не задаёт эталон"
        with self.assertRaises(EvaluationValidationError):
            validate_payload(extra_top)

        missing_criteria = payload((2, 1, 0, 1))
        missing_criteria.pop("criteria")
        with self.assertRaises(EvaluationValidationError):
            validate_payload(missing_criteria)

    def test_feedback_structure_types_and_limits(self):
        valid = payload((2, 1, 0, 1))
        valid["errors"] = [{"issue": "i", "explanation": "e"}]
        valid["strengths"] = ["s"]
        valid["recommendations"] = ["r"]
        result = validate_payload(valid)
        self.assertEqual(result["errors"], [{"issue": "i", "explanation": "e"}])

        cases = [
            {"errors": "not-list"},
            {"errors": [{"issue": "i"}]},
            {"errors": [{"issue": "i", "explanation": "e", "x": 1}]},
            {"errors": [{"issue": ["i"], "explanation": "e"}]},
            {"errors": [{"issue": "i", "explanation": "x" * 1501}]},
            {"strengths": ["x" * 501]},
            {"recommendations": ["x" * 501]},
            {"strengths": ["s"] * 11},
            {"recommendations": ["r"] * 11},
            {"errors": [{"issue": "i", "explanation": "e"}] * 11},
        ]
        for override in cases:
            with self.subTest(override=override):
                broken = payload((2, 1, 0, 1))
                broken.update(override)
                with self.assertRaises(EvaluationValidationError):
                    validate_payload(broken)

    def test_score_and_points_are_backend_only(self):
        result = validate_payload(payload((2, 1, 0, 1)))
        self.assertEqual(result["score"], 60)
        # score нельзя подменить входным полем
        broken = payload((2, 1, 0, 1))
        broken["score"] = 100
        with self.assertRaises(EvaluationValidationError):
            validate_payload(broken)
