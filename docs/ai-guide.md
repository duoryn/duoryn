# Duoryn on one page

This page is for AI assistants and for people in a hurry. The tests compile every program on it. The [language guide](language.md) has the details.

## Commands

```sh
duoryn check app.duo --json        # the first error with code, file, line, column and message, or {"ok":true}
duoryn check app.duo --all --json  # every error of the program at once, one line for each
duoryn check app.duo --fix         # writes all missing permissions behind uses, so nobody has to
duoryn lint app.duo                # also finds private functions that nothing calls
duoryn test app.duo                # run the tests in the file
duoryn test app.duo invoice        # only the tests with this text in their name
duoryn profile app.duo             # which functions take the time
duoryn fmt app.duo                 # rewrite the file in the standard format
duoryn run app.duo -- first second # compile and run with arguments
duoryn build app.duo -o app        # one executable without dependencies
duoryn guide split                 # types, permission and meaning of one operation or function
duoryn guide time                  # everything in a module
duoryn guide schedules             # the chapters of the language guide about a word
duoryn guide Text                  # all operations of a type
duoryn guide E204                  # what an error means and how to repair it
```

Read each message to its end. After a form from another language it names the Duoryn way, for example `expected a value, found +, write i += 1`. [Errors of the compiler](errors.md) explains every code.

## A complete program

```duoryn
record Item {
    name: Text
    price: Int
}

fn total(items: List<Item>) -> Int {
    var sum = 0
    for item in items { sum += item.price }
    return sum
}

fn parse(line: Text) -> Result<Item> {
    let parts = line.split(",")
    if parts.len != 2 { return Err("expected name,price, found " + line) }
    return Ok(Item { name: parts[0].trim(), price: parseInt(parts[1].trim())? })
}

fn main() {
    var items = emptyList<Item>()
    for line in ["tea, 3", "cake, 5", "broken"] {
        match parse(line) {
            Ok(item) { items.push(item) }
            Err(reason) { print(reason) }
        }
    }
    if items.len == 0 {
        print("nothing to add")
    } else if items.len == 1 {
        print("one item")
    } else {
        print("total", total(items))
    }
}

test "a price needs a number" {
    assert(parse("tea, 3")?.price == 3)
    assert(parse("tea, x") == Err("expected an Int, found \"x\""))
}
```

`match` needs an arm for every case: `Ok(value)` and `Err(reason)` for a `Result<T>`, `Some(value)` and `None` for an `Option<T>`, every variant for an enum. A variable of `let` or `var` that nothing reads does not compile, also when other lines still change it, unless its name starts with an underscore, such as `_line`.

## What can fail

Whatever can fail for a reason outside of the program returns a `Result<T>`: files, stores, connections, numbers in a text. A value that can be missing without a failure is an `Option<T>`.

```duoryn
record Shop { name: Text, port: Int = 8080 }

fn load(path: Text) -> Result<Shop> uses files {
    let shop = fromJson<Shop>(readText(path)?)?
    if shop.name == "" { return Err(path + " needs a name for the shop") }
    return Ok(shop)
}

fn main() uses args, files, database, console {
    let shop = load(arg(0))?
    print(shop.name, "on port", shop.port)
    dbPut("shop.db", "name", shop.name)?
    print(dbGet("shop.db", "owner")?.getOr("nobody"))
    let _ = deleteFile("old.json")
}
```

| Form | Meaning |
| --- | --- |
| `load(path)?` | The value. A failure leaves the function, which returns it and so needs a `Result` too. In `main` and in tests it ends the program with the reason and the line. A `?` stands anywhere in an expression, as in `fromJson<Shop>(readText(path)?)?`. |
| `parseInt(text).getOr(0)` | Another value in place of a failure or of a missing value. It is worked out only when it is needed. |
| `match load(path) { Ok(shop) { ... } Err(reason) { ... } }` | Both cases |
| `load(path).isOk()`, `isErr()`, `isSome()`, `isNone()` | Only the question |
| `let _ = deleteFile(path)` | A failure that does not matter. A `Result` that nothing looks at does not compile. |
| `match found { Some(x) { x } None { return Err("no such key") } }` | A missing value becomes a failure |

A mistake in the program stops it: an overflow, a division by zero, an index outside of a list, a missing key in `m[key]`. The message names the file, the line, the values and the calls that led there. In a server that ends only the current request. For input that you do not control use the operations with `try` in front, such as `items.tryGet(i)`, `tryArg(i)`, `tryAdd(a, b)`, `tryDiv(a, b)` and `tryText(bytes)`, which return a `Result`. Also `slice(from, to)` stops behind the end and in the middle of a character, `take(n)` does not. A program that ends with a failure of its own calls `exitProgram(1)`.

## One of several cases

```duoryn
enum Payment {
    Cash
    Card(number: Text, fee: Int)
    Voucher(code: Text) as "coupon"
}

enum Size { Small Medium Large }

fn cost(payment: Payment, price: Int) -> Int {
    match payment {
        Cash { return price }
        Card(_, fee) { return price + fee }
        Voucher(code) {
            if code == "FREE" { return 0 }
            return price
        }
    }
}

fn meaning(status: Int) -> Text {
    return match status {
        200, 201 { "fine" }
        404 { "missing" }
        else { "status " + intText(status) }
    }
}

fn main() {
    print(cost(Payment.Card("4111", 2), 10))
    print(toJson([Payment.Cash, Payment.Voucher("FREE")]))
    print(Size.Small == Size.Large)
    print(meaning(500))
}
```

This prints 12, `[{"type":"Cash"},{"type":"coupon","code":"FREE"}]`, false and `status 500`. Always write `Payment.Cash` with the name of the enum, except in an arm. `value.name` gives the variant as a Text. An enum without values also has `Size.from("Small")`, an `Option<Size>`, and `Size.all`, the list of all variants. A missing arm is an error, `else { }` takes the rest. An Int or a Text needs an `else` arm.

Use an enum for every fixed set of names, such as the modes, keys and states of a program, and not a `Text`. A misspelled `"Scientifc"` compiles and is simply never equal, a misspelled `Mode.Scientifc` is an error, and after adding a variant the compiler names every `match` without an arm for it. `for i, size in Size.all { print(i, size.name) }` makes a menu of it, and `toJson` and `fromJson` store it as its name.

The reason in a `Result` is always a `Text`. When a caller has to tell several errors apart, return an enum:

```duoryn
enum Outcome { Saved(id: Int) Taken(by: Text) Refused(reason: Text) }

fn book(seats: Map<Int, Text>, seat: Int, name: Text) -> Outcome {
    if name == "" { return Outcome.Refused("no name") }
    if seats.has(seat) { return Outcome.Taken(seats[seat]) }
    return Outcome.Saved(seat)
}

fn main() {
    match book(emptyMap<Int, Text>(), 12, "Ada") {
        Saved(id) { print("seat", id) }
        Taken(by) { print("taken by", by) }
        Refused(reason) { print(reason) }
    }
}
```

## What other languages do differently

| You may be used to | In Duoryn |
| --- | --- |
| Constants | `const LIMIT = 5`, `const SIZES: List<Int> = [1, 2, 3]` outside of functions. The type is needed for lists, maps and calls. |
| Variables of the process | `var seen: Map<Text, Int> = emptyMap()` outside of functions. Reading needs `uses workspace`. It changes as a whole: `var own = exchange(seen, emptyMap())`, change `own`, then `seen = own`. |
| Global variables | Pass values as parameters or keep them in a store. Only `use`, `const`, `record`, `enum`, `fn` and `test` stand outside of functions. |
| `cond ? a : b` | `if cond { a } else { b }` and `match state { Open { 1 } Done { 2 } }` are values. The last line of each part is its value, without `return`. |
| `let n = parse(text) else { return }`, `x ?: return` | `let n = match parseInt(text) { Ok(n) { n } Err(reason) { return 0 } }`. A part may leave with `return`, `break` or `continue`, also after other statements. |
| `i++`, `0..=n` | `i += 1`, `0..n + 1` |
| A second `let name = name.trim()` | Another name such as `short`. No variable hides another one or a parameter. |
| `"n = {n}"` | `"n = " + intText(n)`, and `floatText(x)` for a Float |
| `'text'`, `/* note */` | `"text"`, `// note` |
| Raw strings, texts over several lines | `"""` with the text in the lines below and `"""` in a line of its own. The blanks in front of the last quotes belong to no line. Quotes inside need no escape, also in one line: `"""{"open": true}"""`. |
| `[]`, `null`, `new Map()` | `[]`, `None` and `emptyMap()` where the type is known, such as in a field or behind `return`. Elsewhere `emptyList<Int>()`, `None<Int>()`, `emptyMap<Text, Int>()`. |
| `switch`, `case A \| B`, `_`, `default` | `match value { A, B { } else { } }`. `_` stands only for a value that nobody needs: `Box(width, _)`, `for _ in 0..3`, `let _ = save(note)`. |
| `a.equals(b)`, `deepEqual(a, b)`, `x === null` | `a == b` compares values of every type, also lists, maps and records. `note == None` |
| `assertEqual(a, b)`, `expect(a).toBe(b)` | `assert(a == b)`. When it fails, the message shows both values. |
| `m[key]`, `m.get(key)`, `key in m` | `m[key]` stops the program when the key is missing. `m.get(key)` gives an `Option`, `m.getOr(key, 0)` another value, `m.has(key)` a Bool. |
| `defaultdict`, `m.setdefault(key, []).append(x)`, `entry(key).or_insert(0)` | `m.getOr(key, []).push(x)`, `m.getOr(key, 0) += 1` as statements. The map keeps the value, which can also come from a call: `m.getOr(key, load(key)).hits += 1`. |
| `JSON.stringify(x)`, `JSON.parse(text)` | `toJson(x)`, `fromJson<Item>(text)` gives a `Result<Item>` |
| `text[0]`, `text.length` | `text.asBytes()[0]`, `text.len`. Both count bytes. |
| `list[-1]`, `data[2:5]`, `[...a, ...b]` | `list[list.len - 1]`, `data.slice(2, 5)`, `data.slice(2)` up to the end, `a + b` |
| `x & 1`, `1 << 3` | `bitAnd(x, 1)`, `shiftLeft(1, 3)` |
| `0xff8800`, `1_000_000`, `0b101` | The first two are the same here. There are no binary numbers, write `5` or `0x5`. |
| `for i, x in enumerate(items)`, `items.forEach((x, i) => ...)` | `for i, x in items { }`, also for Bytes and `text.split(",")`. For a map `for key in m.keys() { }` and `m[key]`. |
| `(x) => x.price`, `x => { ... }` | `x => x.price`, without parentheses for one name, in the operations of a list and as the argument of a function with a parameter such as `price: fn(Item) -> Int`. It can use all variables around it, and change those with `var`. Several steps stand in braces, and the last line is the value: `x => { let net = x.price * 80 net / 100 }`. An earlier `return value` leaves only the function behind `=>`. |
| `items.reduce(...)`, `items.forEach(...)` | `items.sum(x => x.price)` or a `for` loop |
| A callback as a parameter | `fn retry<T>(times: Int, body: fn() -> Result<T>) -> Result<T>`, called as `retry(3, () => load(id))` or with a name. `?` in it ends only the function behind `=>`. Write `fn(Text) uses files` when it needs more than `console`. |
| `const f = x => x + 1`, a closure in a field or a list | The type has to be known: `let f: fn(Int) -> Int = x => x + 1`, `record Route { path: Text, handle: fn(Request) -> Response }`, `fn adder(n: Int) -> fn(Int) -> Int { return x => x + n }`. It keeps the variables as they were when it was made and cannot change them. |
| `a ?? b`, `value.unwrap_or(b)` | `value.getOr(b)` for an `Option` or a `Result` |
| `await`, `async` | Nothing. Write the call. While it waits, the server answers other requests, thousands at the same time. `fetchAll` sends several requests at once. |
| `Buffer.from(text)`, `text.encode()` | Nothing. A `Text` can stand wherever `Bytes` are wanted, without a copy. The way back is `tryText(bytes)?`. |
| `load::<User>(x)`, `load[User](x)` | `load<User>(x)` for `fn load<T>(x: Text) -> Result<T>` |
| Methods inside a type | Functions. `a.f(b)` calls `f(a, b)`. |
| `class Stack<T>`, `struct Node[T]` | `record Stack<T> { items: List<T> = [] }`, `enum Tree<T> { Leaf Node(left: Tree<T>, value: T) }`, and functions such as `fn push<T>(stack: Stack<T>, value: T) -> Stack<T>`. The first value needs its type, `Stack<Int> {}` or `Tree<Int>.Leaf`, unless the fields or the place tell it. |
| Exceptions, `try { }`, `null` | `Result<T>` with `?`, `Option<T>` |
| `and`, `or`, `not` | `&&`, `\|\|`, `!` |
| Tuples, type aliases, a set | Records. A set is a `Map<Text, Bool>`. |
| `Point(1, 2)`, a constructor, `new Point()` | `Point { x: 1, y: 2 }`, in any order. A field declared as `x: Int = 0` can be left out. |
| `1 + 1.5` | `toFloat(1) + 1.5`. Nothing converts by itself. |

Numbers of either type have `min(a, b)`, `max(a, b)` and `abs(x)`. A `Float` has `sqrt`, `floor`, `ceil` and `round`, which give a `Float`, `toInt()`, which drops the decimals, and `fixed(n)`, which gives a `Text` with n decimals: `(2.0 / 3.0).fixed(2)` is `0.67`. Money is a `Decimal` of the module `decimal`, or whole cents in an `Int`.

`print("total", 3, true)` writes several values on one line with a blank between them, each a `Text`, `Int`, `Float`, `Bool` or `Decimal`. `print()` writes an empty line, and `print(toJson(value))` shows any other value.

A function that only calculates in a few words costs no call, so give conditions and formulas names: `fn isLate(order: Order, now: Int) -> Bool { return order.due < now }`.

## Lists, text and maps

```duoryn
record Player {
    name: Text
    points: Int
}

fn numberOf(text: Text) -> Map<Text, Int> {
    var words = emptyMap<Text, Int>()
    for word in text.lower().split(" ") {
        if word != "" { words.getOr(word, 0) += 1 }
    }
    return words
}

fn main() {
    let words = numberOf("To be or not to be")
    for word in words.keys().sorted() { print(word, words[word]) }
    match words.get("that") {
        Some(n) { print(n) }
        None { print("no that") }
    }
    let players = [Player { name: "Ada", points: 7 }, Player { name: "Bo", points: 3 }]
    for p in players.sortedBy(p => -p.points) { print(p.name.padEnd(5, ".") + intText(p.points)) }
    print(["a", "b"].join("-"), "2026-12-22".slice(0, 4))
}
```

| Value | Operations |
| --- | --- |
| `List<T>` | `len`, `items[i]`, `sorted()`, `sortedBy(x => x.name)`, `map(x => x.name)`, `filter(x => x.price > 5)`, `find(x => x.id == id)`, `any(x => x.open)`, `all(x => x.open)`, `count(x => x.open)`, `sum(x => x.price)`, `reversed()`, `slice(from, to)`, `contains(value)`, `indexOf(value)`, `join(separator)`, `tryGet(i)`, `a + b`. Statements: `push(value)`, `insert(i, value)`, `remove(i)`, `dropLast()`, `items += more` |
| `Text` | `len` in bytes, `split(separator)`, `lines()`, `trim()`, `contains(part)`, `startsWith(part)`, `endsWith(part)`, `indexOf(part, from)`, `slice(from, to)`, `replace(old, new)`, `repeat(n)`, `lower()`, `upper()`, `padStart(n, fill)`, `padEnd(n, fill)`, `chars()` for a list of the characters |
| `Map<Text, V>`, `Map<Int, V>` | `len`, `m[key]` for a key that is there, `get(key)`, `getOr(key, default)`, `has(key)`, `keys()` and `values()` in the order of insertion. Statements: `m[key] = value`, `put(key, value)`, `remove(key)`, `m[key].price += 1`, `m.getOr(key, []).push(x)` |

`indexOf` gives the length when there is no match. `lower` and `upper` change the letters of all languages, and `asciiLower` and `asciiUpper` only A to Z.

## JSON

```duoryn
record Address {
    street: Text
    zip: Option<Text>
}

record User {
    id: Int
    mail: Text as "e-mail"
    tags: List<Text>
    home: Option<Address>
}

fn main() {
    match fromJson<User>("{\"id\": 7, \"e-mail\": \"a@b.c\", \"tags\": [\"new\"]}") {
        Ok(user) { print(toJson(user)) }
        Err(reason) { print(reason) }
    }
    match fromJson<List<User>>("[{\"id\": \"7\"}]") {
        Ok(users) { print(users.len) }
        Err(reason) { print(reason) }
    }
}
```

This prints `{"id":7,"e-mail":"a@b.c","tags":["new"],"home":null}` and `expected Int at /0/id, found a text`. An `Option` field may be missing or `null`. A field with a default value such as `count: Int = 1` may be missing, every other field is required. An enum is a text, or with values an object with the field `type`. Names that the record does not have are ignored. `jsonGet(text, "/users/0/name")` reads a single value from JSON whose form you do not know.

## Changing values

```duoryn
record Cart {
    items: List<Int>
    total: Int
}

fn add(cart: Cart, price: Int) -> Cart {
    var next = cart
    next.items.push(price)
    next.total += price
    return next
}

fn main() {
    var cart = Cart { items: [5], total: 5 }
    let before = cart
    cart = add(cart, 7)
    cart.items[0] += 1
    print(cart.items.len)
    print(before.items.len)
}
```

This prints 2 and 1. Every variable holds its own value, so a change never shows up in another variable. A change starts with a `var` and names the part: `bank.accounts[k].balance -= 5`. It works in place. A part that another variable still holds is copied first, one time. A value whose variable nobody reads again moves on without a copy, as in `cart = add(cart, 7)` or `cart = tryAdd(cart, 7)?`. Avoid `match tryAdd(cart, n) { Ok(next) { cart = next } Err(e) { print(e) } }` in a long loop: the program goes on with the old cart after an error, so the cart is copied at every step. Check `n` in front of the call instead. Parameters, loop variables and `let` bindings cannot change. Start with `var next = cart` instead.

## Permissions

A function declares what it and the functions it calls may do, for example `fn load(path: Text) -> Result<Text> uses files`. Without `uses` it may only print. The message `E303` names a missing permission, the line that needs it and the list to write.

| Permission | Operations |
| --- | --- |
| `console` | `print(value)`, `eprint(text)` |
| `args`, `env`, `input` | `arg(i)`, `argCount()`, `environment(name)`, `readLine()?`, which gives an `Option<Text>` with `None` at the end |
| `clock`, `random` | `unixMillis()`, `sleepMillis(n)`, `timeLimit(n)`, `randomBytes(n)` |
| `files` | `readText(path)`, `readFile(path)` for bytes, `writeFile(path, data)`, `createFile(path, data)` for a new file only, `appendFile(path, data)`, `renameFile(from, to)`, `linkTarget(path)` tells what a symbolic link says (`None` for no link), `deleteFile(path)`, `createDir(path)`, `listDir(path)`, `fileInfo(path)`, `lockFile(path, write)`, `unlockFile()`. A relative path starts in the folder where the program was started. |
| `database` | `dbGet(path, key)` gives a `Result<Option<Text>>`, `dbPut(path, key, text)`, `dbKeys(path, prefix, after, limit)`, `dbReplace(path, key, old, new)`, `dbBatch(path, keys, texts)`, `dbDelete(path, key)`, `dbChange(path, key, expected, keys, values)` for several puts (`Some(text)`) and deletions (`None`) as long as `key` holds `expected`, an `Option<Text>`. A list of keys and one of expected texts make several conditions, `dbChange(path, [from, to], [Some(a), Some(b)], keys, values)`. `Ok(false)` means that the key is missing, or for `dbReplace` and `dbChange` that it holds something else. |
| `net` | `listen(port)`, `serveHttp(handler, workers)`, `runEvery(millis, job)`, `requestHeader(name)`, `responseHeader(name, value)`. WebSockets: `openSocket(request, tag)` with `use web`, then `serveHttp(handle, 8, 30, received)` with `fn received(message: Message) uses net`, `sockets(tag)`, `sendSocket(id, text)`, see `duoryn guide WebSocket` |
| `connect` | `fetch(request)`, `fetchAll(requests)`, `pgSelect<T>(db, sql, values)`, `pgQuery(db, sql, values)`, `pgQueryAll(db, statements)`. All also need `files, clock, random`. TCP without HTTP: `openListener(host, port)` with `net`, `dial(host, port, name, end)`, `sendData`, `receiveData`, see `duoryn guide tcp` |
| `process` | `outputOf("git", ["status"])`, `runCommand(Command { program: "git", arguments: ["status"], folder: folder })` with `use process`. No shell takes part. |

## A web service

[examples/notes.duo](../examples/notes.duo) stores notes and speaks JSON. Start it with `duoryn run examples/notes.duo -- 8080 notes.db`.

```duoryn
use http

record Note { id: Text, text: Text }
record NewNote { text: Text }
record Problem { error: Text }

fn problem(status: Int, reason: Text) -> Response {
    return jsonResponse(status, toJson(Problem { error: reason }))
}

// The reason names files and settings of the server, so it goes into the log. The
// client only learns that the request was not the problem.
fn failed(reason: Text) -> Response uses console {
    eprint(reason)
    return problem(500, "the store does not answer, try again later")
}

// The question mark returns the error of a failed step to the caller.
fn noteText(body: Bytes) -> Result<Text> {
    let note = fromJson<NewNote>(tryText(body)?)?
    if note.text.len > 1000 { return Err("text is longer than 1000 bytes") }
    return Ok(note.text)
}

fn listNotes(store: Text) -> Response uses database, console {
    match dbKeys(store, "note/", "", 100) {
        Ok(keys) { return jsonResponse(200, toJson(keys.map(key => key.slice(5, key.len)))) }
        Err(reason) { return failed(reason) }
    }
}

fn readNote(store: Text, id: Text) -> Response uses database, console {
    match dbGet(store, "note/" + id) {
        Ok(found) {
            match found {
                Some(text) { return jsonResponse(200, toJson(Note { id: id, text: text })) }
                None { return problem(404, "there is no note " + id) }
            }
        }
        Err(reason) { return failed(reason) }
    }
}

fn saveNote(store: Text, id: Text, body: Bytes) -> Response uses database, console {
    match noteText(body) {
        Ok(text) {
            match dbPut(store, "note/" + id, text) {
                Ok(saved) { return jsonResponse(200, toJson(Note { id: id, text: text })) }
                Err(reason) { return failed(reason) }
            }
        }
        Err(reason) { return problem(400, reason) }
    }
}

fn handle(req: Request) -> Response uses database, args, console {
    if req.path == "/health" { return jsonResponse(200, "{\"ok\":true}") }
    if req.path == "/notes" && req.method == "GET" { return listNotes(arg(1)) }
    let parts = req.path.split("/")
    if parts.len != 3 || parts[1] != "notes" || parts[2] == "" { return problem(404, "not found") }
    if req.method == "GET" { return readNote(arg(1), parts[2]) }
    if req.method == "PUT" { return saveNote(arg(1), parts[2], req.body) }
    return problem(405, "use GET or PUT")
}

fn main() uses net, database, args, console {
    print("http://127.0.0.1:" + intText(listen(parseInt(arg(0))?)?))
    serveHttp(handle, 8)
}

test "the text of a note comes from JSON" {
    assert(noteText("{\"text\":\"tea\"}")? == "tea")
    assert(noteText("{\"text\":5}") == Err("expected Text at /text, found another number"))
}
```

A service in production also needs a log and measurements. Take the time first, then count and log the finished answer.

```duoryn
use http
use web
use metrics

fn answer(req: Request) -> Response uses net {
    match queryValue("name") {
        Some(name) { return jsonResponse(200, toJson("hello " + name)) }
        None { return jsonResponse(400, toJson("expected ?name=")) }
    }
}

fn handle(req: Request) -> Response uses net, clock, console {
    let started = monotonicNanos()
    if req.path == "/metrics" { return Response { status: 200, contentType: metricsType(), body: metricsText() } }
    if req.path != "/hello" { return jsonResponse(404, toJson("not found")) }
    let result = answer(req)
    observeRequest(req.method, "/hello", result.status, started)
    logRequest(req, result.status, started, false)
    return result
}

fn main() uses net, clock, console {
    print(listen(8080)?)
    serveHttp(handle, 8)
}
```

Every worker is a process with its own memory and handles one request at a time. They share the store, `addCounter`, and nothing else. While a handler waits for another server or a database, or computes for long, another process stands in for its worker, so take one worker for each processor. Waiting clients cost no worker.

Work that must not delay an answer belongs into a job. `runEvery(60000, cleanUp)` before `serveHttp` calls `fn cleanUp() uses database { … }` at once and then every minute, in a process of its own.

Work that must not get lost goes through the module `jobs`. The handler calls `addJob(MAILS, Job { payload: toJson(mail) })` and answers. A function of `runEvery` calls `takeJob(MAILS)` until there is none, and `finishJob(MAILS, job, outcome)` for each. With `const MAILS = JobQueue { store: "shop.db", name: "mail" }`, failed jobs come back after 10, 20, 40 … seconds, three attempts in all, and jobs of a process that died come back as well. The work can therefore run twice. [examples/jobs.duo](../examples/jobs.duo) delivers messages this way, and [background jobs](language.md#background-jobs) has all fields and functions. For several machines load `pgjobs` instead, with the same functions and `JobQueue { db: db, name: "mail" }`, and call `createJobs(queue)` once at the start.

Work at certain times is a job too. Call `scheduleJob(MAILS, "0 2 * * *", "Europe/Berlin", Job { payload: text })` before `takeJob(MAILS)` in the same function, each time that it runs. All processes together add one job for each time of the [schedule](language.md#schedules). Two schedules with the same expression need different keys. Do not compare clock times by hand or count runs of `runEvery`.

## Requests to other services

```duoryn
use client
use postgres

fn price(id: Text) -> Result<Text> uses connect, files, clock, random {
    let answer = fetch(FetchRequest { url: "http://127.0.0.1:9000/items/" + id })?
    if answer.status != 200 { return Err("the shop answered with status " + intText(answer.status)) }
    return jsonGet(tryText(answer.body)?, "/price")
}

record Customer {
    id: Int
    name: Text
    phone: Option<Text>
}

fn customers(db: Postgres, city: Text) -> Result<List<Customer>> uses connect, files, clock, random {
    return pgSelect<Customer>(db, "select id, name, phone from customers where city = $1 order by name", [Some(city)])
}

fn rename(db: Postgres, id: Int, name: Text) -> Result<Bool> uses connect, files, clock, random {
    return Ok(pgQuery(db, "update customers set name = $1 where id = $2", [Some(name), Some(intText(id))])?.affected == 1)
}
```

`use https` and `useCertificate("chain.pem", "key.pem")?` in `main` before `serveHttp` make a server answer `https` and `wss` itself, with TLS 1.3. One port speaks one protocol. `main` then needs `uses files, clock, random` as well. New files count without a restart, so never write code for that.

`postgresAt("postgres://user:password@host:5432/database")` returns the `Postgres` value. Values always travel apart from the statement. Never join them into the SQL text. `pgSelect<T>` fills each field of the record from the column of its name: integers fit `Int`, floating point fits `Float`, boolean fits `Bool`, json fits a record or a list, and everything else is `Text`, also dates and `numeric`. Use `Option` for a column that can be NULL and a cast such as `total::int8` for another type. For a transaction call `pgBegin`, `pgQueryOn` with `"begin"` and `"commit"`, and `pgFinish` in every case. See [PostgreSQL](language.md#postgresql). A request takes at most ten seconds. `FetchRequest { method: "POST", url: url, body: bytes, headers: ["Accept: text/plain"], timeoutMillis: 800 }` shows the other fields. Send independent requests with `fetchAll([a, b, c])`, which takes as long as the slowest one and returns a `List<Result<FetchResponse>>` in the same order. Every reason names the step, the limit and the server, such as `timed out after 800 ms without a response: shop.internal:443`, so return or log it as it is. `fetch` does not follow redirects, and `reason.contains("timed out")` recognises a time-out. An `https` address uses TLS 1.3 with the authorities of the system. For PostgreSQL add `?sslmode=verify-full`. Name an own authority with `request.roots = "ca.pem"` or `&sslrootcert=ca.pem`. See [encrypted connections](language.md#encrypted-connections).

## Library

Load a module with `use name` at the top of the file. `use orders/api` loads your file `orders/api.duo`, `use ./time` your own `time.duo` beside a module of the compiler, and `use users/api as people` chooses another name. When two files declare `total`, write `api.total(...)` or `people.total(...)`. This also works for `api.LIMIT`, `api.Item` and `api.Status.Open`. `private` before `fn`, `const`, `record` or `enum` keeps a name to its file.

Your own function, record or enum may have the name of one in a module, such as `mean` or `Request`, or of an operation such as `trim` or `max`. Your code then means yours, `http.Request` means the other one, and the module keeps working. For an operation the first value of a call decides: with a function `trim(order: Order)` of your own, `text.trim()` stays the operation. Only these names are fixed: `print`, `assert`, `len`, `bytes`, `withItem`, `Ok`, `Err`, `Some`, `None`, `emptyList`, `emptyMap`, `serveHttp`, `runEvery`, `parallelMap`, `together` and `togetherMap`.

The `?` behind a call shows that it can fail, so it gives a `Result`. `duoryn guide NAME` prints the types, the permissions and the meaning of a function, or of all functions of a module.

| Module | Main functions |
| --- | --- |
| `http` | `Request { method, path, body }`, `Response { status: 404, contentType: "text/html", body: text }`, where every field has a default and the body can be a Text or Bytes, `jsonResponse(status, text)` |
| `web` | `queryValue(name)`, `formFields(text)`, `formParts(request)?` for forms with files, `urlEncode(text)`, `urlDecode(text)`, `escapeHtml(text)` for every text that you put into HTML, `cookie(name)`, `setCookie(name, value, seconds)`, where -1 deletes it, `sendCookie(Cookie { name: "theme", value: "dark", httpOnly: false })`, `staticFile(folder, request)`, `compressed(response)`, `openSocket(request, tag)` for [WebSockets](language.md#websocket-connections-from-browsers), `lossyText(bytes)` |
| `csv` | `csvMaps(text, ",")?` for a `List<Map<Text, Text>>` with the names from the first row, `csvRows(text, ",")?` for lists of fields, `csvText(rows, ",")`, `csvLine(fields, ",")` |
| `unicode` | `plainLetters(text)` takes the accents away, so `Émile` becomes `Emile`, `letterStarts(text)` tells where the letters begin as readers count them |
| `utf16` | Only for positions that come from JavaScript, Java or an editor: `utf16Length(text)`, `utf16Slice(text, from, to)`, `utf16Compare(a, b)`, and `utf16Key(text)` for `sortedBy`. Duoryn itself counts bytes. |
| `json` | Only for JSON of unknown form: `fromJson<Json>(text)?.jsonAt("/users/0/name")?.jsonText()?`, and `Json.List([Json.Int(5), Json.Null])` to build some. Take a record when the form is known. |
| `cron` | `parseCron("0 2 * * *")?` for a `Cron`, `nextRun(cron, zone, after)` for the next time as an `Option<Int>` |
| `metrics` | `observeRequest(method, route, status, started)`, `logRequest(request, status, started, proxied)`, `observe(name, labels, started)`, `metricLabel(value)`, `metricsText()` |
| `time` | `isoTime(millis)`, `parseTime(text)?`, `moment(millis)`, `momentMillis(Moment { year: 2026, month: 12, day: 24 })?`, `daysInMonth(year, month)`, `addMonths(millis, n)`, `weekday(millis)`, `isoDate(millis)`, all in UTC. With `timeZone("Europe/Berlin")?`, best in a constant: `localTime(zone, millis)`, `localMoment(zone, millis)`, `localMillis(zone, moment)?`, `parseLocal(zone, "2026-12-22T16:34")?`, `addLocalDays(zone, millis, n)`, `addLocalMonths(zone, millis, n)`, `zoneOffset(zone, millis)`. Never add 24 hours to get the next local day. |
| `client` | `FetchRequest { url: url }`, `fetchRequest(method, url, body)`, `fetch(request)?`, `fetchAll(requests)`, `fetchedHeader(response, name)`, and `http2: true` in a request for many to one server over one connection |
| `postgres` | `postgresAt(url)?`, `pgSelect<T>(db, sql, values)?`, `pgQuery(db, sql, values)?`, `pgValue(rows, row, column)`, `pgQueryAll(db, [pgStatement(sql, values)])`, `pgRecords<T>(answer)?`, `pgBegin(db)?`, `pgSelectOn<T>(id, db, sql, values)?`, `pgQueryOn(id, db, sql, values)?`, `pgFinish(id, db)` |
| `mysql` | The same for MySQL and MariaDB, with `?` for each value: `mysqlAt("mysql://user:password@host:3306/database")?`, `mysqlSelect<T>(db, sql, values)?`, `mysqlQuery(db, sql, values)?` with `rows`, `affected` and `lastId`, `mysqlValue(rows, row, column)`, `mysqlBegin(db)?`, `mysqlSelectOn<T>(id, db, sql, values)?`, `mysqlQueryOn(id, db, sql, values)?`, `mysqlFinish(id, db)`. Integers fit `Int`, and `Bool` when they are 0 or 1, `decimal` fits `Decimal`, dates are a `Text` in UTC, and bytes are Base64. TLS is on for every host but this machine. |
| `jobs`, `pgjobs` | `addJob(queue, job)?`, `addJobs(queue, jobs)?`, `scheduleJob(queue, cron, zone, job)?`, `takeJob(queue)?`, `finishJob(queue, job, outcome)?`, `retryJob(queue, job, reason, runAt)?`, `dropJob(queue, job, reason)?`, `keepJob(queue, job)?`, `failedJobs(queue, limit)?`, `restartJob(queue, id)?`, `countJobs(queue)?`. In PostgreSQL also `createJobs(queue)?`, `addJobOn(id, queue, job)?` and `doneJobOn(id, queue, job)?`. |
| `crypto` | `passwordHash(password)?` for a text to store, `passwordMatches(password, stored)`, `passwordOutdated(stored)`, `sha256(bytes)`, `blake2b(bytes, size)`, `hmacSha256(key, bytes)`, `pbkdf2Sha256(password, salt, rounds)`, `argon2id(password, salt, kib, rounds, lanes, size)`, `encryptBytes(key, bytes)?`, `decryptBytes(key, bytes)?`, `sameSecret(a, b)`, `uuid()`, `timeUuid()`, `signToken(payload, key)`, `tokenPayload(token, key, now)?`, `verifyToken(token, keys, TokenRules { issuer: url, audience: name }, now)?` for tokens of an OpenID provider with the text of its JWKS document, `hexText(bytes)`, `base64(bytes)`, `fromHex(text)?`, `fromBase64(text)?`. With a private key: `privateKey(pem)?`, `signTokenWith(payload, key, kid)?`, `signWith(key, bytes)?`, `publicJson(key, kid)?`, `ed25519Key(secret)?`, `ed25519Sign(secret, bytes)?`, `ed25519Signed(key, bytes, seal)`. Between two sides: `exchangeKey(secret)?`, `sharedSecret(secret, theirs)?`, `hkdfSha256(secret, salt, info, size)?`. For a second step at a login: `loginCodeStep(secret, code, seconds, last)` gives the number to pass as `last` next time, or `None` |
| `redis` | `redisAt(url)?`, `redisCommand(db, ["HGET", key, field])?` gives a `RedisAnswer`: Nothing, Number(value), Data(value), Items(items) or Refused(reason), `redisAll(db, commands)`, `redisTransaction(db, commands)?`, `redisGet(db, key)?` as an `Option<Bytes>`, `redisSet(db, key, value, expireMillis)?` with 0 for no end, `redisSetNew(db, key, value, expireMillis)?`, `redisDelete(db, key)?`, `redisIncrement(db, key, by)?`, `redisExpire(db, key, millis)?`, `redisPublish(db, channel, bytes)?`, `redisSubscribe(db, channels)?` gives an id for `redisReceive(id, db, millis)?` |
| `mqtt` | `MqttServer { url: "mqtt://user:password@host:1883" }`, also with `name` and `keepsSeconds` so that messages wait while the program is away. `mqttSend(server, [MqttMessage { topic: "a/b", data: bytes, quality: 1 }])?` publishes in a handler. A listener: `mqttOpen(server)?` gives a client, then always `client = mqttListen(client, ["a/+", "b/#"], 1)?`, `client = mqttNext(client, millis)?` with `client.message` as an `Option<MqttMessage>`, `client = mqttPublish(client, messages)?`, `client = mqttLeave(client, topics)?`, and at the end `mqttClose(client)?` |
| `kafka` | `Kafka { servers: "one:9092,two:9092" }`, with `user`, `password`, `login` and `secure` if needed. `kafkaSend(server, [KafkaRecord { topic: "orders", key: Some("7"), value: bytes }])?` gives the records with `partition` and `offset`. A reader: `kafkaListen(server, "group", ["orders"])?`, then always `reader = kafkaNext(reader, millis)?` with `reader.records`, which count as done at the next call, and at the end `kafkaClose(reader)?`. `reader = kafkaFrom(reader, topic, partition, offset)?` goes on elsewhere |
| `unpack` | `unpackZstd(data, most)?`, `unpackLz4(data, most)?`, `unpackSnappy(data, most)?`, `xxh64(data)`, `xxh32(data)` |
| `proxy` | `passOn(req, PassTo { server: "127.0.0.1:3000" })?` lets another server answer, with headers, streams and WebSockets. When it fails, `notSent(reason)` tells whether a `POST` can go out again. |
| `http2` | `useHttp2(2)` before `serveHttp`: clients may speak HTTP/2, and handlers stay as they are |
| `grpc`, `protobuf` | `duoryn proto shop.proto` writes `shop.duo` with a record for each message, functions such as `itemBytes` and `itemFrom` between records and bytes, one such as `shopGetItem` for each call, and constants such as `SHOP_GET_ITEM` for the paths. The caller has a `GrpcService { url: url }`, and `grpcCode(reason)` names an error. The server speaks HTTP/2 with the module `http2` and gives for each path `grpcAnswer(result)` with `grpcMessage(req)?` as the message and errors such as "NOT_FOUND: no such item". Streams: `grpcOpen(service, path)?`, `grpcSend(call, message)?`, `grpcFinish(call)?`, `grpcNext(call, millis)?`, and on the server `grpcStart()`, `grpcReply(message)`, `grpcReceive(most, millis)?`, `grpcEnd(result)` |
| `udp` | `openUdp(host, port)?`, then `nextPacket(id, millis)?` gives a Packet with `sender` and `data`, or `None` when the time is over. `sendPacket(id, address, data)?` with `packet.sender` answers it, and `packetPlace(address)` is for a log |
| `ui` | A window: `openUi(WindowOptions { title: t })?`, then `while picture()? { ... }` describes all of it in every round. `row(Look {})`, `column`, `card`, `scroll(name, look)` and `dialog` go up to `end()`. `if button("Save") { ... }`, `text = field("name", text, Entry {})`, `on = tick("On", on)`, `n = choice(names, n)`, `label(text)`, `words(text, Type { bold: true, grow: 1.0 })`, `for i in rows("list", items.len, 32.0, Look { grow: 1.0 }) { ... } end()`, `pressed("Control+s")`, `wakeAfter(millis)`, `useTheme(plainTheme(true))`. Long work goes beside it: `["window", "work"].togetherMap(part => ...)` with a module variable for the result, `parallelMap` inside the work, `waitForOthers` where the work has nothing to do and `wakeOthers` after each change for the other side |
| `ui` | Menus: `menuBar()`, `menu("File")`, `itemWith("Save", Item { key: "Control+s" })`, `contextMenu()` behind a row, all up to `end()`. A finger on a touch screen clicks, scrolls and opens it with a long press by itself, and `longPressed(name)` tells of that. `menuBox(name, Item {})` with contents up to `end()`, then `menuPanel(Look {})`, is a menu that looks as you want it. `openPopup("more")` and `if popup("more", Look {}) { ... end() }`, a menu with all its keys when `item` stands in it. `notice("Copied")`, `hint("Why")` behind a control, `n = dropDown(names, n, Drop {})`, `tree("files", look)` with `branch(name)` and `leaf(name)`, `otherWindow(name, options)?`. A design is a value: `var t = plainTheme(true)`, then `t.sizes.radius = 2.0` and `useTheme(t)`. Own controls: `control(name, look)` gives a `Touch`, and `restyle(look)` then changes its colors. `t.fromRight = true` is for Arabic and Hebrew windows |
| `ui` | Looks: `Look { paints: [Paint { colors: [a, b, c], angle: 90.0 }], corners: [8.0, 8.0, 0.0, 0.0], solid: 0.5, mostWidth: 400.0, padLeft: 4.0, stand: Stand.Baseline }`, `Type { weight: 500, spacing: 0.02, line: 1.4, lines: 2 }`. `grid([Track { width: 80.0 }, Track { grow: 1.0 }], Look {})` up to `end()`, with `span(2, 1)` after what fills two columns. `field(name, text, Entry { bare: true })` has no frame |
| `ui` | Tests without a display: `openUnseen(Unseen { width: 400, height: 300 })?`, `act([Act.Click("Save"), Act.Type("Ann"), Act.Press("Control+s"), Act.Wait(500)])`, also `Act.Hold`, `Act.LetGo`, `Act.Wheel(name, 1)` and `Act.Clipboard(text)`, then the usual `while picture()? { ... }`, which ends by itself. After it `described()` has the controls and `lastPicture()` the pixels |
| `ui`, `window` | `picture()?` is false when the user wants to close: go on with the loop to ask first. `setForm(uiWindow(), WindowForm.FullScreen)?`, `formOf(uiWindow())?`. `windowMemory(uiWindow())?` is a text for `WindowOptions { like: text }` at the next start, which brings back the place and the size. `barIcon(Some(BarIcon { picture: logo, choices: ["Open", "", "Quit"] }))?` puts a picture with a menu into the bar of the desktop, `barUsed()` gives `"open"` or the choice, and `WindowForm.Hidden` hides the window. `noticeOutside(title, Outside { name: n })?` is a notice of the desktop |
| `uiparts` | `n = tabs(name, names, n)`, `wide = paneBar(name, wide, Bar {})`, `v = slider(name, v, Range {})`, `v = numberField(name, v, Range {})`, `day = dateField(name, day, Days {})`, `progress(0.5)`, `badge("New", theme().colors.good)` |
| `uitable` | `t = table("files", t, count, look, cell)` with `cell` as `(item, column) => label(...)`; when `t.sorted`, give the order with `t = inOrder(t, numbers)`. `pickedItems(t)`, `pickItem(t, item)` |
| `uifiles`, `png` | `askFile("open", Ask { endings: [".png"] })?` opens the dialog, and `chosenFile("open")` in every round shows it and gives the path once. `for path in droppedFiles("box") { ... }` has files dropped on the zone `box`, and `""` is the whole window. `readPng(data, most)?` gives a picture for `image` in `ui`, `writePng(image)` the bytes of a file |
| `window`, `draw`, `font` | Below `ui`: `openWindow(options)?`, `nextEvents(w, millis)?` for a list of `Event`, `showPixels(w, pixels, width, areas)?`, and `painter = paint(painter, shapes)` with `Shape { x: 1.0, y: 1.0, width: 9.0, height: 9.0, color: rgb(200, 0, 0) }` |
| `websocket` | A client: `var s = connectSocket(SocketRequest { url: url })?`, then in a loop `s = nextMessage(s, millis)?` and a `match` on `s.event`, which is Quiet, Message(text), Binary(data) or Closed(code, reason). `sendMessage(s, text)?`, `sendBinary(s, bytes)?`, `pingServer(s)?`, `endSocket(s, 1000, "")?` |
| `mail` | `mailServer("smtps://user:password@host:465")?`, `sendMail(server, MailMessage { from: a, to: [b], subject: s, text: t })?` gives `answer` and `rejected`. A message also has `html`, `cc`, `bcc`, `replyTo`, `headers`, an `id` against second copies and `files` with `MailFile { name: n, data: bytes }`. `mailUnclear(reason)` |
| `s3` | `S3Bucket { endpoint: url, region: r, name: n, keyId: k, secret: s }`, `s3Put(bucket, key, bytes, headers)?`, `s3Get(bucket, key)?` as an `Option<S3Object>` with `data`, for files of any size `s3PutFile(bucket, key, path, headers)?` and `s3GetFile(bucket, key, path)?`, `s3GetRange(bucket, key, from, to)?`, `s3Head(bucket, key)?`, `s3Delete(bucket, key)?`, `s3List(bucket, prefix, after)?` with `objects` and `next`, `s3Link(bucket, "GET", key, seconds, unixMillis())?` |
| `quantum` | `mlkemKey(secret)?` with 64 random bytes, `mlkemWrap(theirs, noise)?` with 32 random bytes gives `sent` and `shared`, `mlkemOpen(secret, sent)?` gives the same `shared`. ML-KEM-768. For signatures ML-DSA-65: `mldsaKey(secret)?` with 32 random bytes, `mldsaSign(secret, bytes)?`, `mldsaSigned(key, bytes, seal)`. The strongest level, ML-KEM-1024 and ML-DSA-87, with the same parameters: `mlkem1024Key`, `mlkem1024Wrap`, `mlkem1024Open`, `mldsa87Key`, `mldsa87Sign`, `mldsa87Signed` |
| `process` | `outputOf(program, arguments)?` gives the output as a Text, `runCommand(command)?` a result with `status`, `output` and `errors`. A `Command` has the fields `program`, `arguments`, `input`, `folder`, `variables`, `onlyVariables`, `timeoutMillis` and `maxBytes`. |
| `binary` | `bytesOf([0x89, 0x50])`, `data.highNumberAt(0, 4)` and `data = data.putHighNumber(0, 4, n)` for numbers with the highest byte first |
| `compress` | `compress("gzip", bytes)`, also `"br"`, `"deflate"` as in PNG and `"raw"` as in ZIP, `decompress("gzip", bytes, 10000000)?` with the most bytes that the result may have, `crc32(bytes)` |
| `pattern` | `pattern("\\d+")` for a pattern in the program, prepared once, `tryPattern(text)?` for one from outside, `matches(p, text)`, `firstMatch(p, text)` as an `Option` with `start`, `end` and `groups`, `allMatches(p, text)`, `replaceMatches(p, text, "$1")`, `splitMatches(p, text)`, `namedGroup(p, found, name)`, `patternQuote(text)`. The usual syntax without look around and `\\1`. Every search takes linear time. |
| `decimal` | Exact numbers for money: `let price: Decimal = 12.50`. A number in the source is exact wherever a `Decimal` is expected. `+`, `-`, `*`, `==` and `<` work between two of them, as in `price * 0.19` or `total > 0`. An `Int` becomes one by itself, as in `price * count`. `decimal(value)?` reads a Text or a Float. With an Int nothing can fail there, so leave the `?` out. There is no `/`: `a.dividedBy(b, 2, Rounding.HalfEven)`, or `a.tryDividedBy(b, 2, Rounding.HalfEven)?` when `b` can be zero, `a.rounded(2, Rounding.HalfUp)`. `print` shows it, a text needs `a.decimalText()`, `a.decimalFixed(2, Rounding.HalfEven)`, `amount.shares([1, 1, 1], 2)`. Never use a `Float` for money. In JSON it is a number with all its digits. |
| `math` | `exp`, `ln`, `log2`, `log10`, `pow(x, y)`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `atan2(y, x)`, `pi()`, `mean(list)`, `clamp(x, low, high)`, `dot(a, b)`, `argmax(list)`, `randomInt(low, high)` with both ends included, `seededInt(seed, step, low, high)` for games and simulations that come out the same each time, `shuffled(items, seed)`, `bitCount(n)` |
| `atomic` | `dbUpdate("app.db", "visits", 0, n => Ok(n + 1))?` reads a value, changes it and stores it as JSON, safe when others do the same at the same time |

Available without `use`: everything above, `intText`, `parseInt`, `floatText`, `parseFloat`, `toFloat`, `x.toInt()`, `jsonQuote(text)`, `bytes(n)`, `filledList(n, value)`, `items.parallelMap(work)`. The [reference](reference.md) lists all operations with their types.

## Tests

```duoryn
fn save(folder: Text, note: Text) -> Result<Bool> uses files { return writeFile(folder + "/note.txt", note) }

test "a note can be read again" uses files {
    let folder = testFolder()
    save(folder, "hello")?
    assert(readText(folder + "/note.txt")? == "hello")
}

test "a missing folder is an error" uses files {
    assert(save("/nowhere", "hello").isErr(), "it was saved")
}

fn main() {}
```

`duoryn test notes.duo` runs every test in a process of its own, so one that stops harms no other. A test names its permissions like a function, and a `?` with a failure ends it with the reason. `testFolder()` gives an empty folder that disappears after the test. `testClock(millis)` gives the test a clock that stands still, so `sleepMillis` does not wait, and `testRandom(seed)`, `testArgs(words)` and `testEnvironment(variables)` replace the other things that change. `testServer(handler)` starts a server beside the test and gives its address for `fetch`. A test with parameters, `test "sorting keeps all items" (items: List<Int>) { ... }`, runs with 100 random values and shows the simplest ones that fail. Call the handler of a server directly: `assert(answer(Request { path: "/orders" }).status == 200)`.

## Limits

- Native programs run on Linux on x86-64 and ARM64, `duoryn build app.duo --target arm64` makes one for the other processor. The [portable edition](../portable/README.md) runs console programs on other systems, also with files and shared memory. There `build FILE --library -o NAME.js` makes the public functions of a file without `main` callable from JavaScript, with types for TypeScript. Their values travel as JSON. Variables outside of functions, cells and open files stay from one call to the next. In a browser, a dedicated worker gives it files with `load(module, await browserFiles("notes"))`.
- A request body has at most 1 MiB. `bodyLimit(bytes)` before `serveHttp` changes that, and a larger request gets the status 413. For larger uploads `bodyInParts(req => req.path == "/upload")` before `serveHttp` lets the handler read the body with `receiveBody(262144, 10000)?` until it gives empty bytes. What waits for slow clients has at most 64 MiB, or four times the limit for bodies or messages when that is more, which `bufferLimit(bytes)` changes. Bodies from `staticFile` and `fileBytes` do not count.
- Other limits of a server also stand before `serveHttp`: `idleLimit(seconds)`, 75 for a client between two requests, `stopLimit(seconds)`, 10 for what goes on after SIGTERM, `slowLimit(seconds)`, 10 for a client that sends or takes nothing, `uploadLimit(seconds)`, 60 for a request with its body, `pingLimit(seconds)`, 30 for a quiet WebSocket client, `keepLimit(seconds)`, 60 for a kept connection to another server, `headerLimit(bytes)`, 16 KiB, `messageLimit(bytes)`, 1 MiB for a message of a WebSocket client, and `connectionLimit(connections)`.
- `workers` in `serveHttp(handle, workers)` is how many requests compute at the same time. One for each processor is right. Requests that wait for a database, another server or the clock do not count, up to 1,024 at once or what `waitLimit(requests)` says before `serveHttp`.
- An answer of `fetch` has at most 8 MiB unless `maxBytes` says otherwise, and one of PostgreSQL or MySQL 64 MiB. A store has at most 240 MiB of current data, and a function at most 16 parameters.
- There are no threads with shared memory. `duoryn build app.duo --debug` makes a program that `gdb` can stop at a line, with the variables of the program.
