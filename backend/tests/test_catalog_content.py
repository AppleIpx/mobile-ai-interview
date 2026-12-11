"""Валидация production-каталога P3: схема, рубрики, покрытие и дубли."""

from __future__ import annotations

import copy
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

from apps.catalog.content import (
    EXPECTED_QUESTIONS,
    CatalogContentError,
    load_catalog_content,
    validate_catalog_content,
)
from tests.catalog_support import production_content


class CatalogContentValidationTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.content_template = production_content()

    def content(self):
        return copy.deepcopy(self.content_template)

    def test_production_content_is_valid(self):
        content = self.content_template
        self.assertEqual(len(content.questions), EXPECTED_QUESTIONS)
        self.assertEqual(len(content.specializations), 4)
        self.assertEqual(len(content.links()), 44)
        self.assertEqual(len(content.topic_names()), 42)
        self.assertTrue(all(question.verified for question in content.questions))
        self.assertEqual(validate_catalog_content(content), [])

    def test_validator_rejects_wrong_rubric_weight(self):
        content = self.content()
        criterion = content.questions[0].rubric["criteria"][0]
        criterion["weight"] = 35

        errors = validate_catalog_content(content, check_duplicates=False)

        self.assertTrue(any("вес correctness=35" in error for error in errors), errors)

    def test_validator_rejects_empty_descriptor(self):
        content = self.content()
        levels = content.questions[0].rubric["criteria"][0]["levels"]
        levels["1"]["descriptor"] = ""

        errors = validate_catalog_content(content, check_duplicates=False)

        self.assertTrue(
            any("пустой descriptor" in error for error in errors), errors
        )

    def test_validator_rejects_missing_alternative(self):
        content = self.content()
        content.questions[0].accepted_alternatives = []

        errors = validate_catalog_content(content, check_duplicates=False)

        self.assertTrue(
            any("accepted_alternative" in error for error in errors), errors
        )

    def test_validator_rejects_unverified_question(self):
        content = self.content()
        question = content.questions[0]
        question.verification_status = "unverified"
        question.verification_note = "тестовая причина"

        errors = validate_catalog_content(content, check_duplicates=False)

        self.assertTrue(
            any("Проверенных verified-вопросов" in error for error in errors),
            errors,
        )
        self.assertTrue(
            any("Покрытие" in error for error in errors),
            errors,
        )

    def test_validator_rejects_duplicate_question_id(self):
        content = self.content()
        content.questions[1].question_id = content.questions[0].question_id

        errors = validate_catalog_content(content)

        self.assertTrue(any("Дубль question_id" in error for error in errors), errors)

    def test_validator_rejects_duplicate_statement(self):
        content = self.content()
        content.questions[1].statement = content.questions[0].statement

        errors = validate_catalog_content(content)

        self.assertTrue(
            any("Похожие формулировки" in error for error in errors), errors
        )

    def test_validator_rejects_incomplete_coverage(self):
        content = self.content()
        content.questions.pop()

        errors = validate_catalog_content(content)

        self.assertTrue(any("Всего вопросов 395" in error for error in errors), errors)
        self.assertTrue(any("Покрытие" in error for error in errors), errors)

    def test_validator_rejects_broken_question_id(self):
        content = self.content()
        content.questions[0].question_id = "q-wrong-id"

        errors = validate_catalog_content(content, check_duplicates=False)

        self.assertTrue(
            any("question_id не соответствует шаблону" in error for error in errors),
            errors,
        )

    def test_loader_rejects_missing_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(CatalogContentError):
                load_catalog_content(Path(tmp))

    def test_loader_rejects_header_topic_name_mismatch(self):
        content = self.content()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "catalog.yaml").write_text(
                (content.root / "catalog.yaml").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            source = sorted((content.root / "questions").glob("*/*.yaml"))[0]
            target = root / "questions" / source.parent.name / source.name
            target.parent.mkdir(parents=True)
            text = source.read_text(encoding="utf-8")
            target.write_text(
                text.replace("topic_name:", "topic_name: 'неверное имя'\n#", 1),
                encoding="utf-8",
            )
            with self.assertRaises(CatalogContentError):
                load_catalog_content(root)
