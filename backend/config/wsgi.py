"""WSGI entry point and body limit for requests without Content-Length."""

import os
import uuid
from tempfile import SpooledTemporaryFile

from django.conf import settings
from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django_application = get_wsgi_application()

from apps.common.middleware import request_too_large  # noqa: E402


def application(environ, start_response):
    if environ.get("HTTP_TRANSFER_ENCODING", "").lower() != "chunked":
        return django_application(environ, start_response)
    return chunked_request(environ, start_response)


def chunked_request(environ, start_response):
    # Gunicorn decodes the chunks. Django's WSGI parser needs the resulting length.
    limit = settings.MAX_REQUEST_BODY_BYTES
    source = environ["wsgi.input"]
    with SpooledTemporaryFile(max_size=1024 * 1024) as body:
        while chunk := source.read(min(65536, limit - body.tell() + 1)):
            if body.tell() + len(chunk) > limit:
                response = request_too_large(str(uuid.uuid4()))
                response["Content-Length"] = str(len(response.content))
                start_response("413 Request Entity Too Large", list(response.items()))
                yield response.content
                return
            body.write(chunk)

        environ["CONTENT_LENGTH"] = str(body.tell())
        environ["wsgi.input"] = body
        body.seek(0)
        response = django_application(environ, start_response)
        try:
            yield from response
        finally:
            response.close()
