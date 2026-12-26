"""The window, the Allow prompt and the always-on-top indicator (tkinter).

tkinter runs on the main thread and the agent runs on an asyncio thread. They talk only
through `_post` (to the window) and `_run` (to the agent).
"""

import asyncio
import logging
import queue
import shutil
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from app import device_manager, hotkey
from app.agent import Agent
from app.authentication import Api, ApiError
from app.config import Settings, data_dir, normalize_server_url
from app.consent_manager import LocalGrants
from app.screen_capture import ScreenCapture
from app.tray import Tray
from app.webrtc_client import new_event_loop
from app.windows_api import SendInput, list_monitors, virtual_desktop, watch_physical_mouse

log = logging.getLogger(__name__)

NAVY, BLUE, RED, GREY = "#0b1f44", "#003a99", "#c62828", "#5b6472"
PERMISSIONS = (("viewing", "See my screen"), ("recording", "Record it"), ("remote_control", "Control mouse and keyboard"))


class App:
    def __init__(self, minimized: bool = False):
        self.settings = Settings.load()
        self.agent: Agent | None = None
        self.viewers: list[dict] = []
        self._queue: queue.SimpleQueue = queue.SimpleQueue()
        self._loop = new_event_loop()
        threading.Thread(target=self._loop.run_forever, daemon=True).start()

        self.root = tk.Tk()
        self.root.title("Remote Desktop")
        self.root.minsize(520, 420)
        self.root.protocol("WM_DELETE_WINDOW", self.root.withdraw)  # closing keeps it in the tray
        self.body = ttk.Frame(self.root, padding=16)
        self.body.pack(fill="both", expand=True)
        self.indicator: tk.Toplevel | None = None
        self.tray = Tray(lambda: self._post(self.show), lambda: self._post(self.stop), lambda: self._post(self.quit))
        self.tray.start()
        hotkey.listen(self._emergency)
        watch_physical_mouse(self._local_mouse)

        credentials = device_manager.load_credentials(self.settings.server_url) if self.settings.server_url else None
        if credentials:
            self._start_agent(credentials)
        else:
            self._login_screen()
            minimized = False
        if minimized:
            self.root.withdraw()
        self._pump()

    # ---- called straight from the hook threads -----------------------------

    def _emergency(self) -> None:
        if self.agent:
            self.agent.halt()  # at once, without waiting for any queue
        self._post(self.stop)

    def _local_mouse(self) -> None:
        if self.agent and self.agent.gate.control_enabled:
            self.agent.local_input()

    # ---- threading ---------------------------------------------------------

    def _post(self, function, *args) -> None:
        self._queue.put((function, args))

    def _run(self, coroutine, done=None, failed=None) -> None:
        future = asyncio.run_coroutine_threadsafe(coroutine, self._loop)

        def finished(result):
            error = result.exception() if not result.cancelled() else None
            if error:
                log.warning("%s", error)
                self._post(failed or self._show_error, str(error))
            elif done:
                self._post(done, result.result())

        future.add_done_callback(finished)

    def _pump(self) -> None:
        while not self._queue.empty():
            function, args = self._queue.get()
            try:
                function(*args)
            except Exception:
                log.exception("Window update failed")
        self.root.after(100, self._pump)

    def _show_error(self, text: str) -> None:
        messagebox.showerror("Remote Desktop", text, parent=self.root)

    def show(self) -> None:
        self.root.deiconify()
        self.root.lift()

    # ---- first run ---------------------------------------------------------

    def _clear(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()

    def _login_screen(self) -> None:
        self._clear()
        ttk.Label(self.body, text="Register this laptop", font=("Segoe UI", 15, "bold"), foreground=NAVY).pack(anchor="w")
        ttk.Label(
            self.body,
            text="Sign in with your own account. Your password is used once and not saved.",
            foreground=GREY,
        ).pack(anchor="w", pady=(2, 12))
        fields = {}
        for key, label, default, show in (
            ("server", "Server address", self.settings.server_url or "http://localhost:8100", ""),
            ("email", "Email", "", ""),
            ("password", "Password", "", "•"),
            ("name", "Name for this laptop", device_manager.device_name(), ""),
        ):
            ttk.Label(self.body, text=label).pack(anchor="w")
            entry = ttk.Entry(self.body, show=show, width=52)
            entry.insert(0, default)
            entry.pack(anchor="w", pady=(0, 8))
            fields[key] = entry

        def submit():
            try:
                server = normalize_server_url(fields["server"].get())
            except ValueError as error:
                self._show_error(str(error))
                return
            api = Api(server)
            button.state(["disabled"])

            def done(credentials):
                self.settings.server_url = server
                self.settings.save()
                device_manager.save_credentials(server, *credentials)
                self._start_agent(credentials)

            def failed(text):
                button.state(["!disabled"])
                self._show_error(text)

            self._run(
                api.register_device(
                    fields["email"].get().strip(),
                    fields["password"].get(),
                    fields["name"].get().strip() or device_manager.device_name(),
                    device_manager.operating_system(),
                ),
                done,
                failed,
            )

        button = ttk.Button(self.body, text="Register", command=submit)
        button.pack(anchor="w", pady=8)

    # ---- main window -------------------------------------------------------

    def _start_agent(self, credentials: tuple[str, str]) -> None:
        self.agent = Agent(
            Api(self.settings.server_url, credentials),
            self.settings,
            self,
            capture_factory=ScreenCapture,
            injector=SendInput(),
            monitors=list_monitors,
            desktop=virtual_desktop,
            grants=LocalGrants(data_dir() / "permissions.json"),
        )
        self._main_screen()
        asyncio.run_coroutine_threadsafe(self.agent.run(), self._loop)
        self.refresh_viewers()

    def _main_screen(self) -> None:
        self._clear()
        self.status = ttk.Label(self.body, font=("Segoe UI", 13, "bold"), foreground=NAVY)
        self.status.pack(anchor="w")
        self.stop_button = tk.Button(
            self.body, text=f"STOP SHARING  ({hotkey.TEXT})", bg=RED, fg="white",
            font=("Segoe UI", 11, "bold"), padx=16, pady=8, command=self.stop,
        )  # fmt: skip
        self.stop_button.pack(anchor="w", pady=8)

        pairing = ttk.LabelFrame(self.body, text="Let someone new ask for access", padding=10)
        pairing.pack(fill="x", pady=4)
        ttk.Button(pairing, text="Show a pairing code", command=self.new_code).pack(side="left")
        self.code = tk.Entry(pairing, font=("Consolas", 16), width=11, justify="center", relief="flat")
        self.code.pack(side="left", padx=12)

        people = ttk.LabelFrame(self.body, text="People and what they may do", padding=10)
        people.pack(fill="x", pady=4)
        self.people = ttk.Frame(people)
        self.people.pack(fill="x")
        ttk.Button(people, text="Refresh", command=self.refresh_viewers).pack(anchor="e")

        screen = ttk.LabelFrame(self.body, text="Screen", padding=10)
        screen.pack(fill="x", pady=4)
        monitors = list_monitors()
        self.monitor_box = ttk.Combobox(screen, state="readonly", width=36, values=[m.name for m in monitors])
        current = next((i for i, m in enumerate(monitors) if m.index == self.settings.monitor), 0)
        self.monitor_box.current(current)
        self.monitor_box.pack(anchor="w")
        self.monitor_box.bind("<<ComboboxSelected>>", lambda _: self.choose_monitor(monitors))
        self.extra_monitors = {}
        if len(monitors) > 1:
            ttk.Label(screen, text="The viewer may also switch to:").pack(anchor="w", pady=(6, 0))
            for monitor in monitors:
                value = tk.BooleanVar(value=monitor.index in self.settings.shared_monitors)
                ttk.Checkbutton(screen, text=monitor.name, variable=value, command=self.save_shared).pack(anchor="w")
                self.extra_monitors[monitor.index] = value

        self.startup = tk.BooleanVar(value=device_manager.starts_with_windows())
        ttk.Checkbutton(
            self.body, text="Start with Windows (in the tray)", variable=self.startup, command=self.toggle_startup
        ).pack(anchor="w", pady=(8, 2))
        ttk.Button(self.body, text="Uninstall from this laptop", command=self.uninstall).pack(anchor="w")
        self.changed_now()

    def _blocked_by_remote_control(self) -> bool:
        """The remote controller must not be able to give themselves more access."""
        if self.agent and self.agent.gate.remote_input_recently():
            messagebox.showwarning(
                "Remote Desktop",
                "Not allowed while someone is controlling this laptop. Press Stop first.",
                parent=self.root,
            )
            return True
        return False

    def new_code(self) -> None:
        if self._blocked_by_remote_control():
            return

        def done(result):
            self.code.delete(0, "end")
            self.code.insert(0, result["code"])

        self._run(self.agent.api.pairing_code(), done)

    def refresh_viewers(self) -> None:
        def done(viewers):
            self.viewers = viewers
            self._draw_viewers()

        self._run(self.agent.api.viewers(), done, lambda text: log.warning("%s", text))

    def _draw_viewers(self) -> None:
        for child in self.people.winfo_children():
            child.destroy()
        shown = [v for v in self.viewers if v["approval_status"] in ("pending", "approved")]
        if not shown:
            ttk.Label(self.people, text="Nobody yet.", foreground=GREY).pack(anchor="w")
        for viewer in shown:
            waiting = viewer["approval_status"] == "pending"
            title = f"{viewer['username']} ({viewer['email']})" + ("  - asking for access" if waiting else "")
            ttk.Label(self.people, text=title, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(6, 0))
            row = ttk.Frame(self.people)
            row.pack(anchor="w")
            for name, label in PERMISSIONS:
                # Ticked only if both this laptop and the server agree.
                ticked = viewer[f"{name}_permission"] and name in self.agent.grants.get(viewer["email"])
                value = tk.BooleanVar(value=ticked)
                box = ttk.Checkbutton(
                    row, text=label, variable=value,
                    command=lambda v=viewer, n=name, b=value: self.set_permission(v, n, b),
                )  # fmt: skip
                if name != "viewing" and "viewing" not in self.agent.grants.get(viewer["email"]):
                    box.state(["disabled"])
                box.pack(side="left", padx=(0, 10))
            ttk.Button(
                row,
                text="Reject" if waiting else "Remove",
                command=lambda v=viewer, w=waiting: self.remove_viewer(v, w),
            ).pack(side="left")

    def set_permission(self, viewer: dict, name: str, value: tk.BooleanVar) -> None:
        granted = value.get()
        if granted and self._blocked_by_remote_control():
            value.set(False)
            return
        self.agent.grants.set(viewer["email"], name, granted)
        if not granted:
            self.agent.refresh_ceiling()
        self._run(self.agent.api.set_permission(viewer["id"], name, granted), lambda _: self.refresh_viewers())

    def remove_viewer(self, viewer: dict, waiting: bool) -> None:
        self.agent.grants.set(viewer["email"], "viewing", False)
        self.agent.refresh_ceiling()
        call = self.agent.api.reject_viewer if waiting else self.agent.api.revoke_viewer
        self._run(call(viewer["id"]), lambda _: self.refresh_viewers())

    def choose_monitor(self, monitors) -> None:
        if self._blocked_by_remote_control():
            current = next((i for i, m in enumerate(monitors) if m.index == self.settings.monitor), 0)
            self.monitor_box.current(current)
            return
        index = monitors[self.monitor_box.current()].index
        self._run(self.agent.switch_monitor(index), lambda _: self.settings.save())

    def save_shared(self) -> None:
        if self._blocked_by_remote_control():
            return
        self.settings.shared_monitors = [i for i, v in self.extra_monitors.items() if v.get()]
        self.settings.save()

    def toggle_startup(self) -> None:
        if self._blocked_by_remote_control():
            self.startup.set(not self.startup.get())
            return
        device_manager.set_start_with_windows(self.startup.get())

    def stop(self) -> None:
        if self.agent:
            self.agent.halt()
            self._run(self.agent.stop_sharing())

    def uninstall(self) -> None:
        if self._blocked_by_remote_control() or not messagebox.askyesno(
            "Uninstall", "Remove this laptop from the account and delete the app's data?", parent=self.root
        ):
            return

        async def remove():
            await self.agent.shutdown()
            try:
                await self.agent.api.remove_device()
            except ApiError as error:
                log.warning("Could not remove the device on the server: %s", error)

        def done(_):
            device_manager.set_start_with_windows(False)
            device_manager.delete_credentials(self.settings.server_url)
            logging.shutdown()
            shutil.rmtree(data_dir(), ignore_errors=True)
            messagebox.showinfo("Uninstall", "Done. You can now delete the program file.", parent=self.root)
            self._close()

        self._run(remove(), done)

    # ---- called by the agent (from its thread) -------------------------------

    async def ask_consent(self, viewer: dict, seconds: float) -> bool:
        loop = asyncio.get_running_loop()
        answer: asyncio.Future[bool] = loop.create_future()

        def settle(value: bool) -> None:
            if not answer.done():
                answer.set_result(value)

        holder: list = []
        self._post(self._consent_window, viewer, seconds, lambda v: loop.call_soon_threadsafe(settle, v), holder)
        try:
            return await asyncio.wait_for(answer, seconds)
        except TimeoutError:
            return False
        finally:
            self._post(lambda: holder and holder[0].destroy())

    def _consent_window(self, viewer: dict, seconds: float, answer, holder: list) -> None:
        window = tk.Toplevel(self.root)
        holder.append(window)
        window.title("Allow remote access?")
        window.attributes("-topmost", True)
        window.resizable(False, False)
        frame = ttk.Frame(window, padding=20)
        frame.pack()
        ttk.Label(
            frame,
            text=f"{viewer.get('username', 'Someone')} wants to see your screen",
            font=("Segoe UI", 14, "bold"),
            foreground=NAVY,
        ).pack()
        ttk.Label(frame, text=viewer.get("email", ""), foreground=GREY).pack()
        labels = dict(PERMISSIONS)
        may = [labels[name].lower().replace("my", "your") for name in viewer.get("may", []) if name in labels]
        ttk.Label(
            frame,
            text="Allow only if you know this person and expect them.\n"
            + ("They will be able to: " + ", ".join(may) + "." if may else "You have not ticked anything for them."),
            justify="center",
            wraplength=360,
        ).pack(pady=10)
        buttons = ttk.Frame(frame)
        buttons.pack()
        reject = ttk.Button(buttons, text="Reject", command=lambda: answer(False))
        reject.pack(side="left", padx=8)
        ttk.Button(buttons, text="Allow", command=lambda: answer(True)).pack(side="left", padx=8)
        window.protocol("WM_DELETE_WINDOW", lambda: answer(False))
        window.bind("<Escape>", lambda _: answer(False))
        reject.focus_set()  # a stray Enter or Space rejects
        window.bell()

    def changed(self) -> None:
        self._post(self.changed_now)

    def viewer_request(self, viewer: dict) -> None:
        def show():
            self.refresh_viewers()
            self.show()

        self._post(show)

    def changed_now(self) -> None:
        if not self.agent or not hasattr(self, "status") or not self.status.winfo_exists():
            return
        gate = self.agent.gate
        active = gate.session_id is not None
        parts = [f"{gate.viewer_name} can see your screen"]
        if gate.control_enabled:
            parts.append("IS CONTROLLING IT")
        if gate.recording:
            parts.append("● RECORDING")
        text = " · ".join(parts) if active else self.agent.status
        self.status.config(text=text, foreground=RED if active else NAVY)
        self.stop_button.config(state="normal" if active else "disabled")
        self.tray.set_active(active, text)
        self._indicator(text if active else None)

    def _indicator(self, text: str | None) -> None:
        if text is None:
            if self.indicator:
                self.indicator.destroy()
                self.indicator = None
            return
        if self.indicator is None:
            window = tk.Toplevel(self.root)
            window.overrideredirect(True)
            window.attributes("-topmost", True)
            window.configure(bg=RED)
            label = tk.Label(window, bg=RED, fg="white", font=("Segoe UI", 10, "bold"), padx=12, pady=6)
            label.pack(side="left")
            tk.Button(window, text="STOP", font=("Segoe UI", 10, "bold"), fg=RED, command=self.stop).pack(
                side="left", padx=6, pady=4
            )
            window.label = label
            self.indicator = window
        self.indicator.label.config(text=text)
        self.indicator.update_idletasks()
        x = (self.indicator.winfo_screenwidth() - self.indicator.winfo_reqwidth()) // 2
        self.indicator.geometry(f"+{x}+0")
        self.indicator.lift()

    # ---- exit ----------------------------------------------------------------

    def quit(self) -> None:
        if self.agent:
            self._run(self.agent.shutdown(), lambda _: self._close(), lambda _: self._close())
        else:
            self._close()

    def _close(self) -> None:
        self.tray.stop()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()
