"""Exercise the shipped nginx configuration with slow clients and a live four-worker service."""
from contextlib import ExitStack
import hashlib
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time

LANG = Path(__file__).resolve().parents[1]
NGINX = os.environ.get("NGINX_BIN", "nginx")


def run(work):
    app = work / "service"
    compiler = LANG / "duoryn"
    subprocess.run([compiler, "build", LANG / "examples/container.duo", "-o", app],
                   check=True, stdout=subprocess.DEVNULL)
    with subprocess.Popen([app], env={"HOST": "127.0.0.1", "PORT": "0", "WORKERS": "4"},
                          stdout=subprocess.PIPE) as server:
        try:
            port = int(server.stdout.readline())
            with socket.socket() as reservation:
                reservation.bind(("127.0.0.1", 0))
                front = reservation.getsockname()[1]
            template = (LANG / "examples/deploy/nginx.conf").read_text()
            config = work / "nginx.conf"
            config.write_text(template.replace(":8080", f":{port}").replace(":8081", f":{front}"))
            cmd = [NGINX, "-p", str(work), "-e", "stderr", "-c", str(config), "-g", "daemon off;"]
            with subprocess.Popen(cmd) as proxy:
                try:
                    for _ in range(100):
                        if proxy.poll() is not None:
                            raise RuntimeError("nginx did not start")
                        try:
                            with socket.create_connection(("127.0.0.1", front), timeout=1):
                                break
                        except ConnectionRefusedError:
                            time.sleep(.02)
                    return exercise(front)
                finally:
                    proxy.terminate()
                    proxy.wait(timeout=5)
        finally:
            server.terminate()
            server.wait(timeout=12)


def exercise(port):
    def fetch(method="GET", path="/health", body=None, expected=b'{"ok":true}'):
        start = time.monotonic_ns()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        try:
            conn.request(method, path, body)
            res = conn.getresponse()
            if res.status != 200 or res.read() != expected:
                raise RuntimeError(f"Unexpected proxy response to {method} {path}")
        finally:
            conn.close()
        return (time.monotonic_ns() - start) / 1e6

    payload = bytes(range(256)) * 2048
    fetch("POST", "/echo", payload, payload)
    fetch("GET", "/download", expected=b"\xff" * 4194304)
    results = {}
    for mode, count in [("control", 0), ("silent", 4), ("silent", 20), ("drip", 12), ("reader", 12)]:
        with ExitStack() as cleanup:
            clients = []
            for _ in range(count):
                sock = cleanup.enter_context(socket.socket())
                sock.settimeout(2)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                sock.connect(("127.0.0.1", port))
                if mode == "drip":
                    sock.sendall(b"POST /echo HTTP/1.1\r\nHost: localhost\r\nContent-Length: 500\r\n\r\n")
                if mode == "reader":
                    sock.sendall(b"GET /download HTTP/1.1\r\nHost: localhost\r\n\r\n")
                clients.append(sock)
            durations = []
            for _ in range(20):
                for sock in clients:
                    if mode == "drip":
                        sock.sendall(b"a")
                    if mode == "reader" and not sock.recv(1):
                        raise RuntimeError("Download ended early")
                durations.append(fetch())
                time.sleep(.05)
            results[f"{count}-{mode}"] = {"max_ms": max(durations), "samples_ms": durations}
            if max(durations) > 500:
                raise RuntimeError(f"Health check stalled during {mode}: {durations}")
    return results


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(dict(
            compiler_sha256=hashlib.sha256((LANG / "duoryn").read_bytes()).hexdigest(),
            nginx=subprocess.check_output([NGINX, "-v"], stderr=subprocess.STDOUT, text=True).strip(),
            results=run(Path(tmp))), indent=2))
