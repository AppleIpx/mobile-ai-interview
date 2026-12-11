import importlib.util
import io
import zipfile
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('verify_apk', Path(__file__).parents[2] / 'scripts/verify-apk.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
@pytest.fixture(scope="module")
def ca(tmp_path_factory):
    import subprocess
    folder = tmp_path_factory.mktemp("cert")
    cert = folder / "ca.crt"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=test", "-keyout", str(folder / "key"), "-out", str(cert), "-days", "1"], check=True, capture_output=True)
    return cert.read_bytes()

MANIFEST = 'A: android:allowBackup(0x01010280)=(type 0x12)0x0\nA: android:fullBackupContent(0x010104eb)=(type 0x12)0x0\nA: android:usesCleartextTraffic(0x010104ec)=(type 0x12)0x0\n'


def make_apk(path, entries):
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, 'w') as archive:
        for name, value in entries.items():
            archive.writestr(name, value)
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('assets/app.zip', payload.getvalue())


@pytest.mark.parametrize('entries,manifest', [
    ({}, MANIFEST),
    ({'aiinterview/ca.crt': b'CA'}, MANIFEST.replace('0x0', '0x1')),
    ({'aiinterview/ca.crt': ca, 'tests/test_secret.py': ''}, MANIFEST),
    ({'aiinterview/ca.crt': ca, 'config.txt': '-----BEGIN PRIVATE KEY-----'}, MANIFEST),
    ({'aiinterview/ca.crt': ca, 'credentials.json': '{}'}, MANIFEST),
])
def test_invalid_apk_rejected(tmp_path, entries, manifest, ca):
    if "aiinterview/ca.crt" in entries:
        entries = {**entries, "aiinterview/ca.crt": ca}
    path = tmp_path / 'app.apk'
    make_apk(path, entries)
    with pytest.raises(ValueError):
        module.verify(str(path), manifest, ca)


def test_valid_apk(tmp_path, ca):
    path = tmp_path / 'app.apk'
    make_apk(path, {'aiinterview/ca.crt': ca, 'main.py': 'pass'})
    module.verify(str(path), MANIFEST, ca)

@pytest.mark.parametrize('content', [
    b'-----BEGIN OPENSSH PRIVATE KEY-----',
    b'-----BEGIN ENCRYPTED PRIVATE KEY-----',
    b'AKIA' + b'A' * 16,
    b'ghp_' + b'X' * 36,
    b'client_secret="thisIsAnExampleSecret987"',
    b'openssh-key-v1\x00',
])
def test_secret_content_rejected_for_arbitrary_filename(tmp_path, content, ca):
    path = tmp_path / 'app.apk'
    make_apk(path, {'aiinterview/ca.crt': ca, 'arbitrary.bin': content})
    with pytest.raises(ValueError):
        module.verify(str(path), MANIFEST, ca)


def test_der_private_key_with_arbitrary_filename(tmp_path, ca):
    import subprocess
    key = subprocess.run(['openssl', 'genpkey', '-algorithm', 'ED25519', '-outform', 'DER'], check=True, capture_output=True).stdout
    path = tmp_path / 'app.apk'
    make_apk(path, {'aiinterview/ca.crt': ca, 'arbitrary.bin': key})
    with pytest.raises(ValueError):
        module.verify(str(path), MANIFEST, ca)


def test_json_credential_in_unrelated_file_rejected(tmp_path, ca):
    path = tmp_path / 'app.apk'
    make_apk(path, {'aiinterview/ca.crt': ca, 'settings.dat': '{"client_secret": "exampleSecretValue123456"}'})
    with pytest.raises(ValueError):
        module.verify(str(path), MANIFEST, ca)

@pytest.mark.parametrize('bad_ca,bad_manifest', [
    (b'not a certificate', MANIFEST),
    (None, MANIFEST.replace('A: android:fullBackupContent(0x010104eb)=(type 0x12)0x0\n', '')),
    (None, MANIFEST.replace('fullBackupContent(0x010104eb)=(type 0x12)0x0', 'fullBackupContent(0x010104eb)=(type 0x12)0x1')),
])
def test_invalid_ca_or_backup_manifest(tmp_path, ca, bad_ca, bad_manifest):
    path = tmp_path / 'app.apk'
    make_apk(path, {'aiinterview/ca.crt': bad_ca if bad_ca else ca})
    with pytest.raises(ValueError):
        module.verify(str(path), bad_manifest, ca)


def test_different_ca_rejected(tmp_path, ca):
    import subprocess
    folder = tmp_path / 'other'
    folder.mkdir()
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=other', '-keyout', str(folder / 'key'), '-out', str(folder / 'ca'), '-days', '1'], check=True, capture_output=True)
    path = tmp_path / 'app.apk'
    make_apk(path, {'aiinterview/ca.crt': (folder / 'ca').read_bytes()})
    with pytest.raises(ValueError):
        module.verify(str(path), MANIFEST, ca)


def test_extra_valid_certificate_rejected(tmp_path, ca):
    import subprocess
    folder = tmp_path / 'extra'
    folder.mkdir()
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=extra', '-keyout', str(folder / 'key'), '-out', str(folder / 'ca'), '-days', '1'], check=True, capture_output=True)
    path = tmp_path / 'app.apk'
    make_apk(path, {'aiinterview/ca.crt': ca + (folder / 'ca').read_bytes()})
    with pytest.raises(ValueError):
        module.verify(str(path), MANIFEST, ca)


def test_trailing_ca_junk_rejected(tmp_path, ca):
    path = tmp_path / 'app.apk'
    make_apk(path, {'aiinterview/ca.crt': ca + b'extra'})
    with pytest.raises(ValueError):
        module.verify(str(path), MANIFEST, ca)


def test_extra_der_inside_single_pem_is_rejected(tmp_path, ca):
    import base64
    import re
    body = re.search(rb'-----BEGIN CERTIFICATE-----\s+(.*?)-----END CERTIFICATE-----', ca, re.S).group(1)
    der = base64.b64decode(re.sub(rb'\s+', b'', body))
    appended = base64.encodebytes(der + b'extra bytes')
    path = tmp_path / 'app.apk'
    make_apk(path, {'aiinterview/ca.crt': b'-----BEGIN CERTIFICATE-----\n' + appended + b'-----END CERTIFICATE-----\n'})
    with pytest.raises(ValueError):
        module.verify(str(path), MANIFEST, ca)
