#!/usr/bin/env python3
"""Проверка docs/openapi.json как OpenAPI 3.1 и JSON Schema 2020-12.

Проверяются структура OpenAPI 3.1, разрешимость всех внутренних ``$ref``,
корректность схем компонентов и примеры запросов/ответов. Внешние ``$ref``
не поддерживаются: контракт проекта должен оставаться самодостаточным файлом.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError
from openapi_spec_validator import OpenAPIV31SpecValidator, validate
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

ROOT_URI = "urn:aiinterview:openapi"
OPERATION_METHODS = {
    "get",
    "put",
    "post",
    "delete",
    "options",
    "head",
    "patch",
    "trace",
}
FORMAT_CHECKER = FormatChecker()


class ValidationFailure(Exception):
    """Ошибка, которую нужно показать пользователю без traceback."""


def package_version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:  # pragma: no cover - зависит от окружения
        return "not-installed"


def fail(message: str, errors: list[str] | None = None) -> None:
    print(f"FAIL: {message}", file=sys.stderr)
    for error in errors or []:
        print(f"  - {error}", file=sys.stderr)


def load_spec(path: Path) -> dict[str, Any]:
    try:
        with path.open(encoding="utf-8") as handle:
            spec = json.load(handle)
    except OSError as exc:
        raise ValidationFailure(f"не удалось прочитать {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValidationFailure(
            f"{path} не является корректным JSON: {exc.msg} "
            f"(строка {exc.lineno}, столбец {exc.colno})"
        ) from exc
    if not isinstance(spec, dict):
        raise ValidationFailure("корневой документ OpenAPI должен быть объектом")
    return spec


def resolve_pointer(document: Any, pointer: str) -> Any:
    current = document
    if pointer in ("", "/"):
        return current
    for raw in pointer.lstrip("/").split("/"):
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(current, list):
            current = current[int(token)]
        elif isinstance(current, dict):
            current = current[token]
        else:
            raise KeyError(token)
    return current


def check_references(spec: dict[str, Any]) -> tuple[int, list[str]]:
    refs: list[str] = []
    errors: list[str] = []

    def walk(node: Any, location: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "$ref" and isinstance(value, str):
                    refs.append(value)
                    if value.startswith("#"):
                        try:
                            resolve_pointer(spec, value[1:])
                        except (KeyError, IndexError, ValueError):
                            errors.append(f"{location}: неразрешимый $ref {value!r}")
                    else:
                        errors.append(
                            f"{location}: внешний $ref {value!r} не поддерживается"
                        )
                else:
                    walk(value, f"{location}/{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{location}/{index}")

    walk(spec, "#")
    return len(refs), errors


def absolutize_refs(node: Any) -> Any:
    """Копия схемы с внутренними ссылками, разрешаемыми от корня документа."""
    if isinstance(node, dict):
        return {
            key: (
                f"{ROOT_URI}{value}"
                if key == "$ref" and isinstance(value, str) and value.startswith("#")
                else absolutize_refs(value)
            )
            for key, value in node.items()
        }
    if isinstance(node, list):
        return [absolutize_refs(item) for item in node]
    return node


def make_registry(spec: dict[str, Any]) -> Registry:
    document = dict(spec)
    document["$id"] = ROOT_URI
    resource = Resource.from_contents(document, default_specification=DRAFT202012)
    return Registry().with_resource(ROOT_URI, resource)


def check_schemas(
    spec: dict[str, Any], registry: Registry
) -> tuple[int, list[str]]:
    schemas = spec.get("components", {}).get("schemas", {})
    if not isinstance(schemas, dict):
        raise ValidationFailure("components.schemas должен быть объектом")
    errors: list[str] = []
    for name, schema in schemas.items():
        if not isinstance(schema, dict):
            errors.append(f"components.schemas.{name}: схема должна быть объектом")
            continue
        prepared = absolutize_refs(schema)
        try:
            Draft202012Validator.check_schema(prepared)
        except SchemaError as exc:
            errors.append(f"components.schemas.{name}: {exc.message}")
            continue
        if "example" in schema:
            errors.extend(
                validate_instance(
                    schema["example"],
                    schema,
                    registry,
                    f"components.schemas.{name}.example",
                )
            )
    return len(schemas), errors


def validate_instance(
    instance: Any,
    schema: dict[str, Any],
    registry: Registry,
    location: str,
) -> list[str]:
    prepared = absolutize_refs(schema)
    try:
        validator = Draft202012Validator(
            prepared, registry=registry, format_checker=FORMAT_CHECKER
        )
    except SchemaError as exc:
        return [f"{location}: некорректная схема: {exc.message}"]
    errors: list[str] = []
    for error in sorted(validator.iter_errors(instance), key=lambda item: item.path):
        path = "/".join(str(part) for part in error.absolute_path) or "<root>"
        errors.append(f"{location}/{path}: {error.message}")
    return errors


def example_values(container: dict[str, Any]) -> list[tuple[str, Any]]:
    values: list[tuple[str, Any]] = []
    if "example" in container:
        values.append(("example", container["example"]))
    examples = container.get("examples")
    if isinstance(examples, dict):
        for name, entry in examples.items():
            if isinstance(entry, dict) and "value" in entry:
                values.append((f"examples.{name}", entry["value"]))
            elif not isinstance(entry, dict):
                values.append((f"examples.{name}", entry))
    return values


def check_media_examples(
    spec: dict[str, Any], registry: Registry
) -> tuple[int, list[str]]:
    errors: list[str] = []
    checked = 0

    def check_content(content: Any, location: str) -> None:
        nonlocal checked
        if not isinstance(content, dict):
            return
        for media_type, media in content.items():
            if not isinstance(media, dict):
                continue
            schema = media.get("schema")
            if not isinstance(schema, dict):
                continue
            for suffix, value in example_values(media):
                checked += 1
                errors.extend(
                    validate_instance(
                        value,
                        schema,
                        registry,
                        f"{location}.{media_type}.{suffix}",
                    )
                )

    for path, path_item in spec.get("paths", {}).items():
        if not isinstance(path_item, dict):
            continue
        shared_parameters = path_item.get("parameters", [])
        for method, operation in path_item.items():
            if method not in OPERATION_METHODS or not isinstance(operation, dict):
                continue
            operation_location = f"paths.{path}.{method}"
            parameters = list(shared_parameters) + list(
                operation.get("parameters", [])
            )
            for index, parameter in enumerate(parameters):
                if not isinstance(parameter, dict):
                    continue
                schema = parameter.get("schema")
                if not isinstance(schema, dict):
                    continue
                for suffix, value in example_values(parameter):
                    checked += 1
                    errors.extend(
                        validate_instance(
                            value,
                            schema,
                            registry,
                            f"{operation_location}.parameters.{index}.{suffix}",
                        )
                    )
            request_body = operation.get("requestBody")
            if isinstance(request_body, dict):
                check_content(
                    request_body.get("content"), f"{operation_location}.requestBody"
                )
            for status, response in operation.get("responses", {}).items():
                if isinstance(response, dict):
                    check_content(
                        response.get("content"),
                        f"{operation_location}.responses.{status}",
                    )
    return checked, errors


def check_tls_server_examples(spec: dict[str, Any]) -> list[str]:
    """Проверяет, что описанные серверы не предлагают открытый HTTP вне localhost."""
    warnings: list[str] = []
    for server in spec.get("servers", []):
        url = server.get("url", "") if isinstance(server, dict) else ""
        if not isinstance(url, str):
            continue
        match = re.match(r"^(https?)://([^/]+)", url)
        if not match:
            continue
        scheme, host = match.groups()
        hostname = host.rsplit(":", 1)[0]
        if scheme == "http" and hostname not in {"127.0.0.1", "localhost"}:
            warnings.append(f"server {url!r}: открытый HTTP вне localhost")
    return warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "spec",
        nargs="?",
        default="docs/openapi.json",
        type=Path,
        help="путь к OpenAPI JSON (по умолчанию docs/openapi.json)",
    )
    args = parser.parse_args()

    print("OpenAPI 3.1 validation")
    print(f"file: {args.spec}")
    print(f"openapi-spec-validator: {package_version('openapi-spec-validator')}")
    print(f"jsonschema: {package_version('jsonschema')}")
    print(f"referencing: {package_version('referencing')}")

    try:
        spec = load_spec(args.spec)
        print(f"openapi: {spec.get('openapi', 'missing')}")
        validate(spec, cls=OpenAPIV31SpecValidator)
    except ValidationFailure as exc:
        fail(str(exc))
        return 1
    except Exception as exc:  # openapi-spec-validator не имеет общего базового класса
        fail(f"структура OpenAPI 3.1: {exc}")
        return 1
    print("PASS: структура OpenAPI 3.1")

    refs, ref_errors = check_references(spec)
    if ref_errors:
        fail(f"$ref: {len(ref_errors)} ошибок из {refs}", ref_errors)
        return 1
    print(f"PASS: $ref разрешены ({refs})")

    registry = make_registry(spec)
    schema_count, schema_errors = check_schemas(spec, registry)
    if schema_errors:
        fail(f"JSON Schema 2020-12: {len(schema_errors)} ошибок", schema_errors)
        return 1
    print(f"PASS: схемы JSON Schema 2020-12 ({schema_count})")

    example_count, example_errors = check_media_examples(spec, registry)
    if example_errors:
        fail(f"примеры: {len(example_errors)} ошибок из {example_count}", example_errors)
        return 1
    print(f"PASS: примеры соответствуют схемам ({example_count})")

    warnings = check_tls_server_examples(spec)
    for warning in warnings:
        print(f"WARN: {warning}")

    print("RESULT: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
