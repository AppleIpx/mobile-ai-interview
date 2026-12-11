"""Минимальная проверка ответов против JSON Schema из docs/openapi.json.

Поддерживает используемые контрактом ключевые слова: ``$ref``, ``type``,
``required``, ``properties``, ``additionalProperties``, ``enum``, ``const``,
``anyOf``, ``items``, ``minItems/maxItems``, ``minimum/maximum``,
``minLength/maxLength`` и форматы uuid/date-time/email. Этого достаточно для
эквивалентной проверки полей ответов P2 без установки jsonschema в образ.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime
from pathlib import Path

from django.conf import settings


class SchemaViolation(AssertionError):
    pass


def _candidate_paths() -> list[Path]:
    paths: list[Path] = []
    env_path = os.environ.get("OPENAPI_SPEC_PATH")
    if env_path:
        paths.append(Path(env_path))
    base = Path(settings.BASE_DIR)
    paths.extend(
        [
            Path("/docs/openapi.json"),
            base.parent / "docs" / "openapi.json",
            base / "docs" / "openapi.json",
        ]
    )
    return paths


def load_spec() -> dict:
    for path in _candidate_paths():
        if path.exists():
            with path.open(encoding="utf-8") as handle:
                return json.load(handle)
    raise FileNotFoundError(
        "docs/openapi.json не найден; задайте OPENAPI_SPEC_PATH"
    )


class OpenAPIValidator:
    def __init__(self, spec: dict | None = None) -> None:
        self.spec = spec or load_spec()

    def resolve(self, schema: dict) -> dict:
        seen: set[str] = set()
        while isinstance(schema, dict) and "$ref" in schema:
            ref = schema["$ref"]
            if not ref.startswith("#/"):
                raise SchemaViolation(f"внешний $ref не поддерживается: {ref}")
            if ref in seen:
                raise SchemaViolation(f"циклический $ref: {ref}")
            seen.add(ref)
            node = self.spec
            for raw in ref[2:].split("/"):
                token = raw.replace("~1", "/").replace("~0", "~")
                node = node[token]
            schema = node
        return schema

    def validate(self, instance, schema: dict, path: str = "$") -> None:
        schema = self.resolve(schema)

        if "anyOf" in schema:
            errors = []
            for option in schema["anyOf"]:
                try:
                    self.validate(instance, option, path)
                    return
                except SchemaViolation as exc:
                    errors.append(str(exc))
            raise SchemaViolation(
                f"{path}: не соответствует ни одному anyOf: {errors}"
            )

        if "const" in schema and instance != schema["const"]:
            raise SchemaViolation(
                f"{path}: ожидалось const {schema['const']!r}, получено {instance!r}"
            )
        if "enum" in schema and instance not in schema["enum"]:
            raise SchemaViolation(
                f"{path}: {instance!r} вне enum {schema['enum']}"
            )

        expected = schema.get("type")
        if expected == "object":
            self._object(instance, schema, path)
        elif expected == "array":
            self._array(instance, schema, path)
        elif expected == "string":
            self._string(instance, schema, path)
        elif expected == "integer":
            if isinstance(instance, bool) or not isinstance(instance, int):
                raise SchemaViolation(f"{path}: ожидался integer, {instance!r}")
            self._bounds(instance, schema, path)
        elif expected == "number":
            if isinstance(instance, bool) or not isinstance(instance, (int, float)):
                raise SchemaViolation(f"{path}: ожидался number, {instance!r}")
            self._bounds(instance, schema, path)
        elif expected == "boolean":
            if not isinstance(instance, bool):
                raise SchemaViolation(f"{path}: ожидался boolean, {instance!r}")
        elif expected == "null":
            if instance is not None:
                raise SchemaViolation(f"{path}: ожидался null, {instance!r}")

    def _object(self, instance, schema, path) -> None:
        if not isinstance(instance, dict):
            raise SchemaViolation(f"{path}: ожидался object, {instance!r}")
        for required in schema.get("required", []):
            if required not in instance:
                raise SchemaViolation(f"{path}: отсутствует обязательное поле {required}")
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            extra = set(instance) - set(properties)
            if extra:
                raise SchemaViolation(f"{path}: лишние поля {sorted(extra)}")
        for key, value in instance.items():
            if key in properties:
                self.validate(value, properties[key], f"{path}.{key}")

    def _array(self, instance, schema, path) -> None:
        if not isinstance(instance, list):
            raise SchemaViolation(f"{path}: ожидался array, {instance!r}")
        if "minItems" in schema and len(instance) < schema["minItems"]:
            raise SchemaViolation(f"{path}: меньше minItems")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            raise SchemaViolation(f"{path}: больше maxItems")
        if "items" in schema:
            for index, item in enumerate(instance):
                self.validate(item, schema["items"], f"{path}[{index}]")

    def _string(self, instance, schema, path) -> None:
        if not isinstance(instance, str):
            raise SchemaViolation(f"{path}: ожидалась string, {instance!r}")
        if "minLength" in schema and len(instance) < schema["minLength"]:
            raise SchemaViolation(f"{path}: короче minLength")
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            raise SchemaViolation(f"{path}: длиннее maxLength")
        fmt = schema.get("format")
        if fmt == "uuid":
            uuid.UUID(instance)
        elif fmt == "date-time":
            datetime.fromisoformat(instance.replace("Z", "+00:00"))
        elif fmt == "email":
            if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", instance):
                raise SchemaViolation(f"{path}: некорректный email {instance!r}")

    @staticmethod
    def _bounds(instance, schema, path) -> None:
        if "minimum" in schema and instance < schema["minimum"]:
            raise SchemaViolation(f"{path}: меньше minimum")
        if "maximum" in schema and instance > schema["maximum"]:
            raise SchemaViolation(f"{path}: больше maximum")

    def validate_named(self, instance, schema_name: str, path: str = "$") -> None:
        self.validate(
            instance,
            {"$ref": f"#/components/schemas/{schema_name}"},
            path,
        )

    def operation(self, path: str, method: str) -> dict:
        try:
            return self.spec["paths"][path][method.lower()]
        except KeyError as exc:
            raise SchemaViolation(f"нет операции {method.upper()} {path}") from exc

    def validate_operation_response(
        self, response, path: str, method: str, status_code: int | None = None
    ) -> None:
        """Проверяет конкретную операцию OpenAPI: статус, заголовки и тело."""
        operation = self.operation(path, method)
        status_key = str(status_code or response.status_code)
        definition = operation.get("responses", {}).get(status_key)
        if definition is None:
            raise SchemaViolation(
                f"{method.upper()} {path}: статус {status_key} не описан"
            )
        definition = self.resolve(definition)
        for header, header_schema in definition.get("headers", {}).items():
            if header.lower() not in {key.lower() for key in response.headers}:
                raise SchemaViolation(
                    f"{method.upper()} {path} {status_key}: нет заголовка {header}"
                )
            value = response.headers.get(header)
            schema = self.resolve(header_schema)
            if schema.get("type") == "integer":
                try:
                    int(value)
                except (TypeError, ValueError):
                    raise SchemaViolation(
                        f"{method.upper()} {path}: {header} не integer"
                    )
        content = definition.get("content", {}).get("application/json")
        if content is None or "schema" not in content:
            return
        self.validate(
            response.json(),
            content["schema"],
            f"{method.upper()} {path} {status_key}",
        )
