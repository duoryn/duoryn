"""Store, read, list and delete random objects through the module s3.

The store is a server in this file. It checks every signature with an own
implementation of AWS Signature Version 4, keeps the objects, and sometimes
refuses, answers with nonsense or breaks off. A model knows what each operation
has to return. The signatures of the examples in the documentation of Amazon S3
are checked first. Links have to work for another HTTP client. Needs the openssl
command.

    python3 -B tests/s3_fuzz.py --seconds 60 --seed 1

With `--store URL` the objects go to a real server instead, such as MinIO, into a
new bucket. The environment names its key in S3_KEY_ID and S3_SECRET.
"""
import argparse
import base64
import collections
import contextlib
import datetime
import email.utils
import hashlib
import hmac
import http.client
import http.server
import json
import os
from pathlib import Path
import random
import re
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import quote, unquote, unquote_to_bytes, urlsplit
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
SOURCE = '''use s3
use client
use crypto

record Command { op: Text, bucket: S3Bucket, key: Text = "", data: Text = "", headers: List<Text> = [], from: Int = 0, to: Int = 0, now: Int = 0, method: Text = "GET", query: Map<Text, Text> = emptyMap() }
record Found { data: Text, size: Int, contentType: Text, etag: Text, modified: Int, headers: List<Text> }

fn good(json: Text) -> Text { return "{\\"ok\\":" + json + "}" }
fn bad(reason: Text) -> Text { return "{\\"err\\":" + toJson(reason) + "}" }
fn say<T>(result: Result<T>) -> Text { return match result { Ok(value) { good(toJson(value)) } Err(reason) { bad(reason) } } }

fn found(result: Result<Option<S3Object>>) -> Text {
    match result {
        Ok(object) {
            match object {
                Some(o) { return good(toJson(Found { data: base64(o.data), size: o.size, contentType: o.contentType, etag: o.etag, modified: o.modified, headers: o.headers })) }
                None { return good("null") }
            }
        }
        Err(reason) { return bad(reason) }
    }
}

fn run(c: Command) -> Text uses connect, files, clock, random {
    let data = if c.op.endsWith("file") { bytes(0) } else { fromBase64(c.data).getOr(bytes(0)) }
    match c.op {
        "put" { return say(s3Put(c.bucket, c.key, data, c.headers)) }
        "get" { return found(s3Get(c.bucket, c.key)) }
        "range" { return found(s3GetRange(c.bucket, c.key, c.from, c.to)) }
        "head" { return found(s3Head(c.bucket, c.key)) }
        "delete" { return say(s3Delete(c.bucket, c.key)) }
        "store file" { return say(s3PutFile(c.bucket, c.key, c.data, c.headers)) }
        "load file" { return found(s3GetFile(c.bucket, c.key, c.data)) }
        "list" { return say(s3List(c.bucket, c.key, c.data)) }
        "link" { return say(s3Link(c.bucket, c.method, c.key, c.to, c.now)) }
        "sign" { return match s3Request(c.bucket, c.method, c.key, c.query, c.headers, data, c.now) { Ok(r) { good(toJson([r.url] + r.headers)) } Err(reason) { bad(reason) } } }
        else { return bad("unknown operation") }
    }
}

fn main() uses console, input, connect, files, clock, random {
    while true {
        match readLine()? {
            Some(line) { print(run(fromJson<Command>(line)?)) }
            None { return }
        }
    }
}
'''
KEY, SECRET, SESSION = "AKIDFUZZ/1+x", "s3cr3t/wJalr+Key", "FwoGZXIvYXdzEBY/+=="
counts = collections.Counter()


class Wrong(Exception):
    pass


def need(condition, what):
    if not condition:
        raise Wrong(what)


# Signature Version 4, written from its specification.

def mac(key, text):
    return hmac.new(key, text.encode(), hashlib.sha256).digest()


def seal(secret, stamp, region, canonical):
    scope = f"{stamp[:8]}/{region}/s3/aws4_request"
    text = f"AWS4-HMAC-SHA256\n{stamp}\n{scope}\n{hashlib.sha256(canonical.encode()).hexdigest()}"
    return mac(mac(mac(mac(mac(b"AWS4" + secret.encode(), stamp[:8]), region), "s3"), "aws4_request"), text).hex()


def canonical_query(raw, leave=()):
    pairs = [part.partition("=") for part in raw.split("&")] if raw else []
    pairs = [(quote(unquote_to_bytes(n), safe="-_.~"), quote(unquote_to_bytes(v), safe="-_.~")) for n, _, v in pairs if n not in leave]
    return "&".join(f"{n}={v}" for n, v in sorted(pairs))


def canonical(method, path, query, headers, signed, payload):
    lines = "".join(f"{name}:{' '.join(','.join(headers[name]).split())}\n" for name in signed.split(";"))
    return "\n".join([method, quote(unquote_to_bytes(path), safe="/-_.~"), query, lines, signed, payload])


# The store.

class Store(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, context=None):
        super().__init__(("127.0.0.1", 0), Handler)
        self.objects, self.plan, self.problem, self.session, self.style, self.spaces, self.page = {}, None, "", "", False, "+", 3
        self.region, self.seen = "eu-central-1", 0
        # Unfinished uploads, and what to do wrong with the requests that follow.
        self.uploads, self.faults, self.lock, self.most = {}, [], threading.Lock(), 0
        if context:
            self.socket = context.wrap_socket(self.socket, server_side=True)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def handle_error(self, request, client_address):
        pass


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def answer(self, status, body=b"", headers=()):
        self.send_response_only(status)
        for name, value in headers:
            self.send_header(name, value)
        if status != 204 and not any(name == "Content-Length" for name, _ in headers):
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def refuse(self, status, code, words="Some <words> & more", headers=()):
        self.answer(status, f'<?xml version="1.0" encoding="UTF-8"?>\n<Error><Code>{code}</Code><Message>{escape(words)}</Message><RequestId>1</RequestId></Error>'.encode(), [("Content-Type", "application/xml"), *headers])

    def check(self, path, query, body):
        """What is wrong with the signature."""
        store, headers = self.server, collections.defaultdict(list)
        for name, value in self.headers.items():
            headers[name.lower()].append(value.encode("latin-1").decode())
        pairs = dict(part.partition("=")[::2] for part in query.split("&")) if query else {}
        if "X-Amz-Signature" in pairs:
            get = {name: unquote(value) for name, value in pairs.items()}
            credential, stamp, signed, given = get["X-Amz-Credential"], get["X-Amz-Date"], get["X-Amz-SignedHeaders"], get["X-Amz-Signature"]
            payload, query, token, seconds = "UNSIGNED-PAYLOAD", canonical_query(query, ["X-Amz-Signature"]), get.get("X-Amz-Security-Token", ""), int(get["X-Amz-Expires"])
            if get["X-Amz-Algorithm"] != "AWS4-HMAC-SHA256":
                return "algorithm"
        else:
            found = re.fullmatch(r"AWS4-HMAC-SHA256 Credential=(\S+), SignedHeaders=(\S+), Signature=([0-9a-f]{64})", self.headers["Authorization"] or "")
            if not found:
                return "form of the header Authorization"
            credential, signed, given = found.groups()
            stamp, payload, query, token, seconds = headers["x-amz-date"][0], headers["x-amz-content-sha256"][0], canonical_query(query), headers.get("x-amz-security-token", [""])[0], 300
            if payload != hashlib.sha256(body).hexdigest():
                return "digest of the body"
            missing = {name for name in headers if name.startswith("x-amz-") or name in ("host", "content-type", "content-md5", "range")} - set(signed.split(";"))
            if missing:
                return f"headers without a signature {missing}"
        if signed.split(";") != sorted(set(signed.split(";"))) or "host" not in signed.split(";"):
            return f"signed headers {signed}"
        age = (datetime.datetime.now(datetime.timezone.utc) - datetime.datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=datetime.timezone.utc)).total_seconds()
        if not -5 < age < seconds:
            return "time"
        if credential != f"{KEY}/{stamp[:8]}/{store.region}/s3/aws4_request" or token != store.session:
            return f"credential {credential} or token"
        wanted = seal(SECRET, stamp, store.region, canonical(self.command, path, query, headers, signed, payload))
        return "" if hmac.compare_digest(wanted, given) else "signature"

    def handle_any(self):
        store = self.server
        body = self.rfile.read(int(self.headers["Content-Length"] or 0))
        path, _, query = self.requestline.split(" ")[1].partition("?")
        store.seen += 1
        if problem := self.check(path, query, body):
            store.problem = f"{problem} of {self.requestline} {dict(self.headers)}"
            return self.refuse(403, "SignatureDoesNotMatch")
        plan, store.plan = store.plan, None
        if plan:
            return self.misbehave(plan)
        if store.style:
            if not self.headers["Host"].startswith("fuzz-bucket.localhost:"):
                return self.refuse(404, "NoSuchBucket")
            key = path[1:]
        else:
            bucket, _, key = path[1:].partition("/")
            if bucket != "fuzz-bucket":
                return self.refuse(404, "NoSuchBucket")
        key = unquote(key, errors="strict")
        with store.lock:
            fault = store.faults.pop(0) if store.faults else None
        if fault in ("slow down", "empty", "gone", "html"):
            return self.misbehave(fault)
        fields = {name: unquote(value) for name, _, value in (part.partition("=") for part in query.split("&"))}
        if "uploads" in fields or "uploadId" in fields:
            return self.in_parts(key, fields, body, fault)
        if not key:
            if self.command != "GET":
                store.problem = f"{self.command} of the whole bucket"
            return self.listing({name: unquote(value, errors="strict") for name, _, value in (part.partition("=") for part in query.split("&"))})
        if self.command == "PUT":
            if self.headers["If-None-Match"] == "*" and key in store.objects:
                return self.refuse(412, "PreconditionFailed", "At least one of the pre-conditions you specified did not hold")
            kept = [(name, value) for name, value in self.headers.items() if name.lower().startswith("x-amz-meta-") or name.lower() in ("content-type", "cache-control")]
            store.objects[key] = {"data": body, "headers": kept, "time": int(time.time()), "etag": hashlib.md5(body).hexdigest()}
            return self.answer(200, b"", [("ETag", f'"{store.objects[key]["etag"]}"')])
        if self.command == "DELETE":
            store.objects.pop(key, None)
            return self.answer(204)
        item = store.objects.get(key)
        if not item:
            return self.refuse(404, "NoSuchKey")
        headers = [*item["headers"], ("ETag", f'"{item["etag"]}"'), ("Last-Modified", email.utils.formatdate(item["time"], usegmt=True))]
        data, size = item["data"], len(item["data"])
        if self.command == "HEAD":
            if fault == "no size":
                self.send_response_only(200)
                self.send_header("Transfer-Encoding", "chunked")
                self.send_header("ETag", f'"{item["etag"]}"')
                return self.end_headers()
            if fault == "no etag":
                headers = [(name, value) for name, value in headers if name != "ETag"]
            return self.answer(200, b"", [*headers, ("Content-Length", str(size))])
        if wish := self.headers["Range"]:
            first, last = map(int, re.fullmatch(r"bytes=(\d+)-(\d+)", wish).groups())
            if first >= size:
                return self.refuse(416, "InvalidRange")
            if (match := self.headers["If-Match"]) and not item.get("blind") and match != f'"{item["etag"]}"':
                return self.refuse(412, "PreconditionFailed")
            part = data[first:last + 1]
            if fault in ("changed", "changed unseen"):
                # Not every store looks at If-Match.
                other = data[:-1] + bytes([data[-1] ^ 1])
                store.objects[key] = item | {"data": other, "etag": hashlib.md5(other).hexdigest(), "blind": fault == "changed unseen"}
            if fault == "other part":
                part = part[:-1]
            return self.answer(206, part, [*headers, ("Content-Range", f"bytes {first}-{first + len(part) - 1}/{size}")])
        self.answer(200, data, headers)

    def in_parts(self, key, fields, body, fault):
        """An upload in parts: begin, store a part, finish, give up."""
        store = self.server
        kept = [(name, value) for name, value in self.headers.items() if name.lower().startswith("x-amz-meta-") or name.lower() in ("content-type", "cache-control")]
        if self.command == "POST" and "uploads" in fields:
            if self.headers["If-None-Match"]:
                store.problem = "a condition at the start of an upload"
            name = f"id+/{len(store.uploads)}=&{random.random()}"
            store.uploads[name] = {"key": key, "headers": kept, "parts": {}}
            return self.answer(200, f"<InitiateMultipartUploadResult><Bucket>b</Bucket><Key>k</Key><UploadId>{escape(name)}</UploadId></InitiateMultipartUploadResult>".encode())
        upload = store.uploads.get(fields["uploadId"])
        if not upload or upload["key"] != key:
            return self.refuse(404, "NoSuchUpload")
        if self.command == "DELETE":
            del store.uploads[fields["uploadId"]]
            return self.answer(204)
        if self.command == "PUT":
            etag = hashlib.md5(body).hexdigest()
            upload["parts"][int(fields["partNumber"])] = (etag, body)
            return self.answer(200, b"", [("ETag", f'"{etag}"')] if fault != "no tag" else [])
        if fault == "late":
            return self.answer(200, b'<?xml version="1.0" encoding="UTF-8"?>\n   \n<Error><Code>InternalError</Code><Message>We are sorry</Message></Error>')
        if self.headers["If-None-Match"] == "*" and key in store.objects:
            return self.refuse(412, "PreconditionFailed")
        named = re.findall(r"<Part><PartNumber>(\d+)</PartNumber><ETag>&quot;(\w+)&quot;</ETag></Part>", body.decode())
        parts = upload["parts"]
        if [int(n) for n, _ in named] != list(range(1, len(parts) + 1)) or any(parts[int(n)][0] != etag for n, etag in named) or any(len(parts[n][1]) < 5242880 for n in range(1, len(parts))):
            store.problem = f"wrong parts {named}"
            return self.refuse(400, "InvalidPart")
        data = b"".join(parts[n][1] for n in sorted(parts))
        etag = hashlib.md5(b"".join(bytes.fromhex(parts[n][0]) for n in sorted(parts))).hexdigest() + f"-{len(parts)}"
        store.objects[key] = {"data": data, "headers": upload["headers"], "time": int(time.time()), "etag": etag}
        del store.uploads[fields["uploadId"]]
        if fault == "lost":
            self.close_connection = True
            return
        self.answer(200, f"<CompleteMultipartUploadResult><ETag>&quot;{etag}&quot;</ETag></CompleteMultipartUploadResult>".encode())

    do_GET = do_PUT = do_HEAD = do_DELETE = do_POST = handle_any

    def listing(self, query):
        store = self.server
        if query.get("list-type") != "2" or not set(query) <= {"list-type", "encoding-type", "prefix", "continuation-token"}:
            return self.refuse(400, "InvalidArgument", str(query))
        encoded = query.get("encoding-type") == "url"

        def shown(key):
            if not encoded:
                return escape(key, {'"': "&quot;"})
            return quote(key, safe="/-_.~*").replace("%20", store.spaces)
        # UTF-8 order.
        keys = sorted((key for key in store.objects if key.startswith(query.get("prefix", ""))), key=str.encode)
        if after := query.get("continuation-token"):
            last = base64.b64decode(after.removeprefix("+/ü&=")).decode()
            keys = [key for key in keys if key.encode() > last.encode()]
        page, rest = keys[:store.page], keys[store.page:]
        gap = random.choice(["", "\n", "\n  "])
        lines = ['<?xml version="1.0" encoding="UTF-8"?>\n<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><Name>fuzz-bucket</Name>', f"<Prefix>{shown(query.get('prefix', ''))}</Prefix>",
                 f"<IsTruncated>{'true' if rest else 'false'}</IsTruncated>", *(["<EncodingType>url</EncodingType>"] if encoded else [])]
        if rest:
            lines.append("<NextContinuationToken>" + escape("+/ü&=" + base64.b64encode(page[-1].encode()).decode()) + "</NextContinuationToken>")
        for key in page:
            item = store.objects[key]
            stamp = datetime.datetime.fromtimestamp(item["time"], datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            lines.append(f"<Contents>{gap}<Key>{shown(key)}</Key>{gap}<LastModified>{stamp}</LastModified>{gap}<ETag>{random.choice(['&quot;', '&#34;', '&#x22;'])}{item['etag']}&quot;</ETag>{gap}<Size>{len(item['data'])}</Size><StorageClass>STANDARD</StorageClass></Contents>")
        self.answer(200, (gap.join(lines) + "</ListBucketResult>" + gap).encode(), [("Content-Type", "application/xml")])

    def misbehave(self, plan):
        if plan == "slow down":
            return self.refuse(503, "SlowDown", "Please reduce your request rate.")
        if plan == "echo":
            return self.refuse(400, "InvalidToken", f"The secret {SECRET} or the token {self.server.session} is wrong, {self.server.session[:12]} {SECRET[:12]}" + " x" * 500)
        if plan == "heavy":
            return self.answer(403, b"<Error><Code>Heavy</Code><Message>" + b"&" * 3900000 + b"</Message></Error>")
        if plan == "region":
            return self.refuse(301, "PermanentRedirect", headers=[("x-amz-bucket-region", "ap-south-1")])
        if plan == "html":
            return self.answer(502, b"<html>Bad Gateway</html>")
        if plan == "same page":
            return self.answer(200, b"<ListBucketResult><IsTruncated>true</IsTruncated><NextContinuationToken>a+b</NextContinuationToken></ListBucketResult>")
        if plan == "heavy list":
            return self.answer(200, b"<ListBucketResult><IsTruncated>false</IsTruncated><Contents><Key>" + b"&" * 3900000 + b"</Key><Size>1</Size></Contents></ListBucketResult>")
        if plan == "empty":
            return self.answer(500)
        if plan == "teapot":
            return self.answer(404, b"nothing here")
        if plan == "cut":
            self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nabc")
        if plan == "nonsense":
            self.wfile.write(b"what?\r\n\r\n")
        self.close_connection = True


PLANS = {"heavy": "Heavy: &&&", "slow down": "SlowDown: Please reduce your request rate. (status 503)", "echo": "InvalidToken: The secret *** or the token ", "region": "PermanentRedirect: Some <words> & more (status 301), the bucket is in the region \"ap-south-1\"",
         "html": "the store answered with status 502", "empty": "the store answered with status 500", "teapot": "the store answered with status 404", "cut": "connection closed within the response", "gone": "connection closed before the response", "nonsense": "expected a response such as"}


class Client:
    def __init__(self, program):
        self.process = subprocess.Popen([program], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf8")

    def memory(self):
        """The most memory so far in KiB."""
        return int(re.search(r"VmHWM:\s+(\d+)", Path(f"/proc/{self.process.pid}/status").read_text())[1])

    def ask(self, op, bucket, **fields):
        self.process.stdin.write(json.dumps({"op": op, "bucket": bucket, **fields}) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        need(line, f"the program ended with {self.process.poll()}")
        answer = json.loads(line)
        need(not any(s[i:i + 8] in answer.get("err", "") for s in (SECRET, SESSION) for i in range(len(s) - 7)), f"a reason shows a secret: {answer}")
        return answer


def some_key(rng):
    word = lambda: "".join(rng.choice("ab z09-_.~+/&=?#%$@!*'(),;:<>\"\\^`{|}[]\u00fc\u6f22\U0001f389\n\t\x01\x7f") for _ in range(rng.randrange(1, 9)))
    return rng.choice([word(), word() + "/" + word(), "a//b/" + word(), "/" + word(), word() + "/", "a/../" + word(), "%2F", "a+b c", ".", "..", "~", "a%20b", "&amp;", "Key</Key>", "k" * 1024, "\u6f22" * 341])[:1024]


def bucket_for(store, roots, secure):
    host = f"localhost:{store.server_address[1]}"
    return {"endpoint": f"http{'s' if secure else ''}://{host}", "region": store.region, "name": "fuzz-bucket", "keyId": KEY, "secret": SECRET, "sessionToken": store.session,
            "hostStyle": store.style, "timeoutMillis": 8000, "maxBytes": 4000000, "roots": roots if secure else ""}


def file_round(client, rng, store, bucket, folder):
    """Files of all sizes go to the store and come back, while some requests fail."""
    part, key, path, back = 8388608, some_key(rng), folder / "file", folder / "back"
    size = rng.choice([0, 1, 5000, part - 1, part, part + 1, 2 * part, 4 * part, 4 * part + 1, rng.randrange(3 * part), rng.randrange(5 * part)])
    data = rng.randbytes(1000003) * (size // 1000003 + 1)
    data = data[:size]
    path.write_bytes(data)
    store.problem, store.faults = "", []
    large = size > part
    odds = rng.random()
    broken = large and odds < .15
    if broken:
        store.faults = ["slow down"] * 40 if odds < .05 else [None] * rng.randrange(1, 3) + ["slow down"] * 40
    elif large and odds < .6:
        store.faults = [None] + [rng.choice([None, None, "slow down", "empty", "gone", "html", "late"]) for _ in range(rng.randrange(4))]
    elif large and odds < .65:
        store.faults, broken = [None, "no tag"], True
    elif large and odds < .75:
        store.faults = [None] * (1 + -(-size // part)) + ["lost"]
    before = store.objects.get(key)
    headers = ["Content-Type: video/mp4", "x-amz-meta-a: 1"] + (["If-None-Match: *"] if rng.random() < .3 else [])
    answer = client.ask("store file", bucket, key=key, data=str(path), headers=headers)
    what = f"file of {size} bytes, {odds}, {str(answer)[:400]}, {store.problem}"
    need(not store.problem, what)
    store.faults = []
    if broken or before and len(headers) == 3:
        need("err" in answer and store.objects.get(key) is before, what)
        # Whoever refuses 40 requests also refuses to clean up.
        need(not store.uploads or "SlowDown" in answer["err"], f"an upload is left, {what}")
        store.uploads.clear()
        counts["files refused"] += 1
        return
    if large and .65 <= odds < .75:
        # The object is there, and nobody claims that it is not.
        need(answer.get("err", "").startswith("unclear whether the object is stored: "), what)
        answer = {"ok": store.objects[key]["etag"]}
        counts["lost answers"] += 1
    need(answer.get("ok") == store.objects[key]["etag"] and store.objects[key]["data"] == data and not store.uploads, what)
    counts["files stored"] += 1
    odds, old = rng.random(), rng.choice([None, b"old"])
    back.unlink(missing_ok=True)
    if old:
        back.write_bytes(old)
    if odds < .3:
        store.faults = [None] + [rng.choice([None, "slow down", "empty", "gone", "html"]) for _ in range(rng.randrange(4))]
    if .3 < odds < .4:
        store.faults = rng.choice([["no size"], *[["no etag"]] * (size > part), [None, "other part"], *[[None, "changed"], [None, "changed unseen"]] * (size > 4 * part)])
    wrong = .3 < odds < .4 and (size > 0 or store.faults == ["no size"])
    answer = client.ask("load file", bucket, key=key, data=str(back))
    what = f"file of {size} bytes back, {odds}, {str(answer)[:400]}, {store.problem}"
    need(not store.problem and sorted(p.name for p in folder.iterdir()) in (["back", "file"], ["file"]), f"{what} {list(folder.iterdir())}")
    if wrong:
        need("err" in answer and (back.read_bytes() if old else back.exists()) == (old or False), what)
        counts["files refused"] += 1
    else:
        need("ok" in answer and answer["ok"]["size"] == size and answer["ok"]["data"] == "" and back.read_bytes() == data and back.stat().st_mode & 0o777 == 0o600, what)
        counts["files read"] += 1
    store.faults = []
    store.objects.pop(key, None)
    need(client.ask("load file", bucket, key=key, data=str(back)) == {"ok": None}, "a file without an object")
    need(client.memory() < 120000, f"{client.memory()} KiB")


def one_round(client, rng, store, bucket, secure, context):
    place = ": " + ("fuzz-bucket." if store.style else "") + bucket["endpoint"].split("//")[1]
    model = store.objects
    key = rng.choice(sorted(model)) if model and rng.random() < .6 else some_key(rng)
    op = rng.choice(["put", "put", "put", "get", "get", "range", "head", "delete", "list", "list", "link", "sign"])
    if op == "delete" and rng.random() < .5:
        op = "get"
    plan = store.plan = rng.choice([*PLANS]) if op not in ("link", "sign") and rng.random() < .12 else None
    store.problem, store.seen = "", 0
    before = dict(model)
    fields = {"key": key}
    if op == "put":
        data = rng.randbytes(rng.choice([0, 1, 100, 5000, rng.randrange(300000)]))
        headers = rng.sample(["Content-Type: image/png", "Cache-Control: max-age=60,  public", "x-amz-meta-Owner:  7   \u00fc 8 ", "X-Amz-Meta-b: a,b;c", "x-amz-meta-a-b:1", "x-amz-meta-a: 2"], rng.randrange(4))
        if rng.random() < .2:
            headers.append("If-None-Match: *")
        fields |= {"data": base64.b64encode(data).decode(), "headers": headers}
    if op == "range":
        size = len(model[key]["data"]) if key in model else 9
        first = rng.randrange(size + 2)
        fields |= {"from": first, "to": first + rng.choice([1, 2, 100, size + 1])}
    if op == "list":
        prefix = rng.choice(["", "", "a", "a/", "a//", "%", key[:rng.randrange(4)]])
        fields = {"key": prefix, "data": ""}
        store.page, store.spaces = rng.choice([1, 3, 1000]) if len(model) < 30 else 20, rng.choice(["+", "%20"])
    if op == "link":
        return link_round(client, rng, store, bucket, key, secure, context)
    if op == "sign":
        return sign_round(client, rng, bucket, key)
    # The limit is for the bytes of an object, not for its size or for a list.
    answer = client.ask(op, bucket | ({"maxBytes": 1} if op in ("head", "list") and rng.random() < .3 else {}), **fields)
    what = f"{op} {fields if op != 'put' else key!r} with {plan}: {str(answer)[:600]}, {store.problem}"
    need(not store.problem, what)
    if plan == "gone" and store.seen == 2:
        # The connection was not new, so fetch() has asked again.
        plan = None
        counts["asked again"] += 1
    if plan:
        counts["refusals"] += 1
        need(model == before, f"something changed, {what}")
        reason = PLANS[plan]
        if op == "head" and plan in ("heavy", "slow down", "echo", "region", "teapot", "cut"):
            # A HEAD has no body, so the cause is missing too.
            if plan in ("teapot", "cut"):
                need("ok" in answer and (answer["ok"] is None) == (plan == "teapot"), what)
                return
            reason = "the store answered with status "
        if secure and plan == "cut" and answer.get("err", "").startswith("connection lost"):
            reason = "connection lost"
        need(answer.get("err", "").startswith(reason) and answer["err"].endswith(place), f"expected {reason!r}, {what}")
        need(len(answer["err"]) < 500, f"a long reason, {what}")
        return
    counts[op] += 1
    if op == "put":
        if "If-None-Match: *" in fields["headers"] and key in before:
            need(answer.get("err", "").startswith("PreconditionFailed: ") and model == before, what)
            counts["conditions"] += 1
            return
        need(answer.get("ok") == hashlib.md5(data).hexdigest(), what)
        need(model[key]["data"] == data and {k: v for k, v in model.items() if k != key} == {k: v for k, v in before.items() if k != key}, f"other objects, {what}")
        return
    if op == "delete":
        before.pop(key, None)
        need(answer.get("ok") is True and model == before, what)
        return
    if op == "list":
        keys, pages = [], 0
        while True:
            need("ok" in answer, what)
            pages += 1
            keys += answer["ok"]["objects"]
            if not answer["ok"]["next"]:
                break
            answer = client.ask("list", bucket, key=prefix, data=answer["ok"]["next"])
        wanted = [{"key": k, "size": len(model[k]["data"]), "etag": model[k]["etag"], "modified": model[k]["time"] * 1000} for k in sorted(model, key=str.encode) if k.startswith(prefix)]
        need(keys == wanted and pages == max(1, -(-len(wanted) // store.page)) and not store.problem, f"list of {prefix!r} in {pages} pages: {keys} instead of {wanted}, {store.problem}")
        counts["pages"] += pages
        return
    if key not in model:
        need(answer.get("ok", 0) is None, what)
        counts["missing"] += 1
        return
    item = model[key]
    if op == "range" and fields["from"] >= len(item["data"]):
        need(answer.get("err", "").startswith("InvalidRange: "), what)
        return
    data = item["data"][fields["from"]:fields["to"]] if op == "range" else item["data"] if op == "get" else b""
    got = answer.get("ok")
    need(got and base64.b64decode(got["data"]) == data and got["size"] == len(item["data"]) and got["etag"] == item["etag"] and got["modified"] == item["time"] * 1000, what)
    need(got["contentType"] == dict(item["headers"]).get("Content-Type", ""), what)
    for name, value in item["headers"]:
        need(f"{name}: {value}".encode("latin-1").decode() in got["headers"], f"{name}, {what}")


def link_round(client, rng, store, bucket, key, secure, context):
    method, seconds, now = rng.choice(["GET", "PUT", "HEAD", "DELETE"]), rng.choice([1, 60, 604800]), int(time.time() * 1000)
    late = rng.random() < .2
    answer = client.ask("link", bucket, key=key, method=method, to=seconds, now=now - 1000 * (seconds + 5) if late else now)
    need("ok" in answer, f"link: {answer}")
    url = urlsplit(answer["ok"])
    need(answer["ok"].isascii() and url.scheme == ("https" if secure else "http") and url.netloc == ("fuzz-bucket." if store.style else "") + bucket["endpoint"].split("//")[1], f"link {answer}")
    if seconds == 1 and not late:
        counts["link"] += 1
        return
    connection = http.client.HTTPSConnection("localhost", store.server_address[1], context=context) if secure else http.client.HTTPConnection("localhost", store.server_address[1])
    # Everything behind the host, exactly as it stands in the URL.
    target = answer["ok"].split("/", 3)[3]
    connection.putrequest(method, "/" + target, skip_host=True)
    connection.putheader("Host", url.netloc)
    data = rng.randbytes(50) if method == "PUT" else b""
    connection.putheader("Content-Length", str(len(data)))
    connection.endheaders(data)
    response = connection.getresponse()
    got = response.read()
    connection.close()
    what = f"{method} {answer['ok']} gives {response.status} {got[:200]}, {store.problem}"
    if late:
        need(response.status == 403 and store.problem.startswith("time"), what)
    elif method == "PUT":
        need(response.status == 200 and store.objects[key]["data"] == data, what)
    elif method == "DELETE":
        need(response.status == 204 and key not in store.objects, what)
    elif key in store.objects:
        need(response.status == 200 and got == (store.objects[key]["data"] if method == "GET" else b""), what)
    else:
        need(response.status == 404, what)
    counts["link"] += 1


def sign_round(client, rng, bucket, key):
    """Requests of any form, compared with the own signature of this file."""
    query = {rng.choice(["a", "a-b", "a.b", "A", "acl", "z z", "\u00fc", "a+", "uploads"]): rng.choice(["", "1", "a b+c", "\u6f22=&/~"]) for _ in range(rng.randrange(4))}
    now, method, data = rng.randrange(0, 4 * 10**12), rng.choice(["GET", "POST"]), rng.randbytes(20)
    headers = [("X-Z", "a   b"), ("content-type", "text/plain"), ("x-amz-acl", "private")][:rng.randrange(4)]
    answer = client.ask("sign", bucket, key=rng.choice(["", key]), query=query, now=now, method=method, headers=[f"{n}:  {v} " for n, v in headers], data=base64.b64encode(data).decode())
    need("ok" in answer, f"sign: {answer}")
    url, lines = answer["ok"][0], dict((n.lower(), [v.strip()]) for n, _, v in (line.partition(":") for line in answer["ok"][1:]))
    rest = url.split("//", 1)[1]
    host, _, target = rest.partition("/")
    path, _, raw = ("/" + target).partition("?")
    stamp = datetime.datetime.fromtimestamp(now // 1000, datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    signed = ";".join(sorted({"host", *lines} - {"authorization"}))
    need(lines["x-amz-date"] == [stamp] and canonical_query(raw) == raw and {unquote(n): unquote(v) for n, _, v in (p.partition("=") for p in raw.split("&") if p)} == query, f"request {answer}")
    wanted = seal(SECRET, stamp, bucket["region"], canonical(method, path, raw, {**lines, "host": [host]}, signed, hashlib.sha256(data).hexdigest()))
    need(lines["authorization"] == [f"AWS4-HMAC-SHA256 Credential={KEY}/{stamp[:8]}/{bucket['region']}/s3/aws4_request, SignedHeaders={signed}, Signature={wanted}"], f"signature {answer} instead of {wanted}")
    counts["sign"] += 1


def fixed(client, bucket, store):
    # The examples of "Signature Calculations for the Authorization Header" and
    # "Authenticating Requests: Using Query Parameters" for Amazon S3.
    example = {"endpoint": "https://s3.amazonaws.com", "region": "us-east-1", "name": "examplebucket", "keyId": "AKIAIOSFODNN7EXAMPLE", "secret": "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "hostStyle": True}
    now = 1369353600000
    for key, method, headers, query, data, wanted in (
            ("test.txt", "GET", ["Range: bytes=0-9"], {}, b"", "f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"),
            ("test$file.text", "PUT", ["Date: Fri, 24 May 2013 00:00:00 GMT", "x-amz-storage-class: REDUCED_REDUNDANCY"], {}, b"Welcome to Amazon S3.", "98ad721746da40c64f1a55b78f14c238d841ea1380cd77a1b5971af0ece108bd"),
            ("", "GET", [], {"lifecycle": ""}, b"", "fea454ca298b7da1c68078a5d1bdbfbbe0d65c699e0f91ac7a200a0136783543"),
            ("", "GET", [], {"prefix": "J", "max-keys": "2"}, b"", "34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7")):
        answer = client.ask("sign", example, key=key, method=method, headers=headers, query=query, data=base64.b64encode(data).decode(), now=now)
        need(any(line.endswith("Signature=" + wanted) for line in answer.get("ok", [])), f"example {key} {query}: {answer}")
        counts["examples"] += 1
    answer = client.ask("link", example, key="test.txt", to=86400, now=now)
    need(answer.get("ok") == "https://examplebucket.s3.amazonaws.com/test.txt?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Credential=AKIAIOSFODNN7EXAMPLE%2F20130524%2Fus-east-1%2Fs3%2Faws4_request&X-Amz-Date=20130524T000000Z&X-Amz-Expires=86400&X-Amz-SignedHeaders=host"
         "&X-Amz-Signature=aeeed9bbccd4d02ee5c0109b86d86835f995330da4c265957d157751f604d404", f"example of a link: {answer}")
    counts["examples"] += 1

    # Whoever opens a link sends the host in small letters and without the usual port.
    for endpoint in ("https://S3.amazonaws.com:443", "https://s3.amazonaws.com/", "https://s3.amazonaws.com:443/"):
        again = client.ask("link", example | {"endpoint": endpoint}, key="test.txt", to=86400, now=now)
        need(again == answer, f"another link for {endpoint}: {again}")
        counts["examples"] += 1
    for endpoint, host in (("http://a:80", "a"), ("http://a:443", "a:443"), ("https://a:80", "a:80"), ("http://[::1]:80", "[::1]"), ("http://[::80]", "[::80]"), ("http://a:8080", "a:8080")):
        got = client.ask("link", bucket | {"endpoint": endpoint, "hostStyle": False}, key="k", to=5, now=now).get("ok", "")
        need(urlsplit(got).netloc == host, f"a link for {endpoint}: {got}")
        counts["fixed cases"] += 1

    def refused(words, op, changes=None, **fields):
        answer = client.ask(op, bucket | (changes or {}), **fields)
        need(words in answer.get("err", ""), f"expected {words!r} for {op} {changes} {fields}, found {answer}")
        counts["fixed cases"] += 1
    for op in ("put", "get", "range", "head", "delete", "link"):
        refused("expected the key of an object", op, key="", to=5)
        refused("at most 1024 bytes", op, key="k" * 1025, to=5)
    for endpoint in ("", "localhost", "ftp://x", "http://", "https://a/b", "http://a?b", "http://user:pass@a", "http://a\r\nb"):
        refused("expected an endpoint", "get", {"endpoint": endpoint}, key="a")
    for name in ("", "a/b", "a b", "a?b", "a\nb"):
        refused("expected the name of a bucket", "get", {"name": name}, key="a")
    refused("needs a keyId and a secret", "get", {"secret": ""}, key="a")
    refused("has a blank or a line break", "get", {"secret": SECRET + "\n"}, key="a")
    for seconds in (0, 604801):
        refused("expected 1 to 604800 seconds", "link", key="a", to=seconds)
    refused("expected the method", "link", key="a", to=5, method="get")
    for first, last in ((-1, 5), (5, 5), (5, 4)):
        refused("expected a range", "range", key="a", **{"from": first, "to": last})
    for header, words in (("Host: x", "stands there twice"), ("x-amz-date: x", "stands there twice"), ("Authorization: x", "this module writes it"), ("x", "without a name and a colon"), ("X-A: b\r\nX-B: c", "line break"), ("Content-Length: 5", "leave it out"), ("x-amz-meta-a: b\tc", "has a tab")):
        refused(words, "put", key="a", headers=[header])
    refused("NoSuchBucket: ", "get", {"name": "another", "hostStyle": False}, key="a")
    refused("NoSuchBucket: ", "delete", {"name": "another", "hostStyle": False}, key="a")
    refused("connection refused", "get", {"endpoint": "http://127.0.0.1:1"}, key="a")
    store.plan = "same page"
    refused("gives the token of this page for the next one", "list", key="", data="a+b")
    # A page made only to hurt takes no more memory than its own size.
    before = client.memory()
    for op in ("get", "put", "delete", "list"):
        store.plan = "heavy"
        refused("Heavy: &&&", op, key="a")
    store.plan = "heavy list"
    answer = client.ask("list", bucket, key="")
    need(len(answer["ok"]["objects"][0]["key"]) == 3900000, "the heavy key is another one")
    need(client.memory() - before < 60000, f"heavy pages took {client.memory() - before} KiB")
    counts["fixed cases"] += 1


def real_rounds(client, url, args, folder):
    """Objects in a store of somebody else, which has to agree with a model."""
    number, model = 0, {}
    bucket = {"endpoint": url, "region": os.environ.get("S3_REGION", "us-east-1"), "name": f"duoryn-fuzz-{time.time_ns():x}", "keyId": os.environ["S3_KEY_ID"], "secret": os.environ["S3_SECRET"], "sessionToken": "",
              "hostStyle": False, "timeoutMillis": 20000, "maxBytes": 4000000, "roots": ""}

    def signed(method):
        url, *lines = client.ask("sign", bucket, method=method, now=int(time.time() * 1000))["ok"]
        with urllib.request.urlopen(urllib.request.Request(url, method=method, headers=dict(line.split(": ", 1) for line in lines))) as answer:
            need(answer.status in (200, 204), f"{method} of the bucket gives {answer.status}")
    signed("PUT")
    # Three pages with the tokens of this server.
    wanted = [f"many/{i:04} +&" for i in range(2005)]
    for key in wanted:
        need(client.ask("put", bucket, key=key, headers=[]).get("ok"), f"{key} is not there")
    keys, pages, after = [], 0, ""
    while pages == 0 or after:
        page = client.ask("list", bucket, key="many/", data=after)["ok"]
        keys, pages, after = keys + [o["key"] for o in page["objects"]], pages + 1, page["next"]
    need(keys == wanted and pages == 3, f"{len(keys)} keys in {pages} pages")
    for key in wanted:
        client.ask("delete", bucket, key=key)
    for size in (0, 1, 8388608, 8388609, 41943045):
        data = random.Random(size).randbytes(size)
        (folder / "file").write_bytes(data)
        headers = ["Content-Type: video/mp4", "x-amz-meta-own: 1", "If-None-Match: *"]
        stored = client.ask("store file", bucket, key="large file", data=str(folder / "file"), headers=headers)
        found = client.ask("load file", bucket, key="large file", data=str(folder / "back")).get("ok")
        need(found and found["etag"] == stored.get("ok") and found["size"] == size and found["contentType"] == "video/mp4" and (folder / "back").read_bytes() == data, f"{size} bytes: {str(stored)[:300]} {str(found)[:300]}")
        again = client.ask("store file", bucket, key="large file", data=str(folder / "file"), headers=headers)
        need(again.get("err", "").startswith("PreconditionFailed"), f"{size} bytes a second time: {again}")
        url, *lines = client.ask("sign", bucket, query={"uploads": ""}, now=int(time.time() * 1000))["ok"]
        with urllib.request.urlopen(urllib.request.Request(url, headers=dict(line.split(": ", 1) for line in lines))) as answer:
            need(b"<UploadId>" not in answer.read(), "an unfinished upload is left")
        client.ask("delete", bucket, key="large file")
    # What the servers refuse or keep as folders: empty parts, dots, and a file where a folder is.
    word = lambda rng: "x" + "".join(rng.choice("ab z09-_~+&=?#%$@!*'(),;:<>\"^`{|}[]\u00fc\u6f22\U0001f389") for _ in range(rng.randrange(1, 9))) + "x"
    missing = lambda answer: "ok" in answer and answer["ok"] is None
    end = time.time() + args.seconds
    while time.time() < end or model:
        number += 1
        rng = random.Random(f"{args.seed}/{number}")
        over = time.time() >= end
        key = rng.choice(sorted(model)) if model and (over or rng.random() < .6) else rng.choice(["", "folder/", "%2F/", "a+b c/"]) + word(rng)
        op = "delete" if over else rng.choice(["put", "put", "get", "range", "head", "list", "link", "wrong", "late", "delete"])
        what = f"round {number}, {op} {key!r}"
        if op == "put":
            data, own = rng.randbytes(rng.choice([0, 1, 5000, rng.randrange(3000000)])), rng.choice(["7", "a  b   c", "\u00fc 8", '"q  q"', ""])
            answer = client.ask("put", bucket, key=key, data=base64.b64encode(data).decode(), headers=["Content-Type: image/png", f"x-amz-meta-own: {own}", *(["If-None-Match: *"] if key not in model else [])])
            need(answer.get("ok"), f"{what}: {str(answer)[:500]}")
            model[key] = data
        elif op == "list":
            prefix, after, keys = rng.choice(["", "folder/", "a+b c/", key[:2]]), "", []
            while True:
                answer = client.ask("list", bucket, key=prefix, data=after)
                need("ok" in answer, f"{what}: {str(answer)[:500]}")
                keys += [(o["key"], o["size"]) for o in answer["ok"]["objects"]]
                after = answer["ok"]["next"]
                if not after:
                    break
            need(sorted(keys) == sorted((k, len(v)) for k, v in model.items() if k.startswith(prefix)), f"{what} with {prefix!r}: {keys}")
        elif op == "link":
            answer = client.ask("link", bucket, key=key, method="GET", to=60, now=int(time.time() * 1000))
            try:
                with urllib.request.urlopen(answer["ok"]) as got:
                    need(model.get(key) == got.read(), f"{what}: other bytes")
            except urllib.error.HTTPError as problem:
                need(problem.code == 404 and key not in model, f"{what}: {problem} {answer}")
        elif op in ("wrong", "late"):
            now = int(time.time() * 1000) - 3600000 * (op == "late")
            answer = client.ask("link", bucket | ({"secret": SECRET} if op == "wrong" else {}), key=key, method="GET", to=60, now=now)
            try:
                urllib.request.urlopen(answer["ok"])
                raise Wrong(f"{what}: the store takes the link")
            except urllib.error.HTTPError as problem:
                need(problem.code == 403, f"{what}: {problem}")
        elif op == "delete":
            answer = client.ask("delete", bucket, key=key)
            need(answer.get("ok") is True, f"{what}: {answer}")
            model.pop(key, None)
        else:
            data = model.get(key, b"")
            first = rng.randrange(len(data) + 1)
            last = first + rng.choice([1, 1000, 5000000])
            answer = client.ask(op, bucket | ({"maxBytes": 1} if op == "head" else {}), key=key, to=last, **{"from": first})
            if key not in model:
                need(missing(answer), f"{what}: {str(answer)[:500]}")
            elif op == "range" and first == len(data):
                need(answer.get("err", "").startswith("InvalidRange: "), f"{what}: {str(answer)[:500]}")
            else:
                wanted = {"get": data, "head": b"", "range": data[first:last]}[op]
                need("ok" in answer and base64.b64decode(answer["ok"]["data"]) == wanted and answer["ok"]["size"] == len(data) and answer["ok"]["contentType"] == "image/png" and answer["ok"]["modified"], f"{what}: {str(answer)[:500]}")
        counts[op] += 1
    signed("DELETE")
    return number


def certificate(folder):
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "9", "-subj", "/CN=fuzz",
                    "-addext", "subjectAltName=DNS:localhost,DNS:fuzz-bucket.localhost", "-keyout", folder / "key.pem", "-out", folder / "cert.pem"],
                   check=True, capture_output=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(folder / "cert.pem", folder / "key.pem")
    return context


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=20)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--store", default="", help="the address of a real store")
    args = parser.parse_args()
    failure, number = "", 0
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        (folder / "store.duo").write_text(SOURCE, encoding="utf8")
        subprocess.run([HERE.parent / "duoryn", "build", folder / "store.duo", "-o", folder / "store"], check=True, stdout=subprocess.DEVNULL)
        context, roots = certificate(folder), str(folder / "cert.pem")
        trusting = ssl.create_default_context(cafile=roots)
        stores = [(Store(), False), (Store(context), True)]
        client = Client(folder / "store")
        files = folder / "files"
        files.mkdir()
        try:
            if args.store:
                number = real_rounds(client, args.store, args, files)
                args.seconds = 0
            fixed(client, bucket_for(stores[0][0], roots, False), stores[0][0])
            # Whether the name server knows the names below localhost, as systemd-resolved does.
            stores[0][0].style = True
            named = "ok" in client.ask("get", bucket_for(stores[0][0], roots, False), key="a")
            end = time.time() + args.seconds
            while time.time() < end:
                number += 1
                rng = random.Random(f"{args.seed}/{number}")
                store, secure = stores[rng.random() < .2]
                store.session, store.region = rng.choice(["", SESSION]), rng.choice(["eu-central-1", "us-east-1"])
                store.style = named and rng.random() < .3
                counts["in the host name"] += store.style
                if number % 25 == 1:
                    file_round(client, rng, store, bucket_for(store, roots, secure), files)
                one_round(client, rng, store, bucket_for(store, roots, secure), secure, trusting)
                if len(store.objects) > 40:
                    for key in rng.sample(sorted(store.objects), 25):
                        del store.objects[key]
        except Wrong as problem:
            failure = f"seed {args.seed}, round {number}: {problem}"
        client.process.stdin.close()
        client.process.wait(10)
    if failure:
        print(failure[:3000])
    print(", ".join(f"{name} {count}" for name, count in sorted(counts.items())))
    print(f"{number} rounds, {int(bool(failure))} failures")
    sys.exit(bool(failure))


if __name__ == "__main__":
    main()
