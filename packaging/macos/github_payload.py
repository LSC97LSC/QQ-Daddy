"""Fetch a private GitHub release asset and verify bounded CDN byte ranges."""
import concurrent.futures
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlparse


def curl(args, token=None):
    headers = ["--header", "@-"] if token else []
    response = subprocess.run(
        ["curl", "-fsS", "--http1.1", "--proto", "=https", "--retry", "3",
         "--retry-all-errors", "--connect-timeout", "15", "--max-time", "150",
         *headers, *args], capture_output=True,
        input=("Authorization: Bearer " + token + "\n").encode() if token else None)
    if response.returncode:
        raise RuntimeError(f"Asset transfer failed (curl {response.returncode})")
    return response.stdout


def signed_location(url, token):
    separator = "&" if "?" in url else "?"
    is_actions = urlparse(url).path.startswith("/repos/Qing-Audio/QQ-Daddy/actions/artifacts/")
    accept = "application/vnd.github+json" if is_actions else "application/octet-stream"
    location = curl(["--header", "Accept: " + accept, "-o", os.devnull,
                     "-w", "%{redirect_url}", url + separator + "request=" + str(time.time_ns())], token).decode().strip()
    target = urlparse(location)
    release_cdn = target.hostname in (
        "release-assets.githubusercontent.com", "objects.githubusercontent.com",
        "github-releases.githubusercontent.com")
    actions_blob = (is_actions
                    and re.fullmatch(r"productionresultssa[0-9]+\.blob\.core\.windows\.net", target.hostname or ""))
    if target.scheme != "https" or not (release_cdn or actions_blob):
        raise RuntimeError("GitHub did not return a release CDN download")
    return location


def read_response(data, headers, start, end, total):
    status = data[-3:]
    content = data[:-3]
    if status == b"200" and len(content) == total:
        # Some CDN routes ignore Range. Only accept a full, correctly sized object.
        return content[start:end + 1]
    ranges = re.findall(rb"(?im)^content-range:\s*bytes (\d+)-(\d+)/(\d+)\s*$", headers)
    if (status == b"206" and ranges and tuple(map(int, ranges[-1])) == (start, end, total)
            and len(content) == end - start + 1):
        return content
    raise ValueError(f"CDN returned an inconsistent range for bytes {start}-{end}")


def download_asset(url, size=None, token=None):
    if urlparse(url).hostname != "api.github.com":
        raise ValueError("Expected the GitHub API")
    initial = signed_location(url, token)
    if size is None:
        headers = curl(["--head", initial]).decode("latin1")
        lengths = re.findall(r"(?im)^Content-Length:\s*(\d+)\s*$", headers)
        if not lengths:
            raise RuntimeError("Release CDN did not identify the asset size")
        size = int(lengths[-1])
    if size <= 512 << 10:
        content = curl([initial])
        if len(content) != size:
            raise ValueError("Incorrect asset length")
        return content

    whole = None

    def get_range(location, start, end, attempt):
        nonlocal whole
        if whole is not None:
            return whole[start:end + 1]
        with tempfile.TemporaryDirectory() as scratch:
            headers = Path(scratch) / "headers"
            query = f"&qqrange={start}-{end}-{attempt}-{time.time_ns()}"
            data = curl(["--range", f"{start}-{end}", "--dump-header", str(headers),
                         "--max-filesize", str(size), "-w", "%{http_code}", location + query])
            result = read_response(data, headers.read_bytes(), start, end, size)
            if data[-3:] == b"200":
                whole = data[:-3]
            return result

    def fetch(start):
        end = min(size, start + step) - 1
        location = initial
        for attempt in range(3):
            try:
                if attempt == 0:
                    return get_range(location, start, end, attempt)
                return b"".join(get_range(location, pos, min(end, pos + (128 << 10) - 1), attempt)
                                for pos in range(start, end + 1, 128 << 10))
            except (ValueError, RuntimeError):
                if attempt == 2:
                    raise
                location = signed_location(url, token)
        raise AssertionError("unreachable")

    step = 512 << 10
    first = fetch(0)
    if whole is not None:
        return whole
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        content = first + b"".join(pool.map(fetch, range(step, size, step)))
    if len(content) != size:
        raise ValueError("Incorrect asset length")
    return content


if __name__ == "__main__":
    url, dest, sha = sys.argv[1:]
    content = download_asset(url)
    if hashlib.sha256(content).hexdigest() != sha:
        raise ValueError("Incorrect Python runtime digest")
    Path(dest).write_bytes(content)
