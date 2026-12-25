"use strict";
// Connects VS Code with the language server of the compiler, `duoryn lsp`.
// It needs no packages, so that nothing has to be installed besides this folder.
const vscode = require("vscode");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

const FILES = { language: "duoryn", scheme: "file" };

// Places and texts, from and to the form of the protocol. Both count UTF-16.
const place = (p) => ({ line: p.line, character: p.character });
const span = (r) => ({ start: place(r.start), end: place(r.end) });
const range = (r) => new vscode.Range(r.start.line, r.start.character, r.end.line, r.end.character);
const location = (l) => new vscode.Location(vscode.Uri.parse(l.uri), range(l.range));
const list = (value) => (Array.isArray(value) ? value : value ? [value] : []);
const markdown = (text) => (text ? new vscode.MarkdownString(typeof text === "string" ? text : text.value) : undefined);

// The full path of the compiler. A name is only looked up in the folders of the PATH that are full paths too:
// an entry such as "." means the open folder in a terminal, and a foreign folder may bring its own `duoryn`.
function compiler() {
    const name = vscode.workspace.getConfiguration("duoryn").get("path") || "duoryn";
    if (path.isAbsolute(name)) return name;
    if (name !== path.basename(name)) throw new Error("the path of the compiler has to be a full path or only a name");
    for (const folder of (process.env.PATH || "").split(path.delimiter)) {
        if (!path.isAbsolute(folder)) continue;
        const file = path.join(folder, name);
        try {
            fs.accessSync(file, fs.constants.X_OK);
            if (fs.statSync(file).isFile()) return file;
        } catch {
            // The next folder may have it.
        }
    }
    throw new Error(`no folder of the PATH has the program ${name}`);
}

class Server {
    constructor(log, findings) {
        this.log = log;
        this.findings = findings;
        this.child = null;
        this.ready = false;
        this.starts = [];
        this.next = 1;
        this.waiting = new Map();
        // Messages that came before the server was ready.
        this.early = [];
    }

    start() {
        let program;
        try { program = compiler(); } catch (error) { this.missing("duoryn", error); return; }
        this.starts = this.starts.filter((at) => Date.now() - at < 180000);
        this.starts.push(Date.now());
        const child = spawn(program, ["lsp"], { stdio: ["pipe", "pipe", "pipe"] });
        this.child = child;
        let rest = Buffer.alloc(0);
        child.stdout.on("data", (data) => {
            if (child !== this.child) return;
            rest = rest.length ? Buffer.concat([rest, data]) : data;
            for (;;) {
                const head = rest.indexOf("\r\n\r\n");
                if (head < 0) return;
                const length = /content-length: *(\d+)/i.exec(rest.toString("latin1", 0, head));
                if (!length) { child.kill(); return; }
                const end = head + 4 + Number(length[1]);
                if (rest.length < end) return;
                const body = rest.toString("utf8", head + 4, end);
                rest = rest.subarray(end);
                this.received(JSON.parse(body));
            }
        });
        child.stderr.on("data", (data) => this.log.append(data.toString()));
        child.stdin.on("error", () => {});
        child.on("error", (error) => { this.child = null; this.missing(program, error); });
        child.on("exit", (status, signal) => this.ended(child, status, signal));
        this.send({ id: this.promise((abilities) => {
            this.ready = true;
            this.log.appendLine(`${abilities.serverInfo.name} ${abilities.serverInfo.version} is ready`);
            this.write({ method: "initialized", params: {} });
            for (const document of vscode.workspace.textDocuments) this.opened(document);
            for (const message of this.early.splice(0)) this.write(message);
        }, () => {}), method: "initialize", params: {
            processId: process.pid,
            rootUri: vscode.workspace.workspaceFolders ? vscode.workspace.workspaceFolders[0].uri.toString() : null,
            capabilities: {}
        } }, true);
    }

    // End the server that runs, and wait for nothing.
    stop() {
        const child = this.child;
        this.write({ id: 0, method: "shutdown" });
        this.write({ method: "exit" });
        this.child = null;
        this.ready = false;
        this.early = [];
        this.findings.clear();
        for (const { refuse } of this.waiting.values()) refuse(new Error("the language server has ended"));
        this.waiting.clear();
        if (!child) return;
        child.stdin.end();
        setTimeout(() => child.kill(), 2000).unref();
    }

    missing(program, error) {
        this.log.appendLine(`${program}: ${error.message}`);
        const where = process.platform === "linux" && process.arch === "x64" ? "" :
            " The compiler with the language server runs on Linux x86-64, for example in WSL, a container or over SSH.";
        vscode.window.showErrorMessage(`Cannot start ${program}: ${error.message}. Set the path of the Duoryn compiler.${where}`, "Open settings").then((answer) => {
            if (answer) vscode.commands.executeCommand("workbench.action.openSettings", "duoryn.path");
        });
    }

    ended(child, status, signal) {
        if (child !== this.child) return;
        this.log.appendLine(`the language server has ended with ${signal || status}`);
        this.stop();
        if (this.starts.length < 5) { this.timer = setTimeout(() => this.start(), 1000); return; }
        vscode.window.showErrorMessage("The language server of Duoryn has ended five times within three minutes.", "Start again").then((answer) => {
            if (answer) this.restart();
        });
    }

    restart() {
        clearTimeout(this.timer);
        this.stop();
        this.starts = [];
        this.start();
    }

    write(message) {
        if (!this.child || !this.child.stdin.writable) return;
        const body = Buffer.from(JSON.stringify({ jsonrpc: "2.0", ...message }));
        this.child.stdin.write(`Content-Length: ${body.length}\r\n\r\n`);
        this.child.stdin.write(body);
    }

    send(message, now) {
        if (this.ready || now) this.write(message);
        // The documents of a new server are sent when it is ready.
        else if (message.id !== undefined) this.early.push(message);
    }

    promise(done, refuse) {
        const id = this.next++;
        this.waiting.set(id, { done, refuse });
        return id;
    }

    tell(method, params) { this.send({ method, params }); }

    ask(method, params, token) {
        if (!this.child) return Promise.resolve(null);
        return new Promise((done, refuse) => {
            const id = this.promise(done, refuse);
            this.send({ id, method, params });
            if (token) token.onCancellationRequested(() => {
                if (this.waiting.delete(id)) done(null);
            });
        });
    }

    received(message) {
        if (message.method === "textDocument/publishDiagnostics") {
            const { uri, diagnostics } = message.params;
            this.findings.set(vscode.Uri.parse(uri), diagnostics.map((d) => {
                const found = new vscode.Diagnostic(range(d.range), d.message, (d.severity || 1) - 1);
                found.code = d.code;
                found.source = d.source || "duoryn";
                return found;
            }));
        } else if (message.id !== undefined && message.method === undefined) {
            const entry = this.waiting.get(message.id);
            this.waiting.delete(message.id);
            if (!entry) return;
            if (message.error) entry.refuse(new Error(message.error.message)); else entry.done(message.result);
        } else if (message.id !== undefined) {
            this.write({ id: message.id, error: { code: -32601, message: "unknown method" } });
        }
    }

    // Documents.

    opened(document) {
        if (this.ready && vscode.languages.match(FILES, document)) this.tell("textDocument/didOpen", {
            textDocument: { uri: document.uri.toString(), languageId: "duoryn", version: document.version, text: document.getText() }
        });
    }

    changed({ document, contentChanges }) {
        if (this.ready && contentChanges.length && vscode.languages.match(FILES, document)) this.tell("textDocument/didChange", {
            textDocument: { uri: document.uri.toString(), version: document.version },
            contentChanges: contentChanges.map((c) => ({ range: span(c.range), text: c.text }))
        });
    }

    closed(document) {
        if (this.ready && vscode.languages.match(FILES, document)) this.tell("textDocument/didClose", { textDocument: { uri: document.uri.toString() } });
    }

    // Questions about one place, or about a whole document.

    at(method, document, position, token, more) {
        const where = position ? { position: place(position) } : {};
        return this.ask(`textDocument/${method}`, { textDocument: { uri: document.uri.toString() }, ...where, ...more }, token);
    }
}

function completion(item) {
    const entry = new vscode.CompletionItem(item.label, item.kind ? item.kind - 1 : undefined);
    entry.detail = item.detail;
    entry.documentation = markdown(item.documentation);
    entry.sortText = item.sortText;
    entry.filterText = item.filterText;
    const text = item.textEdit ? item.textEdit.newText : item.insertText;
    if (text !== undefined) entry.insertText = item.insertTextFormat === 2 ? new vscode.SnippetString(text) : text;
    if (item.textEdit) entry.range = range(item.textEdit.range);
    entry.additionalTextEdits = list(item.additionalTextEdits).map((e) => new vscode.TextEdit(range(e.range), e.newText));
    return entry;
}

function symbol(item) {
    const entry = new vscode.DocumentSymbol(item.name || "?", item.detail || "", item.kind - 1, range(item.range), range(item.selectionRange));
    entry.children = list(item.children).map(symbol);
    return entry;
}

function providers(server) {
    const languages = vscode.languages;
    return [
        languages.registerCompletionItemProvider(FILES, {
            provideCompletionItems: async (d, p, token) => {
                const found = await server.at("completion", d, p, token);
                return list(found && found.items ? found.items : found).map(completion);
            }
        }, ".", "/"),
        languages.registerHoverProvider(FILES, {
            provideHover: async (d, p, token) => {
                const found = await server.at("hover", d, p, token);
                return found && new vscode.Hover(markdown(found.contents), found.range && range(found.range));
            }
        }),
        languages.registerSignatureHelpProvider(FILES, {
            provideSignatureHelp: async (d, p, token) => {
                const found = await server.at("signatureHelp", d, p, token);
                if (!found) return null;
                const help = new vscode.SignatureHelp();
                help.activeSignature = found.activeSignature || 0;
                help.activeParameter = found.activeParameter || 0;
                help.signatures = found.signatures.map((s) => {
                    const entry = new vscode.SignatureInformation(s.label, markdown(s.documentation));
                    entry.parameters = list(s.parameters).map((x) => new vscode.ParameterInformation(x.label));
                    return entry;
                });
                return help;
            }
        }, "(", ","),
        languages.registerDefinitionProvider(FILES, {
            provideDefinition: async (d, p, token) => list(await server.at("definition", d, p, token)).map(location)
        }),
        languages.registerReferenceProvider(FILES, {
            provideReferences: async (d, p, context, token) =>
                list(await server.at("references", d, p, token, { context: { includeDeclaration: context.includeDeclaration } })).map(location)
        }),
        languages.registerDocumentHighlightProvider(FILES, {
            provideDocumentHighlights: async (d, p, token) =>
                list(await server.at("documentHighlight", d, p, token)).map((h) => new vscode.DocumentHighlight(range(h.range), (h.kind || 1) - 1))
        }),
        languages.registerDocumentSymbolProvider(FILES, {
            provideDocumentSymbols: async (d, token) => list(await server.at("documentSymbol", d, null, token)).map(symbol)
        }),
        languages.registerRenameProvider(FILES, {
            prepareRename: async (d, p, token) => {
                const found = await server.at("prepareRename", d, p, token);
                if (!found) throw new Error("Nothing here can get another name.");
                return found.placeholder ? { range: range(found.range), placeholder: found.placeholder } : range(found.range || found);
            },
            provideRenameEdits: async (d, p, name, token) => {
                const found = await server.at("rename", d, p, token, { newName: name });
                const edit = new vscode.WorkspaceEdit();
                for (const [uri, changes] of Object.entries((found && found.changes) || {})) {
                    for (const change of changes) edit.replace(vscode.Uri.parse(uri), range(change.range), change.newText);
                }
                return edit;
            }
        }),
        languages.registerDocumentFormattingEditProvider(FILES, {
            provideDocumentFormattingEdits: async (d, options, token) => {
                try {
                    return list(await server.at("formatting", d, null, token, { options })).map((e) => new vscode.TextEdit(range(e.range), e.newText));
                } catch (error) {
                    // A text with an open bracket cannot be formatted. Its error is shown already.
                    server.log.appendLine(`formatting: ${error.message}`);
                    return [];
                }
            }
        })
    ];
}

// Start the compiler with the file of the active editor, without a shell.
async function start(action) {
    const editor = vscode.window.activeTextEditor;
    if (!editor || !vscode.workspace.isTrusted || !vscode.languages.match(FILES, editor.document)) return;
    let program;
    try { program = compiler(); } catch (error) { server.missing("duoryn", error); return; }
    await editor.document.save();
    const file = editor.document.uri;
    const folder = vscode.workspace.getWorkspaceFolder(file);
    const task = new vscode.Task({ type: "duoryn", action }, folder || vscode.TaskScope.Workspace, `${action} ${vscode.workspace.asRelativePath(file)}`,
        "duoryn", new vscode.ProcessExecution(program, [action, file.fsPath], folder && { cwd: folder.uri.fsPath }));
    task.presentationOptions = { clear: true };
    await vscode.tasks.executeTask(task);
}

let server;

function activate(context) {
    const log = vscode.window.createOutputChannel("Duoryn");
    const findings = vscode.languages.createDiagnosticCollection("duoryn");
    server = new Server(log, findings);
    const files = vscode.workspace.createFileSystemWatcher("**/{*.duo,duoryn.toml}");
    const touched = (type) => (uri) => { if (server.ready) server.tell("workspace/didChangeWatchedFiles", { changes: [{ uri: uri.toString(), type }] }); };
    context.subscriptions.push(log, findings, files,
        files.onDidCreate(touched(1)), files.onDidChange(touched(2)), files.onDidDelete(touched(3)),
        vscode.workspace.onDidOpenTextDocument((d) => server.opened(d)),
        vscode.workspace.onDidChangeTextDocument((e) => server.changed(e)),
        vscode.workspace.onDidCloseTextDocument((d) => server.closed(d)),
        vscode.workspace.onDidChangeConfiguration((e) => { if (e.affectsConfiguration("duoryn.path")) server.restart(); }),
        vscode.commands.registerCommand("duoryn.restart", () => server.restart()),
        vscode.commands.registerCommand("duoryn.run", () => start("run")),
        vscode.commands.registerCommand("duoryn.test", () => start("test")),
        ...providers(server));
    server.start();
    return { server };
}

function deactivate() {
    clearTimeout(server.timer);
    server.stop();
}

module.exports = { activate, deactivate };
