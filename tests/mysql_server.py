"""A MySQL or MariaDB server of its own for a test. `root` is "/" for an installed one, or a folder in
which the packages of a server are unpacked, since the two cannot be installed side by side."""
import contextlib, os, signal, socket, subprocess, tempfile, time
from pathlib import Path

PASSWORD = "a/b:c@d?e#f%g ü"
QUOTED = "a%2Fb%3Ac%40d%3Fe%23f%25g%20%C3%BC"


def certificates(place):
    """An authority in ca.pem and a certificate for this machine."""
    folder = Path(place)
    def openssl(*args): subprocess.run(["openssl", *args], cwd=folder, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "30", "-keyout", "ca.key", "-out", "ca.pem", "-subj", "/CN=test authority")
    openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", "server.key", "-out", "server.csr", "-subj", "/CN=database")
    (folder / "names").write_text("subjectAltName=DNS:localhost,IP:127.0.0.1\n")
    openssl("x509", "-req", "-in", "server.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-days", "30", "-extfile", "names", "-out", "server.pem")


class Server:
    def __init__(self, root, folder):
        self.root, self.folder, self.process = Path(root).resolve(), Path(folder), None
        self.maria = (self.root / "usr/sbin/mariadbd").exists()
        self.program = self.root / "usr/sbin" / ("mariadbd" if self.maria else "mysqld")
        self.client = self.root / "usr/bin" / ("mariadb" if self.maria else "mysql")
        self.env = {**os.environ, "LD_LIBRARY_PATH": str(self.root / "usr/lib/x86_64-linux-gnu")}
        self.data, self.socket = self.folder / "data", self.folder / "sock"
        with socket.create_server(("127.0.0.1", 0)) as free: self.port = free.getsockname()[1]
        certificates(self.folder)
        base = self.root / "usr"
        if self.maria:
            make = [base / "bin/mariadb-install-db", "--no-defaults", f"--basedir={base}", f"--datadir={self.data}", "--auth-root-authentication-method=normal", "--skip-test-db"]
        else:
            make = [self.program, "--no-defaults", "--initialize-insecure", f"--basedir={base}", f"--datadir={self.data}", f"--lc-messages-dir={base}/share/mysql"]
        done = subprocess.run(make, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        if done.returncode: raise RuntimeError(done.stdout + done.stderr)

    def fill(self):
        """Users for every way to log in, all with the same password but one without any."""
        ways = {"native": "mysql_native_password", "ed": "ed25519"} if self.maria else {"sha": "caching_sha2_password", "native": "mysql_native_password", "late": "caching_sha2_password"}
        lines = ["create database test character set utf8mb4"]
        for name, way in ways.items():
            secret = f"identified via {way} using password('{PASSWORD}')" if self.maria else f"identified with {way} by '{PASSWORD}'"
            lines += [f"create user {name} {secret}", f"grant all on *.* to {name}"]
        self.users = list(ways)
        lines += ["create user nobody identified by ''", "grant all on test.* to nobody"]
        self.sql(";\n".join(lines))

    def start(self, *more):
        base = self.root / "usr"
        own = ["--plugin-load-add=auth_ed25519"] if self.maria else ["--mysql-native-password=ON", "--mysqlx=OFF", "--secure-file-priv="]
        self.log = open(self.folder / "log", "ab")
        self.process = subprocess.Popen([self.program, "--no-defaults", f"--basedir={base}", f"--plugin-dir={base}/lib/mysql/plugin", f"--lc-messages-dir={base}/share/{'mariadb' if self.maria and (base / 'share/mariadb').exists() else 'mysql'}",
                                         f"--datadir={self.data}", f"--socket={self.socket}", f"--port={self.port}", "--bind-address=127.0.0.1", f"--pid-file={self.folder}/pid",
                                         f"--ssl-ca={self.folder}/ca.pem", f"--ssl-cert={self.folder}/server.pem", f"--ssl-key={self.folder}/server.key",
                                         "--skip-log-bin", "--innodb-flush-log-at-trx-commit=0", "--max-allowed-packet=64M", *own, *more],
                                        env=self.env, stdin=subprocess.DEVNULL, stdout=self.log, stderr=self.log)
        for _ in range(600):
            if self.process.poll() is not None: break
            with contextlib.suppress(OSError), socket.socket(socket.AF_UNIX) as probe:
                probe.connect(str(self.socket))
                return
            time.sleep(.1)
        raise RuntimeError((self.folder / "log").read_text()[-3000:])

    def stop(self, way=signal.SIGTERM):
        self.process.send_signal(way)
        self.process.wait(60)
        self.log.close()

    def sql(self, text, database=""):
        """Run statements with the client of the server and give its lines."""
        done = subprocess.run([self.client, "--no-defaults", "-uroot", f"-S{self.socket}", "--default-character-set=utf8mb4", "-N", "-B", database or "mysql"], env=self.env, input=text.encode(), capture_output=True, timeout=60)
        if done.returncode: raise RuntimeError(done.stderr.decode())
        return done.stdout.decode().splitlines()

    def url(self, user="", rest="", database="test"):
        return f"mysql://{user or self.users[0]}:{QUOTED}@127.0.0.1:{self.port}/{database}{rest}"


@contextlib.contextmanager
def server(root):
    with tempfile.TemporaryDirectory(prefix="mysql") as folder:
        own = Server(root, folder)
        try:
            own.start()
            own.fill()
            yield own
        finally:
            if own.process.poll() is None: own.stop(signal.SIGKILL)


if __name__ == "__main__":
    import sys
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    with server(sys.argv[1]) as own:
        print(own.url(), own.folder, own.port, flush=True)
        signal.pause()
