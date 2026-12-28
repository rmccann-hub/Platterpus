#!/usr/bin/env python3
"""Fetch the Python the AppImage is built on: ask signed in, and check its bytes.

    python3 build/base_image.py 3.14 <folder>      # prints the path of the file

python-appimage packs our program around a ready-made AppImage of Python, a "base
image", from its own GitHub releases. Left alone it asks GitHub which one there is
**without signing in** (``python_appimage`` 1.4.7, ``commands/build/app.py:45-47`` and
``utils/url.py:19-24``), and it never reads ``GITHUB_TOKEN``, though both our workflows
set it and said that this helps. GitHub allows few such questions an hour from one
address, a build machine shares its address with others, and on 2026-12-28 the build of
``main`` failed with "rate limit exceeded" (TASKS R91). A release could have.

So the question is asked here, with the token when there is one, and the file is
checked against the sha256 GitHub publishes beside it before anything runs it;
python-appimage downloads it and runs it unchecked.

**Not pinned to one file, on purpose.** Upstream keeps one image per Python minor and
replaces it with each patch release, so a fixed name would be gone one day, and that day
could be a release day. The name and the sha256 used are printed into the build's log.

Standard library only. Every failure is one line that says what to do.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

#: One release per Python minor, each holding the images for it.
RELEASE_URL: Final[str] = (
    "https://api.github.com/repos/niess/python-appimage/releases/tags/python{minor}"
)
#: Where an image may come from. The answer names the address, and it is not ours.
DOWNLOAD_PREFIX: Final[str] = (
    "https://github.com/niess/python-appimage/releases/download/"
)
#: The waits before another try, in seconds.
WAITS_S: Final[tuple[float, ...]] = (5.0, 20.0)
#: An image is about 30 MB. This only stops one that never ends.
MOST_BYTES: Final[int] = 300 * 1024 * 1024
_TIMEOUT_S: Final[float] = 60.0
#: An image's file name. The parts are compared with what is wanted afterwards, so the
#: pattern is one fixed text that `tests/test_regex_bounded_time.py` can time.
_IMAGE_NAME: Final[re.Pattern[str]] = re.compile(
    r"python(?P<minor>3\.\d{1,2})\.(?P<patch>\d{1,4})"
    r"-(?P<python>cp\d{2,4})-(?P<abi>cp\d{2,4}t?)"
    r"-manylinux(?P<linux>\d{1,5})_(?P<machine>\w{1,20})\.AppImage",
    re.ASCII,
)
_BY_HAND: Final[str] = (
    "To build all the same: download the image in a browser from "
    "github.com/niess/python-appimage/releases and set PLATTERPUS_BASE_IMAGE to it."
)

#: Opens an address and gives what it holds, up to a number of bytes.
Opener = Callable[[str, dict[str, str], int], bytes]


class NoImage(Exception):
    """There is no image to build on; the text is the whole message."""


@dataclass(frozen=True)
class Image:
    """One base image, as GitHub describes it."""

    name: str
    url: str
    sha256: str


def choose(answer: object, minor: str, machine: str) -> Image:
    """The image for ``minor`` on ``machine``: python-appimage's own rule.

    The oldest manylinux (it runs on the most systems) and the ordinary Python, never
    the free-threaded one (``cp314t``). Of two patch releases, the newer.
    """
    tag = "cp" + minor.replace(".", "")
    wanted = (minor, tag, tag, machine)
    assets = answer.get("assets") if isinstance(answer, dict) else None
    found: list[tuple[int, int, dict[str, object]]] = []
    for asset in assets if isinstance(assets, list) else []:
        match = (
            _IMAGE_NAME.fullmatch(str(asset.get("name"))) if _is_dict(asset) else None
        )
        if match and match.group("minor", "python", "abi", "machine") == wanted:
            found.append((int(match["linux"]), -int(match["patch"]), asset))
    if not found:
        raise NoImage(f"there is no image of Python {minor} for {machine}. {_BY_HAND}")
    asset = min(found, key=lambda one: one[:2])[2]
    name, url = str(asset.get("name")), str(asset.get("browser_download_url"))
    if not url.startswith(DOWNLOAD_PREFIX):
        raise NoImage(f"{name} is offered from an address we do not take: {url}")
    digest = re.fullmatch(r"sha256:(?P<sum>[0-9a-f]{64})", str(asset.get("digest")))
    if digest is None:
        raise NoImage(f"GitHub gives no sha256 for {name}. {_BY_HAND}")
    return Image(name, url, digest["sum"])


def _is_dict(value: object) -> bool:
    return isinstance(value, dict)


def open_url(url: str, headers: dict[str, str], most: int) -> bytes:
    """What the address holds. More than ``most`` bytes is refused."""
    request = urllib.request.Request(url, headers=headers)  # noqa: S310 — https, from the constants above
    with urllib.request.urlopen(request, timeout=_TIMEOUT_S) as reply:  # noqa: S310 — as above
        data: bytes = reply.read(most + 1)
    if len(data) > most:
        raise NoImage(f"{url} is larger than {most:,} bytes, so it is not taken")
    return data


def _tried(
    opener: Opener,
    url: str,
    headers: dict[str, str],
    most: int,
    wait: Callable[[float], None],
) -> bytes:
    """``opener``, tried again after a failure that another try can mend."""
    for pause in (*WAITS_S, None):
        try:
            return opener(url, headers, most)
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429):
                signed = "signed in" if "Authorization" in headers else "not signed in"
                raise NoImage(
                    f"GitHub refused the question ({exc.code} {exc.reason}; {signed}). "
                    "Its limit is per hour: run the build again later, or set "
                    f"GITHUB_TOKEN. {_BY_HAND}"
                ) from exc
            if exc.code < 500 or pause is None:
                raise NoImage(
                    f"{url}: GitHub answered {exc.code} {exc.reason}. {_BY_HAND}"
                ) from exc
        except OSError as exc:  # no connection, or one that broke off
            if pause is None:
                raise NoImage(f"{url} could not be read: {exc}. {_BY_HAND}") from exc
        wait(pause)
    raise NoImage(f"{url} could not be read")  # the last try returned or raised


def fetch(
    minor: str,
    folder: Path,
    *,
    token: str = "",
    machine: str = "",
    opener: Opener = open_url,
    wait: Callable[[float], None] = time.sleep,
) -> tuple[Path, Image]:
    """The image, checked and executable, in ``folder``."""
    if re.fullmatch(r"3\.\d{1,2}", minor) is None:
        raise NoImage(f"not a Python minor version, such as 3.14: {minor}")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "build-script"}
    # The token goes with the question alone. The file is public, and GitHub sends the
    # download on to another host, which has no business with it.
    signed = {**headers, "Authorization": f"Bearer {token}"} if token else headers
    url = RELEASE_URL.format(minor=minor)
    try:
        answer = json.loads(_tried(opener, url, signed, 10 * 1024 * 1024, wait))
    except ValueError as exc:
        raise NoImage(f"{url} did not answer with JSON: {exc}") from exc
    image = choose(answer, minor, machine or platform.machine())
    plain = {"User-Agent": headers["User-Agent"]}
    data = _tried(opener, image.url, plain, MOST_BYTES, wait)
    came = hashlib.sha256(data).hexdigest()
    if came != image.sha256:
        raise NoImage(
            f"{image.name} is not what GitHub says it is: sha256 {came}, and not "
            f"{image.sha256}. Nothing was built with it."
        )
    path = folder / image.name
    path.write_bytes(data)
    path.chmod(0o755)
    return path, image


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: base_image.py <python minor> <folder>", file=sys.stderr)
        return 2
    try:
        path, image = fetch(
            argv[0], Path(argv[1]), token=os.environ.get("GITHUB_TOKEN", "").strip()
        )
    except NoImage as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"Base image: {image.name}, sha256 {image.sha256}", file=sys.stderr)
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
