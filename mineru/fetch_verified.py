"""Fetch a PyPI artifact in ranged chunks and verify its published SHA-256."""

import hashlib
import os
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def main():
    if len(sys.argv) != 4:
        raise SystemExit("usage: fetch_verified.py URL SHA256 OUTPUT")
    url, expected, output = sys.argv[1], sys.argv[2].lower(), Path(sys.argv[3])
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_suffix(output.suffix + ".part")

    head = Request(url, method="HEAD", headers={"Accept-Encoding": "identity"})
    with urlopen(head, timeout=60) as response:
        total = int(response.headers["Content-Length"])
        range_supported = response.headers.get("Accept-Ranges", "").lower() == "bytes"
    if not range_supported or total <= 0:
        raise RuntimeError("Artifact host does not support byte-range downloads")

    chunk_size = 2 * 1024 * 1024
    with partial.open("wb") as stream:
        for start in range(0, total, chunk_size):
            end = min(start + chunk_size, total) - 1
            for attempt in range(8):
                request = Request(
                    url,
                    headers={
                        "Accept-Encoding": "identity",
                        "Range": f"bytes={start}-{end}",
                    },
                )
                try:
                    with urlopen(request, timeout=180) as response:
                        if response.status != 206:
                            raise RuntimeError(f"Expected HTTP 206, got {response.status}")
                        content_range = response.headers.get("Content-Range", "")
                        if not content_range.startswith(f"bytes {start}-{end}/{total}"):
                            raise RuntimeError(f"Unexpected Content-Range: {content_range}")
                        block = response.read()
                    if len(block) != end - start + 1:
                        raise RuntimeError(f"Short range: received {len(block)} bytes")
                    stream.write(block)
                    stream.flush()
                    print(f"{end + 1}/{total}", flush=True)
                    break
                except (HTTPError, URLError, TimeoutError, OSError, RuntimeError) as error:
                    if attempt == 7:
                        raise
                    print(f"Retrying range {start}-{end}: {error}", flush=True)
                    time.sleep(min(2 ** attempt, 20))

    digest = hashlib.sha256(partial.read_bytes()).hexdigest()
    if digest != expected:
        partial.unlink(missing_ok=True)
        raise RuntimeError(f"SHA-256 mismatch: expected {expected}, received {digest}")
    os.replace(partial, output)
    print(f"Verified {output} ({total} bytes, sha256 {digest})")


if __name__ == "__main__":
    main()
