"""The controlled Android A07 entry point. Run with the mobile Python 3.12."""

import argparse
import asyncio
import fcntl
import hashlib
import importlib.metadata
import importlib.util
import io
import json
import marshal
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import zipfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ORIGIN = "https://10.0.2.2:28766"
PORT = "28766"
QA_PROJECT = "aiinterview-p8-87d5b63b5b02"
DEVICE_AVD = "aiinterview-p8-live-863941f6"
DOCKER = ["docker", "--context", "orbstack"]
CA = ROOT / ".local/tls/ca.crt"
SCENARIOS = {
    "normal": ("test_live_ui_success.py", "test_live_success_flow"),
    "unavailable": ("test_live_ui.py", "test_live_flow"),
}
GRADLE_GATE = """
// P8 A07 only. Flutter installs the APK copied by assembleDebug.
val p8VerifyApk by tasks.registering {
    doLast {
        providers.exec {
            commandLine("/bin/bash", rootProject.file("../p8-verify-apk"))
        }.result.get().assertNormalExitValue()
    }
}
tasks.matching { it.name == "assembleDebug" }.configureEach {
    finalizedBy(p8VerifyApk)
}
"""


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def run(args, *, merge_stderr=False, **options):
    result = subprocess.run(
        args,
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if merge_stderr else subprocess.PIPE,
        timeout=100,
        **options,
    )
    require(
        result.returncode == 0, f"{Path(args[0]).name} failed ({result.returncode})"
    )
    return result.stdout.strip()


def now():
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def exact_origin():
    require(
        os.environ.get("P8_UI_ORIGIN") == ORIGIN,
        f"P8_UI_ORIGIN must be exactly {ORIGIN}",
    )


def read_member(archive, name):
    require(
        archive.namelist().count(name) == 1,
        f"missing or duplicate archive entry: {name}",
    )
    return archive.read(name)


def verify_harness(app):
    integration = app / "build/flutter/integration_test"
    driver = integration / "app_test.dart"
    require(
        list(integration.glob("*_test.dart")) == [driver], "expected one device driver"
    )
    expected = (HERE / "a07_android_app_test.dart").read_bytes()
    require(driver.read_bytes() == expected, "unexpected Android device driver")
    return sha(expected)


def verify_staging(app):
    mobile = ROOT / "mobile"
    stage = app / "build/python-app"
    guarded_source = subprocess.run(
        [
            "patch",
            "--quiet",
            "-o",
            "-",
            str(mobile / "aiinterview/api.py"),
            str(HERE / "a07-controlled-origin.patch"),
        ],
        check=True,
        capture_output=True,
        timeout=10,
    ).stdout
    sources = [
        Path("main.py"),
        *(
            p.relative_to(mobile)
            for p in sorted((mobile / "aiinterview").rglob("*.py"))
        ),
    ]
    for relative in sources:
        source = (
            guarded_source
            if relative == Path("aiinterview/api.py")
            else (mobile / relative).read_bytes()
        )
        require(
            (app / relative).read_bytes() == source, f"unexpected QA source: {relative}"
        )
        pyc = (stage / relative.with_suffix(".pyc")).read_bytes()
        require(
            pyc[:4] == importlib.util.MAGIC_NUMBER, f"wrong Python version: {relative}"
        )
        code = marshal.loads(pyc[16:])
        require(
            code == compile(source, code.co_filename, "exec", optimize=0),
            f"staged bytecode differs from QA source: {relative}",
        )
    for relative in ("aiinterview/ca.crt", "assets/ca.crt"):
        require(
            (stage / relative).read_bytes() == CA.read_bytes(),
            f"staging CA mismatch: {relative}",
        )
    return stage, [str(p.with_suffix(".pyc")) for p in sources]


def verify_bundle(apk, input_zip, stage, sources, ca):
    with apk.open("rb") as apk_file:
        apk_sha = hashlib.file_digest(apk_file, "sha256").hexdigest()
        with zipfile.ZipFile(apk_file) as outer:
            bundled = read_member(outer, "assets/app.zip")
    require(bundled == input_zip.read_bytes(), "APK does not contain the input app.zip")
    with zipfile.ZipFile(io.BytesIO(bundled)) as inner:
        packaged = {
            name
            for name in inner.namelist()
            if name.startswith("aiinterview/") and not name.endswith("/")
        }
        expected = {name for name in sources if name.startswith("aiinterview/")} | {
            "aiinterview/ca.crt"
        }
        require(
            packaged == expected,
            "unexpected files inside the bundled application package",
        )
        for name in sources:
            require(
                read_member(inner, name) == (stage / name).read_bytes(),
                f"bundle mismatch: {name}",
            )
            require(
                str(Path(name).with_suffix(".py")) not in inner.namelist(),
                f"source shadows bytecode: {name}",
            )
        for name in ("aiinterview/ca.crt", "assets/ca.crt"):
            require(read_member(inner, name) == ca, f"APK CA mismatch: {name}")
    return apk_sha, sha(bundled)


def inspect_service(project, service):
    ids = run(
        [
            *DOCKER,
            "ps",
            "-q",
            "--filter",
            f"label=com.docker.compose.project={project}",
            "--filter",
            f"label=com.docker.compose.service={service}",
        ]
    ).splitlines()
    require(len(ids) == 1, f"expected one running {project}/{service}")
    (item,) = json.loads(run([*DOCKER, "inspect", ids[0]]))
    require(item["State"]["Running"], f"{service} is not running")
    return item


def verify_stack(controlled, profile):
    require(
        (controlled / "project").read_text().strip() == QA_PROJECT,
        "wrong controlled project",
    )
    expected_fake = ROOT / "experiments/p8/controlled.py"
    fake = controlled / "controlled.py"
    require(
        fake.read_bytes() == expected_fake.read_bytes(),
        "controlled fixture source mismatch",
    )
    services = {
        name: inspect_service(QA_PROJECT, name)
        for name in ("proxy", "backend", "worker", "fixture")
    }
    network = f"{QA_PROJECT}_internal"
    (private,) = json.loads(run([*DOCKER, "network", "inspect", network]))
    require(private["Internal"], "controlled backend network is not internal")
    for name, item in services.items():
        networks = item["NetworkSettings"]["Networks"]
        expected = {network, f"{QA_PROJECT}_ingress"} if name == "proxy" else {network}
        require(
            set(networks) == expected and name in networks[network]["Aliases"],
            f"unexpected controlled network or alias: {name}",
        )
    proxy = services["proxy"]
    bindings = [
        (key, bind)
        for key, values in proxy["NetworkSettings"]["Ports"].items()
        for bind in values or []
        if bind["HostPort"] == PORT
    ]
    require(
        ("8443/tcp", {"HostIp": "127.0.0.1", "HostPort": PORT}) in bindings
        and all(
            key == "8443/tcp" and bind["HostIp"] != "0.0.0.0" for key, bind in bindings
        ),
        "controlled proxy does not own the expected loopback binding",
    )
    nginx = controlled / "infra/proxy/nginx.conf"
    require(
        has_read_only_mount(proxy, "/etc/nginx/nginx.conf", nginx),
        "controlled nginx mount mismatch",
    )
    controlled_log = """    log_format p8_safe '$msec $request_method $uri $status $sent_http_retry_after';
    access_log /dev/stdout p8_safe;"""
    expected_proxy = (
        (ROOT / "infra/proxy/nginx.conf")
        .read_text()
        .replace("    access_log /dev/stdout;", controlled_log)
    )
    require(
        nginx.read_text() == expected_proxy,
        "controlled nginx routes differ from the approved configuration",
    )
    for name in ("backend", "worker", "fixture"):
        item = services[name]
        env = dict(pair.split("=", 1) for pair in item["Config"]["Env"])
        require(
            not env.get("GIGACHAT_CREDENTIALS"), f"provider credentials present: {name}"
        )
        if name != "fixture":
            require(
                env.get("LLM_PROVIDER_FACTORY") == "p8_controlled.factory"
                and env.get("AIINTERVIEW_STT_URL")
                == "http://fixture:8765/v1/transcriptions",
                f"unexpected fake adapter settings: {name}",
            )
        if name == "worker":
            require(
                env.get("P8_QA_LLM_MODE") == profile,
                "controlled worker profile mismatch",
            )
        if name == "fixture":
            require(
                item["Config"]["Entrypoint"] == ["python", "/app/p8_controlled.py"]
                and env.get("P8_QA_STT_MODE") == "normal"
                and env.get("P8_QA_MEASURE_SIGNAL") == "0",
                "controlled STT profile mismatch",
            )
        if name in {"worker", "fixture"}:
            require(
                has_read_only_mount(item, "/app/p8_controlled.py", fake),
                f"fake adapter mount mismatch: {name}",
            )
    return services


def has_read_only_mount(container, target, source):
    return any(
        m["Destination"] == target
        and not m["RW"]
        and Path(m["Source"]).resolve() == source.resolve()
        for m in container["Mounts"]
    )


def verify_device(serial):
    adb = [str(Path(os.environ["ANDROID_HOME"]) / "platform-tools/adb"), "-s", serial]
    require(
        run([*adb, "emu", "avd", "name"]).splitlines()[:1] == [DEVICE_AVD],
        "wrong device QA AVD",
    )
    require(
        run([*adb, "shell", "getprop", "ro.build.version.sdk"]) == "35"
        and run([*adb, "shell", "getprop", "ro.product.cpu.abi"]) == "arm64-v8a"
        and run([*adb, "shell", "getprop", "sys.boot_completed"]) == "1",
        "wrong Android image or boot state",
    )
    require(
        run([*adb, "shell", "settings", "get", "global", "http_proxy"])
        in {"null", ":0", ""},
        "ADB reports a global HTTP proxy",
    )


def verify_before_install(app, controlled, profile, serial, receipt):
    exact_origin()
    verify_device(serial)
    driver_sha = verify_harness(app)
    stage, sources = verify_staging(app)
    build = app / "build/flutter/build"
    apk = build / "app/outputs/flutter-apk/app-debug.apk"
    input_zip = (
        build
        / "serious_python_android/intermediates/assets/debug/mergeDebugAssets/app.zip"
    )
    tools = sorted(Path(os.environ["ANDROID_HOME"]).glob("build-tools/*/aapt"))
    require(tools, "Android build-tools aapt missing")
    manifest = run([str(tools[-1]), "dump", "badging", str(apk)])
    require(
        "package: name='dev.redcollar.aiinterview_mobile'" in manifest
        and "application-debuggable" in manifest.splitlines(),
        "unexpected package or non-debug APK",
    )
    apk_sha, zip_sha = verify_bundle(apk, input_zip, stage, sources, CA.read_bytes())
    verify_stack(controlled, profile)
    with receipt.open("x") as output:
        output.write(
            f"P8_A07_APK_VERIFIED profile={profile} apk={apk_sha} app_zip={zip_sha} driver={driver_sha}\n"
        )


def pytest_configure():
    from flet.testing.remote_tester import RemoteTester

    exact_origin()
    expected = {
        "FLET_TEST_DEVICE_MODE": "1",
        "FLET_TEST_PLATFORM": "android",
        "FLET_TEST_DEVICE": os.environ["P8_A07_SERIAL"],
        "FLET_TEST_FLUTTER_APP_DIR": os.environ["P8_A07_HARNESS"],
        "FLET_TEST_DISABLE_FVM": "1",
    }
    for key, value in expected.items():
        require(
            os.environ.get(key) == value,
            f"unexpected device fixture configuration: {key}",
        )
    flutter = os.environ.get("FLET_TEST_FLUTTER_EXE")
    require(
        flutter
        and Path(flutter).resolve() == Path(os.environ["P8_A07_FLUTTER"]).resolve(),
        "Flet did not select the verified Flutter executable",
    )
    teardown = RemoteTester.teardown

    async def record_teardown(tester, timeout=None):
        require(tester.is_connected(), "A07 RemoteTester disconnected before teardown")
        await asyncio.wait_for(teardown(tester, timeout=timeout), timeout=10)
        print("P8_A07_TEARDOWN_ACK", flush=True)

    RemoteTester.teardown = record_teardown


def pytest_collection_finish(session):
    items = [item.name for item in session.items]
    require(
        items == [os.environ["P8_A07_TEST_NAME"]],
        "A07 requires exactly one expected scenario",
    )


def verify_run_log(log, profile, receipt):
    require(
        re.fullmatch(
            rf"P8_A07_APK_VERIFIED profile={profile} apk=[0-9a-f]{{64}} "
            r"app_zip=[0-9a-f]{64} driver=[0-9a-f]{64}",
            receipt.strip(),
        ),
        "pre-install APK verification receipt missing or invalid",
    )
    required = (
        r"Started remote tester on 127\.0\.0\.1:\d+",
        r"P8_A07_TEARDOWN_ACK",
        r"All tests passed!",
        r"Flutter test process has exited \(code 0\)",
        r"(?:^|\s)1 passed(?:\s|$)",
    )
    for pattern in required:
        require(
            len(re.findall(pattern, log, re.MULTILINE)) == 1,
            f"missing or duplicate evidence: {pattern}",
        )
    require(
        not re.search(r"Tester teardown failed|did not exit in time|\d+ skipped", log),
        "A07 process did not complete normally",
    )


def container_logs(container, start, end):
    return run(
        [
            *DOCKER,
            "logs",
            "--timestamps",
            "--since",
            start,
            "--until",
            end,
            container["Id"],
        ],
        merge_stderr=True,
    )


def audit_window(evidence, start, end, before, after):
    controlled_rows = []
    summary = [f"window_start={start}\nwindow_end={end}"]
    counts = {}
    main_writes = 0
    controlled_unexpected_http = 0
    for role, container in before.items():
        info = after[role]
        keys = ("Id", "RestartCount")
        stable = all(container[key] == info[key] for key in keys) and (
            container["State"]["StartedAt"] == info["State"]["StartedAt"]
        )
        summary.append(
            f"{role} container={container['Id'][:12]} restart_count={container['RestartCount']} stable={stable}"
        )
        raw = container_logs(container, start, end)
        if role.endswith("worker"):
            targets = re.findall(r"HTTP Request: [A-Z]+ (https?://\S+)", raw)
            counts[role] = len(targets)
            summary.append(f"{role} outgoing_http={counts[role]}")
            if role == "controlled-worker":
                controlled_unexpected_http = sum(
                    url != "http://fixture:8765/v1/transcriptions" for url in targets
                )
                summary.append(f"{role} unexpected_http={controlled_unexpected_http}")
            continue
        if role == "controlled-proxy":
            rows = re.findall(
                r"(?m)^\S+ (\d+\.\d+) (GET|POST|DELETE|PUT|PATCH) (\S+) ([1-5]\d\d)(?: |$)",
                raw,
            )
            controlled_rows = [
                (method, path, status) for _, method, path, status in rows
            ]
            counts[role] = len(controlled_rows)
            (evidence / "controlled-https.txt").write_text(
                "".join(
                    f"{stamp} {method} {redact_route(path)} {status}\n"
                    for stamp, method, path, status in rows
                )
            )
        else:
            rows = re.findall(
                r'(?m)^\S+ .*?"(GET|POST|DELETE|PUT|PATCH) (/api/v1/[^ ]*) HTTP/[^\"]+" ([1-5]\d\d)',
                raw,
            )
            counts[role] = len(rows)
            main_writes = sum(
                method == "POST"
                and (path == "/api/v1/auth/register" or path.endswith("/submit"))
                for method, path, _ in rows
            )
            routes = Counter(
                (method, redact_route(path), status) for method, path, status in rows
            )
            summary.extend(
                f"main-proxy {method} {route} {status} count={count}"
                for (method, route, status), count in sorted(routes.items())
            )
        summary.append(f"{role} requests={counts[role]}")
    (evidence / "window-audit.txt").write_text("\n".join(summary) + "\n")
    require(
        all(
            line.endswith("stable=True")
            for line in summary
            if " restart_count=" in line
        ),
        "proxy or worker restarted within the audit window",
    )
    require(
        main_writes == counts["main-worker"] == 0,
        "main traffic requires separate attribution",
    )
    require(
        controlled_unexpected_http == 0, "unexpected controlled worker HTTP destination"
    )
    require(
        len(
            [
                row
                for row in controlled_rows
                if row[0] == "POST" and row[1].endswith("/submit")
            ]
        )
        > 0,
        "controlled submit evidence is missing",
    )
    return controlled_rows


def redact_route(path):
    parts = path.split("?", 1)[0].split("/")
    allowed = {
        "",
        "api",
        "v1",
        "health",
        "live",
        "ready",
        "auth",
        "register",
        "login",
        "logout",
        "refresh",
        "consents",
        "catalog",
        "interviews",
        "active",
        "items",
        "answers",
        "submit",
        "retry",
        "skip",
        "finish",
        "me",
        "statistics",
        "audio",
    }
    return "/".join(part if part in allowed else ":id" for part in parts)


def verify_unavailable_jobs(backend, rows, evidence):
    from uuid import UUID

    actions = {"submit": [], "retry": []}
    for method, route, status in rows:
        match = re.fullmatch(r"/api/v1/answers/([a-f0-9-]{36})/(submit|retry)", route)
        if match and method == "POST" and status == "202":
            actions[match[2]].append(str(UUID(match[1])))
    submitted, retried = actions["submit"], actions["retry"]
    require(
        len(set(submitted)) == len(submitted) == 2 and retried == submitted[:1],
        "unexpected text, retry or voice submit sequence",
    )
    probe = f"""
import json
from django.db import connection, transaction
from apps.interviews.models import Answer
with transaction.atomic():
    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
    result = []
    for answer_id in {submitted!r}:
        answer = Answer.objects.get(pk=answer_id)
        jobs = list(answer.jobs.order_by("stage", "attempt").values_list(
            "stage", "attempt", "state", "error_code", "oauth_attempts"
        ))
        result.append([answer.input_type, jobs])
    print(json.dumps(result))
"""
    text, voice = json.loads(
        run(
            [
                *DOCKER,
                "exec",
                backend["Id"],
                "python",
                "manage.py",
                "shell",
                "--verbosity",
                "0",
                "-c",
                probe,
            ]
        )
    )
    (evidence / "terminal-jobs.json").write_text(
        json.dumps({"text": text, "voice": voice}, indent=2) + "\n"
    )
    require(
        text[0] == "text"
        and [job[:3] for job in text[1]]
        == [["evaluation", 1, "failed"], ["evaluation", 2, "failed"]],
        "text or retry evaluation did not reach failed",
    )
    require(
        voice[0] == "audio"
        and [job[:3] for job in voice[1]]
        == [["evaluation", 1, "failed"], ["transcription", 1, "completed"]],
        "controlled voice jobs did not reach their expected states",
    )
    require(
        all(job[4] == 0 for job in text[1] + voice[1]),
        "controlled jobs recorded OAuth attempts",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qa-app", type=Path, required=True)
    parser.add_argument("--profile", choices=SCENARIOS, required=True)
    parser.add_argument("--serial")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--verify-apk", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    exact_origin()
    app = args.qa_app.resolve(strict=True)
    private = ROOT / ".local/p8"
    require(app.is_relative_to(private), "use a private A07 provisioned project")
    controlled = Path((private / "controlled-path").read_text().strip()).resolve(
        strict=True
    )
    require(
        controlled.is_relative_to(private),
        "controlled stack must be in private P8 staging",
    )
    require(
        args.evidence is not None and re.fullmatch(r"emulator-\d+", args.serial or ""),
        "A07 requires an evidence directory and a QA emulator serial",
    )
    if args.verify_apk:
        verify_before_install(
            app,
            controlled,
            args.profile,
            args.serial,
            args.evidence / "bundle-verified.txt",
        )
        return
    require(importlib.metadata.version("flet") == "1.1.4", "A07 requires Flet 1.1.4")
    subprocess.run(
        [ROOT / "scripts/preflight", "--heavy"], check=True, cwd=ROOT, timeout=100
    )
    flutter = shutil.which("flutter")
    require(
        flutter
        and json.loads(run([flutter, "--version", "--machine"]))["frameworkVersion"]
        == "3.47.9",
        "A07 requires Flutter 3.47.9",
    )
    verify_device(args.serial)
    verify_harness(app)
    verify_staging(app)
    test_file, test_name = SCENARIOS[args.profile]
    require(
        (app / "tests" / test_file).read_bytes()
        == (ROOT / "mobile/tests" / test_file).read_bytes(),
        "QA scenario does not match the repository",
    )
    with (private / "a07.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        execute_scenario(args, app, controlled, test_file, test_name, flutter)


def execute_scenario(args, app, controlled, test_file, test_name, flutter):
    verify_stack(controlled, "normal")
    evidence = args.evidence.resolve()
    evidence.mkdir(mode=0o700, parents=True, exist_ok=False)
    host = app / "build/flutter"
    gradle = host / "android/app/build.gradle.kts"
    if GRADLE_GATE not in gradle.read_text():
        with gradle.open("a") as file:
            file.write(GRADLE_GATE)
    check = [
        sys.executable,
        str(HERE / "a07_runner.py"),
        "--verify-apk",
        "--qa-app",
        str(app),
        "--profile",
        args.profile,
        "--serial",
        args.serial,
        "--evidence",
        str(evidence),
    ]
    (host / "p8-verify-apk").write_text(
        "#!/bin/bash\nset -euo pipefail\nexec " + shlex.join(check) + "\n"
    )
    compose = [
        "bash",
        str(controlled / "compose-p8"),
        "up",
        "-d",
        "--no-deps",
        "--force-recreate",
        "--wait",
        "--wait-timeout",
        "60",
        "worker",
    ]
    if args.profile == "unavailable":
        # The finally block also runs if the recreation or its verification fails.
        require(
            (controlled / "compose-p8").is_file(), "controlled Compose launcher missing"
        )
    try:
        if args.profile == "unavailable":
            run(compose, env={**os.environ, "P8_QA_LLM_MODE": "unavailable"})
        stack = verify_stack(controlled, args.profile)
        observed = {
            "controlled-proxy": stack["proxy"],
            "controlled-worker": stack["worker"],
            "main-proxy": inspect_service("aiinterview", "proxy"),
            "main-worker": inspect_service("aiinterview", "worker"),
        }
        # This GET is sent directly, after confirming the controlled port owner.
        run(
            [
                "curl",
                "--fail",
                "--silent",
                "--noproxy",
                "*",
                "--cacert",
                str(CA),
                "--max-time",
                "10",
                "https://127.0.0.1:28766/health/live",
            ]
        )
        env = {
            **os.environ,
            "PYTHONPATH": str(HERE),
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "P8_A07_HARNESS": str(host),
            "P8_A07_SERIAL": args.serial,
            "P8_A07_FLUTTER": flutter,
            "P8_A07_TEST_NAME": test_name,
            "FLET_CLI_LOG_FORMAT": "plain",
            "CI": "true",
            "DART_SUPPRESS_ANALYTICS": "1",
            "P8_UI_SCREENSHOTS": str(evidence),
            "FLET_TEST_FLUTTER_EXE": flutter,
            "FLET_TEST_VERBOSE": "1",
            "FLET_TEST_START_TIMEOUT": "360",
        }
        env.pop("PYTEST_ADDOPTS", None)
        env.pop("PYTEST_PLUGINS", None)
        log = evidence / "device.log"
        start = now()
        exit_code = "interrupted"
        with log.open("x") as output:
            output.write(
                f"A07 start={start} profile={args.profile} avd={DEVICE_AVD} serial={args.serial} origin={ORIGIN}\n"
            )
            output.flush()
            command = [
                str(Path(sys.executable).with_name("flet")),
                "test",
                "android",
                "--device-id",
                args.serial,
                "--flutter-test-host",
                str(host),
                "--tests-dir",
                f"tests/{test_file}",
                "--",
                "-o",
                "addopts=",
                "-p",
                "no:cacheprovider",
                "-p",
                "pytest_asyncio.plugin",
                "-p",
                "flet.pytest_plugin",
                "-p",
                "a07_runner",
                "-k",
                test_name,
                "-q",
                "-rs",
                "-s",
            ]
            try:
                exit_code = run_device(command, app, env, output)
            finally:
                end = now()
                output.write(f"A07 end={end} pytest_exit={exit_code}\n")
        after = verify_stack(controlled, args.profile)
        observed_after = {
            "controlled-proxy": after["proxy"],
            "controlled-worker": after["worker"],
            "main-proxy": inspect_service("aiinterview", "proxy"),
            "main-worker": inspect_service("aiinterview", "worker"),
        }
        rows = audit_window(evidence, start, end, observed, observed_after)
        require(exit_code == 0, "A07 pytest failed")
        verify_run_log(
            log.read_text(),
            args.profile,
            (evidence / "bundle-verified.txt").read_text(),
        )
        if args.profile == "unavailable":
            verify_unavailable_jobs(after["backend"], rows, evidence)
    finally:
        if args.profile == "unavailable":
            run(compose, env={**os.environ, "P8_QA_LLM_MODE": "normal"})
            verify_stack(controlled, "normal")
            (evidence / "worker-restored.txt").write_text(
                f"{now()} worker profile=normal verified\n"
            )


def run_device(command, app, env, output):
    with subprocess.Popen(
        command,
        cwd=app,
        env=env,
        stdout=output,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    ) as process:
        try:
            return process.wait(timeout=900)
        except (KeyboardInterrupt, subprocess.TimeoutExpired):
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            raise


if __name__ == "__main__":
    os.umask(0o077)
    signal.signal(signal.SIGTERM, signal.getsignal(signal.SIGINT))
    try:
        main()
    except KeyboardInterrupt:
        print("A07 interrupted", file=sys.stderr)
        sys.exit(130)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"A07 stopped: {error}", file=sys.stderr)
        sys.exit(2)
