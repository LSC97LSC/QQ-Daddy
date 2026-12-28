"""Reassemble unchanged installer bytes after a slow, resumable transfer.

Manual dispatch only. No checkout of third-party code and no installer execution.
All inputs and destinations are drafts of the same public repository.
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
            h = hashlib.sha256()
            with path.open("xb") as output:
                for k, offset in enumerate(range(0, int(size), PART_SIZE)):
                    payload = chunk(parts[f"qqd-part-{digest}-{k:04d}"])
                    check(len(payload) == min(int(size) - offset, PART_SIZE),
                          "Unexpected range")
                    output.write(payload)
                    h.update(payload)
            check(h.hexdigest() == digest and path.stat().st_size == int(size),
                  "Reassembled file does not match the original")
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
