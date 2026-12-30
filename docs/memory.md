# What survives a computation

A variable can still be useful after most of its storage becomes unnecessary. Duoryn separates the **length and indexing of a value** from **the bytes needed for its remaining operations**.

```duoryn
fn main() {
    let packet = bytes(65536, 65)
    var total = 0
    for b in packet { total += b }
    assert(total == 4259840)
    assert(memoryLive() == 2)
    retains packet <= 2B
    print(packet.len)
    print(packet[0])
    print(packet[packet.len - 1])
}
```

The loop reads every byte. On the loop exit the compiler knows that two positions and the length suffice. It emits a small table holding the original positions and their values. The runtime releases the old storage when the last reader finishes. Removing the optional `retains` statement leaves the same automatic behavior here.

The [larger example](../examples/future.duo) repeats this experiment with a 64 MiB packet and a second allocation. Its peak live payload is 67,108,874 bytes: the second packet, the two bytes of the first one and the eight digits of a number while `print` writes them. This excludes metadata, allocator rounding and executable code. The operating system can measure the resident memory of the entire process separately.

## Two kinds of contract

| Syntax | Guarantee |
| --- | --- |
| `fn header(b: Bytes) -> Bytes retains 16B` | Every successful return has a backing payload of at most 16 bytes. |
| `retains b <= 2B` | At this statement the compiler must prove a limit of two retained payload bytes for this binding, including outstanding aliases. |

Both forms accept `B`, `KiB` and `MiB`. A contract concerns retained storage at its boundary. A scan may allocate and release a much larger temporary. Other independent values and memory allocated by subsequent operations have their own lifetimes.

### A result limit

```duoryn
fn header(body: Bytes) -> Bytes retains 16B {
    return body.take(16)
}
```

An empty body returns an empty prefix. The compiler checks all return paths and the runtime checks the result length. Returning the unbounded input directly produces `E301`.

The compiler can use literal byte lengths, known nonnegative sizes, immutable bindings, fixed slice endpoints, sums of known lengths and explicit callee contracts. It also infers simple return bounds from all branches of a callee before final code generation. A mutable binding or a parameter of unknown size needs additional evidence, such as a call to `take`.

### A limit inside a function

A local checkpoint accepts a fresh `bytes(...)` value or an exclusive parameter. A parameter with a checkpoint also constrains each direct call site. Pass a fresh buffer or a proven final use of a fresh binding. The compiler checks earlier uses, including arguments still on the stack. Outstanding snapshots, unknown origins, possible escapes, reassignment and loop back edges can prevent a proof even if a programmer knows more about the data.

```duoryn
fn main() {
    let data = bytes(65536, 7)
    let alias = data
    retains data <= 1B
    print(data[0] + alias[12])
}
```

This example is rejected with `E304`. The alias still needs its own view. With the checkpoint removed the program runs normally. The runtime also checks exclusive ownership when executing an explicit projection.

## What the compiler can prove

The [analysis pass](../src/demand.duo) assigns distinct identities to typed bindings and records their uses. It follows direct calls through concrete parameter types. At an eligible boundary it collects positions reachable in the remaining program. Overlapping positions count once. The callee and caller must agree about the original indexes.

| Future use | Required storage |
| --- | --- |
| `b.len` or `len(b)` | Logical length only |
| `b[7]` | Position 7, when in bounds |
| `b[b.len - 1]` | Last position, shown as `-1` by the compiler |
| `b.slice(4, 7)` | Positions 4, 5 and 6 |
| `b.take(3)` | Up to the first three bytes |
| `b[i]` with an unknown index, full traversal, future write or escape | Keep the full view |
| `event.id` after the last use of `event.payload` | An exclusive record can release the payload field independently |

Negative offsets in an explanation describe positions measured from the end. Source-level negative indexing remains invalid. Projection skips positions outside the actual length. An invalid access still traps at the original expression, so a branch that never runs cannot cause an early failure.

Automatic decisions run at selected statement boundaries after broad uses, at conditional entrances, on loop exits and before direct buffer declarations. On a conditional edge, the compiler can exclude the opposite arm. It keeps outer bindings intact across loop iterations. Direct calls are followed to a bounded depth of eight with a 512-visit budget. The current analysis tracks up to 64 distinct positions. Unknown cases keep the full view. A checkpoint can also succeed when the original size already fits the limit.

Automatic byte projection skips small buffers up to 2,016 bytes and preserves allocation-free execution. A forced reduction can allocate metadata and therefore cannot generally appear in a `noalloc` function. A small record keeps its fixed shape while releasing unneeded managed children. Other consumers of the record prevent that optimization.

## Peak and aggregate contracts

A declaration such as `fn main() peak 8MiB` bounds the total tracked mappings live in this process while the function runs. It includes caller allocations, areas for small blocks, mapped database data and parallel result mappings. The compiler rejects a direct known buffer request larger than the cap with E306. Dynamic requests are checked before acquiring or extending mapped storage. A violation terminates the current process. A callee can tighten a caller’s budget. Its normal return restores the previous cap. The cap excludes the executable, kernel buffers, stack, compiler workspace and memory of separate processes. Use operating system limits as well. `memoryPeak()` measures payload, whereas `peak_mapped_bytes` in profile output tracks mappings.

Return contracts for lists and records count eight bytes per logical element or field, plus the recursively known retained content of managed children. Aliases count once per appearance. Spare capacity and allocator metadata are excluded. For example, `["a", "bc"]` has a logical bound of 19 bytes. Unknown list growth or an unbounded field prevents a proof. These are compile-time bounds. Use `peak` for allocation control. See [examples/log-reader.duo](../examples/log-reader.duo).

An automatic checkpoint can keep a byte selected by an already initialized, immutable integer local. The proof requires a single live index binding in the same scope. A new binding reusing its stack slot cannot match. Invalid positions leave the value intact so that faults occur at the actual read. Multiple dynamic positions, unresolved calls and mutations retain the full view. Explicit byte-position proofs still require static evidence.

## Storage and snapshots

- Blocks of up to 15,296 bytes have one of 36 sizes. Those of one size stand together in areas of 64 KiB, which take memory only as far as they are used. Each area begins at another distance from the start of a page, so that many blocks of the same size spread over the whole cache of the processor. The last area of a size stays when it becomes empty.
- Released areas and blocks up to 256 KiB wait for the next request, up to 1 MiB plus an eighth of all mappings. While a program repeats work it had done within the last second, up to 64 MiB may wait. A large block that waits gives only as many pages as somebody asks for. The rest stays right behind them, so a list or text that goes on growing there needs no copy. A server worker returns everything beyond a small rest after 100 ms without work.
- Memory from an earlier use is cleared before a program can see it, unless new contents overwrite all of it.
- A fresh large buffer has a 32-byte descriptor and a contiguous mapping. Large dense fills request Linux transparent huge pages where available. Zero-filled mappings stay demand-paged.
- A slice of up to 32 KiB is a copy, because sharing its pages takes longer. When nobody else holds the source, a slice with at least half of its memory takes over this memory and copies nothing if it begins at 0. Otherwise the bytes move to the front, up to 256 KiB of them. Other slices share the pages of their source.
- Slices can share aligned physical ranges. The runtime splits its interval records only at actual sharing boundaries. A per-span cursor avoids traversing earlier intervals on sequential slices. It resets on a split or backing change. Small slices and partial edges can be copied. A small surviving range can outlive the original mapping independently.
- A write to Bytes that another variable shares copies up to 256 KiB at once. Larger buffers are copied page by page, and completely once they consist of 48 parts. Direct reads of a live local borrow the binding without updating its consumer count. Shared descriptors and physical intervals still count owners for safe snapshots.
- An assignment to a part such as `bank.accounts[k].balance -= 5` follows the path from the variable and changes the last value in place. A value on the path that another variable still holds is copied first, one level at a time, and everything beside the path stays shared. The last read of a variable passes its reference on, see [when a value is copied](#when-a-value-is-copied).
- A unique text or byte prefix can grow within its slot or extend a mapping. A list uses eight bytes for each number, text or other element, and its descriptor tells whether it owns them. Records with 1 to 16 fields that are all `Int`, `Bool`, `Float` or enums without values stand in the list itself, field after field, with eight bytes for each field and no object of their own. Reading a field of such an item, changing it and going through the list cost as much as in a list of numbers. An item that leaves as a whole, to a map, to a field or to a function that stays a function, becomes a record of its own. Enums stand in their list in the same way when their variants have at most 15 values each and all of them are plain: first the number of the variant, then room for the values of the largest one. Any other record or enum value in a list is an object behind a pointer. A record with one managed field uses the child representation while preserving its distinct type. An enum without values is a plain number, one with values a record that starts with the number of its variant. When all of these values are plain and at most 15 for each variant, all variants have a record of the same size, and the unused words are 0. A variant without values is one constant for the whole program. Each field of another record takes eight bytes, and a word in front of every 64 fields has a bit for each one whose value the record owns. An Option or a Result is a record with two fields: whether there is a value, and the value or the reason. An iterative traversal releases deep aggregates.

The [snapshot example](../examples/blocks.duo) checks that a 32 MiB aligned slice copies zero bytes, a one-byte shift copies 4,096 and a write with outstanding readers copies another 4,096. Fragmented views can still cost more to traverse. Many overlapping writes can create many intervals.

## When a value is copied

Every variable holds its own value. Two variables share the memory of a list, a map, a text or a record until one of them changes it, and only this one gets a copy then. So nothing is copied as long as a changed value has one owner. The compiler looks for the last read of each variable on every way through a function. That read hands the value on:

```duoryn
fn added(list: List<Int>, n: Int) -> List<Int> {
    var next = list
    next.push(n)
    return next
}

fn tryAdded(list: List<Int>, n: Int) -> Result<List<Int>> {
    if n < 0 { return Err("expected a number from 0, got " + intText(n)) }
    return Ok(added(list, n))
}

fn collect(n: Int) -> Result<List<Int>> {
    var list: List<Int> = []
    for i in 0..n {
        list = added(list, i)
        // An error leaves the function, so nobody reads the old list any more.
        list = tryAdded(list, i)?
    }
    return Ok(list)
}

fn main() { print(collect(4)?.len) }
```

This prints 8, and the list has been changed in place at each step. The old value stays, and the change copies it, where some way through the function reads the variable again. In a loop that means one copy for each step:

| Copies the list at each step | Because | Without a copy |
| --- | --- | --- |
| `match tryAdded(list, i) { Ok(next) { list = next } Err(reason) { print(reason) } }`, or `tryAdded(list, i).getOr(list)` | The program goes on with the old list after an error. | `list = tryAdded(list, i)?`, or a check of `i` in front of the call |
| `let next = added(list, i)`, `if next.len > 100 { break }`, `list = next`, and `list` again behind the loop | The old list is the result after the `break`. | `if list.len == 100 { break }` first, then `list = added(list, i)` |
| `box.list = added(box.list, box.list.len)` | A call works its arguments out from left to right, so the length is read when the list is already on its way. | `let n = box.list.len` first |

`duoryn profile` shows which functions take the time, with the share of each, in all processes of the program, and it counts the copied bytes. When they grow with the square of the input, look for such a line.

A function that only looks at its argument, such as one that adds up a list, borrows the value from its caller. Such a call copies nothing, and nobody counts the owners.

## Observing a program

```sh
./duoryn explain examples/future.duo --memory --json
./duoryn simulate examples/future.duo --json
./duoryn run tests/future.duo
```

`explain` reports compile-time decisions. The `memory` array distinguishes parameter requirements, automatic decisions and explicit contracts. A planned projection can be skipped at runtime if the representation already fits. `simulate` executes real program I/O. The report goes to standard error, preserving program output on standard output.

| JSON fields | Meaning in bytes |
| --- | --- |
| `live_bytes`, `peak_bytes` | Current and peak managed byte and text payload. Shared physical ranges count once. |
| `mapped_bytes`, `peak_mapped_bytes` | Page-rounded runtime mappings, including the used part of the areas for small blocks and temporary storage. |
| `metadata_bytes`, `peak_metadata_bytes` | Headers of areas, occupied descriptors, interval records, retained indexes and general aggregate slots, excluding unused capacity in size classes. |
| `packed_list_bytes`, `peak_packed_list_bytes` | Numbers in lists, and records and enum values that stand in the list itself, tracked separately from byte payload. |
| `copied_bytes`, `shared_bytes` | Cumulative payload copied by slices, isolated writes, projections and concatenation, and cumulative payload shared by slices. |
| `allocations` | How many blocks the values of the program have taken. This is a number, not bytes. |
| `reused_prefix_bytes` | Cumulative bytes of texts and buffers that grew in place. |
| `released_by_projection_bytes` | Net byte payload actually retired when a residual view replaces an earlier buffer. |

The metrics overlap. Adding them together would double-count storage. A process can finish with zero live payload and still hold areas for its next small blocks. The mapping counters exclude the executable, stack and compiler workspace. Parallel child processes have separate counters.

## Design context

The design combines partial reclamation, original logical indexing and optional compile-time retention limits. Its ingredients have precedents in [liveness-based garbage collection](https://www.cse.iitk.ac.in/users/karkare/fhra/paper-extended.pdf) and [reference counting with reuse](https://www.microsoft.com/en-us/research/publication/perceus-garbage-free-reference-counting-with-reuse/). This release makes no priority claim or formal safety guarantee.
