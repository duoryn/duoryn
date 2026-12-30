# Duoryn language guide

[Duoryn on one page](ai-guide.md) shows the rules by example. The [compiler guide](architecture.md) covers native builds, verification, local installation, the server and the store.

## A first function

```duoryn
fn total(values: List<Int>) -> Int noalloc uses none {
    var sum = 0
    for value in values {
        sum += value
    }
    return sum
}

fn main() {
    let scores = [4, 7, 9]
    print(total(scores))
}

test "three values" {
    assert(total([4, 7, 9]) == 20)
}
```

The entry point is `fn main()`. A function without an arrow returns no value. Put the returned expression on the same line as `return`. Semicolons are optional. Use `//` for comments or `///` above functions, records and enums to include comments in `duoryn doc`.

`print` writes one line. It takes several values and puts a blank between them, so `print("total", total(scores), true)` writes `total 20 true`. Each can be a `Text`, an `Int`, a `Float`, a `Bool` or a [Decimal](#money-and-other-exact-numbers), and `print(toJson(value))` shows any other. `print()` writes an empty line. `eprint` does the same on standard error.

A small function costs no call. The compiler puts the body of `fn isOpen(order: Order) -> Bool { return order.state == 1 }` in the place of each call. This works for functions that only calculate: about 50 words and signs at most, no loop, no `var`, no `?`, and a result such as `Int`, `Float` or `Bool`. So give your calculations names. When something fails inside, the message still shows the line in the function and every line that called it.

Names use ASCII letters, digits and underscores and start with a letter or underscore. A text stands between double quotes, contains UTF-8 and uses JSON escapes such as `\n`. Local types are inferred. Use `let limit: Int = 10` when an explicit type helps. A `let` binding never changes. A `var` binding can change with `=`, `+=`, `-=`, `*=`, `/=` and `%=`. See [changing values](#changing-values). A variable that no later line of its block uses is error `E501`, because its line does nothing or another line uses the wrong name. Delete the line, or start the name with an underscore when only the work matters, such as `let _started = unixMillis()`. No variable hides another one. A name belongs to one variable up to the end of its block, and a parameter counts as well. So `let name = name.trim()` needs another name on the left.

| Type | Semantics |
| --- | --- |
| `Int` | Signed 64-bit integer. Checked arithmetic. Division truncates toward zero. |
| `Float` | IEEE 754 binary64. No implicit conversion between integer and floating-point values. `x % y` is exact and has the sign of `x`, as in C and JavaScript. |
| `Bool` | `true` and `false`. Both `&&` and `||` short-circuit. |
| `Text` | Immutable UTF-8. `.len` is a byte count. |
| `Bytes` | Binary payload. Byte elements are integers from 0 through 255. A `Text` can stand wherever `Bytes` are wanted, and a `List<Text>` for a `List<Bytes>`. The other way needs `tryText(data)`. |
| `List<T>` | Homogeneous sequence. The first element determines the literal type. |
| `Map<Text, V>`, `Map<Int, V>` | Values by key, in the order of insertion. See [lists, text and maps](#lists-text-and-maps). |
| `Option<T>` | `Some(value)` or `None`. Match with `Some(v) { ... } None { ... }` in either order. |
| `Result<T>` | Either `Ok` with a value of type `T` or `Err` with a `Text` explanation. |
| `record` | Several named fields. See [records and generics](#records-and-generics). |
| `enum` | One of several variants, each with values of its own. See [enums](#enums). |

Arithmetic binds more tightly than comparisons. From high to low the operators are unary `!` and `-`, multiplicative `* / %`, additive `+ -`, ordering, equality, `&&` and `||`. Use parentheses to group expressions. `+` also joins two texts, two byte buffers or two lists. The operators `==` and `!=` compare contents for values of every type: two lists are equal when their items are, two records when all fields are, and two maps when they have the same keys with equal values, in any order. A `Float` that is not a number equals nothing.

An expression is worked out from left to right, and a variable counts with the value that it has at that moment. When a part further right changes the variable, for example a line in an `if` that gives a value, nothing that was read before changes. `&&` and `||` leave out their right side when the left one decides.

### Texts over several lines

```duoryn
const PAGE = """
    <!doctype html>
    <title>Orders</title>
      <p class="note">Quotes need no escape here.</p>
    """

fn main() {
    print(PAGE)
    print("""{"open": true}""")
}
```

Between three quotes a text may contain quotes and line breaks. In several lines it starts in the line behind the first three quotes, and the last three stand in a line of their own. The blanks in front of them belong to no line, so the text can be indented like the code around it: here the first line starts with `<` and the third one with two blanks. The last line break does not belong to the text. Escapes such as `\n` and `\u00e9` work as in every other text. `duoryn fmt` leaves the inside as it is.

An expression can go on in the next line, which then starts with an operator or a dot. A `-` that touches the value behind it is the sign of a new value, so `- fee` in a line of its own subtracts and `-fee` does not. `duoryn fmt` indents such lines.

### Constants

```duoryn
use pattern

/// Seconds of a day.
const DAY = 24 * 60 * 60
const GREETING = "hello"
const COLORS: List<Text> = ["red", "green", "blue"]
const PRICES: Map<Text, Int> = prices()
const MAIL: Pattern = pattern("^[\\w.+-]+@[\\w-]+(\\.[\\w-]+)+$")

fn prices() -> Map<Text, Int> {
    var table = emptyMap<Text, Int>()
    table.put("tea", 3)
    table.put("cake", 5)
    return table
}

fn main() {
    print(GREETING, COLORS[1])
    print(PRICES.getOr("cake", 0) + 7 * DAY)
    print(matches(MAIL, "ada@example.org"))
}
```

A constant stands outside of functions and never changes. Write its type unless the value starts with a number, a text, a Bool, the name of a record or enum, or another constant. The order of declarations does not matter.

Numbers, texts, Bool values and whole numbers calculated from them stand directly in the code. Every other constant is worked out at its first use and then kept, once per process. The first use may therefore allocate, which a `noalloc` function cannot do. Two constants that need each other stop the program.

An expression that reads a file, the environment or a clock needs that permission in the declaration, for example `const PORT: Int uses env = port()`. The functions that use the constant need it too.

### Variables of the process

A `var` outside of functions keeps its value as long as the process runs. A worker of a server remembers with it what it has worked out in an earlier request:

```duoryn
var prices: Map<Text, Int> = emptyMap()

fn price(name: Text) -> Int uses workspace {
    match prices.get(name) { Some(known) { return known } None { } }
    let found = 3 * name.len
    var all = exchange(prices, emptyMap())
    all[name] = found
    prices = all
    return found
}

fn main() uses workspace, console {
    print(price("tea"), price("tea"), prices.len)
}
```

- `prices = all` gives it a new value, and `exchange(prices, new)` also gives the old one back. It changes only as a whole. The example takes the map out first, so that the program has it alone and changes it without a copy.
- Reading and changing need the permission `workspace`, so the head of a function tells that its result can depend on more than its parameters.
- Each process has its own value. The workers of a server and the jobs of `runEvery` begin with what `main` has left in it, and none sees the changes of another. What all of them have to know belongs into `workGet`, the shared memory or a store.
- It never empties itself. When its contents can grow with the visitors, the program has to throw something away.

### Control flow

```duoryn
fn countEven(n: Int) -> Int {
    var count = 0
    for i in 0..n {
        if i % 2 == 0 {
            count += 1
        }
    }
    return count
}

fn files(n: Int) -> Text {
    return intText(n) + if n == 1 { " file" } else { " files" }
}

fn sign(n: Int) -> Text {
    if n < 0 {
        return "negative"
    } else if n == 0 {
        return "zero"
    } else {
        return "positive"
    }
}

fn firstPowerAbove(limit: Int) -> Int {
    var power = 1
    while true {
        if power > limit { return power }
        power *= 2
    }
}
```

An `if` can also give a value, for example `let word = if n == 1 { "file" } else { "files" }`. It needs an `else` then. The last line of each part is its value, and other statements can stand before it. All parts have the same type. More parts can follow with `else if`. Put parentheses around it to go on with a dot.

Ranges exclude the upper bound. A `break` exits the innermost loop. A `continue` starts its next iteration. Both release managed values leaving scope. `while condition { ... }` repeats while a Boolean is true. A loop `while true` without a `break` never ends by itself, so a function may end with it. A loop over a mutable buffer or list reads a snapshot of the value as it was when the loop started.

### Records and generics

```duoryn
record Point {
    x: Int
    y: Int
}

fn first<T>(items: List<T>) -> T {
    return items[0]
}

fn main() {
    let point = Point { x: 10, y: 12 }
    print(first([point]).x)
    print(first(["a", "b"]))
}
```

Use an uppercase initial for record names and reserve names starting with two underscores for the runtime. A literal names the fields in any order. The compiler specializes each generic function at its concrete call types. Generic function signatures are checked before their bodies are specialized. Body checks happen at concrete call sites. A program can have 20,000 specializations.

A record holds others of its own kind in an `Option`, a list, a map or a `Result`, such as `next: Option<Link>`. With `next: Link` no value could ever be complete, so the compiler reports `E215`.

A field can have a default value, which a literal then may leave out:

```duoryn
record Settings {
    name: Text
    port: Int = 8080
    folder: Text = "data"
    tags: List<Text> = []
    limits: Limits = Limits {}
}

record Limits { seconds: Int = 30, bytes: Int = 1024 * 1024 }

fn main() {
    let settings = Settings { name: "shop", port: 9000 }
    print(settings.folder, settings.limits.seconds)
    match fromJson<Settings>("{\"name\":\"shop\",\"limits\":{\"seconds\":5}}") {
        Ok(read) { print(toJson(read)) }
        Err(reason) { print(reason) }
    }
}
```

`Limits {}` takes all default values. The value is an expression, which every literal without the field works out again. It can use the constants and functions of its file. A function that leaves the field out needs the permissions of the value. `fromJson` takes the default value for a field that the JSON does not have. So a record can get a new field without a change to the code and the data that exist already.

The arguments of a call tell the type parameters. One that only the result or the body uses comes from the place of the call, such as `let users: Result<List<User>> = readAll(text)`, or stands behind the name:

```duoryn
record User {
    id: Int
    name: Text
}

fn readAll<T>(text: Text) -> Result<List<T>> {
    return fromJson<List<T>>(text)
}

fn main() {
    match readAll<User>("[{\"id\":1,\"name\":\"Ada\"}]") {
        Ok(users) { print(users[0].name) }
        Err(reason) { print(reason) }
    }
}
```

`emptyList<T>()` creates a typed empty list and `filledList(n, value)` a list of `n` equal values. Where the type is already known, `[]`, `None` and `emptyMap()` are enough: behind `return`, in a field, as an argument, in an assignment and after `let items: List<Text> =`. Use `items.tryGet(i)` to return `Result<T>` when the index may be outside the list. Direct indexing requires a valid index. A list has at most 134,217,728 elements.

### Enums

```duoryn
enum Shape {
    Circle(radius: Float)
    Box(width: Float, height: Float)
    Group(parts: List<Shape>)
    Empty
}

enum Color { Red Green Blue }

fn area(shape: Shape) -> Float {
    match shape {
        Circle(r) { return 3.14159 * r * r }
        Box(width, height) { return width * height }
        Group(parts) {
            var sum = 0.0
            for part in parts { sum += area(part) }
            return sum
        }
        Empty { return 0.0 }
    }
}

fn next(color: Color) -> Color {
    match color {
        Red { return Color.Green }
        Green { return Color.Blue }
        Blue { return Color.Red }
    }
}

fn main() {
    let drawing = Shape.Group([Shape.Circle(1.0), Shape.Box(width: 2.0, height: 3.0), Shape.Empty])
    print(area(drawing))
    print(next(Color.Red).name)
    print(next(Color.Red) == Color.Green)
}
```

A value of an enum is exactly one of its variants. Write the name of the enum in front of the variant to create one. The names of the values are optional there: `Shape.Circle(2.0)` and `Shape.Circle(radius: 2.0)` are the same. An enum may contain itself directly or in a list, so it describes trees and expressions.

`match` takes a value apart. Each arm names a variant and gives its values names of your choice, with `_` for a value that it does not need. The arms can stand in any order. Several variants without named values share an arm: `Red, Green { }`. The compiler reports `E214` when a variant has no arm, so after adding a variant it finds every place that has to change. An `else { }` arm takes all remaining variants.

`value.name` is the name of the variant as a Text. Enums without values are as cheap as a number. `Color.from("Red")` returns an `Option<Color>`.

`match` also chooses between constants of an Int or a Text and needs an `else` arm then:

```duoryn
fn meaning(status: Int) -> Text {
    match status {
        200, 201, 204 { return "fine" }
        404 { return "missing" }
        else { return "other" }
    }
}

fn changes(method: Text) -> Bool {
    match method {
        "GET", "HEAD" { return false }
        else { return true }
    }
}
```

A `match` is also a value, and so is an `if` with an `else`. The last line of each part is its value, and all of them have the same type:

```duoryn
enum State { Open Paid(amount: Int) Closed }

fn label(state: State, urgent: Bool) -> Text {
    let mark = if urgent { "! " } else { "" }
    return mark + match state { Open { "open" } Paid(amount) { "paid " + intText(amount) } Closed { "closed" } }
}

fn total(lines: List<Text>) -> Result<Int> {
    var sum = 0
    for line in lines {
        if line == "" { continue }
        let n = match parseInt(line) { Ok(n) { n } Err(_) { return Err("no number: " + line) } }
        sum += n
    }
    return Ok(sum)
}

fn main() {
    print(label(State.Paid(12), true))
    print(total(["3", "", "4"]).getOr(0))
}
```

This prints `! paid 12` and 7. As in `total`, a part may leave with `return`, `break` or `continue` instead of giving a value. Other statements can stand before the last line, for example `Err(reason) { eprint(reason) 0 }`.

`_` takes a value that nobody needs, in an arm, as a parameter, in `for _ in 0..3` and in `let _ = save(note)`. It is no name, so it can stand there any number of times.

### Lists, text and maps

```duoryn
record Item {
    name: Text
    price: Int
    count: Int
}

fn numberOf(words: List<Text>) -> Map<Text, Int> {
    var out = emptyMap<Text, Int>()
    for w in words { out.getOr(w, 0) += 1 }
    return out
}

fn main() {
    let items = [Item { name: "tea", price: 3, count: 2 }, Item { name: "cake", price: 5, count: 1 }]
    let limit = 4
    print(items.filter(item => item.price > limit).map(item => item.name).join(", "))
    print(items.sum(item => item.price * item.count))
    match items.find(item => item.name == "tea") {
        Some(item) { print(item.price) }
        None { print("no tea") }
    }
    let counts = numberOf("b a c a b a".split(" "))
    for key in counts.keys().sortedBy(key => -counts[key]) { print(key, counts[key]) }
}
```

This prints cake, 11, 3 and then `a 3`, `b 2` and `c 1`.

The name in front of `=>` stands for one item, and the expression behind it can use every variable of the function. The compiler puts the expression into a loop at this place, so it costs no call. `find`, `any` and `all` stop as soon as the answer is known. The name of a function with one parameter can stand there instead, as in `orders.map(total)` or `numbers.map(intText)`. Functions of your own take such expressions too, see [functions as arguments](#functions-as-arguments).

Several steps behind `=>` stand in braces, and the last line gives the value: `items.map(item => { let net = item.price * 80 net / 100 })`. A `return` gives the value for this item earlier: `items.map(item => { if item.isFree { return 0 } item.price * 80 / 100 })`. Such steps are a function of their own that the loop calls. `?` is different and leaves the function around the operation: `texts.map(text => parseInt(text)?)` ends it with the first failure. So `return` and `?` do not stand behind the same `=>` of a list operation.

Texts have operations such as `split`, `lines`, `trim`, `contains`, `replace` and `padStart`. Positions and lengths of a text count bytes. The reference lists all operations on [lists](reference.md#lists), [text](reference.md#text) and [maps](reference.md#maps) with their types.

A map comes from `emptyMap<Text, V>()` or `emptyMap<Int, V>()`. `m.get(key)` returns `Option<V>`, `m.getOr(key, default)` a value in any case and `m.has(key)` a Bool. `m[key]` is the value of a key that must be there. Without it the program stops and names the key, so use `get` or `getOr` for a key from outside. `m.len`, `m.keys()` and `m.values()` describe the whole map. Keys and values come in the order in which the keys were first put. `m[key] = value` or `m.put(key, value)` and `m.remove(key)` change a `var`. As expressions, `put` and `remove` are the changed copy. [Changing values](#changing-values) shows how to change a value inside a map. Every process mixes its own random number into the hash, so nobody can prepare keys that collide.

A function of your own may have the name of an operation. The first value of a call decides which one is meant, see [files and names](#files-and-names).

### Functions as arguments

A parameter can be a function. Its type has the types of the parameters, the result, and the permissions it may use: `fn(Item, Item) -> Bool`, `fn()`, `fn(Text) uses files`. The argument is an expression with `=>` or the name of a function:

```duoryn
record Player { name: Text, points: Int }

// The items in the order that a comparison gives.
fn ordered<T>(items: List<T>, before: fn(T, T) -> Bool) -> List<T> {
    var all = items
    for i in 1..all.len {
        var j = i
        while j > 0 && before(all[j], all[j - 1]) {
            let other = all[j]
            all[j] = all[j - 1]
            all[j - 1] = other
            j -= 1
        }
    }
    return all
}

fn main() {
    let players = [Player { name: "Bo", points: 3 }, Player { name: "Ada", points: 7 }, Player { name: "Al", points: 3 }]
    let best = players.ordered((a, b) => a.points > b.points || a.points == b.points && a.name < b.name)
    print(best.map(player => player.name).join(", "))
}
```

This prints `Ada, Al, Bo`. One name stands without parentheses, as in `x => x + 1`. No name is written `() => ...`. Several steps stand in braces, and the last line gives the value. The types of the names come from the parameter, and a type parameter such as `T` can come from the value behind `=>`.

What stands behind `=>` reads the variables around it, and it changes those declared with `var`:

```duoryn
// Runs the body until it succeeds, at most so many times.
fn retry<T>(times: Int, body: fn() -> Result<T>) -> Result<T> {
    var reason = "no attempt"
    for i in 0..times {
        match body() {
            Ok(value) { return Ok(value) }
            Err(problem) { reason = problem }
        }
    }
    return Err("gave up: " + reason)
}

fn main() {
    var attempts = 0
    let answers = ["busy", "busy", "42"]
    let number = retry(5, () => {
        attempts += 1
        let n = parseInt(answers[attempts - 1])?
        Ok(n * 2)
    })
    print(number.getOr(0), "after", attempts, "attempts")
}
```

This prints `84 after 3 attempts`. The rules:

- `?` behind `=>` ends only the function that stands there, so its type needs a `Result` or an `Option`. In `items.map(...)` and the other operations of a list `?` ends the function around them. `return` always leaves only the function behind `=>`, and `break` cannot leave a loop around the `=>`.
- What the body has changed stays changed, also when it fails. A function that is kept is different, see [functions as values](#functions-as-values).
- A function that calls its parameter declares the permissions that the type allows. Without `uses` the type allows `console`, and `uses none` nothing. An argument that needs more does not compile, so nobody can hand a permission in without a word about it.
- A `noalloc` function may take a function. The promise then holds for each call with its argument.
- A function can call itself with its own parameter. With a new `=>` in each step it would need code without an end, which is an error.
- `serveHttp`, `runEvery` and `parallelMap` call their function in another process. It has the variables around it as they were at that call, and it cannot change them. A connection or a listener that `main` has opened belongs to `main` alone, so its number is of no use there. Open it in the function that needs it.

The compiler makes a version of the function for each argument, so nothing is looked up while the program runs. A body that is used once stands in the place of its call and costs the same as a loop written by hand. The variables that a body uses count as parameters, and a function has at most 16 of them.

### Functions as values

A function can also be the value of a variable, a field, an item of a list or a map, and the result of another function. So a program can put its steps, its commands or its routes into a list, and a library can take them from the program:

```duoryn
use http

record Route {
    path: Text
    handle: fn(Request) -> Response
}

fn answer(routes: List<Route>, request: Request) -> Response {
    for route in routes { if route.path == request.path { return route.handle(request) } }
    return Response { status: 404, body: "nothing here" }
}

fn health(_request: Request) -> Response { return Response { body: "fine" } }

// A function that makes one: it knows the name with which it was made.
fn greeting(name: Text) -> fn(Request) -> Response { return request => Response { body: name + " at " + request.path } }

fn main() uses console, net {
    let routes = [
        Route { path: "/health", handle: health },
        Route { path: "/hello", handle: greeting("Ada") },
        Route { path: "/bye", handle: request => Response { body: "Bye from " + request.path } }
    ]
    print(listen(8080)?)
    serveHttp(request => answer(routes, request), 4)
}
```

The value is what stands behind `=>`, the name of a function, or another such value. It is called like every function: `f(x)`, `route.handle(request)`, `steps[i](text)`, `greeting("Ada")(request)`. The rules:

- The type has to be known, from the field, the result, the parameter or the variable: `let f: fn(Int) -> Int = x => x + 1`.
- What stands behind `=>` keeps the variables that it reads as they are at that moment. A later change of the variable does not reach it, and it cannot change them. Give a new value back as the result instead, as in `total = add(total, 5)`.
- The type tells the permissions: `fn(Text) uses files`, `fn()` for `console`, `fn() uses none` for nothing. Whoever calls the function declares them. Whoever only holds it needs none.
- Such values have no equality and no JSON. Compare a name or a number that stands beside the function.
- The value goes wherever a function is an argument: `items.map(f)`, `items.sortedBy(f)`, `retry(3, f)`, `serveHttp(f, 8)`.
- Taking variables along costs what a record with these values costs, and their contents are shared, not copied. A function without variables costs nothing. A call compares the number of the function with half of those of its type in each step, so with 100 functions it takes about seven comparisons.

### JSON

```duoryn
record Reading {
    at: Int
    value: Float
    unit: Text as "unit-name"
    note: Option<Text>
}

fn main() {
    let readings = [Reading { at: 5, value: 1.5, unit: "m", note: None<Text>() }]
    let text = toJson(readings)
    print(text)
    match fromJson<List<Reading>>(text) {
        Ok(list) { print(list[0].unit) }
        Err(reason) { print(reason) }
    }
}
```

`toJson(value)` writes and `fromJson<T>(text)` reads an Int, Bool, Float, Text, a [Decimal](#money-and-other-exact-numbers), a list, an Option, a map, an enum or a record of these, also a record that contains itself in a list. A field can have another name in JSON with `as`. Reading checks the complete text. It ignores names that the record does not have, refuses a field that occurs twice, and takes the default value for a missing one. Without one, a missing Option is `None`. An Option that is `null` is always `None`. The reason of a failure names the place: `expected Int at /items/3/price, found a text`, `missing value at /id`, `invalid JSON at byte 180 in line 7: a comma stands in front of the end`. It never shows a value, as that may be a secret. Nested values may be 128 levels deep. A Float that is not a finite number becomes `null`. Bytes have no JSON form, use a Text such as `base64(data)` from `crypto`.

An enum without values is a text in JSON. With values it is an object whose field `type` tells the variant. Another name can stand behind every part:

```duoryn
enum Event as "kind" {
    Login(user: Text, at: Int as "time") as "login"
    Logout(user: Text) as "logout"
}

enum Level { Low as "low" High as "high" }

record Message { level: Level, event: Event }

fn main() {
    print(toJson(Message { level: Level.High, event: Event.Login("ada", 5) }))
    match fromJson<Event>("{\"kind\":\"start\"}") {
        Ok(event) { print(event.name) }
        Err(reason) { print(reason) }
    }
}
```

This prints `{"level":"high","event":{"kind":"login","user":"ada","time":5}}` and `expected login or logout at /kind`. The field that tells the variant may stand at any place in the object.

When nobody knows the form before, `use json` gives the type `Json`. It is an enum with the variants `Null`, `Bool`, `Int`, `Float`, `Text`, `List` and `Map`, and a field of a record can have it too:

```duoryn
use json

record Event { kind: Text, data: Json }

fn main() {
    let event = fromJson<Event>("{\"kind\":\"order\",\"data\":{\"items\":[{\"name\":\"tea\"}]}}")?
    print(event.data.jsonAt("/items/0/name")?.jsonText()?)
    match event.data {
        Map(fields) { print(fields.keys().join(", ")) }
        else { print("no object") }
    }
    print(toJson(Json.List([Json.Int(5), Json.Null, event.data])))
}
```

This prints `tea`, `items` and `[5,null,{"items":[{"name":"tea"}]}]`. A record is still better where you know the form: it checks everything and is faster. A value with all 128 levels that JSON may have does not fit into another one, so `toJson(Event { data: value })` ends the request then.

### Changing values

```duoryn
record Order {
    items: List<Int>
    total: Int
}

fn main() {
    var order = Order { items: [5, 7], total: 12 }
    let before = order
    order.items.push(9)
    order.items[0] += 1
    order.total = 22
    print(order.items.len)
    print(before.items.len)
}
```

This prints 3 and 2. Every variable holds its own value. A change never shows up in another variable.

A change starts with a `var` and can go on with fields, indexes and the keys of a map, for example `order.items[0] = 6`, `bank.accounts[k].balance -= 5`, `stock[name] += 1` or `data[i] = 255`. The statements `list.push(value)`, `list.insert(i, value)`, `list.remove(i)`, `list.dropLast()`, `map.put(key, value)` and `map.remove(key)` add and remove elements. Indexes and the new value are evaluated first, then the change happens.

`m.getOr(key, value)` names the place of a key that may be missing. The map takes the value first then, so one line can count or collect:

```duoryn
record Person {
    name: Text
    city: Text
}

fn main() {
    let people = [Person { name: "Ada", city: "Rome" }, Person { name: "Bo", city: "Oslo" }, Person { name: "Cy", city: "Rome" }]
    var groups = emptyMap<Text, List<Text>>()
    var sizes = emptyMap<Text, Int>()
    for p in people {
        groups.getOr(p.city, []).push(p.name)
        sizes.getOr(p.city, 0) += 1
    }
    for city in groups.keys() { print(city + " " + intText(sizes[city]) + ": " + groups[city].join(", ")) }
}
```

This prints `Rome 2: Ada, Cy` and `Oslo 1: Bo`.

To change part of a value, name the part. The compiler then works in place. A part that another variable still holds is copied first, one time: a list or map as a whole, Bytes completely up to 256 KiB and page by page above that. A value whose variable nobody reads again moves on without a copy. So a function can take a value, change it and return it, as in `order = addItem(order, 9)` or `order = tryAddItem(order, 9)?`, and a variable can take a part, change it and put it back, as in `var row = grid[y]`, `row.push(5)`, `grid[y] = row`. [Some loops need the old value again](memory.md#when-a-value-is-copied) and copy it at every step.

`list.push(value)` and `list.withItem(i, value)` are also expressions that return the changed copy. The compiler reports `E213` when nothing uses that copy. The same goes for every line that does nothing, such as `count == 5` in place of `count = 5`, or `items.sorted()` without a variable for the sorted list. It reports `E208` for a change of a `let` binding, a parameter or a loop variable. Start with `var next = order` to change a parameter.

A variable that nothing reads does not compile either. The compiler reports `E501`, also when other lines still change it, such as `errors.push(line)` for a list that nobody prints or returns. Often the wrong name stands somewhere, or a step is missing. Names that start with an underscore are for values that nobody needs.

### Handling errors

What can fail for a reason outside of the program returns a `Result<T>`: a file, a connection, a number in a text. It is `Ok` with the value or `Err` with a text that says what is wrong.

```duoryn
record Settings {
    port: Int = 8080
    folder: Text = "data"
}

fn settings(path: Text) -> Result<Settings> uses files {
    let found = fromJson<Settings>(readText(path)?)?
    if found.port < 1 || found.port > 65535 { return Err("the port in " + path + " has to lie between 1 and 65535") }
    return Ok(found)
}

fn main() uses args, files, console {
    let found = settings(tryArg(0).getOr("settings.json"))?
    print(found.folder, found.port)
}
```

The sign `?` behind a `Result` takes the value and goes on. A failure ends the function, which returns it to its caller, so the function needs a `Result` as well. `main` and tests return nothing. There a failure ends the program with status 1 and tells the reason with the line of the `?`: `app.duo:13: no such file or folder: settings.json`. A `?` can stand anywhere in an expression, also several in one line. They work from left to right, and nothing behind the first failure happens.

| What to do with a `Result` | How |
| --- | --- |
| Pass a failure on | `let text = readText(path)?`, or `writeFile(path, text)?` on a line of its own |
| Take another value instead | `parseInt(text).getOr(0)`. The other value is worked out only when it is needed. |
| Treat both cases | `match parseInt(text) { Ok(n) { ... } Err(reason) { ... } }` |
| Only ask | `isOk()` and `isErr()` |
| Ignore a failure on purpose | `let _ = deleteFile(path)` |

A `Result` does not go unnoticed. `dbPut(path, key, text)` on a line of its own does not compile, because nothing would look at a failure. The compiler reports `E502`. The same goes for `let saved = dbPut(path, key, text)` when nothing looks at `saved` later. Names that start with an underscore are for values that nobody needs.

Use `return Ok(value)` and `return Err("message")` in a function of your own. Say in the message what was expected and what was found, since it is often all that somebody sees of a failure. Write `Err<Int>("message")` where nothing else tells the type. The reason is always a `Text`. When a caller has to tell several cases apart, return an [enum](#enums) such as `enum Outcome { Saved(id: Int) Taken(by: Text) Refused(reason: Text) }`.

An `Option<T>` says that a value can be missing without any failure, for example for a key that a store does not have. It works the same way: `getOr`, `isSome()`, `isNone()`, `match`, and `?` in a function that returns an `Option` itself. With `match` a missing value becomes a failure:

```duoryn
fn owner(store: Text, shop: Text) -> Result<Text> uses database {
    let name = match dbGet(store, "owner " + shop)? { Some(name) { name } None { return Err("nobody owns the shop " + shop) } }
    return Ok(name)
}

fn main() uses database, console { print(owner("shops.db", "tea house").getOr("unknown")) }
```

A mistake in the program itself stops it: an index outside of a list, a sum beyond 64 bits, a missing key in `map[key]`, a failed `assert`. The message has the form `prices.duo:12: list index 3 outside range, the list has 2 items`, followed by a line `called from shop.duo:40` for each of the last calls. A failed `assert(total == 20)` shows both values: `assertion failed: 19 == 20`. In a server only the current request ends that way.

A program that expects such a case uses the operation with `try` in front, which returns a `Result` with the same message: `items.tryGet(i)`, `data.tryByte(i)`, `data.trySlice(from, to)`, `tryAdd`, `trySub`, `tryMul`, `tryDiv`, `tryRem`, `tryArg(i)`, `tryBytes(n)`, `tryToInt(x)` and `tryText(data)`, which checks bytes from outside for UTF-8. Running out of memory always ends the process. See the [application tests](../tests/applications.duo).

## Contracts

- `retains 16B` puts an upper limit on the backing payload of returned bytes or text. For records and lists the bound counts eight bytes per logical field or element plus retained child payloads, including repetitions. The compiler refuses an unknown bound. Units are `B`, `KiB` and `MiB`. The [memory rules](memory.md) explain what counts.
- `retains packet <= 2B` inside a function requires proof that the binding needs at most two retained payload bytes at this point. Its original length and indexes stay valid for all proven future reads. An unproven limit produces `E304`. The [worked example](../examples/future.duo) shows how to check automatic reclamation.
- `peak 8MiB` caps tracked live runtime mappings while a function executes. Nested scopes can tighten the cap. See the [memory guide](memory.md) for exclusions.
- `noalloc` requires a compiler proof that execution avoids managed allocations. The checker conservatively rejects I/O, managed construction, potentially copying assignments and calls that may allocate. A record or an enum with only plain values that comes out of a list counts as construction when it is needed as a whole, such as in `f(items[0])`. Reading its fields does not, whether with `items[0].price`, in a loop over the items or behind `let item = items[0]`. Neither does `match items[0] { ... }`, its `name` or a comparison such as `items[0] == Token.End` with a variant without values.
- `uses none` rejects I/O. An omitted permission list allows console output for small programs. An explicit list replaces that default. The compiler checks indirect calls, including recursion.

| Permission | Allows |
| --- | --- |
| `console` | Writing to the terminal with `print`, `eprint` and `writeBytes`, and ending the process with `exitProgram` |
| `args` | The arguments of the program: `arg(0)` is the first one behind `--` |
| `input` | Reading standard input |
| `env` | Reading variables of the environment |
| `clock` | Reading the time and waiting |
| `random` | Random bytes from the system |
| `files` | [Files and folders](reference.md#files) |
| `database` | [The store](reference.md#the-store), a file with texts by key |
| `net` | The [HTTP server](reference.md#http-server) |
| `connect` | [Connections](reference.md#connections). Applications use `fetch` from `client`, `pgSelect` and `pgQuery` from `postgres`, or `mysqlSelect` and `mysqlQuery` from `mysql`, see [PostgreSQL](#postgresql), [MySQL and MariaDB](#mysql-and-mariadb) and [encrypted connections](#encrypted-connections). |
| `process` | [Other programs](#other-programs). A started program can do whatever the user of the process may do, so only trusted code should have this permission. |
| `workspace` | A range of numbers for compilers and other [tools](reference.md#tools-for-compilers), also shared by the workers of a pool |
| `executable` | Writing and starting executables. Only trusted code should have this permission. |

A test can also declare permissions, for example `test "configuration" uses files { ... }`. A permission declares the categories of operations a program may perform. It provides no OS isolation, path filtering or user approval. [Security](../SECURITY.md#what-the-language-promises) says what that means.

## Built-in operations

The [reference](reference.md) lists every operation with its types, its permission and its meaning. `duoryn guide NAME` prints the lines about one name, or the functions of a standard module. With another word, as in `duoryn guide schedules`, it prints the chapters of this guide that have it in their heading. `duoryn guide Text` lists all operations of a type. Many words of other languages work as well, such as `async`, `struct` or `import`, and `duoryn guide language` prints all of them. A call with other arguments gets the right form as an answer: `wrong arguments to split: got (Text, Int), write text.split(separator: Text) -> List<Text>`.

Method syntax places the receiver first. `data.take(8)` and `take(data, 8)` call the same operation.

## Parallel work

`items.parallelMap(work)` gives the results of a function for all items of a list, in their order, and uses every processor for it, up to 64:

```duoryn
fn words(page: Text) -> Int { return page.split(" ").len }

fn main() {
    match ["one two", "three", "a b c"].parallelMap(words) {
        Ok(counts) { print(toJson(counts)) }
        Err(reason) { print(reason) }
    }
}
```

The function has one parameter and is a name or stands behind `=>`, where it can use the variables around it. Its result may have any type, also a record, a list, a map or a Result, and comes back as a copy. Lists, records and variants in it can nest up to 1000 levels deep. Every processor gets a process with a copy of the program's memory, so a function sees all values that its item leads to and changes nothing outside. It can use no permission, neither files nor the network. The compiler checks this, also for the functions that it calls. The processes take items until none is left, a slow item holds up only its own process.

When the function fails for one item, the others stop and the reason names it: `item 3 of parallelMap failed: report.duo:12: division by zero`. The whole work may take 30 seconds. `items.parallelMap(work, 120000)` allows two minutes, and up to 86,400,000 ms are possible.

Starting the processes takes less than a millisecond, and more in a program with a lot of data in memory. So all items together should be work for several milliseconds. See [parallel.duo](../examples/parallel.duo).

## Files and names

`use prices` loads the module `prices`. The compiler looks for a module of its own such as `http`, then for `prices.duo` beside the file with this line, then in the folder of the entry file and last in `duoryn.toml`, as described in [local packages](#local-packages-and-the-library). A path leads to other folders: `use orders/api`, or `use ./api` and `use ../shared/money` from the folder of the file. Your own file `time.duo` needs `use ./time`, because the compiler has a module `time`. Files may load each other in a circle.

Each file has its own names. When only one of them declares `total`, every file that needs it writes `total(...)`. Two files may declare the same name. Write the module in front then:

```text
use orders/api
use users/api as people

fn total(cart: Cart) -> Int { return api.total(cart.items) + people.total(cart.guests) }
```

This works for functions, constants, records and enums: `orders.total(items)`, `orders.LIMIT`, `orders.Item { id: 1 }`, `orders.Status.Open`, and `items.map(orders.total)`.

- A name on its own means the declaration in the same file. Without one it means that of a module which the file loads, then the operation of the language, then the only other one in the program. When there are several, the compiler lists what to write.
- A function may have the name of an operation, and the first value of a call decides between the two. With a function `trim(order: Order)` of your own, `order.trim()` calls it and `text.trim()` stays the operation. When both can take the value, yours goes first, except inside the standard modules, and that of a [package](#local-packages-and-the-library) goes last. Only these names are fixed: `print`, `assert`, `len`, `bytes`, `withItem`, `Ok`, `Err`, `Some`, `None`, `emptyList`, `emptyMap`, `serveHttp`, `runEvery` and `parallelMap`.
- `use path as name` calls the module `name` in this file. A second module with the same file name needs this.
- `private` before `fn`, `const`, `record` or `enum` keeps a name to its file. The tests in the file still see it. `lint` finds a private function that nobody calls, and `doc` and `diff` leave private names out.
- A variable hides a module of the same name in its function, and a constant or an enum of the file hides one in the file. Where only a type can stand, as in `let first: orders.Item = ...`, the module is meant all the same.
- Fields, variants and the names of values in a variant never clash with other names.

## Local packages and the library

The compiler carries these modules. Load one with `use NAME`.

| Module | Contents |
| --- | --- |
| `http` | The records `Request`, `Response` and `Message`, `jsonResponse(status, text)`, and `serverState()` with the state of the server. `Response { body: text }` has the status 200 and the type `text/plain`. The body is `Bytes`, where a `Text` can stand as well. In a test `Request { path: "/orders" }` is a `GET` without a body. |
| `web` | `staticFile(root, request)` with validators, byte ranges and compression, `compressed(response)`, `negotiated(type)`, `queryValue(name)`, `formFields(text)`, `formValues(text, name)`, `formParts(request)` for a `List<FormPart>`, `urlEncode(text)`, `urlDecode(text)`, `escapeHtml(text)` for texts in a page, `lossyText(bytes)`, `cookie(name)`, `setCookie(name, value, seconds)`, `sendCookie(cookie)`, `headerList(name)`, `headerHas(name, word)`, `sameOrigin()`, `openSocket(request, tag)`, `httpDate(seconds)`, `mimeType(name)`, `publicPath(path)` |
| `https` | `useCertificate(chain, key)` before `serveHttp` lets a server answer `https` and `wss` requests itself, see [a server with https](#a-server-with-https) |
| `csv` | `csvRows(text, separator)`, `csvMaps(text, separator)`, `csvText(rows, separator)`, `csvLine(fields, separator)`. See [CSV files](#csv-files). |
| `unicode` | `plainLetters(text)` for a text without accents. Two words that differ only in capitals and accents have the same `plainLetters(text.lower())`, which is what a search needs. |
| `utf16` | Positions, lengths and order of texts as JavaScript, Java and editors count them: `utf16Length(text)`, `utf16Slice(text, from, to)`, `tryUtf16Slice(text, from, to)`, `utf16At(text, at)`, `utf16Position(text, place)`, `utf16Units(text)`, `utf16Text(units)` and `utf16Compare(a, b)`. `names.sortedBy(name => utf16Key(name))` sorts like JavaScript. |
| `json` | The type `Json` for [JSON](#json) whose form nobody knows before, `jsonAt(value, place)`, `jsonText`, `jsonInt`, `jsonFloat` and `jsonBool`. `toJson` and `fromJson` need no module. |
| `cron` | `parseCron(text)` and `nextRun(cron, zone, after)` tell when a cron expression comes up next. For work at such times see [schedules](#schedules). |
| `jobs` | Work in the background that survives a restart: `addJob(queue, job)`, `takeJob(queue)`, `finishJob(queue, job, outcome)` and more. See [background jobs](#background-jobs). |
| `pgjobs` | The same functions for jobs in a table of PostgreSQL, see [jobs in PostgreSQL](#jobs-in-postgresql). `Job` and `JobCounts` come from `jobrules`, which both modules load. |
| `time` | Dates in UTC and in the time zones of the system: `isoTime(millis)`, `parseTime(text)`, `moment(millis)`, `timeZone(name)`, `localTime(zone, millis)` and more. See [dates and time zones](#dates-and-time-zones). |
| `client` | `fetch(FetchRequest { url: url })`, `fetchRequest(method, url, body)`, `fetchAll(requests)` for several at the same time, `fetchedHeader(response, name)`. See [requests to other services](#requests-to-other-services). And `dial(host, port, name, end)` for other protocols |
| `postgres` | `postgresAt(url)`, `pgSelect<T>(db, sql, values)` for rows as records, `pgQuery(db, sql, values)`, `pgValue(rows, row, column)`, `pgQueryAll(db, statements)` with `pgStatement(sql, values)` and `pgRecords<T>(answer)` for several statements in one round trip, and `pgBegin(db)`, `pgSelectOn<T>(id, db, sql, values)`, `pgQueryOn(id, db, sql, values)`, `pgFinish(id, db)` for transactions. See [PostgreSQL](#postgresql). |
| `mysql` | `mysqlAt(url)`, `mysqlSelect<T>(db, sql, values)` for rows as records, `mysqlQuery(db, sql, values)`, `mysqlValue(rows, row, column)`, and `mysqlBegin(db)`, `mysqlSelectOn<T>(id, db, sql, values)`, `mysqlQueryOn(id, db, sql, values)`, `mysqlFinish(id, db)` for transactions, also for MariaDB. See [MySQL and MariaDB](#mysql-and-mariadb). |
| `redis` | `redisAt(url)`, `redisCommand(db, words)`, `redisAll(db, commands)`, `redisGet`, `redisSet` and more, see [Redis](#redis) |
| `proxy` | Let another server answer a request: `passOn(request, PassTo { server: "127.0.0.1:3000" })`, see [passing requests on](#passing-requests-on) |
| `udp` | Packets over UDP: `openUdp(host, port)`, `nextPacket(id, millis)`, `sendPacket(id, address, data)`, `packetPlace(address)`, see [UDP packets](#udp-packets) |
| `websocket` | A client: `connectSocket(SocketRequest { url: url })`, `nextMessage(socket, millis)`, `sendMessage(socket, text)`, see [WebSocket connections to others](#websocket-connections-to-others) |
| `mail` | `mailServer(url)` and `sendMail(server, message)`, see [sending mail](#sending-mail) |
| `s3` | `s3Put`, `s3Get`, `s3PutFile`, `s3GetFile`, `s3List`, `s3Link` and more for stores that speak the S3 protocol, see [files in an object store](#files-in-an-object-store) |
| `quantum` | [Keys and signatures](#keys-and-signatures) that withstand quantum computers too: `mlkemKey`, `mlkemWrap`, `mlkemOpen`, `mldsaKey`, `mldsaSign` and `mldsaSigned`, and the strongest level with `mlkem1024Key`, `mlkem1024Wrap`, `mlkem1024Open`, `mldsa87Key`, `mldsa87Sign` and `mldsa87Signed` |
| `crypto` | `passwordHash(password)`, `passwordMatches(password, stored)`, `passwordOutdated(stored)`, `sha256`, `hmacSha256`, `blake2b`, `argon2id`, `pbkdf2Sha256`, `sameSecret`, `hexText`, `fromHex`, `base64`, `base64Url`, `fromBase64`, `fromBase64Url`, `signToken`, `tokenPayload` and `verifyToken` for [signed tokens](#signed-tokens), and [keys and signatures](#keys-and-signatures) of every usual kind. `sha1` exists for old protocols only. |
| `compress` | `compress(encoding, bytes)` for `"gzip"` and `"br"`, `decompress(encoding, bytes, most)` for `"gzip"`, `"deflate"` and `"raw"`, where more than `most` bytes are an error, `compressStart`, `compressPart` and `compressEnd` for streams, `crc32`, `encodingFor(accept)` |
| `pattern` | Regular expressions in linear time: `pattern(text)`, `tryPattern(text)`, `matches(p, text)`, `firstMatch(p, text)`, `matchFrom(p, text, start)`, `allMatches(p, text)`, `replaceMatches(p, text, new)`, `splitMatches(p, text)`, `namedGroup(p, found, name)`, `patternQuote(text)`. See [text patterns](#text-patterns). |
| `process` | `Command { program: "git", arguments: ["status"] }`, `runCommand(command)` for the exit status, the output and the errors, and `outputOf(program, arguments)` for the output as text. `startCommand(command)` lets a program run beside this one, `statusOf(id)` and `stopCommand(id, millis)` look after it |
| `decimal` | Exact decimal numbers of any size, such as `let price: Decimal = 0.1`, with `+`, `-`, `*` and comparisons, `decimal(value)`, `dividedBy`, `rounded`, `decimalFixed`, `shares` and more. See [money and other exact numbers](#money-and-other-exact-numbers). |
| `math` | `exp`, `ln`, `log2`, `log10`, `pow`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `atan2` and `pi`, `clamp`, `mean`, `argmax`, `dot`, `relu`, `randomInt(low, high)`. The results are within one unit of the last digit of the exact value, those of `tan`, `asin`, `acos` and `atan2` within three. |

`staticFile` serves what its folder contains and follows symbolic links in it, as nginx does. Keep the folder out of reach for programs and people that you do not trust. A file goes to the client straight from the disk and takes no memory, so a slow download of 2 GB costs as little as a small page. `fileBytes(path)` does the same for a file of your own: `Response { contentType: "video/mp4", body: fileBytes(path)? }`.

### The HTTP server

The [server](../examples/server.duo) shows how to separate a handler from the listener. `listen(port)?` takes a port of this machine and returns its number, a free one for 0. `serveHttp(handler, workers)` then answers with a supervised pool of 1 to 65,536 workers. The handler is a function that takes a `Request` and returns a `Response`, its name or `request => ...` with variables of `main`. Inside of it, `requestQuery()` is the raw query without the question mark, `requestTarget()` the path and the query exactly as sent, and `requestHeader(name)` finds a header whatever the case of its letters. `responseHeader(name, value)` adds a header to the answer. It stops the request when HTTP does not allow the name or the value, and `tryResponseHeader` returns the reason instead, for a value that comes from outside. A Text value holds printable ASCII. A Bytes value may also hold tabs and bytes from 128 on, for headers in Latin-1. See [deployment limits](architecture.md#limits-and-deployment).

A server for other programs on the same machine needs no port. `listenOn("unix:/run/app/app.sock", 0)?` listens on a local socket, a file that nobody reaches over the network, and gives 0. `fetch` calls such a server with `gateway: "unix:/run/app/app.sock"` in its request, and nginx with `proxy_pass http://unix:/run/app/app.sock`. Only who may write to the file can connect. Its rights follow the umask, so usually this is its owner, and a folder of its own keeps everybody else out. The file stays when the server ends, and the next start replaces it. While another server still answers there, or when the file is no socket, `listenOn` gives an error. `requestAddress()` is empty for these clients.

### Requests that wait

There is no `async` and no `await`. A handler calls `fetch`, a database or `sleepMillis` like any other function, and while the call waits, the server answers other requests:

```duoryn
use client
use http

fn handle(_req: Request) -> Response uses net, connect, files, clock, random {
    // Two seconds of waiting here hold up nobody else.
    return match fetch(FetchRequest { url: "https://ai.example.com/answer" }) {
        Ok(answer) { Response { body: answer.body } }
        Err(reason) { Response { status: 502, body: reason } }
    }
}

fn main() uses net, connect, files, clock, random {
    listen(8080)?
    serveHttp(handle, 8)
}
```

`workers` says how many requests compute at the same time, so one for each processor is right. When a request begins to wait, another process stands in for its worker, and it leaves some seconds after it is no longer needed. Every request still has a process and a memory of its own: one that fails, or that takes too long, ends no other.

Up to 1,024 requests wait at the same time beside the workers, and later ones wait for their turn. `waitLimit(requests)` before `serveHttp` sets another number, up to a million, or 0 to have only the workers. A waiting request takes about 135 KiB of memory, and what its handler holds comes on top. It counts as waiting in `fetch` and `fetchAll`, in the modules for databases and other servers, while it waits for a lock, for `sleepMillis` and in `sendPart` for a slow reader. When no process is free any more and more than half of them wait for slow readers, the server cuts off the slowest one that has taken less than 64 KiB in two seconds. An answer whose length `startStream` has announced may take longer than the time limit of `serveHttp`, since that starts anew with each part, but then its reader has to make room as well. All requests together still open at most `db.connections` connections to a database. `serverState().waiting` and `metricsText()` tell how many wait.

A request that waits for something that another process of the same program does needs no process at all, see [answers that come later](#answers-that-come-later).

A request that computes for long gives up its place in the same way, so short ones still get through. The server notices it after about half a second at most, or after 50 milliseconds when others compute already. That also holds for `parallelMap` and for programs that `runProgram` starts. The processors do not get more by that: long calculations share them, and each one takes longer. So when more than eight of them compute for each processor, the next ones are given more time before another process stands in for them. On four processors the first 32 give up their place soon, the next four after 200 milliseconds, then after 0.8 and 3.2 seconds, and so on up to half of the time limit of `serveHttp`. Until then a short request can have to wait. These requests count towards `waitLimit` and appear in `serverState()` as waiting. At the limit they keep their worker, and with `waitLimit(0)` they always do. While a request computes, the time limit of `serveHttp` leaves out the time in which it had to wait for a processor, except with `waitLimit(0)`. So it does not fail because others compute too, but it can take longer than the limit, up to twenty times as long when the processors are very busy. All other waiting counts, also for a disk, for `parallelMap` or for a program. For calculations of many seconds, a job with `runEvery` is the better place.

### Answers that come later

A handler can leave its request open and end. Somebody else answers it by its number, for example one process that saves many changes with a single step of the disk:

```duoryn
use http

// The numbers of the requests that wait, one place for each.
const PLACES = 1000

fn handle(req: Request) -> Response uses net, workspace {
    for i in 0..PLACES {
        if sharedSwap(8 * i, 0, requestNumber()) { return answerLater(10) }
    }
    return Response { status: 503, body: "too many requests wait" }
}

fn answerAll() uses net, workspace {
    for i in 0..PLACES {
        let number = sharedInt(8 * i)
        if number != 0 {
            setSharedInt(8 * i, 0)
            let _ = answerRequest(number, Response { body: "done" }, [])
        }
    }
}

fn main() uses net, workspace {
    listen(8080)?
    shareMemory(8 * PLACES)?
    runEvery(10, answerAll)
    serveHttp(handle, 8)
}
```

`requestNumber()` names the request, `answerLater(seconds)` is what the handler returns, and `answerRequest(number, response, headers)` answers from any handler or function of `runEvery`. Until then the request holds no process and does not count towards `waitLimit`. When nobody answers within the seconds, the client gets 504, and a number that has its answer gives `false`. Headers of the handler do not count, so `answerRequest` takes all of them. `requestWaits(number)` tells whether the client is still there, so nobody works for one that has gone.

While the server stops, a function of `runEvery` ends its run and does not begin another. A request that is still open then can get its answer from this run or from another handler. When neither is left, the client gets 503 at once.

An answer whose end nobody knows yet goes out in parts. A function of `runEvery` starts it with `startAnswer(number, status, type, headers, length)`, where `None` stands for a length that nobody knows yet, sends with `sendAnswer(number, data)` and ends with `finishAnswer(number, true)`. One process can have thousands of them open, because `sendAnswer` never waits. It tells how many bytes the client has not taken yet, and `waitConnections` tells when there is room again:

```duoryn
use http

const NEXT = 0

fn handle(req: Request) -> Response uses net, workspace {
    if !sharedSwap(NEXT, 0, requestNumber()) { return Response { status: 503 } }
    return answerLater(10)
}

fn count() uses net, workspace, connect {
    let number = sharedInt(NEXT)
    if number == 0 { return }
    setSharedInt(NEXT, 0)
    if !startAnswer(number, 200, "text/plain", [], None) { return }
    for i in 0..100000 {
        var left = sendAnswer(number, (intText(i) + "\n").asBytes()).getOr(-1)
        while left > 0 {
            let _ = waitConnections([], [number], 1000)
            left = sendAnswer(number, bytes(0)).getOr(-1)
        }
        if left < 0 { return }
    }
    let _ = finishAnswer(number, true)
}

fn main() uses net, workspace, connect {
    listen(8080)?
    shareMemory(8)?
    runEvery(10, count)
    serveHttp(handle, 8)
}
```

Such an answer belongs to the process that has started it. When its function or its process ends before `finishAnswer`, the client sees that something is missing. Only an old client with HTTP/1.0 cannot tell, unless you have announced the length.

Give the number away as the last step before `answerLater`, for an answer waits until the handler has ended. Sending takes some microseconds for each answer, so when many are ready at once let several functions of `runEvery` share them.

### Limits of a server

Without a word from you, a server protects itself with limits that fit most programs. When yours needs others, say so in `main`, before `serveHttp`:

```duoryn
use http

fn handle(req: Request) -> Response { return Response { body: "hello" } }

fn main() uses net, console {
    // The load balancer in front keeps its connections for ten minutes.
    idleLimit(620)
    // Large uploads may come to their end when a new version is started.
    stopLimit(120)
    // The cookies of a login with many groups are long.
    headerLimit(65536)
    print(listen(8080)?)
    serveHttp(handle, 4)
}
```

| Function | Limit | Without it | Choose |
| --- | --- | --- | --- |
| `idleLimit(seconds)` | A client that stays connected between two requests | 75 seconds | 1 to 86,400 |
| `slowLimit(seconds)` | A client that sends no request, does not end its headers, or takes nothing of its answer | 10 seconds | 1 to 86,400 |
| `uploadLimit(seconds)` | A whole request with its body, and one second more for each 64 KiB | 60 seconds | 1 to 86,400 |
| `pingLimit(seconds)` | A quiet WebSocket client, before the server asks whether it is still there | 30 seconds | 1 to 3,600 |
| `keepLimit(seconds)` | A connection to another server that waits for the next request | 60 seconds | 1 to 86,400 |
| `stopLimit(seconds)` | Everything that still goes on after SIGTERM | 10 seconds | 1 to 86,400 |
| `headerLimit(bytes)` | The first line and all headers of a request | 16 KiB | 1 KiB to 1 MiB |
| `bodyLimit(bytes)` | The body of a request | 1 MiB | up to 1 GiB |
| `messageLimit(bytes)` | A message of a WebSocket client | 1 MiB | 125 bytes to 1 GiB |
| `connectionLimit(connections)` | Connections that are open at the same time | up to 57,312 | 16 to 900,000 |
| `waitLimit(requests)` | Requests that wait at the same time | 1,024 | 0 to 1,000,000 |
| `bufferLimit(bytes)` | What waits for all slow clients together | 64 MiB, or four times `bodyLimit` or `messageLimit` when that is more | from 1 MiB |

The time for one request is the third argument of `serveHttp`, in seconds. A value outside of these ranges ends the program at the start with a message such as `idleLimit expects 1 to 86400 seconds, found 0`. Larger limits also let one visitor use more of the server, so raise only what you need. A body and a message are in memory while they arrive, and for a moment twice when the handler gets them.

When a request or a message is too large, or a body too slow for `uploadLimit`, a line on standard error names the limit with its value, at most every five seconds for each kind: `a request was refused with 413, because its body is larger than bodyLimit(1048576)`. `serverState()` and `metricsText()` count the answers with 408, 413 and 431. A client that does not end its headers gets a 408 without a line, because programs that search the internet for open ports do that all day.

Some numbers stay fixed, each for a reason:

- **One place in eight** is not for WebSockets and joined connections. They stay for long, and without it nobody could load a page any more.
- **A quarter of the places** at most is for TLS handshakes that have not ended. Whoever opens thousands of them and says nothing would otherwise lock out everybody.
- **A TLS greeting** has at most 16 KiB. Those of browsers have up to about 2 KiB.
- **One value in memory** has at most 1 GiB, and so has a body or a message. A file that `fileBytes` sends can be larger.
- **1 MiB for the client of a message**: when the function that handles its message has sent it more than that, `sendSocket` waits until it has taken a part.

### Passing requests on

With the module `proxy`, a Duoryn server answers some paths itself and lets another server, in any language, answer the rest:

```duoryn
use http
use proxy

fn handle(req: Request) -> Response uses net, connect, files, clock, random, console {
    if req.path == "/health" { return Response { body: "ok" } }
    return match passOn(req, PassTo { server: "127.0.0.1:3000" }) {
        Ok(response) { response }
        Err(reason) {
            eprint(reason)
            Response { status: 502, body: "The application does not answer." }
        }
    }
}

fn main() uses net, connect, files, clock, random, console {
    listen(8080)?
    serveHttp(handle, 8)
}
```

`server` can also be a local socket such as `"unix:/run/app.sock"`. Headers, body and answer go through as they are. A long answer or an event stream reaches the visitor while it comes, and a WebSocket stays connected as long as both sides want. An event stream ends with the time limit of the handler, which `serveHttp(handle, 8, 86400)` sets to a day.

The other server gets the address of the visitor in `X-Forwarded-For`, the name that the visitor asked for in `Host` and `X-Forwarded-Host`, and `http` or `https` in `X-Forwarded-Proto`. What a visitor sends under these names is dropped, and so are `X-Forwarded-Port`, `X-Real-IP` and `Forwarded`. Only the host stays the choice of the visitor. The same holds for each line in `headers`, as in `PassTo { server: "127.0.0.1:3000", headers: ["X-Gate: " + secret] }`. With `forwarded: false` in `PassTo`, `passOn` writes none of these headers and lets through what came under their names, so the other server sees what it would see without this one. Anybody can send them, so it may only believe them when another proxy stands in front. The connection between the servers has no TLS, so both belong on one machine or into a network of your own. When the other server stops in the middle of an answer, the connection of the visitor ends too, so nobody takes half an answer for a whole one.

`Err` comes when the server cannot be reached, when its answer does not begin within `timeoutMillis` or an answer of up to 1 MiB pauses for longer, when that answer breaks the rules of HTTP or has more than 32 KiB of headers, and when the body of the request is larger than `bodyLimit`. None of the headers of a failed answer stays, so you can write one of your own. `notSent(reason)` tells whether the other server got nothing at all of the request, for example because it is just starting. Then you can call `passOn` again, also for a `POST`. After any other error it may have done the work already.

An open WebSocket holds no process and does not count towards `waitLimit`. Any worker that is free moves what has come. One that is quiet takes about 9 KiB with everything that the kernel keeps for it, and two descriptors, one for each side. A part of the descriptors stays free for ordinary requests, and further WebSockets get `Err`. With 65,536 descriptors, the most that a server uses without `connectionLimit`, about 25,000 fit. When one side does not take what the other has sent, nothing more is read from the other, and after 30 seconds, three times `slowLimit`, in which it has not even taken 4 KiB both connections end. When the server is asked to stop, they go on, so that both sides can say goodbye. Each ends when one side closes it or nobody has sent anything for three seconds, and at the latest with the server at the end of `stopLimit`.

An event stream holds a process while it is open, whether `passOn` or your own handler sends it. That is about 190 KiB with everything that the kernel keeps for it, and it counts towards `waitLimit`. No process stays free for others there. When all of them wait for five seconds, the server says so on standard error. So choose a `waitLimit` above the number of streams that you expect, and let the proxy in front of a public server limit the connections of each address, or one visitor can take them all.

What slow clients have not taken yet waits in the server, for all of them together up to 64 MiB, or four times the limit for bodies or messages when that is more. `bufferLimit(bytes)` before `serveHttp` changes that. Above it the client with the most bytes loses its connection, and the server says so on standard error. To many WebSocket clients, send with `sendSocket(id, text)` without a thought about slow ones, because it does not wait for them. When every message replaces the one before, such as prices or positions, leave it out for a client that is behind:

```duoryn
use http

fn publish(room: Text, state: Text) uses net {
    for id in sockets(room) {
        if socketBacklog(id) == 0 { sendSocket(id, state) }
    }
}

fn main() {}
```

`runEvery(millis, job)` before `serveHttp` starts a process beside the workers. It calls the function `job` at once and then every `millis` milliseconds, from 1 through 86,400,000. The function has no parameters and no result. It can be a name or `() => ...` with variables of `main`. Two runs of the same job never overlap: after a run that took longer than the pause the next one follows directly. A job may use whatever a handler may use apart from the request, such as the store, `addCounter`, outgoing connections and `sendSocket`. When it fails, the message on standard error names it, the workers go on, and its next run begins at least a second after the failed one began, so after a long run at once. On SIGTERM a waiting job ends at once, and a running one has ten seconds to finish. A `sleepMillis` in which it is then ends early, and a later one waits as usual. A pool takes up to 16 jobs.

A run that has called `wakeOn("mail")` is followed by the next one as soon as somebody calls `wake("mail")`, or after the pause at the latest. Call `wakeOn` before you look for work, and nothing falls between: a call during the run counts too. When several functions wait for the same name, one that sleeps gets the call. A run can wait for up to seven names. A long run asks `stopping()` whether the server has been asked to stop. `timeLimit(5000)` ends the process of a run that takes longer than five seconds. The supervisor says so on standard error and starts the function again.

For `use prices` without a file `prices.duo` the compiler checks `duoryn.toml` in the folder of the source file and in its parent. A local dependency path can point at a file or a directory containing `src/lib.duo`.

```toml
[dependencies]
prices = "../prices"
```

A package can compute and print, and nothing else. What it needs beyond that stands on its line, with the words behind [`uses`](#contracts):

```toml
[dependencies]
prices = { path = "../prices", uses = ["files", "clock"] }
```

A function of the package that the program needs and that reaches more is the error [E307](errors.md#e307-a-package-uses-more-than-it-may). So an update that suddenly wants to use the network does not compile until you allow it. The packages that a package loads itself get no more than it has. `duoryn add prices ../prices files clock` writes such a line.

When you write a package for others, somebody will need another limit, time or size than you do. Put each such number into a record with a default, so that nobody has to change your file:

```duoryn
/// How notices are cut. Every field can be left out.
record NoticeRules {
    words: Int = 20
    ending: Text = "..."
}

fn notice(text: Text, rules: NoticeRules) -> Text {
    let words = text.split(" ")
    if words.len <= rules.words { return text }
    return words.slice(0, rules.words).join(" ") + rules.ending
}

fn main() {
    print(notice("Your parcel is on its way", NoticeRules {}))
    print(notice("Your parcel is on its way", NoticeRules { words: 2 }))
}
```

The second line prints `Your parcel...`. The modules of the compiler do the same, such as `maxBytes` and `timeoutMillis` in a `FetchRequest`. The [limits of a server](#limits-of-a-server) belong to the program, so a package names those that it needs in its description and leaves the call to `main`.

Use a simple `[dependencies]` section with one line for each package. Each file is loaded once, and two packages may contain files of the same name. Your program may use names that a standard module has too: your code then means yours, and the standard modules keep their own. A package cannot take the place of anything that way. When a package and a standard module have the same name, the compiler asks which one you mean, as in `prices.total(...)`, and an operation of the language goes before a function of a package that takes the same values. Imports never download packages or run setup scripts.

Run `duoryn lock [FILE]` to save the source bytes of imported modules beside the entry file in `duoryn.lock`. The snapshot excludes the entry file and includes the transitive imports in load order. It may contain private source, so review it before sharing. Run `duoryn lock [FILE] --check` to verify the snapshot before a build. Build, run, test, simulate and profile also verify an existing lock. When a source differs, the message names the file. After reading an intended change, run `duoryn lock [FILE]` again. An application without a lock still builds. From a project root, `duoryn add webtext ../duoryn-packages/webtext` adds a local dependency, `duoryn tree [FILE] --json` shows resolved modules and `duoryn remove webtext` edits the manifest. Add `use webtext` in source to load it.

## Tests

```duoryn
fn save(folder: Text, name: Text, note: Text) -> Result<Bool> uses files {
    return writeFile(folder + "/" + name + ".txt", note)
}

test "a note can be read again" uses files {
    let folder = testFolder()
    save(folder, "a", "hello")?
    assert(readText(folder + "/a.txt")? == "hello")
}

fn main() uses files, console {
    print(save("/tmp", "note", "hello").isOk())
}
```

`duoryn test notes.duo` runs all tests of a program. `duoryn test notes.duo invoice` runs only those with this text in their name. A test names its permissions like a function. Each one runs in a process of its own for up to 30 seconds. It passes when its body ends, also with a `return`. A failed `assert`, a `?` with a failure and `exitProgram`, even with 0, fail it. Empty suites fail unless `--allow-empty` is explicit.

`testFolder()` makes a new empty folder for the running test, another one at each call. The folders stand in `TMPDIR` or `/tmp` and disappear with everything in them when the test has ended, also after a failure.

A test can also put something in the place of the clock, the random numbers, the arguments and the environment, so that it gives the same result every day and does not have to wait:

```duoryn
fn ticket(prefix: Text) -> Result<Text> uses clock, random {
    let data = randomBytes(4)?
    sleepMillis(60000)
    return Ok(prefix + intText(unixMillis()) + "-" + intText(data.len))
}

fn port() -> Int uses env { return parseInt(environment("PORT").getOr("")).getOr(8080) }

test "a ticket names its minute" uses clock, random, env {
    testClock(1700000000000)
    testRandom(1)
    assert(ticket("T")? == "T1700000060000-4")
    testEnvironment(["PORT=9000"])
    assert(port() == 9000)
}

fn main() uses console, clock, random { print(ticket("T").getOr("")) }
```

This holds for everything that the test calls, also in the standard modules, and for the workers of a server that it starts. The next test has the real ones again. The code under test knows nothing of it, and a program that is not a test does not get slower by it. Waiting for a connection takes real time and puts the clock forward when nothing has come.

### Tests with a server

`testServer(handler)` starts your handler beside the test and gives its address. The requests go over a real connection, so the test sees what a client sees:

```duoryn
use http
use client

fn answer(request: Request) -> Response {
    if request.path == "/health" { return Response { body: "well" } }
    return Response { status: 404, body: "nothing here" }
}

test "the server is well" uses net, connect, files, clock, random {
    let server = testServer(answer)
    assert(fetch(FetchRequest { url: server + "/health" })?.body == "well".asBytes())
    assert(fetch(FetchRequest { url: server + "/other" })?.status == 404)
}

fn main() uses net, console {
    print(listen(8080)?)
    serveHttp(answer, 4)
}
```

It can also stand in for a service of somebody else: write a small handler that answers like it, and give its address to the code under test. A test may start several servers. Each has a free port and two workers, and the clock of the test holds for them too. Settings such as `bodyLimit` belong in front of `testServer`, like in front of `serveHttp`. After `useCertificate` the address starts with `https://localhost`. When the test ends, its servers end before its folder disappears.

### Tests with random values

A test can have parameters. Then it says something that holds for all values, and `duoryn test` runs it 100 times with different ones:

```duoryn
fn pages(rows: Int, size: Int) -> Int { return rows / size }

test "every row has a page" (rows: Int) {
    if rows < 0 { return }
    assert(pages(rows, 25) * 25 >= rows)
}

fn main() {}
```

This program is wrong, and the test says so with the simplest value that shows it:

```text
rows = 1
notes.duo:5: assertion failed
FAIL every row has a page
0 passed, 1 failed
```

A parameter can have every type with a [JSON form](#json): numbers, texts, lists, maps, options, and your own records and enums. The values begin small and get larger. Among them are what programs like to forget: 0, the smallest and the largest Int, empty lists, and texts with quotes, ends of lines and signs of several bytes. When a run fails, the compiler tries simpler values for up to 5 seconds, shows the simplest ones that fail in the same way, and then the messages of this run. Runs before that write nothing.

The values are the same each time, so a failure comes again. `--seed 7` takes others, and `--runs 10000` more of them. All runs of a test together may take 30 seconds. A `return` leaves out values that the test does not mean.

## Using tools from an editor or AI agent

`duoryn lsp` is a language server for every editor that knows the Language Server Protocol. It talks over standard input and output and needs no settings. Child processes compile the texts of the open documents, also those that nobody has saved, so neither an error nor a fault of the compiler ends the server. The program in the editor never runs. The server exists in the Linux edition.

| Request | Answer |
| --- | --- |
| Diagnostics | Every error of the program at once, also in files that are not open. Findings of `lint` are warnings. |
| Completion | What fits the value in front of the dot, variables, variants, fields of a literal, modules, and the public names of modules that are not loaded yet, which bring their line with `use` |
| Hover, signature help | The declaration with its type and comment, and for an operation of the language its lines from the [reference](reference.md) |
| Definition, references, highlights | Across all files of the program, by meaning and not by spelling |
| Rename | Every use of a declaration. The server checks the changed program first and refuses a name that breaks it or that has another meaning at one of the places. `main` keeps its name. |
| Document symbols, formatting | The declarations of a file with their fields and variants, and the text as `duoryn fmt` writes it |

The server finds the program of a module by itself: an open document or a file in the same folder that loads it, or `main.duo` in its folder or above. A module without a program is checked alone. The compiler steps over an error to answer a question behind it, so hover and completion also work while a line is half written.

VS Code needs the extension in [editors/vscode](../editors/vscode/README.md), which adds colours and commands to run a program and its tests. Each [release](https://github.com/duoryn/duoryn/releases) has it as a file, and `python3 editors/vscode/package.py build` makes the same one from the sources:

```sh
code --install-extension duoryn-0.19.0.vsix
```

In Neovim 0.11 and later these lines are enough:

```lua
vim.filetype.add({ extension = { duo = "duoryn" } })
vim.lsp.config("duoryn", { cmd = { "duoryn", "lsp" }, filetypes = { "duoryn" }, root_markers = { "duoryn.toml", ".git" } })
vim.lsp.enable("duoryn")
```

Helix reads the same from `languages.toml`:

```toml
[language-server.duoryn]
command = "duoryn"
args = ["lsp"]

[[language]]
name = "duoryn"
scope = "source.duoryn"
file-types = ["duo"]
comment-token = "//"
indent = { tab-width = 4, unit = "    " }
language-servers = ["duoryn"]
```

`duoryn check program.duo --all` prints every error of a program at once, with `--json` one line for each. A statement with an error hides no error elsewhere, neither in the rest of its function nor in its own blocks. What only follows from an error stays silent, such as every use of a variable whose value is wrong. While a module is missing, unknown names stay silent, because they may come from there. Without `--all`, `check` stops at the first error and prints a single answer.

`duoryn check program.duo --fix` writes the missing permissions into the headers of all functions that need them, through every call and in every file of the program, and says which ones. It does so when the program has no other error. So write the code first and let the compiler complete `uses`. The files of a package stay as they are, and what a package may use is still your decision in `duoryn.toml`.

`duoryn --help` lists all commands, and `duoryn check --help` explains the words of one of them.

`lint FILE [--json]` finds the same errors as `check`, and also private functions that nothing calls and unused variables in generic functions that no code uses yet. `doc FILE --json` lists the public functions of a file with their parameters, results, permissions and every record and enum in them, as other programs need them. Use `build FILE --symbols` to add function names for `perf` and `gdb`. Use `profile FILE --json` to execute a program and record `elapsed_ns` and memory counters on standard error. Elapsed time includes application I/O and excludes compilation.

Use `check --json` and `explain --json` for structured output. On failure the error includes a stable code, file, one-based line and column in characters, and a message. [Errors of the compiler](errors.md) explains every code, and `duoryn guide E204` prints the chapter about one. The message names the Duoryn way for many names and forms from other languages, such as `unknown function: println, Duoryn has print`, and asks `did you mean total?` for a misspelled name. On success the compiler reports each concrete function, permissions, possible allocations, retention bounds and completion events. A null bound means the analysis could not establish a finite limit. Diagnostic locations refer to the corresponding source file. The completion-event report is limited to 1,470 events per compilation.

`explain --memory --json` adds per-binding future reads, field names, retained byte counts and fallback reasons. Negative positions measure distance from the end of a buffer. `simulate --json` runs the program and sends allocation statistics to standard error. The [memory guide](memory.md) defines the fields.

`diff` compares record layouts, function signatures, generic declarations, concrete contracts, effects and byte limits. Inspect `explain --json` for call-specific inference. Changes to control flow or the implementation of an algorithm can preserve all these contracts. Run tests as well as checking the diff.


### Vector products

Import `use math` for `dot(left, right)` on equal-length `List<Float>` values.
The compiler uses the allocation-free `packedDot` operation. For a packed model
file, `dot32(left, right)` accepts equal-length byte buffers containing
little-endian IEEE binary32 elements. `dot32At(matrix, byteOffset, query)`
reads one query-length row starting at a byte offset. The offset can be
unaligned. The query length must be divisible by four and the complete row
must lie in the matrix. Validate untrusted shapes before calling these
operations. Invalid ranges or unequal lengths trap.

Each input is widened to binary64 before multiplication. `dot` and
`packedDot` add the products from left to right, starting at positive zero.
The `dot32` operations keep eight sums side by side, each of every eighth
product, because a processor can add those at the same time. At the end the
sums 0, 2, 4 and 6 are added, then 1, 3, 5 and 7, then both, and then the
products behind the last whole eight from left to right. The result is the
same on every machine. Empty vectors return zero.
Contiguous rows require no scratch buffer. A fragmented byte range can
require temporary storage proportional to the row length. These operations
perform arithmetic only. They do not normalize vectors or reject nonfinite
data.

`dot32Rows(matrix, query)` takes a row-major binary32 matrix and a nonempty
binary32 query. It returns a `List<Float>` in row order. The query defines
the row width. Partial rows, incomplete floats and more than 16,777,216
rows trap. Empty matrices produce empty lists. Allow eight bytes per result
plus metadata. Fragmented input may require a contiguous copy. Use
`dot32At` to bound scratch space when working with individual rows.
`dot32Shared(at, query)` does the same for a row in shared memory, where it
stands.

`dot8(left, right)`, `dot8At(matrix, byteOffset, query)` and
`dot8Shared(at, query)` take each byte as a whole number from -128 to 127, so
255 stands for -1. The sum is an exact `Int`. To keep a vector of floats this
way, divide its numbers by a scale of its own, such as the greatest of them
divided by 127, and multiply the sum with both scales.

## Money and other exact numbers

A `Float` holds most decimal fractions only nearly: `0.1 + 0.2` is not `0.3`. The module `decimal` has the type `Decimal`, which is always exact:

```duoryn
use decimal

fn main() {
    let a: Decimal = 0.1
    let b: Decimal = 0.2
    print(a + b)
}
```

This prints 0.3. A number in the source is a `Decimal` wherever one is expected, with exactly the digits that stand there. `+`, `-`, `*`, `==`, `!=`, `<`, `<=`, `>` and `>=` work between two of them, and a number or an `Int` can stand on both sides:

```duoryn
use decimal

const TAX: Decimal = 0.0825

record Item { name: Text, price: Decimal, count: Int = 1 }

fn total(items: List<Item>) -> Decimal {
    let net = items.sum(item => item.price * item.count)
    if net > 1000 { return net * 0.95 }
    return net
}

fn main() {
    let net = total([Item { name: "tea", price: 19.99, count: 3 }, Item { name: "cup", price: 5 }])
    let gross = (net * (1 + TAX)).rounded(2, Rounding.HalfEven)
    print("to pay:", gross)
    let parts = shares(100, [1, 1, 1], 2)
    print(parts[0], parts[1], parts[2])
}
```

This prints `to pay: 70.33` and `33.34 33.33 33.33`.

- **Say the type once.** `let price: Decimal = 5` is exact, `let price = 0.1` is a `Float`. A parameter, a field, a list such as `List<Decimal>` or the other side of an operator says it as well.
- **An `Int` becomes a `Decimal` by itself** wherever one is expected, because each `Int` fits exactly: `price * count`, `let total: Decimal = count` or `half(count)`.
- **A `Float` in a variable is not changed silently,** because it may carry an error already. Write `price * decimalOfFloat(x)?`.
- **`decimal(value)` reads what comes from outside.** With a `Text` or a `Float` it gives a `Result`, because they may be no number, so write `decimal(text)?`. With an `Int` or a number in the source nothing can fail, and it is the `Decimal` itself.
- **There is no `/` and no `%`**, because a quotient mostly needs rounding, and how is your decision: `total.dividedBy(3, 2, Rounding.HalfUp)`. The rest is `a.remainder(b)`. So `1 / 3 * price` with two `Int` variables is an error too, since `/` between them drops the fraction.
- **`print` shows a `Decimal`.** In a text, write `"Total: " + price.decimalText()`.

| Function | Meaning |
| --- | --- |
| `decimal(value)` | Reads a Text such as `12.50`, `-3` or `1.5e-7`, with up to 10,000 digits on each side of the point. Anything else is an error, also `1,5`. An Int or a Float works too, a Float as in `decimalOfFloat`. The result is a `Result`, but for an Int or a number in the source the `Decimal` itself. |
| `decimalOf(n)`, `a.decimalInt()` | From an Int and back. A fraction or a number that is too large is an error. |
| `decimalOfFloat(x)` | From a Float, with the digits that `print` shows. `0.1` becomes exactly 0.1. Infinity is an error. Convert before you calculate, since `0.1 + 0.2` as a Float already has its error. |
| `a.decimalText()` | All digits, without zeros at the end: `12.5` |
| `a.decimalFixed(places, rounding)` | With exactly so many digits behind the point: `12.50` |
| `a + b`, `a - b`, `a * b`, `-a`, `list.sum(x => x)` | Exact. As functions they are `plus`, `minus`, `times`, `negated` and `decimalSum(list)`. |
| `a.raised(n)` | The exact power for `n` from 0. It has up to `n` times as many digits, so round it. |
| `a.dividedBy(b, places, rounding)`, `a.squareRoot(places, rounding)` | The exact result rounded once |
| `a.remainder(b)` | What is left after the whole part of `a / b`, with the sign of `a` like `%` |
| `a.rounded(places, rounding)` | To so many digits behind the point. With `-3` it is a multiple of 1000. |
| `a < b`, `a == b`, `a.compared(b)` | By the value: `1.5` and `1.50` are the same number. `compared` gives -1, 0 or 1. |
| `prices.sorted()`, `items.sortedBy(item => item.price)` | In the order of the numbers. `item => -item.price` begins with the largest. |
| `amount.shares(weights, places)` | Shares an amount by weights, so that the parts add up to it exactly |

You always say how to round, because the rule often comes from a contract or a law: `HalfEven`, which banks often use, `HalfUp`, which many invoices use, `HalfDown`, `Up` away from zero, `Down` towards zero, `Ceiling` to the larger and `Floor` to the smaller number. `Decimal {}` is zero.

In JSON a `Decimal` is a number with all its digits, such as `{"price":19.99}`. `fromJson` reads it exactly, also from a text such as `"19.99"`. Many other programs read a JSON number as a binary fraction and lose digits behind the fifteenth. Give them `a.decimalText()` in a field of the type `Text`. In PostgreSQL the type for amounts is `numeric`: read it as a `Text` with `select price::text`, and send `a.decimalText()`.

A number in the source costs nothing at run time, a sum of two amounts takes about 50 nanoseconds, a product 55, one with rounding 80, a comparison less than 10. The time for a product or a quotient of long numbers grows with the square of their digits: 12 milliseconds for two numbers with 20,000 digits each.

## Dates and time zones

A moment is a number of milliseconds since 1970, as `unixMillis()` returns it. The module `time` turns it into a date, in UTC or in a time zone, and back:

```duoryn
use time

const BERLIN: Result<Zone> uses files = timeZone("Europe/Berlin")

// Tomorrow at nine in the morning for somebody in Berlin.
fn tomorrow(now: Int) -> Result<Int> uses files {
    let berlin = BERLIN?
    let day = localMoment(berlin, addLocalDays(berlin, now, 1))
    return localMillis(berlin, Moment { year: day.year, month: day.month, day: day.day, hour: 9 })
}

fn main() uses files, clock, console { print(isoTime(tomorrow(unixMillis())?)) }
```

| Function | Result |
| --- | --- |
| `isoTime(millis)`, `isoDate(millis)` | `2026-12-22T16:34:05.120Z` and `2026-12-22` |
| `parseTime(text)` | The moment of such a text, also with an offset such as `+01:00`. A date alone means midnight in UTC. |
| `moment(millis)`, `momentMillis(moment)` | A `Moment` with `year`, `month`, `day`, `hour`, `minute`, `second` and `milli` in UTC, and back |
| `weekday(millis)`, `daysInMonth(year, month)` | 0 for Sunday through 6 for Saturday, and 28 through 31 |
| `addMonths(millis, n)` | The same time some months later, on the last day of a month that is too short |
| `timeZone(name)` | A `Zone` such as `Europe/Berlin` |
| `localTime(zone, millis)` | `2026-07-01T14:00:00.000+02:00` |
| `localMoment(zone, millis)`, `localMillis(zone, moment)` | What the clocks there show, and back |
| `addLocalDays(zone, millis, n)`, `addLocalMonths(zone, millis, n)` | The same local time on another day |
| `zoneOffset(zone, millis)` | How far the clocks are ahead of UTC, in milliseconds. `isoDate` and `weekday` of `millis + zoneOffset(zone, millis)` tell the local day. |
| `zoneChange(zone, millis)` | The next moment at which the clocks are set, as an `Option<Int>` |

- When clocks are set back, an hour occurs twice. `localMillis` takes the first of the two.
- When clocks are set forward, an hour is left out. A time in it counts as on a clock that nobody has set: 02:30 is the moment that others call 03:30.
- A local day has 23, 24 or 25 hours. Use `addLocalDays` for appointments, and `millis + 86400000` for a duration of 24 hours.

The zones come from `/usr/share/zoneinfo`, the package `tzdata`, which small images for containers often lack. `UTC` needs no files, and `readZone(name, bytes)` takes the bytes of such a file from elsewhere. A zone keeps what it has read, so start a program again after an update of `tzdata`. All dates lie in the years 1 through 9999.

## CSV files

```duoryn
use csv

record Product {
    name: Text
    price: Float
}

fn products(text: Text) -> Result<List<Product>> {
    let rows = csvMaps(text, ",")?
    var found = emptyList<Product>()
    for row in rows {
        found.push(Product { name: row.getOr("name", ""), price: parseFloat(row.getOr("price", ""))? })
    }
    return Ok(found)
}

fn priceList(items: List<Product>) -> Text {
    return csvText([["name", "price"]] + items.map(item => [item.name, item.price.fixed(2)]), ",")
}

fn main() { print(priceList(products("name,price\n\"Tea, green\",2.5\nBread,4.25\n")?)) }
```

`csvRows(text, separator)` returns each row as a list of fields. `csvMaps(text, separator)` takes the names of the columns from the first row and returns the others as maps. The separator is one character: `","` for most files, `";"` for those of spreadsheets in many countries, `"\t"` for tabs.

Both read what RFC 4180 describes. A field in quotes can hold separators, line ends and, doubled, quotes. A line ends with a line feed, a carriage return or both. Empty lines and a byte order mark at the start are left out. An error names its line, for example `line 7: a quote is never closed` or `line 7: expected 4 fields, found 3`. Only `csvMaps` insists on equal rows, so check `row.len` when you use `csvRows`. Reading takes about 0.1 µs for each field, whatever the text looks like.

`csvText(rows, separator)` writes rows and `csvLine(fields, separator)` a single one, for a long answer in parts. Only fields that need quotes get them, and every line ends with `\r\n`, as the RFC wants it. Two hints for files that people open in a spreadsheet: Excel recognizes UTF-8 when the text starts with `"\ufeff"`. And a field that starts with `=`, `+`, `-` or `@` runs as a formula there, with or without quotes, so put a `'` in front of it when the text comes from strangers.

## Text patterns

```duoryn
use pattern

const ENTRY: Pattern = pattern("^(?<day>\\d{4}-\\d\\d-\\d\\d) (?<level>\\w+): (.*)$")

fn main() {
    let text = "2026-12-23 error: disk full, 3 of 4 tries failed"
    match firstMatch(ENTRY, text) {
        Some(found) { print(namedGroup(ENTRY, found, "level") + " on " + namedGroup(ENTRY, found, "day") + ": " + found.groups[3]) }
        None { print("another kind of line") }
    }
    print(allMatches(pattern("\\d+"), text).map(found => found.groups[0]).join(" "))
    print(replaceMatches(pattern("(\\d+) of (\\d+)"), text, "$1/$2"))
}
```

The module `pattern` offers these functions. A backslash is written twice in a text of the program.

| Function | Result |
| --- | --- |
| `pattern(text)` | A pattern that stands in the program. A mistake in it stops the program. A `pattern("...")` inside of a function is prepared once, not at every call. |
| `tryPattern(text)` | A pattern from outside, such as a search field. The error names the place: `wrong pattern at position 2: a set without an end` |
| `matches(p, text)` | Whether the pattern matches somewhere. With `^` in front and `$` at the end it has to match the whole text. |
| `firstMatch(p, text)`, `matchFrom(p, text, start)` | The first match, in the whole text or from this byte on, as an `Option<PatternMatch>`. Its `start` and `end` are positions of bytes, as in `text.slice`. `groups[0]` is the matched text and `groups[1]` that of the first pair of parentheses. A group without a part in the match is empty. |
| `allMatches(p, text)` | All matches from left to right, without overlaps |
| `namedGroup(p, found, name)` | The text of the group `(?<name>...)` |
| `replaceMatches(p, text, new)` | The text with every match replaced. `$1` or `$<name>` in the new text stands for a group, `$&` for the match and `$$` for a dollar sign. |
| `splitMatches(p, text)` | The parts between the matches |
| `patternQuote(text)` | A text from outside for use inside of a pattern, where it stands for nothing but itself |

| Sign | Meaning |
| --- | --- |
| `.` | Any character except for a line end |
| `[abc]`, `[a-z]`, `[^0-9]` | One character of this set, of this range, or any other than these |
| `\\d`, `\\w`, `\\s` | A digit `0-9`, a character of a word `A-Za-z0-9_`, white space in all of Unicode. `\\D`, `\\W` and `\\S` stand for all others. They work inside of `[ ]` too. |
| `\\n`, `\\t`, `\\r`, `\\x41`, `\\u00e4`, `\\u{1F600}` | This character. A backslash in front of any other sign takes its meaning away: `\\.` |
| `x*`, `x+`, `x?`, `x{3}`, `x{2,}`, `x{2,5}` | Repeated as often as possible: any number of times, at least once, at most once, 3 times, at least 2 times, 2 to 5 times. With another `?` behind it, such as `x*?`, as rarely as possible. |
| `a\|b` | `a`, or else `b`. The first one that leads to a match counts, not the longest. |
| `(x)`, `(?<name>x)`, `(?:x)` | A group, a group with a name, and parentheses that only hold something together |
| `^`, `$` | The start and the end of the text |
| `\\b`, `\\B` | The edge of a word, and any other place |
| `(?i)`, `(?m)`, `(?s)` | At the start of a pattern, also together as `(?im)`: capital and small letters of ASCII are the same, `^` and `$` also match at every line, `.` also matches a line end |

The time of a search grows with the length of the text and never faster, whatever the pattern is. That holds for `allMatches`, `replaceMatches` and `splitMatches` too. So a pattern and a text from strangers cannot stop a server. The price is that a pattern cannot look ahead or behind with `(?=x)` or `(?<=x)`, nor repeat what a group has found with `\\1`. Search with two patterns, or check the character next to the match in the program.

Common patterns turn into a table that needs a few steps for each character, and the preparation takes 10 to 100 µs. So prepare a pattern once and use it often. A pattern has at most 10,000 steps, where a repetition such as `x{500}` counts 500 times.

## Calls from JavaScript

A page, a worker at the edge of a network or a program on a server can call functions that are written in Duoryn. Write them in a file without `fn main()`:

```duoryn
record Order {
    cents: List<Int>
    percent: Int = 19
}

record Total { net: Int, tax: Int }

fn total(order: Order) -> Result<Total> {
    var net = 0
    for amount in order.cents { net += amount }
    if net < 0 { return Err("an order cannot be negative") }
    return Ok(Total { net: net, tax: net * order.percent / 100 })
}
```

The [portable edition](../portable/README.md) builds the library:

```sh
node duoryn.mjs build prices.duo --library -o prices.js
```

This writes `prices.wasm` with the functions, `prices.js` that calls them and `prices.d.ts` with their types for TypeScript. They need nothing else, neither Duoryn nor a package. `load` takes the WebAssembly module, which every environment gets in its own way:

```js
import load from "./prices.js";

// Node.js, Bun and Deno
const prices = load(await WebAssembly.compile(await readFile("prices.wasm")));
// In a browser
const prices = load(await WebAssembly.compileStreaming(fetch("prices.wasm")));
// Cloudflare Workers, with import module from "./prices.wasm"
const prices = load(module);

prices.total({ cents: [1250, 399] }); // { net: 1649, tax: 313 }
```

- **Which functions.** All functions of the file itself that are not `private`. The file can use modules, and `use` alone does not offer their functions. Parameters and results have a type with a [JSON form](#json). For `Bytes` use a Text such as `base64(data)`.
- **Values.** They arrive as JSON describes them: a record is an object, a list an array, `None` is `null`, and an enum a text or an object. A field with a default value and an `Option` may be missing. TypeScript finds a wrong value while you write, and Duoryn checks each one again when the call arrives.
- **Large numbers.** A number of JavaScript holds an Int exactly up to 2^53 and a `Decimal` with up to 15 digits. A result that it would round is a `RangeError` instead. Let such values travel as Text. A parameter of the type `Decimal` also takes a string such as `"19.99"`.
- **Errors.** An `Err` becomes a `DuorynError` with the reason as its message. When a function stops because of a mistake, such as an index outside of a list, the error has the file and the line, and its field `failed` is true. The next call works as usual.
- **Time and memory.** A call blocks until its result is there. A small one takes about 10 microseconds. The memory stays with the library for the next call, about 13 MB for each `load`, unless a call needed more than 64 MB.
- **Cryptography.** Digests, `encryptBytes`, `decryptBytes` and the module `quantum` work in a browser too, so a page can agree on a key with your server that also withstands quantum computers. An `mlkem1024Wrap` or an `mldsa87Sign` takes about 10 to 20 milliseconds there, and 64 KiB about 15. Signatures with elliptic curves and RSA need Linux.
- **Permissions.** The console, the clock and random numbers work, and `print` writes to `console.log`. Files, the network and other programs need Linux, and a function that uses them fails when somebody calls it.

`duoryn doc FILE --json` describes the same functions and all types in them for other tools.

## Other programs

```duoryn
use process
use web

fn commitOf(folder: Text) -> Result<Text> uses process {
    let done = runCommand(Command { program: "git", arguments: ["rev-parse", "HEAD"], folder: folder, timeoutMillis: 5000 })?
    if done.status != 0 { return Err("git ended with status " + intText(done.status) + ": " + lossyText(done.errors)) }
    return Ok(tryText(done.output)?.trim())
}

fn main() uses process, console { print("Linux", outputOf("uname", ["-r"])?) }
```

No shell takes part. Every argument arrives as it is, so quotes, `$`, `;` and `*` have no meaning and a value cannot become a second command. A value from outside can still look like an option of the program. Put `"--"` in front of it when the program knows that sign.

A program gets 30 seconds and 16 MiB for each of its two outputs. A `Command` can set `input`, `folder`, `variables`, `timeoutMillis` and `maxBytes`, and only its `program` is needed. The variables come on top of those of your program. With `onlyVariables: true` there are no others, so a program that you do not trust learns nothing from them. `command(program, arguments)` is the short form. At a limit the program ends together with the programs that it has started, and the result is an error. It also ends when the Duoryn process ends. In a server a handler that waits for a program occupies its worker, and the deadline of the handler applies. Longer work belongs into a job of `runEvery`.

## Requests to other services

```duoryn
use client

fn offers(shops: List<Text>, item: Text) -> List<Text> uses connect, files, clock, random {
    let requests = shops.map(shop => FetchRequest { url: shop + "/items/" + item, timeoutMillis: 800 })
    var found = emptyList<Text>()
    for answer in fetchAll(requests) {
        match answer {
            Ok(response) { if response.status == 200 { found.push(response.body.asText()) } }
            Err(_reason) {}
        }
    }
    return found
}

fn main() uses connect, files, clock, random, console {
    for text in offers(["http://127.0.0.1:9001", "http://127.0.0.1:9002"], "tea") { print(text) }
}
```

`fetch(request)` sends one request and returns the whole answer as a `Result`. Any status is an `Ok`. `fetchAll(requests)` sends several at the same time, so three calls of 50 ms take about 50 ms. The results stand in the order of the requests. Each one is a `Result` of its own, and a slow or broken server does not touch the answers of the others. Name lookup, connection, TLS handshake and large bodies all go on side by side. Up to 32 requests of one call are under way at once, and the next one starts as soon as another is done. `fetchAllWith(requests, 200)` sets another number.

A `FetchRequest` needs a `url`. The other fields are `method`, `"GET"` if you leave it out, `headers` with entries such as `"Accept: text/plain"`, `body`, `timeoutMillis`, `maxBytes` for the answer, 8 MiB unless you choose another limit, `gateway` and `roots`. `fetchRequest(method, url, body)` is the short form for a request with a body. The time limit covers everything from the start of this request to the last byte of its answer, ten seconds unless you choose another one.

Connections stay open for later requests to the same server, in every worker. A server may close such a connection just when it is used again. `GET`, `HEAD`, `PUT`, `DELETE` and `OPTIONS` then go out a second time. For the others the result is `connection closed before the response`, since nobody knows whether the server has seen the request.

`fetch` does not follow redirects. A status such as 302 comes back as it is, and `fetchedHeader(response, "Location")` has the new address, which you check before you go there. A request names itself `User-Agent: Duoryn`. An entry `"User-Agent: shop/2"` in `headers` replaces that, and `"Host: name"` replaces the host of the address. `Content-Length`, `Connection` and other headers about the connection itself belong to `fetch`, which refuses them.

A reason says what has happened, at which step, and with which server:

```text
timed out after 800 ms without a response: shop.internal:443
timed out after 800 ms in the TLS handshake: shop.internal:443
connection refused: 127.0.0.1:9001
name server 10.0.0.2: host not found: shop.internal
the response is larger than 8388608 bytes, which maxBytes allows: shop.internal:443
TLS: certificate is not for this host, only for "www.example.com": shop.internal:443
```

It never holds the path, the query or a header, so it can go into a log. To treat a time-out in another way, look for `timed out` with `reason.contains("timed out")`. In a server give `fetch` a shorter limit than a request of your own clients has, so that the handler can still answer.

## PostgreSQL

```duoryn
use postgres

record Line {
    product: Text
    count: Int
}

record Order {
    id: Int
    total: Text
    placed: Text as "placed_at"
    note: Option<Text>
    lines: List<Line>
}

const DB: Result<Postgres> uses env = database()

fn database() -> Result<Postgres> uses env {
    return postgresAt(environment("DATABASE_URL")?)
}

fn orders(customer: Text) -> Result<List<Order>> uses env, connect, files, clock, random {
    return pgSelect<Order>(DB?, "select id, total, placed_at, note, lines from orders where customer = $1", [Some(customer)])
}

fn pay(from: Text, to: Text, cents: Int) -> Result<Bool> uses env, connect, files, clock, random {
    let db = DB?
    let id = pgBegin(db)?
    let result = payOn(id, db, from, to, Some(intText(cents)))
    pgFinish(id, db)
    return result
}

fn payOn(id: Int, db: Postgres, from: Text, to: Text, cents: Option<Text>) -> Result<Bool> uses connect, files, clock, random {
    pgQueryOn(id, db, "begin", [])?
    let taken = pgQueryOn(id, db, "update accounts set cents = cents - $1 where name = $2 and cents >= $1", [cents, Some(from)])?
    if taken.affected != 1 { return Err("not enough money") }
    let given = pgQueryOn(id, db, "update accounts set cents = cents + $1 where name = $2", [cents, Some(to)])?
    if given.affected != 1 { return Err("unknown account") }
    pgQueryOn(id, db, "commit", [])?
    return Ok(true)
}
```

A value is `Some(text)`, or `None` for NULL, and replaces `$1`, `$2` and so
on. Write `[]` when there are none. The server turns a value into the type of
its place. Values travel apart from the statement, so they cannot change it.
Never join them into its text.

`postgresAt` reads the address each time, which takes about 2 microseconds.
A constant as above does it once per worker. Functions that read this constant
need the permission `env`.

### Rows as records

`pgSelect<T>(db, sql, values)` returns a `List<T>`. Each field takes the column
of its name, or of the name behind its `as`. Other columns are ignored.

| Column | Field |
| --- | --- |
| `smallint`, `integer`, `bigint` | `Int` or `Float` |
| `real`, `double precision` | `Float` |
| `boolean` | `Bool` |
| `json`, `jsonb` | A record, a list or anything else that `fromJson` reads |
| Everything else, such as `text`, `numeric`, `uuid`, `date` and `timestamptz` | `Text`, or an enum with a variant for each value |
| Any column that can hold NULL | An `Option` of these |

A cast in the statement chooses another type, such as `total::float8`. For an
array write `to_json(tags) as tags` and take it as a `List`. `NaN` and infinite
numbers only fit after a cast to `text`. Errors name the column:

```text
column total: expected Int, found numeric in row 1, cast it with ::int8
column note is NULL in row 3, so its field has to be an Option
the result has no column placed_at
column lines: expected Int at /0/count in row 1
```

`pgQuery(db, sql, values)` suits statements that change something and those
whose columns are only known at run time. `rows.affected` counts the rows, and
`pgValue(rows, row, column)` gives one value as an `Option<Text>`.

### Several statements in one round trip

```duoryn
use postgres

record Customer { id: Int, name: Text }
record Bill { number: Text, cents: Int }
record Start { customer: List<Customer>, bills: List<Bill> }

fn start(db: Postgres, id: Text) -> Result<Start> uses connect, files, clock, random {
    let answers = pgQueryAll(db, [
        pgStatement("select id, name from customers where id = $1", [Some(id)]),
        pgStatement("select number, cents from bills where customer = $1 limit 20", [Some(id)]),
        pgStatement("update customers set seen = now() where id = $1", [Some(id)])
    ])
    answers[2]?
    return Ok(Start { customer: pgRecords<Customer>(answers[0])?, bills: pgRecords<Bill>(answers[1])? })
}
```

`pgQueryAll(db, statements)` sends all statements together on one connection
and returns a `List<Result<Rows>>` in the same order. That saves the way to
the server and back for each of them but the first. The server works on them
one after another. Each one is a transaction of its own, so a failure leaves
the others alone. Use it for statements that do not need each other. If the
server has to prepare one again, for example after a change of its table, it
runs after the others.

`pgRecords<T>(answer)` turns such an answer, or one of `pgQuery`, into records
with the rules above.

### Transactions and errors

`pgBegin` borrows one connection for several statements, `pgQueryOn` and
`pgSelectOn` use it, and `pgFinish` gives it back. `pgFinish` rolls back what
is not committed, so `payOn` above can return early without a further step.
After a failed statement the server answers `commit` with a rollback, and
`pgQueryOn` then returns an error. `pgQuery` cannot start a transaction.

An error of the server starts with its five characters, such as `23505` for a
duplicate key. Repeat the whole transaction after `40001`, `40P01` and
`0A000`. The last one appears when another program has changed a table that
this connection already knew. The reason also has the place in the statement
and the hint of the server. Its details stay out, because they can contain
values of rows. A failure on the way ends with the server instead:

```text
42703 column "nmae" does not exist at character 8. Perhaps you meant to reference the column "customers.name".
timed out after 10000 ms: db.internal:5432
no free connection within 10000 ms, 16 in use: db.internal:5432
```

`db.timeoutMillis` limits a whole call, from the wait for a connection to the
last row, 10 seconds if you do not change it. After that the server gets a
request to cancel the statement, which can take another second. Give the
database less time than the handlers of your server have. A handler that is
ended at its own limit cannot cancel anything, and its statement goes on.

### Prepared statements

A statement with values is prepared at its first use on a connection. After
that only the values travel, and the server skips parsing and most of the
planning. For a small query this takes less than half of its processor time.
Keep the text of a statement constant and put into values what changes,
because every other text is another statement.

A connection keeps up to 127 statements and then replaces old ones. It does
not prepare statements without values or longer than 16 KiB. When a table has
changed, the next use prepares the statement again. Only a transaction fails,
as described above.

PgBouncer 1.21 and later passes prepared statements on, before 1.24 only with
`max_prepared_statements` in its configuration. Behind an older one that hands
each transaction to another session, add `?prepare=false` to the address.
Otherwise transactions fail with `26000` now and then.

### Connections and workers

All workers together open at most `db.connections` connections, 16 if you do
not change it, and wait for a free one within the time limit. Change it with
`db.connections = 32` before the first use, and add up all services when you
set `max_connections` of the server.

A connection goes back to the others as it is. A setting that you change with
`set` therefore stays for whoever takes the connection next. Write
`set local` in a transaction, which ends with it. One answer holds at most
64 MiB. Ask for more rows in parts, for example with
`where id > $1 order by id limit 1000`.

Requests that wait for the database [hold no worker](#requests-that-wait), so one
worker for each processor is right here too. More connections than the database has
processors rarely make it faster. Requests that find all connections in use wait for
the next free one.

On one machine, a local socket saves a quarter of the time of a small
query: `postgres://app@/shop?host=/run/postgresql`, with `&port=5433` for
another port than 5432. For encryption see
[encrypted connections](#encrypted-connections).

## MySQL and MariaDB

The module `mysql` has the same functions for MySQL 8.4, MariaDB 11 and later versions:

```duoryn
use decimal
use mysql

record Order {
    id: Int
    total: Decimal
    paid: Bool
    placed: Text as "placed_at"
    note: Option<Text>
}

const DB: Result<MySql> uses env = database()

fn database() -> Result<MySql> uses env {
    return mysqlAt(environment("DATABASE_URL")?)
}

fn orders(customer: Text) -> Result<List<Order>> uses env, connect, files, clock, random {
    return mysqlSelect<Order>(DB?, "select id, total, paid, placed_at, note from orders where customer = ?", [Some(customer)])
}

fn addOrder(customer: Text, total: Decimal) -> Result<Int> uses env, connect, files, clock, random {
    let db = DB?
    let id = mysqlBegin(db)?
    let result = addOrderOn(id, db, customer, total)
    mysqlFinish(id, db)
    return result
}

fn addOrderOn(id: Int, db: MySql, customer: Text, total: Decimal) -> Result<Int> uses connect, files, clock, random {
    mysqlQueryOn(id, db, "begin", [])?
    let order = mysqlQueryOn(id, db, "insert into orders (customer, total, paid, placed_at) values (?, ?, 0, now())", [Some(customer), Some(total.decimalText())])?
    let known = mysqlQueryOn(id, db, "update customers set orders = orders + 1 where name = ?", [Some(customer)])?
    if known.affected != 1 { return Err("unknown customer") }
    mysqlQueryOn(id, db, "commit", [])?
    return Ok(order.lastId)
}
```

`mysqlAt` reads `mysql://user:password@host:3306/database`. A value is
`Some(text)`, or `None` for NULL, and replaces a `?`. Values travel apart from
the statement, so they cannot change it. One call runs one statement.

| Function | Meaning |
| --- | --- |
| `mysqlSelect<T>(db, sql, values)` | The rows as a `List<T>`. Each field takes the column of its name. |
| `mysqlQuery(db, sql, values)` | Any statement. The answer has `columns`, `rows`, `affected`, `lastId` and `open`. |
| `mysqlValue(rows, row, column)` | One value of such an answer as an `Option<Text>` |
| `mysqlBegin(db)`, `mysqlQueryOn`, `mysqlSelectOn`, `mysqlFinish(id, db)` | Several statements on one connection, such as a transaction |

`affected` counts the rows that an `update` has found, also those that had the
new values already. `lastId` is the first number that `AUTO_INCREMENT` has given
to the rows of an `insert`.

### Values of MySQL

| Column | As a Text | Field of a record |
| --- | --- | --- |
| `tinyint` to `bigint`, `year`, `bit` | A whole number such as `-5`, also those of `bigint unsigned` above the largest Int | `Int`, `Float`, or `Bool` for 0 and 1 |
| `float`, `double` | The shortest number that reads back as the same value | `Float` |
| `decimal` | All its digits | `Decimal` or `Text` |
| `date`, `datetime`, `timestamp`, `time` | `2026-12-27`, `2026-12-27 10:30:00.125`, `-101:30:00`, with as many decimals as the column has | `Text` |
| `char`, `varchar`, `text`, `enum`, `set` | The text | `Text`, or an enum with a variant for each value |
| `json` | JSON | A record, a list or anything else that `fromJson` reads |
| `binary`, `varbinary`, `blob`, `geometry` | Base64 | `Text` |

MariaDB keeps `json` as a text, so take it as a `Text` and give it to
`fromJson`. Bytes come and go as Base64: `fromBase64(text)?` of the module
`crypto` gives the bytes of a column, and `from_base64(?)` in the statement
takes `base64(bytes)`. A `cast(total as signed)` or `cast(total as char)` in the
statement chooses another type.

Each connection uses `utf8mb4` and the time zone `+00:00`. So `now()` and
columns of the type `timestamp` are in UTC, whatever the zone of the server is.
The `sql_mode` stays as the server has it. In the strict mode, which both servers
have by default, a value that does not fit is an error.

### Encryption and passwords of MySQL

Every host but this machine needs TLS 1.3 and a certificate for its name. Name
an authority of your own with `?roots=/etc/app/ca.pem`.

| In the address | Effect |
| --- | --- |
| Nothing | TLS with all checks, except to `localhost`, `127.0.0.1`, `::1` and a local socket |
| `security=verify-full` | TLS with all checks on this machine as well |
| `security=verify-ca` | TLS without a check of the name, only together with `roots`, because everybody can get a certificate from a public authority. MySQL makes a certificate without a name for itself, and `ca.pem` in its data folder is the authority. |
| `security=disable` | No encryption. Everybody on the way can read and change everything. |
| `socket=/run/mysqld/mysqld.sock` | A local socket: `mysql://app@/shop?socket=...` |

The module knows the logins `caching_sha2_password`, `mysql_native_password`
and `ed25519` of MariaDB. With the first one, the server has to see the password
itself once after its start. That happens only over TLS or a local socket. On
any other connection the login fails and the reason says what to do. No server
gets a file, or the password over a connection that others can read.

### Transactions and errors of MySQL

`mysqlFinish` rolls back what is not committed, so `addOrderOn` above can return
early. An error of the server starts with its number and its code of five
characters. Any other ends with the server:

```text
1062 23000 Duplicate entry 'ada' for key 'users.name'
the statement has 2 question marks for values, found 1 values
the result has more than 1000000 rows, which maxRows allows. Ask for fewer with LIMIT: db.internal:3306
timed out after 10000 ms: db.internal:3306
```

After most errors a transaction goes on, and `commit` keeps the other
statements. After a deadlock, `1213`, the server has rolled back all of it.
Every statement but `rollback` then fails, so none runs outside of the
transaction by mistake, and `commit` is never `Ok` for a part. Repeat the whole
transaction after `1213`, and after `1205` too.

`db.timeoutMillis` limits a whole call, 10 seconds if you do not change it. Then
a second connection stops the statement on the server, which can take another
second. The server knows its connections by a number. When one address leads to
several servers, that number can belong to another connection of the same user on
the wrong one, so give each server an address of its own. An answer holds up to `db.maxRows` rows, 1,000,000 if you do not change
it, and up to `db.maxBytes` bytes, 64 MiB, where each value counts 16 bytes more.

All workers together open up to `db.connections` connections, 16 without a
change. Each of them keeps 64 prepared statements of up to 16 KiB, so keep the
text of a statement constant and put into values what changes. A connection on
which you run `set`, `use`, `lock`, `flush` or `xa` is closed after its use, so
that nobody else gets it. What other statements leave on a connection stays there
for the next caller: remove a table of `create temporary table` and a lock of
`get_lock` yourself, between `mysqlBegin` and `mysqlFinish`. `LOAD DATA LOCAL`, procedures that return rows and
several statements in one text are not supported.

## Redis

The module `redis` speaks to Redis and to servers with the same protocol:

```duoryn
use http
use redis

const DB: Result<Redis> = redisAt("redis://127.0.0.1:6379/0")

fn visits(req: Request) -> Result<Int> uses connect, files, clock, random {
    let db = DB?
    let n = redisIncrement(db, "visits " + req.path, 1)?
    if n == 1 { redisExpire(db, "visits " + req.path, 60000)? }
    return Ok(n)
}

fn handle(req: Request) -> Response uses connect, files, clock, random, console {
    match visits(req) {
        Ok(n) { return if n > 100 { jsonResponse(429, "\"please wait a minute\"") } else { jsonResponse(200, intText(n)) } }
        Err(reason) {
            eprint(reason)
            return jsonResponse(503, "\"please try again\"")
        }
    }
}

fn main() uses net, connect, files, clock, random, console {
    listen(8080)?
    serveHttp(handle, 8)
}
```

| Function | Meaning |
| --- | --- |
| `redisAt(url)` | Reads `redis://user:password@host:6379/0`, `rediss://` for TLS 1.3 or `unix:///run/redis.sock?db=0` |
| `redisCommand(db, ["HSET", "cart/7", "tea", "2"])` | Any command. The answer is `Nothing`, `Number(value)`, `Data(value)`, `Items(items)` or `Refused(reason)`. Each word arrives as it is, so a value can never become another command. |
| `redisGet`, `redisSet`, `redisSetNew`, `redisDelete`, `redisIncrement`, `redisExpire`, `redisPublish` | The most frequent commands with fitting results. `redisSet(db, key, value, 60000)` keeps a value for one minute, and 0 keeps it for good. |
| `redisAll(db, commands)` | Many commands in one round trip, with one result for each |
| `redisTransaction(db, commands)` | The same with nobody between them (`MULTI`) |
| `redisSubscribe(db, channels)`, `redisReceive(id, db, millis)` | Messages of channels, on a connection of its own. `closeConnection(id)` ends it. |

All workers together keep up to `db.connections` connections open. `db.timeoutMillis` limits a whole call and `db.maxBytes` its answers. After a time-out the command may have run or not, and the module never sends it twice. Commands that change a shared connection, such as `SELECT` or `WATCH`, are an error. Use `EVAL` for a step that depends on a value read before. The module does not follow the redirects of a cluster.

## WebSocket connections from browsers

`openSocket(request, tag)` of the module `web` turns a request into a WebSocket. From then on every message of this client goes to a second function, the last value of `serveHttp`:

```duoryn
use http
use web

fn handle(req: Request) -> Response uses net {
    if !req.path.startsWith("/rooms/") { return Response { status: 404 } }
    if !sameOrigin() { return Response { status: 403 } }
    if openSocket(req, req.path.slice(7)) { return Response { body: "welcome" } }
    return Response { status: 426, body: "expected a WebSocket" }
}

fn received(message: Message) uses net {
    if !message.text { return }
    for id in sockets(message.tag) { sendSocket(id, message.data.asText()) }
}

fn main() uses net {
    listen(8080)?
    serveHttp(handle, 8, 30, received)
}
```

The body of the response is the first message, or none if it is empty. The tag says what the connection belongs to, here a room. `sockets(tag)` finds all open ones in all workers, so a handler, a message or a job of `runEvery` can send to them. A `Message` has the fields `socket`, the id for `sendSocket` and `closeSocket`, `tag`, `text`, false for a binary message, and `data`. The `data` is always `Bytes`, and `sendSocket` sends `Bytes` as a binary message, so the example makes a `Text` of it again. No variable lives from one message to the next, because any worker may get it, so keep a state in the store. Check `sameOrigin()` first, since browsers let every page open a WebSocket and send the cookies along. `openSocket` also gives false when about three quarters of the descriptors of the server belong to WebSockets, so that room for requests stays.

## WebSocket connections to others

`connectSocket` opens a WebSocket to another server, for example to receive prices or the answers of an AI service:

```duoryn
use websocket

fn follow(url: Text) -> Result<Text> uses connect, files, clock, random, console {
    var socket = connectSocket(SocketRequest { url: url, headers: ["Authorization: Bearer secret"] })?
    sendMessage(socket, "{\"subscribe\":\"prices\"}")?
    while true {
        socket = nextMessage(socket, 30000)?
        match socket.event {
            Message(text) { print(text) }
            Binary(data) { print(data.len) }
            Closed(code, reason) { return Ok(intText(code) + " " + reason) }
            Quiet { pingServer(socket)? }
        }
    }
}

fn main() uses connect, files, clock, random, console {
    match follow("wss://prices.example/live") {
        Ok(end) { print("closed:", end) }
        Err(reason) { eprint(reason) }
    }
}
```

Go on with the socket that `nextMessage` returns. It answers pings by itself. `Quiet` means that no message came in time. When the server is gone, `nextMessage` gives an error, so call `connectSocket` again after a pause. In a server such a connection belongs into a function of `runEvery`, which connects and returns when the connection is over: the next run then connects again after the pause. Its loop asks `stopping()`, and what a handler wants to send waits in the store until the loop takes it, so give `nextMessage` a short time. `heardAt` is the time of the last sign of life. `endSocket(socket, 1000, "")` says goodbye. A message may have `maxBytes`, 1 MiB unless you choose another limit, and compression is not offered.

## Sending mail

```duoryn
use mail

fn welcome(url: Text, address: Text) -> Result<Text> uses connect, files, clock, random {
    let server = mailServer(url)?
    let receipt = sendMail(server, MailMessage {
        from: "Shop <hello@shop.example>",
        to: [address],
        subject: "Welcome",
        text: "Good to have you here.",
        html: "<p>Good to have you here.</p>",
        files: [MailFile { name: "terms.txt", contentType: "text/plain", data: "Be kind." }],
        id: "welcome-" + address,
    })?
    return Ok(receipt.answer)
}

fn main() uses connect, files, clock, random, env, console {
    print(welcome(environment("MAIL_URL")?, "ada@example.org")?)
}
```

`smtps://user:password@host:465` uses TLS from the start and `smtp://user:password@host:587` turns it on before the login (STARTTLS). Without TLS there is no login unless the address says `?tls=none&login=plain`. `server.token` takes a token of OAuth 2 in place of the password.

An address or a header with a line break is an error, so nobody can add recipients through a form. `rejected` in the receipt names addresses that the server refused. An error means that the mail was not taken, except when `mailUnclear(reason)` is true: then the connection broke at the very end. With the same `id` most servers drop a second copy. Send mail from a [background job](#background-jobs), so that a request does not wait and a failure gets another try.

## Servers with their own protocol

`serveHttp` speaks HTTP. For another protocol, `openListener` listens on a port or on a local socket, `acceptConnection` lets the next one in, and `waitConnections` tells who can go on. One process looks after all of them. In this protocol every line is a request, and its length is the answer:

```duoryn
record Guest { arrived: Bytes, leaving: Bytes }

const LONGEST: Int = 65536
const MOST_GUESTS: Int = 900

fn answers(guest: Guest, data: Bytes) -> Guest {
    var arrived = guest.arrived + data
    var leaving = guest.leaving
    var end = arrived.indexOf(10)
    while end < arrived.len {
        leaving += (intText(end) + "\n").asBytes()
        arrived = arrived.slice(end + 1)
        end = arrived.indexOf(10)
    }
    return Guest { arrived: arrived, leaving: leaving }
}

// Receive what is there and send what fits. None when this guest has gone or breaks the rules.
fn attend(id: Int, guest: Guest) -> Option<Guest> uses connect {
    var next = guest
    if guest.leaving.len == 0 {
        match receiveData(id, LONGEST, 0) {
            Ok(data) {
                if data.len == 0 { return None }
                next = answers(guest, data)
            }
            Err(_) { return None }
        }
    }
    match sendSome(id, next.leaving, 0) {
        Ok(sent) { next.leaving = next.leaving.slice(sent) }
        Err(_) { return None }
    }
    return if next.arrived.len > LONGEST { None } else { Some(next) }
}

fn main() uses net, connect, console {
    let door = openListener("127.0.0.1", 0)?
    print(listenerPort(door))
    var guests = emptyMap<Int, Guest>()
    while true {
        var receiving = if guests.len < MOST_GUESTS { [door] } else { [] }
        var sending = emptyList<Int>()
        for id in guests.keys() { if guests[id].leaving.len > 0 { sending.push(id) } else { receiving.push(id) } }
        for id in waitConnections(receiving, sending, 60000) {
            if id == door {
                match acceptConnection(door)? {
                    Some(guest) { guests[guest] = Guest { arrived: bytes(0), leaving: bytes(0) } }
                    None { }
                }
            } else {
                match attend(id, guests[id]) {
                    Some(guest) { guests[id] = guest }
                    None {
                        let _ = closeConnection(id)
                        guests.remove(id)
                    }
                }
            }
        }
    }
}
```

A guest who does not fetch the answers gets no new ones, so nobody can fill the memory. A process can have about 1,000 connections of this kind, and `acceptConnection` fails when there are more. So the door is left alone while 900 guests are there, and nobody can end the program by coming too often. A real protocol also ends connections on which nothing has happened for a while. For a local socket, write `openListener("unix:/run/app/app.sock", 0)`. Who may use it is decided by the rights of its folder.

## UDP packets

The module `udp` sends and receives single packets, for names, clocks, measurements, games and everything else that need not wait for lost ones. This server answers each packet with its length:

```duoryn
use udp

fn main() uses net, connect, console {
    let door = openUdp("127.0.0.1", 0)?
    print(listenerPort(door))
    while true {
        match nextPacket(door, 60000)? {
            Some(packet) {
                match sendPacket(door, packet.sender, intText(packet.data.len)) {
                    Ok(_) { }
                    Err(reason) { eprint(packetPlace(packet.sender), reason) }
                }
            }
            None { }
        }
    }
}
```

`openUdp("::", 5000)` takes packets on all addresses, with IPv6 and IPv4. To ask another server, open one with port 0, send the question to `numericAddress("192.0.2.7", 5000)` and wait with `nextPacket(id, 1000)?`. `None` means that the time is over. Then ask again, because each packet can get lost, come twice or come late. `waitConnections` waits for packets and connections together.

- Anybody can send packets to an open port and write another sender on them. Never act on a packet only because of its sender, and never answer a stranger with much more than what came in. Otherwise others use your server to flood somebody.
- A sender can write any address on a packet, also one that nothing can go to. So look at the result of `sendPacket` as above. With a `?` behind it a stranger could end the server.
- Up to about 1,200 bytes fit through every network. Larger packets, up to 65,507 bytes, get through only if all their parts do.

## Your own data files

For most programs the [store](architecture.md#stores) is enough. A program that keeps its own large files, such as a database, an index or a queue, opens a file once and then works on any part of it:

```duoryn
fn main() uses files, console {
    let file = openFile("numbers.data", true)?
    writeAt(file, 8192, "second page".asBytes())?
    writeAt(file, 0, "first page".asBytes())?
    syncFile(file)?
    print(readAt(file, 8192, 11)?.asText())
}
```

What `writeAt` writes can get lost when the power fails, until `syncFile` has returned. Several writes before one `syncFile` can arrive in any order and in parts, so a file needs checksums or a log to tell a complete change from half of one. After an error of `syncFile` nobody knows what is on the disk. The system tells that only once, so from then on every `syncFile` of this file fails, in all workers of a server: end the program and read the file again.

### One process writes, all others read

The workers of a server are processes, and each has its own values. `shareMemory` before `serveHttp` gives all of them a range of bytes in common. Here one process of `runEvery` writes a new page each second, and the workers read the newest one without a message and without a copy:

```duoryn
use http
use time

const PAGES: Int = 16

// Cell 0 has the number of the newest page.
fn refresh() uses workspace, clock {
    let next = workGet(0) + 1
    let page = 4096 * (next % PAGES)
    setSharedInt(page, next)
    setSharedInt(page + 8, unixMillis())
    workSet(0, next)
    workWake(0)
}

fn handle(request: Request) -> Response uses workspace {
    sealMemory(0, 4096 * PAGES)
    let page = 4096 * (workGet(0) % PAGES)
    return Response { body: "page " + intText(sharedInt(page)) + " from " + isoTime(sharedInt(page + 8)) }
}

fn main() uses workspace, net, clock {
    shareWork(0, 512)
    shareMemory(4096 * PAGES)?
    runEvery(1000, refresh)
    listen(8080)?
    serveHttp(handle, 4)
}
```

- A page is written first, and its number becomes visible after that. A reader never sees half of a page, as long as the writer does not come back to it too early.
- `sealMemory` takes the right to write from the worker for good. A fault in a handler can then end this worker, but it cannot damage the pages.
- `largePages(0, size)` makes reads at random places of a large part faster, once it is filled. In a test with 1 GiB, a read took 270 nanoseconds in place of 490.
- `workAdd` and `workSwap` are for numbers that several processes change. `workWait` sleeps until a number changes, and `workWake` wakes the sleepers. `sharedAdd`, `sharedSwap`, `sharedWait` and `sharedWake` do the same at a place of the shared memory.
- Others see your writes in their order, but the processor can carry out a read before a write that stands in front of it. This matters when two processes each write something and then look at what the other one has written, for example "I read here" and "this is no longer used". With `workSet` or `setSharedInt` both can miss each other, about once in a thousand times when they do it at the same moment. When both write with `workAdd`, `workSwap`, `sharedAdd` or `sharedSwap`, at least one of them always sees the other.
- Programs that were started separately share memory through a file, best one in `/dev/shm`, which is never written to a disk. Each opens it and calls `mapShared(file, 0, 0, size)?`. They need no `shareMemory` for that, and a worker of a server can do it for itself. Whoever opened it for reading only can never change it, so the rights of the file decide who writes. What another program can write is input like any other: check a number from there before you use it as a place or a length.
- A process can end at any moment, also between two steps that belong together. Do not build a lock out of these operations when a process may die while it has it. `lockFile` ends with its process.

## Files in an object store

The module `s3` stores files with every service that speaks the S3 protocol:

```duoryn
use s3

fn main() uses connect, files, clock, random, env, console {
    let bucket = S3Bucket { endpoint: "https://s3.example.com", region: "eu-1", name: "pictures", keyId: environment("S3_KEY_ID")?, secret: environment("S3_SECRET")? }
    print(s3Put(bucket, "cats/ada.png", readFile("ada.png")?, ["Content-Type: image/png"])?)
    match s3Get(bucket, "cats/ada.png")? {
        Some(picture) { print(picture.contentType, picture.data.len) }
        None { print("no such picture") }
    }
    for entry in s3List(bucket, "cats/", "")?.objects { print(entry.key, entry.size) }
    print(s3Link(bucket, "GET", "cats/ada.png", 3600, unixMillis())?)
}
```

`s3Link` makes an address that anybody can use for some time, so a browser can load or store a file without passing it through your service. `s3GetRange` reads a part, `s3Head` only the properties, and `s3Delete` removes an object. `s3List` gives up to 1,000 objects and the text `next` for the following ones. Set `hostStyle` when the store wants the name of the bucket in the host. `s3Put` can store an object a second time when a kept connection breaks, which only matters together with `If-None-Match: *`. An object is in memory as a whole, and `maxBytes` limits it to 64 MiB unless you choose another value.

Large files go from the disk to the store and back without that:

```duoryn
use s3

fn saveAndFetch(bucket: S3Bucket) -> Result<Bool> uses connect, files, clock, random {
    s3PutFile(bucket, "backup/monday.db", "/var/lib/app/copy.db", [])?
    return Ok(s3GetFile(bucket, "backup/monday.db", "/var/lib/app/again.db")? != None)
}
```

They move in parts of 8 MiB, four at a time, and take about 40 MiB of memory however large the file is. A part that fails gets three more tries. The object appears in the store, and the file on the disk, only when all of it is there. An object that changes while it is read is an error. When the last answer of the store gets lost, the reason of `s3PutFile` starts with `unclear whether the object is stored`: ask with `s3Head` or store the file again.

`s3Request` signs any other operation for `fetch`. This one makes the bucket itself:

```duoryn
use client
use s3

fn makeBucket(bucket: S3Bucket) -> Result<Bool> uses connect, files, clock, random {
    let answer = fetch(s3Request(bucket, "PUT", "", emptyMap(), [], "", unixMillis())?)?
    return Ok(answer.status == 200)
}
```

Which keys are allowed depends on the store. Many refuse an empty part as in `a//b` and the parts `.` and `..`, which browsers also take out of a link. A file name from a form is best a part of a key behind an id of your own, such as `"up/" + timeUuid() + "/" + name`.

## Background jobs

Work that must not delay an answer, or that has to survive a restart, belongs into a queue of the module `jobs`. The handler adds a job and answers, and a function of `runEvery` does the work beside the server:

```duoryn
use http
use jobs

record Mail { to: Text, text: Text }

const MAILS = JobQueue { store: "shop.db", name: "mail", attempts: 5 }

fn handle(req: Request) -> Response uses database, clock, random, console {
    match addJob(MAILS, Job { payload: toJson(Mail { to: "a@example.org", text: "Thank you" }) }) {
        Ok(id) { return jsonResponse(202, toJson(id)) }
        Err(reason) {
            // The reason names files of the server, so it is not for the client.
            eprint(reason)
            return jsonResponse(500, toJson("try again later"))
        }
    }
}

fn send(job: Job) -> Result<Bool> {
    let mail = fromJson<Mail>(job.payload)?
    return Ok(mail.to != "")
}

// Do one job. Ok(false) means that none is due.
fn sendNext() -> Result<Bool> uses database, clock, random {
    match takeJob(MAILS)? {
        Some(job) { return finishJob(MAILS, job, send(job)) }
        None { return Ok(false) }
    }
}

fn work() uses database, clock, random, console {
    while true {
        match sendNext() {
            Ok(more) { if !more { return } }
            Err(reason) {
                eprint(reason)
                return
            }
        }
    }
}

fn main() uses net, database, clock, random, console {
    listen(8080)?
    runEvery(1000, work)
    serveHttp(handle, 8)
}
```

A job is in the store before `addJob` returns, and it leaves the store when `finishJob` reports `Ok`. In between, one process at a time works on it. If that process dies, or the machine, the job comes up again. So every job runs at least once, and never again after `finishJob` has returned `Ok(true)`. It can run twice when a process dies between the work and its report. Give such work an id that the receiver knows, for example `job.id`.

| Field of `JobQueue` | Default | Meaning |
| --- | --- | --- |
| `store`, `name` | | The store file and the name of the queue. Many queues can share a store, also with other data of the program. |
| `attempts` | 3 | After so many attempts a job becomes a dead letter. An attempt counts when it starts. |
| `delay`, `maxDelay` | 10 s, 1 h | The pause after a failed attempt in milliseconds. It doubles each time up to `maxDelay`, and chance takes off up to half of it. |
| `timeout` | 60 s | A process that needs longer for one job is ended. The job comes up again five seconds later. `keepJob(queue, job)` gives a long job its full time once more. |
| `maxBytes` | 1 MiB | The largest payload of a job. |

`Job { payload: text }` starts at once. These fields change that:

- `runAt: unixMillis() + 3600000` starts it in an hour.
- `key: "order 17"` allows one waiting or running job with this key in the queue. A second `addJob` with it changes nothing and returns the id of the first.
- `requestId` is kept for your logs. `takeJob` also fills in `id`, `name`, `attempt` from 1 on, `createdAt` and, after a failure, `error`.

| Function | Effect |
| --- | --- |
| `addJob(queue, job)`, `addJobs(queue, jobs)` | Keep one job, or many with one commit, and return the ids |
| `takeJob(queue)` | The next job that is due, or `None`. Also `None` when the server stops |
| `finishJob(queue, job, result)` | Done for `Ok`, a failed attempt for `Err(reason)`. The same as `doneJob(queue, job)` and `failJob(queue, job, reason)` |
| `retryJob(queue, job, reason, runAt)` | A failed attempt, and the next one at a time of your choice |
| `dropJob(queue, job, reason)` | It cannot succeed: a dead letter at once |
| `releaseJob(queue, job)` | Give it back, the attempt does not count |
| `scheduleJob(queue, cron, zone, job)` | Add a job each time a [schedule](#schedules) comes up |
| `failedJobs(queue, limit)` | The dead letters, the newest first |
| `restartJob(queue, id)`, `removeJob(queue, id)` | Start a dead letter with all its attempts, or take out a job that does not run |
| `countJobs(queue)` | How many jobs are `waiting`, `due`, `running` and `failed`, and since when the `oldest` one is due |

The functions that report on a job return `Ok(false)` when it no longer belongs to this process, for example after its time was over. For people who look after a program, `failedJobs`, `restartJob`, `removeJob` and `countJobs` take a queue with the name `""` as all queues of the store.

`addJob` wakes a sleeping `work` through `wake`, so a job starts after two commits of the store, usually within 3 ms on a disk. The pause of `runEvery` is only the longest delay for a job that comes up again or starts later. Call `runEvery(1000, work)` several times to run several jobs at once.

A program that keeps an order and its mail in the same store can write both in one commit, so that neither exists without the other:

```duoryn
use jobs

const MAILS = JobQueue { store: "shop.db", name: "mail" }

fn keep(order: Text) -> Result<Text> uses database, clock, random {
    let entry = jobEntry(MAILS, Job { payload: order })?
    dbBatch(MAILS.store, ["order " + entry.id, entry.key], [order, entry.text])?
    wakeJobs(MAILS)
    return Ok(entry.id)
}

fn main() uses database, clock, random, console { print(keep("tea").getOr("no luck")) }
```

A job costs three commits of the store, which is about 2 ms on a disk that needs 0.5 ms for a commit. Taking one looks at all keys of the store: 0.3 ms with 1,000 waiting jobs and 1 ms with 10,000.

### Schedules

`scheduleJob(queue, cron, zone, job)` adds a job each time a cron expression comes up on the clocks of a time zone. Call it for every schedule in the function that works on the queue, before it takes a job:

```duoryn
use http
use jobs

const REPORTS = JobQueue { store: "shop.db", name: "report" }

fn reportNext() -> Result<Bool> uses database, files, clock, random {
    scheduleJob(REPORTS, "30 2 * * MON-FRI", "Europe/Berlin", Job { payload: "\"day\"" })?
    scheduleJob(REPORTS, "0 6 1 * *", "Europe/Berlin", Job { payload: "\"month\"" })?
    match takeJob(REPORTS)? {
        Some(job) { return finishJob(REPORTS, job, report(job.payload, job.createdAt)) }
        None { return Ok(false) }
    }
}

fn report(kind: Text, time: Int) -> Result<Int> { return Ok(kind.len + time) }

fn work() uses database, files, clock, random, console {
    while true {
        match reportNext() {
            Ok(more) { if !more { return } }
            Err(reason) {
                eprint(reason)
                return
            }
        }
    }
}

fn handle(_req: Request) -> Response { return Response { body: "ready" } }

fn main() uses net, database, files, clock, random, console {
    listen(8080)?
    runEvery(1000, work)
    serveHttp(handle, 8)
}
```

The five fields are minute, hour, day of the month, month and day of the week:

| Expression | Comes up |
| --- | --- |
| `0 2 * * *` | Every day at 02:00 |
| `*/15 8-17 * * MON-FRI` | Every 15 minutes from 08:00 through 17:45, Monday through Friday |
| `0 6 1,15 * *` | At 06:00 on the 1st and 15th of each month |
| `0 0 1 JAN,JUL *` | At the start of 1 January and 1 July |
| `0 9 13 * FRI` | At 09:00 on every 13th and on every Friday. When both day fields name days, one of them has to fit. |
| `@hourly`, `@daily`, `@weekly`, `@monthly`, `@yearly` | At the start of each. A week starts on Sunday, which is 0 or 7. |

- All processes that call `scheduleJob` for the same queue add one job together for each time. The call that has added it returns `Ok(true)`.
- `job.createdAt` is the time of the schedule, so a report knows its day even when it runs late. `runAt` has no effect here.
- There is one job of a schedule at a time. The next one follows when it is done or a dead letter. Times that pass until then, or while the program does not run, become one job for the last of them.
- A new schedule starts with its next time, and a changed expression is a new schedule. Two schedules with the same expression in one queue need different keys, for example `Job { payload: text, key: "backup" }`.
- When the clocks are set forward, a time of the day that is left out comes up at the moment of the change. When they are set back, a time that occurs twice comes up the first time. An expression whose minute or hour starts with a star follows the minutes that really pass.
- An expression or zone with a mistake, or one that never comes up such as `0 0 30 2 *`, is an `Err` from the first call on.

A call that finds nothing to do takes about 0.05 ms, in PostgreSQL 0.1 ms. The pause of `runEvery` is the longest delay after the time of the schedule.

### Jobs in PostgreSQL

Several machines, or very long queues, need `pgjobs` instead of `jobs`. The functions have the same names and meanings. A program that needs both kinds of queues writes `jobs.addJob` and `pgjobs.addJob`. A queue names a database and a table instead of a store:

```duoryn
use pgjobs
use postgres

const MAILS: Result<JobQueue> uses env = mails()

fn mails() -> Result<JobQueue> uses env {
    return Ok(JobQueue { db: postgresAt(environment("DATABASE_URL")?)?, name: "mail", attempts: 5 })
}

// The order and its mail come into being together, or not at all.
fn order(item: Text) -> Result<Text> uses env, connect, files, clock, random {
    let mails = MAILS?
    let id = pgBegin(mails.db)?
    let kept = orderOn(id, mails, item)
    pgFinish(id, mails.db)
    wakeJobs(mails)
    return kept
}

fn orderOn(id: Int, mails: JobQueue, item: Text) -> Result<Text> uses connect, files, clock, random {
    pgQueryOn(id, mails.db, "begin", [])?
    pgQueryOn(id, mails.db, "insert into orders (item) values ($1)", [Some(item)])?
    let job = addJobOn(id, mails, Job { payload: toJson(item) })?
    pgQueryOn(id, mails.db, "commit", [])?
    return Ok(job)
}

fn main() uses env, console, connect, files, clock, random { print(order("tea").getOr("no luck")) }
```

`createJobs(queue)` makes the table and its index unless they exist. Call it before `serveHttp`, or run the same statements with your other migrations:

```sql
create table if not exists duoryn_jobs (
    id text primary key,
    name text not null,
    payload text,
    state text not null,
    attempts bigint not null,
    run_at bigint not null,
    held_until bigint not null,
    job_key text unique,
    request_id text,
    error text,
    created_at bigint not null,
    failed_at bigint
);
create index if not exists duoryn_jobs_due on duoryn_jobs (name, state, run_at);
```

- Many queues can share a table. `table: "app.jobs"` in the queue names another one.
- `addJobOn(id, queue, job)` and `doneJobOn(id, queue, job)` work on a connection from `pgBegin`. A job that ends in the same transaction as the changes it has made in the database makes them exactly once. Roll back when `doneJobOn` returns `Ok(false)`.
- All times come from the clock of the database, so those of the machines may differ. If somebody sets that clock forward by more than the `timeout`, a running job starts a second time.
- `addJob` wakes a sleeping `work` on the same machine. The others see the job when their pause of `runEvery` is over.
- The functions need the permissions `connect`, `files`, `clock` and `random`.
- When the time of a job is over, its process ends. A statement that the server is working on for it can still come to its end there.

Beside a server on the same machine, adding a job takes 0.1 ms, taking one 0.15 ms and finishing it 0.09 ms, plus the time in which the server writes each commit to its disk. The number of waiting jobs makes no difference.

## Stored passwords

```duoryn
use crypto

record User {
    name: Text
    password: Text
}

fn newUser(name: Text, password: Text) -> Result<User> uses random {
    return Ok(User { name: name, password: passwordHash(password)? })
}

fn mayEnter(user: Option<User>, password: Text) -> Bool {
    match user {
        Some(found) { return passwordMatches(password, found.password) }
        None { return passwordMatches(password, "") }
    }
}
```

`passwordHash` returns a text such as
`$argon2id$v=19$m=19456,t=2,p=1$wy5ujLumw+DB2aHbxJValw$RwG+Ot0JMfrKBKLp/IcfIDEtO5INat7PioN9WO9nh3k`,
with Argon2id, 19 MiB of memory, two rounds and a random salt. Store it as it is.
`passwordMatches` also reads texts of other programs in this form, and those with
`$pbkdf2-sha256$i=600000$` that Duoryn made up to 0.12.0. `passwordOutdated(stored)`
tells that a text is older or weaker than new ones. Then store a new one after the
next successful login, when the password is there.

- One call takes about 80 ms of processor time and 19 MiB of memory. Its worker is
  busy that long. Limit the attempts per account and per address, or strangers can
  keep all workers busy.
- An empty or damaged text never matches and takes as long as a good one. The
  function `mayEnter` above therefore does not reveal which names exist. A wrong
  password for a text of PBKDF2 takes only about as long. Until such users have a new
  text, somebody who measures many attempts could still tell them from unknown names.
- The comparison takes the same time for every password.
- The same letters can have two forms in Unicode, such as an `é` of one or two
  characters. They are different passwords.

[examples/login.duo](../examples/login.duo) is a complete login with sessions. What
it does is worth keeping in your own:

- Each login gets a new random token, so nobody can plant a known one before. The
  store only has its digest.
- The cookie has the name `__Host-session` and the settings of `setCookie`, so
  neither scripts nor other hosts of the domain can read or replace it.
- `sameOrigin()` stands before everything that a form changes. A GET changes
  nothing.
- Attempts are counted before the password is checked, and the counters take a
  limited space. This lets a stranger lock an account for 15 minutes. If that
  matters, count by name and address together.
- A new password should also end the sessions of the account.

## Signed tokens

`signToken(payload, key)` and `tokenPayload(token, key, now)` are for tokens that your own services sign and check with one secret key. `verifyToken` accepts the logins of somebody else, such as an OpenID provider, who signs with a private key and publishes the other half:

```duoryn
use http
use client
use crypto

const RULES = TokenRules { issuer: "https://login.example", audience: "shop" }

record Login {
    sub: Text
    email: Text = ""
}

fn login(header: Text) -> Result<Login> uses database, clock {
    if !header.startsWith("Bearer ") { return Err("expected a token") }
    let keys = match dbGet("shop.db", "login keys")? { Some(keys) { keys } None { return Err("the keys of the provider are not there yet") } }
    return fromJson<Login>(verifyToken(header.slice(7, header.len), keys, RULES, unixMillis() / 1000)?)
}

fn handle(_req: Request) -> Response uses net, database, clock {
    match login(requestHeader("Authorization")) {
        Ok(user) { return jsonResponse(200, toJson(user.sub)) }
        Err(_reason) { return jsonResponse(401, toJson("please log in")) }
    }
}

fn newKeys() -> Result<Bool> uses connect, files, clock, random, database {
    let keys = tryText(fetch(FetchRequest { url: RULES.issuer + "/.well-known/jwks.json" })?.body)?
    jsonRaw(keys, "/keys")?
    return dbPut("shop.db", "login keys", keys)
}

fn loadKeys() uses connect, files, clock, random, database, console {
    match newKeys() {
        Ok(_done) {}
        Err(reason) { eprint(reason) }
    }
}

fn main() uses net, connect, files, clock, random, database, console {
    listen(8080)?
    runEvery(600000, loadKeys)
    serveHttp(handle, 8)
}
```

The address of the key document stands in the field `jwks_uri` of `/.well-known/openid-configuration` at the provider. Load it again from time to time, because providers change their keys, and keep the last good one.

`verifyToken` returns the payload only when all of this is true:

- The token is signed with RS256, ES256 or EdDSA by a key of the document. The key has the `kid` that the token names, is meant for signatures and for this algorithm, and has 2,048 bits or more, or lies on the curve P-256 or Ed25519. Keys and addresses in the token itself count for nothing.
- None of the names `alg`, `kid`, `crit`, `iss`, `aud`, `exp` and `nbf` stands there twice.
- `iss` is the `issuer`, letter by letter, and the `audience` is in `aud`.
- `exp` has not passed, and `nbf` is not in the future. `skew` allows for clocks that differ, by 60 seconds unless you choose another value.

A reason that starts with `unknown key` can mean that the provider has a new key. Do not fetch the document for every such token, or strangers can make you send requests. A check takes about 0.06 ms for RS256 and 0.2 ms for ES256. For a login in a browser, also compare the `nonce` in the payload with the one that you sent.

## Keys and signatures

Many cloud services want a token that you sign with a private key. `privateKey` reads the file that they give you, with a key of the kind RSA, P-256 or Ed25519:

```duoryn
use crypto

record Claims {
    iss: Text
    aud: Text
    iat: Int
    exp: Int
}

fn cloudToken(now: Int) -> Result<Text> uses files {
    let key = privateKey(readText("service-key.pem")?)?
    let claims = Claims { iss: "robot@shop.example", aud: "https://cloud.example/token", iat: now, exp: now + 3600 }
    return signTokenWith(toJson(claims), key, "")
}

fn main() uses files, clock, console { print(cloudToken(unixMillis() / 1000)?) }
```

| Task | Operations |
| --- | --- |
| Sign tokens that others check | `signTokenWith(payload, key, kid)`. `publicJson(key, kid)` is the public half for your own list `{"keys":[...]}`, which others load. |
| Sign files, messages or webhooks | `signWith(key, bytes)`, or without a file `ed25519Sign(secret, bytes)` with 32 random bytes as the secret. Others get `ed25519Key(secret)` and ask `ed25519Signed(key, bytes, seal)`. The names with `p256` do the same for that curve. |
| Agree on a key with somebody else | Both sides send `exchangeKey(secret)` and get the same bytes from `sharedSecret(secret, theirs)`. Pass these through `hkdfSha256(shared, salt, "what it is for", 32)`, and use the result for `encryptBytes`. |
| The same, also safe from quantum computers | The module `quantum` has ML-KEM-768 of the standard FIPS 203. The owner of 64 random bytes publishes `mlkemKey(secret)`. Somebody else calls `mlkemWrap(key, noise)` with 32 new random bytes, keeps `shared` and sends `sent`. The owner gets the same bytes from `mlkemOpen(secret, sent)`. Join them with those of `sharedSecret` and give both to `hkdfSha256`: then an attacker has to break both. The same functions with `mlkem1024` in the name are ML-KEM-1024, the strongest level: a key and what is sent have 1,568 bytes each. |
| Signatures that are also safe from quantum computers | `mldsaSign(secret, bytes)` of the module `quantum` with 32 random bytes as the secret. Others get `mldsaKey(secret)` and ask `mldsaSigned(key, bytes, seal)`. This is ML-DSA-65 of the standard FIPS 204. A key has 1,952 bytes and a signature 3,309, and signing takes about 2 ms. `mldsa87Sign`, `mldsa87Key` and `mldsa87Signed` are ML-DSA-87, the strongest level, with 2,592 and 4,627 bytes. A key of one level is of no use for the other. |
| Several keys from one secret | `hkdfSha256` with another purpose for each |
| A second step at the login | `loginCodeStep(secret, code, seconds, last)` accepts the six digits of an authenticator app and gives the number of their half minute, or `None`. Store this number for the person, pass it as `last` at the next login, and 0 at the first one. Then no code counts twice. The app gets `base32(secret)`. |

Take `randomBytes(32)?` for every new secret. A signature with P-256 takes about 0.1 ms, one with Ed25519 0.2 ms, and one with RSA and 2,048 bits a few milliseconds. The time of a signature does not depend on the key. These operations have passed the published test vectors and comparisons with OpenSSL. Nobody has reviewed them independently yet.

- The time of `mldsaSign` tells how many attempts it took, as the standard allows. By what is known, that says nothing about the key.
- A public key says who has signed only if it comes from a source that you trust. Some odd Ed25519 keys, which nobody gets by accident, accept the same signature for every message.
- Whoever sees a P-256 signature can make a second right one for the same message. Do not use a signature as the name of a message, and do not count on seeing each only once.
- `signWith` checks an RSA signature before it gives it to you, since a fault of the processor could reveal the key. It does not check the other kinds.
- A secret stays in the memory of the process after its use, until something else takes the place.

## Encrypted connections

`fetch` and the modules `postgres`, `mysql`, `redis` and `mail` speak TLS 1.3
themselves. An `https` address needs no further setting, and there is no way to
switch the checks off. For `mysql` see
[its own settings](#encryption-and-passwords-of-mysql).

```duoryn
use client
use postgres

fn main() uses connect, files, clock, random, console {
    let answer = fetch(FetchRequest { url: "https://www.example.com/" })?
    print(answer.status)
    let inside = fetch(FetchRequest { url: "https://stock.internal/", roots: "/etc/app/authority.pem" })?
    print(inside.status)
    let db = postgresAt("postgres://app:secret@db.internal/shop?sslmode=verify-full&sslrootcert=/etc/app/authority.pem")?
    print(db.host)
}
```

| Setting | Effect |
| --- | --- |
| `roots` in a `FetchRequest`, `sslrootcert` in a PostgreSQL address | Trust the authorities in this PEM file instead of those of the system. |
| `sslmode=verify-full` or `sslmode=require` | Encrypt and check the certificate with its host name. Unlike in libpq, `require` checks as much as `verify-full`. |
| `sslmode=verify-ca` | Encrypt and check the certificate, but not its host name. This needs an authority of your own in `sslrootcert`, because everybody can get a certificate from a public one. |
| `sslmode=disable`, or no `sslmode` | Do not encrypt. `prefer` and `allow` are errors, because an attacker could switch encryption off. |
| `channel_binding=require` in a PostgreSQL address | Refuse a server that cannot tie the login to its certificate. Without it, the client does so whenever the server can. |

The certificate must lead to a trusted authority through at most seven
others. The client checks the validity period, the names, the permitted uses,
the length of the path and name constraints. Only alternative names count,
and a star stands for one whole label at the start. It accepts RSA keys from
2,048 to 8,192 bits and the curves P-256 and P-384 with SHA-256, SHA-384 or
SHA-512. An unknown extension that is marked critical is refused.

Errors that begin with `TLS:` come from these checks and say what was found.
`TLS refused by the server:` gives the reason of the other side. The end names
the server, as in every reason of `fetch` and `postgres`:

```text
TLS: certificate is not for this host, only for "www.example.com", "example.com": shop.internal:443
TLS: certificate has expired at 2026-11-30T23:59:59.000Z: shop.internal:443
TLS: unknown certificate authority "Example CA", a PEM file with its certificate can be named in roots: shop.internal:443
```

- There is no TLS 1.2, no client certificate and no check for revoked
  certificates. For a server that needs one of these, use the
  [gateway](server-trials.md#outgoing-requests).
- The connection uses AES-GCM, or ChaCha20-Poly1305 when the processor has no
  instructions for AES. The keys come from ML-KEM-768 together with X25519
  when the server knows this pair, so that nobody can record the connection
  now and read it with a quantum computer later. Otherwise they come from
  X25519 or P-256.
- Kept connections stay encrypted when another worker continues them, so a
  service pays for the handshake once. A handshake takes about 1.3
  milliseconds of processor time.
- The implementation is part of Duoryn. It passed published test vectors and
  trials with OpenSSL, nginx and PostgreSQL. Nobody has reviewed it
  independently yet.

### A server with https

A server answers `https` and `wss` requests itself when it has a certificate. Everything else stays as it is: handlers, streams, files and WebSockets do not know the difference.

```duoryn
use http
use https

fn handle(request: Request) -> Response { return Response { body: "hello " + request.path } }

fn main() uses net, files, clock, random, console {
    print(listenOn("0.0.0.0", 443)?)
    useCertificate("/etc/letsencrypt/live/www.example.com/fullchain.pem", "/etc/letsencrypt/live/www.example.com/privkey.pem")?
    useCertificate("/etc/app/api.pem", "/etc/app/api.key")?
    serveHttp(handle, 8)
}
```

`useCertificate(chain, key)` takes two PEM files. The first one has the certificate of the server and then those between it and the authority, as programs for Let's Encrypt write them. The key is one for P-256, Ed25519 or RSA. With several certificates the name that the client asks for selects one, and the first certificate serves all other names. A file that is missing, a key that belongs to another certificate and a certificate that has expired end the program before it serves anybody, and the reason names the file:

```text
app.duo:9: the private key in /etc/app/api.key does not belong to the first certificate in /etc/app/api.pem
```

- **New certificates need no restart.** Each worker looks at the files before a handshake. New ones count from the next connection on, and open connections go on. While the two files do not fit together, or for two seconds after a change, the old certificate stays, and the server writes the reason on standard error.
- **One port speaks one protocol.** The answer to plain HTTP on this port is a 400 with the text `This port speaks HTTPS, not plain HTTP`. A second small server on port 80 can send browsers to the `https` address.
- **What it speaks.** TLS 1.3 with AES-GCM and ChaCha20-Poly1305, keys from ML-KEM-768 together with X25519, from X25519 or from P-256, and HTTP/1.1. Browsers since 2020 and current programs know all this. There is no TLS 1.2, no HTTP/2, no client certificate, no early data, and no short second handshake for clients that come back.
- **Choose a key for P-256 or Ed25519.** A new connection with its handshake and one request then takes about 0.8 milliseconds of processor time. With RSA of 2,048 bits it takes almost 7.
- **Limits.** A client has ten seconds for its handshake, or what `slowLimit` says, a greeting has at most 16 KiB, and unfinished handshakes hold at most a quarter of the places for connections. `serverState()` and `metricsText()` count finished and failed handshakes. A flood of complete greetings still costs processor time, so a server that is open to everybody needs a limit for new connections of one address in the firewall.
- **Keys** leave the shared memory when a connection ends. The [architecture](architecture.md#tls-for-clients-of-the-server) says what stays in the memory of a worker.

The operations `sealBytes`, `openBytes`, `curveKey`, `curveShared`,
`curveVerify`, `curveSign`, `edwardsKey`, `edwardsSum`, `edwardsVerify`,
`rsaPower`, `rsaSecretPower`, `sponge`, `pemBlocks`, `cipherSuites`,
`secureConnection`, `alertConnection`, `answerHandshakes`, `keepCertificates`
and `keptCertificates` are the parts beneath. They serve the modules `tls`,
`https`, `crypto` and `quantum`. Applications should use the modules.
