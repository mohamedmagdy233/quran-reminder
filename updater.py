"""Lightweight offline-safe GitHub Releases update checker and one-click installer."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import re
import ssl
import subprocess
import sys
import tempfile
import urllib.request


def _ssl_context():
    """Return a working SSLContext on macOS/Windows PyInstaller bundles."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        pass
    for ca_path in ("/etc/ssl/cert.pem", "/private/etc/ssl/cert.pem"):
        if os.path.exists(ca_path):
            return ssl.create_default_context(cafile=ca_path)
    return ssl.create_default_context()

REPO = "mohamedmagdy233/quran-reminder"
LATEST_API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASE_PAGE_URL = f"https://github.com/{REPO}/releases/latest"

ASSET_BY_OS = {
    "Windows": "QuranReminder-Setup.exe",
    "Darwin": "QuranReminder-macOS.dmg",
    "Linux": "QuranReminder-Linux.deb",
}


def _parse_iso(value):
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def load_local_build(bundle_root):
    info_path = Path(bundle_root) / "build_info.json"
    if not info_path.exists():
        return {}
    try:
        data = json.loads(info_path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def extract_build_sha(release_body):
    if not release_body or not isinstance(release_body, str):
        return ""
    match = re.search(r"build_sha:\s*([0-9a-f]{7,40})", release_body)
    return match.group(1) if match else ""


def evaluate_release(release_data, local_info, system=None):
    """Return update dict if release_data is newer than local_info, else None."""
    if not isinstance(release_data, dict):
        return None
    system = system or platform.system()
    asset_name = ASSET_BY_OS.get(system)
    if not asset_name:
        return None

    remote_sha = extract_build_sha(release_data.get("body", ""))
    local_sha = str(local_info.get("sha", "")).strip()
    remote_dt = _parse_iso(
        release_data.get("updated_at")
        or release_data.get("published_at")
        or release_data.get("created_at")
    )
    local_dt = _parse_iso(local_info.get("built_at"))

    # Avoid false positives when running without build_info.json in dev
    if not local_sha and not local_dt:
        return None

    # Primary source of truth: compare commit SHAs embedded in build_info.json & release body
    if remote_sha and local_sha:
        if remote_sha == local_sha:
            return None
        # Different SHA means a new build was published (even when reusing the 'latest' tag!)
    elif remote_dt and local_dt:
        if (remote_dt - local_dt).total_seconds() <= 120:
            return None
    else:
        return None

    download_url = ""
    for asset in release_data.get("assets", []):
        if asset.get("name") == asset_name and asset.get("browser_download_url"):
            download_url = asset["browser_download_url"]
            break

    if not download_url:
        download_url = f"https://github.com/{REPO}/releases/latest/download/{asset_name}"

    return {
        "tag": release_data.get("tag_name") or "latest",
        "sha": remote_sha[:7] if remote_sha else "",
        "asset_name": asset_name,
        "download_url": download_url,
        "page_url": release_data.get("html_url") or RELEASE_PAGE_URL,
    }


def check_for_update(bundle_root, timeout=6):
    """Network-safe check. Returns update dict or None."""
    try:
        local_info = load_local_build(bundle_root)
        url = f"{LATEST_API_URL}?_={int(datetime.now(timezone.utc).timestamp())}"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "quran-reminder-updater/1.0",
                "Accept": "application/vnd.github+json",
                "Cache-Control": "no-cache",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
            release_data = json.loads(resp.read().decode("utf-8"))
        return evaluate_release(release_data, local_info)
    except Exception:
        return None


def download_and_install(update_info, on_error=None):
    """Download installer for the current OS and launch it cleanly. Returns True if launched."""
    system = platform.system()
    url = update_info["download_url"]
    filename = update_info["asset_name"]
    target = Path(tempfile.gettempdir()) / filename
    tmp = target.with_suffix(target.suffix + ".tmp")

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "quran-reminder-updater/1.0"})
        with urllib.request.urlopen(req, timeout=60, context=_ssl_context()) as resp:
            tmp.write_bytes(resp.read())
        tmp.replace(target)

        if system == "Windows":
            subprocess.Popen(
                [str(target), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
                close_fds=True,
            )
            return True
        if system == "Linux":
            # Run synchronously so cancelling/failing keeps the app open with an error message
            res = subprocess.run(["pkexec", "dpkg", "-i", str(target)], check=False)
            if res.returncode == 0:
                subprocess.Popen(
                    ["/usr/bin/quran-reminder", "--run", "--replace"],
                    start_new_session=True,
                    close_fds=True,
                )
                return True
            if on_error:
                on_error("تم إلغاء التحديث")
            return False
        if system == "Darwin":
            subprocess.Popen(["open", str(target)], close_fds=True)
            return True
    except Exception as exc:
        if on_error:
            on_error(str(exc))
    return False
