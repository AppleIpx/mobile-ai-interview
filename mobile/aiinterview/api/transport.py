"""HTTP-транспорт с обязательной проверкой TLS."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol

from ..errors import (
    NetworkError,
    TlsError,
)


@dataclass(frozen=True)
class HttpRequest:
    method: str
    url: str
    headers: dict[str, str]
    params: dict[str, Any] | None = None
    json_body: Any | None = None
    data: dict[str, Any] | None = None
    files: dict[str, Any] | None = None
    timeout: tuple[float, float] = (5.0, 30.0)


@dataclass(frozen=True)
class HttpResponse:
    status_code: int
    headers: dict[str, str]
    content: bytes = b""

    def json(self) -> Any:
        if not self.content:
            return None
        return json.loads(self.content.decode("utf-8"))


class HttpTransport(Protocol):
    def send(self, request: HttpRequest) -> HttpResponse: ...


class RequestsTransport:
    """``requests`` с обязательной проверкой сертификата локальным CA."""

    def __init__(self, verify: str) -> None:
        if not verify:
            raise ValueError("CA bundle path is required")
        self.verify = verify
        import requests  # локальный импорт: unit-тесты используют fake transport

        self._requests = requests
        self._session = requests.Session()

    def send(self, request: HttpRequest) -> HttpResponse:
        kwargs: dict[str, Any] = {}
        if request.json_body is not None:
            kwargs["json"] = request.json_body
        if request.data is not None:
            kwargs["data"] = request.data
        if request.files is not None:
            kwargs["files"] = request.files
        try:
            response = self._session.request(
                request.method,
                request.url,
                headers=request.headers,
                params=request.params,
                timeout=request.timeout,
                verify=self.verify,  # verify=False запрещён
                **kwargs,
            )
        except self._requests.exceptions.SSLError as exc:
            raise TlsError(
                "Сертификат сервера не прошёл проверку. Используйте локальный CA "
                "проекта и адрес из SAN сертификата."
            ) from exc
        except self._requests.exceptions.Timeout as exc:
            raise NetworkError("Сервер не ответил вовремя") from exc
        except self._requests.exceptions.RequestException as exc:
            raise NetworkError(
                "Нет соединения с сервером. Проверьте сеть и адрес backend."
            ) from exc
        headers = {
            str(key).lower(): str(value) for key, value in response.headers.items()
        }
        return HttpResponse(
            status_code=response.status_code,
            headers=headers,
            content=response.content or b"",
        )
