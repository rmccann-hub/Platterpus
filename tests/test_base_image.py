"""The AppImage's Python base image: asked for signed in, checked, or said why not.

REGRESSION (2026-12-28, TASKS R91): python-appimage asks GitHub for its base image
without signing in, and the build of `main` failed with "HTTP Error 403: rate limit
exceeded", though both workflows set GITHUB_TOKEN for that very step.
`tests/test_lock_install_hardening.py` runs the whole build script around this module;
here the module runs with a pretend GitHub.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import urllib.error
from email.message import Message
from pathlib import Path
from types import ModuleType
from typing import Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

REPO: Final[Path] = Path(__file__).resolve().parent.parent
PREFIX: Final[str] = "https://github.com/niess/python-appimage/releases/download/"
IMAGE: Final[bytes] = b"an AppImage, for this test"
QUESTION: Final[str] = (
    "https://api.github.com/repos/niess/python-appimage/releases/tags/python3.14"
)


def _load() -> ModuleType:
    """`build/base_image.py` by path: `build/` is not a package."""
    spec = importlib.util.spec_from_file_location(
        "base_image", REPO / "build" / "base_image.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses looks its module up there
    spec.loader.exec_module(module)
    return module


base_image: Final[ModuleType] = _load()


def _asset(name: str, data: bytes = IMAGE, **other: object) -> dict[str, object]:
    return {
        "name": name,
        "browser_download_url": f"{PREFIX}python3.14/{name}",
        "digest": f"sha256:{hashlib.sha256(data).hexdigest()}",
        **other,
    }


def _name(patch: int = 2, linux: str = "2014", tag: str = "cp314-cp314") -> str:
    return f"python3.14.{patch}-{tag}-manylinux{linux}_x86_64.AppImage"


class _GitHub:
    """Answers the question with ``assets`` and a download with ``data``."""

    def __init__(self, assets: list[object], data: bytes = IMAGE) -> None:
        self.assets = assets
        self.data = data
        self.asked: list[tuple[str, dict[str, str]]] = []
        #: Raised, one per call, before anything is answered.
        self.trouble: list[Exception] = []

    def __call__(self, url: str, headers: dict[str, str], most: int) -> bytes:
        self.asked.append((url, headers))
        if self.trouble:
            raise self.trouble.pop(0)
        if url == QUESTION:
            return json.dumps({"assets": self.assets}).encode()
        assert url.startswith(PREFIX), url
        return self.data


def _http(code: int, reason: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(QUESTION, code, reason, Message(), None)


def _fetch(github: _GitHub, folder: Path, token: str = "") -> tuple[Path, list[float]]:
    waits: list[float] = []
    path, _image = base_image.fetch(
        "3.14",
        folder,
        token=token,
        machine="x86_64",
        opener=github,
        wait=waits.append,
    )
    assert isinstance(path, Path)
    return path, waits


def test_the_image_is_the_one_python_appimage_would_take(tmp_path: Path) -> None:
    """The oldest manylinux, the ordinary Python, this machine."""
    github = _GitHub(
        [
            _asset(_name(linux="2_28")),
            _asset(_name(tag="cp314-cp314t", linux="2010")),
            _asset(_name(linux="2014").replace("x86_64", "aarch64")),
            _asset("python3.13.9-cp313-cp313-manylinux2010_x86_64.AppImage"),
            _asset(_name(patch=9)),
            _asset(_name(patch=10)),
            _asset("README.md"),
        ]
    )
    path, waits = _fetch(github, tmp_path)
    assert path == tmp_path / _name(patch=10)
    assert path.read_bytes() == IMAGE and path.stat().st_mode & 0o777 == 0o755
    assert waits == []


def test_the_question_is_signed_and_the_download_is_not(tmp_path: Path) -> None:
    github = _GitHub([_asset(_name())])
    _fetch(github, tmp_path, token="CHANGEME")
    (question, signed), (download, plain) = github.asked
    assert question == QUESTION and signed["Authorization"] == "Bearer CHANGEME"
    assert download.startswith(PREFIX) and "Authorization" not in plain
    # Without one, nothing pretends to be signed in.
    github.asked.clear()
    _fetch(github, tmp_path)
    assert all("Authorization" not in headers for _url, headers in github.asked)


@pytest.mark.parametrize("token", ["", "CHANGEME"])
def test_a_reached_limit_says_so_at_once(tmp_path: Path, token: str) -> None:
    """The limit is per hour, so a second try a few seconds later is no use."""
    github = _GitHub([_asset(_name())])
    github.trouble = [_http(403, "rate limit exceeded")]
    with pytest.raises(base_image.NoImage) as said:
        _fetch(github, tmp_path, token)
    text = str(said.value)
    assert "rate limit exceeded" in text and "PLATTERPUS_BASE_IMAGE" in text
    assert ("not signed in" in text) is (token == "")
    assert "CHANGEME" not in text
    assert len(github.asked) == 1


def test_a_passing_fault_is_tried_again_and_a_lasting_one_is_not_for_ever(
    tmp_path: Path,
) -> None:
    github = _GitHub([_asset(_name())])
    github.trouble = [_http(502, "Bad Gateway"), OSError("connection reset")]
    path, waits = _fetch(github, tmp_path)
    assert path.is_file() and waits == list(base_image.WAITS_S)

    github.trouble = [OSError("no route to host")] * 9
    with pytest.raises(base_image.NoImage, match="no route to host"):
        _fetch(github, tmp_path)
    assert len(github.trouble) == 9 - 1 - len(base_image.WAITS_S)

    github.trouble = [_http(404, "Not Found")]
    with pytest.raises(base_image.NoImage, match="404 Not Found"):
        _fetch(github, tmp_path)


def test_a_file_that_is_not_what_github_says_is_never_kept(tmp_path: Path) -> None:
    github = _GitHub([_asset(_name())], data=IMAGE + b"!")
    with pytest.raises(base_image.NoImage, match="is not what GitHub says it is"):
        _fetch(github, tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("asset", "why"),
    [
        ({"digest": None}, "no sha256"),
        ({"digest": "sha256:abc"}, "no sha256"),
        ({"digest": "md5:0123"}, "no sha256"),
        ({"browser_download_url": "https://example.com/x"}, "do not take"),
        ({"browser_download_url": "file:///etc/hostname"}, "do not take"),
        ({"name": "../" + "x" * 9}, "no image of Python 3.14"),
        ({"name": "python3.14.2-cp314-cp314-manylinux2014_x86_64.AppImage\n"}, "no im"),
    ],
)
def test_an_answer_that_cannot_be_trusted_is_refused(
    tmp_path: Path, asset: dict[str, object], why: str
) -> None:
    github = _GitHub([{**_asset(_name()), **asset}])
    with pytest.raises(base_image.NoImage, match=why):
        _fetch(github, tmp_path)
    assert list(tmp_path.iterdir()) == [] and len(github.asked) == 1


@pytest.mark.parametrize("minor", ["", "3", "3.14.2", "3.14/../..", "2.7", "3.14 "])
def test_only_a_python_minor_is_asked_for(tmp_path: Path, minor: str) -> None:
    github = _GitHub([])
    with pytest.raises(base_image.NoImage, match="not a Python minor version"):
        base_image.fetch(minor, tmp_path, opener=github)
    assert github.asked == []


def test_a_fault_is_one_line_and_a_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The build script takes the last line printed as the path, so a fault prints
    nothing there, and its exit code stops the script (`set -e`)."""

    def refused(*_args: object, **_kwargs: object) -> None:
        raise base_image.NoImage("there is no image")

    monkeypatch.setattr(base_image, "fetch", refused)
    assert base_image.main(["3.14", str(tmp_path)]) == 1
    out, err = capsys.readouterr()
    assert out == "" and err == "error: there is no image\n"
    assert base_image.main([]) == 2


def test_the_path_is_all_that_is_printed_for_the_script(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    image = base_image.Image(_name(), PREFIX, "0" * 64)
    monkeypatch.setenv("GITHUB_TOKEN", " CHANGEME\n")
    seen: list[object] = []

    def fetched(minor: str, folder: Path, *, token: str) -> tuple[Path, object]:
        seen.extend((minor, folder, token))
        return folder / image.name, image

    monkeypatch.setattr(base_image, "fetch", fetched)
    assert base_image.main(["3.14", str(tmp_path)]) == 0
    out, err = capsys.readouterr()
    assert out == f"{tmp_path / image.name}\n" and image.sha256 in err
    assert seen == ["3.14", tmp_path, "CHANGEME"]


_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=12),
    lambda inner: (
        st.lists(inner, max_size=4)
        | st.dictionaries(
            st.sampled_from(["assets", "name", "digest", "browser_download_url", "x"]),
            inner | st.just(_name()),
            max_size=5,
        )
    ),
    max_leaves=12,
)


@given(answer=_JSON)
def test_no_answer_can_make_the_choice_crash(answer: object) -> None:
    try:
        image = base_image.choose(answer, "3.14", "x86_64")
    except base_image.NoImage:
        return
    assert image.url.startswith(PREFIX) and len(image.sha256) == 64
