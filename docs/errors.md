# Errors of the compiler

Every error has the form `FILE:LINE:COLUMN  CODE  MESSAGE`. The message says what stands there, what the compiler expects, and mostly also what to write instead. The code never changes its meaning, so tools and people can look it up here. `duoryn guide E204` prints the chapter about one code.

`duoryn check FILE --all` shows all errors of a program at once and leaves out what only follows from another error. With `--json` every error is one line with `code`, `file`, `line`, `column` and `message`.

The codes from E100 to E115 are about the form of the text, those from E204 to E216 about names, types and values, those from E301 to E308 about permissions, memory and the system, those from E402 to E414 about the limits of the compiler, and those from E501 to E602 about code that is probably not meant like this.

## E100 A sign or a word is missing

The message names what has to stand here and what stands there instead. When a line ends too early, the place is the end of that line, and the message names the line of the next word.

| Wrong | Right |
| --- | --- |
| `P { x: 1 y: 2 }` | `P { x: 1, y: 2 }` |
| `if ready print(1)` | `if ready { print(1) }` |
| `if ready and late { }` | `if ready && late { }` |
| `let pair = (1, 2)` | a record with two fields |
| `Ok(value) => { }` | `Ok(value) { }` |

## E101 A text is not written correctly

A text stands between double quotes and ends in its line. It has the escapes `\n`, `\t`, `\r`, `\b`, `\f`, `\"`, `\\`, `\/` and `\u00e9` with four hex digits. Tabs and other control characters need an escape. A text of several lines stands between three quotes: it starts in the line behind the first ones, and the last ones have a line of their own that sets the margin.

```duoryn
fn main() {
    print("one\ttwo \u00e9")
    print("""
        A text of
        several lines
        """)
}
```

## E102 The last brace of a function is missing

A new declaration starts, or the file ends, while the body of a function is still open. The message names the function. Mostly the brace of an `if` or a loop inside of it is missing.

## E103 Something else stands outside of the functions

Outside of functions a program has only `use`, `const`, `var`, `record`, `enum`, `fn` and `test`. A `let` cannot stand there. Pass values as parameters, or write a constant with `const LIMIT = 5` or `const SIZES: List<Int> = [1, 2]`.

## E104 A name or a value is missing

A sign or a word of the language stands where a name or a value has to be.

| Wrong | Right |
| --- | --- |
| `i++` | `i += 1` |
| `0..=9` | `0..10` |
| `'a'` | `"a"` |
| `a & b`, `a << 2` | `bitAnd(a, b)`, `shiftLeft(a, 2)` |
| `let match = 4` | another name, `match` is a word of the language |
| `{"a": 1}` | `emptyMap<Text, Int>()` and `m["a"] = 1` |

## E105 The head of a function or a test is not complete

Behind the parameters stand `-> TYPE` for a result, then `uses` with the permissions and the promises `noalloc`, `retains 2B` and `peak 8MiB`, then the body in braces. A function has at most 16 parameters. The variables behind the `=>` of an argument count as well when the function changes one of them.

```duoryn
fn size(path: Text) -> Result<Int> uses files {
    return Ok(readFile(path)?.len)
}
```

## E106 Brackets do not fit

A bracket is never closed, closes another kind, or closes nothing. The place is the bracket itself.

## E107 A character has no meaning here

Names consist of the letters a to z and A to Z, digits and `_`. Other letters stand in texts and comments. Quotes and dashes from word processors are the usual cause, `"` and `-` are right.

Some signs can stand nowhere, not even in a comment, because an editor or a terminal would show another program than the compiler reads: control characters, a carriage return inside of a line, and the signs U+202A to U+202E and U+2066 to U+2069, which turn the direction of the text around. In a text they are written as an escape, such as `"\u202e"`.

## E108 A number is too large

An Int goes from -9223372036854775808 to 9223372036854775807. Larger values need a Float such as `1e20`, or a [Decimal](language.md#money-and-other-exact-numbers), which has up to 10,000 digits on each side of the point.

## E109 The file is not UTF-8

Save it as UTF-8. The message names the line.

## E110 A module is missing

`use http` loads a module of the language or `http.duo` beside the file, `use folder/name` a file in a folder, and `use ../name` one in the folder above. The message names the places where the compiler has looked. `duoryn guide reference` lists the modules of the language.

## E112 A file cannot be read

The message has the reason of the system, such as a missing file or a missing right. This can also be a file that `embed("logo.png")` puts into the program. It lies beside the source file or in a folder below it, and its name is a text in the parentheses, because the build reads it.

## E113 The start of the program is missing

`fn main() { }` starts the program, without parameters and without a result. `arg(i)` reads an argument, and `exitProgram(code)` ends with another code than 0. A file for `build --library` is the opposite: it has no `main`, and at least one function without `private`.

## E114 Something in a .proto file

`duoryn proto` cannot read this place of the file. It takes `syntax = "proto3"` with messages, enums, services, maps and `oneof`. When a type is unknown, the message also names imported files that were not found in the folder of the first file or in one around it.

## E115 A published package has other files

A line in `duoryn.toml` with `version` and `sum` stands for exactly these files. Somebody has changed one, the folder has another version, or it is missing. `duoryn add` without more words fetches packages that are missing. To change a package, copy it out of `packages` and name your folder as its path, without `version` and `sum`.

## E204 The end of a function without its result, or lines that nothing reaches

Every way through a function with a result ends in `return`, or in an operation that never comes back. A loop such as `while true { }` without `break` needs nothing behind it. Code behind `return`, `break`, `continue` or a loop that never ends would never run, so it is an error too. The message names the line that keeps it from running.

```duoryn
fn sign(n: Int) -> Int {
    if n < 0 { return -1 }
    if n > 0 { return 1 }
    return 0
}
```

## E205 A name is unknown, or stands in the wrong place

The message names the Duoryn word for many names of other languages, such as `println`, and asks `did you mean total?` for a slip. For a known operation with wrong arguments it lists the right forms. A variable of a block ends with its block. Two variables of one function cannot have the same name at the same time. `add use json` at the end of a message means that a module has the name.

## E206 A value has the wrong type

The message names the type that is expected and the one that stands there. No value changes its type by itself.

| Have | Need | Write |
| --- | --- | --- |
| `Int` | `Text` | `intText(n)` |
| `Float` | `Text` | `floatText(x)` or `x.fixed(2)` |
| `Bytes` | `Text` | `tryText(data)?` |
| `Int` | `Float` | `n.toFloat()` |
| `Float` | `Int` | `x.toInt()` |
| `Text` | `Int` | `parseInt(text)?` |
| `Int` | `Decimal` | Nothing, it fits by itself. `decimalOf(n)` where no `Decimal` is expected |
| `Float` | `Decimal` | `decimalOfFloat(x)?`, or say the type where the number stands: `let x: Decimal = 0.1` |
| `Text` | `Decimal` | `decimal(text)?` |
| `Decimal` | `Text` | `a.decimalText()` |
| `Result<T>` | `T` | `value?`, `value.getOr(other)` or `match` |
| `Option<T>` | `T` | `value.getOr(other)` or `match` |
| any | `Text` for `print` | `toJson(value)` |

A variable that holds a `Result` or an `Option` is best repaired where it gets its value. The message names that line, such as `a in line 4 is a Result, write ? behind decimal(...) there`.

A `Decimal` has `+`, `-` and `*`, but no `/` and no `%`, because you have to say how a quotient is rounded: `a.dividedBy(b, 2, Rounding.HalfUp)`. The compiler learns from the first value of a list or of an `if` what the others are, so `[0.5, price]` needs a type: `let prices: List<Decimal> = [0.5, price]`.

`NAME gives no value` means that a function without a result stands where a value is needed. An empty list, an empty map and `None` get their type from the place where they stand, or from a form such as `emptyList<Int>()`.

## E208 This name cannot change

Only a name that is declared with `var` can change. Parameters, the variable of a `for` loop, the names of a `match` arm and constants never change. Copy them into a `var` first. A [variable of the process](language.md#variables-of-the-process) changes only as a whole: `var all = exchange(prices, emptyMap())`, then the change, then `prices = all`.

```duoryn
fn countdown(from: Int) {
    var left = from
    while left > 0 {
        print(left)
        left -= 1
    }
}
```

## E209 The function cannot pass this failure on

`value?` ends the function with the failure, so its result has to be a `Result`, or an `Option` for an Option. In `main` and in a test a failure ends the program with its message. Elsewhere use `match` or `getOr`.

## E210 A type, field or variant is unknown

The message lists the fields or variants that the type has, or the fields that a new value still needs. A field with a default value can be left out.

## E211 A name stands twice

A program cannot have two declarations with one name, and none with the name of an operation that has no value in front, such as `print`. The names of two modules can be the same. Write `name.fn()` with the name of the module then, or load one of them with `use path as other`.

## E212 A type parameter is not clear

The arguments of a call decide what a type parameter stands for, and all of them have to agree. When no argument tells it, write it down, such as `first<Int>(...)`. The types of the names in front of `=>` come from the other arguments.

A record or an enum with type parameters needs as many types behind its name as its declaration has: `Queue<Int>`, `Pair<Int, Text>`. Only a value can leave them out, when its place or its fields tell them:

```duoryn
record Queue<T> { items: List<T> = [], most: Int }
fn open() -> Queue<Text> { return Queue { most: 5 } }
fn main() {
    let numbers = Queue<Int> { most: 5 }
    let filled = Queue { most: 5, items: ["a"] }
    print(numbers.items.len, filled.items.len, open().most)
}
```

Types that never end, such as `record Link<T> { next: Option<Link<List<T>>> }`, are not possible. Use the same type again, `Option<Link<T>>`.

## E213 This line does nothing

An expression stands on a line of its own and nobody uses its value. Often `return` is missing in front, or a changed copy has to go back into a variable. On a `var` the statement `items.push(3)` changes the list itself.

This is also said about a call of your own function or one of a module, such as `price.plus(tax)`, when the function has no permission and no `assert` and so only works out its value. `price` stays as it is, so write `price += tax` or `let total = price + tax`.

## E214 A match or an enum is not complete

A `match` names every case or has an `else { }`. The message lists the missing ones, so a new variant shows every place that has to know it. An arm gives every value of its variant a name, or `_`.

```duoryn
enum Shape { Dot Circle(radius: Float) }
fn area(shape: Shape) -> Float {
    return match shape {
        Dot { 0.0 }
        Circle(radius) { 3.14159 * radius * radius }
    }
}
```

## E215 No value of this type can exist

A record contains itself without a way to end. Put the inner one into an `Option`, a `List` or a `Map`.

## E216 A function calls itself without an end

Nothing in front of the call can end the function, so it would call itself until the stack is full. When the function has the name of an operation, such as `upper`, the call inside means the function and not the operation. Give it another name.

A function that takes a function gets a version for each argument. One that calls itself with a new `=>` each time would need versions without an end. Hand its own parameter on as it is, or write a loop.

## E301 The result keeps more than promised

`retains 2B` promises that the result keeps at most two bytes of a larger value alive, and the compiler cannot prove it for this `return`. See the [memory guide](memory.md).

## E302 A noalloc function takes memory

`noalloc` promises that a function takes no memory and has no effects. The message names what it uses. An item of a list of records or enum values needs memory when it goes on as a whole, so pass its fields or take it apart with `match` instead.

## E303 A permission is missing

A function may do only what stands behind `uses` in its head, for itself and for everything it calls. The message names the permission and the line that needs it, and it ends with the list to write. `duoryn check FILE --fix` writes all of them for you. Without `uses` a function may only print.

```duoryn
fn load(path: Text) -> Result<Text> uses files {
    return readText(path)
}
```

A parameter such as `body: fn(Text) uses files` names what its function may use, and the function that has this parameter declares it as well. The same holds for a function in a variable or a field: whoever calls it declares what its type allows.

## E304 A part of a buffer cannot go

`retains packet <= 2B` in a function wants to give back all but two bytes of a variable, and later lines may still need the rest. See the [memory guide](memory.md).

## E305 A permission that parallelMap does not allow

The items run in several processes, which have no sockets, no standard input and no started programs in common with their caller. So their function cannot use `input`, `net`, `connect`, `process` or `executable`. Return a value and do the rest with the results. For several requests at the same time there is [together](language.md#waiting-for-several-things).

## E306 More memory than promised

A buffer is larger than the limit `peak` of its function.

## E307 A package uses more than it may

A package from `duoryn.toml` can compute and print. Everything else stands on its line, so nobody has to read its source to know what it can reach:

```toml
[dependencies]
prices = { path = "../prices", uses = ["files"] }
```

The message names the function and the permission. When you did not expect it, look at the function before you add the word.

## E308 Something does not work on Windows

The program is built with `--target windows` and needs something that only works on Linux until now, such as `serveHttp`, `parallelMap` or the database. The message names it, and the place is where your program uses it. Build the program for Linux, or leave this part out of the one for Windows.

## E402, E403, E404, E405, E406, E407, E408, E409, E410, E411, E412 A program is too large

The compiler has fixed limits, and the message names the number: for the source text (E402), its words and signs (E403), functions (E404), names (E405), machine code (E406), calls (E407), the length of a function (E408), the explanations of `explain --memory` (E409), types, fields and variants (E410), the items of one list in brackets (E411) and the variables of one function (E412). Data belongs into a file, and long functions into several ones.

## E413 Too deep

More than 128 blocks and brackets stand inside each other, an update such as `page.rows[i].name = x` has more than 23 steps, or more than 6,000 values belong to one expression. Move a part into a function of its own or give it a name.

## E414 The formatter has a mistake

`duoryn fmt` compares its result with the file and never writes one that means something else. Please report the line.

## E415 The translation for ARM64 has a mistake

The compiler makes a program for ARM64 out of its own machine code for x86-64, and here it found an instruction that it does not know. Please report the message with the program, if you can.

## E416 The program needs a system, and there is none

With `--target kernel` a program runs directly on the machine. There it can print, compute, wait, take random numbers and use `machine`, but there are no files, connections, arguments or other processes. The message names the function that needs them. [The guide](language.md#programs-without-a-system) tells what there is instead.

## E417 Only a program without a system has the machine

`uses machine` gives ports, the memory of devices, interrupts and the memory of other programs. A system does not let a program have them, so build it with `duoryn build app.duo -o app --target kernel`.

## E501 Nothing uses this

A variable is never read, even if other lines change it, or nobody calls a private function. Often a wrong name stands somewhere else. Remove it, or call it `_name` when it has to stay.

## E502 Nobody looks at a failure

A `Result` stands on a line of its own, so nobody would notice a failure. Write `?` behind it to pass the failure on, `match` to handle it, or `let _ = ...` when it does not matter.

## E503 Braces in a text stay as they are

A text has no places for values. Join its parts, such as `"Hello " + name`. Only `duoryn lint` reports this.

## E504 A loop has no numbers

`for i in 3..0` has no round, because a range counts only up. Count up and turn the number around:

```duoryn
fn main() {
    for i in 0..3 { print(2 - i) }
}
```

This prints 2, 1 and 0.

## E505 A line does something else than it seems to

Only `duoryn lint` reports this, in four cases. `total = total` gives a variable the value that it has already, so mostly another name was meant. An `else if` with a condition that an earlier part of the same `if` has never runs. And `/` between two Ints drops the fraction, so `toFloat(sum / count)` is a whole number:

```duoryn
fn mean(sum: Int, count: Int) -> Float { return toFloat(sum) / toFloat(count) }

fn main() { print(mean(7, 2)) }
```

When the fraction may go, give the quotient a name: `let whole = sum / count`.

The fourth case is a file of yours with the name of a module of the library, such as `kafka.duo`. `use kafka` loads the module of the library, and `use ./kafka` your own file.

## E601 A command has a word too many

`duoryn COMMAND --help` shows the words of a command.

## E602 The file is not formatted

`duoryn fmt FILE --check` names the first place that differs from the standard format, and `duoryn fmt FILE` writes it.
