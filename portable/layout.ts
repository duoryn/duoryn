// What the translator and the host of its programs agree on

// Where everything stands in linear memory. A program with up to 256 MiB has the addresses from
// 0x10000000 on at 0. The fixed cells of Duoryn and those of the constants stand there, and the
// workspace at 0x21000000 comes to 16 MiB. Between them lie the image, at the same place as on
// Linux, and the stack. So a small program takes little memory. A program that may have more has
// every address as it is. That takes some hundred MiB of addresses, but no memory for them.
export const globalsAt = 0x10000000, workspaceAt = 0x21000000;
export const usual = 256 * 1024 * 1024, largest = 65536 * 65536;
export const loaded = 0x400000;
// The code begins behind three headers.
export const firstCode = 176;
// The stack stands behind the image and ends here, and then come the arguments and the environment.
export const topOf = (image: number) => loaded + Math.ceil(image / 0x10000) * 0x10000 + 4 * 1024 * 1024;
export const stackBytes = 3 * 1024 * 1024;
// Shared memory has the same addresses as on Linux, from here on. Its pages of 4 KiB lie anywhere
// in linear memory. Behind the arguments stands where the table of all pages is, see shared.ts,
// and then two pages more.
export const sharedAt = 0x100000000000;
export const argumentBytes = 0x40000;
export const fixedBytes = argumentBytes + 3 * 4096;
// Spreads the numbers of pages over the table
export const spread = 0x9e3779b97f4a7c15n;
// What a program asks the host for beside the calls of the system
export const LOOK = 0x20000, SPLIT = 0x20001, FILLS = 0x20002, MOVES = 0x20003;
