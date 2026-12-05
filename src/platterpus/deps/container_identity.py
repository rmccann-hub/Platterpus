"""Which ripping container is installed now: its ID and when it was made.

**Why this exists (TASKS R310, the owner's word of 2026-12-05).** *"make sure a
new install, a reinstall, an update, everything where there is a change, makes a
new drive setup and review."* A drive's profile records what its measurements
were taken with (`drive_setup_stamp`), and the ripping container is part of
that: setup rebuilds it on a reinstall, and a rebuilt container can carry a
different cyanrip, libcdio or cd-paranoia even when the exported wrapper looks
the same. So the profile records the container's identity, and a different one
later says the drive should be re-checked.

**How it is read: one file, no process.** Rootless podman (the Distrobox
backend on the Bazzite target) keeps a list of its containers in a JSON file
under its storage root, ``~/.local/share/containers/storage/<driver>-containers/
containers.json``: one object per container, with ``id``, ``names``, ``image``
and ``created``. Reading that file needs no new dependency and starts no
process, so nothing enters the container and nothing new is installed
(Critical rules 3 and 6). It lives here, in the dependency subsystem, beside the
checks that already know where the ripper lives; the dependency check reads it
on its own worker thread and carries it on its report
(`DependencyReport.ripping_container`), so no window reads a file to learn it.

**Three states, never two.** A container we found has an ``id``; one we could
not find (no file, another storage root, Docker instead of podman, a rootful
container) is *not determined*, never *absent* and never *changed*. The caller
(`drive_setup_stamp.compare_stamps`) compares the container only when both
sides are known, so a machine where this cannot be read is never told its
container changed.

The parser is pure and **never raises** (CLAUDE.md: a parser of external output
returns a best-effort value; `tests/test_container_identity.py` holds it with a
hypothesis property).
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final

log = logging.getLogger(__name__)

#: The container setup makes (`deps.host_setup.DEFAULT_CONTAINER`), named here
#: as a default so this module does not import the setup machinery.
DEFAULT_CONTAINER_NAME: Final[str] = "ripping"

#: The most of the file we read. A machine with many containers writes a few KB
#: per container; past this the file is not one we should be parsing on a probe.
MAX_FILE_BYTES: Final[int] = 4 * 1024 * 1024

#: A container ID as podman writes it: 64 lowercase hex characters. Anything
#: else is not kept, so a mangled file can never put arbitrary text into a
#: profile or a log line.
_ID_RE: Final[re.Pattern[str]] = re.compile(r"[0-9a-f]{12,64}")
#: An RFC 3339 time as podman writes it, e.g. 2026-12-05T17:14:56.123456789Z.
#: Kept to its printable shape and bounded.
_TIME_RE: Final[re.Pattern[str]] = re.compile(r"[0-9T:.+\-Z]{10,40}")


@dataclass(frozen=True)
class ContainerIdentity:
    """The ripping container as its storage file describes it.

    ``container_id`` is ``""`` when it could not be determined, and then
    ``reason`` says why in a clause for a person (``"no podman container list
    was found"``). ``created`` and ``image_id`` are best-effort extras for the
    record; only the ID is compared.
    """

    container_id: str = ""
    created: str = ""
    image_id: str = ""
    reason: str = ""

    @property
    def known(self) -> bool:
        """True when the container's ID was read."""
        return bool(self.container_id)

    @property
    def short(self) -> str:
        """The first 12 characters of the ID, as podman shows it, or ""."""
        return self.container_id[:12]


def _clean(value: object, pattern: re.Pattern[str]) -> str:
    """``value`` when it is a string matching ``pattern`` whole, else ""."""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    return text if pattern.fullmatch(text) else ""


def parse_containers_json(
    text: str, name: str = DEFAULT_CONTAINER_NAME
) -> ContainerIdentity:
    """The container called ``name`` in podman's ``containers.json`` text.

    Pure and never raises: malformed JSON, a non-list, entries of the wrong
    shape, or no container by that name each give a not-determined identity
    with a reason. When two entries carry the name (it should not happen), the
    newest by its ``created`` text wins, and the choice is the same every time.
    """
    try:
        raw = json.loads(text)
    except (ValueError, TypeError, RecursionError):
        return ContainerIdentity(reason="podman's container list could not be read")
    if not isinstance(raw, list):
        return ContainerIdentity(reason="podman's container list is not a list")
    found: list[ContainerIdentity] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        names = entry.get("names")
        if not isinstance(names, list) or name not in names:
            continue
        container_id = _clean(entry.get("id"), _ID_RE)
        if not container_id:
            continue
        found.append(
            ContainerIdentity(
                container_id=container_id,
                created=_clean(entry.get("created"), _TIME_RE),
                image_id=_clean(entry.get("image"), _ID_RE),
            )
        )
    if not found:
        return ContainerIdentity(reason=f"podman lists no container named {name!r}")
    return max(found, key=lambda c: (c.created, c.container_id))


def storage_roots(home: Path | None = None) -> list[Path]:
    """Where rootless podman keeps its storage, most likely first. Never raises.

    ``$XDG_DATA_HOME/containers/storage`` (podman's default for a rootless user)
    and the ``~/.local/share`` form of it. A storage root moved by
    ``storage.conf`` is not followed: the identity is then not determined, and
    the caller treats that as "cannot compare", never as a change.
    """
    base = home if home is not None else Path.home()
    roots: list[Path] = []
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        roots.append(Path(xdg) / "containers" / "storage")
    default = base / ".local" / "share" / "containers" / "storage"
    if default not in roots:
        roots.append(default)
    return roots


def read_container_identity(
    name: str = DEFAULT_CONTAINER_NAME, roots: list[Path] | None = None
) -> ContainerIdentity:
    """Read the identity of container ``name`` from podman's storage. Never raises.

    Looks in each storage root for ``*-containers/containers.json`` (the driver
    is part of the folder name: ``overlay-containers`` normally,
    ``vfs-containers`` on a filesystem without overlay). The first file that
    names the container answers. A file larger than :data:`MAX_FILE_BYTES` is
    skipped rather than read.

    **Not for the GUI thread.** It reads a local file of a few KB, which is
    normally instant; it runs inside the dependency check, on that check's
    worker thread, so a slow home directory can never freeze the window.
    """
    last_reason = "no podman container list was found"
    for root in roots if roots is not None else storage_roots():
        try:
            candidates = sorted(root.glob("*-containers/containers.json"))
        except OSError as exc:
            last_reason = f"podman's storage could not be listed: {exc.strerror or exc}"
            continue
        for path in candidates:
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    last_reason = f"{path} is larger than {MAX_FILE_BYTES} bytes"
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                last_reason = f"{path} could not be read: {exc.strerror or exc}"
                continue
            identity = parse_containers_json(text, name)
            if identity.known:
                log.debug(
                    "ripping container %s (created %s) from %s",
                    identity.short,
                    identity.created or "unknown",
                    path,
                )
                return identity
            last_reason = identity.reason
    return ContainerIdentity(reason=last_reason)
