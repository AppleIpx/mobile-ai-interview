"""Управление дочерним процессом Faster Whisper."""

import json
import os
import select
import subprocess
import sys
import time


class InferenceWorker:
    def __init__(self, model_path, lock_fd):
        self.model_path = model_path
        self.lock_fd = lock_fd
        self.process = None
        self.buffer = b""
        self.ready = False

    def stop(self):
        process, self.process = self.process, None
        self.ready = False
        self.buffer = b""
        if process is not None:
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stdin.close()
            process.stdout.close()

    def _receive(self, deadline):
        while b"\n" not in self.buffer:
            remaining = deadline - time.monotonic()
            if (
                remaining <= 0
                or not select.select([self.process.stdout], [], [], remaining)[0]
            ):
                raise subprocess.TimeoutExpired("inference", 0)
            chunk = os.read(self.process.stdout.fileno(), 65536)
            if not chunk:
                raise RuntimeError("inference process stopped")
            self.buffer += chunk
            if len(self.buffer) > 1024 * 1024:
                raise RuntimeError("inference response too large")
        line, self.buffer = self.buffer.split(b"\n", 1)
        try:
            return json.loads(line)
        except (ValueError, UnicodeError) as exc:
            raise RuntimeError("invalid inference response") from exc

    def start(self, deadline):
        if self.process is not None and self.process.poll() is None:
            return
        self.stop()
        self.process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "native_stt.worker",
                str(self.model_path),
                str(os.getpid()),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            pass_fds=(self.lock_fd,),
            bufsize=0,
        )
        try:
            if self._receive(deadline) != {"ready": True}:
                raise RuntimeError("inference initialization failed")
            self.ready = True
        except Exception:
            self.stop()
            raise

    def transcribe(self, path, timeout):
        if timeout <= 0:
            raise subprocess.TimeoutExpired("inference", timeout)
        deadline = time.monotonic() + timeout
        try:
            self.start(deadline)
            self.process.stdin.write((json.dumps({"path": str(path)}) + "\n").encode())
            result = self._receive(deadline)
            if not isinstance(result.get("text"), str):
                raise RuntimeError("inference failed")
            return result["text"]
        except Exception:
            # Never unlock until the process has actually stopped.
            self.stop()
            raise
