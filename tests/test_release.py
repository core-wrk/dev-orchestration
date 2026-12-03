import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

from dev_orchestration import release

REPO = Path(__file__).resolve().parents[1]


def test_promote_installs_release_package_from_archive(tmp_path, monkeypatch):
    releases, bin_dir = tmp_path / "releases", tmp_path / "bin"
    original_run = release._run

    def install_from_local_checkout(cmd, cwd=None):
        if len(cmd) > 2 and cmd[1:3] == ["install", "-c"]:
            # Install the archived package locally and reuse the test environment's dependencies.
            venv = Path(cmd[0]).parent.parent
            source = Path(cmd[-1])
            site_packages = (
                venv
                / "lib"
                / f"python{sys.version_info.major}.{sys.version_info.minor}"
                / "site-packages"
            )
            shutil.copytree(
                source / "src" / "dev_orchestration", site_packages / "dev_orchestration"
            )
            dependencies = Path(sysconfig.get_paths()["purelib"])
            (site_packages / "test-dependencies.pth").write_text(f"{dependencies}\n")
            launcher = venv / "bin" / "dev-orch"
            launcher.write_text(
                f"#!{venv / 'bin' / 'python'}\nfrom dev_orchestration.cli import app\napp()\n"
            )
            launcher.chmod(0o755)
            return ""
        return original_run(cmd, cwd)

    monkeypatch.setattr(release, "_run", install_from_local_checkout)

    commit = release.promote(REPO, releases, bin_dir)

    venv = releases / commit / "venv"
    where = subprocess.run(
        [venv / "bin" / "python", "-I", "-c", "import dev_orchestration as d; print(d.__file__)"],
        capture_output=True,
        text=True,
        check=True,
        cwd=tmp_path,
    ).stdout.strip()
    assert where.startswith(str(releases / commit))
    assert (Path(where).parent / "roles" / "planner.md").is_file()
    version = subprocess.run(
        [bin_dir / "dev-orch", "--version"], capture_output=True, text=True, check=True
    )
    assert version.stdout.strip() == commit
