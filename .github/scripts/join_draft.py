"""Reassemble unchanged installer bytes after a slow, resumable transfer.

Manual dispatch only. No checkout of third-party code and no installer execution.
Drafts and any published reference installers must belong to this repository.
"""
import hashlib
import http.client
import json
import os
import pathlib
import re
import subprocess
import tempfile

REPO = "Qing-Audio/QQ-Daddy"
PREFIX = f"repos/{REPO}/"
PART_SIZE = 8 * 1024 * 1024


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def gh(path, *extra):
    return subprocess.check_output(
        ["gh", "api", PREFIX + path, *extra], timeout=180
    )


def read_json(path):
    return json.loads(gh(path))


def draft(identifier, tag):
    check(identifier.isdecimal(), "Invalid release identifier")
    d = read_json("releases/" + identifier)
    check(d["tag_name"] == tag and d["draft"] is True, "Expected an unpublished draft")
    check(d["author"]["id"] == 207011801, "Unexpected draft owner")
    return d


def assets(identifier):
    items = {}
    for page in range(1, 6):
        rows = read_json(f"releases/{identifier}/assets?per_page=100&page={page}")
        for row in rows:
            check(row["name"] not in items, "Duplicate transfer name")
            items[row["name"]] = row
        if len(rows) < 100:
            return items
    raise RuntimeError("Too many items")


def chunk(item):
    check(item["state"] == "uploaded" and 0 < item["size"] <= PART_SIZE,
          "Missing or oversized part")
    payload = gh(f"releases/assets/{item['id']}", "-H", "Accept: application/octet-stream")
    check(item["digest"] == "sha256:" + hashlib.sha256(payload).hexdigest()
          and item["size"] == len(payload), "Part digest or length mismatch")
    return payload


TEMPLATE_NAME = "QQ-Daddy-Lite-1.5.44-macOS-Universal.zip"
TEMPLATE_SHA = "10b7e6bb7f2b86ba63517ea732774e59189d2abaad5a6d4bafcec8399e456416"


def template_bytes(version, draft_id):
    if version == "1.5.44":
        asset = assets(draft_id)[TEMPLATE_NAME]
    else:
        latest = read_json("releases/tags/v1.5.44")
        check(not latest["draft"] and latest["tag_name"] == "v1.5.44",
              "The reference installer is not published")
        asset = next(x for x in latest["assets"] if x["name"] == TEMPLATE_NAME)
    check(asset["digest"] == "sha256:" + TEMPLATE_SHA and asset["size"] == 449531747,
          "Wrong reference installer")
    raw = gh(f"releases/assets/{asset['id']}", "-H", "Accept: application/octet-stream")
    check(hashlib.sha256(raw).hexdigest() == TEMPLATE_SHA, "Reference digest mismatch")
    return raw


def recover_delta(diff, template, sink, target_size):
    """Restore byte ranges from the matching public Lite installer, without extraction."""
    import io
    import struct
    import zlib
    data = io.BytesIO(diff)

    def exact(stream, size):
        value = stream.read(size)
        check(len(value) == size, "Short archive transfer")
        return value

    def number(stream):
        return int.from_bytes(exact(stream, 4), "big")

    def inflate(encoded, limit, wrapper):
        reader = zlib.decompressobj(wrapper)
        raw = reader.decompress(encoded, limit + 1)
        check(reader.eof and not reader.unused_data and len(raw) <= limit, "Invalid range")
        return raw

    count = number(data)
    check(count in (1, 2), "Unexpected platform count")
    for _ in range(count):
        prefix, start, size, records = (number(data) for _ in range(4))
        check(sink.tell() + prefix <= target_size and start + size <= len(template),
              "Out-of-range transfer")
        sink.write(exact(data, prefix))
        ref = inflate(template[start:start + size], 800_000_000, 31)
        ops = io.BytesIO(inflate(exact(data, records), 800_000_000, 15))
        encoder = zlib.compressobj(6, zlib.DEFLATED, -15)
        total = 0
        while ops.tell() < len(ops.getbuffer()):
            tag, offset, size = struct.unpack(">BII", exact(ops, 9))
            total += size
            check(total <= 800_000_000 and tag in (0, 1, 2), "Invalid byte range")
            if tag == 0:
                block = exact(ops, size)
            else:
                check(offset + size <= len(ref), "Invalid template offset")
                block = ref[offset:offset + size]
                if tag == 2:
                    mask = int.from_bytes(exact(ops, size), "little")
                    block = (int.from_bytes(block, "little") ^ mask).to_bytes(size, "little")
            sink.write(encoder.compress(block))
            check(sink.tell() <= target_size, "Oversized transfer")
        sink.write(encoder.flush())
        del ref, ops
    sink.write(data.read())
    check(sink.tell() == target_size, "Restored length differs")


WINDOWS_NAME = "QQ-Daddy-Lite-1.5.44-Windows-x64-Setup.exe"
WINDOWS_SHA = "cfde1da1be771b5e4390f5f0c37d96c1a7ccd613586a263a1dbe7020dbe8ea53"


def windows_template():
    latest = read_json("releases/tags/v1.5.44")
    check(not latest["draft"] and latest["tag_name"] == "v1.5.44",
          "The Windows reference installer is not published")
    asset = next(x for x in latest["assets"] if x["name"] == WINDOWS_NAME)
    check(asset["digest"] == "sha256:" + WINDOWS_SHA and asset["size"] == 156681546,
          "Unexpected Windows reference installer")
    return gh(f"releases/assets/{asset['id']}", "-H", "Accept: application/octet-stream")


def recover_windows(patch, template, sink, target_size):
    """Reuse byte ranges of one known Lite payload. Never run or install it."""
    import lzma
    import shutil
    import struct
    import zlib

    check(hashlib.sha256(template).hexdigest() == WINDOWS_SHA, "Windows reference mismatch")
    reader = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=[
        {"id": lzma.FILTER_LZMA2, "dict_size": 32768}
    ])
    ref = reader.decompress(template[965637:155296059], max_length=279643438)
    check(reader.eof and not reader.unused_data and len(ref) == 279643437,
          "Unexpected reference stream")
    start, tail, length = struct.unpack(">III", patch[:12])
    boundary = 12 + start + tail
    check(0 < length <= 310_000_000 and boundary < len(patch)
          and start + tail < target_size, "Invalid Windows transfer sizes")
    reader = zlib.decompressobj()
    ops = reader.decompress(patch[boundary:], 100_000_001)
    check(reader.eof and not reader.unused_data and len(ops) <= 100_000_000,
          "Invalid Windows byte ranges")
    payload = bytearray()
    pos = 0
    while pos < len(ops):
        tag, offset, n = struct.unpack_from(">BII", ops, pos)
        pos += 9
        check(n > 0 and len(payload) + n <= length, "Invalid Windows range size")
        if tag == 0:
            check(offset == 0 and pos + n <= len(ops), "Truncated literal range")
            payload.extend(ops[pos:pos + n])
            pos += n
        else:
            check(tag == 1 and offset + n <= len(ref), "Invalid reference range")
            payload.extend(ref[offset:offset + n])
    check(len(payload) == length, "Payload length mismatch")
    del ref, ops
    tool = shutil.which("7zz") or shutil.which("7z")
    check(tool, "7-Zip unavailable, retry with the original ranges")
    with tempfile.TemporaryDirectory() as tmp:
        path = pathlib.Path(tmp) / "transfer.7z"
        subprocess.run([tool, "a", "-t7z", "-mmt=1", "-si", "-mhc=off", "-mtm=off",
                        "-mx=1", "-m0=lzma2:d=32k", str(path)], input=payload,
                       stdout=subprocess.PIPE, timeout=180, check=True)
        data = path.read_bytes()
    n = int.from_bytes(data[12:20], "little")
    check(32 + n <= len(data) and start + n + tail == target_size,
          "Windows stream length mismatch, retry with the original ranges")
    sink.write(patch[12:12 + start])
    sink.write(data[32:32 + n])
    sink.write(patch[12 + start:boundary])


def write_verified(parts, path, digest, size, name, version, destination):
    windows = name.endswith("-Windows-x64-Setup.exe")
    platform = "win" if windows else "mac"
    prefix = f"qqd-part-{digest}-{platform}-"
    diff = sorted(p for p in parts if p.startswith(prefix))
    with path.open("xb") as output:
        if diff and f"qqd-part-{digest}-0000" not in parts:
            if windows:
                check(name.startswith("QQ-Daddy-Lite-") and name != WINDOWS_NAME
                      and len(diff) <= 15, "Unexpected Windows archive transfer")
            else:
                check("-macOS-" in name and name != TEMPLATE_NAME and len(diff) <= 60,
                      "Unexpected Mac archive transfer")
            patch_sha = diff[0][len(prefix):len(prefix) + 64]
            check(diff == [f"{prefix}{patch_sha}-{i:04d}" for i in range(len(diff))],
                  "Incomplete set of differences")
            patch = b"".join(chunk(parts[k]) for k in diff)
            check(hashlib.sha256(patch).hexdigest() == patch_sha, "Difference digest mismatch")
            if windows:
                recover_windows(patch, windows_template(), output, size)
            else:
                recover_delta(patch, template_bytes(version, destination), output, size)
        else:
            for k, offset in enumerate(range(0, size, PART_SIZE)):
                payload = chunk(parts[f"qqd-part-{digest}-{k:04d}"])
                check(len(payload) == min(size - offset, PART_SIZE), "Unexpected range")
                output.write(payload)
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(PART_SIZE), b""):
            h.update(data)
    check(h.hexdigest() == digest and path.stat().st_size == size,
          "Reassembled file does not match the original")


def main():
    check(os.environ["GITHUB_REPOSITORY"] == REPO, "Invalid project")
    ver = os.environ["EDITION_VERSION"]
    check(re.fullmatch(r"1\.[45]\.[0-9]{1,2}", ver), "Invalid version")
    src, dst = os.environ["TRANSFER_ID"], os.environ["DRAFT_ID"]
    t = draft(src, "transfer-qqd-" + ver)
    d = draft(dst, "v" + ver)
    check(t["prerelease"] and not d["prerelease"]
          and t["target_commitish"] == d["target_commitish"], "Wrong draft pair")
    original = read_json("git/ref/tags/v" + ver)["object"]["sha"]
    check(original == d["target_commitish"], "Source tag mismatch")
    dest = assets(dst)
    checksums = dest[f"QQ-Daddy-{ver}-SHA256.txt"]
    check(checksums["digest"] == "sha256:" + os.environ["CHECKSUM_SHA256"],
          "Unexpected checklist")
    rows = chunk(checksums).decode("utf-8").split("\n\n", 1)[0].splitlines()
    parts = assets(src)
    approved = re.compile(
        r"QQ-Daddy-(?:Lite-)?" + re.escape(ver)
        + r"-(?:Windows-x64-Setup\.exe|macOS-(?:Universal\.zip|(?:x86_64|arm64)\.pkg))"
    )
    count = 0
    for row in rows:
        if not row or row.startswith("#"):
            continue
        digest, size, name = row.split()
        if not approved.fullmatch(name):
            continue
        check(re.fullmatch("[0-9a-f]{64}", digest) and 0 < int(size) < 1_000_000_000,
              "Invalid installer record")
        check(ver == "1.5.44" or name.startswith("QQ-Daddy-Lite-"),
              "Archived releases may only receive Lite installers")
        count += 1
        if name in dest:
            a = dest[name]
            check(a["digest"] == "sha256:" + digest and a["size"] == int(size)
                  and a["state"] == "uploaded", "Conflicting destination")
            continue
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / name
            write_verified(parts, path, digest, int(size), name, ver, dst)
            draft(dst, "v" + ver)
            print(f"Verified {name} {size} {digest}", flush=True)
            connection = http.client.HTTPSConnection("uploads.github.com", timeout=420)
            with path.open("rb") as stream:
                connection.request(
                    "POST", f"/repos/{REPO}/releases/{dst}/assets?name={name}", stream,
                    {"Content-Type": "application/octet-stream", "Content-Length": size,
                     "Authorization": "Bearer " + os.environ["GH_TOKEN"],
                     "User-Agent": "QQ-Daddy-upload-verifier"},
                )
                reply = connection.getresponse()
                check(reply.status == 201, f"Upload returned {reply.status}")
                a = json.load(reply)
            connection.close()
            check(a["name"] == name and a["state"] == "uploaded" and a["size"] == int(size)
                  and a["digest"] == "sha256:" + digest, "Upload verification failed")
    expected = 4 if ver == "1.5.44" else 3 if ver in ("1.4.58", "1.4.60") else 2
    check(count == expected, "Unexpected installer count")
    print("Checked all installers. Publication remains a separate step.")


if __name__ == "__main__":
    main()
