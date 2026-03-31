#!/usr/bin/env python3
"""Simple desktop UI for hostinger_clone.py."""

from __future__ import annotations

import json
import queue
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk


SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = SCRIPT_DIR / "hostinger-clone.config.json"
CLONE_SCRIPT_PATH = SCRIPT_DIR / "hostinger_clone.py"
DEFAULT_AI1WM_PLUGIN_PACKAGE = "https://downloads.wordpress.org/plugin/all-in-one-wp-migration.7.80.zip"
COMMON_SSH_KEYS = [
    "~/.ssh/id_ed25519",
    "~/.ssh/id_rsa",
    "~/.ssh/id_ecdsa",
    "~/.ssh/id_dsa",
]


class CloneGuiApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Hostinger WP Clone Tool")
        self.root.geometry("1100x780")
        self.root.minsize(980, 680)

        self.config_path = tk.StringVar(value=str(DEFAULT_CONFIG_PATH))
        self.status_text = tk.StringVar(value="Sẵn sàng.")
        self.skip_plugin_install = tk.BooleanVar(value=False)
        self.no_preflight = tk.BooleanVar(value=False)

        self.ssh_host = tk.StringVar()
        self.ssh_port = tk.StringVar()
        self.ssh_user = tk.StringVar()
        self.ssh_key = tk.StringVar()

        self.source_wpress = tk.StringVar()
        self.source_url = tk.StringVar()
        self.ai1wm_package = tk.StringVar()
        self.extension_zip = tk.StringVar()

        self.default_protocol = tk.StringVar(value="https")
        self.default_wp_path_template = tk.StringVar(value="domains/{domain}/public_html")
        self.default_wp_cli = tk.StringVar(value="wp")
        self.shared_remote_dir = tk.StringVar(value="tmp/ai1wm-cloner")
        self.ssh_command = tk.StringVar()

        self.config_data: dict = {}
        self.current_process: subprocess.Popen[str] | None = None
        self.log_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.run_buttons: list[ttk.Button] = []
        self.quick_buttons: list[ttk.Button] = []
        self.background_task_running = False

        self._build_ui()
        self.load_config(show_success=False)
        self.root.after(120, self._poll_log_queue)

    def _build_ui(self) -> None:
        main = ttk.Frame(self.root, padding=10)
        main.pack(fill=tk.BOTH, expand=True)
        main.columnconfigure(0, weight=1)
        main.rowconfigure(3, weight=1)

        config_frame = ttk.LabelFrame(main, text="1) File Config")
        config_frame.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        config_frame.columnconfigure(1, weight=1)
        ttk.Label(config_frame, text="Config JSON").grid(row=0, column=0, padx=6, pady=6, sticky="w")
        ttk.Entry(config_frame, textvariable=self.config_path).grid(row=0, column=1, padx=6, pady=6, sticky="ew")
        ttk.Button(config_frame, text="Browse", command=self.browse_config).grid(row=0, column=2, padx=6, pady=6)
        ttk.Button(config_frame, text="Load", command=lambda: self.load_config(show_success=True)).grid(
            row=0, column=3, padx=6, pady=6
        )
        ttk.Button(config_frame, text="Save", command=self.save_config).grid(row=0, column=4, padx=6, pady=6)

        self._build_quick_setup_frame(main)

        upper = ttk.Frame(main)
        upper.grid(row=2, column=0, sticky="nsew", pady=(0, 8))
        upper.columnconfigure(0, weight=1)
        upper.columnconfigure(1, weight=1)

        left = ttk.Frame(upper)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        left.columnconfigure(0, weight=1)
        self._build_ssh_frame(left)
        self._build_source_frame(left)
        self._build_defaults_frame(left)

        right = ttk.Frame(upper)
        right.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=1)
        self._build_sites_frame(right)
        self._build_run_frame(right)

        log_frame = ttk.LabelFrame(main, text="3) Kết quả / Log")
        log_frame.grid(row=3, column=0, sticky="nsew")
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log_widget = scrolledtext.ScrolledText(log_frame, wrap=tk.WORD, height=16)
        self.log_widget.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        self.log_widget.configure(state=tk.DISABLED)

        status_bar = ttk.Label(main, textvariable=self.status_text, relief=tk.SUNKEN, anchor="w")
        status_bar.grid(row=4, column=0, sticky="ew", pady=(8, 0))

    def _build_quick_setup_frame(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Quick Setup (Tự Động)")
        frame.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="SSH command từ Hostinger").grid(row=0, column=0, padx=6, pady=6, sticky="w")
        ttk.Entry(frame, textvariable=self.ssh_command).grid(row=0, column=1, padx=6, pady=6, sticky="ew")

        parse_btn = ttk.Button(frame, text="Parse SSH", command=self.parse_ssh_command_from_input)
        local_btn = ttk.Button(frame, text="Auto Local", command=self.auto_fill_local)
        discover_btn = ttk.Button(frame, text="Auto Discover Sites", command=self.auto_discover_sites)
        one_click_btn = ttk.Button(frame, text="1-Click Auto Setup", command=self.one_click_auto_setup)

        parse_btn.grid(row=0, column=2, padx=6, pady=6, sticky="ew")
        local_btn.grid(row=0, column=3, padx=6, pady=6, sticky="ew")
        discover_btn.grid(row=0, column=4, padx=6, pady=6, sticky="ew")
        one_click_btn.grid(row=0, column=5, padx=6, pady=6, sticky="ew")

        self.quick_buttons = [parse_btn, local_btn, discover_btn, one_click_btn]

    def _build_ssh_frame(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="SSH Hostinger")
        frame.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="Host").grid(row=0, column=0, padx=6, pady=4, sticky="w")
        ttk.Entry(frame, textvariable=self.ssh_host).grid(row=0, column=1, padx=6, pady=4, sticky="ew")

        ttk.Label(frame, text="Port").grid(row=1, column=0, padx=6, pady=4, sticky="w")
        ttk.Entry(frame, textvariable=self.ssh_port).grid(row=1, column=1, padx=6, pady=4, sticky="ew")

        ttk.Label(frame, text="User").grid(row=2, column=0, padx=6, pady=4, sticky="w")
        ttk.Entry(frame, textvariable=self.ssh_user).grid(row=2, column=1, padx=6, pady=4, sticky="ew")

        ttk.Label(frame, text="SSH Key (optional)").grid(row=3, column=0, padx=6, pady=4, sticky="w")
        ttk.Entry(frame, textvariable=self.ssh_key).grid(row=3, column=1, padx=6, pady=4, sticky="ew")
        ttk.Button(frame, text="Browse", command=self.browse_ssh_key).grid(row=3, column=2, padx=6, pady=4)

    def _build_source_frame(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Nguồn Backup")
        frame.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="File .wpress").grid(row=0, column=0, padx=6, pady=4, sticky="w")
        ttk.Entry(frame, textvariable=self.source_wpress).grid(row=0, column=1, padx=6, pady=4, sticky="ew")
        ttk.Button(frame, text="Browse", command=self.browse_wpress).grid(row=0, column=2, padx=6, pady=4)

        ttk.Label(frame, text="Source URL").grid(row=1, column=0, padx=6, pady=4, sticky="w")
        ttk.Entry(frame, textvariable=self.source_url).grid(row=1, column=1, padx=6, pady=4, sticky="ew")

        ttk.Label(frame, text="AI1WM package URL").grid(row=2, column=0, padx=6, pady=4, sticky="w")
        ttk.Entry(frame, textvariable=self.ai1wm_package).grid(row=2, column=1, padx=6, pady=4, sticky="ew")

        ttk.Label(frame, text="Extension zip (optional)").grid(row=3, column=0, padx=6, pady=4, sticky="w")
        ttk.Entry(frame, textvariable=self.extension_zip).grid(row=3, column=1, padx=6, pady=4, sticky="ew")
        ttk.Button(frame, text="Browse", command=self.browse_extension_zip).grid(row=3, column=2, padx=6, pady=4)

    def _build_defaults_frame(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Mặc định")
        frame.grid(row=2, column=0, sticky="ew")
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="Protocol").grid(row=0, column=0, padx=6, pady=4, sticky="w")
        protocol_combo = ttk.Combobox(
            frame,
            textvariable=self.default_protocol,
            values=["https", "http"],
            state="readonly",
            width=10,
        )
        protocol_combo.grid(row=0, column=1, padx=6, pady=4, sticky="w")

        ttk.Label(frame, text="WP path template").grid(row=1, column=0, padx=6, pady=4, sticky="w")
        ttk.Entry(frame, textvariable=self.default_wp_path_template).grid(row=1, column=1, padx=6, pady=4, sticky="ew")

        ttk.Label(frame, text="WP-CLI command").grid(row=2, column=0, padx=6, pady=4, sticky="w")
        ttk.Entry(frame, textvariable=self.default_wp_cli).grid(row=2, column=1, padx=6, pady=4, sticky="ew")

        ttk.Label(frame, text="Shared remote dir").grid(row=3, column=0, padx=6, pady=4, sticky="w")
        ttk.Entry(frame, textvariable=self.shared_remote_dir).grid(row=3, column=1, padx=6, pady=4, sticky="ew")

    def _build_sites_frame(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="2) Chọn Domain")
        frame.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)

        self.site_listbox = tk.Listbox(frame, selectmode=tk.MULTIPLE, exportselection=False, height=18)
        self.site_listbox.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)

        button_row = ttk.Frame(frame)
        button_row.grid(row=1, column=0, sticky="ew", padx=6, pady=(0, 6))
        ttk.Button(button_row, text="Chọn tất cả", command=self.select_all_sites).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(button_row, text="Bỏ chọn", command=self.clear_sites_selection).pack(side=tk.LEFT)

    def _build_run_frame(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Thao tác")
        frame.grid(row=1, column=0, sticky="ew")

        ttk.Checkbutton(
            frame,
            text="Skip plugin install (chỉ khi đã cài sẵn plugin)",
            variable=self.skip_plugin_install,
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=8, pady=(6, 2))
        ttk.Checkbutton(
            frame,
            text="No preflight (advanced, không khuyến nghị)",
            variable=self.no_preflight,
        ).grid(row=1, column=0, columnspan=3, sticky="w", padx=8, pady=(0, 8))

        doctor_button = ttk.Button(frame, text="Kiểm tra (Doctor)", command=self.run_doctor)
        dry_run_button = ttk.Button(frame, text="Test an toàn (Dry-run)", command=self.run_dry_run)
        clone_button = ttk.Button(frame, text="Clone thật", command=self.run_clone)
        stop_button = ttk.Button(frame, text="Dừng", command=self.stop_running)
        clear_button = ttk.Button(frame, text="Xóa log", command=self.clear_log)

        doctor_button.grid(row=2, column=0, padx=8, pady=(0, 8), sticky="ew")
        dry_run_button.grid(row=2, column=1, padx=8, pady=(0, 8), sticky="ew")
        clone_button.grid(row=2, column=2, padx=8, pady=(0, 8), sticky="ew")
        stop_button.grid(row=3, column=0, padx=8, pady=(0, 8), sticky="ew")
        clear_button.grid(row=3, column=1, padx=8, pady=(0, 8), sticky="ew")

        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)
        frame.columnconfigure(2, weight=1)
        self.run_buttons = [doctor_button, dry_run_button, clone_button]
        self.stop_button = stop_button
        self.stop_button.configure(state=tk.DISABLED)

    def browse_config(self) -> None:
        filename = filedialog.askopenfilename(
            title="Chọn file config JSON",
            filetypes=[("JSON", "*.json"), ("All files", "*.*")],
        )
        if filename:
            self.config_path.set(filename)

    def browse_ssh_key(self) -> None:
        filename = filedialog.askopenfilename(title="Chọn SSH private key")
        if filename:
            self.ssh_key.set(filename)

    def browse_wpress(self) -> None:
        filename = filedialog.askopenfilename(
            title="Chọn file .wpress",
            filetypes=[("Wpress backup", "*.wpress"), ("All files", "*.*")],
        )
        if filename:
            self.source_wpress.set(filename)

    def browse_extension_zip(self) -> None:
        filename = filedialog.askopenfilename(
            title="Chọn extension zip",
            filetypes=[("Zip file", "*.zip"), ("All files", "*.*")],
        )
        if filename:
            self.extension_zip.set(filename)

    def load_config(self, *, show_success: bool) -> None:
        path = Path(self.config_path.get()).expanduser()
        if not path.exists():
            messagebox.showerror("Không tìm thấy config", f"Không thấy file:\n{path}")
            return

        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Config lỗi", f"Không đọc được JSON:\n{exc}")
            return

        self.config_data = data
        ssh = data.get("ssh", {})
        source = data.get("source", {})
        defaults = data.get("defaults", {})
        remote = data.get("remote", {})

        self.ssh_host.set(str(ssh.get("host", "")))
        self.ssh_port.set(str(ssh.get("port", "")))
        self.ssh_user.set(str(ssh.get("user", "")))
        self.ssh_key.set(str(ssh.get("identity_file", "")))

        self.source_wpress.set(str(source.get("wpress", "")))
        self.source_url.set(str(source.get("source_url", "")))
        self.ai1wm_package.set(str(source.get("ai1wm_plugin_package", "")))
        self.extension_zip.set(str(source.get("extension_zip", "")))

        self.default_protocol.set(str(defaults.get("protocol", "https")))
        self.default_wp_path_template.set(str(defaults.get("wp_path_template", "domains/{domain}/public_html")))
        self.default_wp_cli.set(str(defaults.get("wp_cli", "wp")))
        self.shared_remote_dir.set(str(remote.get("shared_remote_dir", "tmp/ai1wm-cloner")))

        self.refresh_sites()
        self.status_text.set("Đã load config.")
        if show_success:
            messagebox.showinfo("Thành công", "Đã nạp config.")

    def parse_ssh_command_from_input(self) -> bool:
        raw = self.ssh_command.get().strip()
        if not raw:
            messagebox.showwarning("Thiếu SSH command", "Dán dòng SSH từ Hostinger trước, ví dụ: ssh -p 65002 user@host")
            return False
        try:
            parsed = self._parse_ssh_command(raw)
        except ValueError as exc:
            messagebox.showerror("Không parse được SSH command", str(exc))
            return False

        if parsed.get("host"):
            self.ssh_host.set(parsed["host"])
        if parsed.get("port"):
            self.ssh_port.set(str(parsed["port"]))
        if parsed.get("user"):
            self.ssh_user.set(parsed["user"])
        if parsed.get("identity_file"):
            self.ssh_key.set(parsed["identity_file"])
        elif not self.ssh_key.get().strip():
            detected = self._detect_local_ssh_key()
            if detected:
                self.ssh_key.set(detected)

        self.status_text.set("Đã parse SSH command.")
        self._append_log("[QuickSetup] Đã parse SSH command và tự điền Host/Port/User.\n")
        return True

    def auto_fill_local(self) -> None:
        self._auto_fill_local_fields()
        self.status_text.set("Đã tự điền dữ liệu local.")

    def one_click_auto_setup(self) -> None:
        if self.ssh_command.get().strip():
            if not self.parse_ssh_command_from_input():
                return
        self._auto_fill_local_fields()
        self.auto_discover_sites()

    def auto_discover_sites(self) -> None:
        if self.current_process is not None or self.background_task_running:
            messagebox.showwarning("Đang bận", "Đang có tác vụ chạy, vui lòng đợi hoàn tất.")
            return

        host = self.ssh_host.get().strip()
        port = self.ssh_port.get().strip()
        user = self.ssh_user.get().strip()
        if not host or not port or not user:
            messagebox.showerror("Thiếu SSH", "Cần đủ Host/Port/User trước khi Auto Discover Sites.")
            return

        self.background_task_running = True
        self._set_running_state(True, allow_stop=False)
        self.status_text.set("Đang tự động quét website WordPress trên Hostinger...")
        self._append_log("[QuickSetup] Bắt đầu quét domain WordPress trên server...\n")

        thread = threading.Thread(target=self._auto_discover_sites_thread, daemon=True)
        thread.start()

    def _auto_discover_sites_thread(self) -> None:
        try:
            sites = self._discover_sites_via_ssh()
            self.log_queue.put(("discover_done", {"ok": True, "sites": sites}))
        except Exception as exc:  # noqa: BLE001
            self.log_queue.put(("discover_done", {"ok": False, "error": str(exc)}))

    def _parse_ssh_command(self, raw: str) -> dict[str, str]:
        try:
            tokens = shlex.split(raw)
        except ValueError as exc:
            raise ValueError(f"SSH command không hợp lệ: {exc}") from exc
        if not tokens or tokens[0] != "ssh":
            raise ValueError("SSH command phải bắt đầu bằng 'ssh'.")

        host = ""
        user = ""
        port = ""
        identity_file = ""
        pending_user = ""

        i = 1
        while i < len(tokens):
            token = tokens[i]

            if token in {"-p", "-i", "-l", "-o"}:
                if i + 1 >= len(tokens):
                    break
                val = tokens[i + 1]
                if token == "-p":
                    port = val
                elif token == "-i":
                    identity_file = val
                elif token == "-l":
                    pending_user = val
                i += 2
                continue

            if token.startswith("-p") and len(token) > 2:
                port = token[2:]
                i += 1
                continue
            if token.startswith("-i") and len(token) > 2:
                identity_file = token[2:]
                i += 1
                continue

            if not token.startswith("-"):
                if "@" in token:
                    user, host = token.split("@", 1)
                else:
                    host = token
                i += 1
                continue

            i += 1

        if not user and pending_user:
            user = pending_user

        if not host:
            raise ValueError("Không tìm thấy host trong SSH command.")
        if not user:
            raise ValueError("Không tìm thấy user trong SSH command.")
        if not port:
            port = "22"

        return {
            "host": host.strip(),
            "user": user.strip(),
            "port": port.strip(),
            "identity_file": identity_file.strip(),
        }

    def _auto_fill_local_fields(self) -> None:
        if not self.ai1wm_package.get().strip():
            self.ai1wm_package.set(DEFAULT_AI1WM_PLUGIN_PACKAGE)
        if not self.default_protocol.get().strip():
            self.default_protocol.set("https")
        if not self.default_wp_path_template.get().strip():
            self.default_wp_path_template.set("domains/{domain}/public_html")
        if not self.default_wp_cli.get().strip():
            self.default_wp_cli.set("wp")
        if not self.shared_remote_dir.get().strip():
            self.shared_remote_dir.set("tmp/ai1wm-cloner")

        key = self._detect_local_ssh_key()
        if key and not self.ssh_key.get().strip():
            self.ssh_key.set(key)
            self._append_log(f"[QuickSetup] Tự chọn SSH key: {key}\n")

        latest_wpress = self._find_latest_wpress()
        if latest_wpress and not self.source_wpress.get().strip():
            self.source_wpress.set(str(latest_wpress))
            self._append_log(f"[QuickSetup] Tự chọn backup .wpress mới nhất: {latest_wpress}\n")

        if not self.source_url.get().strip():
            guess = self._guess_source_url_from_wpress_name(self.source_wpress.get().strip())
            if guess:
                self.source_url.set(guess)
                self._append_log(f"[QuickSetup] Dự đoán source URL từ tên backup: {guess}\n")

    def _detect_local_ssh_key(self) -> str:
        for raw in COMMON_SSH_KEYS:
            path = Path(raw).expanduser()
            if path.exists():
                return str(path)
        return ""

    def _find_latest_wpress(self) -> Path | None:
        candidates: list[Path] = []
        downloads_dir = Path.home() / "Downloads"
        if downloads_dir.exists():
            candidates.extend(downloads_dir.glob("*.wpress"))
        if candidates:
            return max(candidates, key=lambda p: p.stat().st_mtime)
        return None

    def _guess_source_url_from_wpress_name(self, wpress_path: str) -> str:
        if not wpress_path:
            return ""
        name = Path(wpress_path).name
        if not name.endswith(".wpress"):
            return ""
        stem = name[: -len(".wpress")]
        parts = stem.split("-")
        date_idx = -1
        for idx, part in enumerate(parts):
            if re.fullmatch(r"20\d{6}|\d{8}", part):
                date_idx = idx
                break
        if date_idx <= 0:
            return ""
        domain_hint = "-".join(parts[:date_idx]).strip("-")
        if not domain_hint:
            return ""
        domain = domain_hint.replace("-", ".")
        if "." not in domain:
            return ""
        return f"https://{domain}"

    def _discover_sites_via_ssh(self) -> list[dict]:
        host = self.ssh_host.get().strip()
        port = self.ssh_port.get().strip()
        user = self.ssh_user.get().strip()
        key = self.ssh_key.get().strip()

        cmd = [
            "ssh",
            "-p",
            port,
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-o",
            "ServerAliveInterval=30",
        ]
        if key:
            key_path = str(Path(key).expanduser())
            cmd.extend(["-i", key_path])
        cmd.append(f"{user}@{host}")
        cmd.extend(["bash", "-s", "--"])

        script = r"""#!/usr/bin/env bash
set -euo pipefail
shopt -s nullglob

found=0
for wp_path in "$HOME"/domains/*/public_html; do
  if [ -f "$wp_path/wp-config.php" ]; then
    found=1
    domain="$(basename "$(dirname "$wp_path")")"
    home_url=""
    if command -v wp >/dev/null 2>&1; then
      home_url="$(SERVER_NAME="$domain" HTTP_HOST="$domain" REQUEST_METHOD="GET" REQUEST_URI="/" REQUEST_SCHEME="https" HTTPS="on" wp --path="$wp_path" option get home 2>/dev/null || true)"
    fi
    printf 'SITE::%s::%s::%s\n' "$domain" "$wp_path" "$home_url"
  fi
done

if [ "$found" -eq 0 ]; then
  printf 'WARN::No WordPress sites found under %s/domains/*/public_html\n' "$HOME"
fi
"""
        completed = subprocess.run(
            cmd,
            input=script,
            text=True,
            capture_output=True,
            check=False,
        )
        if completed.returncode != 0:
            stderr = (completed.stderr or "").strip()
            stdout = (completed.stdout or "").strip()
            raise RuntimeError(stderr or stdout or f"SSH thất bại với code {completed.returncode}")

        default_protocol = self.default_protocol.get().strip() or "https"
        discovered: list[dict] = []
        for raw_line in (completed.stdout or "").splitlines():
            line = raw_line.strip()
            if line.startswith("WARN::"):
                self.log_queue.put(("line", f"[QuickSetup] {line[6:]}\n"))
                continue
            if not line.startswith("SITE::"):
                continue
            parts = line.split("::", 3)
            if len(parts) != 4:
                continue
            _, domain, wp_path, home_url = parts
            home_url = home_url.strip()
            target_url = home_url if home_url.startswith("http://") or home_url.startswith("https://") else f"{default_protocol}://{domain}"

            wp_path = wp_path.strip()
            home_prefix = f"/home/{user}/"
            if wp_path.startswith(home_prefix):
                wp_path = wp_path[len(home_prefix) :]

            discovered.append(
                {
                    "domain": domain.strip(),
                    "wp_path": wp_path,
                    "target_url": target_url,
                }
            )

        discovered.sort(key=lambda item: item["domain"])
        return discovered

    def _apply_discovered_sites(self, sites: list[dict]) -> None:
        data = self.build_config_from_form()
        data["sites"] = sites
        self.config_data = data
        self.refresh_sites()

    def refresh_sites(self) -> None:
        self.site_listbox.delete(0, tk.END)
        sites = self.config_data.get("sites", [])
        for site in sites:
            domain = site.get("domain", "(no-domain)")
            target = site.get("target_url", "")
            self.site_listbox.insert(tk.END, f"{domain}    {target}".strip())
        if sites:
            self.select_all_sites()

    def select_all_sites(self) -> None:
        if self.site_listbox.size() > 0:
            self.site_listbox.select_set(0, tk.END)

    def clear_sites_selection(self) -> None:
        self.site_listbox.select_clear(0, tk.END)

    def build_config_from_form(self) -> dict:
        data = dict(self.config_data) if self.config_data else {}
        data["ssh"] = {
            "host": self.ssh_host.get().strip(),
            "port": int(self.ssh_port.get().strip()) if self.ssh_port.get().strip() else "",
            "user": self.ssh_user.get().strip(),
            "identity_file": self.ssh_key.get().strip(),
        }
        data["source"] = {
            "wpress": self.source_wpress.get().strip(),
            "source_url": self.source_url.get().strip(),
            "ai1wm_plugin_package": self.ai1wm_package.get().strip(),
            "extension_zip": self.extension_zip.get().strip(),
        }
        data["defaults"] = {
            "protocol": self.default_protocol.get().strip() or "https",
            "wp_path_template": self.default_wp_path_template.get().strip() or "domains/{domain}/public_html",
            "wp_cli": self.default_wp_cli.get().strip() or "wp",
        }
        data["remote"] = {
            "shared_remote_dir": self.shared_remote_dir.get().strip() or "tmp/ai1wm-cloner",
        }
        if "sites" not in data:
            data["sites"] = []
        return data

    def save_config(self) -> None:
        path = Path(self.config_path.get()).expanduser()
        try:
            data = self.build_config_from_form()
        except ValueError:
            messagebox.showerror("Port lỗi", "SSH port phải là số nguyên.")
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Lỗi ghi config", str(exc))
            return
        self.config_data = data
        self.status_text.set(f"Đã lưu config: {path}")
        messagebox.showinfo("Đã lưu", f"Đã lưu config:\n{path}")

    def _get_selected_domains(self) -> list[str]:
        selected = list(self.site_listbox.curselection())
        sites = self.config_data.get("sites", [])
        if not sites:
            return []
        if not selected:
            return [site.get("domain", "") for site in sites if site.get("domain")]
        result = []
        for i in selected:
            if 0 <= i < len(sites):
                domain = sites[i].get("domain", "")
                if domain:
                    result.append(domain)
        return result

    def run_doctor(self) -> None:
        self._start_command(action="doctor")

    def run_dry_run(self) -> None:
        self._start_command(action="dry-run")

    def run_clone(self) -> None:
        selected_domains = self._get_selected_domains()
        domains_msg = ", ".join(selected_domains) if selected_domains else "(none)"
        confirm = messagebox.askyesno(
            "Xác nhận clone thật",
            "Lệnh này sẽ restore đè dữ liệu site đích.\n\n"
            f"Domain sẽ chạy: {domains_msg}\n\n"
            "Bạn chắc chắn muốn tiếp tục?",
        )
        if not confirm:
            return
        self._start_command(action="clone")

    def _start_command(self, *, action: str) -> None:
        if self.current_process is not None or self.background_task_running:
            messagebox.showwarning("Đang chạy", "Một tiến trình đang chạy, hãy đợi hoặc bấm Dừng.")
            return

        if not CLONE_SCRIPT_PATH.exists():
            messagebox.showerror("Thiếu file", f"Không thấy file clone script:\n{CLONE_SCRIPT_PATH}")
            return

        try:
            current_data = self.build_config_from_form()
        except ValueError:
            messagebox.showerror("Port lỗi", "SSH port phải là số nguyên.")
            return

        selected_domains = self._get_selected_domains()
        if not selected_domains:
            messagebox.showerror("Thiếu domain", "Config chưa có domain nào trong danh sách sites.")
            return

        temp_config = tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False, encoding="utf-8")
        temp_config_path = Path(temp_config.name)
        temp_config.write(json.dumps(current_data, indent=2, ensure_ascii=False))
        temp_config.write("\n")
        temp_config.close()

        cmd = [sys.executable, str(CLONE_SCRIPT_PATH), "--config", str(temp_config_path)]
        for domain in selected_domains:
            cmd.extend(["--only", domain])

        if self.skip_plugin_install.get():
            cmd.append("--skip-plugin-install")
        if self.no_preflight.get():
            cmd.append("--no-preflight")

        if action == "doctor":
            cmd.append("--doctor")
        elif action == "dry-run":
            cmd.append("--dry-run")
        elif action == "clone":
            cmd.append("--yes")
        else:
            messagebox.showerror("Lỗi nội bộ", f"Unknown action: {action}")
            return

        self._append_log(f"\n$ {' '.join(cmd)}\n")
        self.status_text.set(f"Đang chạy: {action}")
        self._set_running_state(True, allow_stop=True)

        thread = threading.Thread(
            target=self._run_process_thread,
            args=(cmd, temp_config_path),
            daemon=True,
        )
        thread.start()

    def _run_process_thread(self, cmd: list[str], temp_config_path: Path) -> None:
        try:
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
        except Exception as exc:  # noqa: BLE001
            self.log_queue.put(("line", f"Không thể chạy lệnh: {exc}\n"))
            self.log_queue.put(("done", "failed"))
            try:
                temp_config_path.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
            return

        self.current_process = process
        try:
            assert process.stdout is not None
            for line in process.stdout:
                self.log_queue.put(("line", line))
            process.wait()
            result = "ok" if process.returncode == 0 else f"failed:{process.returncode}"
            self.log_queue.put(("done", result))
        finally:
            try:
                temp_config_path.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass

    def stop_running(self) -> None:
        process = self.current_process
        if process is None:
            return
        try:
            process.terminate()
            self._append_log("\n[UI] Đã gửi tín hiệu dừng tiến trình.\n")
            self.status_text.set("Đang dừng tiến trình...")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Lỗi dừng", str(exc))

    def _poll_log_queue(self) -> None:
        while True:
            try:
                event, payload = self.log_queue.get_nowait()
            except queue.Empty:
                break

            if event == "line":
                self._append_log(str(payload))
            elif event == "discover_done":
                self.background_task_running = False
                self._set_running_state(False, allow_stop=False)
                result = payload if isinstance(payload, dict) else {"ok": False, "error": "Unknown error"}
                if result.get("ok"):
                    sites = result.get("sites", [])
                    self._apply_discovered_sites(sites)
                    self.status_text.set(f"Auto discover hoàn tất ({len(sites)} sites).")
                    self._append_log(f"[QuickSetup] Tìm thấy {len(sites)} website WordPress.\n")
                else:
                    self.status_text.set("Auto discover lỗi.")
                    self._append_log(f"[QuickSetup] Lỗi auto discover: {result.get('error', 'Unknown')}\n")
            elif event == "done":
                self.current_process = None
                self._set_running_state(False, allow_stop=False)
                if payload == "ok":
                    self.status_text.set("Hoàn tất.")
                    self._append_log("\n[UI] Hoàn tất.\n")
                else:
                    self.status_text.set(f"Kết thúc với lỗi: {payload}")
                    self._append_log(f"\n[UI] Kết thúc với lỗi: {payload}\n")

        self.root.after(120, self._poll_log_queue)

    def _set_running_state(self, running: bool, *, allow_stop: bool) -> None:
        for btn in self.run_buttons:
            btn.configure(state=tk.DISABLED if running else tk.NORMAL)
        for btn in self.quick_buttons:
            btn.configure(state=tk.DISABLED if running else tk.NORMAL)
        self.stop_button.configure(state=tk.NORMAL if running and allow_stop else tk.DISABLED)

    def _append_log(self, text: str) -> None:
        self.log_widget.configure(state=tk.NORMAL)
        self.log_widget.insert(tk.END, text)
        self.log_widget.see(tk.END)
        self.log_widget.configure(state=tk.DISABLED)

    def clear_log(self) -> None:
        self.log_widget.configure(state=tk.NORMAL)
        self.log_widget.delete("1.0", tk.END)
        self.log_widget.configure(state=tk.DISABLED)


def main() -> int:
    root = tk.Tk()
    CloneGuiApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
