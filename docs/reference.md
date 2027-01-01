# Operations

This page lists every operation that is part of the language, with its types and permissions. The compiler carries the same list: `duoryn guide split` prints the lines about one name, and an editor shows them through `duoryn lsp`. The tests compile a call for each line. The standard modules describe themselves: `duoryn guide time` prints the functions of `time`. The [language guide](language.md) explains how everything works together.

`T` and `V` stand for any type. An operation behind a value can also be written as a function, and the other way round: `take(data, 8)` is `data.take(8)`. What follows `uses` is the permission that a calling function needs. Wherever `Bytes` are wanted, a `Text` can stand as well, without a copy.

What can fail for a reason outside of the program always gives a `Result`: a file, a connection, a number in a text. The compiler refuses a call that ignores it, and `?` behind the call passes the failure on. A mistake in the program itself, such as an index outside of a list, stops it with a message that names the file, the line and the values. Where a program expects such a case, it uses the operation whose name starts with `try`, which gives a `Result` too.

## Numbers

`x` is a `Float` here. A literal of this type has a point or an exponent, such as `2.0` and `5e-324`.

| Operation | Meaning |
| --- | --- |
| `intText(n: Int) -> Text` | The decimal digits |
| `floatText(x: Float) -> Text` | The shortest decimal number that reads back as the same Float |
| `x.fixed(decimals: Int) -> Text` | With 0 to 100 decimals. The exact binary value is rounded, a half away from zero, so `(1.005).fixed(2)` is `1.00`. |
| `parseInt(text: Text) -> Result<Int>` | Reads a decimal Int such as `-12`. The error tells a number that is too large from a text that is none. |
| `parseFloat(text: Text) -> Result<Float>` | Reads a decimal number such as `2.5e3`. One that rounds to infinity is an error. |
| `toFloat(n: Int) -> Float` | The nearest Float. Nothing converts by itself. |
| `x.toInt() -> Int` | Without the decimals. NaN and numbers outside of the range of Int stop the program. |
| `x.tryToInt() -> Result<Int>` | The same with an error for these numbers |
| `min(a: Int, b: Int) -> Int`, `max(a: Int, b: Int) -> Int` | The smaller and the larger Int |
| `min(a: Float, b: Float) -> Float`, `max(a: Float, b: Float) -> Float` | The smaller and the larger Float. A NaN stays a NaN. Decimals work too, also beside an Int, so `max(price - discount, 0)` never goes below zero. |
| `abs(n: Int) -> Int` | Without the sign. The smallest Int has no positive counterpart and stops the program. |
| `abs(x: Float) -> Float` | Without the sign. A Decimal works too. |
| `sqrt(x: Float) -> Float` | The square root |
| `floor(x: Float) -> Float`, `ceil(x: Float) -> Float` | The whole number below and above |
| `round(x: Float) -> Float` | The nearest whole number, a half away from zero: `(-2.5).round()` is -3 |
| `tryAdd(a: Int, b: Int) -> Result<Int>`, `trySub(a: Int, b: Int) -> Result<Int>`, `tryMul(a: Int, b: Int) -> Result<Int>` | `+`, `-` and `*` with an error in place of an overflow, which otherwise stops the program |
| `tryDiv(a: Int, b: Int) -> Result<Int>`, `tryRem(a: Int, b: Int) -> Result<Int>` | `/` and `%` with an error for a division by zero |
| `bitAnd(a: Int, b: Int) -> Int`, `bitOr(a: Int, b: Int) -> Int`, `bitXor(a: Int, b: Int) -> Int` | On the 64 bits of both numbers |
| `shiftLeft(a: Int, n: Int) -> Int`, `shiftRight(a: Int, n: Int) -> Int` | The 64 bits moved by `n` places and filled with zeros. A shift by less than 0 or more than 63 places gives 0. |
| `shiftRightSigned(a: Int, n: Int) -> Int` | Moved to the right with the sign in the free places, so a negative number stays negative. A shift by less than 0 or more than 63 places gives 0 or -1. |
| `wrapAdd(a: Int, b: Int) -> Int`, `wrapSub(a: Int, b: Int) -> Int`, `wrapMul(a: Int, b: Int) -> Int` | The lower 64 bits of the result, without an error for an overflow. For digests, random numbers and numbers of several words. |
| `mulHigh(a: Int, b: Int) -> Int` | The upper 64 bits of the product with its 128 bits. `wrapMul` gives the lower ones. |
| `swapBytes(n: Int) -> Int` | The eight bytes of a number in the opposite order. `data.intAt(at)` reads the lowest byte first, so `swapBytes(data.intAt(at))` reads the highest first, as sorted keys and many protocols have it. |
| `floatBits(x: Float) -> Int`, `floatFromBits(n: Int) -> Float` | The 64 bits of a Float as an Int, and back |

## Text

`text` is a `Text` here. A Text is valid UTF-8 and never changes. Positions and lengths count bytes.

| Operation | Meaning |
| --- | --- |
| `text.len -> Int` | The length in bytes |
| `text.split(separator: Text) -> List<Text>` | The parts between the separators. Empty parts stay. An empty separator stops the program. `for part in text.split(",")` makes one part after the other and no list, and so do `chars` and `lines`. |
| `text.chars() -> List<Text>` | Every character as a text of its own. An accent that is written as a second character stands alone. |
| `text.lines() -> List<Text>` | The lines without their ends, with or without a carriage return. An end of line at the very end adds no empty line. |
| `text.contains(part: Text) -> Bool`, `text.startsWith(part: Text) -> Bool`, `text.endsWith(part: Text) -> Bool` | Whether the text has this part, begins or ends with it |
| `text.indexOf(part: Text) -> Int`, `text.indexOf(part: Text, from: Int) -> Int` | The position of the first match, at or behind `from`, or `text.len` without one. A `from` beyond the end stops the program. |
| `text.slice(from: Int) -> Text`, `text.slice(from: Int, to: Int) -> Text` | The bytes from the first position up to the second or to the end. Cutting a character in two stops the program. |
| `text.trySlice(from: Int) -> Result<Text>`, `text.trySlice(from: Int, to: Int) -> Result<Text>` | The same with an error for positions outside or within a character |
| `text.replace(old: Text, new: Text) -> Text` | With every match replaced, from the start to the end. An empty `old` stops the program. |
| `text.isAscii() -> Bool`, `data.isAscii() -> Bool` | Whether every byte is below 128. In such a text each character is one byte, so positions in bytes, characters and units of UTF-16 are the same. |
| `text.trim() -> Text` | Without blanks, tabs, line ends and form feeds at both ends. Other white space of Unicode stays. |
| `text.lower() -> Text`, `text.upper() -> Text` | With all letters changed, in every script, by the rules of Unicode and with the same result as in JavaScript. The length can change: `"Straße".upper()` is `STRASSE`. |
| `text.asciiLower() -> Text`, `text.asciiUpper() -> Text` | With the letters A to Z changed and everything else kept. Take these for names in protocols, for addresses and for logins, since `lower()` makes a `k` out of the Kelvin sign `K` too. |
| `text.repeat(n: Int) -> Text` | The text `n` times |
| `text.padStart(n: Int) -> Text`, `text.padStart(n: Int, fill: Text) -> Text`, `text.padEnd(n: Int) -> Text`, `text.padEnd(n: Int, fill: Text) -> Text` | Filled up to `n` characters at the start or at the end, with blanks or another text that repeats itself: `"7".padStart(6, "ab")` is `ababa7` |
| `quoted(text: Text) -> Text` | The text in quotes for a message such as `"expected a color, found " + quoted(word)`. Line breaks and other control characters appear as escapes, and a long text is cut. |
| `text.asBytes() -> Bytes` | The bytes, without a copy. It is needed only for what `Text` does not have, such as `text.asBytes()[0]`. |

## Bytes

`data` is a `Bytes` value here. `data[i]` is a byte from 0 to 255, and `data[i] = value` changes a `var`. `<` and the other comparisons go byte by byte, and a value sorts behind its own beginning.

| Operation | Meaning |
| --- | --- |
| `embed(path: Text) -> Bytes` | A file that the build puts into the program, such as a picture, a font or a page: `const LOGO: Bytes = embed("logo.png")`. The program then needs no file beside it and no permission. The name is a text that stands right there, and the file lies beside the source file or in a folder below it. Each place with `embed` has the bytes once more, so give it to a constant. |
| `bytes(n: Int) -> Bytes`, `bytes(n: Int, value: Int) -> Bytes` | `n` zeros, or `n` times the same byte. Up to 1 GiB. |
| `tryBytes(n: Int) -> Result<Bytes>`, `tryBytes(n: Int, value: Int) -> Result<Bytes>` | The same with an error for another size or value |
| `data.len -> Int` | The number of bytes |
| `data.take(n: Int) -> Bytes` | The first `n` bytes, or all of them when there are fewer |
| `data.slice(from: Int) -> Bytes`, `data.slice(from: Int, to: Int) -> Bytes` | The bytes from the first position up to the second or to the end |
| `data.trySlice(from: Int) -> Result<Bytes>`, `data.trySlice(from: Int, to: Int) -> Result<Bytes>`, `data.tryByte(i: Int) -> Result<Int>` | A part and a single byte, with an error for positions outside |
| `data.tryPut(i: Int, value: Int) -> Result<Bytes>` | The changed copy, with an error for a position outside or a value above 255 |
| `data.intAt(at: Int) -> Int`, `data.numberAt(at: Int, size: Int) -> Int` | The number that starts at this position, lowest byte first: one of 8 bytes, or one of 1 to 7 bytes without a sign |
| `data.put(at: Int, part: Bytes) -> Bytes`, `data.putInt(at: Int, value: Int) -> Bytes`, `data.putNumber(at: Int, size: Int, value: Int) -> Bytes` | The copy with other bytes from this position on. On a line of its own such a call changes the `var` in place. The length stays. |
| `data.indexOf(byte: Int) -> Int`, `data.indexOf(byte: Int, from: Int) -> Int`, `data.indexOf(part: Bytes) -> Int`, `data.indexOf(part: Bytes, from: Int) -> Int` | The position of the first match, at or behind `from`, or `data.len` without one. A `from` beyond the end stops the program. |
| `data.asText() -> Text` | The same bytes as a Text, without a copy. Other bytes than valid UTF-8 stop the program. |
| `tryText(data: Bytes) -> Result<Text>` | The same with an error for them |

## Lists

`items` is a `List<T>`, `numbers` a `List<Int>` or a `List<Float>` and `texts` a `List<Text>`. `a + b` has the items of both lists. The name in front of `=>` stands for one item, and the expression behind it can use every variable of the function. The name of a function with one parameter can stand there instead: `items.map(title)`.

| Operation | Meaning |
| --- | --- |
| `emptyList<T>() -> List<T>` | `[]` means the same where the type is known |
| `filledList(n: Int, value: T) -> List<T>` | `n` times the same value |
| `items.len -> Int` | The number of items |
| `items.tryGet(i: Int) -> Result<T>` | `items[i]` with an error for a position outside |
| `items.map(item => value) -> List<V>` | The value of the expression for every item |
| `items.filter(item => condition) -> List<T>` | The items for which the condition is true |
| `items.find(item => condition) -> Option<T>` | The first of them, or `None` |
| `items.any(item => condition) -> Bool`, `items.all(item => condition) -> Bool` | Whether the condition is true for one item, or for every item |
| `items.count(item => condition) -> Int` | For how many items it is true |
| `items.sum(item => number) -> Int` | The sum of the Int or Float values |
| `numbers.sum() -> Int` | The sum of the items, an Int or a Float |
| `items.sortedBy(item => key) -> List<T>` | In the order of an Int, Float, Text, Bytes, Decimal, Bool or enum without values. Items with equal keys keep their order. `-key` turns numbers around. |
| `numbers.sorted() -> List<Int>`, `texts.sorted() -> List<Text>` | In ascending order. Text compares by Unicode scalar values, and Bytes, which work too, byte by byte. A NaN stands at the end. Decimals work too. |
| `items.reversed() -> List<T>` | From the last to the first |
| `items.slice(from: Int) -> List<T>`, `items.slice(from: Int, to: Int) -> List<T>` | The items from the first position up to the second or to the end |
| `items.trySlice(from: Int) -> Result<List<T>>`, `items.trySlice(from: Int, to: Int) -> Result<List<T>>` | The same with an error for positions outside |
| `items.contains(value: T) -> Bool` | Whether an item equals the value |
| `items.indexOf(value: T) -> Int` | The position of the first one, or `items.len` without one |
| `texts.join(separator: Text) -> Text` | One Text with the separator between the items |
| `items.push(value: T) -> List<T>`, `items.insert(i: Int, value: T) -> List<T>`, `items.remove(i: Int) -> List<T>`, `items.dropLast() -> List<T>` | The changed copy. As a statement on a `var` such as `items.push(5)` they change the list in place. |
| `items.withItem(i: Int, value: T) -> List<T>` | The copy with another item. `items[i] = value` changes a `var` in place. |

## Maps

`m` is a `Map<K, V>` with `Text`, `Int` or `Bytes` for `K`. A map with `Bytes` keys has no JSON form. Keys and values come in the order in which the keys were first put.

`m[key]` is the value of a key that must be there. Without it the program stops with `the map has no key "tea"`. These statements change a `var` in place: `m[key] = value`, `m[key] += 1`, `m[key].push(x)`, `m[key].price = 5`. Only `=` can add a key. `m.getOr(key, 0) += 1` and `m.getOr(key, []).push(x)` do the same for a key that may be missing, and the map takes the other value first then.

| Operation | Meaning |
| --- | --- |
| `emptyMap<K, V>() -> Map<K, V>` | `emptyMap()` means the same where the type is known |
| `m.len -> Int` | The number of keys |
| `m.get(key: K) -> Option<V>` | The value of the key, or `None` |
| `m.getOr(key: K, other: V) -> V` | The value of the key, or the other one. That is worked out only when the key is missing. |
| `m.has(key: K) -> Bool` | Whether the map has the key |
| `m.keys() -> List<K>`, `m.values() -> List<V>` | All keys, and all values |
| `m.put(key: K, value: V) -> Map<K, V>`, `m.remove(key: K) -> Map<K, V>` | The changed copy. As a statement on a `var` such as `m.put("a", 5)` they change the map in place. |

## Options, results and enums

`option` is an `Option<T>`, `result` a `Result<T>` and `color` a value of any enum here. `match` takes them apart.

| Operation | Meaning |
| --- | --- |
| `Some(value: T) -> Option<T>`, `None<T>() -> Option<T>` | A value and no value. `None` alone means the same where the type is known. |
| `Ok(value: T) -> Result<T>`, `Err<T>(reason: Text) -> Result<T>` | A value and an error. `Err(reason)` is enough where the type is known, such as behind `return`. |
| `option.isSome() -> Bool`, `option.isNone() -> Bool` | Whether there is a value |
| `result.isOk() -> Bool`, `result.isErr() -> Bool` | Whether it went well |
| `option.getOr(other: T) -> T`, `result.getOr(other: T) -> T` | The value, or the other one. That is worked out only when it is needed. |
| `option.map(item => value) -> Option<V>`, `result.map(item => value) -> Result<V>` | The same with a value worked out from the one inside. `None` and an error stay as they are. |
| `color.name -> Text` | The name of the variant. `Color.from(text)` finds a variant without values by its name and returns an `Option`, and `Color.all` is a `List<Color>` of all variants without values. |

## JSON

| Operation | Meaning |
| --- | --- |
| `toJson(value: T) -> Text` | Compact JSON of an Int, Bool, Float, Text, Decimal, enum or record, or of lists, maps and Options of them. JSON has no NaN and no infinity, so both become `null`. |
| `fromJson<T>(text: Text) -> Result<T>` | Reads and checks a value of the type. The error names the place, such as `expected Int at /items/3/price, found a text`. |
| `jsonGet(text: Text, pointer: Text) -> Result<Text>` | One value from JSON of unknown form by a JSON Pointer such as `"/users/0/name"`. A string comes decoded, everything else as JSON. A name that stands twice on the way is an error. The error names the pointer, such as `no value at /users/0/name`. |
| `jsonRaw(text: Text, pointer: Text) -> Result<Text>` | The same, with the quotes of a string |
| `jsonQuote(text: Text) -> Text` | The text as a JSON string with quotes |

## Output, input and time

| Operation | Meaning |
| --- | --- |
| `print(value: Text, ...) uses console` | Writes up to 16 values on one line, with a blank between them: `print("total", 3, true)`. Each is a Text, Int, Float, Bool or Decimal. The line goes out in one write. `print()` writes an empty line. Use `print(toJson(value))` for everything else. |
| `eprint(value: Text, ...) uses console` | The same on standard error |
| `writeBytes(data: Bytes) uses console` | Writes the bytes and nothing else |
| `exitProgram(status: Int) uses console` | Ends the process with this status from 0 to 255. 0 says that all went well. |
| `arg(i: Int) -> Text uses args`, `tryArg(i: Int) -> Result<Text> uses args` | An argument of the program, counted from 0 |
| `argCount() -> Int uses args` | The number of arguments |
| `systemName() -> Text` | The system for which the program is built: "linux" or "windows" |
| `environment(name: Text) -> Result<Text> uses env` | A variable of the environment. A missing one is an error. |
| `readLine() -> Result<Option<Text>> uses input`, `readLine(most: Int) -> Result<Option<Text>> uses input` | The next line without its end, up to 16 MiB or up to `most` bytes. `None` at the end of the input. |
| `readExact(n: Int) -> Result<Bytes> uses input`, `readUpTo(n: Int) -> Result<Bytes> uses input` | The next `n` bytes, up to 16 MiB. `readUpTo` accepts fewer at the end of the input. |
| `inputWaiting() -> Bool uses input` | Whether the next read returns at once, because something has arrived or the input is over |
| `unixMillis() -> Int uses clock` | Milliseconds since 1970 in UTC. The module `time` turns them into dates. |
| `monotonicNanos() -> Int uses clock` | A clock for measurements that never goes back |
| `sleepMillis(n: Int) uses clock` | Waits up to a day. In a function of `runEvery` the pause ends early when the server is asked to stop. |
| `timeLimit(millis: Int) uses clock` | Ends this process when the time is over, up to a day. A new call sets a new end, and 0 takes it back. In a server it counts for one request. There it can only shorten the time that `serveHttp` allows. From 1,000 ms on, a request ends up to half a second after its limit, and in return the limit costs next to nothing. |
| `randomBytes(n: Int) -> Result<Bytes> uses random` | Up to 16 MiB of random bytes from the system, also for keys. The module `math` has `randomInt(low, high)`. |

## Checks

| Operation | Meaning |
| --- | --- |
| `assert(condition: Bool)` | Stops the program when the condition is false. Tests are made of these. A comparison such as `assert(total == 20)` shows both values then. |
| `assert(condition: Bool, reason: Text)` | The same with a reason in the message, which is worked out only then |
| `testFolder() -> Text uses files` | A new empty folder for the running test. It disappears with everything in it when the test has ended. |
| `waitForOthers(timeoutMillis: Int) -> Bool uses clock` | In a function of `together` or `togetherMap`: sleeps until another one calls `wakeOthers`, at most so long, or with -1 as long as it takes. `true` when it was woken. A call that came since the last wait counts, so none is missed. |
| `wakeOthers() uses clock` | Ends the `waitForOthers`, `waitConnections` and `picture` of all other functions of `together` at their next turn. |
| `testClock(millis: Int) uses clock` | From here on the running test has a clock of its own, which shows these milliseconds since 1970 and stands still. `sleepMillis` puts it forward and does not wait. |
| `testRandom(seed: Int) uses random` | From here on `randomBytes` gives the running test the same bytes for the same number, also through `math` and `crypto` |
| `testArgs(words: List<Text>) uses args` | From here on these are the arguments of the program for the running test |
| `testEnvironment(variables: List<Text>) uses env` | From here on these texts `NAME=value` are the whole environment for the running test, also for programs that it starts |
| `testServer(handler) -> Text uses net`, `testServer(handler, messages) -> Text uses net` | Starts a server beside the running test, on a free port of this machine and with two workers, and gives its address such as `http://127.0.0.1:41873`. `handler` and `messages` are the names of functions as for `serveHttp`. It ends with the test. |

## Files

| Operation | Meaning |
| --- | --- |
| `readFile(path: Text) -> Result<Bytes> uses files`, `readFile(path: Text, limit: Int) -> Result<Bytes> uses files` | The contents of a file up to 1 GiB, with an error when they are longer than `limit` bytes. Use a limit for pipes and devices. |
| `readText(path: Text) -> Result<Text> uses files`, `readText(path: Text, limit: Int) -> Result<Text> uses files` | The same as a Text. Other bytes than valid UTF-8 are an error. |
| `readRange(path: Text, offset: Int, count: Int) -> Result<Bytes> uses files` | A part of a file, shorter at its end |
| `fileBytes(path: Text) -> Result<Bytes> uses files`, `fileBytes(path: Text, offset: Int, count: Int) -> Result<Bytes> uses files` | The same bytes, which stay in the file until something reads them. As the `body` of a `Response` they go to the client without taking memory, however large the file and however slow the client is. |
| `readRangeInto(path: Text, offset: Int, buffer: Bytes) -> Result<Bytes> uses files` | As many bytes as the buffer has. It uses the memory of the buffer again when nothing else needs it. |
| `writeFile(path: Text, data: Bytes) -> Result<Bool> uses files` | Replaces the whole file or creates it, readable for its owner only. Readers and a crash of the machine leave either the old or the new contents, never a part. An existing file keeps its permissions and, where the system allows it, its owner. A program that is killed in the middle leaves an unfinished file beside it whose name begins with `.duoryn-`. A server deletes those of its workers. |
| `createFile(path: Text, data: Bytes) -> Result<Bool> uses files` | Creates a file, readable for its owner only, and refuses an existing one |
| `appendFile(path: Text, data: Bytes) -> Result<Bool> uses files` | Adds to the end of a file and creates it when it is missing. The parts of several processes do not mix. |
| `renameFile(from: Text, to: Text) -> Result<Bool> uses files` | Gives a file or a folder another name on the same file system. An existing file `to` is replaced. |
| `deleteFile(path: Text) -> Result<Bool> uses files`, `deleteDir(path: Text) -> Result<Bool> uses files` | Deletes a file, or an empty folder |
| `setFileMode(path: Text, mode: Int) -> Result<Bool> uses files` | Sets the rights of a file or folder: 493 for a program that everybody can run, 420 for a file that only its owner changes, 384 for one that only its owner reads. A new file has 420. |
| `linkTarget(path: Text) -> Result<Option<Text>> uses files` | What a symbolic link says, or `None` for a file or folder that is no link. Every other function follows links, apart from `deleteFile` and `renameFile`, so a program that unpacks foreign files or cleans up a folder asks this first. On Windows it is the whole path to which a link or a junction leads. |
| `createLink(path: Text, target: Text) -> Result<Bool> uses files` | Creates a symbolic link at `path` that says `target`. It never replaces anything, and the target need not be there. Windows and browsers refuse it. |
| `writeOutputTo(path: Text) -> Result<Bool> uses console, files` | Everything that this program writes to its output and as errors goes to the end of this file from now on, also what the programs write that it starts afterwards. A program that goes on beside the others keeps its messages this way. |
| `createDir(path: Text) -> Result<Bool> uses files` | Creates a folder together with the missing ones above it. `Ok(false)` means that it was there already. |
| `listDir(path: Text) -> Result<List<Text>> uses files` | The names in a folder in no special order, without `.` and `..`. A name that is not valid UTF-8 is an error that shows it. |
| `fileInfo(path: Text) -> Result<List<Int>> uses files`, `fileInfo(data: Bytes) -> Result<List<Int>> uses files` | The size, the time of the last change in milliseconds since 1970, 0 for a file, 1 for a folder or 2 for anything else, and the number of the user who owns it. The owner is 0 on Windows and in a browser. For what `fileBytes` gave it tells about the opened file, also when another one has its path by now. So time and content belong together. Bytes that are in memory by then, and those of an empty file, give an error. |
| `diskSpace(path: Text) -> Result<List<Int>> uses files` | How many bytes the disk with this file or folder holds, and how many of them this program can still use. A folder in memory such as `/dev/shm` answers too, and gives 0 for both when it has no limit. |
| `lockFile(path: Text, write: Bool) -> Result<Bool> uses files` | Waits until no other process or worker holds a lock on the file. Locks for reading share, a lock for writing is alone. It creates the file if needed. Use it around several steps that belong together, such as reading a file and writing it again. A process holds one lock at a time. |
| `tryLockFile(path: Text, write: Bool) -> Result<Bool> uses files` | The same without waiting. It gives `Ok(false)` while somebody else holds the lock, so that a second program can say that the file is in use. |
| `openFile(path: Text, write: Bool) -> Result<Int> uses files` | Opens a file and keeps it open, for programs that read or write many small parts of a large file, such as a database. The result is a number for the operations below. With `true` the file can be written, and a missing one is created. A program can have 32 of them. What is open before `serveHttp` all workers can use, and what a worker opens belongs to it alone until it ends. |
| `readAt(file: Int, offset: Int, count: Int) -> Result<Bytes> uses files` | A part of an open file, shorter at its end |
| `writeAt(file: Int, offset: Int, data: Bytes) -> Result<Bool> uses files` | Writes at this place of an open file, also behind its end. The data can still get lost with the power. |
| `syncFile(file: Int) -> Result<Bool> uses files` | Returns when everything written to an open file is on the disk. After an error nobody knows what is there, and every later call for this file fails as well, in all workers: end the program, and read the file again after its next start. |
| `openSize(file: Int) -> Result<Int> uses files`, `resizeFile(file: Int, size: Int) -> Result<Bool> uses files` | The size of an open file in bytes, and another one. What is added reads as zeros. |
| `reserveFile(file: Int, size: Int) -> Result<Bool> uses files` | Takes the first `size` bytes of an open file on the disk now, so that a later write into them does not find the disk full. The file grows if it is smaller, and what it had stays. |
| `closeFile(file: Int) -> Result<Bool> uses files` | Closes it. The end of the program does it as well. |
| `unlockFile() uses files` | Gives the lock back. The end of the process does it as well, and in a server the end of the request. |
| `workingDirectory() -> Text uses files`, `appDirectory() -> Text uses files` | The current folder, and the one of the executable. Both end with a slash. |

## The store

One file keeps texts by their keys. Every operation is atomic and on the disk when it returns, also with several processes. [How a store works](architecture.md#stores) tells what the file looks like and what happens after a crash.

| Operation | Meaning |
| --- | --- |
| `dbPut(path: Text, key: Text, text: Text) -> Result<Bool> uses database` | Stores a text under a key |
| `dbGet(path: Text, key: Text) -> Result<Option<Text>> uses database` | The text of a key, or `None` when the store or the key is not there |
| `dbDelete(path: Text, key: Text) -> Result<Bool> uses database` | Deletes a key. `Ok(false)` means that there was none. |
| `dbReplace(path: Text, key: Text, old: Text, new: Text) -> Result<Bool> uses database` | Stores the new text only if the key still has the old one. `Ok(false)` otherwise: read again and decide. |
| `dbBatch(path: Text, keys: List<Text>, texts: List<Text>) -> Result<Bool> uses database` | Stores several texts together, all or none. Both lists have the same length and at least one item. |
| `dbChange(path: Text, key: Text, expected: Option<Text>, keys: List<Text>, texts: List<Option<Text>>) -> Result<Bool> uses database`, `dbChange(path: Text, known: List<Text>, expected: List<Option<Text>>, keys: List<Text>, texts: List<Option<Text>>) -> Result<Bool> uses database` | Stores and deletes several texts together, as long as `key` still has the `expected` text or, for `None`, is missing. A `None` among the texts deletes its key. `Ok(false)` otherwise: read again and decide. With two lists instead, several keys have to hold what is expected, such as both accounts of a transfer. |
| `dbKeys(path: Text, prefix: Text, after: Text, limit: Int) -> Result<List<Text>> uses database` | Up to `limit` keys that start with `prefix` and stand behind `after`, in the order of their bytes. Give the last key of a page as `after` for the next one, and `""` for the first. It looks at every key, which takes about 5 ms for 100,000. A missing store has no keys. |
| `dbBackup(path: Text) -> Result<Bytes> uses database` | A checked copy of the store as one file, without old versions. The store stays in use meanwhile. |
| `dbRecover(path: Text) -> Result<List<Bytes>> uses database` | What can be saved of a damaged store: a new store as a file, then a text for each damaged part, none when nothing is missing. `duoryn db recover` does the same. |

## HTTP server

Start with `use http`. `handler` is a function `fn(Request) -> Response`.

| Operation | Meaning |
| --- | --- |
| `listen(port: Int) -> Result<Int> uses net` | Listens on this port of 127.0.0.1 and gives it back. 0 takes a free one. |
| `listenOn(host: Text, port: Int) -> Result<Int> uses net` | The same on another address. `"::"` takes visitors on all addresses with IPv6 and IPv4, `"0.0.0.0"` only those with IPv4. `listenOn("unix:/run/app.sock", 0)` takes a local socket that only programs on this machine reach. `listenOn("inherit:3", 0)` takes the open socket with this number from the program that started this one, such as systemd. While another program still uses the port, both wait for up to a second, so a restart needs no loop. |
| `serveHttp(handler, workers: Int) uses net`, `serveHttp(handler, workers: Int, seconds: Int) uses net`, `serveHttp(handler, workers: Int, seconds: Int, messages) uses net` | Answers requests with 1 to 65,536 processes until SIGTERM. A request may take 30 seconds or the given time, of which only the time with a processor counts while it [computes for long](language.md#requests-that-wait). `messages` is the name of a function `(Message)` for WebSocket. |
| `runEvery(millis: Int, job) uses net` | Before `serveHttp`: runs the function `job` in a process of its own, at once and then every so many milliseconds. Runs never overlap. |
| `wakeOn(name: Text) uses clock` | In a function of `runEvery`: the next run starts as soon as somebody calls `wake` with this name. Call it before you look for work, for up to seven names in a run. |
| `wake(name: Text) -> Bool uses clock` | Starts the next run of one function that waits for this name |
| `stopping() -> Bool uses clock` | Whether the server has been asked to stop. A long run of `runEvery` then comes to its end. |
| `requestHeader(name: Text) -> Text uses net` | A header of the current request in any letter case, or an empty Text |
| `requestHeaders(name: Text) -> List<Bytes> uses net` | All headers of this name |
| `requestSecure() -> Bool uses net` | Whether the current request has come with TLS, see `useCertificate` |
| `requestHeaderLines() -> List<Bytes> uses net` | All headers in their order, each as `name: value` with the name in lower case |
| `requestQuery() -> Text uses net` | The query without its question mark. The module `web` has `queryValue(name)`. |
| `requestNumber() -> Int uses net` | The number under which somebody else can answer the current request, 0 outside of one |
| `requestWaits(number: Int) -> Bool uses net` | Whether the request with this number still waits for `answerRequest` and its client is there |
| `holdAnswer(seconds: Int) uses net` | The current request stays open without a process after its handler has ended, until somebody answers it or for so many seconds. Then the client gets 504. What the handler returns is not sent. `answerLater(seconds)` of the module `http` does this and gives a `Response` to return, see [answers that come later](language.md#answers-that-come-later). |
| `answerNumber(number: Int, status: Int, type: Text, body: Bytes, headers: List<Bytes>) -> Bool uses net` | Answers the request with this number, from a handler or a function of `runEvery`. Each header is a line such as `Cache-Control: no-store`. False when the client has gone or has its answer already. When HTTP does not allow a header or the status, the client gets 500 and the log the reason. `answerRequest(number, response, headers)` of the module `http` takes a `Response` and headers as Text. |
| `holdRequests(until: Int) uses net` | No worker of this server begins with a request before `monotonicNanos()` has reached this time. The requests wait in their connections, take no process and begin afterwards in the order in which they came. Everything else goes on: requests that have begun, answers that come later, functions of `runEvery`, WebSockets, and new connections are accepted. Every handler and every function of `runEvery` can call it, and the last call counts, so 0 ends the pause. It also ends when the server is asked to stop. It is for pauses of milliseconds, because the times of `slowLimit` and `idleLimit` go on. |
| `requestTarget() -> Text uses net` | The path and the query exactly as sent |
| `requestArrived() -> Int uses net` | When the last bytes of this request came in, in the time of `monotonicNanos()`. So a handler can refuse a request that has waited too long, [as this example does](language.md#a-pause-for-new-requests). It is right to a few milliseconds over HTTP/1.1, HTTP/2 and TLS, and in a `messageHandler` for the last message of this client. When the client has sent more in the meantime, such as its next request, the time is that of the last bytes. For a local socket the server knows it while `holdRequests` lets requests wait. Otherwise, and outside of a request, it is the time of the call. |
| `requestAddress() -> Text uses net` | The address of the other end of the connection, such as `192.0.2.7` or `2001:db8::7`, and empty for a local socket. Whoever counts requests by IPv6 address should take only its first four groups, because a visitor usually has all addresses that begin with them. |
| `responseHeader(name: Text, value: Text) uses net`, `responseHeader(name: Text, value: Bytes) uses net` | Adds a header to the response. A name or a value that HTTP does not allow stops the request with the reason. Given as Bytes, the value may also have bytes from 128 on. `responseHeader("connection", "close")` makes this answer the last one: the server ends the connection behind it. |
| `responseHeaderLines(lines: List<Bytes>) -> Result<Bool> uses net` | Adds several headers, each as `Name: value`, or none of them when one is not allowed |
| `tryResponseHeader(name: Text, value: Text) -> Result<Bool> uses net`, `tryResponseHeader(name: Text, value: Bytes) -> Result<Bool> uses net` | The same with an error, for a value that comes from outside |
| `bodyLimit(bytes: Int) uses net`, `bodyLimit(bytes: Int, answered: Bool) uses net` | Before `serveHttp`: the largest body of a request, 1 MiB without this call and up to 1 GiB. The pool answers a larger one with 413. With `true` the handler gets the request without its body. |
| `idleLimit(seconds: Int) uses net` | Before `serveHttp`: how long a client may stay connected between two requests, 75 seconds without this call and up to a day. Behind a load balancer choose more than it does. When the server closes such a connection first, a request can meet the closing and get an error from the load balancer. |
| `stopLimit(seconds: Int) uses net` | Before `serveHttp`: how long requests, streams and jobs may go on after SIGTERM or SIGINT, 10 seconds without this call and up to a day. The server ends sooner when nothing is left. Whoever stops it has to wait as long: Docker takes 10 seconds without `--stop-timeout`, Kubernetes 30 without `terminationGracePeriodSeconds`. |
| `slowLimit(seconds: Int) uses net` | Before `serveHttp`: the patience with a client that owes something, 10 seconds without this call and up to a day. That is a new client without a first request, the rest of the headers or of a TLS handshake, the answer to a WebSocket ping, and a client that takes less than 4 KiB of what waits for it. A connection that `passOn` has joined gets three times as long for that. Higher values also let one who means harm hold a connection for longer. |
| `uploadLimit(seconds: Int) uses net` | Before `serveHttp`: the time for a whole request with its body, 60 seconds without this call and up to a day. Each 64 KiB that arrive add a second. Raise it when visitors with a slow line send large files. |
| `pingLimit(seconds: Int) uses net` | Before `serveHttp`: after how long the server asks a quiet WebSocket client for a sign of life, 30 seconds without this call and up to an hour. When none comes within `slowLimit`, the connection ends. A proxy in front that closes quiet connections needs a smaller value than its own. |
| `keepLimit(seconds: Int) uses net` | Before `serveHttp`: how long a connection to another server stays open for the next request, 60 seconds without this call and up to a day. Choose less than the other server does. |
| `headerLimit(bytes: Int) uses net` | Before `serveHttp`: the most that the first line and all headers of a request may have together, 16,384 bytes without this call and up to 1 MiB. A larger request gets 431. |
| `refusalBody(type: Text, body: Text) uses net` | Before `serveHttp`: the form of the answers that the server gives itself, such as 400 for a broken request, 413, 431, 500 after a stopped handler, 503 and 504. `{status}` in the body becomes the number and `{reason}` the words, such as `Bad Request`. So `refusalBody("application/json", "{\"error\":\"{reason}\"}")` answers with JSON. Without this call it is the reason as plain text. |
| `messageLimit(bytes: Int) uses net` | Before `serveHttp`: the largest message that a WebSocket client may send, 1 MiB without this call and up to 1 GiB. A larger one ends the connection with the code 1009. |
| `connectionLimit(connections: Int) uses net` | Before `serveHttp`: how many connections may be open at the same time, from 16 to 900,000. A new one above that closes the one that has been idle for the longest time. A few more can be open. Without this call it depends on the descriptors that the system allows, 57,312 at most. With it the program does not start when the system allows too few, and says how many it needs. One that `passOn` joins with another server counts twice. |
| `addressLimit(connections: Int) uses net` | Before `serveHttp`: how many connections one address may have open at the same time, from 1 to 900,000. A further one is closed without an answer, and a line on standard error names the address. Without this call nobody counts them. An IPv6 address counts with its first 64 bits. Not for a server behind a proxy, where all visitors have the address of the proxy. |
| `bufferLimit(bytes: Int) uses net` | Before `serveHttp`: how many bytes the server keeps for slow clients in all. Without this call that is 64 MiB, or four times `bodyLimit` or `messageLimit` when that is more. They are parts of requests that still come in, and the rest of answers and messages. Above the limit the client with the most bytes loses its connection, and the server says so in its log. Bodies from `fileBytes` do not count. |
| `bodyTooLarge() -> Bool uses net` | Whether the current request is such a one |
| `bodyInParts(rule) uses net` | Before `serveHttp`: a function from Request to Bool that is asked as soon as the headers of a request with a body are there. After `true` the handler begins at once, `body` of its request is empty, and `receiveBody` reads it. `bodyLimit` and `uploadLimit` do not hold for such a request. The rule cannot answer the request. |
| `receiveBody(max: Int, timeoutMillis: Int) -> Result<Bytes> uses net` | The next bytes of such a body, at most `max` and up to 16 MiB. Empty bytes mean that all of it has come. It waits only while nothing is there. The time limit of `serveHttp` starts anew after every 4 KiB. An error tells that the time is over, that the client has gone or that the body is broken. A handler that does not read everything can still answer, and then the connection ends. |
| `beginAnswer(number: Int, status: Int, type: Text, headers: List<Bytes>, length: Int) -> Bool uses net` | Starts an answer in parts for the request with this number, which then belongs to this process. The length is that of all parts together, or -1 when nobody knows it. For HEAD and a status without a body only the head goes out, and the parts are thrown away. `startAnswer` of the module `http` takes headers as `Text` and the length as `Option<Int>`. False when the client has gone or has its answer already. |
| `sendAnswer(number: Int, data: Bytes) -> Result<Int> uses net` | Sends the next part of an answer that this process has started, without waiting for the client. The result is how many bytes the client has not taken yet. They wait in the memory of the server, so send more only when it is 0. `waitConnections([], [number], millis)` tells when the client has room, and then `sendAnswer(number, bytes(0))` sends them on. An error when the client has gone, when it has taken nothing for the time of `slowLimit` or when the parts are longer than announced. The answer is over then. |
| `finishAnswer(number: Int, whole: Bool) -> Bool uses net` | Ends such an answer. The client still gets what waits for it. With `false`, or when bytes of the announced length are missing, it sees that the answer is not complete. The result is false when the client had gone or bytes were missing. |
| `startStream(status: Int, type: Text) -> Bool uses net`, `startStream(status: Int, type: Text, length: Int) -> Bool uses net` | Starts a response in parts. False when the client is gone. With the length of all parts together, a browser can show how much is left, and the time limit of `serveHttp` starts anew with each part, so a slow client can load a large file. An answer of another length then ends with an error. For a `HEAD` request call it with the length and send no parts: `startStream(200, "video/mp4", size)`. |
| `sendPart(data: Bytes) -> Bool uses net` | Sends the next part. False when the client is gone. |
| `sendTrailer(name: Text, value: Text) -> Bool uses net` | Adds a header behind the last part of an answer that `startStream` has begun without a length, for example a checksum. False when the client cannot get any, because it speaks HTTP/1.0 or has gone. Programs often do not show such headers, and browsers do not. |
| `clientGone() -> Bool uses net` | Whether the client has closed the connection |
| `sockets(tag: Text) -> List<Int> uses net` | The open WebSocket connections with this tag in all workers. `openSocket(request, tag)` of the module `web` accepts them. A connection that has ended is no longer in the list, so it also tells who is still there. |
| `sendSocket(id: Int, data: Text) -> Bool uses net`, `sendSocket(id: Int, data: Bytes) -> Bool uses net` | Sends a text or a binary message, as large as `bufferLimit` allows. False when the client is gone. What a slow client does not take at once waits in the server, so it never holds up the others. Only a function that handles a message waits, for the client of this message, once it has sent it more than 1 MiB. |
| `socketBacklog(id: Int) -> Int uses net` | How many bytes wait in the server for a slow client. A program that sends often can leave out messages for it. |
| `socketOpen(id: Int) -> Bool uses net` | Whether this connection is still there. No other one ever gets its number, so a program can keep it together with what belongs to the client. |
| `closeSocket(id: Int, code: Int) -> Bool uses net` | Closes one with a code: 1000 for a normal end, 1008 for a client that breaks a rule, 1011 for a fault of the server, or one of your own from 4000 to 4999 |
| `startSocket(key: Text, tag: Text) -> Bool uses net` | The last step of `openSocket`, which checks the request first |
| `addCounter(name: Text, n: Int) -> Bool uses net` | Adds to a total that all workers share. Up to 16,384 names of up to 240 bytes stay until the end, so no part of a name should come from a request. `false` for a name that found no place. |
| `readCounters() -> List<Text> uses net` | Lines of the form `name total` |
| `waitLimit(requests: Int) uses net` | Before `serveHttp`: how many requests may wait at the same time beside the workers, 1,024 without this call and up to a million. Each takes a process and about 135 KiB, so the memory of the machine and `ulimit -u` set the real end. When the system starts no more processes, the server says so in its log and goes on with those that it has. Requests that compute for long count as well. With 0 both keep their worker. See [requests that wait](language.md#requests-that-wait). |
| `joinConnection(id: Int, first: Bytes) -> Bool uses connect, net` | Sends `first` to the visitor and ties it to an open connection without TLS. As soon as the handler has ended, whatever one of them sends goes to the other, until one of them ends. For protocols that begin with an HTTP request, such as WebSocket. This holds no process, and the connection does not belong to the handler any more, so `closeConnection` gives `false` for it and does nothing. The handler returns any Response, which nobody gets. When the server is asked to stop, both end after three seconds without a byte. False means that nothing has begun: the visitor or the connection has gone, or so many connections stay open already that the rest of the descriptors is for other requests. `passOn` in the module `proxy` does all of it. |
| `waitingRequests() -> Int uses net` | How many requests wait or compute for long at this moment, see `waitLimit`. It reads one number, so a handler can call it for each request, for example to send new ones elsewhere. `poolState` and `serverState` look at every connection. |
| `heldRequests() -> Int uses net` | How many requests wait in their connections because of `holdRequests`. It reads two numbers, so a handler can call it for each request. |
| `poolState() -> List<Int> uses net` | The state of the server as 22 numbers. `serverState()` of the module `http` gives the same with names: workers with those that stand in for waiting ones, workers with a request, open connections, workers that died, what the server itself has answered with 400, 408, 413, 500, 503 and 504, clients that lost their connection because they took nothing for the time of `slowLimit`, because too much waited for slow clients, or because they did not answer a WebSocket ping, TLS handshakes that were finished and that failed, requests that wait or compute for long at this moment, its own answers with 431, the most processes, places for connections, those that WebSockets can take, open WebSockets of `openSocket`, and pairs of `joinConnection` |

## Connections

Applications use `fetch` from the module `client`, `pgSelect` and `pgQuery` from `postgres`. These operations are for other protocols, see `dial` in `client`, and for servers with a protocol of their own.

| Operation | Meaning |
| --- | --- |
| `openConnection(address: Bytes, datagram: Bool, name: Text, timeoutMillis: Int) -> Result<Int> uses connect` | Connects to a socket address. The name groups connections that are used again. With a time limit of 0 it does not wait until the connection stands. |
| `openListener(host: Text, port: Int) -> Result<Int> uses net` | Listens for a protocol of your own, on an address and port or on `unix:/path` with port 0. See [servers with their own protocol](language.md#servers-with-their-own-protocol). |
| `acceptConnection(id: Int) -> Result<Option<Int>> uses net`, `listenerPort(id: Int) -> Int uses net` | The connection of the next one who waits at a listener, or None, and the port of the listener |
| `openDatagrams(host: Text, port: Int) -> Result<Int> uses net` | Takes UDP packets at this address and port. The module `udp` has easier names for these three. |
| `receiveDatagram(id: Int, timeoutMillis: Int) -> Result<List<Bytes>> uses connect` | The address of the sender and the contents of the next packet, or no items when the time is over |
| `sendDatagram(id: Int, address: Bytes, data: Bytes) -> Result<Bool> uses connect` | Sends a packet of up to 65,507 bytes. Nobody tells whether it arrives. |
| `numericAddress(host: Text, port: Int) -> Bytes`, `addressText(address: Bytes) -> Text` | The socket address of `192.0.2.7` or `2001:db8::7` with a port, empty for a name or anything else, and the text of such an address without the port |
| `keptConnection(name: Text, limit: Int, timeoutMillis: Int) -> Result<Int> uses connect` | An open connection of this name that nobody uses. It has just been looked at: one that the other side has closed, or that has sent something that nobody asked for, is closed and never given out. With `limit` open ones it waits for the next, and 0 tells to open a new one. |
| `keepConnection(id: Int) -> Bool uses connect`, `closeConnection(id: Int) -> Bool uses connect` | Hands a connection back for the next use, or closes it |
| `keepConnection(id: Int, speaks: Bool) -> Bool uses connect` | With `true` the other side may send something while nobody uses the connection, as with HTTP/2. Without that, such a connection is closed instead of used again. |
| `sendData(id: Int, data: Bytes, timeoutMillis: Int) -> Result<Bool> uses connect` | Sends all of it. It does not look whether an answer has begun already, `receiveData` gives that afterwards. A server that answers early and stops reading, such as one that finds an upload too large, lets this end with an error. |
| `sendSome(id: Int, data: Bytes, from: Int) -> Result<Int> uses connect` | Sends what fits without waiting, from this position on, and returns the next position |
| `waitConnections(receiving: List<Int>, sending: List<Int>, timeoutMillis: Int) -> List<Int> uses connect` | Waits until one of several connections can go on and returns all that can, or none when the time is over |
| `watchConnection(id: Int, receiving: Bool, sending: Bool) -> Bool uses connect`, `watchedConnections(timeoutMillis: Int) -> List<Int> uses connect` | The same for a process with thousands of connections. The first one says what this process wants to hear about from now on, nothing with twice `false`, and the second one waits and gives up to 128 connections that can go on. It costs as much for ten thousand quiet ones as for one. With TLS, contents can be in memory already, where it does not see them, so call `receiveData` until it says `timed out`. |
| `askConnection(id: Int, data: Bytes, max: Int, timeoutMillis: Int) -> Result<Bytes> uses connect` | Sends all of `data` and gives the first bytes that come back, none when the other side ends without an answer. The time counts for both together. When the answer begins before all of `data` has gone out, the rest is not sent and is lost. So use it for small messages and for a server that reads the whole message before it answers. For one that answers while it still reads, such as a server that sends an upload back, use `sendData` and `receiveData`. A request with `Expect: 100-continue` needs two calls: the headers first, and the body after the `100`. The errors are `the client has gone`, at once and only when `clientGone()` is true, `timed out`, `connection lost` and `connection is not open`. After an error, no answer or one that came too early, `keepConnection` closes the connection and gives `false`. The other side may have got the request all the same, so do not repeat one that changes something. |
| `receiveData(id: Int, max: Int, timeoutMillis: Int) -> Result<Bytes> uses connect` | The next bytes, none at the end. With a time limit of 0 only what is there already. |
| `markConnection(id: Int, place: Int, number: Int) -> Bool uses connect`, `connectionMark(id: Int, place: Int) -> Int uses connect` | 256 numbers beside a connection for whoever borrows it next |

## Windows of a program for Windows

Most programs take the module `ui` or `window`, which work on every system. They stand on these operations, which work in a program that `duoryn build --target windows` makes. Anywhere else `systemWindow` gives an error.

| Operation | Meaning |
| --- | --- |
| `systemWindow(title: Text, width: Int, height: Int) -> Result<Int> uses connect` | Opens a window whose inside has this size in pixels of the screen, and gives its number |
| `systemEvents(id: Int, timeoutMillis: Int) -> List<Int> uses connect` | What has happened in the window, six numbers for each event. Without anything new it waits up to so many milliseconds, or as long as it takes with -1, and gives an empty list when the time is over. The first number is the kind and the others depend on it: 1 a key goes down and 2 up, with its number in Windows, 1 for Shift and 2 for Control and 4 for Alt, its place on the keyboard and the character that it writes without others, 0 for none. 3 the pointer moves to x and y. 4 it leaves. 5 a button goes down and 6 up, with x, y, 1 for the left one, 2 for the middle or 3 for the right one, and 2 for a double click. 7 the wheel turns at x and y, to the right and down, 120 for a step. 8 the inside has another width and height. 9 the window needs its picture again. 10 the keyboard belongs to it with 1, or to another one with 0. 11 the user wants to close it. 12 the user has written the character with this number in Unicode. It comes behind the key. 13 the window has come to a screen with so many pixels for 96 points. 15 files were dropped at x and y, see `systemDropped`. With -1 as `id` it waits for an event of any window, gives an empty list, and leaves the event for the call with that window. |
| `systemPicture(id: Int, pixels: Bytes, width: Int, x: Int, y: Int, columns: Int, rows: Int) -> Bool uses connect` | Shows a part of a picture at the same place of the window. Its rows have `width` pixels with 4 bytes: blue, green, red and one that does not count. False when the part is not inside the picture or the window is gone. |
| `systemChange(id: Int, what: Int, value: Int, text: Text) -> Bool uses connect` | Changes one thing: with 1 the title, with 2 the form of the pointer by its number in Windows such as 32512 for the arrow, with 3 a dark frame for the value 1, with 4 the smallest size of its inside, as the width plus 4294967296 times the height. 5 puts the text on the clipboard, 6 closes the window, 7 brings it to the front, 8 with the value 1 lets the user drop files on it, and 9 gives it a form: 0 as the user has made it, 1 as large as possible, 2 over the whole screen, 3 only in the bar and 4 nowhere. 10 moves it: the value has x, y, the width and the height with 16 bits each. 11 tells where the text of an input method appears, as x plus 65536 times y plus 4294967296 times the height of the cursor, and with -1 the keys come without one. |
| `systemIcon(id: Int, size: Int, pixels: Bytes) -> Bool uses connect` | The picture of the window in its frame and in the bar of the desktop, a square with 4 bytes for each pixel: blue, green, red and how solid it is |
| `systemClipboard(id: Int) -> Text uses connect` | The text on the clipboard, empty without one |
| `systemStart(name: Text, words: Text, timeoutMillis: Int) -> Bool uses connect`, `systemStarted() -> Text uses connect` | True when no other program on the desktop of the user has asked with this name and still runs. Otherwise that one gets the words, and false means that it has them. When it does not take them in time, the answer is true. The second one gives the words of all later starts since the last call, one behind the other. They wake `systemEvents` as an event of the kind 14 for any window. |
| `systemPlace(id: Int) -> List<Int> uses connect` | x, y, width and height of the window with its frame when it has its usual size, and its form now as in `systemChange` with 9. Empty when it is closed. |
| `systemBar(id: Int, what: Int, size: Int, pixels: Bytes, text: Text) -> Int uses connect` | The picture of the program in the bar of the screen: with 1 it is a square of this size with pixels as for `systemIcon`, and the text stands there for the pointer, 0 takes it away, and 2 shows a notice beside it with the first line of the text as its title. 0 means that it did not work. With 3 each line of the text is a choice of a menu at the pointer, and the result is the number of the chosen one, 0 without one. An event of the kind 16 tells of a click on the picture, 1, one with the right button, 2, and one on the notice, 3. |
| `systemDropped() -> Text uses connect` | The files that the user has dropped on a window since the last call, one in each line. An event of the kind 15 comes with them. |
| `systemValue(key: Text, name: Text) -> Text uses files`, `systemValue(key: Text, name: Text, value: Text) -> Bool uses files` | A text in the registry: what the user has there, otherwise the computer, and empty without one. The other form writes one for the user. The key is a path such as `"Software\\my-notes"`, and the name `""` stands for the default of the key. |
| `systemForget(key: Text, name: Text) -> Bool uses files` | Takes a text of the user away. A key goes with its last text when no other key is below it. |
| `systemShortcut(path: Text, program: Text) -> Bool uses files` | Writes a file ending in `.lnk` that starts a program, such as an entry of the menu, and tells the desktop to look again at what the registry says. An empty program only does the second. Both paths are complete and have `\`. |
| `systemScreen() -> List<Int> uses connect` | How many pixels the screen has for 96 points, its width and its height, and 1 when the user wants movements, otherwise 0 |

## Other programs and parallel work

| Operation | Meaning |
| --- | --- |
| `runProgram(words: List<Text>, variables: List<Text>, folder: Text, input: Bytes, timeoutMillis: Int, limit: Int) -> Result<List<Bytes>> uses process` | Runs a program without a shell. The module `process` has the simpler `outputOf` and `runCommand`. |
| `startProgram(words: List<Text>, variables: List<Text>, folder: Text, input: Bytes, outlives: Bool) -> Result<Int> uses process`, `programEnded(id: Int) -> Int uses process`, `endStarted(id: Int, atOnce: Bool) -> Int uses process` | Starts a program that goes on beside this one, and looks after it. The module `process` has the simpler `startCommand`, `statusOf` and `stopCommand`. |
| `replaceProgram(words: List<Text>, variables: List<Text>, folder: Text) -> Result<Int> uses process` | Puts another program in the place of this one. The module `process` has the simpler `becomeProgram`. |
| `talkProgram(words: List<Text>, variables: List<Text>, folder: Text, outlives: Bool) -> Result<List<Int>> uses connect, process` | Starts a program and gives its number and a connection to its input and output. The module `process` has the simpler `startTalk`. |
| `confineProgram(paths: List<Text>, uses: List<Int>, ports: List<Int>, limits: Int, memory: Int) -> Result<Bool> uses process` | Limits this program, and all that it starts, to some files and ports for ever. The module `process` has the simpler `confine`. |
| `endConfined() -> Result<Bool> uses process` | Ends at once all other programs that run inside the walls that `confine` has put around this one, also those that hide from it as a program in the background. An error in a program that has not confined itself. |
| `processors() -> List<Int> uses process` | The numbers of the processors that this program may run on. Their count is how much can go on at the same time, also when the machine or the container has more of them. |
| `useProcessors(numbers: List<Int>) -> Result<Bool> uses process` | From now on this process runs only on these processors, and so does all that it starts afterwards. So a server takes a fixed part of a machine and leaves the rest to others. An error when the system has none of them for this program. |
| `items.parallelMap(work) -> Result<List<V>>`, `items.parallelMap(work, timeoutMillis: Int) -> Result<List<V>>`, `items.parallelMap(work, timeoutMillis: Int, processes: Int) -> Result<List<V>>` | The results of the function `work` for all items, [worked out on all processors](language.md#parallel-work) or by at most so many processes. The function has one parameter and may give a value of any type. It can use every permission except `input`, `net`, `connect`, `process` and `executable`, and the function around it needs the same. The default limit is 30,000 ms. |
| `together(functions) -> List<V>`, `together(functions, atOnce: Int) -> List<V>` | The results of several functions without parameters, in their order. While one [waits for a server or a time](language.md#waiting-for-several-things), the others go on. At most 32 are at work at the same time, or `atOnce`. |
| `items.togetherMap(work) -> List<V>`, `items.togetherMap(work, atOnce: Int) -> List<V>` | The same with one function for all items. It needs the permissions of `work`. |

## Digests and keys

The module `crypto` has easier names for these, such as `sha256`, `passwordHash` and `encryptBytes`.

| Operation | Meaning |
| --- | --- |
| `crc32c(data: Bytes) -> Int`, `crc32c(data: Bytes, before: Int) -> Int` | The checksum CRC-32C, which finds damage in files and messages but protects against nobody. With the checksum of what came `before`, it goes on from there. |
| `digest(bits: Int, data: Bytes) -> Bytes` | SHA-2 with 256, 384 or 512 bits |
| `keyedDigest(bits: Int, key: Bytes, data: Bytes) -> Bytes` | HMAC with the same digests |
| `stretchedKey(password: Bytes, salt: Bytes, rounds: Int) -> Bytes` | PBKDF2 with HMAC-SHA-256 |

## Vectors

| Operation | Meaning |
| --- | --- |
| `packedDot(a: List<Float>, b: List<Float>) -> Float` | The sum of the products. Lists of different length stop the program. |
| `bytes32(numbers: List<Float>) -> Bytes`, `floats32(data: Bytes) -> List<Float>` | Numbers as they stand in vectors and model files, with 32 bits each, little end first, and back. A number gets the nearest one of that size, and one that is too large becomes infinite. |
| `dot32(a: Bytes, b: Bytes) -> Float` | The same for numbers of 32 bits in Bytes |
| `dot8(a: Bytes, b: Bytes) -> Int`, `dot8At(matrix: Bytes, offset: Int, vector: Bytes) -> Int` | The exact sum of the products of numbers of 1 byte, from -128 to 127 |
| `dot32At(matrix: Bytes, offset: Int, vector: Bytes) -> Float`, `dot32Rows(matrix: Bytes, vector: Bytes) -> List<Float>` | One row of a matrix with a vector, and all of its rows |

## Memory

| Operation | Meaning |
| --- | --- |
| `memoryLive() -> Int`, `memoryPeak() -> Int` | The bytes that all Bytes and texts hold now, and the most so far. Lists, records and maps do not count. |
| `memoryUsed() -> Int` | The memory that the program has from the system now for all its values, also lists, records and maps, in whole pages. A program that takes in what others send can look at it and refuse before the memory of the machine is full. |
| `exchange(variable, value: T) -> T uses workspace` | Gives a [variable of the process](language.md#variables-of-the-process) this value and returns the one before |
| `memoryCopied() -> Int`, `memoryShared() -> Int` | How many bytes were copied so far, and how many slices share |

## The machine itself

For [programs without a system](language.md#programs-without-a-system), built with `--target kernel`. A wrong value for a register of the processor or a device can stop the machine.

| Operation | Meaning |
| --- | --- |
| `portRead(port: Int, size: Int) -> Int uses machine`, `portWrite(port: Int, size: Int, value: Int) uses machine` | A port of the processor with 1, 2 or 4 bytes |
| `deviceRead(address: Int, size: Int) -> Int uses machine`, `deviceWrite(address: Int, size: Int, value: Int) uses machine` | 1, 2, 4 or 8 bytes of a device at this address of the machine, in one step. Writing into the normal memory of the machine stops the program, because its own values stand there. |
| `deviceBytes(address: Int, count: Int) -> Bytes uses machine`, `devicePut(address: Int, data: Bytes) uses machine` | The same for many bytes, such as a picture on the screen |
| `deviceMemory(size: Int) -> Result<Int> uses machine` | Memory for a device that reads and writes it by itself, such as a disk, a network card or USB. It gives the address, a multiple of 4,096, where so many bytes stand behind each other as zeros. `deviceRead`, `deviceWrite`, `deviceBytes` and `devicePut` reach them. It stays until the machine stops. |
| `controlRegister(number: Int) -> Int uses machine`, `setControlRegister(number: Int, value: Int) uses machine` | Control register 0, 3 or 4, and a new value for 0 or 4. The bits that the program needs itself stay set. |
| `modelRegister(number: Int) -> Int uses machine`, `setModelRegister(number: Int, value: Int) uses machine` | A register that depends on the model of the processor. A number that it does not have stops the program. |
| `processorFacts(leaf: Int) -> List<Int> uses machine` | What the instruction CPUID tells: EAX, EBX, ECX and EDX |
| `machineMemory() -> List<Int> uses machine` | The bytes of memory that the machine has for programs, and how many of them are free |
| `bootScreen() -> List<Int> uses machine` | The screen after a start under UEFI: the address of its points, the width, the height, and how many points the memory has for each row, of 4 bytes each. Nothing for a screen that shows letters itself, such as that of QEMU with `-kernel`. |
| `screenWrite(row: Int, column: Int, text: Text, color: Int) uses machine` | Writes at this place of the 25 rows with 80 columns, also where letters are drawn from points. The color has the number of the letters, 0 to 15, plus 16 times that of the ground: 1 is blue, 2 green, 4 red, sums of them their mixtures, and 8 more is brighter. |
| `bootLine() -> Result<Text> uses machine` | The line of text that the loader gives to the program |
| `bootFiles() -> Int uses machine`, `bootFile(i: Int) -> Bytes uses machine` | How many files the loader has put into memory, and the contents of one, from 0 on |
| `interruptLine(line: Int, on: Bool) uses machine` | Whether the program wants the interrupts of this line, 1 to 15 without 2. At first it wants none. |
| `nextInterrupt(millis: Int) -> Int uses machine` | The line of the next interrupt, or -1 when none comes in this time. The same line stays silent until the next call, so there is time to look after the device. In `together` the other tasks go on meanwhile. |
| `userOpen() -> Result<Int> uses machine`, `userClose(user: Int) uses machine` | A new user with an empty memory of its own, and its end, which gives all its memory back |
| `userMap(user: Int, address: Int, size: Int, rights: Int) -> Result<Bool> uses machine`, `userUnmap(user: Int, address: Int, size: Int) uses machine` | Gives a user memory with zeros at this address, in whole pages of 4,096 bytes, and takes it away. Rights are 0 to read only, 1 to write, 2 to run code and 3 for both. Addresses go from 4,096 up to 0x7F8000000000. |
| `userRead(user: Int, address: Int, count: Int) -> Result<Bytes> uses machine`, `userWrite(user: Int, address: Int, data: Bytes) -> Result<Bool> uses machine` | Copies bytes out of the memory of a user or into it, also where the user itself may only read. An error when it has no memory there. |
| `userRegister(user: Int, number: Int) -> Int uses machine`, `setUserRegister(user: Int, number: Int, value: Int) uses machine` | Its registers: 0 to 7 are RAX, RBX, RCX, RDX, RSI, RDI, RBP and RSP, 8 to 15 are R8 to R15, 16 is the address of the next instruction and 17 the flags |
| `userRun(user: Int, millis: Int) -> List<Int> uses machine` | Lets the user go on, and gives three numbers when it stops: `[1, number, 0]` when it calls the system with SYSCALL, `[2, fault, detail]` for a fault of the processor, where the detail of fault 14 is the address, and `[0, 0, 0]` when the time is over or an interrupt waits. The next call goes on at the same place. |

## Tools for compilers

| Operation | Meaning |
| --- | --- |
| `workGet(i: Int) -> Int uses workspace`, `workSet(i: Int, value: Int) uses workspace` | One of 8,388,608 numbers of the process, which start with 0. A program whose `main` also has the permission `executable` has 268,435,456 unless the system refuses such a range. Its number 8,388,607 starts with how many there are. They need memory only where the program uses them. |
| `shareWork(from: Int, count: Int) uses workspace` | Makes a range of them common to this process and all that it starts later, such as the workers of a pool. They start with 0, and both arguments are multiples of 512. Changes that belong together need `lockFile`, and a worker can end between two of them. |
| `workAdd(i: Int, n: Int) -> Int uses workspace`, `workSwap(i: Int, old: Int, new: Int) -> Bool uses workspace` | Steps on a cell that no other process can divide: add and give the new number, or store `new` only when the cell still has `old` |
| `workWait(i: Int, value: Int, millis: Int) -> Bool uses workspace`, `workWake(i: Int) uses workspace` | Sleeps until a shared cell no longer has this value, `false` when the time is over first. `workWake` wakes all processes that wait for the cell. |
| `workBytes(from: Int, count: Int) -> Bytes uses workspace`, `workStore(from: Int, data: Bytes) uses workspace` | Copies bytes out of cells or into them, eight for each cell |
| `shareMemory(size: Int) -> Result<Bool> uses workspace` | Bytes that this process and all that it starts later have in common, up to 64 TiB, once for each program and before `serveHttp`. They start as zeros and need memory only where they are used. |
| `sharedInt(at: Int) -> Int uses workspace`, `sharedNumber(at: Int, size: Int) -> Int uses workspace` | A number at any place of it, lowest byte first: one of 8 bytes, or one of 1 to 7 bytes without a sign |
| `setSharedInt(at: Int, value: Int) uses workspace`, `setSharedNumber(at: Int, size: Int, value: Int) uses workspace` | Writes such a number. Others see writes in the order in which they were made, but a read behind a write can come before it: when two processes each write something and then look at what the other one has written, both have to write with `sharedAdd` or `sharedSwap`. |
| `sharedAdd(at: Int, n: Int) -> Int uses workspace`, `sharedSwap(at: Int, old: Int, new: Int) -> Bool uses workspace` | Steps on such a number of 8 bytes that no other process can divide: add and give the new number, or store `new` only when `old` is still there. The place is a multiple of 8. |
| `sharedWait(at: Int, value: Int, millis: Int) -> Bool uses workspace`, `sharedWake(at: Int) uses workspace` | Sleeps until the number there is no longer this value, `false` when the time is over first. `sharedWake` wakes all who wait there, also in programs that were started separately. The place is a multiple of 8. A handler that sleeps there is a [request that waits](language.md#requests-that-wait), so others are answered in the meantime. |
| `mapShared(file: Int, start: Int, at: Int, count: Int) -> Result<Bool> uses files, workspace` | Puts this part of an open file at `at`. All programs that do the same with this file have the part in common, each at a place of its own, and what one writes the others see at once. A file that is open for reading only gives a part that this process can only read. It needs no `shareMemory`, so a handler can do it too. All three numbers are multiples of 4096, and `closeFile` afterwards is fine. Do not make the file shorter while a program uses it, because the system ends whoever reads behind its end. The same happens when the file lies in memory or on a disk that is full: a page is taken only when somebody writes to it, so ask `diskSpace` before you write much. |
| `unmapShared(at: Int, count: Int) -> Result<Bool> uses workspace` | Takes back what `mapShared` has put here, so another file can come to this place. Until then the part has zero bytes that only this process and those it starts share. Both are multiples of 4096. |
| `sharedBytes(at: Int, count: Int) -> Bytes uses workspace`, `setSharedBytes(at: Int, data: Bytes) uses workspace` | Copies bytes out of it or into it |
| `compareShared(at: Int, count: Int, data: Bytes) -> Int uses workspace` | -1, 0 or 1: whether these bytes sort before `data`, are the same or sort behind it, without a copy |
| `dot32Shared(at: Int, vector: Bytes) -> Float uses workspace` | `dot32` of the numbers that stand there with a vector, without a copy |
| `dot8Shared(at: Int, vector: Bytes) -> Int uses workspace` | `dot8` of the numbers that stand there with a vector, without a copy |
| `sharedCrc32c(at: Int, count: Int) -> Int uses workspace`, `sharedCrc32c(at: Int, count: Int, before: Int) -> Int uses workspace` | The CRC-32C of these bytes, see `crc32c` |
| `moveShared(from: Int, to: Int, count: Int) uses workspace` | Copies bytes inside of it, also when both parts overlap |
| `clearShared(at: Int, count: Int) uses workspace` | Sets these bytes to zero |
| `dropShared(from: Int, count: Int) uses workspace` | The same for whole pages, and the system gets their memory back until somebody writes there again. Both are multiples of 4096. |
| `largePages(at: Int, count: Int) -> Bool uses workspace` | Puts the used pages of this part together into pages of 2 MiB, which makes reads at random places of a large part faster. False when the system has none, for example before Linux 6.1. Call it once a part is filled, it copies all of it. |
| `sealMemory(from: Int, count: Int) uses workspace` | From now on this process and all that it starts can only read this part, and nothing undoes that. Both are multiples of 4096. A process can seal 256 separate parts, and parts that touch count as one. |
| `readShared(file: Int, offset: Int, at: Int, count: Int) -> Result<Int> uses files, workspace`, `writeShared(file: Int, offset: Int, at: Int, count: Int) -> Result<Bool> uses files, workspace` | Reads from an open file into the shared memory, with the number of bytes that were there, or writes from it into the file |
| `writeExecutable(path: Text, image: Bytes) -> Result<Bool> uses executable` | Writes a new executable file |
| `launchBuild(image: Bytes, skip: Int) uses executable` | Replaces this process with an executable and skips so many arguments |
| `testImage(image: Bytes) -> Int uses executable` | Runs one in a child process and returns its status as the system gives it: 0 for success, 256 times the exit code, or the number of the signal |
| `forkWait() -> Int uses executable` | 0 in a copy of this process. The original waits and gets 1 after success and -1 after a failure. |
| `activateSlot(root: Text, slot: Text) -> Result<Bool> uses files` | Switches the link of an installation to another version |
