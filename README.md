# Duoryn 0.22.0

[Website](https://www.duoryn.com/) · [Get started](https://www.duoryn.com/get-started) · [Learn](https://www.duoryn.com/learn) · [Documentation](https://www.duoryn.com/docs) · [Playground](https://www.duoryn.com/playground) · [Duoryn, C, C++, Rust and Zig](docs/comparison.md) · [For AI assistants](docs/ai-guide.md)

Duoryn is a general-purpose, memory-safe programming language. It compiles in hundredths of a second to one small and fast program without dependencies. There is no garbage collector, and there are no lifetimes in the source. Every value behaves like a copy of its own, and the memory is shared until somebody changes it. A forgotten case, an ignored failure or a file access that a function does not declare is an error of the compiler. Today it is at home on Linux, on x86-64 and ARM64, with servers, tools, jobs and data. Console programs also run on Windows and macOS.

```duoryn
use http

record Item { name: Text, cents: Int, count: Int = 1 }
record Order { items: List<Item> }

fn total(order: Order) -> Int { return order.items.sum(item => item.cents * item.count) }

// The question mark returns the error of a failed step to the caller.
fn readOrder(body: Bytes) -> Result<Order> {
    return fromJson<Order>(tryText(body)?)
}

fn handle(req: Request) -> Response {
    match readOrder(req.body) {
        Ok(order) { return jsonResponse(200, toJson(total(order))) }
        Err(reason) { return jsonResponse(400, toJson(reason)) }
    }
}

fn main() uses net {
    listen(8080)?
    serveHttp(handle, 4)
}

test "an item without a count counts once" {
    let order = """{"items": [{"name": "tea", "cents": 250}]}"""
    assert(handle(Request { path: "/", body: order }).body == "250")
}
```

`./duoryn run examples/service.duo` starts this program, and `curl -d '{"items": [{"name": "tea", "cents": 250, "count": 2}]}' localhost:8080` answers with 500. A field that is missing gives the status 400 and `"missing value at /items/0/cents"`.

The compiler, its code generator, the runtime and the standard library are written in Duoryn. The compiler builds itself in less than a second.

**0.22.0 is an experimental release.** Use it for internal services, tools and experiments. It is not ready for payments or personal data, because nobody outside of the project has reviewed it yet. [Production readiness](docs/production-readiness.md) says what has been tested, and [the open points](PENDING.md) say what is missing.

## Why Duoryn

Duoryn is for programs that should be safe, fast, small and easy to check, whether a person or an AI assistant writes them. The same JSON service in four languages, with the same answers on the same machine:

| | Duoryn | C++, Drogon | Rust, axum | Zig, httpz |
| --- | ---: | ---: | ---: | ---: |
| Of fifteen typical mistakes go on as if nothing was wrong | 0 | 12 | 7 | 4 |
| Memory with 1,000 waiting clients | 4.9 MiB | 13.5 MiB | 17.9 MiB | 21.4 MiB |
| 99 of 100 answers arrive within | 0.31 ms | 0.78 ms | 0.59 ms | 0.59 ms |
| Requests per second on four processors | 225,791 | 210,673 | 186,593 | 220,688 |
| From a change to a finished program | 0.02 s | 7.1 s | 1.8 s | 20.2 s |
| Size of the program | 0.21 MB | 0.15 MB and 25 MB of libraries | 0.87 MB | 0.58 MB |

For now, programs for hardware, servers on other systems than Linux, programs for macOS and programs that need many libraries are better off with C, C++, Rust or Zig. [Duoryn, C, C++, Rust and Zig](docs/comparison.md) has all measurements and says when to choose which.

## Download

[Duoryn 0.22.0 on GitHub Releases](https://github.com/duoryn/duoryn/releases/tag/v0.22.0) · [Checksums](https://github.com/duoryn/duoryn/releases/download/v0.22.0/SHA256SUMS) · [What is new](CHANGELOG.md)

| Operating system | CPU | Edition | Console programs, files, libraries for JavaScript | Servers, databases, native programs |
| --- | --- | --- | --- | --- |
| Linux | x86-64, 4 KiB pages | [Native compiler and runtime](https://github.com/duoryn/duoryn/releases/download/v0.22.0/duoryn-0.22.0-linux-x86_64.tar.gz) | yes | yes |
| Linux | ARM64, 4 KiB pages | [Native compiler and runtime](https://github.com/duoryn/duoryn/releases/download/v0.22.0/duoryn-0.22.0-linux-arm64.tar.gz) | yes | yes |
| macOS | Apple silicon | [Portable](https://github.com/duoryn/duoryn/releases/download/v0.22.0/duoryn-0.22.0-macos-arm64.tar.gz) | yes | no |
| macOS | Intel | [Portable](https://github.com/duoryn/duoryn/releases/download/v0.22.0/duoryn-0.22.0-macos-x86_64.tar.gz) | yes | no |
| Windows | x64 | [Portable](https://github.com/duoryn/duoryn/releases/download/v0.22.0/duoryn-0.22.0-windows-x86_64.zip) | yes | no |
| Windows | ARM64 | [Portable](https://github.com/duoryn/duoryn/releases/download/v0.22.0/duoryn-0.22.0-windows-arm64.zip) | yes | no |

The native editions for Linux also run in WSL and in containers, and each makes programs for both processors, and [programs with and without windows for Windows](docs/language.md#programs-for-windows). The [portable edition](portable/README.md) brings its own Node.js runtime and runs console programs through WebAssembly. It also builds native programs for Linux, and [libraries that JavaScript can call](docs/language.md#calls-from-javascript) in browsers, at the edge and on servers. With Node.js 24 the [single module](https://github.com/duoryn/duoryn/releases/download/v0.22.0/duoryn-0.22.0-portable.mjs) is enough.

```sh
curl -fLO https://github.com/duoryn/duoryn/releases/download/v0.22.0/duoryn-0.22.0-linux-x86_64.tar.gz
curl -fLO https://github.com/duoryn/duoryn/releases/download/v0.22.0/duoryn-0.22.0-linux-x86_64.tar.gz.sha256
sha256sum -c duoryn-0.22.0-linux-x86_64.tar.gz.sha256
tar -xzf duoryn-0.22.0-linux-x86_64.tar.gz
cd duoryn-0.22.0-linux-x86_64
./duoryn run examples/hello.duo
./duoryn install "$HOME/.duoryn"
```

The last line copies the compiler to `$HOME/.duoryn/current`. Add this folder to your `PATH`. Every file of a release has an [attestation](docs/releases.md#verify-the-release-identity) that tells which revision and which workflow built it. Use trusted programs only.

VS Code gets errors, completion, renaming and more from the [extension](editors/vscode/README.md), which is `duoryn-0.22.0.vsix` in the release. Other editors use the same [language server](docs/language.md#using-tools-from-an-editor-or-ai-agent), `duoryn lsp`.

## Start a project

```sh
duoryn new demo
duoryn run demo
duoryn test demo
duoryn build demo -o demo-app
./demo-app
```

The program starts in `demo/src/main.duo`. The compiler carries the [standard modules](std/), so it needs no network. `duoryn guide split` explains an operation, and `duoryn guide http` lists a module.

| To read | Content |
| --- | --- |
| [Duoryn on one page](docs/ai-guide.md) | The whole language by example, for people in a hurry and for AI assistants |
| [Language guide](docs/language.md) and [reference](docs/reference.md) | Every feature with its rules, and every operation with its types |
| [Errors of the compiler](docs/errors.md) | What every error code means and how to repair it |
| [Duoryn, C, C++, Rust and Zig](docs/comparison.md) | Mistakes, speed, memory, how the five work inside, and when to choose which |
| [Memory](docs/memory.md) and [the compiler](docs/architecture.md) | What the compiler proves, and how compiler, server and stores work |
| [Versions and support](docs/versions.md) | What may change, which version gets repairs, and what happens to your data |
| [Services on Linux](docs/server-trials.md) | Container, systemd, proxy, metrics and tests under load |

## Examples

| Command | What it shows |
| --- | --- |
| `./duoryn run examples/service.duo` | The service from the top of this page |
| `./duoryn run examples/notes.duo -- 8080 notes.db` | A JSON service with a store |
| `./duoryn run examples/login.duo -- login.db 8080` | A login with sessions, after `-- login.db add NAME` with the password as input |
| `./duoryn run examples/jobs.duo -- 8080 outbox.db http://127.0.0.1:9000/hook` | Events that reach another service even after a restart |
| `./duoryn run examples/server.duo -- 8080` | A small server with four workers and tests |
| `./duoryn run examples/orders.duo` | Every state of an order as an `enum`, and a `match` that handles all of them |
| `./duoryn run examples/report.duo` | JSON to records, a map with sums, and an error that names the place in the JSON |
| `./duoryn run examples/shop.duo` | Records, lists and arithmetic |
| `./duoryn run examples/results.duo` | Two versions of a list, and an error that the caller handles |
| `./duoryn run examples/storage.duo -- demo.db put hello` | A value in a store, with `get` in place of `put hello` to read it |
| `./duoryn test examples/parallel.duo` | Failure and cancellation in parallel work |
| `./duoryn run examples/blocks.duo` | Copies that share memory until one of them changes |
| `./duoryn run examples/ai.duo` | A dot product and a ReLU activation |
| `./duoryn run examples/tasks.duo` | A list of things to do in a window |
| `./duoryn run examples/gallery.duo` | A window with every button, list, menu and table of the library |
| `./duoryn run examples/notebook.duo -- notes` | Notes in a window, kept as files of a folder |
| `./duoryn explain examples/future.duo --memory` | What the compiler knows about the memory of a program |

## A 64 MiB value with two live bytes

Run `./duoryn run examples/future.duo`. The program reads a packet of 64 MiB, allocates another buffer of that size and still reads the first and the last byte of the first packet.

```duoryn
fn process(packet: Bytes) {
    assert(checksum(packet) == 4362076160)
    assert(memoryLive() == 2)
    retains packet <= 2B

    let next = bytes(64 * 1024 * 1024, 66)
    print(packet.len)
    print(packet[0])
    print(packet[packet.len - 1])
    assert(checksum(next) == 4429185024)
}
```

The [complete example](examples/future.duo) defines `checksum` and `main`. After the loop the compiler knows which positions the rest of the program can still read. It keeps those two bytes and the length, and releases the rest. The `retains` line is optional. With it, the compiler refuses a later change that would need more than two bytes. See [the memory guide](docs/memory.md) for branches, indexes that are only known at run time and shared parts.

The [log reader](examples/log-reader.duo) uses the same idea for large files. It reads windows of 256 KiB, counts entries, adds up response times and collects the ids of failed requests, and declares `peak 8MiB` for all its memory.

## Build the compiler

The file `duoryn` in this repository is the compiler that builds the next one.

```sh
git clone https://github.com/duoryn/duoryn.git
cd duoryn
./duoryn bootstrap src/compiler.duo src/core -o duoryn.next
./duoryn.next build src/compiler.duo -o duoryn.check
cmp duoryn.next duoryn.check
```

`./duoryn verify` does this without a new file, compares the result with the compiler byte by byte and runs the project checks. `./duoryn verify --production` adds three builds in a row and 100,000 random checks of memory and lists. `python3 -B tests/application_checks.py` runs the application tests and `python3 -B tests/fuzz.py --seconds 60` compares random programs with models in Python. More is in [tests under load](docs/server-trials.md#tests-under-load) and in [how to contribute](CONTRIBUTING.md).

`./duoryn install ROOT NAME` keeps several versions side by side, and `./duoryn rollback ROOT NAME` goes back to one of them. See [the compiler guide](docs/architecture.md#offline-deployment-and-rollback).

The comparisons with other languages, their programs and their raw results are in [duoryn/benchmarks](https://github.com/duoryn/benchmarks). Nothing here loads code from there.

## License

Duoryn is distributed under the [MIT License](LICENSE). The portable packages contain Node.js, whose license and notices are in `runtime/LICENSE`.
