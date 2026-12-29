"""Tests for the host-stack bootstrap (deps/host_setup.py).

Driven entirely through a fake CommandRunner, so no Distrobox/podman/sudo is
touched — the orchestration, idempotency, distro detection, dry-run, cancel,
and failure-stop behaviour are all verified offline. (The real command
execution is the hardware-gated part, validated on a target machine.)

cyanrip is the sole ripping backend (KDD-18): the wizard installs it (from the
barsnick COPR) plus flac/metaflac into the container and exports all three.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

import pytest

from platterpus.deps import fork_source
from platterpus.deps.host_setup import (
    CYANRIP_COPR_REPO_CONTENT,
    CYANRIP_COPR_REPO_PATH,
    HostSetup,
    StepStatus,
    cyanrip_on_host,
    install_argv,
)


class _FakeRunner:
    def __init__(self) -> None:
        self.present: set[str] = set()
        self.paths: set[Path] = set()
        self.calls: list[list[str]] = []
        self.results: dict[tuple[str, ...], tuple[int, str]] = {}
        self.default: tuple[int, str] = (0, "")

    def which(self, name: str) -> bool:
        return name in self.present

    def exists(self, path: Path) -> bool:
        return path in self.paths

    def run(self, argv: list[str]) -> tuple[int, str]:
        self.calls.append(argv)
        return self.results.get(tuple(argv), self.default)


def _fedora(tmp_path: Path) -> Path:
    p = tmp_path / "os-release"
    p.write_text('ID=fedora\nID_LIKE="rhel fedora"\n', encoding="utf-8")
    return p


def _setup(tmp_path: Path, runner: _FakeRunner) -> HostSetup:
    return HostSetup(
        runner=runner,
        os_release=_fedora(tmp_path),
        cyanrip_path=tmp_path / "cyanrip",
        flac_path=tmp_path / "flac",
        cdparanoia_path=tmp_path / "cd-paranoia",
        install_note=tmp_path / "installed-system-packages.txt",
    )


def _fork_installed(runner: _FakeRunner, cyanrip_path: Path) -> None:
    """Make the host-exported cyanrip answer `-V` with the pinned fork banner.

    The wizard's fork step asks the binary Platterpus will actually run, so a
    fake that only creates a file still reports the step as not-done. Built from
    the real constants so bumping the pin cannot leave this fixture claiming a
    build the code no longer accepts.
    """
    runner.results[(str(cyanrip_path), "-V")] = (
        0,
        f"{fork_source.WIZARD_TARGET.banner}\n",
    )


def _container_ready(runner: _FakeRunner) -> None:
    """Mark distrobox/podman/container/flac/cyanrip-in-container as present."""
    runner.present = {"distrobox", "podman"}
    runner.results[("distrobox", "list")] = (0, "ripping\n")
    runner.results[("distrobox", "enter", "ripping", "--", "command", "-v", "flac")] = (
        0,
        "/usr/bin/flac",
    )
    runner.results[
        ("distrobox", "enter", "ripping", "--", "command", "-v", "cyanrip")
    ] = (0, "/usr/bin/cyanrip")


def _ids(results: list) -> list[tuple[str, str]]:
    return [(r.step_id, r.status.value) for r in results]


# --- Easy: nothing present → all six steps run ---------------------------


def test_fresh_system_runs_all_steps(tmp_path: Path) -> None:
    runner = _FakeRunner()  # nothing present
    results = _setup(tmp_path, runner).run()

    assert [r.step_id for r in results] == [
        "distrobox",
        "backend",
        "container",
        "tools",
        "cyanrip",
        "export",
        "cyanrip_fork",
        "cache_tool",
    ]
    assert all(r.status is StepStatus.RAN for r in results)
    # The actual install/create/export commands were issued.
    flat = [" ".join(c) for c in runner.calls]
    assert any("dnf install -y distrobox" in c for c in flat)
    assert any("dnf install -y podman" in c for c in flat)
    assert any("distrobox create --yes --name ripping" in c for c in flat)
    assert any("sudo dnf install -y flac" in c for c in flat)
    assert any("sudo dnf install -y cyanrip" in c for c in flat)
    assert any("distrobox-export --bin /usr/bin/cyanrip" in c for c in flat)
    # The optional cache-probe step installs cd-paranoia (by the file it
    # provides, so dnf resolves the package) and exports it (KDD-29).
    assert any("sudo dnf install -y /usr/bin/cd-paranoia" in c for c in flat)
    assert any("distrobox-export --bin /usr/bin/cd-paranoia" in c for c in flat)
    # And the fork is built + installed + re-exported, AFTER the stock export,
    # so ~/.local/bin/cyanrip ends up pointing at the fork rather than the COPR
    # package (whichever export runs last wins).
    assert any("ninja -C" in c for c in flat)
    assert any("/usr/local/bin/cyanrip" in c for c in flat)
    stock_export = next(
        i for i, c in enumerate(flat) if "distrobox-export --bin /usr/bin/cyanrip" in c
    )
    fork_export = next(
        i
        for i, c in enumerate(flat)
        if "distrobox-export --bin /usr/local/bin/cyanrip" in c
    )
    assert fork_export > stock_export


def test_host_root_installs_use_pkexec_not_sudo(tmp_path: Path) -> None:
    """A GUI has no TTY for sudo to prompt on, so host package installs must
    use pkexec (graphical polkit). In-container installs stay sudo (distrobox
    grants passwordless sudo)."""
    runner = _FakeRunner()  # nothing present
    _setup(tmp_path, runner).run()
    flat = [" ".join(c) for c in runner.calls]
    assert any(c.startswith("pkexec dnf install -y distrobox") for c in flat)
    assert any(c.startswith("pkexec dnf install -y podman") for c in flat)
    # The in-container tool install is still plain sudo (no host TTY needed).
    assert any("-- sudo dnf install -y flac" in c for c in flat)
    assert not any(c.startswith("sudo ") for c in flat)


def test_no_install_command_downloads_a_script_or_uses_a_shell(tmp_path: Path) -> None:
    """Regression (external review 2026-10-27, item 1.2), swept over every branch.

    The unknown-distro branch used to return `["sh", "-c", "curl -s <url> |
    pkexec sh"]`. (Before #35 it was `| sudo sh` whatever the elevation; both
    are gone.) Every install command must now be one program run directly, with
    no shell, no pipe and no download, for every distro family and both
    elevations. The floor makes sure the sweep looked at the real commands.
    """
    families = [
        "ID=fedora\n",
        'ID=ubuntu\nID_LIKE="debian"\n',
        "ID=arch\n",
        "ID=opensuse-leap\nID_LIKE=suse\n",
        'ID=voidlinux\nID_LIKE=""\n',  # unrecognised
    ]
    seen = 0
    for i, content in enumerate(families):
        osr = tmp_path / f"os-release-{i}"
        osr.write_text(content, encoding="utf-8")
        for elevate in ("pkexec", "sudo"):
            for tool in ("distrobox", "podman"):
                argv = install_argv(tool, osr, elevate)
                if not argv:
                    continue
                seen += 1
                assert argv[0] == elevate, argv
                joined = " ".join(argv)
                assert "curl" not in joined and "|" not in joined, argv
                assert argv[1] not in {"sh", "bash"}, argv
    # 4 known families x 2 elevations x 2 tools.
    assert seen == 16, seen


# --- Live progress: a RUNNING ping precedes each executing step ----------


def test_running_ping_emitted_before_executing_step(tmp_path: Path) -> None:
    runner = _FakeRunner()  # nothing present → every step executes
    emitted: list = []
    results = _setup(tmp_path, runner).run(progress=emitted.append)

    # For the first executing step, the UI saw RUNNING *before* RAN.
    distrobox = [r.status for r in emitted if r.step_id == "distrobox"]
    assert distrobox[0] is StepStatus.RUNNING
    assert StepStatus.RAN in distrobox
    # RUNNING is transient — it must NOT appear in the returned results list.
    assert all(r.status is not StepStatus.RUNNING for r in results)


def test_checking_ping_precedes_slow_probe_even_when_done(tmp_path: Path) -> None:
    """On an already-set-up system nothing executes, but the container-entering
    probes (a `distrobox enter` whose first run does distrobox's slow container
    init) are preceded by a transient 'checking…' ping. Fast-probe steps emit
    no ping, and RUNNING never lands in the returned results."""
    runner = _FakeRunner()
    _container_ready(runner)
    _fork_installed(runner, tmp_path / "cyanrip")
    runner.paths = {
        tmp_path / "cyanrip",
        tmp_path / "flac",
        tmp_path / "cd-paranoia",
    }
    emitted: list = []
    results = _setup(tmp_path, runner).run(progress=emitted.append)

    running = [r for r in emitted if r.status is StepStatus.RUNNING]
    assert running, "expected a 'checking' ping before the slow container probe"
    assert all(r.step_id in {"tools", "cyanrip", "cyanrip_fork"} for r in running)
    assert all("checking" in r.detail for r in running)
    # RUNNING is transient — never recorded in the final results.
    assert all(r.status is not StepStatus.RUNNING for r in results)
    assert all(r.status is StepStatus.DONE for r in results)


# --- Idempotent: everything present → nothing runs -----------------------


def test_fully_set_up_system_is_all_done(tmp_path: Path) -> None:
    runner = _FakeRunner()
    _container_ready(runner)
    _fork_installed(runner, tmp_path / "cyanrip")
    runner.paths = {
        tmp_path / "cyanrip",
        tmp_path / "flac",
        tmp_path / "cd-paranoia",
    }

    results = _setup(tmp_path, runner).run()

    assert all(r.status is StepStatus.DONE for r in results), [
        (r.step_id, r.status.value) for r in results
    ]
    # No mutating commands — only the read-only probes (list / command -v).
    flat = [" ".join(c) for c in runner.calls]
    assert not any("install" in c or "create" in c or "export" in c for c in flat)


# --- Hard: partial state — only the missing step runs --------------------


def test_only_export_runs_when_container_ready_but_not_exported(
    tmp_path: Path,
) -> None:
    runner = _FakeRunner()
    _container_ready(runner)
    # Nothing exported (paths empty).

    results = _setup(tmp_path, runner).run()

    status = dict(_ids(results))
    assert status["distrobox"] == "done"
    assert status["backend"] == "done"
    assert status["container"] == "done"
    assert status["tools"] == "done"
    assert status["cyanrip"] == "done"
    assert status["export"] == "ran"
    flat = [" ".join(c) for c in runner.calls]
    assert any("distrobox-export --bin /usr/bin/cyanrip" in c for c in flat)
    assert any("distrobox-export --bin /usr/bin/metaflac" in c for c in flat)
    # Regression (2026-06-27): flac (the decoder) must be exported too, or
    # `flac --test` verification and the CTDB audio check can't find it.
    assert any("distrobox-export --bin /usr/bin/flac" in c for c in flat)


# --- Edge / failure: a step fails → pipeline stops -----------------------


def test_failure_stops_pipeline(tmp_path: Path) -> None:
    runner = _FakeRunner()  # nothing present
    create = (
        "distrobox",
        "create",
        "--yes",
        "--name",
        "ripping",
        "--image",
        "registry.fedoraproject.org/fedora-toolbox:latest",
    )
    runner.results[create] = (1, "Error: cannot pull image")

    results = _setup(tmp_path, runner).run()
    status = dict(_ids(results))
    assert status["distrobox"] == "ran"
    assert status["backend"] == "ran"
    assert status["container"] == "failed"
    # Steps after the failure don't run.
    assert status["tools"] == "cancelled"
    assert status["cyanrip"] == "cancelled"
    assert status["export"] == "cancelled"
    # The failure detail surfaces the error line.
    failed = next(r for r in results if r.status is StepStatus.FAILED)
    assert "cannot pull image" in failed.detail


# --- Unexpected: unknown distro can't auto-install the backend -----------


def test_unknown_distro_distrobox_is_a_manual_failure(tmp_path: Path) -> None:
    """Regression (external review 2026-10-27, item 1.2): no root script download.

    On a distro it did not recognise, the wizard used to run distrobox's
    main-branch installer as root (`curl -s … | pkexec sh`), unverified. Now the
    step fails with a sentence saying how to install Distrobox by hand, NOTHING
    is run, and the steps after it are cancelled rather than attempted.
    """
    osr = tmp_path / "os-release"
    osr.write_text("ID=tinycore\n", encoding="utf-8")
    runner = _FakeRunner()  # nothing present, so the distrobox step must act
    setup = HostSetup(runner=runner, os_release=osr)

    results = setup.run()

    status = dict(_ids(results))
    assert status["distrobox"] == "failed"
    assert status["backend"] == "cancelled"
    distrobox = next(r for r in results if r.step_id == "distrobox")
    assert "package manager" in distrobox.detail, distrobox.detail
    # The link is checked by its host, parsed, not as a substring of the text.
    hosts = {
        urlsplit(word.strip(".,;()")).hostname
        for word in distrobox.detail.split()
        if word.startswith("http")
    }
    assert "distrobox.it" in hosts, distrobox.detail
    # The point of the fix: no command at all ran on the host, so in particular
    # nothing was downloaded and nothing was handed to a root shell.
    assert runner.calls == [], runner.calls


def test_unknown_distro_backend_is_manual_failure(tmp_path: Path) -> None:
    """With Distrobox already there, podman on an unknown distro is manual too."""
    osr = tmp_path / "os-release"
    osr.write_text("ID=tinycore\n", encoding="utf-8")
    runner = _FakeRunner()
    runner.present = {"distrobox"}
    setup = HostSetup(runner=runner, os_release=osr)
    results = setup.run()
    status = dict(_ids(results))
    assert status["distrobox"] == "done"
    assert status["backend"] == "failed"
    backend = next(r for r in results if r.step_id == "backend")
    assert "podman" in backend.detail and "package manager" in backend.detail


# --- Dry run: nothing executes -------------------------------------------


def test_the_packages_setup_installs_are_noted_for_the_uninstaller(
    tmp_path: Path,
) -> None:
    """TASKS R190: Distrobox/podman are offered for removal only if WE installed them."""
    from platterpus.deps import system_packages_marker

    note = tmp_path / "installed-system-packages.txt"
    _setup(tmp_path, _FakeRunner()).run(dry_run=True)
    assert not note.exists(), "a dry run installed nothing"

    _setup(tmp_path, _FakeRunner()).run()
    assert system_packages_marker.read_installed(note) == ("distrobox", "podman")


def test_preinstalled_packages_are_not_noted(tmp_path: Path) -> None:
    """Bazzite ships Distrobox and podman: the note must stay empty there."""
    runner = _FakeRunner()
    runner.present = {"distrobox", "podman"}
    _setup(tmp_path, runner).run()
    assert not (tmp_path / "installed-system-packages.txt").exists()


def test_a_failed_install_is_not_noted(tmp_path: Path) -> None:
    runner = _FakeRunner()
    runner.results[("pkexec", "dnf", "install", "-y", "distrobox")] = (1, "denied")
    _setup(tmp_path, runner).run()
    assert not (tmp_path / "installed-system-packages.txt").exists()


def test_dry_run_reports_without_executing(tmp_path: Path) -> None:
    runner = _FakeRunner()  # nothing present
    results = _setup(tmp_path, runner).run(dry_run=True)

    assert all(r.status is StepStatus.WOULD_RUN for r in results)
    # No commands were actually run (the probes short-circuit when distrobox
    # isn't present, so the runner is never invoked).
    assert runner.calls == []
    # The detail shows what *would* run.
    distrobox = next(r for r in results if r.step_id == "distrobox")
    assert "dnf install -y distrobox" in distrobox.detail


# --- Cancellation --------------------------------------------------------


def test_cancel_before_first_step(tmp_path: Path) -> None:
    runner = _FakeRunner()
    results = _setup(tmp_path, runner).run(cancelled=lambda: True)
    assert all(r.status is StepStatus.CANCELLED for r in results)
    assert runner.calls == []


# --- is_ready ------------------------------------------------------------


def test_is_ready_requires_cyanrip_and_flac_exported(tmp_path: Path) -> None:
    runner = _FakeRunner()
    setup = _setup(tmp_path, runner)
    assert setup.is_ready() is False
    runner.paths = {tmp_path / "cyanrip"}
    assert setup.is_ready() is False  # cyanrip alone isn't enough — flac too
    # cd-paranoia is deliberately absent: it's optional (the cache probe), so
    # readiness must NOT depend on it — cyanrip + flac alone means "ready to rip".
    runner.paths = {tmp_path / "cyanrip", tmp_path / "flac"}
    assert setup.is_ready() is True


# --- The cyanrip step (KDD-18: backend install via COPR) ------------------


def test_cyanrip_step_ordered_between_tools_and_export(tmp_path: Path) -> None:
    setup = _setup(tmp_path, _FakeRunner())
    assert setup.STEP_IDS == (
        "distrobox",
        "backend",
        "container",
        "tools",
        "cyanrip",
        "export",
        "cyanrip_fork",  # build + install + re-export the pinned fork
        "cache_tool",  # optional cache probe, deliberately last (KDD-29)
    )


def test_fresh_system_installs_and_exports_cyanrip(tmp_path: Path) -> None:
    runner = _FakeRunner()  # nothing present → cyanrip probe fails → installs
    results = _setup(tmp_path, runner).run()

    status = dict(_ids(results))
    assert status["cyanrip"] == "ran"
    assert status["export"] == "ran"
    flat = [" ".join(c) for c in runner.calls]
    assert any("sudo dnf install -y cyanrip" in c for c in flat)
    assert any("distrobox-export --bin /usr/bin/cyanrip" in c for c in flat)


def test_copr_repo_content_passed_as_data_not_spliced_into_script(
    tmp_path: Path,
) -> None:
    """The repo stanza must reach `sh` as a positional argument ("$1"), not
    be embedded in the -c script — otherwise $releasever would be expanded
    (to nothing) and the repo would break on every Fedora version."""
    runner = _FakeRunner()
    _setup(tmp_path, runner).run()

    write = next(c for c in runner.calls if CYANRIP_COPR_REPO_CONTENT in c)
    script = write[write.index("-c") + 1]
    assert CYANRIP_COPR_REPO_PATH in script
    assert "$releasever" not in script  # stays in the data argument only
    assert write[-1] == CYANRIP_COPR_REPO_CONTENT


def test_copr_repo_stanza_is_generic_and_gpg_checked() -> None:
    """Guards against accidentally pinning a Fedora version into the baseurl
    or disabling signature verification."""
    assert "fedora-$releasever-$basearch" in CYANRIP_COPR_REPO_CONTENT
    assert "gpgcheck=1" in CYANRIP_COPR_REPO_CONTENT
    assert "gpgkey=https://" in CYANRIP_COPR_REPO_CONTENT


def test_export_reruns_when_cyanrip_not_yet_exported(tmp_path: Path) -> None:
    """flac already exported but cyanrip not → the export step is not 'done'
    and exports cyanrip too."""
    runner = _FakeRunner()
    _container_ready(runner)
    runner.paths = {tmp_path / "flac"}  # cyanrip missing → export reruns

    results = _setup(tmp_path, runner).run()

    status = dict(_ids(results))
    assert status["cyanrip"] == "done"
    assert status["export"] == "ran"
    flat = [" ".join(c) for c in runner.calls]
    assert any("distrobox-export --bin /usr/bin/cyanrip" in c for c in flat)


def test_cyanrip_on_host_checks_export_then_path(tmp_path: Path, monkeypatch) -> None:
    exported = tmp_path / "cyanrip"
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert cyanrip_on_host(exported) is False
    exported.write_text("#!/bin/sh\n", encoding="utf-8")
    assert cyanrip_on_host(exported) is True
    # Native install (on PATH) also counts.
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/cyanrip")
    assert cyanrip_on_host(tmp_path / "missing") is True


# --- install_argv distro matrix ------------------------------------------


def test_install_argv_picks_package_manager(tmp_path: Path) -> None:
    def osr(content: str) -> Path:
        p = tmp_path / f"os-{abs(hash(content))}"
        p.write_text(content, encoding="utf-8")
        return p

    assert install_argv("distrobox", osr("ID=fedora\n"))[:3] == [
        "sudo",
        "dnf",
        "install",
    ]
    assert install_argv("podman", osr('ID=ubuntu\nID_LIKE="debian"\n'))[:2] == [
        "sudo",
        "apt-get",
    ]
    assert install_argv("distrobox", osr("ID=arch\n"))[:2] == ["sudo", "pacman"]
    assert install_argv("podman", osr("ID=opensuse-leap\nID_LIKE=suse\n"))[:2] == [
        "sudo",
        "zypper",
    ]
    # Unknown distro: no universal command for either tool, so the wizard shows
    # a manual-install sentence instead (review 2026-10-27, item 1.2).
    unknown = osr("ID=plan9\n")
    assert install_argv("distrobox", unknown) == []
    assert install_argv("podman", unknown) == []


# --- The fork step: is the RIGHT cyanrip on the ripping path? ----------------
#
# The wizard now installs the pinned Platterpus fork over the COPR package and
# re-points the host export at it. Its "already done?" probe has to ask the
# binary Platterpus will actually run — a maintainer hit the state where every
# artefact of a fork install was present and `~/.local/bin/cyanrip` still wrapped
# the COPR build, so stock cyanrip did the ripping while nothing said so.


def _fork_probe(tmp_path: Path, banner: str, rc: int = 0) -> bool:
    runner = _FakeRunner()
    runner.paths = {tmp_path / "cyanrip"}
    runner.results[(str(tmp_path / "cyanrip"), "-V")] = (rc, banner)
    return _setup(tmp_path, runner).fork_installed()


def test_the_pinned_fork_banner_marks_the_step_done(tmp_path: Path) -> None:
    assert _fork_probe(tmp_path, f"{fork_source.WIZARD_TARGET.banner}\n") is True


def test_a_stock_banner_does_not_mark_the_fork_step_done(tmp_path: Path) -> None:
    assert _fork_probe(tmp_path, "cyanrip 0.9.3 (release)\n") is False


def test_a_fork_build_from_a_DIFFERENT_pin_is_not_done(tmp_path: Path) -> None:
    """Identifying as the fork is not enough. A build from an older commit is not
    the binary the handshake verified, so re-running the wizard must rebuild it
    rather than report the step satisfied."""
    assert (
        _fork_probe(tmp_path, "cyanrip 0.9.4-rc1 (platterpus-fork-gdeadbee)\n") is False
    )


def _mid_round(monkeypatch: pytest.MonkeyPatch, reviewed: str = "cafe123") -> str:
    """A round reviewing ``reviewed`` while the approved pin stays put.

    Supplied here rather than read from the live constants, so these tests hold
    whether or not a round happens to be open when they run.
    """
    monkeypatch.setattr(fork_source, "PIN_UNDER_REVIEW", reviewed)
    assert fork_source.a_round_is_reviewing_a_build()
    return reviewed


def test_the_default_wizard_keeps_the_build_under_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression, 2026-09-25: running setup mid-round rebuilt `FORK_PIN` over the
    build the real test needs. With that build installed the step is done, and the
    "already present" line names the build that is actually there."""
    reviewed = _mid_round(monkeypatch)
    runner = _FakeRunner()
    runner.paths = {tmp_path / "cyanrip"}
    runner.results[(str(tmp_path / "cyanrip"), "-V")] = (
        0,
        f"cyanrip 0.9.4-rc2+platterpus.16 (platterpus-fork-g{reviewed})\n",
    )
    setup = _setup(tmp_path, runner)
    assert setup.fork_installed() is True
    assert reviewed in setup._done_detail("cyanrip_fork")
    assert "reviewing" in setup._done_detail("cyanrip_fork")


def test_a_dirty_build_of_the_target_is_not_installed(tmp_path: Path) -> None:
    """The claude-code-skills review of 2026-10-26, item 2.2: the step counted
    `(<tag>-dirty)` as the target installed, because the pin is a substring of
    it, so the wizard never replaced a binary that says itself it was built from
    a changed tree. The clean banner beside it is the positive control."""
    tag = fork_source.WIZARD_TARGET.build_tag
    version = fork_source.WIZARD_TARGET.version
    assert _fork_probe(tmp_path, f"cyanrip {version} ({tag})\n") is True
    assert _fork_probe(tmp_path, f"cyanrip {version} ({tag}-dirty)\n") is False


def test_a_dirty_build_under_review_is_not_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reviewed = _mid_round(monkeypatch)
    runner = _FakeRunner()
    runner.paths = {tmp_path / "cyanrip"}
    runner.results[(str(tmp_path / "cyanrip"), "-V")] = (
        0,
        f"cyanrip 0.9.4-rc2+platterpus.16 (platterpus-fork-g{reviewed}-dirty)\n",
    )
    setup = _setup(tmp_path, runner)
    assert setup.fork_installed() is False
    assert setup.kept_under_review is False


def test_an_explicit_target_still_compares_strictly_mid_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--install-ripper <commit>` is a deliberate choice: the build under review
    does not satisfy a request for a different commit."""
    reviewed = _mid_round(monkeypatch)
    runner = _FakeRunner()
    runner.paths = {tmp_path / "cyanrip"}
    runner.results[(str(tmp_path / "cyanrip"), "-V")] = (
        0,
        f"cyanrip 0.9.4-rc2+platterpus.16 (platterpus-fork-g{reviewed})\n",
    )
    setup = _setup(tmp_path, runner)
    setup.fork_target = fork_source.PRODUCTION_TARGET
    assert setup.fork_installed() is False


def test_between_rounds_only_the_target_is_done(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The floor: with no round reviewing a build, the old strict rule stands."""
    monkeypatch.setattr(fork_source, "PIN_UNDER_REVIEW", fork_source.FORK_PIN)
    assert not fork_source.a_round_is_reviewing_a_build()
    assert (
        _fork_probe(
            tmp_path, "cyanrip 0.9.4-rc2+platterpus.16 (platterpus-fork-gcafe123)\n"
        )
        is False
    )


def test_an_unrecognised_banner_is_not_done(tmp_path: Path) -> None:
    assert _fork_probe(tmp_path, "cyanrip 0.9.4 (g1a2b3c4)\n") is False


def test_a_nonzero_probe_exit_is_not_read_as_a_stock_build(tmp_path: Path) -> None:
    """A failing `-V` usually means the container is down, not that upstream
    cyanrip is installed. Report not-done (the step then runs and either fixes it
    or fails with the real output) rather than inventing a verdict."""
    assert (
        _fork_probe(
            tmp_path,
            "Error: container not running",
            rc=1,
        )
        is False
    )


def test_no_export_means_the_fork_step_is_not_done(tmp_path: Path) -> None:
    runner = _FakeRunner()  # no paths → nothing exported
    assert _setup(tmp_path, runner).fork_installed() is False


def test_a_failed_fork_build_leaves_the_ripper_working(tmp_path: Path) -> None:
    """The fork step is additive and runs AFTER the stock export, so a build that
    fails (no network, a missing devel package, a compiler change) leaves a
    working COPR cyanrip rather than no ripper at all. `is_ready()` therefore
    gates on the export, not on the fork."""
    runner = _FakeRunner()
    _container_ready(runner)
    runner.paths = {tmp_path / "cyanrip", tmp_path / "flac", tmp_path / "cd-paranoia"}
    # Make every fork command fail.
    for argv in fork_source.fork_build_commands("ripping"):
        runner.results[tuple(argv)] = (1, "meson.build:1:0: ERROR: Dependency missing")

    setup = _setup(tmp_path, runner)
    results = setup.run()
    by_id = {r.step_id: r for r in results}

    assert by_id["cyanrip_fork"].status is StepStatus.FAILED
    assert "ERROR" in by_id["cyanrip_fork"].detail or by_id["cyanrip_fork"].detail
    assert by_id["export"].status is StepStatus.DONE  # the ripper is still there
    assert setup.is_ready() is True


# --- KDD-53 (TASKS R404): a failed step records everything it was told ------


def _create_argv() -> tuple[str, ...]:
    return (
        "distrobox",
        "create",
        "--yes",
        "--name",
        "ripping",
        "--image",
        "registry.fedoraproject.org/fedora-toolbox:latest",
    )


def test_a_failed_step_records_its_argv_exit_code_and_whole_output(
    tmp_path: Path,
) -> None:
    """Regression (the audit of 2026-12-21, KDD-53): `setup.step_failed` carried
    the row's last line and nothing else, so Copy diagnostics from a stranger's
    distribution held one line, no command and no exit code.

    Now the diagnostic is the command's whole account: the argv as run, the exit
    code, the output head AND tail with the gap counted, and the host's
    os-release IDs. Driven through `HostSetup.run`, read back from the collector
    Copy diagnostics reads.
    """
    from platterpus import diagnostics

    output = "\n".join(
        ["Trying to pull registry.fedoraproject.org/fedora-toolbox:latest..."]
        + [f"progress line {n}" for n in range(1, 200)]
        + ["Error: initializing source: reading manifest: 500 Internal Server Error"]
    )
    runner = _FakeRunner()
    runner.results[_create_argv()] = (125, output)
    diagnostics.clear()

    results = _setup(tmp_path, runner).run()

    container = next(r for r in results if r.step_id == "container")
    # The row keeps the one line that fits on it.
    assert container.status is StepStatus.FAILED
    assert container.detail.endswith("500 Internal Server Error")
    items = [
        i for i in diagnostics.default_log().items() if i.code == "setup.step_failed"
    ]
    assert len(items) == 1, items
    item = items[0]
    assert item.argv == _create_argv()
    assert item.exit_code == 125
    assert item.tool == "distrobox"
    # Head and tail, the gap counted: the first and the last line both travel.
    assert "Trying to pull" in item.detail
    assert "500 Internal Server Error" in item.detail
    assert "line(s) omitted" in item.detail
    # Which distribution it was, as /etc/os-release names it.
    assert 'os-release ID and ID_LIKE "fedora rhel fedora"' in item.detail
    diagnostics.clear()


def test_an_unknown_distribution_records_its_os_release_ids(tmp_path: Path) -> None:
    """A step with no install plan says which distribution had none (KDD-53):
    the IDs are what tell us how to add one. Floor: nothing ran, so there is no
    argv to record and none is invented."""
    from platterpus import diagnostics

    osr = tmp_path / "os-release"
    osr.write_text('ID=tinycore\nID_LIKE="busybox"\n', encoding="utf-8")
    diagnostics.clear()

    HostSetup(runner=_FakeRunner(), os_release=osr).run()

    items = [
        i for i in diagnostics.default_log().items() if i.code == "setup.step_failed"
    ]
    assert len(items) == 1, items
    assert 'os-release ID and ID_LIKE "tinycore busybox"' in items[0].detail
    assert items[0].argv == ()
    diagnostics.clear()


def test_the_containers_name_before_the_banner_hides_no_fork(tmp_path: Path) -> None:
    """The first command after a restart starts the container, which prints its name
    first. The step was then "not done", and the wizard built the ripper again."""
    banner = fork_source.WIZARD_TARGET.banner
    assert _fork_probe(tmp_path, f"ripping\n{banner}\n") is True
