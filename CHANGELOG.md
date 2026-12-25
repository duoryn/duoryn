# Changelog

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
