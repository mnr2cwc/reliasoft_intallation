"""One private, line-oriented pipe to a 32-bit Windows PowerShell process."""
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
from threading import Thread


class Bridge:
    def __init__(self, command):
        self._messages: Queue[bytes | None] = Queue()
        self._process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        assert self._process.stdin is not None and self._process.stdout is not None
        self._stdin = self._process.stdin
        self._stdout = self._process.stdout
        self._reader = Thread(target=self._pump, daemon=True)
        self._reader.start()

    def _pump(self):
        try:
            for line in self._stdout:
                if line.startswith(b"XFMEA "):
                    self._messages.put(line[6:].strip())
        finally:
            self._messages.put(None)

    def _receive(self):
        try:
            data = self._messages.get(timeout=90)
        except Empty:
            raise TimeoutError("No response from RSDB within 90 seconds") from None
        if data is None:
            raise RuntimeError("RSDB stopped before confirming the operation")
        result = json.loads(base64.b64decode(data, validate=True))
        if "error" in result:
            raise RuntimeError(result["error"])
        return result

    def request(self, op, **kwargs):
        packet = json.dumps(dict(op=op, **kwargs), allow_nan=False).encode("ascii")
        try:
            self._stdin.write(packet + b"\n")
            self._stdin.flush()
            return self._receive()
        except BaseException:
            # Never replay a command after a lost response.
            self.stop()
            raise

    def stop(self):
        proc = self._process
        if self._stdin.closed:
            return
        try:
            self._stdin.close()  # EOF tells the helper to roll back and dispose.
        except BrokenPipeError:
            pass
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        self._reader.join(timeout=5)
        self._stdout.close()


@contextmanager
def connect(path, project_id, writable):
    if sys.platform != "win32":
        raise OSError("The RSDB session requires Windows and ReliaSoft 2023")
    shell = Path(os.environ["SystemRoot"]) / "SysWOW64/WindowsPowerShell/v1.0/powershell.exe"
    worker = Path(__file__).with_name("worker.ps1")
    command = [str(shell), "-NoProfile", "-NonInteractive", "-File", str(worker),
               str(path), str(project_id)]
    if writable:
        command.append("-Writable")
    bridge = Bridge(command)
    try:
        hello = bridge._receive()
        bridge.user_id = hello["user"]
        yield bridge
        if not bridge.request("close").get("closed") or bridge._process.wait(timeout=10):
            raise RuntimeError("RSDB did not close cleanly")
    finally:
        bridge.stop()
