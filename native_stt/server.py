"""Local, single-slot transcription service. Run with python -m native_stt.server."""
import fcntl
import hmac
import json
import logging
import os
from pathlib import Path
import shutil
import select
import sys
import time
import subprocess
import tempfile
import threading
import uuid
import wave
from email.parser import BytesParser
from email.policy import default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_AUDIO = 20 * 1024 * 1024
MAX_BODY = MAX_AUDIO + 65536
ROOT = Path(__file__).resolve().parent.parent
TEMP_ROOT = Path(os.environ.get('STT_TEMP_DIR', str(ROOT / 'native_stt' / '.tmp')))
SLOT = threading.Lock()
MODEL = None
TOKEN = ''
# Deadline is deliberately shorter than the client's 600-second read timeout.
REQUEST_TIMEOUT = 570
LOCK_PATH = ROOT / 'native_stt' / '.stt.lock'
LOCK_FD = None


def open_lock():
    # Never unlink this file: replacing the inode would split the lock domain.
    fd = os.open(LOCK_PATH, os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    os.set_inheritable(fd, False)
    return fd


class InferenceWorker:
    def __init__(self, model_path, lock_fd):
        self.model_path = model_path
        self.lock_fd = lock_fd
        self.process = None
        self.buffer = b''
        self.ready = False

    def stop(self):
        process, self.process = self.process, None
        self.ready = False
        self.buffer = b''
        if process is not None:
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stdin.close()
            process.stdout.close()

    def _receive(self, deadline):
        while b'\n' not in self.buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.process.stdout], [], [], remaining)[0]:
                raise subprocess.TimeoutExpired('inference', 0)
            chunk = os.read(self.process.stdout.fileno(), 65536)
            if not chunk:
                raise RuntimeError('inference process stopped')
            self.buffer += chunk
            if len(self.buffer) > 1024 * 1024:
                raise RuntimeError('inference response too large')
        line, self.buffer = self.buffer.split(b'\n', 1)
        try:
            return json.loads(line)
        except (ValueError, UnicodeError) as exc:
            raise RuntimeError('invalid inference response') from exc

    def start(self, deadline):
        if self.process is not None and self.process.poll() is None:
            return
        self.stop()
        self.process = subprocess.Popen(
            [sys.executable, '-m', 'native_stt.worker', str(self.model_path), str(os.getpid())],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            pass_fds=(self.lock_fd,), bufsize=0)
        try:
            if self._receive(deadline) != {'ready': True}:
                raise RuntimeError('inference initialization failed')
            self.ready = True
        except Exception:
            self.stop()
            raise

    def transcribe(self, path, timeout):
        if timeout <= 0:
            raise subprocess.TimeoutExpired('inference', timeout)
        deadline = time.monotonic() + timeout
        try:
            self.start(deadline)
            self.process.stdin.write((json.dumps({'path': str(path)}) + '\n').encode())
            result = self._receive(deadline)
            if not isinstance(result.get('text'), str):
                raise RuntimeError('inference failed')
            return result['text']
        except Exception:
            # Never unlock until the process has actually stopped.
            self.stop()
            raise


def run_tool(args, timeout=30):
    return subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=timeout, check=True)


def prepare(source, target, deadline=None):
    def budget(maximum):
        remaining = maximum if deadline is None else min(maximum, deadline - time.monotonic())
        if remaining <= 0:
            raise subprocess.TimeoutExpired("audio processing", 0)
        return remaining
    probe = run_tool(['ffprobe', '-v', 'error', '-protocol_whitelist', 'file,pipe',
                      '-format_whitelist', 'mov,wav,aac',
                      '-show_entries', 'format=format_name,duration:stream=codec_type,codec_name',
                      '-of', 'json', str(source)], timeout=budget(30))
    info = json.loads(probe.stdout)
    formats = set(info['format']['format_name'].split(','))
    streams = info.get('streams', [])
    audio = [s for s in streams if s.get('codec_type') == 'audio']
    duration = float(info['format']['duration'])
    if not 0 < duration <= 180 or len(audio) != 1 or len(streams) != 1:
        raise ValueError('invalid audio')
    codec = audio[0].get('codec_name', '')
    if not ((formats & {'mov', 'mp4', 'm4a', 'aac'} and codec == 'aac') or
            ('wav' in formats and codec.startswith('pcm_'))):
        raise ValueError('invalid format')
    run_tool(['ffmpeg', '-nostdin', '-v', 'error', '-protocol_whitelist', 'file,pipe',
              '-format_whitelist', 'mov,wav,aac', '-threads', '1', '-i', str(source), '-map', '0:a:0', '-vn', '-ac', '1',
              '-ar', '16000', '-c:a', 'pcm_s16le', '-threads', '1', '-fs', '5800000',
              '-y', str(target)], timeout=budget(60))
    with wave.open(str(target), 'rb') as decoded:
        if (decoded.getnchannels() != 1 or decoded.getframerate() != 16000
                or decoded.getsampwidth() != 2 or not 0 < decoded.getnframes() <= 180 * 16000):
            raise ValueError('invalid decoded audio')


class Handler(BaseHTTPRequestHandler):
    timeout = 30
    def log_message(self, fmt, *args):
        pass

    def respond(self, status, value, headers=None):
        body = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == '/health':
            ready = MODEL is not None and (not isinstance(MODEL, InferenceWorker) or
                                           MODEL.ready and MODEL.process is not None and MODEL.process.poll() is None)
            self.respond(200 if ready else 503, {'status': 'ok' if ready else 'unavailable'})
        else:
            self.respond(404, {'error': 'NOT_FOUND'})

    def do_POST(self):
        if self.path != '/v1/transcriptions':
            return self.respond(404, {'error': 'NOT_FOUND'})
        supplied = self.headers.get('Authorization', '')
        if not hmac.compare_digest(supplied.encode(), ('Bearer ' + TOKEN).encode()):
            self.close_connection = True
            return self.respond(401, {'error': 'UNAUTHORIZED'})
        deadline = time.monotonic() + REQUEST_TIMEOUT
        if not SLOT.acquire(blocking=False):
            self.close_connection = True
            return self.respond(429, {'error': 'BUSY'}, {'Retry-After': '1'})
        locked = False
        try:
            try:
                fcntl.flock(LOCK_FD, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
            except BlockingIOError:
                self.close_connection = True
                return self.respond(429, {'error': 'BUSY'}, {'Retry-After': '1'})
            length = int(self.headers.get('Content-Length', '0'))
            if length <= 0 or length > MAX_BODY:
                self.close_connection = True
                return self.respond(413, {'error': 'AUDIO_TOO_LARGE'})
            content_type = self.headers.get('Content-Type', '')
            if not content_type.lower().startswith('multipart/form-data;'):
                raise ValueError('content type')
            chunks = []
            remaining = length
            while remaining:
                timeout = deadline - time.monotonic()
                if timeout <= 0:
                    raise subprocess.TimeoutExpired('upload', REQUEST_TIMEOUT)
                self.connection.settimeout(min(timeout, 30))
                chunk = self.rfile.read1(min(remaining, 65536))
                if not chunk:
                    raise ValueError('incomplete')
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b''.join(chunks)
            message = BytesParser(policy=default).parsebytes(
                b'Content-Type: ' + content_type.encode('ascii') + b'\r\nMIME-Version: 1.0\r\n\r\n' + raw)
            if not message.is_multipart() or message.defects:
                raise ValueError('multipart')
            parts = list(message.iter_parts())
            fields = {}
            for part in parts:
                name = part.get_param('name', header='content-disposition')
                if name not in ('file', 'job_id') or name in fields or part.defects:
                    raise ValueError('fields')
                fields[name] = part.get_payload(decode=True)
            if set(fields) != {'file', 'job_id'} or not fields['file']:
                raise ValueError('file')
            if len(fields['file']) > MAX_AUDIO:
                return self.respond(413, {'error': 'AUDIO_TOO_LARGE'})
            job = fields['job_id'].decode('ascii')
            if str(uuid.UUID(job)) != job:
                raise ValueError('job id')
            with tempfile.TemporaryDirectory(prefix='request-', dir=TEMP_ROOT) as tmp:
                source, target = Path(tmp) / 'input', Path(tmp) / 'audio.wav'
                source.write_bytes(fields['file'])
                prepare(source, target, deadline)
                text = MODEL.transcribe(target, deadline - time.monotonic())
            self.respond(200, {'job_id': job, 'text': text})
        except (ValueError, KeyError, UnicodeError, EOFError, wave.Error, subprocess.CalledProcessError):
            self.respond(400, {'error': 'INVALID_AUDIO'})
        except (subprocess.TimeoutExpired, TimeoutError):
            self.respond(504, {'error': 'PROCESSING_TIMEOUT'})
        except Exception:
            logging.error('STT processing failed')
            self.respond(500, {'error': 'STT_FAILED'})
        finally:
            if locked:
                fcntl.flock(LOCK_FD, fcntl.LOCK_UN)
            SLOT.release()


def resolve_model_path(model_name):
    """Prefer P0's extracted model directory, then the HF cache snapshot."""
    local = ROOT / 'experiments' / 'p0' / 'models' / ('faster-whisper-' + model_name)
    if (local / 'model.bin').is_file():
        return local
    cache = (ROOT / 'experiments' / 'p0' / 'hf' / 'hub'
             / ('models--Systran--faster-whisper-' + model_name))
    ref = cache / 'refs' / 'main'
    if ref.is_file():
        snapshot = cache / 'snapshots' / ref.read_text().strip()
        if snapshot.is_dir():
            return snapshot
    return None


def main():
    global MODEL, TOKEN, LOCK_FD
    TOKEN = os.environ.get('STT_TOKEN', '')
    if not TOKEN:
        raise SystemExit('STT_TOKEN is required')
    model_name = os.environ.get('STT_MODEL', 'medium')
    if model_name not in ('medium', 'small'):
        raise SystemExit('STT_MODEL must be medium or small')
    model_path = resolve_model_path(model_name)
    if model_path is None:
        raise SystemExit('P0 model snapshot missing')
    TEMP_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(TEMP_ROOT, 0o700)
    LOCK_FD = open_lock()
    try:
        fcntl.flock(LOCK_FD, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        pass  # Another instance may be using its temporary files.
    else:
        try:
            for child in TEMP_ROOT.iterdir():
                if child.name.startswith('request-') and child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child)
        finally:
            fcntl.flock(LOCK_FD, fcntl.LOCK_UN)
    MODEL = InferenceWorker(model_path, LOCK_FD)
    http = None
    try:
        port = int(os.environ.get('STT_PORT', '18767'))
        http = ThreadingHTTPServer(('127.0.0.1', port), Handler)
        MODEL.start(time.monotonic() + REQUEST_TIMEOUT)
        http.serve_forever()
    finally:
        MODEL.stop()
        if http is not None:
            http.server_close()
        os.close(LOCK_FD)

if __name__ == '__main__':
    main()
