#!/usr/bin/env python3
"""Watch for one new Gogol Aqara export and optionally upload it to OSS."""

import argparse
from getpass import getpass
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


SETTLE_SECONDS = 6


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def wait_for_clip(folder, timeout):
    existing = set(folder.glob("camera_*.mp4"))
    print("READY. Download one test clip in Aqara Home now.", flush=True)
    last = None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        candidates = set(folder.glob("camera_*.mp4")) - existing
        if len(candidates) > 1:
            raise RuntimeError("Multiple new exports found. Rerun and download one clip.")
        if candidates:
            clip = candidates.pop()
            try:
                details = clip.stat()
            except FileNotFoundError:
                last = None
                continue
            signature = (clip, details.st_size, details.st_mtime_ns)
            now = time.monotonic()
            if last is None or last[0] != signature:
                last = signature, now
            elif details.st_size and now - last[1] >= SETTLE_SECONDS:
                return signature
        else:
            last = None
        time.sleep(1)
    raise RuntimeError("Timed out waiting for a new MP4 export.")


def upload_clip(signature, url):
    clip, size, modified_ns = signature
    with clip.open("rb") as video:
        details = os.fstat(video.fileno())
        if (details.st_size, details.st_mtime_ns) != (size, modified_ns):
            raise RuntimeError("The clip changed before upload. Rerun the test.")
        request = Request(
            url,
            data=video,
            headers={"Content-Type": "video/mp4", "Content-Length": str(size)},
            method="PUT",
        )
        with build_opener(NoRedirect()).open(request, timeout=60) as result:
            if not 200 <= result.status < 300:
                raise RuntimeError(f"Unexpected HTTP status {result.status}.")
            return result.status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--upload", action="store_true", help="Prompt for a presigned OSS PUT URL.")
    args = parser.parse_args()
    try:
        if not args.folder.is_dir():
            raise RuntimeError("Camera folder unavailable. Check the Termux storage permission.")
        # Listing the directory explicitly also catches permission errors.
        os.listdir(args.folder)
        if args.upload:
            url = getpass("Presigned OSS PUT URL (hidden): ").strip()
            parsed = urlsplit(url)
            if (
                parsed.scheme != "https"
                or not re.fullmatch(r"[a-z0-9-]+\.oss-[a-z0-9-]+\.aliyuncs\.com", parsed.hostname or "")
                or parsed.port not in (443, None)
                or parsed.username is not None
                or not parsed.query
            ):
                raise RuntimeError("Use a signed HTTPS URL on the public Alibaba OSS bucket endpoint.")
        signature = wait_for_clip(args.folder, args.timeout)
        clip, size, _ = signature
        print(f"Detected {clip.name} ({size} bytes).", flush=True)
        if args.upload:
            status = upload_clip(signature, url)
            print(f"PASS. OSS accepted the upload (HTTP {status}).")
        else:
            print("PASS. Aqara export detected.")
    except HTTPError as error:
        parser.exit(1, f"FAIL. Upload returned HTTP {error.code}. Check the signed PUT URL.\n")
    except URLError:
        parser.exit(1, "FAIL. Could not connect to OSS. Check network and TLS.\n")
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"FAIL. {error}\n")


if __name__ == "__main__":
    main()
