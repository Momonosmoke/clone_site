#!/usr/bin/env python3
"""Bulk-restore one .wpress backup into multiple Hostinger WordPress sites."""

from __future__ import annotations

import argparse
import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse
from zipfile import ZIP_DEFLATED, ZipFile


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = Path(__file__).resolve().with_name("hostinger-clone.config.json")
DEFAULT_WPRESS_PATH = Path("/Users/nguyentuankhai/Downloads/manunashops-com-20240621-115127-21bkjl (1).wpress")
DEFAULT_SOURCE_URL = "https://manunashops.com"
DEFAULT_AI1WM_PLUGIN_PACKAGE = "https://downloads.wordpress.org/plugin/all-in-one-wp-migration.7.80.zip"

PLUGIN_ARCHIVE_EXCLUDES = {
    ".DS_Store",
    "__pycache__",
}
PLUGIN_ARCHIVE_EXCLUDE_DIRS = {
    ".git",
    ".github",
    ".idea",
    ".vscode",
    "tools",
}


class CloneToolError(RuntimeError):
    """User-facing error for invalid config or command failures."""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Clone one All-in-One WP Migration .wpress backup into many Hostinger "
            "WordPress installs over SSH."
        )
    )
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG_PATH),
        help=f"Path to config JSON (default: {DEFAULT_CONFIG_PATH})",
    )
    parser.add_argument(
        "--only",
        action="append",
        default=[],
        help="Limit the run to one or more domains. Repeat the flag to target multiple domains.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print actions without changing anything remotely.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip the final confirmation prompt.",
    )
    parser.add_argument(
        "--skip-plugin-install",
        action="store_true",
        help="Assume both plugins are already installed and activated on each site.",
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        help="Only run readiness checks (local + remote) and report what is missing.",
    )
    parser.add_argument(
        "--no-preflight",
        action="store_true",
        help="Skip readiness checks before restore (not recommended).",
    )
    return parser.parse_args()


def load_config(path: Path) -> dict:
    if not path.exists():
        raise CloneToolError(
            f"Config not found: {path}\n"
            f"Copy {DEFAULT_CONFIG_PATH} and update the SSH/docroot values first."
        )
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CloneToolError(f"Config JSON is invalid: {exc}") from exc


def require(mapping: dict, path: str) -> object:
    current: object = mapping
    walked: list[str] = []
    for key in path.split("."):
        walked.append(key)
        if not isinstance(current, dict) or key not in current:
            joined = ".".join(walked)
            raise CloneToolError(f"Missing required config value: {joined}")
        current = current[key]
    return current


def expand_local_path(raw_path: str | None) -> Path | None:
    if not raw_path:
        return None
    return Path(raw_path).expanduser().resolve()


def sanitize_filename(name: str) -> str:
    path = Path(name)
    suffix = "".join(path.suffixes) or ".wpress"
    stem = path.name[: -len(suffix)] if path.name.endswith(suffix) else path.stem
    cleaned_stem = re.sub(r"[^A-Za-z0-9._-]+", "-", stem)
    cleaned_stem = re.sub(r"-{2,}", "-", cleaned_stem).strip("-. _")
    return f"{cleaned_stem or 'backup'}{suffix}"


def q(value: str) -> str:
    return shlex.quote(value)


def log(message: str = "") -> None:
    print(message, flush=True)


def run(
    cmd: list[str],
    *,
    dry_run: bool = False,
    capture_output: bool = False,
    input_text: str | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    printable = " ".join(q(part) for part in cmd)
    log(f"$ {printable}")
    if dry_run:
        return subprocess.CompletedProcess(cmd, 0, "", "")
    try:
        return subprocess.run(
            cmd,
            input=input_text,
            text=True,
            capture_output=capture_output,
            check=check,
        )
    except subprocess.CalledProcessError as exc:
        stdout = exc.stdout.strip() if exc.stdout else ""
        stderr = exc.stderr.strip() if exc.stderr else ""
        message_parts = [f"Command failed with exit code {exc.returncode}: {printable}"]
        if stdout:
            message_parts.append(f"stdout:\n{stdout}")
        if stderr:
            message_parts.append(f"stderr:\n{stderr}")
        raise CloneToolError("\n".join(message_parts)) from exc


def build_plugin_zip(output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    zip_path = output_dir / "all-in-one-wp-migration-unlimited-extension.generated.zip"

    with ZipFile(zip_path, "w", compression=ZIP_DEFLATED) as archive:
        for path in sorted(WORKSPACE_ROOT.rglob("*")):
            relative = path.relative_to(WORKSPACE_ROOT)
            if not relative.parts:
                continue
            if any(part in PLUGIN_ARCHIVE_EXCLUDE_DIRS for part in relative.parts):
                continue
            if path.name in PLUGIN_ARCHIVE_EXCLUDES:
                continue
            if path.is_dir():
                continue
            archive_name = Path(WORKSPACE_ROOT.name) / relative
            archive.write(path, archive_name.as_posix())

    return zip_path


def build_connection_common_args(ssh_cfg: dict, control_socket: Path) -> list[str]:
    args = [
        "-o",
        "ControlMaster=auto",
        "-o",
        "ControlPersist=600",
        "-o",
        f"ControlPath={control_socket}",
        "-o",
        "ServerAliveInterval=30",
        "-o",
        "StrictHostKeyChecking=accept-new",
    ]
    identity_file = ssh_cfg.get("identity_file")
    if identity_file:
        args.extend(["-i", str(expand_local_path(identity_file))])
    return args


def ssh_target(ssh_cfg: dict) -> str:
    return f"{require(ssh_cfg, 'user')}@{require(ssh_cfg, 'host')}"


def run_remote_script(
    ssh_cfg: dict,
    control_socket: Path,
    script: str,
    args: Iterable[str],
    *,
    dry_run: bool = False,
    capture_output: bool = False,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    cmd = [
        "ssh",
        "-p",
        str(require(ssh_cfg, "port")),
        *build_connection_common_args(ssh_cfg, control_socket),
        ssh_target(ssh_cfg),
        "bash",
        "-s",
        "--",
        *list(args),
    ]
    return run(
        cmd,
        dry_run=dry_run,
        capture_output=capture_output,
        input_text=script,
        check=check,
    )


def scp_upload(
    ssh_cfg: dict,
    control_socket: Path,
    local_path: Path,
    remote_path: str,
    *,
    dry_run: bool = False,
) -> None:
    cmd = [
        "scp",
        "-P",
        str(require(ssh_cfg, "port")),
        *build_connection_common_args(ssh_cfg, control_socket),
        str(local_path),
        f"{ssh_target(ssh_cfg)}:{remote_path}",
    ]
    run(cmd, dry_run=dry_run)


@contextmanager
def ssh_session(ssh_cfg: dict, *, dry_run: bool = False):
    with tempfile.TemporaryDirectory(prefix="hostinger-clone-") as temp_dir:
        control_socket = Path(temp_dir) / "control.sock"
        try:
            yield control_socket
        finally:
            cmd = [
                "ssh",
                "-p",
                str(require(ssh_cfg, "port")),
                *build_connection_common_args(ssh_cfg, control_socket),
                "-O",
                "exit",
                ssh_target(ssh_cfg),
            ]
            run(cmd, dry_run=dry_run, check=False)


def resolve_site(config: dict, site: dict) -> dict:
    defaults = config.get("defaults", {})
    domain = site.get("domain")
    if not domain:
        raise CloneToolError("Each site entry must include a domain.")

    wp_path_template = defaults.get("wp_path_template", "domains/{domain}/public_html")
    wp_path = site.get("wp_path") or wp_path_template.format(domain=domain)

    protocol = site.get("protocol") or defaults.get("protocol", "https")
    target_url = site.get("target_url") or f"{protocol}://{domain}"
    wp_cli = site.get("wp_cli") or defaults.get("wp_cli", "wp")

    return {
        "domain": domain,
        "wp_path": wp_path,
        "protocol": protocol,
        "target_url": target_url,
        "wp_cli": wp_cli,
    }


def filter_sites(config: dict, only_domains: list[str]) -> list[dict]:
    sites = config.get("sites", [])
    if not sites:
        raise CloneToolError("Config must contain at least one site in the sites array.")

    resolved_sites = [resolve_site(config, site) for site in sites]
    if not only_domains:
        return resolved_sites

    wanted = set(only_domains)
    filtered = [site for site in resolved_sites if site["domain"] in wanted]
    missing = sorted(wanted - {site["domain"] for site in filtered})
    if missing:
        raise CloneToolError(f"Domain(s) not present in config: {', '.join(missing)}")
    return filtered


def is_http_url(value: str) -> bool:
    return value.startswith("http://") or value.startswith("https://")


def collect_local_preflight(
    ssh_cfg: dict,
    sites: list[dict],
    local_wpress: Path | None,
    extension_zip_cfg: Path | None,
    source_url: str | None,
    ai1wm_plugin_package: str,
) -> dict[str, object]:
    missing: list[str] = []
    warnings: list[str] = []
    info: list[str] = []

    if shutil.which("ssh") is None:
        missing.append("Thiếu lệnh local: ssh")
    if shutil.which("scp") is None:
        missing.append("Thiếu lệnh local: scp")

    for key in ("host", "port", "user"):
        value = ssh_cfg.get(key)
        if value in (None, ""):
            missing.append(f"Thiếu cấu hình ssh.{key}")

    identity_file_raw = ssh_cfg.get("identity_file")
    if identity_file_raw:
        identity_file = expand_local_path(str(identity_file_raw))
        if identity_file is None or not identity_file.exists():
            missing.append(f"Không tìm thấy SSH key: {identity_file_raw}")

    if local_wpress is None:
        missing.append("Thiếu source.wpress")
    elif not local_wpress.exists():
        missing.append(f"Không tìm thấy file backup .wpress: {local_wpress}")
    elif local_wpress.suffix != ".wpress":
        warnings.append(f"File backup không có đuôi .wpress: {local_wpress.name}")

    if extension_zip_cfg and not extension_zip_cfg.exists():
        missing.append(f"Không tìm thấy source.extension_zip: {extension_zip_cfg}")
    if not extension_zip_cfg:
        plugin_entry = WORKSPACE_ROOT / "all-in-one-wp-migration-unlimited-extension.php"
        if not plugin_entry.exists():
            missing.append(
                "Không thể auto-build Unlimited Extension zip vì thiếu file plugin ở thư mục hiện tại."
            )

    if not source_url:
        warnings.append("source.source_url đang trống, sẽ bỏ qua search-replace URL nguồn.")
    else:
        parsed_source = urlparse(source_url)
        if parsed_source.scheme not in {"http", "https"} or not parsed_source.netloc:
            warnings.append(f"source.source_url có vẻ chưa hợp lệ: {source_url}")

    if not ai1wm_plugin_package:
        missing.append("Thiếu source.ai1wm_plugin_package")
    elif not is_http_url(ai1wm_plugin_package):
        if str(ai1wm_plugin_package).startswith("/"):
            warnings.append(
                "source.ai1wm_plugin_package là đường dẫn server tuyệt đối; hãy chắc chắn file zip tồn tại trên Hostinger."
            )
        else:
            warnings.append(
                "source.ai1wm_plugin_package không phải URL http(s); plugin install có thể lỗi nếu path không tồn tại trên server."
            )

    seen_domains: set[str] = set()
    for site in sites:
        domain = site["domain"]
        if domain in seen_domains:
            missing.append(f"Domain bị trùng trong sites: {domain}")
        seen_domains.add(domain)

        target_url = site["target_url"]
        parsed = urlparse(target_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            missing.append(f"target_url không hợp lệ cho {domain}: {target_url}")

    if not sites:
        missing.append("sites rỗng, chưa có website nào để restore.")

    info.append(f"Số site trong đợt chạy: {len(sites)}")
    return {
        "missing": missing,
        "warnings": warnings,
        "info": info,
    }


def parse_preflight_output(output: str) -> dict[str, list[str]]:
    parsed = {
        "ok": [],
        "warnings": [],
        "missing": [],
    }
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if line.startswith("OK::"):
            parsed["ok"].append(line[4:])
        elif line.startswith("WARN::"):
            parsed["warnings"].append(line[6:])
        elif line.startswith("MISS::"):
            parsed["missing"].append(line[6:])
    return parsed


def remote_site_preflight(
    ssh_cfg: dict,
    control_socket: Path,
    site: dict,
    *,
    shared_remote_dir: str,
    skip_plugin_install: bool,
    ai1wm_plugin_package: str,
    dry_run: bool = False,
) -> dict[str, object]:
    script = r"""#!/usr/bin/env bash
set -uo pipefail

RAW_WP_PATH="$1"
DOMAIN="$2"
TARGET_URL="$3"
WP_CLI="$4"
RAW_SHARED_REMOTE_DIR="$5"
SKIP_PLUGIN_INSTALL="$6"
AI1WM_PLUGIN_PACKAGE="$7"

missing_count=0

ok() { printf 'OK::%s\n' "$1"; }
warn() { printf 'WARN::%s\n' "$1"; }
miss() { printf 'MISS::%s\n' "$1"; missing_count=$((missing_count + 1)); }

resolve_path() {
  case "$1" in
    ~*) printf '%s\n' "${HOME}${1#\~}" ;;
    /*) printf '%s\n' "$1" ;;
    *) printf '%s\n' "${HOME}/$1" ;;
  esac
}

WP_PATH="$(resolve_path "$RAW_WP_PATH")"
SHARED_DIR="$(resolve_path "$RAW_SHARED_REMOTE_DIR")"

if [[ "$TARGET_URL" == https://* ]]; then
  WP_SCHEME="https"
  WP_HTTPS="on"
else
  WP_SCHEME="http"
  WP_HTTPS="off"
fi

wp_cmd() {
  SERVER_NAME="$DOMAIN" \
  HTTP_HOST="$DOMAIN" \
  REQUEST_METHOD="GET" \
  REQUEST_URI="/" \
  REQUEST_SCHEME="$WP_SCHEME" \
  HTTPS="$WP_HTTPS" \
  "$WP_CLI" "$@"
}

if [ -d "$WP_PATH" ]; then
  ok "Docroot tồn tại: $WP_PATH"
else
  miss "Docroot không tồn tại: $WP_PATH"
fi

if [ -f "$WP_PATH/wp-config.php" ]; then
  ok "Có wp-config.php"
else
  miss "Thiếu wp-config.php trong $WP_PATH"
fi

if command -v "$WP_CLI" >/dev/null 2>&1; then
  ok "WP-CLI khả dụng: $WP_CLI"
else
  miss "Không tìm thấy WP-CLI command: $WP_CLI"
fi

if [ -d "$WP_PATH" ] && [ -f "$WP_PATH/wp-config.php" ] && command -v "$WP_CLI" >/dev/null 2>&1; then
  cd "$WP_PATH" || true
  if wp_cmd core is-installed >/dev/null 2>&1; then
    ok "WordPress core đã cài"
  else
    miss "WordPress chưa cài xong (wp core is-installed failed)"
  fi

  if [ -d "wp-content" ] && [ -w "wp-content" ]; then
    if [ -d "wp-content/ai1wm-backups" ]; then
      if [ -w "wp-content/ai1wm-backups" ]; then
        ok "wp-content/ai1wm-backups writable"
      else
        miss "wp-content/ai1wm-backups không ghi được"
      fi
    else
      warn "Chưa có wp-content/ai1wm-backups (tool sẽ tự tạo)"
    fi
  else
    miss "wp-content không tồn tại hoặc không ghi được"
  fi
fi

if [ "$SKIP_PLUGIN_INSTALL" != "1" ]; then
  if [[ "$AI1WM_PLUGIN_PACKAGE" == http://* || "$AI1WM_PLUGIN_PACKAGE" == https://* ]]; then
    ok "All-in-One package dùng URL: $AI1WM_PLUGIN_PACKAGE"
  else
    PKG_PATH="$(resolve_path "$AI1WM_PLUGIN_PACKAGE")"
    if [ -f "$PKG_PATH" ]; then
      ok "All-in-One package tồn tại trên server: $PKG_PATH"
    else
      miss "All-in-One package path không tồn tại trên server: $PKG_PATH"
    fi
  fi
fi

if [ -d "$SHARED_DIR" ]; then
  if [ -w "$SHARED_DIR" ]; then
    ok "shared_remote_dir writable: $SHARED_DIR"
  else
    miss "shared_remote_dir không ghi được: $SHARED_DIR"
  fi
else
  PARENT="$SHARED_DIR"
  while [ ! -e "$PARENT" ] && [ "$PARENT" != "/" ]; do
    PARENT="$(dirname "$PARENT")"
  done
  if [ -d "$PARENT" ] && [ -w "$PARENT" ]; then
    warn "shared_remote_dir chưa tồn tại ($SHARED_DIR), tool sẽ tự tạo."
  else
    miss "Không thể tạo shared_remote_dir: $SHARED_DIR (parent không ghi được)"
  fi
fi

if [ "$missing_count" -eq 0 ]; then
  printf 'RESULT::ok\n'
else
  printf 'RESULT::missing\n'
fi
"""

    completed = run_remote_script(
        ssh_cfg,
        control_socket,
        script,
        [
            site["wp_path"],
            site["domain"],
            site["target_url"],
            site["wp_cli"],
            shared_remote_dir,
            "1" if skip_plugin_install else "0",
            ai1wm_plugin_package,
        ],
        dry_run=dry_run,
        capture_output=True,
        check=False,
    )

    report = {
        "domain": site["domain"],
        "missing": [],
        "warnings": [],
        "ok": [],
        "connection_error": None,
    }
    parsed = parse_preflight_output(completed.stdout or "")
    report["missing"].extend(parsed["missing"])
    report["warnings"].extend(parsed["warnings"])
    report["ok"].extend(parsed["ok"])
    if completed.returncode != 0:
        stderr = (completed.stderr or "").strip()
        stdout = (completed.stdout or "").strip()
        detail = stderr or stdout or f"ssh exited with code {completed.returncode}"
        report["connection_error"] = detail
        report["missing"].append(f"Lỗi kết nối/SSH khi kiểm tra: {detail}")
    return report


def run_preflight_checks(
    ssh_cfg: dict,
    sites: list[dict],
    local_wpress: Path | None,
    extension_zip_cfg: Path | None,
    source_url: str | None,
    ai1wm_plugin_package: str,
    shared_remote_dir: str,
    skip_plugin_install: bool,
    dry_run: bool,
) -> dict[str, object]:
    local = collect_local_preflight(
        ssh_cfg,
        sites,
        local_wpress,
        extension_zip_cfg,
        source_url,
        ai1wm_plugin_package,
    )
    site_reports: list[dict[str, object]] = []
    remote_missing: list[str] = []

    can_try_remote = True
    if local["missing"]:
        required_remote_keys = {"Thiếu lệnh local: ssh", "Thiếu cấu hình ssh.host", "Thiếu cấu hình ssh.user", "Thiếu cấu hình ssh.port"}
        if any(issue in required_remote_keys for issue in local["missing"]):
            can_try_remote = False
            remote_missing.append("Bỏ qua remote preflight vì thiếu điều kiện SSH ở local/config.")

    if can_try_remote:
        with ssh_session(ssh_cfg, dry_run=dry_run) as control_socket:
            for site in sites:
                site_reports.append(
                    remote_site_preflight(
                        ssh_cfg,
                        control_socket,
                        site,
                        shared_remote_dir=shared_remote_dir,
                        skip_plugin_install=skip_plugin_install,
                        ai1wm_plugin_package=ai1wm_plugin_package,
                        dry_run=dry_run,
                    )
                )

    has_missing_site = any(site["missing"] for site in site_reports)
    has_missing = bool(local["missing"] or remote_missing or has_missing_site)
    return {
        "local": local,
        "site_reports": site_reports,
        "remote_missing": remote_missing,
        "ok": not has_missing,
    }


def print_preflight_report(preflight: dict[str, object]) -> None:
    local = preflight["local"]
    site_reports = preflight["site_reports"]
    remote_missing = preflight["remote_missing"]

    log("\nPreflight checklist:")
    for item in local["info"]:
        log(f"- INFO: {item}")
    for item in local["warnings"]:
        log(f"- WARN: {item}")
    for item in local["missing"]:
        log(f"- MISS: {item}")
    for item in remote_missing:
        log(f"- MISS: {item}")

    for site in site_reports:
        domain = site["domain"]
        log(f"\n[{domain}]")
        if site["ok"]:
            for item in site["ok"]:
                log(f"- OK: {item}")
        if site["warnings"]:
            for item in site["warnings"]:
                log(f"- WARN: {item}")
        if site["missing"]:
            for item in site["missing"]:
                log(f"- MISS: {item}")
        if not site["ok"] and not site["warnings"] and not site["missing"]:
            log("- INFO: No details collected.")

    if preflight["ok"]:
        log("\nPreflight result: READY")
    else:
        log("\nPreflight result: NOT READY")


def print_plan(sites: list[dict], wpress_path: Path, skip_plugin_install: bool) -> None:
    log("\nPlan:")
    log(f"- Backup source: {wpress_path}")
    log(f"- Sites to restore: {len(sites)}")
    log(f"- Plugin install step: {'skip' if skip_plugin_install else 'run'}")
    for site in sites:
        log(f"  - {site['domain']} -> {site['wp_path']}")
    log()


def prompt_for_confirmation() -> None:
    answer = input("Tool này sẽ restore đè dữ liệu WordPress trên các site đã chọn. Tiếp tục? [y/N]: ").strip().lower()
    if answer not in {"y", "yes"}:
        raise CloneToolError("Aborted by user.")


def prepare_shared_remote_files(
    ssh_cfg: dict,
    control_socket: Path,
    shared_remote_dir: str,
    backup_local_path: Path,
    extension_zip: Path,
    backup_remote_name: str,
    extension_remote_name: str,
    *,
    dry_run: bool = False,
) -> tuple[str, str]:
    mkdir_script = r"""#!/usr/bin/env bash
set -euo pipefail

resolve_path() {
  case "$1" in
    ~*) printf '%s\n' "${HOME}${1#\~}" ;;
    /*) printf '%s\n' "$1" ;;
    *) printf '%s\n' "${HOME}/$1" ;;
  esac
}

TARGET_DIR="$(resolve_path "$1")"
mkdir -p "$TARGET_DIR"
"""
    run_remote_script(
        ssh_cfg,
        control_socket,
        mkdir_script,
        [shared_remote_dir],
        dry_run=dry_run,
    )

    remote_backup_path = f"{shared_remote_dir.rstrip('/')}/{backup_remote_name}"
    remote_extension_path = f"{shared_remote_dir.rstrip('/')}/{extension_remote_name}"
    scp_upload(ssh_cfg, control_socket, backup_local_path, remote_backup_path, dry_run=dry_run)
    scp_upload(ssh_cfg, control_socket, extension_zip, remote_extension_path, dry_run=dry_run)
    return remote_backup_path, remote_extension_path


def run_site_restore(
    ssh_cfg: dict,
    control_socket: Path,
    site: dict,
    *,
    shared_backup_path: str,
    backup_remote_name: str,
    extension_remote_path: str,
    ai1wm_plugin_package: str,
    source_url: str | None,
    skip_plugin_install: bool,
    dry_run: bool = False,
) -> None:
    source_url = source_url or ""
    script = r"""#!/usr/bin/env bash
set -euo pipefail

RAW_WP_PATH="$1"
DOMAIN="$2"
TARGET_URL="$3"
WP_CLI="$4"
SHARED_BACKUP_PATH="$5"
BACKUP_NAME="$6"
EXTENSION_ZIP="$7"
AI1WM_PLUGIN_PACKAGE="$8"
SOURCE_URL="$9"
SKIP_PLUGIN_INSTALL="${10}"

resolve_path() {
  case "$1" in
    ~*) printf '%s\n' "${HOME}${1#\~}" ;;
    /*) printf '%s\n' "$1" ;;
    *) printf '%s\n' "${HOME}/$1" ;;
  esac
}

WP_PATH="$(resolve_path "$RAW_WP_PATH")"
SHARED_BACKUP_PATH="$(resolve_path "$SHARED_BACKUP_PATH")"
EXTENSION_ZIP="$(resolve_path "$EXTENSION_ZIP")"

if [[ "$TARGET_URL" == https://* ]]; then
  WP_SCHEME="https"
  WP_HTTPS="on"
else
  WP_SCHEME="http"
  WP_HTTPS="off"
fi

wp_cmd() {
  SERVER_NAME="$DOMAIN" \
  HTTP_HOST="$DOMAIN" \
  REQUEST_METHOD="GET" \
  REQUEST_URI="/" \
  REQUEST_SCHEME="$WP_SCHEME" \
  HTTPS="$WP_HTTPS" \
  "$WP_CLI" "$@"
}

echo "==> [$DOMAIN] using WordPress path: $WP_PATH"

if [ ! -d "$WP_PATH" ]; then
  echo "WordPress path does not exist: $WP_PATH" >&2
  exit 10
fi

cd "$WP_PATH"

if [ ! -f "wp-config.php" ]; then
  echo "wp-config.php not found in $WP_PATH" >&2
  exit 11
fi

if ! command -v "$WP_CLI" >/dev/null 2>&1; then
  echo "WP-CLI command not found: $WP_CLI" >&2
  exit 12
fi

wp_cmd core is-installed >/dev/null

if [ "$SKIP_PLUGIN_INSTALL" != "1" ]; then
  echo "==> [$DOMAIN] installing All-in-One WP Migration"
  wp_cmd plugin install "$AI1WM_PLUGIN_PACKAGE" --activate --force
  echo "==> [$DOMAIN] installing Unlimited Extension"
  wp_cmd plugin install "$EXTENSION_ZIP" --activate --force
else
  echo "==> [$DOMAIN] skipping plugin installation"
fi

mkdir -p wp-content/ai1wm-backups
cp -f "$SHARED_BACKUP_PATH" "wp-content/ai1wm-backups/$BACKUP_NAME"

echo "==> [$DOMAIN] setting target URL before restore"
wp_cmd option update home "$TARGET_URL"
wp_cmd option update siteurl "$TARGET_URL"

echo "==> [$DOMAIN] restoring backup $BACKUP_NAME"
wp_cmd ai1wm restore "$BACKUP_NAME" --yes

echo "==> [$DOMAIN] enforcing final URLs"
wp_cmd option update home "$TARGET_URL"
wp_cmd option update siteurl "$TARGET_URL"

if [ -n "$SOURCE_URL" ] && [ "$SOURCE_URL" != "$TARGET_URL" ]; then
  ALT_SOURCE_URL="$SOURCE_URL"
  if [[ "$SOURCE_URL" == https://* ]]; then
    ALT_SOURCE_URL="http://${SOURCE_URL#https://}"
  elif [[ "$SOURCE_URL" == http://* ]]; then
    ALT_SOURCE_URL="https://${SOURCE_URL#http://}"
  fi

  echo "==> [$DOMAIN] search-replace $SOURCE_URL -> $TARGET_URL"
  wp_cmd search-replace "$SOURCE_URL" "$TARGET_URL" --skip-columns=guid --all-tables || true

  if [ "$ALT_SOURCE_URL" != "$SOURCE_URL" ]; then
    echo "==> [$DOMAIN] search-replace $ALT_SOURCE_URL -> $TARGET_URL"
    wp_cmd search-replace "$ALT_SOURCE_URL" "$TARGET_URL" --skip-columns=guid --all-tables || true
  fi
fi

echo "==> [$DOMAIN] flushing rewrite/cache"
wp_cmd rewrite flush --hard || true
wp_cmd cache flush || true
wp_cmd transient delete --all || true

echo "==> [$DOMAIN] purging LiteSpeed cache"
if wp_cmd litespeed-purge all; then
  echo "==> [$DOMAIN] LiteSpeed purge command succeeded"
else
  echo "==> [$DOMAIN] LiteSpeed purge command failed, trying localhost admin-ajax purge"
  if command -v curl >/dev/null 2>&1; then
    PURGE_NONCE="$(wp_cmd eval 'echo wp_create_nonce("purge_all");' 2>/dev/null | tail -n 1 || true)"
    if [ -n "$PURGE_NONCE" ]; then
      curl -fsS --resolve "${DOMAIN}:80:127.0.0.1" \
        "http://${DOMAIN}/wp-admin/admin-ajax.php?action=litespeed_ajax&LSCWP_CTRL=purge_all&LSCWP_NONCE=${PURGE_NONCE}" \
        >/dev/null || true
    fi
  fi
fi

# Prime a fresh uncached homepage response so the next visitor does not see stale HTML.
if command -v curl >/dev/null 2>&1; then
  curl -fsS --resolve "${DOMAIN}:80:127.0.0.1" "http://${DOMAIN}/?nocache=1" >/dev/null || true
fi
"""
    run_remote_script(
        ssh_cfg,
        control_socket,
        script,
        [
            site["wp_path"],
            site["domain"],
            site["target_url"],
            site["wp_cli"],
            shared_backup_path,
            backup_remote_name,
            extension_remote_path,
            ai1wm_plugin_package,
            source_url,
            "1" if skip_plugin_install else "0",
        ],
        dry_run=dry_run,
    )


def main() -> int:
    args = parse_args()
    config_path = Path(args.config).expanduser().resolve()
    config = load_config(config_path)

    ssh_cfg = require(config, "ssh")
    if not isinstance(ssh_cfg, dict):
        raise CloneToolError("Config value ssh must be an object.")

    source_cfg = config.get("source", {})
    local_wpress = expand_local_path(source_cfg.get("wpress") or str(DEFAULT_WPRESS_PATH))
    source_url = source_cfg.get("source_url") or DEFAULT_SOURCE_URL
    ai1wm_plugin_package = source_cfg.get("ai1wm_plugin_package") or DEFAULT_AI1WM_PLUGIN_PACKAGE
    shared_remote_dir = config.get("remote", {}).get("shared_remote_dir", "tmp/ai1wm-cloner")
    extension_zip_cfg = expand_local_path(source_cfg.get("extension_zip"))

    sites = filter_sites(config, args.only)

    if not args.no_preflight:
        preflight = run_preflight_checks(
            ssh_cfg=ssh_cfg,
            sites=sites,
            local_wpress=local_wpress,
            extension_zip_cfg=extension_zip_cfg,
            source_url=source_url,
            ai1wm_plugin_package=ai1wm_plugin_package,
            shared_remote_dir=shared_remote_dir,
            skip_plugin_install=args.skip_plugin_install,
            dry_run=False,
        )
        print_preflight_report(preflight)
        if args.doctor:
            return 0 if preflight["ok"] else 1
        if not preflight["ok"]:
            raise CloneToolError("Preflight failed. Sửa các mục MISS rồi chạy lại.")
    elif args.doctor:
        log("Bạn đang chạy --doctor cùng --no-preflight, không có gì để kiểm tra.")
        return 0

    if local_wpress is None or not local_wpress.exists():
        raise CloneToolError(f".wpress file not found: {local_wpress}")

    print_plan(sites, local_wpress, args.skip_plugin_install)
    if not args.yes and not args.dry_run:
        prompt_for_confirmation()

    with tempfile.TemporaryDirectory(prefix="ai1wmue-zip-") as temp_dir:
        if extension_zip_cfg and extension_zip_cfg.exists():
            extension_zip = extension_zip_cfg
        else:
            extension_zip = build_plugin_zip(Path(temp_dir))
            log(f"Built extension zip: {extension_zip}")

        backup_remote_name = sanitize_filename(local_wpress.name)
        extension_remote_name = sanitize_filename(extension_zip.name)

        with ssh_session(ssh_cfg, dry_run=args.dry_run) as control_socket:
            shared_backup_path, shared_extension_path = prepare_shared_remote_files(
                ssh_cfg,
                control_socket,
                shared_remote_dir,
                local_wpress,
                extension_zip,
                backup_remote_name,
                extension_remote_name,
                dry_run=args.dry_run,
            )

            for index, site in enumerate(sites, start=1):
                log(f"\n[{index}/{len(sites)}] Restoring {site['domain']}")
                run_site_restore(
                    ssh_cfg,
                    control_socket,
                    site,
                    shared_backup_path=shared_backup_path,
                    backup_remote_name=backup_remote_name,
                    extension_remote_path=shared_extension_path,
                    ai1wm_plugin_package=ai1wm_plugin_package,
                    source_url=source_url,
                    skip_plugin_install=args.skip_plugin_install,
                    dry_run=args.dry_run,
                )

    log("\nDone.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except CloneToolError as exc:
        print(f"Error: {exc}", file=sys.stderr, flush=True)
        raise SystemExit(1)
