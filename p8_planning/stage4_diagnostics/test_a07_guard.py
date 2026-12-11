"""Run with the guarded mobile checkout on PYTHONPATH. All network I/O is faked."""

import io
import py_compile
import subprocess
import sys
import zipfile

import a07_runner as runner
import pytest
import requests
from aiinterview.api import AsyncApiClient, HttpRequest, RequestsTransport
from aiinterview.errors import NetworkError, TlsError
from aiinterview.models import Tokens
from aiinterview.tokens import InMemoryTokenStore
from fakes import make_app


@pytest.fixture
def network(monkeypatch):
    calls = []

    def send(_adapter, request, **kwargs):
        calls.append(
            (request.method, request.url, kwargs["verify"], dict(kwargs["proxies"]))
        )
        if kwargs["verify"] == "wrong-ca":
            raise requests.exceptions.SSLError("mock TLS validation failed")
        response = requests.Response()
        response.status_code = 302 if request.url.endswith("/redirect") else 200
        response.headers["Location"] = "https://10.0.2.2:18766/health/live"
        response.request = request
        response.url = request.url
        response._content = b'{"status":"ok"}'
        response._content_consumed = True
        return response

    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.test:8080")
    monkeypatch.setenv("NO_PROXY", "")
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    return calls


@pytest.mark.asyncio
async def test_saved_main_origin_check_save_and_api_are_blocked(network, tmp_path):
    _, _, local, *_ = make_app(tmp_path)
    main = "https://10.0.2.2:18766"
    local.settings.backend_url = main
    local.save_settings()
    app, *_ = make_app(tmp_path)
    assert app.backend_url == main
    store = InMemoryTokenStore(Tokens(access="synthetic", refresh="synthetic"))
    client = AsyncApiClient(app.backend_url, "trusted-ca", store)
    app.api = client
    await app.bootstrap()
    assert app.current_route.name == "startup_error"
    assert isinstance(app.last_error, NetworkError)
    with pytest.raises(NetworkError, match="A07 QA guard"):
        await client.health()
    with pytest.raises(NetworkError, match="A07 QA guard"):
        await client.get_me()
    assert not await app.check_backend(main)
    assert "A07 QA guard" in app.connection_message
    assert not await app.save_backend_url(main)
    assert "A07 QA guard" in app.connection_message
    assert client.base_url == main
    assert network == []


def test_controlled_redirect_is_not_followed_and_ca_is_required(network):
    transport = RequestsTransport("trusted-ca")
    first = HttpRequest("GET", f"{runner.ORIGIN}/redirect", {})
    assert transport.send(first).status_code == 302
    assert network == [("GET", first.url, "trusted-ca", {})]
    health = HttpRequest("GET", f"{runner.ORIGIN}/health/live", {})
    with pytest.raises(TlsError):
        RequestsTransport("wrong-ca").send(health)
    assert transport.send(health).json() == {"status": "ok"}
    assert network[1:] == [
        ("GET", health.url, "wrong-ca", {}),
        ("GET", health.url, "trusted-ca", {}),
    ]


def as_zip(entries):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name, value in entries.items():
            archive.writestr(name, value)
    return stream.getvalue()


@pytest.mark.parametrize(
    ("substitution", "failure"),
    [
        (None, None),
        ("other_input", "does not contain"),
        ("unguarded", "bundle mismatch"),
        ("wrong_ca", "APK CA mismatch"),
        ("duplicate_source", "unexpected files"),
    ],
)
def test_final_apk_must_embed_exact_guarded_input(tmp_path, substitution, failure):
    name = "aiinterview/api.pyc"
    ca = b"test CA"
    good = {
        name: b"verified QA bytecode",
        "aiinterview/ca.crt": ca,
        "assets/ca.crt": ca,
    }
    (tmp_path / "aiinterview").mkdir()
    (tmp_path / name).write_bytes(good[name])
    input_zip = tmp_path / "app.zip"
    apk = tmp_path / "app-debug.apk"
    embedded = dict(good)
    if substitution == "unguarded":
        embedded[name] = b"unverified bytecode"
    if substitution == "wrong_ca":
        embedded["assets/ca.crt"] = b"wrong CA"
    if substitution == "duplicate_source":
        embedded["aiinterview/api.py"] = b"unverified source"
    input_zip.write_bytes(as_zip(good if substitution == "other_input" else embedded))
    if substitution == "other_input":
        embedded[name] = b"other archive"
    apk.write_bytes(as_zip({"assets/app.zip": as_zip(embedded)}))
    if failure:
        with pytest.raises(ValueError, match=failure):
            runner.verify_bundle(apk, input_zip, tmp_path, [name], ca)
    else:
        assert runner.verify_bundle(apk, input_zip, tmp_path, [name], ca) == (
            runner.sha(apk.read_bytes()),
            runner.sha(input_zip.read_bytes()),
        )


def test_staging_rejects_bytecode_from_the_product_transport(tmp_path, monkeypatch):
    app, mobile = tmp_path / "qa", tmp_path / "mobile"
    stage = app / "build/python-app"
    product = runner.ROOT / "mobile/aiinterview/api.py"
    guarded = subprocess.run(
        [
            "patch",
            "--quiet",
            "-o",
            "-",
            str(product),
            str(runner.HERE / "a07-controlled-origin.patch"),
        ],
        check=True,
        capture_output=True,
        timeout=5,
    ).stdout
    ca = tmp_path / "ca.crt"
    ca.write_bytes(b"sample CA")
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(runner, "CA", ca)
    raw = product.read_bytes()
    (mobile / "aiinterview").mkdir(parents=True)
    (app / "aiinterview").mkdir(parents=True)
    for root, api in ((mobile, raw), (app, guarded)):
        (root / "main.py").write_text("pass\n")
        (root / "aiinterview/api.py").write_bytes(api)
    for name in ("main.py", "aiinterview/api.py"):
        py_compile.compile(
            str(app / name),
            cfile=str(stage / name.replace(".py", ".pyc")),
            doraise=True,
        )
    (stage / "assets").mkdir()
    for name in ("aiinterview/ca.crt", "assets/ca.crt"):
        (stage / name).write_bytes(ca.read_bytes())
    assert runner.verify_staging(app)[0] == stage
    py_compile.compile(
        str(mobile / "aiinterview/api.py"),
        cfile=str(stage / "aiinterview/api.pyc"),
        doraise=True,
    )
    with pytest.raises(ValueError, match="staged bytecode differs"):
        runner.verify_staging(app)


def test_harness_rejects_a_host_driver_or_additional_test(tmp_path):
    tests = tmp_path / "build/flutter/integration_test"
    tests.mkdir(parents=True)
    driver = tests / "app_test.dart"
    driver.write_bytes((runner.HERE / "a06_android_app_test.dart").read_bytes())
    with pytest.raises(ValueError, match="unexpected Android device driver"):
        runner.verify_harness(tmp_path)
    driver.write_bytes((runner.HERE / "a07_android_app_test.dart").read_bytes())
    assert runner.verify_harness(tmp_path) == runner.sha(driver.read_bytes())
    (tests / "other_test.dart").touch()
    with pytest.raises(ValueError, match="expected one device driver"):
        runner.verify_harness(tmp_path)


@pytest.mark.parametrize("mismatch", [None, "port", "llm", "stt"])
def test_controlled_port_and_fake_adapters_are_required(
    tmp_path, monkeypatch, mismatch
):
    (tmp_path / "project").write_text(runner.QA_PROJECT)
    fake = tmp_path / "controlled.py"
    fake.write_bytes((runner.ROOT / "experiments/p8/controlled.py").read_bytes())
    nginx = tmp_path / "infra/proxy/nginx.conf"
    nginx.parent.mkdir(parents=True)
    nginx.write_text(
        (runner.ROOT / "infra/proxy/nginx.conf")
        .read_text()
        .replace(
            "    access_log /dev/stdout;",
            "    log_format p8_safe '$msec $request_method $uri $status "
            "$sent_http_retry_after';\n    access_log /dev/stdout p8_safe;",
        )
    )
    network = f"{runner.QA_PROJECT}_internal"

    def mount(path, target):
        return {"Source": str(path), "Destination": target, "RW": False}

    def service(_project, name):
        item = {
            "NetworkSettings": {"Networks": {network: {"Aliases": [name]}}},
            "Mounts": [],
            "Config": {
                "Env": [
                    "LLM_PROVIDER_FACTORY=p8_controlled.factory",
                    "AIINTERVIEW_STT_URL=http://fixture:8765/v1/transcriptions",
                    "P8_QA_LLM_MODE=normal",
                    "P8_QA_STT_MODE=normal",
                    "P8_QA_MEASURE_SIGNAL=0",
                ],
                "Entrypoint": ["python", "/app/p8_controlled.py"],
            },
        }
        if name == "proxy":
            item["NetworkSettings"]["Networks"][f"{runner.QA_PROJECT}_ingress"] = {
                "Aliases": [name]
            }
            item["NetworkSettings"]["Ports"] = {
                "8443/tcp": [
                    {
                        "HostIp": "127.0.0.1",
                        "HostPort": "28765" if mismatch == "port" else runner.PORT,
                    }
                ]
            }
            item["Mounts"].append(mount(nginx, "/etc/nginx/nginx.conf"))
        if name in {"worker", "fixture"}:
            item["Mounts"].append(mount(fake, "/app/p8_controlled.py"))
        if name == "worker" and mismatch == "llm":
            item["Config"]["Env"][0] = "LLM_PROVIDER_FACTORY="
        if name == "worker" and mismatch == "stt":
            item["Config"]["Env"][1] = (
                "AIINTERVIEW_STT_URL=http://unexpected.example.test"
            )
        return item

    monkeypatch.setattr(runner, "inspect_service", service)
    monkeypatch.setattr(runner, "run", lambda _command: '[{"Internal": true}]')
    if mismatch:
        with pytest.raises(
            ValueError,
            match="loopback binding" if mismatch == "port" else "fake adapter",
        ):
            runner.verify_stack(tmp_path, "normal")
    else:
        assert set(runner.verify_stack(tmp_path, "normal")) == {
            "proxy",
            "backend",
            "worker",
            "fixture",
        }


@pytest.mark.parametrize(
    "origin", [None, "https://10.0.2.2:18766", runner.ORIGIN + "/"]
)
def test_entry_point_rejects_origin_before_reading_harness(monkeypatch, origin):
    monkeypatch.delenv("P8_UI_ORIGIN", raising=False)
    if origin is not None:
        monkeypatch.setenv("P8_UI_ORIGIN", origin)
    result = subprocess.run(
        [
            sys.executable,
            runner.__file__,
            "--profile",
            "normal",
            "--qa-app",
            "/does-not-exist",
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert result.returncode == 2
    assert "P8_UI_ORIGIN must be exactly" in result.stderr


@pytest.mark.parametrize(
    "unexpected",
    ["", "Tester teardown failed: bad", "did not exit in time", "1 skipped"],
)
def test_require_flutter_result_and_teardown_ack(unexpected):
    receipt = (
        "P8_A07_APK_VERIFIED profile=normal apk={h} app_zip={h} driver={h}".format(
            h="0" * 64
        )
    )
    log = (
        "Started remote tester on 127.0.0.1:1234\nP8_A07_TEARDOWN_ACK\n"
        "All tests passed!\nFlutter test process has exited (code 0).\n1 passed\n"
    )
    if unexpected:
        with pytest.raises(ValueError, match="did not complete normally"):
            runner.verify_run_log(log + unexpected, "normal", receipt)
    else:
        runner.verify_run_log(log, "normal", receipt)
        with pytest.raises(ValueError, match="TEARDOWN_ACK"):
            runner.verify_run_log(
                log.replace("P8_A07_TEARDOWN_ACK\n", ""), "normal", receipt
            )
        with pytest.raises(ValueError, match="receipt"):
            runner.verify_run_log(log, "normal", "")
