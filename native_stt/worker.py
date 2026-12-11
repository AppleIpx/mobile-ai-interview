"""Private persistent inference subprocess; stdin EOF terminates it after current work."""

import json
import os
import sys
import threading
import time


def _watch_parent(parent_pid):
    # The supervisor owns the deadline. If it dies, do not leave a hung
    # inference process holding the host-wide lock indefinitely.
    while True:
        if os.getppid() != parent_pid:
            os._exit(1)
        time.sleep(0.25)


def main():
    parent_pid = int(sys.argv[2])
    threading.Thread(target=_watch_parent, args=(parent_pid,), daemon=True).start()
    from faster_whisper import WhisperModel

    model = WhisperModel(
        sys.argv[1],
        device="cpu",
        compute_type="int8",
        cpu_threads=4,
        local_files_only=True,
    )
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        try:
            request = json.loads(line)
            segments, _ = model.transcribe(request["path"], language="ru", beam_size=5)
            text = "".join(segment.text for segment in segments).strip()
            response = {"text": text}
        except Exception:
            response = {"error": "STT_FAILED"}
        print(json.dumps(response, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
