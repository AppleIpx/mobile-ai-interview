import fcntl
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from native_stt import server


class FakeSocket:
    def __init__(self, request):
        self.input = io.BytesIO(request)
        self.output = bytearray()
    def makefile(self, *args, **kwargs):
        return self.input
    def sendall(self, value):
        self.output.extend(value)
    def settimeout(self, value):
        pass


def request(method='POST', path='/v1/transcriptions', body=b'', headers=None):
    fields = {'Content-Length': str(len(body)), **(headers or {})}
    raw = (f'{method} {path} HTTP/1.1\r\nHost: localhost\r\n' +
           ''.join(f'{k}: {v}\r\n' for k, v in fields.items()) + '\r\n').encode() + body
    sock = FakeSocket(raw)
    server.Handler(sock, ('127.0.0.1', 1234), None)
    head, payload = bytes(sock.output).split(b'\r\n\r\n', 1)
    lines = head.decode().split('\r\n')
    return int(lines[0].split()[1]), dict(line.split(': ', 1) for line in lines[1:]), json.loads(payload)


def multipart(job=None, audio=b'test'):
    job = job or str(uuid.uuid4())
    body = (f'--x\r\nContent-Disposition: form-data; name="job_id"\r\n\r\n{job}\r\n'
            '--x\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n'
            'Content-Type: audio/wav\r\n\r\n').encode() + audio + b'\r\n--x--\r\n'
    return job, body


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fd = os.open(Path(self.tmp.name) / 'lock', os.O_CREAT | os.O_RDWR, 0o600)
        self.addCleanup(os.close, self.fd)
        self.patches = [patch.object(server, 'TOKEN', 'secret'), patch.object(server, 'LOCK_FD', self.fd),
                        patch.object(server, 'TEMP_ROOT', Path(self.tmp.name)),
                        patch.object(server, 'MODEL', SimpleNamespace(transcribe=lambda path, timeout: 'привет'))]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.headers = {'Authorization': 'Bearer secret', 'Content-Type': 'multipart/form-data; boundary=x'}

    def test_auth_health(self):
        self.assertEqual(request('GET', '/health')[0], 200)
        self.assertEqual(request()[0], 401)
        self.assertEqual(request(headers={'Authorization': 'Bearer wrong'})[0], 401)

    def test_success_and_cleanup(self):
        job, body = multipart()
        with patch.object(server, 'prepare'):
            status, _, data = request(body=body, headers=self.headers)
        self.assertEqual((status, data), (200, {'job_id': job, 'text': 'привет'}))
        self.assertEqual([x.name for x in Path(self.tmp.name).iterdir()], ['lock'])

    def test_invalid_and_error_cleanup(self):
        _, body = multipart(job='not-a-uuid')
        self.assertEqual(request(body=body, headers=self.headers)[0], 400)
        _, body = multipart()
        with patch.object(server, 'prepare', side_effect=ValueError):
            self.assertEqual(request(body=body, headers=self.headers)[0], 400)
        with patch.object(server, 'prepare', side_effect=RuntimeError):
            self.assertEqual(request(body=body, headers=self.headers)[0], 500)
        self.assertEqual([x.name for x in Path(self.tmp.name).iterdir()], ['lock'])

    def test_model_failure_is_server_error(self):
        _, body = multipart()
        model = SimpleNamespace(transcribe=lambda *_: (_ for _ in ()).throw(RuntimeError('model failed')))
        with patch.object(server, 'prepare'), patch.object(server, 'MODEL', model):
            status, _, result = request(body=body, headers=self.headers)
        self.assertEqual((status, result), (500, {'error': 'STT_FAILED'}))
        self.assertEqual([x.name for x in Path(self.tmp.name).iterdir()], ['lock'])

    def test_timeout_and_cleanup(self):
        _, body = multipart()
        with patch.object(server, 'prepare', side_effect=subprocess.TimeoutExpired('ffmpeg', 1)):
            self.assertEqual(request(body=body, headers=self.headers)[0], 504)
        self.assertEqual([x.name for x in Path(self.tmp.name).iterdir()], ['lock'])

    def test_busy_thread_and_process_lock(self):
        server.SLOT.acquire()
        try:
            status, headers, _ = request(headers=self.headers)
            self.assertEqual((status, headers['Retry-After']), (429, '1'))
        finally:
            server.SLOT.release()
        other = os.open(Path(self.tmp.name) / 'lock', os.O_RDWR)
        try:
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(request(headers=self.headers)[0], 429)
        finally:
            os.close(other)


class AudioTests(unittest.TestCase):
    def test_prepare(self):
        probe = {'format': {'format_name': 'wav', 'duration': '180'},
                 'streams': [{'codec_type': 'audio', 'codec_name': 'pcm_s16le'}]}
        decoded = SimpleNamespace(getnchannels=lambda: 1, getframerate=lambda: 16000,
                                  getsampwidth=lambda: 2, getnframes=lambda: 2880000)
        with patch.object(server, 'run_tool', side_effect=[SimpleNamespace(stdout=json.dumps(probe).encode()), None]) as run, \
             patch.object(server.wave, 'open') as wave_open:
            wave_open.return_value.__enter__.return_value = decoded
            server.prepare(Path('/tmp/input'), Path('/tmp/output'))
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[1].args[0][0], 'ffmpeg')
        self.assertIn('file,pipe', run.call_args_list[1].args[0])
        probe['format']['duration'] = '180.01'
        with patch.object(server, 'run_tool', return_value=SimpleNamespace(stdout=json.dumps(probe).encode())):
            with self.assertRaises(ValueError):
                server.prepare(Path('/tmp/input'), Path('/tmp/output'))

    def test_decoded_audio_duration_is_checked(self):
        probe = {'format': {'format_name': 'wav', 'duration': '1'},
                 'streams': [{'codec_type': 'audio', 'codec_name': 'pcm_s16le'}]}
        decoded = SimpleNamespace(getnchannels=lambda: 1, getframerate=lambda: 16000,
                                  getsampwidth=lambda: 2, getnframes=lambda: 2880001)
        with patch.object(server, 'run_tool', side_effect=[SimpleNamespace(stdout=json.dumps(probe).encode()), None]), \
             patch.object(server.wave, 'open') as wave_open:
            wave_open.return_value.__enter__.return_value = decoded
            with self.assertRaises(ValueError):
                server.prepare(Path('/tmp/input'), Path('/tmp/output'))

    def test_real_ffmpeg_wav(self):
        import shutil
        if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
            self.skipTest('ffmpeg/ffprobe unavailable')
        with tempfile.TemporaryDirectory() as tmp:
            source, target = Path(tmp) / 'in.wav', Path(tmp) / 'out.wav'
            with wave.open(str(source), 'wb') as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(16000)
                audio.writeframes(b'\x00\x00' * 1600)
            server.prepare(source, target)
            with wave.open(str(target), 'rb') as audio:
                self.assertEqual(audio.getnframes(), 1600)


class ProcessTests(unittest.TestCase):
    def test_lock_released_after_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'lock'
            code = 'import fcntl,os,sys,time; f=os.open(sys.argv[1],os.O_CREAT|os.O_RDWR,0o600); fcntl.flock(f,fcntl.LOCK_EX); print("locked",flush=True); time.sleep(60)'
            child = subprocess.Popen([sys.executable, '-c', code, str(path)], stdout=subprocess.PIPE)
            try:
                self.assertEqual(child.stdout.readline(), b'locked\n')
                fd = os.open(path, os.O_RDWR)
                try:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    child.kill()
                    child.wait()
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    os.close(fd)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
                child.stdout.close()

    def test_inherited_lock_survives_parent_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'lock'
            ready = Path(tmp) / 'ready'
            child_code = ('import os,sys,time; open(sys.argv[1],"w").close(); '
                          'time.sleep(1)')
            parent_code = ('import fcntl,os,subprocess,sys,time; '
                           'fd=os.open(sys.argv[1],os.O_CREAT|os.O_RDWR,0o600); '
                           'fcntl.flock(fd,fcntl.LOCK_EX); '
                           'subprocess.Popen([sys.executable,"-c",sys.argv[3],sys.argv[2]],pass_fds=(fd,)); '
                           'print("started",flush=True); time.sleep(60)')
            parent = subprocess.Popen([sys.executable, '-c', parent_code, str(path), str(ready), child_code], stdout=subprocess.PIPE)
            fd = None
            try:
                self.assertEqual(parent.stdout.readline(), b'started\n')
                limit = time.monotonic() + 5
                while not ready.exists() and time.monotonic() < limit:
                    time.sleep(.01)
                self.assertTrue(ready.exists())
                parent.kill()
                parent.wait()
                fd = os.open(path, os.O_RDWR)
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                limit = time.monotonic() + 5
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= limit:
                            self.fail('lock not released after child exit')
                        time.sleep(.02)
            finally:
                if parent.poll() is None:
                    parent.kill()
                    parent.wait()
                parent.stdout.close()
                if fd is not None:
                    os.close(fd)

    def test_worker_stops_after_supervisor_crash_during_inference(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / 'faster_whisper.py').write_text(
                'import os,time\nclass WhisperModel:\n'
                ' def __init__(self,*a,**kw): pass\n'
                ' def transcribe(self,*a,**kw):\n'
                '  open(os.environ["MARKER"],"w").close()\n'
                '  time.sleep(30)\n'
                '  return [],None\n')
            lock = directory / 'lock'
            marker = directory / 'started'
            code = ("import fcntl,os,subprocess,sys,time,json; "
                    "fd=os.open(sys.argv[1],os.O_CREAT|os.O_RDWR,0o600); "
                    "fcntl.flock(fd,fcntl.LOCK_EX); "
                    "p=subprocess.Popen([sys.executable,'-m','native_stt.worker','unused',str(os.getpid())],"
                    "stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,pass_fds=(fd,)); "
                    "p.stdin.write(b'{\"path\":\"x\"}\\n'); p.stdin.flush(); time.sleep(60)")
            env = dict(os.environ, PYTHONPATH=tmp + os.pathsep + str(server.ROOT), MARKER=str(marker))
            parent = subprocess.Popen([sys.executable, '-c', code, str(lock)], env=env)
            fd = None
            try:
                limit = time.monotonic() + 5
                while not marker.exists() and time.monotonic() < limit:
                    time.sleep(.02)
                self.assertTrue(marker.exists(), 'inference did not begin')
                parent.kill()
                parent.wait()
                fd = os.open(lock, os.O_RDWR)
                limit = time.monotonic() + 5
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= limit:
                            self.fail('orphan inference still holds lock')
                        time.sleep(.02)
            finally:
                if parent.poll() is None:
                    parent.kill()
                    parent.wait()
                if fd is not None:
                    os.close(fd)

    def test_inference_timeout_kills_and_restarts(self):
        with tempfile.TemporaryDirectory() as tmp:
            fd = os.open(Path(tmp) / 'lock', os.O_CREAT | os.O_RDWR, 0o600)
            worker = server.InferenceWorker('unused', fd)
            real_popen = subprocess.Popen
            # A lightweight stand-in reads requests in a persistent subprocess.
            code = ('import sys,time,json\nprint(json.dumps({"ready": True}),flush=True)\nfor line in sys.stdin:\n'
                    ' d=json.loads(line)\n if d["path"] == "slow": time.sleep(10)\n'
                    ' print(json.dumps({"text": "ok"}),flush=True)\n')
            def fake_popen(args, **kwargs):
                return real_popen([sys.executable, '-u', '-c', code], **kwargs)
            try:
                with patch.object(server.subprocess, 'Popen', side_effect=fake_popen):
                    self.assertEqual(worker.transcribe('one', 5), 'ok')
                    first = worker.process.pid
                    self.assertEqual(worker.transcribe('two', 5), 'ok')
                    self.assertEqual(worker.process.pid, first)
                    with self.assertRaises(subprocess.TimeoutExpired):
                        worker.transcribe('slow', 0.1)
                    self.assertIsNone(worker.process)
                    self.assertEqual(worker.transcribe('three', 5), 'ok')
                    self.assertNotEqual(worker.process.pid, first)
            finally:
                worker.stop()
                os.close(fd)

if __name__ == '__main__':
    unittest.main()
