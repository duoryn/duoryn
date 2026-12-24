"""A PostgreSQL server of its own for a test, on machines that have one installed."""
import contextlib, os, shutil, subprocess, tempfile
from pathlib import Path


def tools():
    """The folder with the programs of the newest server, or None. The server refuses to run as root."""
    found = sorted(Path("/usr/lib/postgresql").glob("[0-9]*/bin/initdb"), key=lambda path: int(path.parts[-3]))
    found = str(found[-1]) if found else shutil.which("initdb")
    return Path(found).parent if found and os.geteuid() else None


class Server:
    def __init__(self, folder):
        self.folder, self.data = folder, folder / "data"
        self.url = f"postgres://duo@/postgres?host={folder}"
        self.run("initdb", "--username=duo", "--auth=trust", "--no-locale", "--encoding=UTF8", "--no-sync")

    def run(self, program, *args):
        result = subprocess.run([tools() / program, "-D", self.data, *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
        if result.returncode: raise RuntimeError(f"{program}: {result.stderr.decode()}")

    def start(self):
        # Only a socket in this folder, so that several tests can run at once.
        self.run("pg_ctl", "-w", "-l", self.folder / "log", "-o", f"-c listen_addresses='' -c unix_socket_directories='{self.folder}' -c fsync=off -c max_connections=200", "start")

    def crash(self):
        """Stop without warning, and start again."""
        self.run("pg_ctl", "-w", "-m", "immediate", "stop")
        self.start()


@contextlib.contextmanager
def server():
    if not tools(): raise SystemExit("This test needs an installed PostgreSQL server and a user other than root.")
    with tempfile.TemporaryDirectory(prefix="pg") as folder:
        own = Server(Path(folder))
        own.start()
        try: yield own
        finally: own.run("pg_ctl", "-w", "-m", "immediate", "stop")


@contextlib.contextmanager
def at(place):
    """The server behind a URL, or for "own" a new one that can also crash."""
    if place != "own": yield None, place
    else:
        with server() as own: yield own, own.url
