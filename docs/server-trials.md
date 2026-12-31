# Services on Linux

`examples/container.duo` is a standalone Linux x86-64 application. It serves
`GET /health`, `POST /echo` and a 4 MiB binary test download. It defaults to
127.0.0.1, port 8080 and four workers. The container sets HOST to 0.0.0.0
inside its network namespace. Publish only to a private or loopback address.

```sh
mkdir -p build/container
./duoryn build examples/container.duo -o build/container/service
cp examples/deploy/Containerfile build/container/
image=$(podman build --network=none --pull=never -q build/container)
podman run --rm --read-only --cap-drop all --pids-limit 32 --memory 64m \
  --security-opt=no-new-privileges -p 127.0.0.1:8080:8080 "$image"
```

[service.service](../examples/deploy/service.service) runs an executable under
systemd without a container. It limits memory, gives the service one folder
of its own and starts it again when it stops.

## Buffer requests and responses

From the checkout, launch nginx as an unprivileged user in a second terminal.
The example listens on loopback at 8081 and proxies to port 8080. Allow
write space for the access log and temporary files. Configure retention
and disk limits for sustained traffic. For TLS without a proxy see
[a server with https](language.md#a-server-with-https).

```sh
prefix=$(mktemp -d)
nginx -p "$prefix" -e stderr -c "$PWD/examples/deploy/nginx.conf" -g 'daemon off;'
```

```sh
curl -fsS http://127.0.0.1:8081/health
curl -fsS --data-binary @examples/hello.duo http://127.0.0.1:8081/echo | cmp - examples/hello.duo
```

The proxy buffers both directions and keeps up to 32 connections to the
service open. It passes WebSocket upgrades on. A stream needs the response
header `X-Accel-Buffering: no`, or nginx collects its parts first. The
proxy can spill to disk up to its configured limits. Keep direct worker
ports private. The sample does not provide certificate management or
admission control.

`python3 -B tests/proxy.py` builds this application and tests it behind the
same nginx configuration, with free ports. It needs nginx on PATH, or its
place in `NGINX_BIN`. It checks a binary upload and download, idle clients,
partial uploads and readers that take one byte at a time, and requires 20
healthy answers in each group, each within 500 ms.

## API choices

- `listen(port)?` binds loopback. `listenOn(host, port)?` accepts a numeric
  IPv4 address with four decimal octets, or a local socket such as
  `"unix:/run/app/app.sock"` with the port 0. Both return the bound port, or an
  error such as a port that is in use.
- `serveHttp(handle, workers, seconds)` accepts 1–512 isolated workers and
  a handler deadline of 1–86,400 seconds, defaulting to 30. On timeout the
  client gets a 504 and the supervisor replaces the worker. A client that
  disconnects may receive no response. Handlers should tolerate retries.
  SIGTERM or SIGINT starts a ten-second drain.
- Use as many workers as the machine has processors. A request that waits for
  a database or another service holds no worker, see
  [requests that wait](language.md#requests-that-wait).
- `requestHeaders(name)` returns a `List<Bytes>` of trimmed field values in
  arrival order. An empty list means absent. `requestHeader(name)` retains
  its first-value text behavior. The path and query remain encoded.
- Return a `Response`. Its body is `Bytes`, and a `Text` can stand there as
  well. An empty content type omits that header. HEAD suppresses the body.
- `runEvery(millis, job)` before `serveHttp` runs a function again and again in
  a process of its own, for example to delete old sessions or to deliver
  stored messages. With several servers on one store every one runs its jobs.
- `bodyLimit(bytes)` before `serveHttp` sets the most that a request body may
  have, 1 MiB otherwise. A handler holds the whole body in memory. Set the
  limit of the proxy to the same value.

## Logs and measurements

`metricsText()` from `metrics` gives the format that Prometheus and other
collectors read: requests by method, route and status, a histogram of their
durations, the number of workers and busy workers, and workers that died.
When all workers are busy, requests wait. Answer it on a path that only the
collector can reach. `logRequest` writes a line of JSON to the diagnostic
output. Together they take about 3 microseconds per request.

A failed handler writes the place in the program, the calls that led there
and the request:

```text
prices.duo:12: list index 7 outside range, the list has 3 items
  called from prices.duo:40
  while answering GET /prices/7
```

To see where a busy service spends its time, build it with `--symbols`. The
option adds function names to the file, about 3 to 40 KiB, and changes nothing
else. Then `perf record --call-graph fp -p PID` and `perf report` show the
functions and their callers. `--debug` also adds lines and variables for
[`gdb`](language.md#a-debugger).

Every line of `print`, `eprint` and every failure is one write, so lines of
several workers do not mix as long as they are shorter than 4,096 bytes.

## Outgoing requests

`fetch` and `fetchAll` from `client` speak HTTP/1.1, or HTTP/2 with `http2: true`, and TLS 1.3 or 1.2 for `https`. The module
`postgres` encrypts with `?sslmode=verify-full`. See
[encrypted connections](language.md#encrypted-connections).

A gateway beside the service helps when a server wants a client certificate, or when the service may reach nothing but a fixed
list of hosts.

```sh
prefix=$(mktemp -d)
nginx -p "$prefix" -e stderr -c "$PWD/examples/deploy/egress.conf" -g 'daemon off;'
```

[egress.conf](../examples/deploy/egress.conf) listens on 127.0.0.1:8443,
adds TLS, checks certificates and passes only the hosts it lists. Set
`gateway: "127.0.0.1:8443"` in the `FetchRequest`. The request then goes to
the gateway without TLS.

## Tests under load

- `python3 -B tests/waiting_stress.py ./duoryn 10000 60` lets 10,000 requests
  wait at the same time, beside short ones, files, handlers that die, 1,000
  streams of events and 64 calculations without an end. It prints how long
  short requests take beside each of them.
- `python3 -B tests/server_stress.py --seconds 60 --kill` mixes valid,
  malformed, slow and aborted requests, streams, uploads, WebSocket and
  store writes, kills workers at random and checks every answer. Use
  `--seconds 86400` for a full day, and `--tls` to send everything through TLS.
- `python3 -B tests/server_pauses.py --seconds 60 --joined` does what the next line
  says with the WebSockets of `joined_fuzz.py`.
- `python3 -B tests/server_pauses.py --seconds 60` runs the same test on servers
  whose processes stop again and again between two steps of their choice, as on
  a machine that is much too busy. It finds steps in the wrong order that show
  up once in days otherwise.
- `python3 -B tests/surroundings.py` runs programs with closed outputs, ignored
  signals, full disks, protected files and others that change the same files,
  and checks what they do and say.
- `python3 -B tests/store_faults.py` fails or kills the cleaning of a store
  at every system call. It needs `strace`.
- `python3 -B tests/power_loss.py --seconds 60` works out what a disk can hold
  when the power fails in front of any system call, with everything unsynced
  lost, kept or in parts, and checks that no confirmed change is missing.
- `sudo python3 -B tests/disk_loss.py --seconds 60` does the same with real file
  systems, ext4, XFS and Btrfs, on a virtual disk of which the kernel notes
  every block. Then disks refuse to write and to read. It needs root and modules
  of the kernel, so run it in a virtual machine that may break.
- `python3 -B tests/update_fuzz.py --seconds 60` compares random updates in
  place with a model.
- `python3 -B tests/client_fuzz.py --seconds 60` sends many outgoing requests
  at once to servers that split, delay, cut and refuse their answers, and
  compares each result with a model.
- `python3 -B tests/proxy_fuzz.py --seconds 60` sends random headers through
  `passOn`, in both directions, whole, broken, in single bytes and as large as
  the limit, and compares what arrives with a model of the rules.
- `python3 -B tests/pass_fuzz.py --seconds 60 --tls --kill` sends requests through
  `passOn` to a server that answers while it still reads, refuses uploads without
  reading them and closes when it likes, with visitors that read slowly or leave.
  Every answer has the number of its request, so none may reach somebody else.
- `python3 -B tests/joined_fuzz.py --seconds 40 --tls --kill` sends random
  amounts in both directions through WebSockets behind `passOn`, with slow
  readers, sudden ends and workers that die, and compares every byte.
- `python3 -B tests/postgres_fuzz.py --seconds 60` answers the PostgreSQL client
  with random tables and damages many of these answers and logins. It compares
  each whole answer with a model, and no damage may stop the program or hold it
  up beyond its time limit.
- `python3 -B tests/mysql_fuzz.py --seconds 60` does the same for the MySQL
  client, with every way to log in and with servers that ask for the password
  itself or for a file. With `--server /` it runs an installed MySQL or MariaDB
  server instead, compares values of all types with the client of that server,
  and kills connections and the server under transactions with deadlocks.
- `python3 -B tests/jobs_fuzz.py --seconds 60` checks every step of random
  queues of jobs against their rules. `tests/jobs_kill.py` kills the processes
  that work on jobs, and the whole server, and proves from a log that no job
  got lost, came back after it was done or ran twice at the same time, and
  that each time of a schedule became one job. With
  `--postgres own` both start a PostgreSQL server for the module `pgjobs`,
  and the second one lets it crash now and then.
- `python3 -B tests/zone_fuzz.py --seconds 60` compares all time zones with
  Python at random moments, many of them close to a change of the clocks, and
  random rules also with the C library.
- `python3 -B tests/cron_fuzz.py --seconds 60` compares random cron
  expressions in all time zones with a model, many of them when the clocks
  change.
- `python3 -B tests/http2_fuzz.py --seconds 60` asks a server over HTTP/2 with
  many requests at once and checks every answer, while other clients send random
  and broken frames. With `--kill` it also kills processes of the server.
  `tests/hpack_fuzz.py` compares the compressed headers with a model.
- `python3 -B tests/fetch2_fuzz.py --seconds 60` lets a program ask servers that
  answer over HTTP/2 in every form, refuse requests, leave or break the rules.
- `python3 -B tests/token_fuzz.py --seconds 60` asks `verifyToken` about random
  and damaged tokens and compares each answer with a model and OpenSSL. It
  needs the Python package `cryptography`, as do the next two.
- `python3 -B tests/redis_fuzz.py --seconds 60` sends random commands to a real
  Redis server and compares the answers with a client of its own, and talks to
  a server that answers wrongly, late or without end.
- `python3 -B tests/mqtt_fuzz.py --seconds 60` lets a program listen and publish
  at servers that cut, damage and mix up their messages, and compares what it
  gives out with a second reader. With `mosquitto` installed it also sends
  random messages through this real server.
- `python3 -B tests/kafka_fuzz.py --seconds 60` plays two servers of Kafka that
  move partitions, share out groups anew, take transactions back and damage
  their answers, and checks every record on its way in both directions.
- `python3 -B tests/unpack_fuzz.py --seconds 60` compares the module `unpack`
  with the reference for Zstandard, and with packers of its own for LZ4 and
  Snappy, and feeds it damaged data. With Python before 3.14 it needs `zstd`.
- `python3 -B tests/websocket_fuzz.py --seconds 60` tries the WebSocket
  client the same way, `tests/mail_fuzz.py` for mail and `tests/s3_fuzz.py` for
  object stores. They need the Python packages in `tests/requirements.txt`.
  `tests/s3_fuzz.py --store http://127.0.0.1:9000` works on a real store
  instead, with the key in `S3_KEY_ID` and `S3_SECRET`. MinIO and versitygw
  have passed.
- `python3 -B tests/sign_fuzz.py --seconds 60` makes and checks signatures of
  every kind, reads key files, also damaged ones, and compares the bytes with
  OpenSSL.
- `python3 -B tests/quantum_fuzz.py --seconds 60` compares ML-KEM-768, ML-KEM-1024
  and SHA-3 with a model in Python. With OpenSSL from version 3.5 on, it also checks the
  model and compares ML-DSA-65 and ML-DSA-87.
- `python3 -B tests/secret_steps.py` runs signatures, key agreements and
  comparisons with two different secrets, one machine instruction at a time.
  Both have to take the same way through the program and use the same
  addresses. A server also answers the same greeting twice with other random
  numbers. It needs `objdump` and the `openssl` command.
- `python3 -B tests/tls_fuzz.py --seconds 60` alters handshakes, records and
  certificates and compares every accepted certificate with OpenSSL.
- `python3 -B tests/tls_server_fuzz.py --seconds 60` attacks the TLS of a server.
  Its own client alters, cuts, repeats and reorders greetings, messages and
  records, and a model says for each greeting whether the server has to accept it
  or which alert is right. It also checks clients that stop in the middle, keys
  that stay in memory, new certificates, killed workers, the `openssl` command,
  curl and Python.

Run them in a network namespace of their own. Many short connections can
fill the connection tracking table of the host.
