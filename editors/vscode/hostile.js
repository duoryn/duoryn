"use strict";
// Opens a folder that wants the extension to start its own `duoryn`. test.py starts it.
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vscode = require("vscode");

const wait = (ms) => new Promise((done) => setTimeout(done, ms));
const mark = process.env.DUORYN_CODE_MARK;
const trusted = process.env.DUORYN_CODE_TRUSTED === "1";

async function check() {
    assert.strictEqual(vscode.workspace.isTrusted, trusted);
    const file = path.join(vscode.workspace.workspaceFolders[0].uri.fsPath, "hello.duo");
    fs.writeFileSync(file, "fn main() { print(1) }\n");
    await vscode.window.showTextDocument(await vscode.workspace.openTextDocument(file));
    const { server } = await vscode.extensions.getExtension("duoryn.duoryn").activate();
    for (let i = 0; i < 100 && !server.ready && !fs.existsSync(mark); i++) await wait(50);
    assert(!fs.existsSync(mark), "the program of the folder was started as the language server");
    assert(server.ready, "the language server of the PATH is not there");
    let status;
    const listener = vscode.tasks.onDidEndTaskProcess((e) => { status = e.exitCode; });
    // Without trust VS Code refuses the command itself.
    await vscode.commands.executeCommand("duoryn.run").then(undefined, () => {});
    for (let i = 0; i < (trusted ? 200 : 40) && status === undefined; i++) await wait(50);
    listener.dispose();
    assert(!fs.existsSync(mark), "the program of the folder was started to run a file");
    assert.strictEqual(status, trusted ? 0 : undefined);
}

exports.run = async function () {
    const name = `keeps the program of a ${trusted ? "trusted" : "foreign"} folder out`;
    try {
        await check();
        fs.writeFileSync(process.env.DUORYN_CODE_RESULT, `ok      ${name}\n`);
    } catch (error) {
        fs.writeFileSync(process.env.DUORYN_CODE_RESULT, `FAILED  ${name}\n        ${error.message}\n`);
        throw error;
    }
};
