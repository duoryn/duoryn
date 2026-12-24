"use strict";
// Uses every part of the extension inside of a real VS Code. test.py starts it.
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vscode = require("vscode");

const MONEY = `/// Adds the prices of all items.
fn total(prices: List<Int>) -> Int { return prices.sum() }

record Item { name: Text, price: Int }
`;
const SHOP = `use money

const LIMIT = 100

fn label(item: money.Item) -> Text {
    let price = item.price
    return item.name + ": " + intText(price)
}

fn main() {
    let items = [money.Item { name: "Tea", price: 3 }]
    print(items.map(label).join(", "))
    print(money.total(items.map(item => item.price)) < LIMIT)
}
`;

const wait = (ms) => new Promise((done) => setTimeout(done, ms));

async function until(what, test) {
    for (let i = 0; i < 200; i++) {
        const found = await test();
        if (found) return found;
        await wait(50);
    }
    throw new Error(`waited in vain until ${what}`);
}

const steps = [];
const step = (name, body) => steps.push([name, body]);
const folder = vscode.workspace.workspaceFolders[0].uri.fsPath;
const uri = (name) => vscode.Uri.file(path.join(folder, name));
const ask = (command, ...more) => vscode.commands.executeCommand(command, ...more);
let shop, editor;

// The place of a word, counted from the start of its line.
function at(line, word, more = 0) {
    const column = shop.lineAt(line).text.indexOf(word);
    assert(column >= 0, `${word} in line ${line}`);
    return new vscode.Position(line, column + more);
}
const problems = (name) => vscode.languages.getDiagnostics(uri(name)).map((d) => `${d.range.start.line + 1}:${d.range.start.character + 1} ${d.code} ${d.message}`);

async function replace(line, from, to) {
    const start = at(line, from);
    await editor.edit((e) => e.replace(new vscode.Range(start, start.translate(0, from.length)), to));
}

step("opens a program without errors", async () => {
    fs.writeFileSync(uri("money.duo").fsPath, MONEY);
    fs.writeFileSync(uri("shop.duo").fsPath, SHOP);
    shop = await vscode.workspace.openTextDocument(uri("shop.duo"));
    editor = await vscode.window.showTextDocument(shop);
    assert.strictEqual(shop.languageId, "duoryn");
    const extension = vscode.extensions.getExtension("duoryn.duoryn");
    const { server } = await extension.activate();
    await until("the server is ready", () => server.ready);
});

step("shows errors while typing", async () => {
    await replace(5, "item.price", "item.prise");
    const found = await until("the error is there", () => problems("shop.duo")[0]);
    assert.match(found, /^6:22 E\d+ .*prise/);
    await replace(5, "item.prise", "item.price");
    await until("the error is gone", () => problems("shop.duo").length === 0);
});

step("completes names, fields and modules", async () => {
    const names = async (line, word, more) => (await ask("vscode.executeCompletionItemProvider", shop.uri, at(line, word, more))).items;
    const fields = await names(5, "item.price", 5);
    assert(fields.some((i) => i.label === "name") && fields.some((i) => i.label === "price"), JSON.stringify(fields.map((i) => i.label)));
    const inModule = await names(12, "money.total", 6);
    const total = inModule.find((i) => i.label === "total");
    assert.strictEqual(total.kind, vscode.CompletionItemKind.Function);
    assert.match(total.detail, /List<Int>/);
});

step("explains a function", async () => {
    const [hover] = await ask("vscode.executeHoverProvider", shop.uri, at(12, "total", 1));
    assert.match(hover.contents.map((c) => c.value).join("\n"), /fn total\(prices: List<Int>\) -> Int[^]*Adds the prices/);
    const help = await ask("vscode.executeSignatureHelpProvider", shop.uri, at(12, "total", 6), "(");
    assert.match(help.signatures[0].label, /total\(prices: List<Int>\)/);
    assert.strictEqual(help.signatures[0].parameters.length, 1);
});

step("finds declarations and uses", async () => {
    const [place] = await ask("vscode.executeDefinitionProvider", shop.uri, at(12, "total", 1));
    assert.strictEqual(place.uri.fsPath, uri("money.duo").fsPath);
    assert.strictEqual(place.range.start.line, 1);
    const uses = await ask("vscode.executeReferenceProvider", shop.uri, at(12, "total", 1));
    assert.deepStrictEqual(uses.map((l) => path.basename(l.uri.fsPath) + l.range.start.line).sort(), ["money.duo1", "shop.duo12"]);
    const marks = await ask("vscode.executeDocumentHighlights", shop.uri, at(5, "price", 1));
    assert.deepStrictEqual(marks.map((h) => h.range.start.line).sort(), [5, 6]);
});

step("lists the parts of a file", async () => {
    const money = await vscode.workspace.openTextDocument(uri("money.duo"));
    const parts = await ask("vscode.executeDocumentSymbolProvider", money.uri);
    assert.deepStrictEqual(parts.map((s) => [s.name, s.kind]), [["total", vscode.SymbolKind.Function], ["Item", vscode.SymbolKind.Struct]]);
    assert.deepStrictEqual(parts[1].children.map((s) => s.name), ["name", "price"]);
});

step("renames in every file", async () => {
    const edit = await ask("vscode.executeDocumentRenameProvider", shop.uri, at(12, "total", 1), "sumOf");
    assert.strictEqual(edit.entries().length, 2);
    assert(await vscode.workspace.applyEdit(edit));
    assert.match(shop.getText(), /money\.sumOf\(/);
    const money = await vscode.workspace.openTextDocument(uri("money.duo"));
    assert(await money.save());
    assert(await shop.save());
    assert.match(fs.readFileSync(uri("money.duo").fsPath, "utf8"), /fn sumOf\(/);
    await assert.rejects(async () => ask("vscode.executeDocumentRenameProvider", shop.uri, at(5, "price", 1), "not a name"));
    await wait(200);
    assert.deepStrictEqual(problems("shop.duo"), []);
});

step("formats", async () => {
    await editor.edit((e) => e.insert(new vscode.Position(6, 0), "      "));
    const edits = await ask("vscode.executeFormatDocumentProvider", shop.uri, { tabSize: 4, insertSpaces: true });
    const edit = new vscode.WorkspaceEdit();
    edit.set(shop.uri, edits);
    await vscode.workspace.applyEdit(edit);
    assert.strictEqual(shop.getText(), SHOP.replace("money.total", "money.sumOf"));
    await replace(9, "fn main() {", "fn main() ");
    assert.deepStrictEqual((await ask("vscode.executeFormatDocumentProvider", shop.uri, { tabSize: 4, insertSpaces: true })) || [], []);
    await replace(9, "fn main() ", "fn main() {");
});

step("notices files that another program changes", async () => {
    fs.writeFileSync(uri("money.duo").fsPath, MONEY);
    await until("the old name is an error", () => problems("shop.duo").some((p) => p.includes("sumOf")));
    await replace(12, "sumOf", "total");
    await until("the error is gone", () => problems("shop.duo").length === 0);
});

step("starts the server again after a crash", async () => {
    const { server } = vscode.extensions.getExtension("duoryn.duoryn").exports;
    await replace(5, "item.price", "item.prise");
    await until("the error is there", () => problems("shop.duo").length === 1);
    server.child.kill("SIGKILL");
    await until("the errors are cleared", () => problems("shop.duo").length === 0);
    await until("they come back", () => problems("shop.duo").length === 1);
    await replace(5, "item.prise", "item.price");
    await until("the error is gone", () => problems("shop.duo").length === 0);
    await ask("duoryn.restart");
    await until("the server is ready", () => server.ready);
    assert((await ask("vscode.executeHoverProvider", shop.uri, at(12, "total", 1))).length === 1);
});

step("runs a program", async () => {
    let status;
    const listener = vscode.tasks.onDidEndTaskProcess((e) => { status = e.exitCode; });
    await vscode.window.showTextDocument(shop);
    await ask("duoryn.run");
    await until("the program has ended", () => status !== undefined);
    listener.dispose();
    assert.strictEqual(status, 0);
    assert.strictEqual(shop.isDirty, false);
});

step("colours the parts of a program", async () => {
    const tokens = await ask("_workbench.captureSyntaxTokens", shop.uri);
    const scope = (word) => (tokens.find((t) => t.c.trim() === word) || { t: "missing" }).t;
    for (const [word, wanted] of [["use", "keyword.control.import"], ["money", "entity.name.namespace"], ["LIMIT", "variable.other.constant"], ["100", "constant.numeric"],
        ["fn", "storage.type.function"], ["label", "entity.name.function"], ["Text", "support.type"], ["return", "keyword.control"], ["intText", "entity.name.function"], ["=>", "keyword.operator"]]) {
        assert(scope(word).includes(wanted), `${word}: ${scope(word)}`);
    }
});

exports.run = async function () {
    let failed = 0;
    const lines = [];
    for (const [name, body] of steps) {
        try { await body(); lines.push(`ok      ${name}`); }
        catch (error) { failed++; lines.push(`FAILED  ${name}\n        ${String(error && error.stack).split("\n").slice(0, 6).join("\n        ")}`); }
    }
    lines.push(`${steps.length - failed} of ${steps.length} passed`);
    fs.writeFileSync(process.env.DUORYN_CODE_RESULT, lines.join("\n") + "\n");
    if (failed) throw new Error(`${failed} failed`);
};
