"""A client of the language server for the tests."""
import json
import os
from pathlib import Path
import re
import select
import subprocess
import time


class Editor:
    """Starts the server and keeps what it shows. Places are lines and columns from 0."""

    def __init__(self, compiler, folder, start=True):
        self.folder = Path(folder)
        self.proc = subprocess.Popen([str(compiler), "lsp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.input = b""
        self.count = 0
        self.texts = {}
        self.versions = {}
        self.shown = {}
        self.seen = {}
        self.others = []
        # Everything that went to the server, to repeat it.
        self.sent = []
        if start:
            self.abilities = self.ask("initialize", {})["capabilities"]
            self.tell("initialized", {})

    def __enter__(self):
        return self

    def __exit__(self, *reason):
        if self.proc.poll() is None:
            self.proc.kill()
        for pipe in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                pipe.close()
            except BrokenPipeError:
                pass
        self.proc.wait()

    def uri(self, name):
        return (self.folder / name).as_uri()

    # Messages.

    def send(self, body):
        self.sent.append(body)
        self.proc.stdin.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
        self.proc.stdin.flush()

    def tell(self, method, params):
        self.send(json.dumps({"jsonrpc": "2.0", "method": method, "params": params}).encode())

    def request(self, method, params):
        self.count += 1
        self.send(json.dumps({"jsonrpc": "2.0", "id": self.count, "method": method, "params": params}).encode())
        return self.count

    def receive(self, seconds=20):
        """The next message, or None when there is none within this time."""
        until = time.monotonic() + seconds
        while True:
            head = self.input.find(b"\r\n\r\n")
            if head >= 0:
                size = int(re.fullmatch(rb"Content-Length: (\d+)", self.input[:head])[1])
                if len(self.input) >= head + 4 + size:
                    message = json.loads(self.input[head + 4:head + 4 + size].decode())
                    self.input = self.input[head + 4 + size:]
                    if message.get("method") == "textDocument/publishDiagnostics":
                        shown = message["params"]
                        self.shown[shown["uri"]] = shown["diagnostics"]
                        self.seen[shown["uri"]] = shown.get("version")
                    return message
            left = until - time.monotonic()
            if left <= 0 or not select.select([self.proc.stdout], [], [], left)[0]:
                return None
            part = os.read(self.proc.stdout.fileno(), 1 << 20)
            if not part:
                return None
            self.input += part

    def answer(self, number, seconds=20):
        """The whole answer to a request."""
        while True:
            message = self.receive(seconds)
            if message is None:
                raise AssertionError(f"no answer to request {number}, the server ended with {self.proc.poll()}")
            if message.get("id") == number and "method" not in message:
                return message
            if "id" in message:
                self.others.append(message)

    def ask(self, method, params, seconds=20):
        """The result, or the error as a pair of its code and message."""
        message = self.answer(self.request(method, params), seconds)
        assert ("result" in message) != ("error" in message), message
        if "error" in message:
            return message["error"]["code"], message["error"]["message"]
        return message["result"]

    # Documents.

    def open(self, name, text):
        self.texts[name] = text
        self.versions[name] = 1
        self.tell("textDocument/didOpen", {"textDocument": {"uri": self.uri(name), "languageId": "duoryn", "version": 1, "text": text}})

    def change(self, name, text, changes=None):
        self.texts[name] = text
        self.versions[name] += 1
        self.tell("textDocument/didChange", {"textDocument": {"uri": self.uri(name), "version": self.versions[name]},
                                             "contentChanges": changes or [{"text": text}]})

    def close(self, name):
        del self.texts[name], self.versions[name]
        self.tell("textDocument/didClose", {"textDocument": {"uri": self.uri(name)}})

    def findings(self, name, seconds=20):
        """What is shown in a file after the check of the newest text: line, column, code and message, from 1."""
        uri = self.uri(name)
        while name in self.versions and self.seen.get(uri) != self.versions[name]:
            if self.receive(seconds) is None:
                raise AssertionError(f"no check of {name}, the server ended with {self.proc.poll()}")
        found = [(d["range"]["start"]["line"] + 1, d["range"]["start"]["character"] + 1, d["code"], d["message"]) for d in self.shown.get(uri, [])]
        return sorted(found)

    # Places.

    def place(self, name, mark, part=None):
        """The place of a part of a text that stands once in a document. | in the mark stands in front of the wanted place."""
        text = self.texts[name]
        shift = mark.index("|") if "|" in mark else 0
        plain = mark.replace("|", "", 1)
        assert text.count(plain) == 1, (text.count(plain), plain)
        return spot(text, text.index(plain) + shift)

    def at(self, kind, name, mark, **more):
        """Ask a question about a place of a document."""
        return self.ask("textDocument/" + kind, {"textDocument": {"uri": self.uri(name)}, "position": self.place(name, mark), **more})

    def stop(self):
        """End the server in the orderly way. Returns its status and what it wrote about errors."""
        assert self.ask("shutdown", None) is None
        self.tell("exit", None)
        errors = self.proc.stderr.read()
        return self.proc.wait(20), errors


def spot(text, position):
    """The line and column of a position, as the protocol counts them."""
    start = text.rfind("\n", 0, position) + 1
    return {"line": text.count("\n", 0, position), "character": len(text[start:position].encode("utf-16-le")) // 2}


def position(text, place):
    """The position of a place in a text."""
    start = 0
    for _ in range(place["line"]):
        start = text.index("\n", start) + 1
    end = start
    left = place["character"]
    while left > 0:
        left -= 2 if ord(text[end]) > 65535 else 1
        end += 1
    return end


def changed(text, edits):
    """A text with all edits of an answer."""
    for edit in sorted(edits, key=lambda e: (e["range"]["start"]["line"], e["range"]["start"]["character"]), reverse=True):
        text = text[:position(text, edit["range"]["start"])] + edit["newText"] + text[position(text, edit["range"]["end"]):]
    return text
