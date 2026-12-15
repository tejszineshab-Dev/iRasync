import ctypes
import json
import os
import tkinter as tk
from tkinter import messagebox, ttk

try:
    import pygame
except ImportError:
    pygame = None

try:
    import irsdk as pyirsdk
except ImportError:
    pyirsdk = None

try:
    import pyvjoy
except ImportError:
    pyvjoy = None


def _configure_vjoy_interface():
    if pyvjoy is None:
        return

    sdk = pyvjoy._sdk
    architecture = os.path.basename(sdk.arch_folder)
    roots = (
        os.environ.get("ProgramFiles"),
        os.environ.get("ProgramFiles(x86)"),
    )
    installed_interface_found = False
    for root in roots:
        if not root:
            continue
        interface_path = os.path.join(root, "vJoy", architecture, "vJoyInterface.dll")
        if not os.path.isfile(interface_path):
            continue
        installed_interface_found = True
        interface = ctypes.CDLL(interface_path)
        if interface.DriverMatch():
            sdk._vj = interface
            return

    if not installed_interface_found:
        return

    raise RuntimeError(
        "The installed vJoy interface DLL does not match the driver. "
        "Repair or reinstall vJoy so its driver and interface versions match."
    )


APP_TITLE = "iRasync — MOZA iRacing Synchronizer"
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
POSITIONS = tuple(str(value) for value in range(1, 13))
OUTPUT_NAMES = ("tc_up", "tc_down", "abs_up", "abs_down")
KNOBS = {
    "TC": {
        "buttons_key": "tc_buttons",
        "targets_key": "tc_targets",
        "telemetry": "dcTractionControl",
        "up": "tc_up",
        "down": "tc_down",
    },
    "ABS": {
        "buttons_key": "abs_buttons",
        "targets_key": "abs_targets",
        "telemetry": "dcABS",
        "up": "abs_up",
        "down": "abs_down",
    },
}

COLORS = {
    "background": "#171a1f",
    "panel": "#20252c",
    "raised": "#282f38",
    "border": "#343c47",
    "text": "#e6e9ed",
    "muted": "#a3adb9",
    "green": "#63d297",
    "red": "#ff7777",
    "yellow": "#f0c674",
    "accent": "#72a7f8",
}


def default_config():
    return {
        "wheel_name_match": "MOZA",
        "vjoy_device_id": 1,
        "pulse_press_ms": 40,
        "pulse_delay_ms": 50,
        "test_pulse_ms": 250,
        "vjoy_outputs": {
            "tc_up": 1,
            "tc_down": 2,
            "abs_up": 3,
            "abs_down": 4,
        },
        "tc_buttons": {position: int(position) for position in POSITIONS},
        "abs_buttons": {position: int(position) for position in POSITIONS},
        "tc_targets": {position: int(position) for position in POSITIONS},
        "abs_targets": {position: int(position) for position in POSITIONS},
        "mappings_configured": False,
    }


def validate_config(config):
    """Return a useful validation error, or None when the config is usable."""
    required = (
        "wheel_name_match",
        "vjoy_device_id",
        "pulse_press_ms",
        "pulse_delay_ms",
        "test_pulse_ms",
        "vjoy_outputs",
        "tc_buttons",
        "abs_buttons",
        "tc_targets",
        "abs_targets",
        "mappings_configured",
    )
    missing = [key for key in required if key not in config]
    if missing:
        return "Missing configuration keys: " + ", ".join(missing)
    if not isinstance(config["wheel_name_match"], str) or not config["wheel_name_match"].strip():
        return "Wheel name match must not be empty."
    for key in ("vjoy_device_id", "pulse_press_ms", "pulse_delay_ms", "test_pulse_ms"):
        if type(config[key]) is not int or config[key] < 1:
            return key.replace("_", " ").capitalize() + " must be a positive integer."

    outputs = config["vjoy_outputs"]
    if not isinstance(outputs, dict) or any(name not in outputs for name in OUTPUT_NAMES):
        return "All four vJoy output button numbers are required."
    output_values = []
    for name in OUTPUT_NAMES:
        value = outputs[name]
        if type(value) is not int or value < 1:
            return "vJoy output button numbers must be positive integers."
        output_values.append(value)
    if len(set(output_values)) != len(output_values):
        return "Each vJoy output must use a different button number."

    for knob in KNOBS.values():
        for key in (knob["buttons_key"], knob["targets_key"]):
            values = config[key]
            if not isinstance(values, dict) or any(position not in values for position in POSITIONS):
                return key.replace("_", " ").capitalize() + " must contain positions 1 through 12."
            for position in POSITIONS:
                value = values[position]
                if type(value) is not int:
                    return key.replace("_", " ").capitalize() + " values must be integers."
                if key == knob["buttons_key"] and value < 1:
                    return key.replace("_", " ").capitalize() + " values must be positive integers."
                if key == knob["targets_key"] and not 0 <= value <= 12:
                    return key.replace("_", " ").capitalize() + " values must be between 0 and 12."
        if len(set(config[knob["buttons_key"]][position] for position in POSITIONS)) != 12:
            return "Physical button assignments must be unique within each knob."
    if type(config["mappings_configured"]) is not bool:
        return "mappings_configured must be true or false."
    return None


class IrasyncApp:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("790x720")
        self.root.minsize(720, 620)
        self.root.configure(bg=COLORS["background"])
        self.root.protocol("WM_DELETE_WINDOW", self.shutdown)

        self.config = default_config()
        self.config_error = None
        self.first_run = not os.path.exists(CONFIG_PATH)
        self._load_config()

        self.pending_callbacks = set()
        self.syncs = {"TC": None, "ABS": None}
        self.sync_generations = {"TC": 0, "ABS": 0}
        self.pressed_outputs = set()
        self.pulse_callbacks = {}
        self.learning = None
        self.joysticks = {}
        self.wheel_joystick = None
        self.wheel_name = None
        self.wheel_instance_id = None
        self.button_state_instance_id = None
        self.previous_button_states = set()
        self.sdk = None
        self.vjoy = None
        self.vjoy_device_id = None
        self.sdl_joystick_library = None
        self.sdl_joystick_update = None
        self.test_pulse_active = False
        self.last_sync = "No synchronization yet"
        self.sync_status = "Idle"
        self.notice = ""
        self.dirty = False
        self.closing = False

        self._setup_style()
        self._build_ui()
        self._initialize_devices()
        self._update_dashboard()
        self._schedule(50, self._poll_joystick)
        self._schedule(1000, self._monitor_devices)
        self._schedule(400, self._refresh_dashboard)

        startup_notices = []
        if self.config_error:
            startup_notices.append(self.config_error)
        elif self.first_run:
            startup_notices.append("New configuration created. Learn and save both knob maps to enable synchronization.")
        elif not self.config["mappings_configured"]:
            startup_notices.append("Physical mappings are placeholders. Save both completed knob maps to enable synchronization.")
        if self.notice and self.notice not in startup_notices:
            startup_notices.append(self.notice)
        self.notice = " ".join(startup_notices)
        self._update_dashboard()

    def _load_config(self):
        if self.first_run:
            self._write_config(self.config)
            return
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as config_file:
                loaded = json.load(config_file)
            if not isinstance(loaded, dict):
                raise ValueError("The configuration file must contain a JSON object.")
            merged = default_config()
            merged.update(loaded)
            error = validate_config(merged)
            if error:
                self.config_error = "Configuration error: " + error
            else:
                self.config = merged
        except (OSError, ValueError, json.JSONDecodeError) as error:
            self.config_error = "Could not load config.json: " + str(error)

    def _write_config(self, config):
        temporary_path = CONFIG_PATH + ".tmp"
        try:
            with open(temporary_path, "w", encoding="utf-8") as config_file:
                json.dump(config, config_file, indent=4)
                config_file.write("\n")
            os.replace(temporary_path, CONFIG_PATH)
            self.config_error = None
            return True
        except OSError as error:
            self.config_error = "Could not save config.json: " + str(error)
            try:
                if os.path.exists(temporary_path):
                    os.remove(temporary_path)
            except OSError:
                pass
            return False

    def _setup_style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(
            ".",
            background=COLORS["background"],
            foreground=COLORS["text"],
            font=("Segoe UI", 9),
        )
        style.configure("TFrame", background=COLORS["background"])
        style.configure("Panel.TFrame", background=COLORS["panel"])
        style.configure("TLabel", background=COLORS["background"], foreground=COLORS["text"])
        style.configure("Panel.TLabel", background=COLORS["panel"], foreground=COLORS["text"])
        style.configure("Muted.TLabel", background=COLORS["panel"], foreground=COLORS["muted"])
        style.configure(
            "TNotebook",
            background=COLORS["background"],
            borderwidth=0,
            tabmargins=(0, 0, 0, 0),
        )
        style.configure(
            "TNotebook.Tab",
            background=COLORS["raised"],
            foreground=COLORS["muted"],
            padding=(18, 9),
            borderwidth=0,
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", COLORS["panel"])],
            foreground=[("selected", COLORS["text"])],
        )
        style.configure(
            "Treeview",
            background=COLORS["panel"],
            fieldbackground=COLORS["panel"],
            foreground=COLORS["text"],
            rowheight=27,
            borderwidth=0,
        )
        style.configure(
            "Treeview.Heading",
            background=COLORS["raised"],
            foreground=COLORS["muted"],
            relief="flat",
        )
        style.map("Treeview", background=[("selected", "#33445b")])

    def _build_ui(self):
        top = tk.Frame(self.root, bg=COLORS["background"])
        top.pack(fill="x", padx=20, pady=(16, 10))
        tk.Label(
            top, text="iRasync", bg=COLORS["background"], fg=COLORS["text"],
            font=("Segoe UI Semibold", 18),
        ).pack(side="left")
        tk.Label(
            top, text="MOZA × iRacing rotary synchronizer",
            bg=COLORS["background"], fg=COLORS["muted"], font=("Segoe UI", 9),
        ).pack(side="left", padx=(12, 0), pady=(6, 0))

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=16, pady=(0, 16))
        self.dashboard_tab = ttk.Frame(self.notebook)
        self.knobs_tab = ttk.Frame(self.notebook)
        self.vjoy_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.dashboard_tab, text="Dashboard")
        self.notebook.add(self.knobs_tab, text="Knob configuration")
        self.notebook.add(self.vjoy_tab, text="vJoy testing")

        self._build_dashboard()
        self._build_knobs()
        self._build_vjoy()

    def _panel(self, parent, title, padding=14):
        frame = tk.Frame(
            parent,
            bg=COLORS["panel"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=padding,
            pady=padding,
        )
        tk.Label(
            frame, text=title, bg=COLORS["panel"], fg=COLORS["text"],
            font=("Segoe UI Semibold", 10),
        ).pack(anchor="w", pady=(0, 10))
        return frame

    def _build_dashboard(self):
        self.dashboard_tab.configure(style="TFrame")
        status_panel = self._panel(self.dashboard_tab, "Connections")
        status_panel.pack(fill="x", padx=14, pady=(14, 10))
        self.connection_labels = {}
        for key, label in (
            ("wheel", "MOZA Wheel"),
            ("iracing", "iRacing"),
            ("vjoy", "vJoy"),
        ):
            line = tk.Frame(status_panel, bg=COLORS["panel"])
            line.pack(fill="x", pady=3)
            tk.Label(
                line, text=label, width=17, anchor="w",
                bg=COLORS["panel"], fg=COLORS["muted"],
            ).pack(side="left")
            dot = tk.Label(line, text="●", bg=COLORS["panel"], fg=COLORS["red"])
            dot.pack(side="left", padx=(0, 7))
            state = tk.Label(line, text="Disconnected", bg=COLORS["panel"], fg=COLORS["red"])
            state.pack(side="left")
            self.connection_labels[key] = (dot, state)

        self.wheel_name_label = ttk.Label(status_panel, text="Detected wheel: —", style="Muted.TLabel")
        self.wheel_name_label.pack(anchor="w", pady=(8, 0))

        telemetry = self._panel(self.dashboard_tab, "Live iRacing telemetry")
        telemetry.pack(fill="x", padx=14, pady=10)
        self.telemetry_labels = {}
        for key, label in (("TC", "Traction Control"), ("ABS", "ABS")):
            line = tk.Frame(telemetry, bg=COLORS["panel"])
            line.pack(fill="x", pady=5)
            tk.Label(line, text=label, width=17, anchor="w", bg=COLORS["panel"], fg=COLORS["muted"]).pack(side="left")
            value = tk.Label(line, text="Unavailable", bg=COLORS["panel"], fg=COLORS["text"], font=("Segoe UI Semibold", 11))
            value.pack(side="left")
            self.telemetry_labels[key] = value
        self.track_label = ttk.Label(telemetry, text="Track status: unavailable", style="Muted.TLabel")
        self.track_label.pack(anchor="w", pady=(8, 0))

        activity = self._panel(self.dashboard_tab, "Synchronization")
        activity.pack(fill="x", padx=14, pady=10)
        self.sync_status_label = ttk.Label(activity, text="Idle", style="Panel.TLabel")
        self.sync_status_label.pack(anchor="w", pady=3)
        self.last_sync_label = ttk.Label(activity, text=self.last_sync, style="Muted.TLabel")
        self.last_sync_label.pack(anchor="w", pady=3)
        self.notice_label = tk.Label(
            activity, text="", bg=COLORS["panel"], fg=COLORS["yellow"],
            justify="left", wraplength=680,
        )
        self.notice_label.pack(anchor="w", pady=(7, 0))

    def _build_knobs(self):
        canvas = tk.Canvas(
            self.knobs_tab, bg=COLORS["background"], highlightthickness=0,
        )
        scrollbar = ttk.Scrollbar(self.knobs_tab, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        container = tk.Frame(canvas, bg=COLORS["background"])
        window = canvas.create_window((0, 0), window=container, anchor="nw")
        container.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(window, width=event.width))
        heading = tk.Label(
            container,
            text="Choose the in-game target for each knob position, then learn its physical MOZA button.",
            bg=COLORS["background"], fg=COLORS["muted"], anchor="w",
        )
        heading.pack(fill="x", pady=(0, 7))

        table_frame = tk.Frame(container, bg=COLORS["panel"])
        table_frame.pack(fill="both", expand=True)
        self.mapping_vars = {"TC": {"button": {}, "target": {}}, "ABS": {"button": {}, "target": {}}}
        self.mapping_entries = []
        for col, header in enumerate(("Knob", "Position", "Target value", "MOZA button", "Action")):
            tk.Label(
                table_frame, text=header, bg=COLORS["raised"], fg=COLORS["muted"],
                anchor="w", padx=8, pady=7,
            ).grid(row=0, column=col, sticky="ew")
        for col, weight in enumerate((1, 1, 1, 1, 1)):
            table_frame.grid_columnconfigure(col, weight=weight)

        for knob_index, knob_name in enumerate(("TC", "ABS")):
            for position_index, position in enumerate(POSITIONS):
                row = 1 + knob_index * 12 + position_index
                background = COLORS["panel"] if position_index % 2 == 0 else "#232830"
                if position_index == 0:
                    tk.Label(
                        table_frame, text=knob_name, bg=COLORS["panel"], fg=COLORS["accent"],
                        anchor="w", padx=8,
                    ).grid(row=row, column=0, sticky="nsew", rowspan=12)
                tk.Label(table_frame, text=position, bg=background, fg=COLORS["text"], anchor="w", padx=8).grid(row=row, column=1, sticky="nsew")
                target_var = tk.StringVar(value=str(self.config[KNOBS[knob_name]["targets_key"]][position]))
                button_var = tk.StringVar(value=str(self.config[KNOBS[knob_name]["buttons_key"]][position]))
                self.mapping_vars[knob_name]["target"][position] = target_var
                self.mapping_vars[knob_name]["button"][position] = button_var
                target_entry = ttk.Entry(table_frame, textvariable=target_var, width=8)
                button_entry = ttk.Entry(table_frame, textvariable=button_var, width=8)
                target_entry.grid(row=row, column=2, padx=5, pady=2, sticky="ew")
                button_entry.grid(row=row, column=3, padx=5, pady=2, sticky="ew")
                self.mapping_entries.extend((target_entry, button_entry))
                learn = tk.Button(
                    table_frame, text="Learn", bg=COLORS["raised"], fg=COLORS["text"],
                    activebackground=COLORS["accent"], activeforeground="#101318",
                    relief="flat", padx=10, command=lambda k=knob_name, p=position: self.start_learning(k, p),
                )
                learn.grid(row=row, column=4, padx=5, pady=2, sticky="ew")

        controls = tk.Frame(container, bg=COLORS["background"])
        controls.pack(fill="x", pady=(9, 0))
        self.learning_label = tk.Label(controls, text="", bg=COLORS["background"], fg=COLORS["yellow"])
        self.learning_label.pack(side="left", fill="x", expand=True, anchor="w")
        self.cancel_learning_button = tk.Button(
            controls, text="Cancel learning", command=self.cancel_learning,
            bg=COLORS["raised"], fg=COLORS["text"], relief="flat", padx=9, pady=5,
        )
        self.cancel_learning_button.pack(side="left", padx=(5, 6))
        self.mappings_confirmed_var = tk.BooleanVar(value=self.config["mappings_configured"])
        tk.Checkbutton(
            controls,
            text="Both 12-position maps are complete",
            variable=self.mappings_confirmed_var,
            bg=COLORS["background"],
            fg=COLORS["muted"],
            activebackground=COLORS["background"],
            activeforeground=COLORS["text"],
            selectcolor=COLORS["raised"],
        ).pack(side="left", padx=(5, 8))
        tk.Button(
            controls, text="Save Configuration", command=self.save_configuration,
            bg=COLORS["accent"], fg="#101318", relief="flat", padx=12, pady=5,
        ).pack(side="left", padx=5)
        tk.Button(
            controls, text="Reset to Defaults", command=self.reset_configuration,
            bg=COLORS["raised"], fg=COLORS["text"], relief="flat", padx=12, pady=5,
        ).pack(side="left", padx=5)
        self.dirty_label = tk.Label(controls, text="", bg=COLORS["background"], fg=COLORS["yellow"])
        self.dirty_label.pack(side="right", padx=(8, 0))

        settings = self._panel(container, "Application settings", padding=10)
        settings.pack(fill="x", pady=(10, 0))
        settings_grid = tk.Frame(settings, bg=COLORS["panel"])
        settings_grid.pack(fill="x")
        self.setting_vars = {}
        settings_fields = (
            ("wheel_name_match", "Wheel name contains"),
            ("vjoy_device_id", "vJoy device ID"),
            ("pulse_press_ms", "Sync press (ms)"),
            ("pulse_delay_ms", "Sync delay (ms)"),
            ("test_pulse_ms", "Test pulse (ms)"),
        )
        for index, (key, label) in enumerate(settings_fields):
            line = tk.Frame(settings_grid, bg=COLORS["panel"])
            line.grid(row=1 + index // 3, column=index % 3, sticky="ew", padx=5, pady=3)
            tk.Label(line, text=label, bg=COLORS["panel"], fg=COLORS["muted"]).pack(anchor="w")
            variable = tk.StringVar(value=str(self.config[key]))
            self.setting_vars[key] = variable
            entry = ttk.Entry(line, textvariable=variable, width=14)
            entry.pack(fill="x", pady=(3, 0))
            self.mapping_entries.append(entry)
        for column in range(3):
            settings_grid.grid_columnconfigure(column, weight=1)

        self._watch_changes()

    def _watch_changes(self):
        self.mappings_confirmed_var.trace_add("write", self._mark_dirty)
        for group in self.mapping_vars.values():
            for variable in group["button"].values():
                variable.trace_add("write", self._mark_dirty)
            for variable in group["target"].values():
                variable.trace_add("write", self._mark_dirty)
        for variable in self.setting_vars.values():
            variable.trace_add("write", self._mark_dirty)

    def _mark_dirty(self, *_):
        self.dirty = True
        if hasattr(self, "dirty_label"):
            self.dirty_label.configure(text="Unsaved changes")

    def _schedule(self, delay_ms, callback, *args):
        if self.closing:
            return None
        callback_id = None

        def run():
            self.pending_callbacks.discard(callback_id)
            if not self.closing:
                callback(*args)

        callback_id = self.root.after(delay_ms, run)
        self.pending_callbacks.add(callback_id)
        return callback_id

    def _initialize_devices(self):
        vjoy_interface_ready = pyvjoy is not None
        if vjoy_interface_ready:
            try:
                _configure_vjoy_interface()
            except Exception as error:
                vjoy_interface_ready = False
                self.notice = "Could not connect to vJoy: " + str(error)

        if pygame is None:
            self.notice = "pygame is not installed; MOZA wheel input is unavailable."
        else:
            try:
                os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"
                pygame.joystick.init()
                sdl_path = os.path.join(os.path.dirname(pygame.__file__), "SDL2.dll")
                self.sdl_joystick_library = ctypes.CDLL(sdl_path)
                self.sdl_joystick_update = self.sdl_joystick_library.SDL_JoystickUpdate
                self.sdl_joystick_update.argtypes = ()
                self.sdl_joystick_update.restype = None
                self.sdl_joystick_update()
                self._scan_joysticks()
            except Exception as error:
                self.notice = "Could not initialize joystick input: " + str(error)
        if pyirsdk is None:
            self.notice = self.notice or "pyirsdk is not installed; iRacing telemetry is unavailable."
        else:
            try:
                self.sdk = pyirsdk.IRSDK()
                self.sdk.startup()
            except Exception as error:
                self.notice = "Could not initialize iRacing SDK: " + str(error)
                self.sdk = None
        if pyvjoy is None:
            self.notice = self.notice or "pyvjoy is not installed; vJoy output is unavailable."
        elif vjoy_interface_ready:
            try:
                self.vjoy = pyvjoy.VJoyDevice(self.config["vjoy_device_id"])
                self.vjoy_device_id = self.config["vjoy_device_id"]
            except Exception as error:
                self.notice = "Could not connect to vJoy: " + str(error)
                self.vjoy = None

    def _scan_joysticks(self):
        if pygame is None:
            return
        count = pygame.joystick.get_count()
        for instance_id, instance in list(self.joysticks.items()):
            try:
                initialized = instance["device"].get_init()
            except Exception:
                initialized = False
            if not initialized:
                self._remove_joystick(instance_id)
        indexed_devices = {
            instance["device_index"] for instance in self.joysticks.values()
        }
        for index in range(count):
            if index not in indexed_devices:
                self._add_joystick(index)
        self._select_wheel()

    def _add_joystick(self, index):
        try:
            device = pygame.joystick.Joystick(index)
            device.init()
            instance_id = device.get_instance_id() if hasattr(device, "get_instance_id") else index
            existing = self.joysticks.get(instance_id)
            if existing is not None:
                existing["device_index"] = index
                device.quit()
                return
            self.joysticks[instance_id] = {
                "device": device,
                "name": device.get_name(),
                "instance_id": instance_id,
                "device_index": index,
            }
        except Exception as error:
            self.notice = "Could not inspect joystick " + str(index) + ": " + str(error)

    def _remove_joystick(self, instance_id):
        instance = self.joysticks.pop(instance_id, None)
        if instance is not None:
            try:
                instance["device"].quit()
            except Exception:
                pass

    def _select_wheel(self):
        match = self.config["wheel_name_match"].casefold()
        self.wheel_joystick = None
        self.wheel_name = None
        self.wheel_instance_id = None
        for instance in sorted(self.joysticks.values(), key=lambda value: value["device_index"]):
            if match in instance["name"].casefold():
                self.wheel_joystick = instance["device"]
                self.wheel_name = instance["name"]
                self.wheel_instance_id = instance["instance_id"]
                break

    def _monitor_devices(self):
        if self.closing:
            return
        previous_wheel_id = self.wheel_instance_id
        was_iracing_connected = self._iracing_connected()
        try:
            if self.sdl_joystick_update is not None:
                self.sdl_joystick_update()
            self._scan_joysticks()
        except Exception as error:
            self.notice = "Joystick monitoring error: " + str(error)
        if previous_wheel_id is not None and previous_wheel_id != self.wheel_instance_id:
            self._cancel_all_syncs("MOZA wheel disconnected.")

        if self.sdk is not None:
            try:
                if not self._iracing_connected():
                    if was_iracing_connected:
                        self._cancel_all_syncs("iRacing disconnected.")
                    self.sdk.startup()
            except Exception as error:
                self.notice = "iRacing SDK connection error: " + str(error)
                self._cancel_all_syncs("iRacing SDK error")
        if self.vjoy is None and pyvjoy is not None:
            try:
                self.vjoy = pyvjoy.VJoyDevice(self.config["vjoy_device_id"])
                self.vjoy_device_id = self.config["vjoy_device_id"]
                self._release_all_outputs()
            except Exception as error:
                self.notice = "vJoy is not available: " + str(error)
        self._refresh_dashboard()
        self._schedule(1000, self._monitor_devices)

    def _poll_joystick(self):
        if self.closing:
            return
        if self.wheel_joystick is not None:
            try:
                # SDL's event queue requires video initialization; detect button-down edges directly instead.
                if self.sdl_joystick_update is None:
                    raise RuntimeError("SDL joystick polling is unavailable.")
                self.sdl_joystick_update()
                button_count = self.wheel_joystick.get_numbuttons()
                current_buttons = {
                    index for index in range(button_count)
                    if self.wheel_joystick.get_button(index)
                }
                if self.button_state_instance_id != self.wheel_instance_id:
                    self.button_state_instance_id = self.wheel_instance_id
                    self.previous_button_states = current_buttons
                else:
                    for button_index in sorted(current_buttons - self.previous_button_states):
                        self._on_moza_button(button_index + 1)
                    self.previous_button_states = current_buttons
            except Exception as error:
                self.notice = "Joystick input error: " + str(error)
                self._cancel_all_syncs("Joystick input error.")
        else:
            self.button_state_instance_id = None
            self.previous_button_states.clear()
        self._schedule(50, self._poll_joystick)

    def _on_moza_button(self, button_number):
        if self.learning:
            knob_name, position = self.learning
            duplicate = next(
                (
                    other_position for other_position in POSITIONS
                    if other_position != position and self._read_mapping_value(knob_name, "button", other_position) == button_number
                ),
                None,
            )
            if duplicate is not None:
                self.learning_label.configure(
                    text="Button {} is already assigned to {} position {}. Press a different button or cancel.".format(
                        button_number, knob_name, duplicate
                    )
                )
                self.notice = "Duplicate {} button {}: already assigned to position {}.".format(
                    knob_name, button_number, duplicate
                )
                self._update_dashboard()
                return
            self.mapping_vars[knob_name]["button"][position].set(str(button_number))
            self.learning = None
            self.learning_label.configure(text="Learned {} position {} → button {}.".format(knob_name, position, button_number))
            self._persist_learned_mapping()
            return

        if (
            not self.config["mappings_configured"]
            or not self.mappings_confirmed_var.get()
            or self.config_error
        ):
            return
        matched = False
        for knob_name, knob in KNOBS.items():
            for position in POSITIONS:
                if self.config[knob["buttons_key"]][position] == button_number:
                    self._start_sync(knob_name, position)
                    matched = True
                    break
        if matched:
            return

    def start_learning(self, knob_name, position):
        if self.wheel_joystick is None:
            self.notice = "Cannot learn a button: no matching MOZA wheel is connected."
            self._update_dashboard()
            return
        self.learning = (knob_name, position)
        self.learning_label.configure(text="Waiting for MOZA knob input…")
        self.notice = "Learning {} position {} from {}.".format(knob_name, position, self.wheel_name)
        self._update_dashboard()

    def cancel_learning(self):
        self.learning = None
        self.learning_label.configure(text="Learning cancelled.")

    def _read_mapping_value(self, knob_name, field, position):
        variable = self.mapping_vars[knob_name][field][position]
        try:
            return int(variable.get().strip())
        except ValueError:
            return None

    def _collect_config(self, mappings_configured):
        updated = default_config()
        updated["mappings_configured"] = mappings_configured
        for key, variable in self.setting_vars.items():
            value = variable.get().strip()
            if key == "wheel_name_match":
                updated[key] = value
            else:
                try:
                    updated[key] = int(value)
                except ValueError:
                    raise ValueError(key.replace("_", " ").capitalize() + " must be a whole number.")
        for knob_name, knob in KNOBS.items():
            for position in POSITIONS:
                for field, key in (
                    ("button", knob["buttons_key"]),
                    ("target", knob["targets_key"]),
                ):
                    value = self._read_mapping_value(knob_name, field, position)
                    if value is None:
                        raise ValueError("{} position {} {} must be a whole number.".format(
                            knob_name, position, "button" if field == "button" else "target"
                        ))
                    updated[key][position] = value
        for name in OUTPUT_NAMES:
            try:
                updated["vjoy_outputs"][name] = int(self.output_vars[name].get().strip())
            except ValueError:
                raise ValueError("vJoy output button numbers must be whole numbers.")
        error = validate_config(updated)
        if error:
            raise ValueError(error)
        return updated

    def save_configuration(self):
        try:
            updated = self._collect_config(mappings_configured=self.mappings_confirmed_var.get())
        except ValueError as error:
            self.notice = "Configuration not saved: " + str(error)
            self._update_dashboard()
            messagebox.showerror("Invalid configuration", str(error), parent=self.root)
            return
        if not self._write_config(updated):
            self.notice = self.config_error
            self._update_dashboard()
            messagebox.showerror("Could not save configuration", self.config_error, parent=self.root)
            return
        self._cancel_operations_for_config_change()
        self.config = updated
        self.dirty = False
        self.dirty_label.configure(text="Saved")
        self._reconnect_vjoy_if_needed()
        if self.vjoy is not None:
            if self.config["mappings_configured"] and self.mappings_confirmed_var.get():
                self.notice = "Configuration saved. Synchronization is enabled when the wheel and iRacing are connected and the car is on track."
            else:
                self.notice = "Configuration saved. Synchronization remains disabled until both physical maps are complete and confirmed."
        elif pyvjoy is None:
            self.notice = "Configuration saved, but pyvjoy is not installed."
        self._update_dashboard()

    def reset_configuration(self):
        if not messagebox.askyesno("Reset configuration", "Reset all mappings and settings to defaults?", parent=self.root):
            return
        self._cancel_operations_for_config_change()
        self.config = default_config()
        self.mappings_confirmed_var.set(False)
        for knob_name, knob in KNOBS.items():
            for position in POSITIONS:
                self.mapping_vars[knob_name]["button"][position].set(str(self.config[knob["buttons_key"]][position]))
                self.mapping_vars[knob_name]["target"][position].set(str(self.config[knob["targets_key"]][position]))
        for key, variable in self.setting_vars.items():
            variable.set(str(self.config[key]))
        for name in OUTPUT_NAMES:
            self.output_vars[name].set(str(self.config["vjoy_outputs"][name]))
        if self._write_config(self.config):
            self.dirty = False
            self.dirty_label.configure(text="Defaults restored")
            self._reconnect_vjoy_if_needed()
            self.notice = "Defaults restored. Physical mappings are placeholders; synchronization is disabled."
            if self.vjoy is None:
                self.notice += " vJoy is unavailable."
            self._update_dashboard()
        else:
            self.notice = self.config_error
            self._update_dashboard()
            messagebox.showerror("Could not save configuration", self.config_error, parent=self.root)

    def _persist_learned_mapping(self):
        try:
            updated = self._collect_config(mappings_configured=self.config["mappings_configured"])
        except ValueError as error:
            self.notice = "Learned assignment is shown but not saved: " + str(error)
            self._update_dashboard()
            return
        if self._write_config(updated):
            self._cancel_operations_for_config_change()
            self.config = updated
            self.dirty = self.mappings_confirmed_var.get() != self.config["mappings_configured"]
            self.dirty_label.configure(text="Unsaved changes" if self.dirty else "Learned mapping saved")
            if not updated["mappings_configured"]:
                self.notice = "Button assignment saved. Save both completed knob maps to enable synchronization."
            else:
                self.notice = "Button assignment saved."
        else:
            self.notice = self.config_error
        self._update_dashboard()

    def _build_vjoy(self):
        panel = self._panel(self.vjoy_tab, "Output test")
        panel.pack(fill="both", expand=False, padx=14, pady=14)
        tk.Label(
            panel,
            text="Open iRacing Controls and click each output to bind it. Testing is independent of telemetry.",
            bg=COLORS["panel"], fg=COLORS["muted"], wraplength=680, justify="left",
        ).pack(anchor="w", pady=(0, 16))
        buttons = tk.Frame(panel, bg=COLORS["panel"])
        buttons.pack(fill="x")
        self.test_buttons = {}
        for index, (name, label) in enumerate((
            ("tc_up", "TC UP"), ("tc_down", "TC DOWN"),
            ("abs_up", "ABS UP"), ("abs_down", "ABS DOWN"),
        )):
            button = tk.Button(
                buttons, text=label, command=lambda output=name: self.test_vjoy(output),
                bg=COLORS["raised"], fg=COLORS["text"],
                activebackground=COLORS["accent"], activeforeground="#101318",
                relief="flat", padx=15, pady=13,
            )
            button.grid(row=index // 2, column=index % 2, sticky="ew", padx=5, pady=5)
            self.test_buttons[name] = button
        buttons.grid_columnconfigure(0, weight=1)
        buttons.grid_columnconfigure(1, weight=1)
        self.output_vars = {}
        output_fields = tk.Frame(panel, bg=COLORS["panel"])
        output_fields.pack(fill="x", pady=(13, 0))
        for index, name in enumerate(OUTPUT_NAMES):
            line = tk.Frame(output_fields, bg=COLORS["panel"])
            line.grid(row=index // 2, column=index % 2, sticky="ew", padx=5, pady=3)
            tk.Label(line, text=name.replace("_", " ").upper(), bg=COLORS["panel"], fg=COLORS["muted"]).pack(side="left")
            variable = tk.StringVar(value=str(self.config["vjoy_outputs"][name]))
            self.output_vars[name] = variable
            variable.trace_add("write", self._mark_dirty)
            entry = ttk.Entry(line, width=7, textvariable=variable)
            entry.pack(side="right")
        output_fields.grid_columnconfigure(0, weight=1)
        output_fields.grid_columnconfigure(1, weight=1)
        tk.Button(
            panel, text="Save Configuration", command=self.save_configuration,
            bg=COLORS["accent"], fg="#101318", relief="flat", padx=12, pady=6,
        ).pack(anchor="e", pady=(8, 0))
        self.vjoy_feedback = tk.Label(panel, text="Ready when vJoy is connected.", bg=COLORS["panel"], fg=COLORS["muted"])
        self.vjoy_feedback.pack(anchor="w", pady=(11, 0))

    def test_vjoy(self, output_name):
        if self.vjoy is None:
            self.vjoy_feedback.configure(text="vJoy is unavailable. Check the vJoy installation and device ID.", fg=COLORS["red"])
            return
        if self.dirty:
            self.vjoy_feedback.configure(text="Save configuration before testing edited output settings.", fg=COLORS["yellow"])
            return
        if self.test_pulse_active or self.syncs["TC"] or self.syncs["ABS"]:
            self.vjoy_feedback.configure(text="Wait for the current pulse/synchronization to finish.", fg=COLORS["yellow"])
            return
        try:
            self.test_pulse_active = True
            self.vjoy_feedback.configure(text="Sent {} pulse.".format(output_name.replace("_", " ").upper()), fg=COLORS["green"])
            self._pulse(output_name, self.config["test_pulse_ms"], self._finish_test_pulse)
        except Exception as error:
            self.test_pulse_active = False
            self.vjoy_feedback.configure(text="Test failed: " + str(error), fg=COLORS["red"])

    def _cancel_operations_for_config_change(self):
        self._cancel_all_syncs("configuration changed")
        self._release_all_outputs()
        if self.test_pulse_active:
            self.test_pulse_active = False
            self.vjoy_feedback.configure(text="Test pulse cancelled by configuration change.", fg=COLORS["yellow"])

    def _finish_test_pulse(self, error=None):
        self.test_pulse_active = False
        if error:
            self.vjoy_feedback.configure(text="Test pulse failed: " + str(error), fg=COLORS["red"])
        else:
            self.vjoy_feedback.configure(text="Pulse complete; output released.", fg=COLORS["green"])

    def _reconnect_vjoy_if_needed(self):
        if pyvjoy is None:
            return
        try:
            if self.vjoy is not None and self.config["vjoy_device_id"] != self.vjoy_device_id:
                self._release_all_outputs()
                self.vjoy = None
            if self.vjoy is None:
                self.vjoy = pyvjoy.VJoyDevice(self.config["vjoy_device_id"])
            self.vjoy_device_id = self.config["vjoy_device_id"]
            self._release_all_outputs()
        except Exception as error:
            self.vjoy = None
            self.notice = "Could not connect to vJoy: " + str(error)

    def _pulse(self, output_name, duration_ms, on_complete):
        if self.vjoy is None:
            self._cancel_all_syncs("vJoy is unavailable.")
            on_complete("vJoy is unavailable.")
            return
        button = self.config["vjoy_outputs"][output_name]
        if button in self.pressed_outputs:
            on_complete("That vJoy output is already pressed.")
            return
        self.pressed_outputs.add(button)
        device = self.vjoy
        try:
            if not device.set_button(button, 1):
                raise RuntimeError("vJoy rejected button {} press.".format(button))
        except Exception as error:
            self._cancel_all_syncs("vJoy output error.")
            self.vjoy = None
            on_complete(str(error))
            return

        def release():
            error = self._release_output(button)
            on_complete(error)

        self.pulse_callbacks[button] = self._schedule(duration_ms, release)

    def _release_output(self, button):
        callback_id = self.pulse_callbacks.pop(button, None)
        if callback_id is not None:
            try:
                self.root.after_cancel(callback_id)
            except tk.TclError:
                pass
            self.pending_callbacks.discard(callback_id)
        if button not in self.pressed_outputs:
            return None
        if self.vjoy is None:
            return "vJoy is unavailable; button {} is awaiting release.".format(button)
        try:
            if not self.vjoy.set_button(button, 0):
                raise RuntimeError("vJoy rejected button {} release.".format(button))
            self.pressed_outputs.discard(button)
            return None
        except Exception as error:
            self.vjoy = None
            self.notice = "Could not release vJoy button {}: {}".format(button, error)
            return str(error)

    def _release_all_outputs(self):
        for button in list(self.pressed_outputs):
            self._release_output(button)

    def _iracing_connected(self):
        try:
            return bool(self.sdk is not None and getattr(self.sdk, "is_connected", False))
        except Exception as error:
            self.notice = "Could not check iRacing connection: " + str(error)
            return False

    def _telemetry_value(self, variable):
        if not self._iracing_connected():
            return None
        try:
            value = self.sdk.get(variable)
        except (AttributeError, KeyError, TypeError):
            try:
                value = self.sdk[variable]
            except Exception as error:
                self.notice = "Could not read iRacing telemetry {}: {}".format(variable, error)
                return None
        except Exception as error:
            self.notice = "Could not read iRacing telemetry {}: {}".format(variable, error)
            return None
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)) and int(value) == value:
            return int(value)
        return None

    def _is_on_track(self):
        value = self._telemetry_value("IsOnTrack")
        return value == 1 if value is not None else None

    def _start_sync(self, knob_name, position):
        if self.syncs[knob_name]:
            self._stop_sync(knob_name, "replaced by a newer knob selection", show_console=False)
        self.sync_generations[knob_name] += 1
        generation = self.sync_generations[knob_name]
        if not self._iracing_connected():
            self._sync_failure(knob_name, "iRacing is not connected.")
            return
        on_track = self._is_on_track()
        if on_track is not True:
            self._sync_failure(knob_name, "player is not on track.")
            return
        telemetry = KNOBS[knob_name]["telemetry"]
        current = self._telemetry_value(telemetry)
        if current is None or current < 0:
            self._sync_failure(knob_name, "telemetry value is unavailable or invalid.")
            return
        target = self.config[KNOBS[knob_name]["targets_key"]][position]
        steps = target - current
        self.last_sync = "{} position {} → target {}".format(knob_name, position, target)
        if steps == 0:
            self.sync_status = "{} already at target {}".format(knob_name, target)
            print("[{}] Target already reached: {}".format(knob_name, target))
            self._update_dashboard()
            return
        direction = "up" if steps > 0 else "down"
        output = KNOBS[knob_name][direction]
        self.syncs[knob_name] = {
            "target": target,
            "position": position,
            "output": output,
            "last_value": current,
            "pulses": 0,
            "phase": "ready",
            "generation": generation,
        }
        self.sync_status = "Synchronizing {}…".format(knob_name)
        print("[{}] Knob -> {} | In-Game: {} | Sending {:+d} pulses".format(knob_name, position, current, steps))
        self._update_dashboard()
        self._sync_next_pulse(knob_name, generation)

    def _sync_next_pulse(self, knob_name, generation):
        state = self.syncs[knob_name]
        if state is None or state["generation"] != generation:
            return
        if not self._iracing_connected():
            self._stop_sync(knob_name, "iRacing disconnected.")
            return
        if self._is_on_track() is not True:
            self._stop_sync(knob_name, "player left the track.")
            return
        current = self._telemetry_value(KNOBS[knob_name]["telemetry"])
        if current is None or current < 0:
            self._stop_sync(knob_name, "telemetry became unavailable or invalid.")
            return
        if current == state["target"]:
            self._finish_sync(knob_name, current)
            return
        if state["pulses"] >= 12:
            self._stop_sync(knob_name, "maximum of 12 pulses reached.")
            return
        desired_direction = "up" if state["target"] > current else "down"
        state["output"] = KNOBS[knob_name][desired_direction]
        state["last_value"] = current
        state["pulses"] += 1
        state["phase"] = "pressing"
        self._pulse(
            state["output"],
            self.config["pulse_press_ms"],
            lambda error, knob=knob_name, token=generation: self._sync_pulse_released(knob, token, error),
        )

    def _sync_pulse_released(self, knob_name, generation, error=None):
        state = self.syncs[knob_name]
        if state is None or state["generation"] != generation:
            return
        if error:
            self._stop_sync(knob_name, "vJoy pulse failed: " + error)
            return
        state["phase"] = "waiting"
        self._schedule(self.config["pulse_delay_ms"], self._check_sync_feedback, knob_name, generation)

    def _check_sync_feedback(self, knob_name, generation):
        state = self.syncs[knob_name]
        if state is None or state["generation"] != generation:
            return
        if not self._iracing_connected():
            self._stop_sync(knob_name, "iRacing disconnected.")
            return
        if self._is_on_track() is not True:
            self._stop_sync(knob_name, "player left the track.")
            return
        value = self._telemetry_value(KNOBS[knob_name]["telemetry"])
        if value is None or value < 0:
            self._stop_sync(knob_name, "telemetry became unavailable or invalid.")
            return
        if value == state["target"]:
            self._finish_sync(knob_name, value)
            return
        if value == state["last_value"]:
            self._stop_sync(knob_name, "telemetry value did not change.")
            return
        self._sync_next_pulse(knob_name, generation)

    def _finish_sync(self, knob_name, value):
        self.sync_generations[knob_name] += 1
        self.syncs[knob_name] = None
        self.last_sync = "{} target reached: {}".format(knob_name, value)
        self.sync_status = "{} synchronized".format(knob_name)
        print("[{}] Target reached: {}".format(knob_name, value))
        self._update_dashboard()

    def _stop_sync(self, knob_name, reason, show_console=True):
        state = self.syncs[knob_name]
        if state is None:
            return
        self.sync_generations[knob_name] += 1
        self._release_output(self.config["vjoy_outputs"][state["output"]])
        self.syncs[knob_name] = None
        self.sync_status = "{} sync stopped: {}".format(knob_name, reason)
        if show_console:
            print("[{}] Sync stopped: {}".format(knob_name, reason))
        self.notice = self.sync_status
        self._update_dashboard()

    def _sync_failure(self, knob_name, reason):
        self.last_sync = "{}: not synchronized".format(knob_name)
        self.sync_status = "{} sync stopped: {}".format(knob_name, reason)
        self.notice = self.sync_status
        print("[{}] Sync stopped: {}".format(knob_name, reason))
        self._update_dashboard()

    def _cancel_all_syncs(self, reason):
        for knob_name in KNOBS:
            if self.syncs[knob_name] is not None:
                self._stop_sync(knob_name, reason)
        self._release_all_outputs()

    def _refresh_dashboard(self):
        if self.closing:
            return
        self._update_dashboard()
        self._schedule(400, self._refresh_dashboard)

    def _update_dashboard(self):
        if not hasattr(self, "connection_labels"):
            return
        try:
            wheel_connected = self.wheel_joystick is not None and self.wheel_joystick.get_init()
        except Exception:
            wheel_connected = False
        iracing_connected = self._iracing_connected()
        vjoy_connected = self.vjoy is not None
        for key, connected in (
            ("wheel", wheel_connected),
            ("iracing", iracing_connected),
            ("vjoy", vjoy_connected),
        ):
            dot, state = self.connection_labels[key]
            color = COLORS["green"] if connected else COLORS["red"]
            state.configure(text="Connected" if connected else "Disconnected", fg=color)
            dot.configure(fg=color)
        self.wheel_name_label.configure(text="Detected wheel: " + (self.wheel_name or "—"))

        for knob_name, telemetry_name in (("TC", "dcTractionControl"), ("ABS", "dcABS")):
            value = self._telemetry_value(telemetry_name)
            self.telemetry_labels[knob_name].configure(text=str(value) if value is not None else "Unavailable")
        track = self._is_on_track()
        self.track_label.configure(
            text="Track status: " + ("On track" if track is True else "Off track" if track is False else "Unavailable")
        )
        self.sync_status_label.configure(text=self.sync_status)
        self.last_sync_label.configure(text=self.last_sync)
        if self.notice:
            self.notice_label.configure(text=self.notice)
        elif self.config_error:
            self.notice_label.configure(text=self.config_error)
        elif not self.config["mappings_configured"] or not self.mappings_confirmed_var.get():
            self.notice_label.configure(
                text="Synchronization disabled: complete and save both physical knob maps."
            )
        else:
            self.notice_label.configure(text="")
        if hasattr(self, "dirty_label") and not self.dirty and self.dirty_label.cget("text") == "Unsaved changes":
            self.dirty_label.configure(text="")

    def shutdown(self):
        if self.closing:
            return
        self.closing = True
        for callback_id in list(self.pending_callbacks):
            try:
                self.root.after_cancel(callback_id)
            except tk.TclError:
                pass
        self.pending_callbacks.clear()
        self._release_all_outputs()
        if self.dirty:
            try:
                updated = self._collect_config(mappings_configured=self.mappings_confirmed_var.get())
                if validate_config(updated) is None:
                    self._write_config(updated)
            except ValueError:
                pass
        for instance in self.joysticks.values():
            try:
                instance["device"].quit()
            except Exception:
                pass
        if pygame is not None:
            try:
                pygame.joystick.quit()
            except Exception:
                pass
        if self.sdk is not None and hasattr(self.sdk, "shutdown"):
            try:
                self.sdk.shutdown()
            except Exception:
                pass
        self.root.destroy()


def main():
    root = tk.Tk()
    IrasyncApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
