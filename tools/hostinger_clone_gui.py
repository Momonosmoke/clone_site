#!/usr/bin/env python3
"""Simple desktop UI for hostinger_clone.py."""

from __future__ import annotations

import json
import queue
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

        self.config_data: dict = {}
        self.current_process: subprocess.Popen[str] | None = None
        self.log_queue: queue.Queue[tuple[str, str]] = queue.Queue()
        self.run_buttons: list[ttk.Button] = []

        self._build_ui()
        self.load_config(show_success=False)
        self.root.after(120, self._poll_log_queue)

    def _build_ui(self) -> None:
        main = ttk.Frame(self.root, padding=10)
        main.pack(fill=tk.BOTH, expand=True)
        main.columnconfigure(0, weight=1)
        main.rowconfigure(2, weight=1)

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

        upper = ttk.Frame(main)
        upper.grid(row=1, column=0, sticky="nsew", pady=(0, 8))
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
        log_frame.grid(row=2, column=0, sticky="nsew")
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log_widget = scrolledtext.ScrolledText(log_frame, wrap=tk.WORD, height=16)
        self.log_widget.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        self.log_widget.configure(state=tk.DISABLED)

        status_bar = ttk.Label(main, textvariable=self.status_text, relief=tk.SUNKEN, anchor="w")
        status_bar.grid(row=3, column=0, sticky="ew", pady=(8, 0))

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
        sites = self.build_config_from_form().get("sites", [])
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
        if self.current_process is not None:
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
        self._set_running_state(True)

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
                self._append_log(payload)
            elif event == "done":
                self.current_process = None
                self._set_running_state(False)
                if payload == "ok":
                    self.status_text.set("Hoàn tất.")
                    self._append_log("\n[UI] Hoàn tất.\n")
                else:
                    self.status_text.set(f"Kết thúc với lỗi: {payload}")
                    self._append_log(f"\n[UI] Kết thúc với lỗi: {payload}\n")

        self.root.after(120, self._poll_log_queue)

    def _set_running_state(self, running: bool) -> None:
        for btn in self.run_buttons:
            btn.configure(state=tk.DISABLED if running else tk.NORMAL)
        self.stop_button.configure(state=tk.NORMAL if running else tk.DISABLED)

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
