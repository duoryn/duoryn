"""Send random mails to two kinds of server and look at what arrives.

The first kind is a real SMTP server (the Python package aiosmtpd) over plain
connections, STARTTLS and TLS. Python's email package reads what it got, and
every part has to be the one that was sent. The second kind plays through a
script and misbehaves at one step: it refuses, breaks off, answers late, twice,
too early or with nonsense. The result then has to say whether the server has
taken the mail, and no reason may show the password. Needs the openssl command.

    python3 -B tests/mail_fuzz.py --seconds 60 --seed 1
"""
import argparse
import base64
import collections
import contextlib
import datetime
import email
import email.policy
import json
import logging
from pathlib import Path
import random
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import warnings

from aiosmtpd.controller import Controller
from aiosmtpd.smtp import AuthResult, SMTP

HERE = Path(__file__).resolve().parent
SOURCE = '''use mail
use crypto

record File { name: Text, contentType: Text, data: Text }
record Letter { from: Text, to: List<Text>, cc: List<Text>, bcc: List<Text>, replyTo: List<Text>, subject: Text, text: Text, html: Text, files: List<File>, headers: List<Text>, id: Text }
record Command { url: Text, server: Option<MailServer>, letter: Letter }
record Answer { receipt: Option<MailReceipt>, server: Option<MailServer>, problem: Text, unclear: Bool }

fn failed(reason: Text) -> Answer { return Answer { receipt: None, server: None, problem: reason, unclear: mailUnclear(reason) } }

fn run(c: Command) -> Answer uses connect, files, clock, random {
    var server = c.server.getOr(MailServer { host: "" })
    if c.url != "" { match mailServer(c.url) { Ok(found) { return Answer { receipt: None, server: Some(found), problem: "", unclear: false } } Err(reason) { return failed(reason) } } }
    let l = c.letter
    var files = emptyList<MailFile>()
    for f in l.files { files.push(MailFile { name: f.name, contentType: f.contentType, data: fromBase64(f.data).getOr(bytes(0)) }) }
    match sendMail(server, MailMessage { from: l.from, to: l.to, cc: l.cc, bcc: l.bcc, replyTo: l.replyTo, subject: l.subject, text: l.text, html: l.html, files: files, headers: l.headers, id: l.id }) {
        Ok(receipt) { return Answer { receipt: Some(receipt), server: None, problem: "", unclear: false } }
        Err(reason) { return failed(reason) }
    }
}

fn main() uses console, input, connect, files, clock, random {
    while true {
        match readLine()?  {
            Some(line) { print(toJson(run(fromJson<Command>(line)?))) }
            None { return }
        }
    }
}
'''
USER, PASSWORD, TOKEN = "ada@example.org", 'pa ss"w\\örd%5', "ya29.token-abc_DEF"
SECRETS = [PASSWORD, TOKEN, base64.b64encode(PASSWORD.encode()).decode(), base64.b64encode(f"\0{USER}\0{PASSWORD}".encode()).decode(),
           base64.b64encode(f"user={USER}\1auth=Bearer {TOKEN}\1\1".encode()).decode()]
counts = collections.Counter()


def shows(text, secret):
    """Whether a text has eight bytes of a secret in a row."""
    return any(secret[i:i + 8] in text for i in range(len(secret) - 7))


class Wrong(Exception):
    pass


def need(condition, what):
    if not condition:
        raise Wrong(what)


class Client:
    """One process of the program under test."""
    def __init__(self, program):
        self.process = subprocess.Popen([program], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf8")

    def ask(self, server=None, letter=None, url=""):
        letter = letter or plain_letter()
        self.process.stdin.write(json.dumps({"url": url, "server": server, "letter": letter}) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        need(line, f"the program ended with {self.process.poll()}")
        answer = json.loads(line)
        for secret in SECRETS:
            need(not shows(answer["problem"], secret), f"a reason shows a secret: {answer['problem']}")
        need(not answer["unclear"] or answer["problem"], "unclear without a problem")
        return answer


def plain_letter(**fields):
    return {"from": "ada@example.org", "to": ["bob@example.org"], "cc": [], "bcc": [], "replyTo": [], "subject": "", "text": "", "html": "", "files": [], "headers": [], "id": "", **fields}


def settings(port, security, **fields):
    return {"host": "127.0.0.1", "port": port, "security": security, "user": "", "password": "", "token": "", "plainLogin": False,
            "roots": "", "name": "localhost", "timeoutMillis": 10000, **fields}


# Random letters.

WORDS = ["a", "of", "hello", "world", "Grüße", "日本語", "🎉", "ß", ".", "..", "=", "=?", "=?UTF-8?Q?x?=", "?=", "From", "x" * 40, "-", "--", '"', "\\", ",", ";", "<b>", "e\u0301", "a:b", "é" * 30]
SIGNS = 'abcXYZ019 .,;:<>@()[]"\\\'=?_-+/%&~*äß漢🎉'


def some_text(rng, most):
    kind = rng.random()
    if kind < .1:
        return ""
    if kind < .55:
        return " ".join(rng.choice(WORDS[:3] if rng.random() < .7 else WORDS) for _ in range(rng.randrange(1, most)))
    if kind < .7:
        return "".join(rng.choice(["日", "語", "ü", " ", "x"]) for _ in range(rng.randrange(1, most * 3)))
    if kind < .75:
        return "x" * rng.randrange(900, 3000)
    if kind < .8:
        return " " * rng.randrange(1, 100) + "x" + " " * rng.randrange(80)
    return "".join(rng.choice(SIGNS) for _ in range(rng.randrange(1, most * 4)))


def some_body(rng):
    if rng.random() < .1:
        return ""
    lines = []
    for _ in range(rng.choice([1, 2, 5, 40, 300])):
        line = rng.choice(["", ".", "..", ".x", "QUIT", "From here", " ", "\t", "x ", "x\t", "=", "=20", "z" * rng.choice([74, 75, 76, 77, 998, 999, 5000]), None, None, None])
        lines.append(some_text(rng, 20) if line is None else line)
        if rng.random() < .02:
            lines[-1] += rng.choice(["\0", "\x07", "\x7f", "\f"])
    return rng.choice(["\n", "\n", "\r\n", "\r"]).join(lines) + rng.choice(["", "\n", "\r\n"])


def person(rng, wide):
    """What to write, the name and the address."""
    local = "".join(rng.choice("abcxyz019.+_-!#$%&'*/=?^`{|}~") for _ in range(rng.randrange(1, 20)))
    if rng.random() < .05:
        local = "l" * 64
    # Two dots in a row and one at an end are not in the standard, and this parser refuses them.
    local = re.sub(r"\.\.+", ".", local).strip(".") or "x"
    domain = rng.choice(["example.org", "a.b.c.example", "localhost", "x-y.example", "d" * 60 + "." + "e" * 60 + ".example"])
    if wide and rng.random() < .5:
        local, domain = rng.choice([("jörg" + local[:50], domain), (local, "bücher.example"), ("用户", "例え.jp")])
    address = f"{local}@{domain}"
    if rng.random() < .3:
        return rng.choice([address, f"<{address}>", f"  {address} "]), "", address
    name = some_text(rng, 12)[:rng.choice([10, 59, 60, 61, 200])].strip()
    if rng.random() < .5:
        escaped = name.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}" <{address}>', name, address
    if len(name) > 1 and name[0] == name[-1] == '"':
        name = "x" + name
    return f"{name}{rng.choice(['', ' '])}<{address}>", name, address


def some_letter(rng, wide):
    """A letter for the program and what has to arrive."""
    people = {key: [person(rng, wide) for _ in range(rng.choice(n))] for key, n in
              {"from": [1], "to": [0, 1, 1, 2, 8], "cc": [0, 0, 1, 3], "bcc": [0, 0, 1, 3], "replyTo": [0, 0, 1, 2]}.items()}
    if not people["to"] + people["cc"] + people["bcc"]:
        people["bcc"] = [person(rng, wide)]
    files = [{"name": some_text(rng, 6)[:50].strip() or "a.pdf", "contentType": rng.choice(["application/pdf", "image/png", "text/plain", "text/csv; charset=utf-8", "application/octet-stream"]),
              "data": base64.b64encode(rng.randbytes(rng.choice([0, 1, 2, 3, 56, 57, 58, 1000, 100000]))).decode()} for _ in range(rng.choice([0, 0, 0, 1, 2, 4]))]
    extra = []
    for name in rng.sample(["X-One", "List-Unsubscribe", "In-Reply-To", "X-" + "n" * 60, "Precedence"], rng.randrange(3)):
        value = some_text(rng, 30).strip()
        if value.isascii() and ("=?" in value or max(map(len, value.split(" "))) > 900):
            value = "<https://example.org/" + "u" * rng.randrange(500) + ">"
        extra.append((name, value))
    letter = plain_letter(subject=some_text(rng, 30), text=some_body(rng), html=rng.choice(["", some_body(rng)]), files=files,
                          headers=[f"{name}:{rng.choice(['', ' '])}{value}" for name, value in extra],
                          id=rng.choice(["", "", f"order-{rng.randrange(10**6)}@example.org", "<x.y@z>"]))
    letter.update({key: [p[0] for p in some] for key, some in people.items()})
    letter["from"] = letter["from"][0]
    return letter, people, extra


def even(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def unfolded(text):
    """The words of a header by the rules of RFC 2047, apart from the email package."""
    text = text.removeprefix("\r\n ").replace("\r\n", "")
    text = re.sub(r"(=\?UTF-8\?B\?[^? ]*\?=) +(?==\?UTF-8\?B\?)", r"\1", text)
    return re.sub(r"=\?UTF-8\?B\?([^? ]*)\?=", lambda m: base64.b64decode(m[1], validate=True).decode(), text)


def compare(got, letter, people, extra, receipt):
    """What the server got against what was sent."""
    data = got["data"]
    envelope = list(dict.fromkeys(p[2] for key in ("to", "cc", "bcc") for p in people[key]))
    need(got["from"] == people["from"][0][2], f"sender {got['from']!r}")
    need(got["to"] == envelope, f"recipients {got['to']} instead of {envelope}")
    need(data.endswith(b"\r\n") and b"\n" not in data.replace(b"\r\n", b"") and b"\r" not in data.replace(b"\r\n", b""), "a line does not end with CR LF")
    need(max(map(len, data.split(b"\r\n"))) <= 998, "a line is too long")
    wide = any(not p[2].isascii() for some in people.values() for p in some)
    need(wide or data.isascii(), "other bytes than ASCII")
    head, body = data.split(b"\r\n\r\n", 1)
    need(all(len(line) <= 76 for line in head.split(b"\r\n") if b"=?UTF-8" in line), "a line with encoded words is too long")
    need(all(len(line) <= 78 or b" " not in line[:-200].strip() or b"@" in line or b"filename" in line or line.startswith(b" ") or b": " in line for line in head.split(b"\r\n")), "a line is not folded")
    need(all(line.strip() for line in head.split(b"\r\n")), "an empty line in a header")
    fields = [(m[1], m[2]) for m in re.finditer(r"([^:\r\n]+): ?((?:.|\r\n[ \t]|\r)*?)(?:\r\n(?![ \t])|$)", head.decode() + "\r\n", re.S)]
    names = [name for name, _ in fields]
    wanted = ["Date", "From", *["Reply-To"][:len(people["replyTo"])], *["To"][:len(people["to"]) or not people["cc"]], *["Cc"][:len(people["cc"])], "Subject", "Message-ID", *[name for name, _ in extra], "MIME-Version", "Content-Type"]
    need([n for n in names if n != "Content-Transfer-Encoding"] == wanted, f"headers {names} instead of {wanted}")
    fields = dict(fields)
    need(unfolded(fields["Subject"]) == letter["subject"], f"subject {unfolded(fields['Subject'])!r} instead of {letter['subject']!r}")
    for name, value in extra:
        need(unfolded(fields[name]) == value, f"{name} is {unfolded(fields[name])!r} instead of {value!r}")
    need(fields["Message-ID"] == f"<{receipt['id']}>", "another Message-ID than in the receipt")
    need(not letter["id"] or receipt["id"] == letter["id"].strip("<>"), "another Message-ID than asked for")
    age = datetime.datetime.now(datetime.timezone.utc) - email.utils.parsedate_to_datetime(fields["Date"])
    need(abs(age.total_seconds()) < 60, f"date {fields['Date']}")
    shown = {p[2] for key in ("from", "to", "cc", "replyTo") for p in people[key]}
    # A random id can end like an address starts.
    rest = data.replace(f"Message-ID: <{receipt['id']}>".encode(), b"")
    for p in people["bcc"]:
        need(p[2] in " ".join(shown) or len(p[2]) < 14 or p[2].encode() not in rest, f"{p[2]} of bcc stands in the mail")
    for key, name in (("from", "From"), ("to", "To"), ("cc", "Cc"), ("replyTo", "Reply-To")):
        if people[key]:
            # Read by the rules, since the email package joins blanks within quotes.
            rest = unfolded(fields[name])
            for i, (_, shown_name, address) in enumerate(people[key]):
                escaped = shown_name.replace("\\", "\\\\").replace('"', '\\"')
                forms = [f'"{escaped}" <{address}>', f"{shown_name} <{address}>"] if shown_name else [address]
                form = next((f for f in forms if rest.startswith(f)), None)
                need(form, f"{name}: expected {forms[0]!r}, found {rest[:200]!r}")
                rest = rest[len(form):]
                need(rest.startswith(", ") if i + 1 < len(people[key]) else not rest, f"{name}: {rest[:99]!r} stands behind {address}")
                rest = rest[2:]
    message = email.message_from_bytes(data, policy=email.policy.default.clone(raise_on_defect=False))
    if not wide:
        read = [a.addr_spec for a in message["from"].addresses]
        need(read == [people["from"][0][2]], f"the email package reads the sender as {read}")
        if people["to"]:
            read = [a.addr_spec for a in message["to"].addresses]
            need(read == [p[2] for p in people["to"]], f"the email package reads the recipients as {read}")
    # A line belongs to a boundary as soon as it starts with it (RFC 2046, 5.1.1).
    marks = re.findall(rb'boundary="([^"]*)"', data)
    need(not any(i != k and a.startswith(b) for i, a in enumerate(marks) for k, b in enumerate(marks)), f"one boundary starts with another: {marks}")
    parts = [part for part in message.walk() if not part.is_multipart()]
    need(not any(part.defects for part in message.walk()), f"defects {[part.defects for part in message.walk()]}")
    texts = [("text/plain", letter["text"])] if letter["text"] or not letter["html"] else []
    if letter["html"]:
        texts.append(("text/html", letter["html"]))
    need(len(parts) == len(texts) + len(letter["files"]), f"{len(parts)} parts")
    kinds = [part.get_content_type() for part in message.walk() if part.is_multipart()]
    need(kinds == ["multipart/mixed"][:len(letter["files"])] + ["multipart/alternative"][:len(texts) - 1], f"structure {kinds}")
    for part, (kind, text) in zip(parts, texts):
        need(part.get_content_type() == kind and part.get_content_charset() == "utf-8" and part.get_filename() is None, f"a part has the type {part['content-type']}")
        # A mail of one part ends with a line break that nobody wrote.
        found = part.get_payload(decode=True).decode().replace("\r\n", "\n")
        need(found == even(text) or len(parts) == 1 and found == even(text) + "\n", f"text {found!r} instead of {even(text)!r}")
    for part, file in zip(parts[len(texts):], letter["files"]):
        need(part.get_payload(decode=True) == base64.b64decode(file["data"]), "a file has other bytes")
        need(part.get_content_disposition() == "attachment" and part["content-type"].split(";")[0] == file["contentType"].split(";")[0], f"a file has the type {part['content-type']}")
        # The email package takes away quotes and angle brackets that belong to the name.
        need(part.get_filename() in (file["name"], email.utils.unquote(file["name"]).strip()), f"file name {part.get_filename()!r} instead of {file['name']!r}")
    written = [urllib.parse.unquote(value.decode(), errors="strict") if star else value.decode()[1:-1] for star, value in re.findall(rb"\r\n filename(?:(\*)=UTF-8''|=)(.*)\r\n", body)]
    need(written == [file["name"] for file in letter["files"]], f"file names {written}")
    for line in body.split(b"\r\n"):
        need(not line.endswith((b" ", b"\t")), f"a line in the body ends with a blank: {line[-90:]}")
        need(len(line) <= 76 or b"filename" in line, f"a long line in the body: {line[:90]}")


# The real server.

class Keeper:
    """Keeps the mails and refuses the addresses that a test names."""
    def __init__(self):
        self.mails, self.refused = [], set()

    async def handle_EHLO(self, server, session, envelope, hostname, responses):
        session.host_name = hostname
        return responses

    async def handle_RCPT(self, server, session, envelope, address, options):
        if address in self.refused:
            return "550 5.1.1 no such user"
        envelope.rcpt_tos.append(address)
        return "250 OK"

    async def handle_DATA(self, server, session, envelope):
        self.mails.append({"from": envelope.mail_from, "to": envelope.rcpt_tos, "data": envelope.original_content, "secure": session.ssl is not None, "login": session.auth_data})
        return "250 2.0.0 queued"

    async def auth_XOAUTH2(self, server, args):
        words = base64.b64decode(args[1]).decode()
        if words == f"user={USER}\1auth=Bearer {TOKEN}\1\1":
            return AuthResult(success=True, auth_data="token")
        await server.challenge_auth(b'{"status":"400"}', encode_to_b64=True)
        return AuthResult(success=False, handled=False)


def check_login(server, session, envelope, mechanism, data):
    if data.login == USER.encode() and data.password == PASSWORD.encode():
        return AuthResult(success=True, auth_data=mechanism)
    return AuthResult(success=False, handled=False)


class Real(Controller):
    def __init__(self, context, security, login, host="127.0.0.1", **options):
        self.security, self.login = security, login
        self.options = {"enable_SMTPUTF8": True, "auth_require_tls": False, "authenticator": check_login, "auth_required": login, **options}
        if security == "StartTls":
            self.options |= {"tls_context": context, "require_starttls": True}
        super().__init__(Keeper(), hostname=host, port=free_port(), ssl_context=context if security == "Tls" else None)

    def factory(self):
        return SMTP(self.handler, hostname="fake", **self.options)

    def settings(self, roots, rng):
        fields = {"roots": roots}
        if self.login:
            fields |= {"user": USER, "plainLogin": self.security == "Plain", **rng.choice([{"password": PASSWORD}, {"token": TOKEN}])}
        return settings(self.port, self.security, **fields)


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def real_round(client, rng, servers, roots):
    server = rng.choice(servers)
    can_wide = server.options["enable_SMTPUTF8"]
    letter, people, extra = some_letter(rng, rng.random() < .3)
    wide = any(not p[2].isascii() for some in people.values() for p in some)
    keeper = server.handler
    all_to = list(dict.fromkeys(p[2] for key in ("to", "cc", "bcc") for p in people[key]))
    refused = set(rng.sample(all_to, rng.randrange(len(all_to) + 1))) if rng.random() < .3 else set()
    keeper.refused, keeper.mails = refused, []
    how = server.settings(roots, rng)
    wrong = server.login and rng.random() < .1
    if wrong:
        key = "token" if how["token"] else "password"
        how[key] += "x"
    answer = client.ask(how, letter)
    place = f": 127.0.0.1:{server.port}"
    if wrong:
        need(answer["problem"].startswith("login failed: 5") and answer["problem"].endswith(place) and not answer["unclear"] and not keeper.mails, f"a wrong login gives {answer}")
        counts["wrong logins"] += 1
    elif (most := server.options.get("data_size_limit")) and re.match(r"the mail has \d+ bytes", answer["problem"]):
        size = int(answer["problem"].split()[3])
        need(size > most and not keeper.mails and answer["problem"] == f"the mail has {size} bytes, the server takes at most {most}{place}", f"too large {answer}")
        counts["too large"] += 1
    elif wide and not can_wide:
        need("SMTPUTF8" in answer["problem"] and not keeper.mails, f"without SMTPUTF8 {answer}")
        counts["without SMTPUTF8"] += 1
    elif len(refused) == len(all_to):
        need(answer["problem"].startswith("the server took no recipient: ") and not keeper.mails and all(a in answer["problem"] for a in list(all_to)[:10]), f"without a recipient {answer}")
        counts["no recipient"] += 1
    else:
        need(answer["receipt"] and len(keeper.mails) == 1, f"{answer}, {len(keeper.mails)} mails")
        got, receipt = keeper.mails[0], answer["receipt"]
        need(receipt["answer"] == "250 2.0.0 queued", f"answer {receipt}")
        need(receipt["rejected"] == [{"address": a, "answer": "550 5.1.1 no such user"} for a in all_to if a in refused], f"rejected {receipt}")
        need(got["secure"] == (server.security == "StartTls") and bool(got["login"]) == server.login, f"login {got['login']}, secure {got['secure']}")
        if refused:
            need(got["to"] == [a for a in all_to if a not in refused], "refused addresses")
            got["to"] = all_to
        compare(got, letter, people, extra, receipt)
        counts[f"mails over {server.security}"] += 1
        counts["files"] += len(letter["files"])


# The server that plays a script.

class Play:
    """One connection. `step` is where the fault happens."""
    STEPS = ["greeting", "EHLO", "STARTTLS", "EHLO2", "AUTH", "AUTH2", "AUTH3", "MAIL", "RCPT", "RCPT2", "DATA", "BODY", "QUIT"]
    NAMES = {"EHLO2": "EHLO", "AUTH": "login", "AUTH2": "login", "AUTH3": "login", "MAIL": "the sender", "RCPT": "the recipient", "RCPT2": "the recipient", "BODY": "the mail"}

    def __init__(self, rng, context, security, way):
        self.rng, self.context, self.security, self.way = rng, context, security, way
        self.words = ["8BITMIME", "SIZE 0", f"AUTH {way}", "HELP"] if way else ["PIPELINING", "size 99999999"]
        steps = [s for s in self.STEPS if (security == "StartTls" or s not in ("STARTTLS", "EHLO2")) and (way or not s.startswith("AUTH")) and (way == "LOGIN" or s not in ("AUTH2", "AUTH3"))]
        self.step = rng.choice(steps)
        self.fault = rng.choice(["none", "pieces", "refuse", "refuse", "cut", "torn", "reset", "late", "garbage", "huge", "twice", "echo", "other", "endless", "early", "nothing"])
        if security == "StartTls" and rng.random() < .15:
            self.step, self.fault = rng.choice(["EHLO", "STARTTLS"]), "nothing"
        self.code = rng.choice([421, 450, 451, 500, 501, 502, 550, 554])
        self.log, self.clear, self.took, self.body, self.secure, self.passed = [], b"", False, False, False, False
        self.done = threading.Event()
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(1)
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        try:
            raw = self.server.accept()[0]
            raw.settimeout(5)
            with contextlib.suppress(OSError, ValueError, EOFError):
                self.talk(raw)
        finally:
            with contextlib.suppress(Exception):
                self.client.close()
            self.server.close()
            self.done.set()

    def line(self):
        while b"\n" not in self.buffer:
            part = self.client.recv(65536)
            if not part:
                raise EOFError
            self.buffer += part
            if not self.secure:
                self.clear += part
        line, self.buffer = self.buffer.split(b"\n", 1)
        return line.rstrip(b"\r").decode()

    def say(self, step, answer, line=""):
        """Send the right answer, or the fault. Return whether the talk goes on."""
        rng, good = self.rng, answer.encode()
        if step != self.step:
            self.client.sendall(good)
            return True
        fault = self.fault
        self.passed = True
        if fault == "nothing":
            # The faults that belong to one step only.
            if step == "EHLO" and self.security == "StartTls":
                good = b"250-fake\r\n250 HELP\r\n"
            elif step == "STARTTLS":
                self.client.sendall(good)
                time.sleep(.002)
                self.client.sendall(b"250 injected\r\n")
                return True
            else:
                self.fault = "none"
        if fault == "pieces":
            for i in range(0, len(good), 3):
                self.client.sendall(good[i:i + 3])
                time.sleep(.0005)
            return True
        if fault == "refuse":
            good = rng.choice([f"{self.code} no way\r\n", f"{self.code}-no\r\n{self.code} way\r\n"]).encode()
        if fault in ("cut", "reset"):
            if fault == "reset":
                self.client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0\0\0\0\0")
            return False
        if fault == "torn":
            self.client.sendall(good[:rng.randrange(1, len(good))])
            return False
        if fault == "late":
            self.done.wait(1.2)
            return False
        if fault == "garbage":
            good = rng.choice([b"hello\r\n", b"\r\n", b"25\r\n", b"250/ok\r\n", b"999 ok\r\n", b"099 no\r\n", b"250-ok\r\n251 ok\r\n", b"\xff\xfe\x00\r\n", b"+25 ok\r\n", b"250-a\r\nb\r\n", b"2\xc3\xa40 ok\r\n"])
        if fault == "huge":
            good = good[:3] + b"-" + b"x" * 200000 + b"\r\n" + good
        if fault == "endless":
            good = b"250-x\r\n" * 20000
        if fault == "twice":
            good = good + b"250 more\r\n"
        if fault == "echo":
            # Many servers repeat only the start of a long line.
            words = rng.choice([line, line[:rng.randrange(len(line) + 1)]])
            secret = "" if not self.way else TOKEN if self.way == "XOAUTH2" else PASSWORD
            good = f"{self.code} unknown command: {words} {rng.choice([secret, secret[:rng.randrange(len(secret) + 1)]])}\r\n".encode()
        if fault == "other":
            good = b"353 what else\r\n"
        if fault == "early":
            self.client.sendall(good)
            time.sleep(.03)
            self.client.sendall(b"250 what comes next\r\n")
            return True
        self.client.sendall(good)
        return True

    def talk(self, raw):
        self.client, self.buffer = raw, b""
        if self.security == "Tls":
            self.client, self.secure = self.context.wrap_socket(raw, server_side=True), True
        if not self.say("greeting", "220 fake\r\n"):
            return
        taken, seen = 0, 0
        while True:
            line = self.line()
            word = line.split(" ")[0].split(":")[0]
            self.log.append(word)
            if word == "EHLO":
                words = ["fake", *self.words, *(["STARTTLS"] if self.security == "StartTls" and not self.secure else [])]
                answer = "".join(f"250{'-' if i + 1 < len(words) else ' '}{w}\r\n" for i, w in enumerate(words))
                on = self.say("EHLO2" if self.security == "StartTls" and self.secure else "EHLO", answer, line)
            elif word == "STARTTLS":
                on = self.say("STARTTLS", "220 go\r\n", line)
                if on:
                    self.client, self.secure, self.buffer = self.context.wrap_socket(raw, server_side=True), True, b""
            elif word == "AUTH" and self.way == "LOGIN":
                on = self.say("AUTH", "334 VXNlcm5hbWU6\r\n", line)
                if on:
                    user = self.line()
                    on = self.say("AUTH2", "334 UGFzc3dvcmQ6\r\n", user)
                if on:
                    word = self.line()
                    if [user, word] != [base64.b64encode(x.encode()).decode() for x in (USER, PASSWORD)]:
                        self.log.append("WRONG LOGIN")
                    on = self.say("AUTH3", "235 welcome\r\n", word)
            elif word == "AUTH":
                on = self.say("AUTH", "235 welcome\r\n", line)
            elif word == "MAIL":
                on = self.say("MAIL", "250 ok\r\n", line)
            elif word == "RCPT":
                seen += 1
                on = self.say("RCPT" if seen == 1 else "RCPT2", "250 ok\r\n", line)
            elif word == "DATA":
                on = self.say("DATA", "354 go\r\n", line)
                if on and self.step == "DATA" and self.fault in ("refuse", "echo", "garbage", "other", "huge", "endless", "twice"):
                    continue
                if on:
                    while self.line() != ".":
                        pass
                    self.body = True
                    on = self.say("BODY", "250-2.0.0\r\n250 queued\r\n", "")
            elif word == "QUIT":
                on = self.say("QUIT", "221 bye\r\n", line)
            else:
                return
            if not on:
                return


def play_round(client, rng, context, roots):
    security, way = rng.choice(["Plain", "StartTls", "StartTls", "Tls"]), rng.choice(["", "PLAIN LOGIN", "LOGIN", "XOAUTH2"])
    play = Play(rng, context, security, way)
    fields = {"roots": roots, "timeoutMillis": rng.randrange(300, 600) if play.fault == "late" else 8000}
    if way:
        fields |= {"user": USER, "plainLogin": True, **({"token": TOKEN} if way == "XOAUTH2" else {"password": PASSWORD})}
    started = time.time()
    answer = client.ask(settings(play.port, security, **fields), plain_letter(to=["one@example.org"], cc=["two@example.org"], text=".\nhello"))
    took = time.time() - started
    need(play.done.wait(6), "the server still waits")
    what = f"{play.fault} at {play.step} ({play.code}) over {security} with {way!r}: {answer}, {play.log}"
    need("WRONG LOGIN" not in play.log, f"a wrong login, {what}")
    if security != "Plain":
        need(not any(s.encode() in play.clear for s in SECRETS), f"a secret without TLS, {what}")
        need(b"MAIL" not in play.clear, f"a mail without TLS, {what}")
    problem, step = answer["problem"], play.NAMES.get(play.step, play.step)
    fine = play.fault in ("none", "pieces") or play.step == "QUIT" or play.fault == "twice" and play.step == "BODY" or play.fault == "early" and play.step == "BODY"
    partial = play.step in ("RCPT", "RCPT2") and play.fault in ("refuse", "echo") and play.code != 421
    if play.fault == "early" and play.step == "DATA" and answer["receipt"]:
        # The words came after the mail had left, so they look like the answer to it.
        need(play.body and answer["receipt"]["answer"] == "250 what comes next", what)
    elif fine or partial:
        need(answer["receipt"] and play.body, f"expected success, {what}")
        rejected = [r["address"] for r in answer["receipt"]["rejected"]]
        need(rejected == ([["one@example.org"], ["two@example.org"]][play.step == "RCPT2"] if partial else []), f"rejected, {what}")
        need(not any(shows(r["answer"], s) for r in [answer["receipt"], *answer["receipt"]["rejected"]] for s in SECRETS), f"a secret, {what}")
    else:
        need(problem and problem.endswith(f": 127.0.0.1:{play.port}"), f"expected a problem with the place, {what}")
        # With all of the mail at the server only a refusal is certain.
        unclear = play.body and not (play.step == "BODY" and play.fault in ("refuse", "echo"))
        need(answer["unclear"] == unclear, f"expected unclear {unclear}, {what}")
        if not unclear and play.fault not in ("early", "nothing") and not (play.fault == "reset" and problem.startswith("cannot connect")):
            need(problem.startswith(step), f"expected the step {step}, {what}")
        if play.fault in ("refuse", "echo"):
            need(f": {play.code} " in problem and ("no way" in problem or "unknown command:" in problem), f"expected the answer of the server, {what}")
        if play.fault == "late":
            need(f"timed out after {fields['timeoutMillis']} ms" in problem and took < 1.5, f"expected a time-out, {what}")
        if play.fault in ("huge", "endless"):
            need("longer than 64 KiB" in problem, f"expected the limit, {what}")
        if play.fault == "nothing" and play.step == "EHLO":
            need(problem.startswith("STARTTLS failed: the server does not offer it") and play.log == ["EHLO"], f"expected no STARTTLS, {what}")
        need(len(problem) < 700, f"a long reason, {what}")
    counts[f"plays with {play.fault}"] += 1


# Fixed cases.

def fixed(client, roots, servers):
    def refused(words, server=None, **letter):
        answer = client.ask(server or settings(1, "Plain"), plain_letter(**letter))
        need(words in answer["problem"] and not answer["unclear"], f"expected {words!r} for {letter or server}, found {answer}")
        counts["fixed cases"] += 1
    for end in ("\n", "\r", "\r\n", "\0", "\x7f"):
        attack = end + "Bcc: eve@example.org"
        for field in ("from", "to", "cc", "bcc", "replyTo"):
            for value in ("ada@example.org" + attack, f"Ada{attack} <ada@example.org>", attack + "ada@example.org"):
                refused(f"the address in {'reply-to' if field == 'replyTo' else field} has a line break", **{field: value if field == "from" else [value]})
        refused("the header Subject has a line break", subject="hi" + attack)
        refused("the header X-A has a line break", headers=["X-A: b" + attack])
        refused("expected a header such as", headers=["X-A" + attack])
        refused("expected an id such as", id="a@b" + attack)
        refused("without control characters", files=[{"name": "a" + attack, "contentType": "a/b", "data": ""}])
        refused("expected a contentType", files=[{"name": "a", "contentType": "a/b" + attack, "data": ""}])
        refused("expected a host name in the field name", settings(1, "Plain", name="x" + attack))
        refused("the login of the mail server has a line break", settings(1, "Tls", user="x", password="y" + attack))
        refused("the login of the mail server has a line break", settings(1, "Tls", user="x" + attack, password="y"))
    for address in ("", "ada", "@", "a@", "@b", "a@b@c", "a b@c", "a@b c", "a@b..c", "a@b.", "<a@b", "a@b>", "a@b, c@d", "Ada <>", "a>@b", "a@b>c", "a@-<", 'a"@b', "a@b SIZE=1", "l" * 65 + "@b", "a@" + "d" * 64, "a@" + "d." * 130 + "e"):
        refused("expected an address such as", to=[address])
    for name in ("Bcc", "bcc", "From", "Content-Type", "Subject", "Message-ID", "Date", "Resent-Bcc", "MIME-Version"):
        refused("leave it out of headers", headers=[name + ": x"])
    refused("found a line without a colon", headers=["X-Key " + TOKEN])
    refused("no recipient", to=[])
    refused("has a word of more than 900 bytes", headers=["X-A: " + "x" * 901])
    refused("cannot have the type", files=[{"name": "a", "contentType": "message/rfc822", "data": ""}])
    refused("connection refused: 127.0.0.1:1")
    refused("a login without TLS", settings(1, "Plain", user="a", password="b"))
    refused("no password and no token", settings(1, "Tls", user="a"))
    refused("but no user", settings(1, "Tls", password="a"))
    by = {s.security: s for s in servers if s.login}
    login = {"user": USER, "password": PASSWORD}
    # Another authority, another name, and a server that speaks no TLS at all.
    refused("the TLS handshake failed: ", settings(by["StartTls"].port, "StartTls", **login))
    refused("the TLS handshake failed: ", settings(by["Tls"].port, "Tls", **login))
    refused("certificate is not for this host", settings(servers[-1].port, "Tls", roots=roots, host="127.0.0.2"))
    refused("the TLS handshake failed: ", settings(by["Plain"].port, "Tls", roots=roots, **login))
    refused("STARTTLS failed: the server does not offer it", settings(by["Plain"].port, "StartTls", roots=roots, **login))

    def read(url, **wanted):
        got = client.ask(url=url)
        need(got["server"], f"{url}: {got}")
        for key, value in {**settings(0, "StartTls", host="mail.example.org", timeoutMillis=30000), **wanted}.items():
            need(got["server"][key] == value, f"{url}: {key} is {got['server'][key]!r} instead of {value!r}")
        counts["fixed cases"] += 1
    read("smtp://mail.example.org", port=587)
    read("smtps://mail.example.org", port=465, security="Tls")
    read("smtps://ada%40example.org:pa%20ss%22w%5C%C3%B6rd%255@mail.example.org:99?roots=/a/b.pem&name=www.example.org", port=99, security="Tls", user=USER, password=PASSWORD, roots="/a/b.pem", name="www.example.org")
    read("smtp://mail.example.org?tls=none", port=25, security="Plain")
    read("smtp://a:b:c@mail.example.org:2525?tls=none&login=plain", port=2525, security="Plain", plainLogin=True, user="a", password="b:c")
    read("smtp://a:b/c@mail.example.org", port=587, user="a", password="b/c")
    read("smtp://a+b:c+d@mail.example.org", port=587, user="a+b", password="c+d")
    read("smtp://[::1]:26", host="[::1]", port=26)
    for url in ("http://x", "smtp://a:p%4;@h", "smtp://a:p%4@h", "smtp://", "smtp://a:sec?ret@h", "smtp://a:sec@ret@h", "smtps://h?tls=none", "smtp://h?tls=no", "smtp://h?what=1", "smtp://h:0", "smtp://h:x", "smtp://:sec@h", "smtp://h/path", "ada:secret@h", "smtp://ada:secret", "smtps://secret/x"):
        got = client.ask(url=url)
        need(got["problem"] and "sec" not in got["problem"] and "ret" not in got["problem"], f"{url}: {got}")
        counts["fixed cases"] += 1


def certificate(folder):
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "9", "-subj", "/CN=fuzz",
                    "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1", "-keyout", folder / "key.pem", "-out", folder / "cert.pem"],
                   check=True, capture_output=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(folder / "cert.pem", folder / "key.pem")
    return context


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=20)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    failure = ""
    # The server reports each connection that a test breaks.
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        (folder / "send.duo").write_text(SOURCE, encoding="utf8")
        subprocess.run([HERE.parent / "duoryn", "build", folder / "send.duo", "-o", folder / "send"], check=True, stdout=subprocess.DEVNULL)
        context, roots = certificate(folder), str(folder / "cert.pem")
        servers = [Real(context, security, login, **options) for security in ("Plain", "StartTls", "Tls")
                   for login, options in ((False, {}), (True, {}), (False, {"enable_SMTPUTF8": False, "data_size_limit": 60000}))]
        servers.append(Real(context, "Tls", False, "127.0.0.2"))
        for server in servers:
            server.start()
        client = Client(folder / "send")
        end, number = time.time() + args.seconds, 0
        try:
            fixed(client, roots, servers)
            while time.time() < end:
                number += 1
                rng = random.Random(f"{args.seed}/{number}")
                if rng.random() < .5:
                    real_round(client, rng, servers[:-1], roots)
                else:
                    play_round(client, rng, context, roots)
        except Wrong as problem:
            failure = f"seed {args.seed}, round {number}: {problem}"
        client.process.stdin.close()
        client.process.wait(10)
        for server in servers:
            server.stop()
    if failure:
        print(failure[:3000])
    print(", ".join(f"{name} {count}" for name, count in sorted(counts.items())))
    print(f"{number} rounds, {int(bool(failure))} failures")
    sys.exit(bool(failure))


if __name__ == "__main__":
    main()
