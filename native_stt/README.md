# Native STT

Run from the repository root:

```sh
./scripts/stt start
./scripts/stt status
./scripts/stt stop
```

The launcher reads the internal bearer token from the local `.env` and passes it through the process environment. Its log is in `.local/run/stt.log`.

The service binds to `127.0.0.1:${STT_PORT:-18767}`. `STT_MODEL=small` selects the P0 small model; medium is the default. Models are loaded from P0's extracted `experiments/p0/models/faster-whisper-<model>` directory (falling back to an HF cache snapshot) without downloading. FFmpeg and ffprobe must be on PATH. The POST body is multipart with `job_id` (canonical UUID) and `file`; GET /health reports whether the inference process is running. Startup waits for the model to load. After an inference timeout or crash, health reports unavailable until another transcription request starts the worker again.

A system flock at `native_stt/.stt.lock` protects the transcription slot across service processes. Do not remove or replace this lock file while any service process is running. A separate local thread lock protects concurrent requests in the same process. The inference child inherits the lock file descriptor so that a parent crash cannot release a lock while inference is still running. The worker detects supervisor death and exits even if inference is stuck, so a crashed supervisor does not leave the slot occupied indefinitely. Inference reuses the loaded model; on a timeout the child is killed and reaped before releasing the slot. The next request reloads the model. The total request deadline is 570 seconds, leaving a margin for the client read timeout of 600 seconds. Audio decoding has additional shorter limits.

Temporary files are held under `native_stt/.tmp` (or `STT_TEMP_DIR`) and removed on completion and, if the slot is free, at startup. The lock path is shared regardless of `STT_TEMP_DIR`; all instances must use the same project checkout. The process must have write access to this directory. The native service and its container network route still need integration and verification.

Lightweight tests: `experiments/p0/stt-venv/bin/python -m unittest native_stt.test_server -v`. The HTTP tests use an in-process fake socket and do not establish network reachability or exercise the real model.
