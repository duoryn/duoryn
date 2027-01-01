# Changelog

## 0.23.0

Released on 1 January 2027.

Programs for 0.22.0 build as they are, with one exception: `strokePieces` of the module `draw` is gone. `strokeMask(pieces, width)` gives the covered pixels of a line directly, and `linePieces(path, zoom)` the pieces of a path for it.

- **Files inside the program**: `const LOGO: Bytes = embed("logo.png")` puts a picture, a font or a page into the program when it is built. It then needs no file beside it and no permission.
- **A kernel starts from a disk.** `duoryn build app.duo -o app.img --target kernel` makes a disk that a computer with UEFI starts, also from a USB stick, and `-o app.efi` the program alone. `print` draws its letters on the screen of the firmware. New are `screenWrite` for text at any place in 16 colors, and `bootScreen`, which tells where the points of the screen stand. Tried in QEMU, not yet on a real computer.
- **Drivers for devices that use memory themselves**, such as disks, network cards and USB: `deviceMemory` gives a kernel memory for them, and the memory of a device may now stand beyond 512 GiB, where UEFI likes to put it. The example kernel has such a driver: keyboards and mice at USB, which can also come and go while it runs. `print` on the screen for letters writes only what changes, which makes it three times as fast in an emulator.
- **Curved lines are as thin as they should be.** The soft edge of each curve in a `Shape.path` was nearly solid, so icons looked heavier than in a browser. They are also drawn more than twice as fast.
- **A field can grow with its text**: `Entry { lines: 1, most: 6 }` is as high as its text needs, up to six lines, and then scrolls. Lines that are too long and go on below count as they look.
- **Screen readers read and use every window** of `ui` on Linux, without a line in the program: kinds, names, values and states of all controls, texts letter by letter, lists, tables and dialogs, and what changes. A reader can press, tick, write and choose numbers. Tried with Orca. A control of one's own takes part as soon as it says what it is with `says`. `Says` with the role `dialog`, `radio`, `link` or `picture` is understood too.
- **Files can be dropped into a window** from the file manager: `droppedFiles(name)` gives those for a control, a zone or the whole window, and `filesOver(name)` tells while the user holds some over it. In `window` these are `takeFiles`, `filesDropped` and `filesAbove`. On Linux and Windows.
- **Full screen, maximizing, and the place of last time**: `setForm` and `formOf` change and tell how a window stands on the screen. `windowMemory` gives its place, size and form as a text, and `WindowOptions.like` brings them back. On Linux and Windows. The guide shows how a program asks before it closes.
- `windowPlace` tells where the window stands on the screen and how large it is.
- A very long text from the clipboard, which another program gives in pieces, arrives.
- **Notices on the desktop**: `noticeOutside` shows one that the user also sees while the window is hidden, with buttons, and `outsideUsed` tells which was pressed. `isInFront` tells whether the window has the keys. On Linux, and without buttons on Windows.
- **A picture in the bar of the desktop**: `barIcon` shows one with a menu, and `barUsed` tells what the user chose. With `WindowForm.Hidden` a program goes on there without a window. On Linux and Windows.
- **Chinese, Japanese and Korean can be written.** Fields of `ui` work with the input method of the desktop: the unfinished text stands in the field, and its list of words below the cursor. This needs IBus, which GNOME brings along, and has been tried with its Japanese method. A field for a password gets the keys alone. A program with a window of its own says with `typeAt` where its cursor stands.
- **Emoji have their colors** in windows and in `draw`: 😀 with skin tones, flags, families and keycaps, from the font of the system. Both kinds of such fonts work, small pictures as on Linux and layers as on Windows. The painter takes them from a font in `spare`. New in `font` are `hasColors`, `glyphPicture`, `glyphLayers` and `isEmoji`. Fonts with gradients in their layers show no colors yet.
- **Numbers stand still and where they belong.** `Entry.align` puts the text of a field into the middle or at its end, `even: true` in `Entry` and `Type` gives all digits the same width (`evenDigits` in `font`), and `numberField` has both. `Says` has `least`, `most` and `step`, which `numberField` and `slider` tell.
- **The module `dbus`** talks to the other programs and services of a Linux desktop: it calls them, hears their signals, and answers under a name of its own.
- **`whenTaken`** of the module `ui` gives a number as it was when the user took a control, until it is let go. So `if touch.held { wide = whenTaken(wide) + touch.goneX }` moves an edge without a variable of its own.
- In a window from right to left a field with many lines has its text at the right, as its hint and a field with one line.
- In a field with many lines and without a frame of its own the scroll bar no longer touches the letters.
- **`addressLimit(connections)`** before `serveHttp` says how many connections one address may have open, so one visitor cannot push out all others.
- A program that waits for the lock of a store gives up after ten seconds without a change, and no longer after two. A busy disk can take longer than that for a single write, and then the others were told that the store is busy although all was well. Nothing was lost.
- E303 names the function value that a function calls, when nothing else in it needs the permission.

## 0.22.0

Released on 1 January 2027.

Programs for 0.21.0 build as they are, with one exception that the compiler names:

- `use window`, `use draw`, `use font`, `use png`, `use ui`, `use uiparts`, `use uitable`, `use uifiles`, `use atomic` and `use binary` now load modules of the standard library, also when a file of this name of your own lies beside the program. Write `use ./draw` for yours, which works in 0.21.0 too.

A tool that reads the list of functions from `check --json` or `lint --json` now finds it in `explain --json`.

What is new:

- **Programs with windows.** The module `ui` has buttons, fields, lists, dialogs and a layout, `window` a window with pixels of your own, and `draw` and `font` make pictures of shapes and letters. Everything is in the program itself. [The guide](docs/language.md#windows-on-the-desktop) has an example.
- **Texts in Arabic, Hebrew, Hindi, Bengali, Tamil, Telugu, Thai and related scripts** come out right in pictures and windows: letters join, signs stand where they belong, both directions work in one line, and each word takes a font that has its letters. `textLine`, `caretAt`, `byteAt` and `markedParts` are for fields in which somebody writes, and `letterStarts` of the module `unicode` tells where a letter with its signs begins. All controls of `ui` show these texts, and `fromRight` in a `Theme` turns a whole window around. [The guide](docs/language.md#texts-in-all-scripts) has an example.
- **Controls for whole applications.** Menus in menus, popups, notices, lists with a search, text over several lines with undo, and fields for source code are in `ui`. `uiparts` adds tabs, panes, sliders and fields for numbers and days, `uitable` tables and trees with a hundred thousand rows, `uifiles` the dialog for files, and `png` reads pictures. One program can have several windows, and a `Theme` of values gives all of it another look. An entry of a menu and the panel of a menu can have contents and a look of your own. On Linux all of them work with fingers on a touch screen: lists follow them, and a long press opens the menu of a control. `setClipboard` gives a text to the clipboard. `skipTab` lets the Tab key go past a control of your own. `examples/gallery.duo` shows every one.
- **Records and enums take type parameters**: `record Queue<T> { items: List<T> = [], most: Int }` and `enum Tree<T> { Leaf Node(left: Tree<T>, value: T) }`. So a queue, a cache or a tree is written once for all types. `Queue<Int>` is a type of its own with no cost at run time, and a value such as `Pair { first: 1, second: "a" }` finds its types itself. [The guide](docs/language.md#records-and-generics) has examples.
- **A program that runs once.** With `firstStart` of the module `window` a later start hands its arguments over to the first one, whose window comes to the front. [The guide](docs/language.md#a-program-that-runs-once) has an example.
- **Work beside a window.** While `parallelMap` or `runProgram` waits in a function of `together`, the other functions go on, so a window stays alive during a long calculation. [The guide](docs/language.md#work-beside-a-window) has a whole program. In a request handler nothing has changed.
- **`waitForOthers` and `wakeOthers`** let functions of `together` wait for each other without looking at a clock again and again.
- **Programs for Windows.** `duoryn build app.duo --target windows` makes an `.exe` on Linux, also with windows from the same source. Servers, the database, `parallelMap` and other programs do not work there yet, and the compiler says so with the new error E308. GitHub runs them on Windows Server 2025 and Windows 11 for ARM64. [The guide](docs/language.md#programs-for-windows) tells more.
- **Programs without a system.** `duoryn build app.duo --target kernel` makes an image that has the machine for itself, for a kernel of your own. It starts in QEMU on x86-64, and has not been tried on a real machine yet. The new permission `machine` covers ports, device memory, interrupts and the programs of users. [The guide](docs/language.md#programs-without-a-system) has examples, and `examples/kernel` a small kernel.
- **`duoryn package` makes a file that installs a program**: a `.deb` or `.rpm` with an entry in the menu, a `.tar.gz` with an installer, a ZIP for Windows with icon and version in the `.exe`, or a setup for Windows. The section `[opens]` of `duoryn.toml` says which files and links a program opens. It needs no other tools, and the same sources give the same bytes. [The guide](docs/language.md#a-file-that-installs-your-program) has the settings. `duoryn pack` is still there for modules in source.
- `duoryn test -o PATH` writes the tests as a program, and `systemName()` tells for which system a program is built.
- **`for i, item in items { }`** names the position and the item of a list, of Bytes and of the parts of a text.
- **`Color.all`** is the list of all variants of an enum without values, for example for a menu or a check of every case.
- **`tryDividedBy`, `tryRemainder`, `trySquareRoot` and `tryRaised`** of the module `decimal` return an error where the others stop the program.
- `check --json` and `lint --json` print only `{"ok":true}` when nothing is wrong.
- **The module `atomic`** has `dbUpdate`, which changes a value of the store and runs again when somebody else was faster.
- **`linkTarget` and `createLink`** read and make symbolic links, so a program that unpacks files can stay inside its folder.
- `parseLocal(zone, "2026-12-22T16:34")` of the module `time` reads a time as people in a zone write it.
- The module `math` has `seededInt`, `shuffled` and `bitCount`.
- **The module `binary`** has numbers with the highest byte first and bytes from a list of numbers.
- `compress` also writes `"deflate"` and `"raw"`, as PNG and ZIP files need them, and there is `adler32`.
- A file whose `main` has a `?` can be loaded by another file. This ended with E209 before.
- `held.answer(4)` always calls the function in the field `answer`. When several files had a function with this name, one of them could be taken, and the program did not build with E206.
- The message for a `?` behind a value that cannot fail says to leave it out, `print` of an Option of an enum shows code that compiles, and `Decimal(0)` names `decimal(n)`.
- `duoryn guide` finds `tcp`, `socket`, `recursive` and `parameters`, and shows the paragraphs of the language guide for a word without an entry of its own.
- `build` and `run` of a program that reads an Option five or more records deep, as `a.b.c.d.e.f.getOr(0)`, work. They ended with `owners.duo:245: assertion failed`.
- An arm such as `else(x) { }` in a `match` of an enum gets a message. The compiler ended with a failure of its own or printed parts of its memory.
- The language server finds all uses of a name in a generic function with `return match`, also when its first arm is `None`. A rename left some of them as they were.
- `duoryn doc` also shows the default value of a field that is a function, such as `run: fn(Int) -> Int = x => x`.
- `putNumber` with four bytes, such as a pixel or a field of a protocol, takes about a third less time.
- The one page for assistants said that `0xff` has to be written as `255`. Hexadecimal numbers and `1_000_000` have always worked, and the guide now says so. The page also shows when an enum is better than a text.

## 0.21.0

Released on 31 December 2026.

Programs for 0.20.0 build as they are, with two exceptions that the compiler names:

- `together` and `togetherMap` are now names of the language, so a function of your own needs another one.
- `use kafka` now loads the module of the standard library, also when a `kafka.duo` of your own lies beside the program. Write `use ./kafka` for yours. An error about a name that the library does not have says so, and `duoryn lint` finds the other cases. The same goes for `certificates`, `grpc`, `hpack`, `http2`, `http2line`, `mqtt`, `protobuf` and `unpack`.

What is new:

- **`holdRequests(until)` lets new requests wait without a process.** No worker of the server begins with a request before this time of `monotonicNanos()`, and the requests wait in their connections. Afterwards they begin in the order in which they came. Everything else goes on: requests that have begun, answers that come later, functions of `runEvery` and WebSockets. Until now a program with a limit for requests had to let each one above it sleep in its handler, which takes a process for each.
- `requestArrived()` tells when a request came in, so a handler can refuse with 503 what has waited too long. It works with HTTP/1.1, HTTP/2 and TLS and costs a request nothing that does not ask. `heldRequests()` and `serverState().held` tell how many `holdRequests` lets wait. [An example](docs/language.md#a-pause-for-new-requests).
- `fileInfo` also tells the owner of a file, as a fourth number. So a program can refuse a folder that another user has made, for example in `/dev/shm`.
- `confine` with `keepsRights: true` also refuses every change to the rights, owner, times and attributes of a file by its path. Without it a confined program can still change those of files outside that belong to its user.
- **A handler can read a request body while it comes in**, so an upload may have any size and needs little memory. `bodyInParts(req => req.path == "/upload")` says for which requests, and `receiveBody(262144, 10000)?` gives the next part. The answer can begin before the body has ended. [The guide](docs/language.md#large-uploads) has an example.
- `sendTrailer(name, value)` adds a header behind an answer in parts, for example a checksum.
- **The server speaks HTTP/2.** `useHttp2(2)` from the new module `http2` before `serveHttp` is all, and handlers stay as they are. A browser then asks for all parts of a page at once over one connection. [The guide](docs/language.md#http2) tells the limits.
- **`fetch` and `fetchAll` speak HTTP/2** with `http2: true` in the request. All requests of one `fetchAll` to a server then share a connection, and `trailers` in the answer has the headers behind the body.
- **Services with gRPC.** `duoryn proto shop.proto` writes a module with a record for each message and a function for each call, and the modules `grpc` and `protobuf` do the rest: calls with one message or with streams in both directions, many at once over one connection, and the answers of a server. [The guide](docs/language.md#grpc) has both sides.
- **The new module `mqtt` speaks MQTT 5 and 3.1.1**, with devices and between programs. It listens to topics and publishes with every quality, over TLS too, and handlers of a server share a few open connections. A program that was away gets the messages that came meanwhile. [The guide](docs/language.md#mqtt) has both sides.
- **The new module `kafka` sends and reads records of Kafka.** Several programs share the work of a group, and a cluster may lose a server meanwhile. It logs in with SCRAM or PLAIN, over TLS too, and reads records in every packing. [The guide](docs/language.md#kafka) has both sides.
- **Packages have a version and a checksum.** `duoryn pack` makes one file of a package, and `duoryn add prices https://example.org/prices-1.2.0.duopack` adds it with all that it needs. Every build compares its files with the SHA-256 in `duoryn.toml`. [The guide](docs/language.md#packages-of-others) has an example.
- **`gdb` shows lines and variables.** `duoryn build app.duo --debug` makes a program that stops at a line, goes on step by step and shows texts, lists, records, maps and enums. [The guide](docs/language.md#a-debugger) has the commands.
- **Loops over the words, lines or characters of a text are quicker**: `for word in text.split(" ")` takes the parts one after the other and makes no list, so it needs hardly any memory. Counting words takes 30 percent less time, and `split` into a list 20 percent less where the texts are short.
- `compress` makes gzip and Brotli smaller and gzip quicker: 900 KB of JSON take 12 instead of 19 ms and give 5 percent fewer bytes. The result is always the same for the same input, but not the same as with 0.20.0.
- `data.intAt(at)` reads eight bytes without a call, also in a loop.
- `base64`, `fromBase64`, `hexText` and `fromHex` work on eight letters at once. For 3 MB `base64` takes 6 instead of 13 ms, `fromBase64` 7 instead of 34 ms and `fromHex` 9 instead of 71 ms.
- A certificate with a day that its month does not have, such as 30 February, is a malformed certificate. Until now it counted as a day of the next month.
- **Native programs for Linux on ARM64.** `duoryn build app.duo --target arm64` makes one on any machine, and there is a compiler for ARM64 itself. Servers, stores, the profiler and `gdb` work there as on x86-64. [The guide](docs/language.md#another-processor) says what such a machine needs. The package for Linux on ARM64 is now the native edition and no longer the portable one.
- **Signatures, key agreement and TLS work on older processors again.** From 0.16.0 to 0.20.0 a program ended there with an illegal instruction as soon as it used X25519, Ed25519, P-256, P-384 or RSA. This concerned processors that know CRC-32C but not ADCX and ADOX: those of Intel before Broadwell, and those of AMD before Zen.
- `requestAddress()` no longer asks the system at each request. The server keeps the address from the moment when the client connects.
- The TLS client accepts certificates with Ed25519, ML-DSA-65 and ML-DSA-87.
- The new module `unpack` reads Zstandard, LZ4 and Snappy.
- `openFetch(request)`, `sendFetch`, `nextFetch` and `endFetch` in the module `client` send the body of a request over HTTP/2 in parts while the answer comes in.
- When a server answers early and closes a connection with TLS, the client reads that answer. Until now the request ended with `connection lost`.
- `readLine(most)` reads lines beyond 16 MiB. A library for JavaScript takes texts of any length that way, and an answer of many megabytes no longer ends it in Node.js with `Maximum call stack size exceeded`.
- `watchConnection` and `watchedConnections` let one process wait for thousands of connections at the cost of one.
- **`together([() => a(), () => b()])` waits for several things at once.** While one function waits for a server, a database or a time, the others go on in the same process, and the results come in the order of the functions. `items.togetherMap(work)` hands every item to one function. Until now only `fetchAll` could do this, and only for requests over HTTP. A function of your own with this name now needs another one.
- **The new module `certificates` makes certificates**: one that signs itself for a test, an authority of your own with certificates for your services, and the request that a public authority such as Let's Encrypt signs. Until now this needed `openssl`.
- **The clients also speak TLS 1.2**, with servers that know nothing better. They take only what is still safe there: fresh keys from X25519, P-256 or P-384, AES-GCM or ChaCha20-Poly1305 and the extended master secret. `onlyTls13: true` in a `FetchRequest` allows nothing below TLS 1.3. Until now such a server needed a gateway.
- The clients can agree on keys with P-384, also in TLS 1.3.
- **The function for `parallelMap` can use files, shared memory, the clock, random numbers and a store.** Until now it could use no permission. Sockets and other programs stay impossible. [The guide](docs/language.md#parallel-work) says what happens to open files, locks and shared memory.
- `items.parallelMap(work, 30000, 4)` uses at most four processes, so one request does not take the whole machine. Without this number it is one for each processor, also with more than 64. They start in less than half of the time: sixteen take 0.8 instead of 1.8 milliseconds, and with 30 MB in variables 6 instead of 14.
- `fetch` with `onlyPublic: true` never reaches this machine or its network, for a URL that a visitor chooses. It checks the address to which it connects, not only the name. `isPublicAddress(address)` tells the same about an address.
- `fetchPacked(request)` asks for an answer compressed with Brotli or gzip and unpacks it. `unpackedResponse(response, most)` does it for the answers of `fetchAll`.
- `option.map(value => ...)` and `result.map(value => ...)` work on the value inside and leave `None` and errors as they are.
- `PatternMatch` has the field `places` with the start and the end of each group, and -1 for a group that took no part in the match. Until now it looked the same as a group that matched an empty text.
- `decompress("br", data, most)` reads Brotli, for example the answer of a server that sends nothing else. Until now the module `compress` could only write it.
- A function that is kept as a value can call itself: `let f: fn(Int) -> Int = n => if n < 2 { 1 } else { n * f(n - 1) }`. Until now its name was unknown behind the `=>`.
- The module `unicode` has the four forms of a text by Unicode: `nfc`, `nfd`, `nfkc` and `nfkd`. So `é` as one character and `e` with a mark behind it become the same key.
- The module `crypto` has `sha384` and `hmacSha384`.
- `openFile` and `readAt` work with files of the system such as `/proc/self/statm`, which tell no size. So a program can read one again and again without opening it each time.
- A function behind `=>` can read any number of variables around it. Until now they counted towards the 16 parameters of a function, and they still do when it changes one of them.
- **The portable edition works with files and shared memory.** `openFile`, `mapShared`, `syncFile`, folders, locks and all other functions for files give the same answers as on Linux, in Node.js, Bun and Deno. What stands below `/dev/shm` never leaves the memory there.
- **A library for JavaScript has files in a browser**, which stay when the page is closed: `load(module, await browserFiles("notes"))` in a worker. Each name has one owner at a time, and after a crash or a power cut every file is whole. [Files in a browser](docs/language.md#files-in-a-browser) shows it.
- **A library for JavaScript keeps its variables, cells and open files from one call to the next.** So it can open a large file once and answer many calls with it. Until now every call began anew. After a mistake in a function that keeps something the library ends and says so, and `close` gives its files and locks back.
- **The portable edition has room for large programs.** Its compiler and the programs that it runs can use up to 4 GiB of memory instead of 256 MiB, so the limits for source text and machine code are those of the native compiler. A library for JavaScript keeps 256 MiB, and `build --max-memory 1024` gives it more.
- **Signatures and key agreement work in the portable edition**: X25519, Ed25519, P-256 and RSA. Until now they ended the program there.
- **Digests and ciphers are up to 300 times faster in the portable edition.** They were JavaScript and are now functions of WebAssembly, with vectors. AES-256-GCM went from 4.5 to about 180 MB a second, SHA-256 from 76 to 220 and SHA-512 from 1 to 350, and a key agreement with `mlkem1024Wrap` from about 10 to 0.3 milliseconds.
- **Programs are smaller**, a large one by about a quarter. The table that names the file and the line of each call behind an error takes an eighth of the room. In the portable edition a call and the access to a field also take fewer bytes, so a library of 10 MB for a page now has 7.4.
- **`passwordHash` and `argon2id` are 2.5 times faster**, and in the portable edition four times. With 64 MiB and three rounds they take about 0.24 seconds instead of 0.62.
- Behind `=>`, a last line such as `Err("no")`, `None` or `[]` takes its type from a `return` before it. Until now it needed the type in words, and the reason for `Err` led the wrong way.
- **The compiler no longer runs without end** on some programs with a stored function such as `_ => work(file)`, which passes over its value and uses a variable around it.
- **`writeFile` no longer fails because of a file that a killed program has left behind.** In a browser the reason `it exists already` could come when a page had ended in the middle of a write and a later one wrote at the same moment after its start.
- `environment` tells the real variables in Node.js, Bun and Deno, and a second `build -o app.mjs` replaces the first one.
- The module `crypto` has `md5`, for old formats and protocols only. It is not secure, and neither is `sha1`.
- The portable edition no longer refuses a program in which a function for `parallelMap` works with `dot32` or `dot8`, also far below it.
- Without other processes, as in the portable edition, `parallelMap` now gives an error for results of every kind. With texts, lists or records as results it ended the program.
- Repaired: the editor did not count `items.parallelMap(work)`, `runEvery(1000, work)` and `serveHttp(work, 4)` as uses of `work`. Renaming the function left them as they were, and the program no longer compiled.
- Repaired: a server that was asked to stop while a slow client was still taking an answer dropped the next request that this client had sent already. It answers it now, as it does with all others that came before the signal.
- Repaired: a program with a variable outside of functions and 3.7 MB of source or more, modules included, got `core.duo` as the name of every file in its errors, and `check --all` could stop in the middle or report errors that are none. Its code was right. 0.19.0 and 0.20.0 have this fault.

## 0.20.0

Released on 31 December 2026. It is small, so that the repair of requests is out quickly.

- **A request that a client sends together with the one before it is no longer lost when that one is answered later.** With `answerLater` or `startAnswer`, the first answer came and then the end of the connection, and the handler never saw the second request. Now it waits until the first answer is out, as it always did behind an answer that the handler gives itself. What waits counts for `bufferLimit`.
- A loop `while true` that only `return` leaves can be the end of a function behind `=>`, and of a part of `if` or `match` that gives a value. In a function with a name this was always right, but here the compiler asked for a value behind the loop.

## 0.19.0

Released on 30 December 2026. Two reviews went through the new parts before that, and what came out is repaired.

- **Programs that were started separately can share memory.** `mapShared` puts a part of an open file into the shared memory, so every program that does the same has it in common. A file that is open for reading only gives a part that this process can only read, and the system enforces it. It needs no `shareMemory`. `unmapShared` takes the part back, so a program can look at many files one after the other. Shared memory can now have addresses for 64 TiB instead of 1 TiB.
- `sharedAdd` and `sharedSwap` are steps on a number anywhere in the shared memory that no other process can divide. `sharedWait` sleeps until such a number changes, and `sharedWake` wakes the sleepers, also those in other programs. Until now only the cells of `workGet` had this.
- **Servers with many workers are faster.** The connections of a server now belong to several queues instead of one, so its workers no longer wait for the same lock. A small answer over 64 connections: 380,000 instead of 360,000 a second with 16 workers, 374,000 instead of 325,000 with 64 and 331,000 instead of 202,000 with 128. A ledger that saves every change in a file gained 35%. When all workers of a queue compute for long, the others take its requests within about a millisecond.
- **`dot32`, `dot32At` and `dot32Rows` take less than half the time.** They add eight sums side by side, so the last digit of a result can differ from that of 0.18.0. `dot32Shared` does the same for a row in shared memory, without a copy.
- **`dot8`, `dot8At` and `dot8Shared`** add the products of numbers of 1 byte with a sign. A vector takes a quarter of the memory with them, and the sum is exact.
- **A new client is no longer cut off without an answer when a server has no free places.** Two workers could choose the same old connection. When the first one had closed it, the system gave its number to a new client, and the second worker closed that one. In a test with one processor this met about 1 of 1,000 new connections. Connections that have had their answer now also make room before those that still wait for one.
- Types of functions work in every generic call, such as `None<fn(Int) -> Text>()` at the end of a block or `return emptyList<T>()[0]` where `T` is a function. Both were refused before.
- `responseHeader("connection", "close")` makes an answer the last one of its connection.
- **`decompress` of the module `compress`** reads gzip, the deflate of HTTP and zlib, and the plain form in ZIP files. You say how many bytes the result may have, so a small message cannot fill the memory. Damaged, incomplete or longer data are an error.
- **Asking other servers is faster.** `fetch` and `receiveData` need one system call less for a small answer, and a worker looks for an open connection where it had its last one. A server that only passes on an answer: 50,000 instead of 47,500 a second with 32 workers.
- `bytes32` and `floats32` turn a list of numbers into Bytes with 32 bits for each number, and back.
- **Workers can open files of their own.** `openFile` now also works in a handler and in a job of `runEvery`. Such a file belongs to its worker, which can close it, and it is closed when the worker ends. Before, only files from before `serveHttp` could be used.
- **A process can remember something.** `var prices: Map<Text, Int> = emptyMap()` outside of functions is a variable of the process, so a worker keeps what it has worked out from one request to the next. `prices = new` and `exchange(prices, new)` change it as a whole, and reading it needs the permission `workspace`.
- Maps can have `Bytes` as keys: `Map<Bytes, Int>`.
- `sorted()` and `sortedBy` take `Bytes`, compared byte by byte. So a program can build one key out of several values and sort by it.
- **The strongest level against quantum computers.** The module `quantum` also has ML-KEM-1024 and ML-DSA-87: `mlkem1024Key`, `mlkem1024Wrap`, `mlkem1024Open`, `mldsa87Key`, `mldsa87Sign` and `mldsa87Signed`. The functions without a number keep ML-KEM-768 and ML-DSA-65.
- **Parts of `Bytes` and `Text` between 2 and 256 KiB are taken many times faster.** They always shared the pages of their source, which left small pieces of memory that nobody could use again. Now a part of up to 32 KiB is copied, and when nobody else holds the source, the part takes over its memory. To take 16 KiB out of a buffer that is not needed any more took 41 microseconds and now takes 0.5.
- **`assert` with `<`, `<=`, `>` or `>=` between two `Bytes` no longer damages the memory.** The comparison gave both values back although the program still used them, so it ended with a segmentation fault or went on with wrong values. The same comparisons outside of `assert`, and `assert` with `==` or with `Text`, were right. Versions 0.8.0 to 0.18.0 have this fault.
- A parameter that is a function can be named like an operation of lists, such as `find`, also when a module above has a function of this name. Before, the compiler stopped with a failed assertion when the function took variables with it.
- `fromHex` of the module `crypto` reads what `hexText` writes.
- The new module `unicode` has `plainLetters`, which takes the accents away: `Émile` becomes `Emile`. So a search finds words that somebody typed without them.
- **A program can start others that go on beside it.** `startCommand` of the module `process` gives the number of the new program, `statusOf` tells whether it has ended, and `stopCommand` asks it to end and forces it after a time. It ends with the program that started it. So one program can start the parts of a server, watch them and start them again. With `outlives: true` in the `Command` it goes on when this program ends.
- **A program can talk with another one while it runs.** `startTalk` of the module `process` starts it with a connection to its input and its output, so `sendData`, `receiveData` and `waitConnections` work with programs as with the network. With `outlives` it goes on when this program ends, sees that its input has ended, and can still clean up.
- **Folders and files where nothing is kept on a disk** such as `/sys/fs/cgroup`: `createDir` and `openFile` no longer report that the disk has not confirmed them.
- **A program can lock itself in.** After `confine` of the module `process`, it and all programs that it starts can use only the files, folders and TCP ports that it has named, and cannot see into, trace or signal programs outside. The Linux kernel keeps this, from version 6.12 on and without a special user. So one program can run another that it does not trust. UDP and sockets with a file name are not limited, and the description of `confine` in `std/process.duo` names what else stays possible.
- With `onlyVariables: true` in a `Command` of the module `process`, a program gets the variables that you name and none of those of your own program.
- `becomeProgram(command)` puts another program in the place of this one, with its input and output and inside its walls.
- `writeOutputTo(path)` sends everything that a program and those that it starts write to a file, so a program without a terminal keeps its messages.
- `endConfined()` ends everything that a confined program has started, also what has gone to the background, and nothing outside.
- Libraries for JavaScript and the portable edition can encrypt: `encryptBytes`, `decryptBytes`, `sealBytes`, and the module `quantum` with ML-KEM and ML-DSA. Their code has no branch and no place in memory that depends on a secret.
- `processors()` gives the numbers of the processors that a program may use, and `useProcessors(numbers)` limits it and all that it starts to some of them. So several servers share a machine without one of them taking it all.
- `memoryUsed()` tells how much memory a program has from the system for all its values, also for lists, records and maps. So a server can end one request that needs too much instead of ending itself.
- **A request can get its answer later, without a process that waits.** A handler returns `answerLater(seconds)` after it has given `requestNumber()` to somebody else, and any process of the server answers with `answerRequest(number, response, headers)`. So one function of `runEvery` can save the changes of many requests with one step of the disk and answer them all. In a small bank server this raised the saved changes from 42,000 to 49,000 a second, and `requestWaits(number)` tells whether the client is still there.
- **Such an answer can also go out in parts.** `startAnswer(number, status, type, headers, length)` begins it, `sendAnswer(number, data)` sends a part and tells how many bytes the client has not taken yet, and `finishAnswer(number, true)` ends it. `waitConnections` tells when a client has room again. So one process can serve thousands of streams, such as events, without waiting for a slow one.
- **`return` works behind `=>`.** It gives the value of the function that stands there, as in most languages: `items.map(item => { if item.isFree { return 0 } item.price })`. Before, it was an error, also in functions of your own that take a function.
- A block that gives a value can end with an `if` or a `match` whose parts all leave with `return`.
- `refusalBody(type, body)` gives the answers that a server sends by itself, such as 400 for a broken request or 503, the form of your own errors, for example JSON. They were always plain text.
- When the machine has no memory or disk left for a page of shared memory, or somebody has made the file shorter, the program says so before it ends. It ended with nothing but the signal SIGBUS before.
- `duoryn check FILE --fix` writes missing permissions into the headers of all functions that need them, also through many calls and files. A package keeps to what `duoryn.toml` allows it.
- `diskSpace(path)` tells how large a disk is and how much of it is free, so a program can stop taking data before nothing fits any more.
- `setFileMode(path, mode)` sets the rights of a file, so a program can store another one and start it.
- `listenOn("inherit:3", 0)` takes an open socket from the program that started this one, such as systemd.
- `socketOpen(id)` tells whether a WebSocket connection is still there. A program that keeps the numbers of its clients, such as the members of a room, no longer has to look through all of `sockets(tag)`.
- A library of `build --library` reads all values of a call before it checks the first one. When a value in front of others was wrong, the ones behind it were taken for the name of the next function, so the caller got another reason than the right one.

## 0.18.0

Released on 28 December 2026. Two reviews went through the new parts before that, and what came out is repaired.

- **Functions are values.** A variable, a field, a list, a map, an enum, an Option or a result can hold a function: `record Route { path: Text, handle: fn(Request) -> Response }`. It is what stands behind `=>`, a name, or another such value, and it keeps the variables around it as they were at that moment. Its type tells the permissions, so nobody can hide what a function does. In memory there is only the number of a function and never an address of code. See [functions as values](docs/language.md#functions-as-values).
- `serveHttp`, `testServer`, `runEvery` and `parallelMap` take functions with variables: `serveHttp(request => answer(routes, request), 8)`. Before, they took only names. So a library can offer a router or its own way to set up a server.
- `items.map(f)`, `filter`, `sortedBy` and the other operations of a list take a function from a variable or from any expression. `parallelMap` also takes operations such as `trim` and generic functions by their name.
- **Kept connections are found at once beside many visitors.** When the connection that a process had kept last was in use, `keptConnection` looked at the record of every visitor to find another. With 10,000 idle visitors and all connections in use, one request took 281 microseconds of processor time, and now 78. `fetch`, `passOn` and the databases search in the same way.
- `duoryn lint` and the editor know functions in variables and fields: what they are, where they come from, and that a call uses them.
- **`syncFile` in a server tells the truth again beside `keptConnection`.** Two counters shared one place in memory: the handlers that wait for a free connection, and the files that the disk could not save. While handlers waited, `syncFile` could report a healthy file as failed. A real failure of the disk could also be forgotten, so that a later `syncFile` said that all was well. Versions 0.16.0 and 0.17.0 have this fault. It is the reason to update when your server saves files with `syncFile` and also waits for connections, with `keptConnection` or in the modules `postgres`, `mysql` and `redis`. A review before this release found it.
- A worker that ends suddenly while it waits for a kept connection no longer counts as waiting, and one that ends while it opens such a connection no longer blocks its place.
- After the end of `serveHttp`, `main` can use the connections and listeners again that it had opened before.
- When a worker ends suddenly, a socket that `main` had opened before the server stays open also with a number of 1,024 or more.
- A parameter that is a function can have a name that also stands in several modules. Before, its call was refused with E211.
- A function that only keeps its parameter, such as `fn route(path: Text, handle: fn(Request) -> Response uses files) -> Route`, needs none of the permissions of its type. Whoever calls it still does.
- `parallelMap` says first that its function may use no permission, and which one it uses. Before, a message about the function around it could come first and send you the wrong way.
- The optimizer read a wrong word of its own notes when a program stores a new record at a fixed place, as functions behind `=>` do that change variables around them. In rare programs the compiler then stopped with a message about its workspace. Random programs found it.

## 0.17.0

Released on 28 December 2026. Two reviews went through the new parts before that, and what came out is repaired.

- **WebSockets behind `passOn` need no process any more.** Each open one held a process of its own, about 180 KiB with everything that the kernel keeps for it, and about 900 fit with the usual limit. Now they wait like all other connections, and any free worker moves what has come. One takes about 9 KiB, they do not count towards `waitLimit`, and about 25,000 fit when the server may use 65,536 descriptors. With many busy connections 15 to 22 % more messages go through. The same holds for `joinConnection`. It returns at once now, and the copying begins when the handler has ended, so a handler can no longer wait there for the end. `closeConnection` behind it does nothing.
- A side of such a connection that takes slowly what the other one has sent keeps it as long as it takes at least 4 KiB in 30 seconds. Before, it could lose the connection although it was still reading, because the system tells of room only when a good part of its buffer is free.
- **Smaller helpers.** `fileInfo` also takes what `fileBytes` has opened, so the time and the content belong to the same file. `text.isAscii()` and `data.isAscii()` tell whether every byte is below 128. `tryUtf16Slice` gives an error where `utf16Slice` puts a `�`, and `utf16Units` takes half the time for plain letters.
- **Many long calculations hold up short requests far less.** How soon a calculation gives up its place depended on the number of workers. With 4 workers on 8 processors and 64 endless calculations at once, a short request waited up to 20 seconds, and now about one. The rule now counts what computes for each processor.
- **What clients never took no longer counts after they have gone.** When there was no room for a message below `bufferLimit`, its bytes stayed in the sum for ever. In all versions before, that needed a first message of `openSocket` that did not fit, to a client that read nothing. After enough of them the server had no room for anybody and answered 503 to uploads that came in pieces, until a restart. We found it before the release while attacking the new parts, and nobody has reported it.
- **`fetchAllWith` waits for a free place** when the system allows no more connections. A connection that was kept for later makes room for a new one, and the last descriptors stay for files such as `/etc/hosts`. A program without a server uses as many as the system permits, up to 65,536 instead of 1,024. What it starts with `runProgram` still gets the limit from before. With more connections than half of that limit, waiting for them no longer keeps the processor busy.
- **Small parts for slow clients arrive as they were.** In an answer with `sendPart` that a client took slowly, some 100 bytes of a part of up to 32,000 bytes could be replaced by numbers of the system about that same connection. That happened when the server looked how much the client takes, at the same moment as it sent that part. Versions 0.7.0 to 0.16.0 have this fault, and it is the reason to update when you stream. Our own test for proxies found it, because it compares every byte.
- **Functions behind `=>` leave the server alone.** When such a function changed two variables or more of the function around it, the second one took the place where the server counts what an answer with a known length still owes. `startStream` with a length then ended with a wrong message about the length. This began with 0.14.0. A test now keeps the two areas of memory apart.
- A body in chunks of one byte is read like any other. Before, more than 26,214 of them got a 413.
- **The log names the limit that refused somebody.** For 408, 413, 431 and a WebSocket message that is too large, a line on standard error has the limit with its value, at most every five seconds for each. `bodyLimit` and `messageLimit` go up to 1 GiB instead of 256 MiB, and `runEvery` takes 65,536 jobs instead of 16.
- **`timeLimit` in a request costs next to nothing.** It took a timer of the system, and a small request lost a fifth of its speed or more. From one second on, the server itself looks at the limit every half second. A shorter limit still has its exact timer. A line on standard error names the request that was ended.
- **The state of a server has names.** `serverState()` in the module `http` gives a record: `state.waiting`, `state.webSockets`, `state.joined`, `state.connectionPlaces`, `state.answered[503]` and more, also as JSON with `toJson`. `poolState()` stays and has five more numbers at its end. Both look at every connection. `waitingRequests()` reads only the number of waiting requests, so it is cheap enough for each request.
- **As many requests may wait as the machine can hold.** `waitLimit` takes up to a million and `serveHttp` up to 65,536 workers. The ends were 8,192 and 512, because the server had a table of a fixed size. Now the table is as large as the program asks for.
- **Four times of a server are up to you as well.** `slowLimit` for clients that send or take nothing, 10 seconds until now, `uploadLimit` for a request with its body, 60 seconds, `pingLimit` for quiet WebSocket clients, 30 seconds, and `keepLimit` for connections to other servers that wait for the next request, 60 seconds. A visitor with a slow line can now send a large file when the program allows it.
- **Five more limits of a server are up to you.** `idleLimit` for clients between two requests, `stopLimit` for the time after SIGTERM, `headerLimit`, `messageLimit` for WebSocket clients and `connectionLimit`, all in `main` before `serveHttp`. They were fixed at 75 seconds, 10 seconds, 16 KiB, 1 MiB and about 57,000 connections, and the usual values stay. So a server fits behind a load balancer that keeps connections longer, long uploads survive an update, and one server can hold up to 900,000 connections. See [limits of a server](docs/language.md#limits-of-a-server).
- **More visitors can arrive at the same moment.** The queue of new connections is as long as the system allows (`net.core.somaxconn`, usually 4,096), for `listenOn` and `openListener`, on ports and on local sockets. It was fixed at 512.
- `fetchAllWith(requests, atOnce)` sends as many requests at the same time as you say. `fetchAll` stays at 32.
- `sendSocket` sends messages as large as `bufferLimit` allows, 64 MiB without it, and no longer 16 MiB at most.
- `formParts` takes as many parts as `bodyLimit` lets in, and no longer 1,000 at most. `JobQueue` has the field `maxBytes` for the largest payload of a job, which was fixed at 1 MiB.
- **One call to ask another server.** `askConnection` sends a request on an open connection and gives the first bytes of the answer. It also sees an answer that comes before the whole request has gone out, such as a 413, and notices at once when the own client has gone. Before, that took `sendData`, `waitConnections`, `receiveData` and `clientGone` in a loop.
- Headers that are too large get the status 431 instead of 413, as the standard for HTTP says.
- **Positions of JavaScript in long texts are found two to four times as fast.** `utf16Length`, `utf16At`, `utf16Slice` and `utf16Position` read eight bytes at a time, in every script. A text of 100,000 letters took 230 microseconds to count, and now 70. In texts of less than ten bytes `utf16At` takes about 10 nanoseconds longer.

## 0.16.0

Released on 27 December 2026. Before the release we attacked the new parts, and what came out is repaired.

- **Long calculations no longer hold up the server.** As many requests that computed for long as there are `workers` kept all others waiting until they were done. Now another process stands in for such a request, as for one that waits. With four workers and four endless requests a short one waited 10 seconds, and now about half a second at most. Short calculations in great number count as well: beside 16 of 100 ms at a time, 16 workers answered 2,300 short requests a second, and now 23,000 on the same busy machine. Such requests count towards `waitLimit`, and with `waitLimit(0)` everything stays as it was. While one computes, the time limit of `serveHttp` leaves out the time in which it had to wait for a processor, so many at once do not end each other. See [requests that wait](docs/language.md#requests-that-wait).
- **WebSockets behind `passOn` can say goodbye.** When the server stopped, it cut them off at once, and so it did with `joinConnection`. Now they go on until one side ends or nobody has sent anything for three seconds. The server still stops within ten seconds.
- **Up to 32 KiB of headers in an answer.** `responseHeader`, `responseHeaderLines` and `passOn` allowed 8 KiB, too little for a server that sets several large cookies. One byte more is an error that names the header without room. A server that sends short heads needs no more memory than before.
- **`passOn` costs less.** A request with the headers of a browser takes 22 percent fewer instructions of the program, a short one 17 percent. Headers are checked and copied where they stand, and no longer cut into many small texts. What may go on and what may not has stayed the same: the new `tests/proxy_fuzz.py` holds the old and the new version against the same rules.
- When a visitor names a header in `Connection`, `passOn` now drops it in both spellings, `X-Two` and `X_Two`. Before, a name written with `_` did not count. The same now holds for the answer: what the other server names in its `Connection` header is meant for the proxy alone and no longer reaches the visitor.
- An error of `responseHeaderLines` about a line that is no valid text shows its bytes as numbers. Such a message could be a `Text` with invalid bytes.
- A program can have a function named `answerHandshakes`. The name belongs to the module `https`, and an own function with it was called wrongly.
- **Easier to change.** The runtime was one file with 16,900 lines. Now it has one file for each topic, and each fixed place in memory has a name. The longest functions of the compiler and the server are split by what they do. Programs stay the same byte for byte through that. `tests/costs.py` counts the instructions of typical work and stops at a rise of 3 percent without a written reason.

## 0.15.0

Released on 27 December 2026. Before the release we attacked the new parts, and what came out is repaired.

- **Upper and lower case for all letters.** `"é".upper()` is `É` now, and so are Cyrillic, Greek and all other scripts, with the same results as in JavaScript. `upper()` and `lower()` changed only A to Z before. The new `asciiUpper()` and `asciiLower()` do that, for names in protocols and for logins.
- **JSON of unknown form.** The new module `json` has the type `Json` for texts whose fields nobody knows before. `fromJson<Json>(text)` reads it, a field of a record can have this type, and `value.jsonAt("/users/0/name")?.jsonText()?` takes one part out. See [JSON](docs/language.md#json).
- **Positions as JavaScript counts them.** The new module `utf16` has the length, the parts and the order of a text in units of 16 bits, which is how JavaScript, Java, Windows and editors count. `names.sortedBy(name => utf16Key(name))` sorts like JavaScript.
- **`%` for numbers with decimals.** `5.5 % 2.0` is `1.5`. The rest is exact and has the sign of the first number. It was the error E206.
- **A slow visitor can load a large file through `passOn`.** The time limit of `serveHttp` starts anew with each part of an answer whose length is known, also of your own ones with `startStream(status, type, length)`. The limit cut such a download off before. When requests wait and slow readers hold most of the processes, those beyond the limit still have to go.
- **Try again without doing the work twice.** `notSent(reason)` tells whether an error of `passOn` came before the other server got anything of the request, for example while it starts. Such reasons begin with `nothing was sent: ` now. When a kept connection was closed before a single byte went out, `passOn` itself uses a new one, also for a `POST`.
- `PassTo { server: "...", forwarded: false }` adds no `X-Forwarded-...` headers and lets through what came under these names.

## 0.14.0

Released on 27 December 2026. Before the release we attacked the new parts twice, and what came out is repaired.

- **Requests that wait hold up nobody.** While a handler waits for a database, another server, an AI service, a lock or a slow reader of a stream, the server answers other requests, up to 1,024 waiting ones at the same time and up to 8,192 with the new `waitLimit(requests)`. Until now each of them kept its worker. With 4 workers, 100 requests that each wait two seconds took 50 seconds, and now they take two. The code stays the same: there is no `async` and no `await`, and each request still has a process of its own. `workers` is now the number of requests that compute at once, so one for each processor is right. See [requests that wait](docs/language.md#requests-that-wait).
- **Another server can answer.** The new module `proxy` passes a request on with `passOn(request, PassTo { server: "127.0.0.1:3000" })`, to a server in any language. Headers, bodies, long answers, event streams and WebSockets go through, and a visitor cannot forge the headers that you add. See [passing requests on](docs/language.md#passing-requests-on).
- `requestHeaderLines()` gives all headers of a request, `responseHeaderLines(lines)` adds several to the answer or none, and `requestSecure()` tells whether a request has come with TLS. `joinConnection` ties the visitor to an open connection, for protocols such as WebSocket.
- `startStream(status, type, length)` announces the length of an answer in parts, so a browser can show how much of a download is left.
- A handler may take up to a day, `serveHttp(handler, workers, 86400)`. An hour was the limit, also for an event stream.
- A handler that ends at its own `timeLimit` is answered with 504. It was 500.
- `poolState()` has a sixteenth number, the requests that wait at this moment, and `metricsText()` shows it as `http_workers_waiting`.
- `fetch` opens as many connections to one server as there are requests. More than 1,024 at once failed with `no free connection`.

## 0.13.0

Released on 27 December 2026. Before the release we attacked all new parts, and what came out is repaired.

- **Passwords cost an attacker memory.** `passwordHash` works with Argon2id now, 19 MiB and two rounds, so that a graphics card cannot try many guesses at once. Everything that is stored with PBKDF2 goes on working, and `passwordOutdated(stored)` tells which texts to renew after the next login. A wrong password for a PBKDF2 text takes about as long as one for a new text, so the time hardly shows who has an old one. `passwordMatches` also reads Argon2id texts of other programs. New are `argon2id` and `blake2b` for other protocols, compared with OpenSSL and Python by `tests/password_fuzz.py`.
- **Servers on IPv6.** `listenOn("::", 8080)` takes visitors with IPv6 and IPv4, and `requestAddress` gives either address. `openListener` does the same.
- **UDP packets.** The new module `udp` takes and sends single packets, on IPv4 and IPv6, see [UDP packets](docs/language.md#udp-packets).
- **Files of any size in object stores.** `s3PutFile` and `s3GetFile` move a file in parts of 8 MiB, four at a time, with about 40 MiB of memory. A part that fails is sent again, and nobody ever sees half a file or a mixture of two versions.
- **`parallelMap` gives every type.** The function may return records, lists, maps, Options and Results, not only numbers and texts. `tests/parallel_fuzz.py` compares random types and values with `map`.
- **MySQL and MariaDB.** The new module `mysql` has the same functions as `postgres`: `mysqlSelect` for rows as records, `mysqlQuery`, transactions and a pool that all workers share. Values always travel apart from the statement. Every host but this machine needs TLS and a certificate, and no server gets a file, or the password over a connection that others can read. After a deadlock nothing runs outside of its transaction, and `commit` is never `Ok` for a part of it. `tests/mysql_fuzz.py` checks this against hostile servers and against MySQL 8.4 and MariaDB 11.8. See [MySQL and MariaDB](docs/language.md#mysql-and-mariadb).
- `numericAddress` belongs to the language now and needs no `use client`. It also reads `::ffff:192.0.2.7`, and `addressText` turns an address back into text.
- Messages about connections, programs and keys say what was found and what is allowed, such as `expected a time limit of 1 to 3600000 ms, found 0`. Until now some said only `invalid address, name or time limit` or `invalid key`.
- **`verify-ca` needs an authority of your own.** `sslmode=verify-ca` in a PostgreSQL URL without `sslrootcert` accepted every certificate of a public authority, for any name, so somebody in the middle could show their own. Such a URL is an error now. Name the authority, or use `verify-full`.
- **`localhost` is always this machine.** When `/etc/hosts` did not name it, the name server was asked, which could send the connection to another machine. A connection to a database at `localhost` then went there without TLS.
- When a value is missing in a call that also has an empty list or `None`, the message says how many values the function takes. It used to blame the empty list.
- When two declarations have one name, the message about the second one names the line of the first.
- The reference said that `memoryLive` and `memoryPeak` count all values. They count the contents of Bytes and texts.

## 0.12.0

Released on 27 December 2026. Before this version we attacked 0.11.1 with a list of known ways into servers, clients, stores and tools, and repaired what we found. If your server has a WebSocket path that strangers reach, please update soon.

- **Programs stand at another address in every run.** Whoever finds a fault in a program or in the runtime no longer knows where its code is. The stack and the heap had random places before. The code is as fast as before, an executable gets about 130 bytes larger, and a start takes some microseconds more.
- **A server cannot keep a TLS client busy.** Two ways led past a time limit, in all versions up to 0.11.1. A server could send its first message in tiny records, and `redis`, `postgres`, `mail` and `websocket` waited up to 30 times as long as their limit. And certificates with 20,000 names below an authority with 12,500 limits took 98 seconds of work in every client, also in `fetch`. Now the time limit holds for the whole greeting, and such certificates are refused at once.
- **WebSocket clients cannot stop a server.** Half a message of a client takes a file of the server. When clients with such messages had used up all descriptors, every worker waited for a free one and served nobody, also after those clients had gone, until somebody started the server again. With fewer of them, all other visitors got the answer 503. Now a worker goes back to its other clients, and when descriptors run short, the message that has been unfinished for the longest time loses its connection first. All versions up to 0.11.1 with a WebSocket path are concerned.
- **A killed worker leaves no connection open.** 0.11.1 closed its files and clients. But a worker that was killed in the very moment in which it opened a connection to another server left that socket open until the next start. In a handler that did little else, one kill in ten left one.
- **Only one server gets a local socket.** When several servers started at the same moment on the same `unix:` path, two of them could say that they listen, and nobody reached one of them. The start now locks the folder of the socket for a moment.
- Text from a client in the message of a failure gives no orders to a terminal. The characters from U+007F to U+009F become question marks, and so do other control characters outside of quotes.
- **A disk that fails while a store is read is an error.** The program ended with the signal SIGBUS before, without a message and without a loss of data. Now the operation says that the disk or device reports an error, and the program goes on. `duoryn db recover` treats the parts that cannot be read as damaged and saves the others.
- **`duoryn db recover` repairs more and invents nothing.** When one number at the start of an entry is damaged, the other numbers there tell it, and the entry is saved whole. Until now it was lost, and a text in it that looked like an entry could take the place of a real one, for example a text from a visitor. Where that is still possible, the notes name the place and the keys. The search for the next entry takes the same time for any content.
- **A package replaces nothing unnoticed.** A package could declare a function such as `sameSecret` or `readText`, and a program that loaded it called that instead of the one of the standard module or the language. Now a name that a package and a standard module share is the error E211, and the operations of the language go before the functions of packages. `prices.readText(...)` still means that of the package.
- **A commit that turns into a rollback is an error, whatever stands in front of it.** After an ignored error in a transaction, PostgreSQL answers `commit` with a rollback. `pgQueryOn` said so for `commit` and `end`, but `Ok` when the text began with a comment or a semicolon.
- **`tryPattern` refuses every pattern above its limit at once.** A pattern of 200,000 bars, such as from the search field of a visitor, took more than 40 seconds.
- `fetch("http://unix:app.sock/")` is an error. It connected to a local socket in the current folder, which only `gateway` is for. And `numericAddress` takes no address with a semicolon or a space any more.
- A new page, [Versions and support](docs/versions.md), says what may change between versions and which one gets repairs. Stores of every version since 0.5.0 can be read by all others, and a test keeps it that way.
- The language server does not wait for a pipe or a device called `main.duo` or `duoryn.toml` in the folder. It lists 10,000 fields on one line in 0.1 instead of 10 seconds.
- `localTime` and `localMoment` take every moment of the years 1 to 9999. In the last hours of the year 9999 they stopped the program in zones east of UTC, and in the first of the year 1 in those west of it.

## 0.11.1

Released on 27 December 2026. There is no release 0.11.0: a last check failed, and 0.11.1 has the repair.

- **A crash closes every file.** When a handler crashed while it had more than three files from `fileBytes` open, the server closed three and kept the others until its next start. A part of such a file, made with `slice`, always stayed open. A server that crashes like this again and again ran out of descriptors in the end and took no more clients. Now all files of a worker are closed when it ends, however many there are.
- **A killed worker leaves nothing behind.** A worker that was killed at the very moment in which it opened or closed a file, or a pipe to a program that it had started, left it open until the next start of the server, about once in 4,000 kills. Such a file could hold up to 2 MiB of memory. The supervisor finds and closes it now.
- `min`, `max` and `abs` take Decimals, with an Int or a number in the source on either side: `max(price - discount, 0)`.
- `prices.sorted()` and `items.sortedBy(item => item.price)` take Decimals. `.decimalOrder()` behind the price is not needed any more.
- `count * 0.5 * price` works with an `Int` in front, like `0.5 * count * price`. The number is exact, because a Decimal follows.
- Code behind a loop that never ends is an error, like code behind `return`. The message names the line that keeps it from running.
- `duoryn lint` tells three more lines that do something else than they seem to (E505): `total = total`, an `else if` with a condition that was asked already, and `toFloat(sum / count)`, which loses the fraction.
- `namedGroup` with a name that the pattern does not have stops the program and shows the right names. Until now it gave an empty text.
- `round`, `floor`, `ceil`, `toInt`, `fixed`, `getOr` and others on a Decimal name the operation to use instead. `6 & 3` leads to `bitAnd`, and `["a": 1]` to `emptyMap`.

## 0.10.0

Released on 26 December 2026.

- **An `Int` next to a `Decimal` needs nothing any more.** `price * count`, `count < price`, `let total: Decimal = count`, an argument, a field, an item of a list and `n.dividedBy(3, 2, Rounding.HalfUp)` take an `Int` where a `Decimal` is expected, because each `Int` fits exactly. `decimalOf(count)` was needed before. A whole calculation such as `let area: Decimal = width * height` is exact then and cannot overflow.
- **No fraction gets lost on the way.** `part / whole * price` with two `Int` variables is an error that says what to write, because `/` between them drops the fraction.
- **`decimal(5)` needs no `?`.** An `Int` or a number in the source cannot fail, so the result is the `Decimal` itself. `decimal(5)?` still works where `?` does. `match decimal(count) { ... }` and `decimal(count).getOr(0)` no longer do, so leave the second part out. A Text or a Float gives a `Result` as before.
- **A result that nobody uses is told for every function.** `price.plus(tax)` or `twice(4)` on a line of its own changes nothing, and the program went on with the old value. Now this is the error E213, for functions of the program and of modules that only work out a value. A function that uses a permission or has an `assert` can still stand alone, and `let _ = twice(4)` says that the value is not needed.
- **`intText` is faster for numbers with three or four digits.** It takes about 2 nanoseconds less for each. For these numbers 0.9.0 was slower than 0.8.0, so a text with many of them took 10 percent longer to build.
- **Clearer messages for exact numbers.** `var total = 0` with `total += price` says `write total: Decimal = 0 in line 2`. `print("total " + n)` also names `print("total", n)`.

## 0.9.0

Released on 26 December 2026.

- **Functions as arguments.** A parameter can be a function, such as `before: fn(Item, Item) -> Bool`, and the call gives it `(a, b) => a.price < b.price` or the name of a function. What stands behind `=>` reads the variables around it and changes those declared with `var`. So own functions can sort with a comparison, try something again, or run a body inside of a transaction. The type names the permissions that the function may use. A body that is used once costs the same as a loop written by hand. [Functions as arguments](docs/language.md#functions-as-arguments) has two examples and the rules.
- **Lists of enum values without objects.** An enum whose variants have at most 15 values each, all of them numbers, `Bool` values or enums without values, now stands in its list itself, as records with plain fields do. Collecting the tokens of a formula takes 1.3 instead of 3.8 milliseconds for 200,000 of them, and `map` and changes in place take less than a third of the time. `match` on an item reads the list directly. Every value of such an enum has room for its largest variant. In a `noalloc` function a `match` on an item, its name and a comparison with a variant without values are still allowed, but passing a whole item on now counts as taking memory.
- **Jobs of a server start again sooner.** A run of `runEvery` that fails after more than a second is followed by the next one at once. It waited a second before. When the server is asked to stop, a `sleepMillis` in a job ends early, so the server does not wait ten seconds for it.
- **Numbers become texts faster.** `text += intText(n)` makes no text for the number any more and takes about a third of the time. `intText` works out eight digits at once, which makes it up to 15 percent faster for long numbers.
- **`setSharedInt` needs no call** and takes 1.0 instead of 2.6 nanoseconds, as long as the process has not sealed a part of the shared memory.
- **A failed `syncFile` stays failed.** Linux tells only once that data did not reach the disk, and only one of the processes that share the file. The next `syncFile` could say that all is well. Now every later one for this file fails, in all workers.
- **No lost handle when a worker is killed while it starts a program.** On a busy machine the supervisor stopped waiting for the new process after 5 milliseconds, and its handle stayed open until the server ended. Now it waits as long as the system knows that process, at most a second.
- **`workWake` asks the system only when somebody waits.** Without a sleeper it takes 4 instead of 850 nanoseconds.
- **Constants with an escape such as `\u00e9`** can be used above the line in which they stand. The compiler refused that.
- **Adding to an empty text could end the program.** `text += part` read a word behind the block of the text before it knew that the word belongs to it. When the block was the last one in front of memory that does not exist, the program ended with signal 11. All earlier versions had this fault, and it needed large blocks right behind small ones. Nothing was written to a wrong place.
- **Exact numbers without a detour.** With `use decimal`, `let price: Decimal = 0.1` is exactly 0.1. A number in the source is exact wherever a `Decimal` is expected, and the compiler checks it. `+`, `-`, `*`, `+=` and all comparisons work, as in `price * 0.19` or `0 < total`, and `print(price)` shows the number. `/` is an error that names `dividedBy`, because a quotient has to be rounded. A sum, a product and a quotient take a little more than half of the time, and a number in the source takes none. [Money and other exact numbers](docs/language.md#money-and-other-exact-numbers) begins with the simple form.
- **A `Decimal` in JSON is a number** such as `{"price":19.99}`, with all its digits. `fromJson` also takes a text such as `"19.99"`. Before, `toJson` wrote the inner fields, and a program could end when it read wrong ones from outside. Data written by an earlier version has the old form.
- **`decimal(value)` takes a Text, an Int or a Float** and always gives a `Result`. `decimalOfFloat(0.1)` is exactly 0.1.
- **`print` takes several values.** `print("total", 3, true)` writes them on one line with a blank between them, in one write. `print()` writes an empty line, and `eprint` does the same on standard error.
- **Messages name your variable and the line to repair.** When `a` holds a `Result`, the message at its use says `a in line 4 is a Result, write ? behind decimal(...) there`. `print` of a list says `write print(toJson(items))`, and `floatText(1)` says `write floatText(1.0) or intText(1)`.
- **A test with a parameter of the type `Decimal`** got values that are no numbers. Now it gets amounts, rates and long numbers.
- **Clearer messages for first programs.** `readLine().getOr("")`, `"x" * 3`, a Float in a calculation with an Int, an unknown function with `=>`, `from` of an enum with values and `dropLast` of an empty list now say what to write. A number such as `1e400` is an error in place of infinity, and `duoryn lint` reports a loop such as `3..0`, which has no round.
- **Mistakes with a module are told at your line.** `price.dividedBy(0, 2, Rounding.HalfUp)` said `decimal.duo:469: assertion failed: division by zero (0 > 0)` and says `app.duo:2: division by zero` now.
- **Hints for 25 more habits of other languages,** such as `total = 5` without `let`, `int price = 250`, `a ? b : c`, `1 < n < 5`, `n == 1 || 2`, `for n in 5`, `2 ** 3`, `<>`, `"hello"[0]`, `[1, 2].join(", ")`, `list.push([3, 4])` and a name in front of an argument.
- **The type of a value in a generic function** has its own name in messages and in the editor, such as `n: T`. It could have the name of another function, and in a function that was still being written the language server could read a wrong place and hang.
- **The column of an error counts characters** as editors do. It counted bytes, so it was too large behind an `ä` in the same line.
- **Wrong values that were taken without a word.** `signToken` with an empty key, `pbkdf2Sha256` with 0 rounds and `compress` with an unknown format now end the program with the reason. With an empty key everybody could have signed such a token.
- **Jobs of one `addJobs` start in their order.** Jobs of the same millisecond came out of the queue in a random one.
- **Mistakes told in the right place.** A port such as 70000 is an error of `dial` and `addresses`, where it stopped the program inside of the module. `scheduleJob` refuses a wrong schedule before it asks the database. `closeSocket` takes the same codes as `endSocket`, for example 1008. `headerHas(name, "")` is no longer true for a header that is missing.
- **Faults that the edge cases of the new function reference have shown.** `rsaStrong` took a short RSA key with zeros in front for a strong one. `publicJson` made a key out of the secret of HS256 in place of an error. `randomInt` stopped for a range of more than half of all numbers. `argmax` gave the place of a NaN, and `relu` made 0 out of one. `exitProgram(256)` ended with 0, which means success, and stops with a message now. `activateSlot` switched to a version that does not exist. The name of a counter can have a blank, and `observe` refuses labels without quotes, because both made `metricsText` unreadable.
- **The portable edition looks at a file and writes it in one step.** `build -o` replaces only a program of an earlier build. Another program could exchange the file between the look and the write.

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
