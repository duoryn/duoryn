# Changelog

## 0.8.0

Released on 26 December 2026.

- **Files that stay open.** `openFile` keeps a file open, and `readAt`, `writeAt`, `syncFile` and `resizeFile` work on any part of it, for programs that keep their own data in large files. All workers of a server can use a file that was opened before `serveHttp`.
- **Servers with their own protocol.** `openListener` and `acceptConnection` let a program answer in any protocol, on a port or a local socket, with one process for all its connections.
- **Shared memory.** `shareMemory` gives all processes of a program up to 1 TiB in common, which they read in place, a number in about 1 nanosecond. `dropShared` gives pages back to the system, and `largePages` makes reads at random places of a large part almost twice as fast. `sealMemory` takes the right to write to some parts from a process, so that one process writes and the others only read.
- **For programs that keep their own files:** `tryLockFile` says that a file is in use in place of waiting, `reserveFile` takes room on the disk before it is needed, and `swapBytes` reads and writes numbers with the highest byte first in one step. `clearShared` sets a part of the shared memory to 0, and `sharedCrc32c` works out its checksum in place.
- **`crc32c`**, the checksum for files and messages, with the instruction of the processor: 16 KiB in 3 microseconds.
- **Numbers inside of `Bytes`.** `intAt`, `numberAt`, `putInt`, `putNumber` and `put` read and write numbers and whole parts at any position, in place, for files and messages with a fixed layout. `<` and the other comparisons order `Bytes` byte by byte.
- **Numbers of several words.** `mulHigh` gives the upper half of a product, `wrapAdd`, `wrapSub` and `wrapMul` calculate without a check for overflow, and `shiftRightSigned` keeps the sign. Numbers can be written in base 16, such as `0xff`.
- **Lists of records without objects.** A record with up to 16 fields that are all numbers, `Bool` values or enums without values now stands in its list itself. Adding one to a list takes 12 instead of 39 nanoseconds, a sum over a field and a change in place a third of the time, and a record of two numbers needs 16 instead of 56 bytes. A `noalloc` function can still read the fields of such items, but passing a whole item on now counts as taking memory.
- **Loops with few calls and decimal numbers.** A counter that began at 0 could end up in a register for decimal numbers and was moved back and forth in every round. Changing the records of a list in place takes a third less time because of the repair, and the simulation of planets a tenth less.
- **`duoryn profile` names the functions** that take the time, with their share and their line, over all processes of a program. `--json` has the same for other programs.
- **`duoryn test FILE PART`** runs only the tests with this text in their name.
- **Steps that no other process can divide.** `workAdd` and `workSwap` change a shared number, and `workWait` sleeps until it changes.
- **Every read of a shared cell counts.** After `shareWork`, two reads of a cell could become one, and a read could move behind the next one. So who looked at a number before and after the data did not always notice a change by another process. Now each read happens where it stands.
- **Items far behind in a long list.** In a list of more than 69 million items, a loop could use an item as it was before the line above changed it.

## 0.7.0

Released on 25 December 2026.

- **Exact numbers for money.** The new module `decimal` has numbers with as many digits as they need. Sums and products are exact, a quotient or a root is rounded once in one of seven ways, and `shares` splits an amount so that no cent is lost. [Money and other exact numbers](docs/language.md#money-and-other-exact-numbers) shows how.
- **Tests with random values.** A test can have parameters, such as `test "sorting keeps all items" (items: List<Int>)`. It runs 100 times with different values of every type that has a JSON form, and a failure shows the simplest values that cause it. `--runs` and `--seed` choose more and others.
- **Packages get only what you allow.** A package from `duoryn.toml` can compute and print. Files, the network and everything else stand on its line, such as `prices = { path = "../prices", uses = ["files"] }`. Otherwise the program does not compile, also when an update of the package begins to use more.
- **A server inside a test.** `testServer(handler)` starts a handler on a free port beside the test and gives its address. So a test asks it with `fetch` over a real connection, or lets a small handler stand in for a service of somebody else.
- **A test has its own world.** `testClock` gives it a clock that stands still, so `sleepMillis` does not wait. `testRandom`, `testArgs` and `testEnvironment` replace the random numbers, the arguments and the environment. The code under test needs no change for that.
- **A server speaks TLS itself.** `useCertificate(chain, key)` from the new module `https` before `serveHttp` is all that `https` and `wss` need: TLS 1.3 with keys that also withstand quantum computers, several certificates chosen by name, and new certificates without a restart. [A server with https](docs/language.md#a-server-with-https) has the details and the limits. Nobody outside of the project has reviewed it yet.
- **JavaScript calls Duoryn.** The portable edition builds a library from the public functions of a file, with `build prices.duo --library -o prices.js`. The result runs in browsers, in Cloudflare Workers, in Node.js, Bun and Deno, with types for TypeScript. [Calls from JavaScript](docs/language.md#calls-from-javascript) has an example.
- **The portable edition reads whole projects**, with their own modules, folders and packages. Before, it took one file of at most 256 KiB. It also builds the program for Linux x86-64 on macOS and Windows, the same file that Duoryn on Linux makes.
- **`doc FILE --json` describes the types**, not only the functions, so that other tools can call them.
- **A server on a local socket.** `listenOn("unix:/run/app/app.sock", 0)` serves only programs on the same machine, without a port. The file of a server that was killed does not stand in the way of the next one.
- **A greeting of TLS on a port for plain HTTP gets a clear answer.** It says that this port speaks plain HTTP. Before, it was a bad request like any other.
- **Signatures with P-256 take a third of the time**, 0.11 instead of 0.33 milliseconds. The first one in a program takes 0.9 milliseconds, because it prepares a table.
- **The server no longer says that a file became shorter when its client has left.**
- **A server starts again at once after a crash.** The workers of a killed server can live a few milliseconds longer than it, and in about 5 of 100 cases the next one found the port in use. Now it tries again for a second.
- **A program built inside a strict sandbox can be started.** Where the sandbox refuses the system call `umask`, 0.6.0 built a file without any permission and reported success.

## 0.6.0

Released on 25 December 2026.

- **Clients for other services.** The new modules `redis`, `websocket`, `mail` and `s3` speak to Redis, to WebSocket servers, to mail servers and to stores with the S3 protocol, all of them also over TLS 1.3. Each was tested against a real server and against a server that answers wrongly on purpose.
- **Signatures.** `crypto` signs with Ed25519, P-256 and RSA, reads private keys from PEM files, and makes tokens with RS256, ES256 and EdDSA for cloud services and for others who check them. `verifyToken` accepts EdDSA too.
- **Ready for quantum computers.** `fetch`, `postgres` and all other clients agree on their keys with ML-KEM-768 and X25519 together when the server can. The new module `quantum` has ML-KEM-768 for keys and ML-DSA-65 for signatures, FIPS 203 and 204.
- **More for logins and keys.** `loginCode` and `loginCodeStep` for authenticator apps, `hkdfSha256`, `exchangeKey` and `sharedSecret`, `sha512`, `hmacSha512` and `base32`.
- **`tokenPayload` refuses three more tokens.** One with `exp`, `nbf` or `crit` twice counted as one without that name before, so it never ended. An empty key is an error, because everybody could sign with it.
- **`HEAD` works for files of any size.** `fetch` refused the answer when the file was larger than `maxBytes`, although its bytes do not come.
- **A slow WebSocket client that still takes its messages stays.** The server asked a client for a sign of life while up to 4 MB in front of this ping were still on their way, and dropped it 10 seconds later although it could not have seen the ping. Now the time for the answer begins when the client has taken what came before. The day under load found this.
- **A slow client gets the end of its last answer.** The server closed a connection up to two seconds after the last answer. When the client still had to take a part of it and sent anything, such as the rest of a refused upload, a pong or a next request, the system threw that part away. This happened to answers with `Connection: close`, streams, errors such as 413, 500 and 504, the last message and the close frame of a WebSocket, and when the server stopped. Now the connection stays as long as the client takes at least 4 KiB in 10 seconds, and what it sends meanwhile is thrown away.
- **The server counts WebSocket clients that did not answer a ping.** They are the thirteenth number of `poolState()` and `http_clients_cut_total{reason="silent"}` in `metricsText()`. Until now such a client went without a trace.
- **A broken `%4;` in the address of a PostgreSQL server is an error.** It became a wrong character before.
- **A compiler that others can check.** `python3 scripts/reproduce.py` builds the compiler with the released one of an older version and compares the bytes. GitHub does this for every change. The packages of a release have the same bytes on every machine, whatever its `umask` is.
- **A full server stays open for others.** Many clients that began a request and never ended it, or many WebSockets, could use up all descriptors, and everybody else got a 503. Now the client goes whose request has been coming in for the longest time, and WebSockets leave room for others.
- **Of many new clients the oldest makes room.** When a full server got hundreds of silent connections within half a second, it closed the newest, so an honest client had little chance. Connections and what waits for them could also use up all descriptors, and then a handler could not open a file. Now a sixteenth of them stays free for that.
- **Announced bodies take no space.** A few short requests that announced large bodies could end the uploads of others with a 503. Now only bytes count that have come in.
- **A lock is always given back.** When the time limit ended a worker that was reading four or more files, its `lockFile` stayed until the server ended.
- **No client waits for a dead worker.** When a worker was killed at the very moment in which it took in the client with the highest number so far, nobody closed this connection.
- **Clients write no lines into the log.** A line end in the tag of a WebSocket or in a message of PostgreSQL started a new line there.
- **Stricter requests.** A `Host` with characters that no name has, and control characters in a path, get the status 400. `cookie(name)` reads every `Cookie` header, also when there are several.
- **Slow readers make room.** Many clients that take next to nothing of a large answer could use up all descriptors, and four readers of streams all of four workers. Now the slowest one goes when others find no room or no worker.
- **`sameOrigin()` knows links from other sites.** It said yes to a request without `Origin`, such as a link or a picture on another page. Now it asks `Sec-Fetch-Site` first, which also works behind a proxy that changes `Host`.
- **Cookies that browsers ignore are errors.** `sendCookie` sent them without a word, for example `SameSite=None` without `Secure` or more than 4,096 bytes. One damaged cookie also hid all others from `cookie(name)`.
- **No half files.** A worker that was ended within `writeFile` left its unfinished file on the disk.
- **An example for logins** with sessions, a limit for attempts and forms that other sites cannot send: `examples/login.duo`.
- **`parallelMap` reads items that are still in their file.** With parts of `fileBytes` as items every worker failed with "error 9", because it had closed the file.
- **No hidden source code.** The compiler refuses signs that turn the direction of the text around, a carriage return inside of a line and other control characters in comments. With them an editor or a terminal could show another program, with other permissions, than the compiler read. Its messages show control characters in names of files as `?`.
- **Less surprise with extreme input.** A slice of a list from a number near the smallest Int names the slice in its message and not an overflow. A record with more than 6,000 default values ends with a message, and one with 20,000 no longer with a failed check inside of the compiler. A generic function that calls itself with two other types each time ends at once, not after minutes, and lists with 100,000 items in brackets compile more than twice as fast.
- **A program that you build belongs to whom you say.** Its file follows the umask, so with 077 nobody else can read or start it. It was open to everybody before.

## 0.5.2

Released on 25 December 2026. It repairs faults of security in 0.5.1 and 0.5.0. The language has not changed. **Please update, and build again every program that asks other servers with `fetch` or `postgres`.** A program contains the runtime of the compiler that built it.

- **A server cannot change the memory of its client.** When a server with an accepted certificate ended its TLS connection and sent much more in the same moment, the client wrote these bytes over other values of the program. This concerns `fetch` and connections to PostgreSQL with TLS. Now nothing behind the end is kept.
- **Floods do not stretch time limits.** A server that sent only records without data, or somebody who sent wrong answers of a name server without a pause, could keep a request longer than its `timeoutMillis`.
- **The end of a worker closes no file of another one.** When a worker was killed at the very moment in which it started a program, the server closed a descriptor that the system had already given to somebody else. So another client could lose its connection, or another handler its file.
- **A check that was left out wrongly.** A file with holes can say that it has almost 8 EiB. `fileBytes` took this length, although the optimizer relies on no length above 1 EiB, so `list[data.len * 2]` could read or change memory in front of the list. Such a file is an error now, and parts of up to 1 EiB still work.
- **The extension for VS Code never starts a program of the open folder.** Before, it did when the `PATH` had an entry such as `.` and the window was opened from that folder.

## 0.5.1

Released on 24 December 2026. It repairs two faults that the day under load found in 0.5.0. The language has not changed.

- **The supervisor of a server keeps no memory of workers that ended.** In 0.5.0 it lost the text of the line that says why a worker ended. The memory of a server whose workers crash or are killed again and again grew without end.
- **An idle worker gives all free memory back.** In 0.5.0 it could overlook large blocks that a request released as its very last step, and keep up to 64 MiB until a later request. Answers were not affected.

## 0.5.0

Released on 24 December 2026. The first version of this repository. [Production readiness](docs/production-readiness.md) says what has been tested, and [the open points](PENDING.md) say what is missing.

- **The language** has enums with a checked `match`, maps, whole records from and to JSON, values that change in place, constants, default values, expressions such as `items.filter(item => item.price > limit)`, names of its own for every file, and regular expressions.
- **One word for one operation.** Every operation has one name and stands behind the value that it belongs to, such as `text.trim()` and `list.len`.
- **Failures are values.** Whatever can fail gives a `Result`. `?` passes a failure on, at any place of an expression, and a program that nobody handles it in ends with the reason, the file and the line.
- **Mistakes come out early.** A failure that nobody looks at, a line that does nothing, a variable that nobody reads and a type that can have no value do not compile. Messages name the cause, what stands there and what to write instead, also as JSON for tools and AI assistants. [A page](docs/errors.md) explains every code, and `duoryn guide E204` prints its chapter.
- **Servers** keep connections open and speak WebSocket. Up to 512 workers share them. Streams, files, forms, cookies, metrics, background jobs and cron schedules are part of the library. Slow clients hold up nobody, large files take no memory, and the server counts and tells what it refuses.
- **All processors** work on a list with `items.parallelMap(work)`. When one item fails, the reason names it, its line and the mistake.
- **Other services** are reached with an HTTP client and a PostgreSQL client. Both speak TLS 1.3. When a request fails, the reason names the step, the limit and the server.
- **Speed.** An optimizer works on whole functions. Eight small programs run as fast as in C, and 28 kinds of everyday work as fast as in Rust. The [comparison](docs/comparison.md) has all measurements, also those in which Duoryn is slower.
- **Other systems.** The portable edition runs console programs of up to 256 KiB on Windows, macOS and Linux ARM64, and names the same places in its errors.
- **Tools.** One language server for all editors, an extension for VS Code, all errors of a program at once, and `duoryn guide` for every operation.
