"""Stage immutable releases and switch only the Telegram systemd service."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import time

APP = Path("/root/asf-tg")
ROOT = Path("/var/lib/asf-tg-update")
DROP = Path("/etc/systemd/system/asf-tg.service.d/90-auto-update.conf")
URL = "https://github.com/yaikinbull/asf-telegram-manager.git"
BRANCH = "main"
UNIT = "asf-tg.service"


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def output(*args):
    return run(*args, stdout=subprocess.PIPE, text=True).stdout.strip()


def stage(release, sha):
    code = release / "code"
    run("git", "clone", "--depth=1", "--branch", BRANCH, URL, code)
    if output("git", "-C", code, "rev-parse", "HEAD") != sha:
        raise RuntimeError("Branch changed during checkout")
    for name in (".env", "secrets.json"):
        if (APP / name).is_file():
            (code / name).symlink_to(APP / name)
    run(APP / "venv/bin/python", "-m", "venv", release / "venv")
    python = release / "venv/bin/python"
    run(python, "-m", "pip", "install", "-r", "requirements.txt", cwd=code)
    run(python, "-m", "pip", "check", cwd=code)
    run("timeout", "60", python, "-m", "app.preflight", cwd=code)
    run(python, "-m", "compileall", "-q", ".", cwd=code)
    run(python, "-c", "import main, app.main; assert main.main is app.main.main", cwd=code)
    (release / "revision").write_text(sha)


def switch(content):
    if content is None:
        DROP.unlink(missing_ok=True)
    else:
        DROP.parent.mkdir(parents=True, exist_ok=True)
        tmp = DROP.with_suffix(".tmp")
        tmp.write_text(content)
        tmp.replace(DROP)
    run("systemctl", "daemon-reload")
    run("systemctl", "reset-failed", UNIT)
    run("systemctl", "restart", UNIT)
    pid = output("systemctl", "show", "-p", "MainPID", "--value", UNIT)
    time.sleep(12)
    run("systemctl", "is-active", "--quiet", UNIT)
    if pid == "0" or output("systemctl", "show", "-p", "MainPID", "--value", UNIT) != pid:
        raise RuntimeError("Bot process did not stay alive")


def main():
    if subprocess.call(["systemctl", "is-active", "--quiet", UNIT]):
        return
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    previous = DROP.read_text() if DROP.exists() else None
    if previous and not previous.startswith("# asf-tg-update "):
        raise RuntimeError("Existing systemd override is not managed by this updater")
    sha = output("git", "ls-remote", "--exit-code", URL, "refs/heads/" + BRANCH).split()[0]
    marker = "# asf-tg-update " + sha + "\n"
    failed = ROOT / "failed"
    if previous and previous.startswith(marker):
        return
    if failed.exists() and failed.read_text() == sha:
        return

    release = Path(tempfile.mkdtemp(prefix="release-", dir=ROOT))
    print("Preparing", sha, flush=True)
    try:
        stage(release, sha)
    except BaseException:
        shutil.rmtree(release)
        raise
    override = (
        marker + "[Service]\nExecStart=\n"
        f"ExecStart={release}/venv/bin/python {release}/code/main.py\n"
    )
    # Keep the original installation and the preceding release intact.
    (ROOT / "previous.conf").write_text(previous or "")
    try:
        switch(override)
    except BaseException:
        print("Startup failed, restoring previous service", flush=True)
        switch(previous)
        failed.write_text(sha)
        shutil.rmtree(release)
        raise
    failed.unlink(missing_ok=True)
    print("Running", sha, flush=True)
    for old in ROOT.glob("release-*"):
        if old != release and f"{old}/" not in (previous or ""):
            shutil.rmtree(old)


if __name__ == "__main__":
    main()
