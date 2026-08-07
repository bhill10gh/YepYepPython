#!/usr/bin/env python3
"""
YepYepFlat - SQLite query tool

Features:
  * Open any SQLite database file
  * Per-field dropdowns (all distinct values) + listbox filters (no duplicates)
  * Build conditional WHERE clauses joined with AND/OR
  * Run queries, view results in a sortable, multi-select table
  * Open selected result rows as new Chrome tabs (capped by max tabs setting)
  * Max tabs configured in UI, absolute maximum enforced from config.json
"""

import json
import os
import sqlite3
import subprocess
import sys
import time
import webbrowser
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
from tkinterdnd2 import DND_FILES, TkinterDnD, COPY, REFUSE_DROP

APP_NAME = "YepYepFlat"
CONFIG_FILE = "config.json"
NULL_DISPLAY = "(NULL)"
HISTORY_FILE = "sql_history.json"
HISTORY_MAX = 200

DEFAULT_CONFIG = {
    "absolute_max_tabs": 20,
    "default_max_tabs": 10,
    "last_database_path": "",
    "chrome_path": "",
}


def app_dir():
    """Folder where the application lives (exe folder when frozen)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def config_path():
    return os.path.join(app_dir(), CONFIG_FILE)


def history_dir():
    """User's Windows app-data folder for this app."""
    base = os.environ.get("APPDATA", os.path.expanduser("~"))
    d = os.path.join(base, APP_NAME)
    os.makedirs(d, exist_ok=True)
    return d


def history_path():
    return os.path.join(history_dir(), HISTORY_FILE)


def load_history():
    """Load SQL history from JSON file. Returns list of {ts, sql} dicts (newest first)."""
    try:
        with open(history_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, list):
            return [h for h in data if isinstance(h, dict) and "ts" in h and "sql" in h]
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    except Exception as e:
        print("Warning: could not read history:", e)
    return []


def save_history(history):
    """Save SQL history list to JSON file."""
    try:
        with open(history_path(), "w", encoding="utf-8") as fh:
            json.dump(history, fh, indent=2)
    except Exception as e:
        print("Warning: could not write history:", e)


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(config_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            cfg.update({k: v for k, v in data.items() if k in DEFAULT_CONFIG})
    except FileNotFoundError:
        # First run: create the config file next to the app/exe.
        save_config(cfg)
    except Exception as e:
        print("Warning: could not read config:", e)
    # Clamp values
    try:
        cfg["absolute_max_tabs"] = max(1, int(cfg.get("absolute_max_tabs", 20)))
    except (TypeError, ValueError):
        cfg["absolute_max_tabs"] = 20
    try:
        cfg["default_max_tabs"] = max(1, int(cfg.get("default_max_tabs", 10)))
    except (TypeError, ValueError):
        cfg["default_max_tabs"] = 10
    cfg["default_max_tabs"] = min(cfg["default_max_tabs"], cfg["absolute_max_tabs"])
    return cfg


def save_config(cfg):
    try:
        with open(config_path(), "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2)
    except Exception as e:
        print("Warning: could not write config:", e)


def find_chrome():
    candidates = [
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                     "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                     "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""),
                     "Google", "Chrome", "Application", "chrome.exe"),
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


def launch_chrome(chrome_path, urls):
    """Open each URL in a new Chrome incognito window. Returns name of browser used."""
    path = chrome_path if chrome_path and os.path.isfile(chrome_path) else find_chrome()
    if path:
        try:
            subprocess.Popen([path, "--incognito"] + urls)
            return "Chrome (incognito)"
        except Exception:
            pass
    for u in urls:
        try:
            webbrowser.open_new_tab(u)
        except Exception:
            pass
    return "default browser"


class FieldRow:
    """One filter row: a dropdown of all distinct values + a listbox of chosen values."""

    def __init__(self, parent, app, table, col_name):
        self.parent = parent
        self.app = app
        self.table = table
        self.col_name = col_name
        self.raw_values = []       # raw DB values, parallel to combo display strings
        self.selected_raw = []     # raw values currently in the listbox

        self.frame = ttk.LabelFrame(parent, text=f" {col_name} ", padding=4)
        self.frame.columnconfigure(0, weight=1)

        self.combo_var = tk.StringVar()
        self.combo = ttk.Combobox(self.frame, textvariable=self.combo_var, width=42)
        self.combo.grid(row=0, column=0, sticky="ew", padx=(0, 4), pady=(0, 4))
        self.combo.bind("<Return>", lambda e: self.add_value())

        self.add_btn = ttk.Button(self.frame, text="Add", command=self.add_value, width=8)
        self.add_btn.grid(row=0, column=1, padx=2, pady=(0, 4))

        self.remove_btn = ttk.Button(self.frame, text="Remove", command=self.remove_value, width=9)
        self.remove_btn.grid(row=0, column=2, padx=(2, 0), pady=(0, 4))

        self.match_type_var = tk.StringVar(value="Equals")
        self.match_type_combo = ttk.Combobox(self.frame, textvariable=self.match_type_var,
                                             state="readonly", width=11,
                                             values=("Equals", "Contains", "Begins with", "Ends with"))
        self.match_type_combo.grid(row=0, column=3, padx=(4, 0), pady=(0, 4))

        self.listbox = tk.Listbox(self.frame, height=3, exportselection=False,
                                  selectmode="extended", activestyle="dotbox")
        self.listbox.grid(row=1, column=0, columnspan=4, sticky="ew")

        self.scrollbar = ttk.Scrollbar(self.frame, orient="vertical", command=self.listbox.yview)
        self.scrollbar.grid(row=1, column=4, sticky="ns")
        self.listbox.configure(yscrollcommand=self.scrollbar.set)

    def load_values(self, conn):
        """Populate the dropdown with all distinct values for this column."""
        q = f'SELECT DISTINCT "{self.col_name}" AS v FROM "{self.table}" ORDER BY v COLLATE NOCASE'
        try:
            cur = conn.execute(q)
            self.raw_values = [r[0] for r in cur.fetchall()]
        except Exception as e:
            self.raw_values = []
            self.app.append_status(f"Could not load values for '{self.col_name}': {e}")
            return
        display = [NULL_DISPLAY if v is None else str(v) for v in self.raw_values]
        self.combo.configure(values=display)

    def _display_of(self, raw):
        return NULL_DISPLAY if raw is None else str(raw)

    def add_value(self):
        disp = self.combo_var.get().strip()
        if not disp:
            return
        raw = None if disp == NULL_DISPLAY else disp
        if raw in self.selected_raw:
            self.app.append_status(f"'{self.col_name}': '{disp}' is already in the list - duplicates not allowed.")
            return
        self.selected_raw.append(raw)
        self.listbox.insert("end", self._display_of(raw))
        self.app.append_status(f"'{self.col_name}': added filter value '{disp}'.")

    def remove_value(self):
        sel = list(self.listbox.curselection())
        if not sel:
            self.app.append_status(f"'{self.col_name}': select a value in the list first.")
            return
        removed = []
        for idx in reversed(sel):
            removed.append(self.selected_raw[idx])
            self.listbox.delete(idx)
            del self.selected_raw[idx]
        self.app.append_status(f"'{self.col_name}': removed {len(removed)} filter value(s).")

    def clear(self):
        self.selected_raw = []
        self.listbox.delete(0, "end")

    def has_selection(self):
        return bool(self.selected_raw)

    def build_condition(self):
        """Build a SQL condition for this field's selected values (OR within the field)."""
        col = f'"{self.col_name}"'
        match_type = self.match_type_var.get()
        clauses = []
        for raw in self.selected_raw:
            if raw is None:
                clauses.append(f"{col} IS NULL")
            else:
                safe = str(raw).replace("'", "''")
                if match_type == "Contains":
                    clauses.append(f"{col} LIKE '%{safe}%'")
                elif match_type == "Begins with":
                    clauses.append(f"{col} LIKE '{safe}%'")
                elif match_type == "Ends with":
                    clauses.append(f"{col} LIKE '%{safe}'")
                else:  # Equals
                    clauses.append(f"{col} = '{safe}'")
        if len(clauses) == 1:
            return clauses[0]
        return "(" + " OR ".join(clauses) + ")"


class YepYepApp:
    def __init__(self, root):
        self.root = root
        self.config = load_config()
        self.db_path = None
        self.conn = None
        self.table_names = []
        self.field_rows = []
        self.result_headers = []
        self.url_col_index = None
        self.sort_state = {}
        self.history = load_history()

        root.title(f"{APP_NAME} - SQLite Query Tool")
        root.geometry("1200x860")
        root.minsize(920, 620)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(4, weight=1)

        self._build_ui()
        self._refresh_history_combo()
        self.append_status("Ready. Open a SQLite database file (or it will auto-open the last one).")

        # Populate the db path entry with the last used database and auto-open if it exists
        last = self.config.get("last_database_path", "")
        if last:
            self.db_path_var.set(last)
        if last and os.path.isfile(last):
            self.open_db_path(last, announce=False)

    # ---------------------------------------------------------------- UI ----
    def _build_ui(self):
        # ---- top bar: db path input, browse, table picker, AND/OR picker
        top = ttk.Frame(self.root, padding=(10, 8))
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(3, weight=1)

        # Database path input box with drag-and-drop support
        ttk.Label(top, text="Database:").grid(row=0, column=0, padx=(0, 4))
        self.db_path_var = tk.StringVar()
        self.db_entry = ttk.Entry(top, textvariable=self.db_path_var, width=40)
        self.db_entry.grid(row=0, column=1, sticky="ew", padx=(0, 4))
        self.db_entry.bind("<Return>", self.open_db_from_entry)
        # Enable drag-and-drop: only .db files are accepted
        self.db_entry.drop_target_register(DND_FILES)
        self.db_entry.dnd_bind("<<Drop>>", self.on_db_drop)

        self.browse_btn = ttk.Button(top, text="Browse...", command=self.choose_db)
        self.browse_btn.grid(row=0, column=2, padx=(4, 10))

        ttk.Label(top, text="Table:").grid(row=0, column=3, padx=(4, 4))
        self.table_var = tk.StringVar()
        self.table_combo = ttk.Combobox(top, textvariable=self.table_var,
                                        state="readonly", width=28)
        self.table_combo.grid(row=0, column=4, sticky="ew", padx=(0, 10))
        self.table_combo.bind("<<ComboboxSelected>>", self.on_table_change)

        ttk.Label(top, text="Combine fields with:").grid(row=0, column=5, padx=(4, 4))
        self.operator_var = tk.StringVar(value="AND")
        self.operator_combo = ttk.Combobox(top, textvariable=self.operator_var,
                                           state="readonly", width=6,
                                           values=("AND", "OR"))
        self.operator_combo.grid(row=0, column=6, padx=(0, 4))

        self.db_label_var = tk.StringVar(value="No database loaded")
        self.db_label = ttk.Label(top, textvariable=self.db_label_var, foreground="#555")
        self.db_label.grid(row=1, column=0, columnspan=7, sticky="w", pady=(6, 0))

        # ---- fields panel (scrollable)
        fields_container = ttk.LabelFrame(self.root, text=" Field conditions - pick values per field ", padding=4)
        fields_container.grid(row=1, column=0, sticky="nsew", padx=10, pady=(6, 0))
        fields_container.columnconfigure(0, weight=1)
        fields_container.rowconfigure(0, weight=1)

        self.fields_canvas = tk.Canvas(fields_container, height=205, highlightthickness=0)
        vbar = ttk.Scrollbar(fields_container, orient="vertical", command=self.fields_canvas.yview)
        self.fields_canvas.configure(yscrollcommand=vbar.set)
        self.fields_canvas.grid(row=0, column=0, sticky="nsew")
        vbar.grid(row=0, column=1, sticky="ns")

        self.fields_frame = ttk.Frame(self.fields_canvas)
        self.fields_window = self.fields_canvas.create_window((0, 0), window=self.fields_frame, anchor="nw")
        self.fields_frame.bind("<Configure>", self._on_fields_configure)
        self.fields_canvas.bind("<Configure>", self._on_canvas_configure)
        self.fields_canvas.bind("<Enter>", self._canvas_enter)
        self.fields_canvas.bind("<Leave>", self._canvas_leave)

        # ---- action bar
        actions = ttk.Frame(self.root, padding=(10, 8))
        actions.grid(row=2, column=0, sticky="ew")

        self.run_btn = ttk.Button(actions, text="Get Results", command=self.run_query, width=16)
        self.run_btn.pack(side="left")

        self.clear_btn = ttk.Button(actions, text="Clear All Filters", command=self.clear_all_filters)
        self.clear_btn.pack(side="left", padx=(8, 0))

        self.summary_var = tk.StringVar(value="")
        ttk.Label(actions, textvariable=self.summary_var, foreground="#0a6",
                  font=("Segoe UI", 10, "bold")).pack(side="left", padx=(24, 0))

        # ---- SQL editor
        sql_frame = ttk.LabelFrame(self.root, text=" SQL Editor - write and execute raw SQL ", padding=4)
        sql_frame.grid(row=3, column=0, sticky="ew", padx=10, pady=(0, 6))
        sql_frame.columnconfigure(0, weight=1)

        # History row
        hist_row = ttk.Frame(sql_frame)
        hist_row.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        hist_row.columnconfigure(1, weight=1)

        ttk.Label(hist_row, text="History:").grid(row=0, column=0, padx=(0, 4))
        self.history_var = tk.StringVar()
        self.history_combo = ttk.Combobox(hist_row, textvariable=self.history_var,
                                          state="readonly", width=50)
        self.history_combo.grid(row=0, column=1, sticky="ew", padx=(0, 4))
        self.history_combo.bind("<<ComboboxSelected>>", self.on_history_select)

        self.history_load_btn = ttk.Button(hist_row, text="Load", command=self.load_history_sql, width=8)
        self.history_load_btn.grid(row=0, column=2, padx=(0, 4))

        self.history_clear_btn = ttk.Button(hist_row, text="Clear History", command=self.clear_history, width=12)
        self.history_clear_btn.grid(row=0, column=3)

        # Column names row
        col_row = ttk.Frame(sql_frame)
        col_row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        col_row.columnconfigure(1, weight=1)

        ttk.Label(col_row, text="Columns:").grid(row=0, column=0, padx=(0, 4))
        self.col_var = tk.StringVar()
        self.col_combo = ttk.Combobox(col_row, textvariable=self.col_var,
                                      state="readonly", width=50)
        self.col_combo.grid(row=0, column=1, sticky="ew", padx=(0, 4))

        self.col_inject_btn = ttk.Button(col_row, text="Inject", command=self.inject_column, width=8)
        self.col_inject_btn.grid(row=0, column=2)

        # SQL keywords row
        kw_row = ttk.Frame(sql_frame)
        kw_row.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        kw_row.columnconfigure(1, weight=1)

        ttk.Label(kw_row, text="Keywords:").grid(row=0, column=0, padx=(0, 4))
        self.kw_var = tk.StringVar()
        self.kw_combo = ttk.Combobox(kw_row, textvariable=self.kw_var,
                                     state="readonly", width=50,
                                     values=("Select", "From", "Where", "Delete", "Insert", "Update",
                                             "and", "or", "like", "null", "not", "=", "'", "(", ")", "%"))
        self.kw_combo.grid(row=0, column=1, sticky="ew", padx=(0, 4))

        self.kw_inject_btn = ttk.Button(kw_row, text="Inject", command=self.inject_keyword, width=8)
        self.kw_inject_btn.grid(row=0, column=2)

        # SQL text area
        self.sql_text = scrolledtext.ScrolledText(sql_frame, height=4, wrap="word",
                                                    font="Consolas 9", state="normal")
        self.sql_text.grid(row=3, column=0, sticky="ew", padx=(0, 6))

        sql_btn_frame = ttk.Frame(sql_frame)
        sql_btn_frame.grid(row=3, column=1, sticky="ns")

        self.sql_exec_btn = ttk.Button(sql_btn_frame, text="Execute SQL", command=self.execute_sql, width=14)
        self.sql_exec_btn.pack(side="top", pady=(0, 4))

        self.sql_clear_btn = ttk.Button(sql_btn_frame, text="Clear", command=self.clear_sql, width=14)
        self.sql_clear_btn.pack(side="top")

        # ---- results table
        results_frame = ttk.LabelFrame(
            self.root, text=" Results - hold Ctrl/Shift and click to select multiple rows ", padding=4)
        results_frame.grid(row=4, column=0, sticky="nsew", padx=10, pady=(0, 6))
        results_frame.columnconfigure(0, weight=1)
        results_frame.rowconfigure(0, weight=1)

        self.tree = ttk.Treeview(results_frame, show="headings", selectmode="extended")
        tree_ys = ttk.Scrollbar(results_frame, orient="vertical", command=self.tree.yview)
        tree_xs = ttk.Scrollbar(results_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=tree_ys.set, xscrollcommand=tree_xs.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        tree_ys.grid(row=0, column=1, sticky="ns")
        tree_xs.grid(row=1, column=0, sticky="ew")

        # ---- bottom bar: max tabs + open in chrome
        bottom = ttk.Frame(self.root, padding=(10, 6))
        bottom.grid(row=5, column=0, sticky="ew")

        abs_max = self.config.get("absolute_max_tabs", 20)
        dflt = self.config.get("default_max_tabs", 10)
        self.max_tabs_var = tk.IntVar(value=max(1, min(dflt, abs_max)))

        ttk.Label(bottom, text="Max tabs:").pack(side="left")
        self.max_tabs_spin = ttk.Spinbox(bottom, from_=1, to=abs_max,
                                         textvariable=self.max_tabs_var, width=6)
        self.max_tabs_spin.pack(side="left", padx=(4, 8))

        ttk.Label(bottom, text=f"(absolute max from config: {abs_max})",
                  foreground="#888").pack(side="left", padx=(0, 16))

        self.chrome_btn = ttk.Button(bottom, text="Open Selected in Chrome (Incognito)",
                                     command=self.open_in_chrome)
        self.chrome_btn.pack(side="left")
        self.chrome_btn.state(["disabled"])

        # ---- status area
        status_frame = ttk.LabelFrame(self.root, text=" Status ", padding=4)
        status_frame.grid(row=6, column=0, sticky="nsew", padx=10, pady=(0, 10))
        status_frame.columnconfigure(0, weight=1)
        status_frame.rowconfigure(0, weight=1)
        self.status_text = scrolledtext.ScrolledText(status_frame, height=6, wrap="word",
                                                     font="Consolas 9", state="normal")
        self.status_text.grid(row=0, column=0, sticky="nsew")

    # ------------------------------------------------------ canvas helpers ----
    def _on_fields_configure(self, _e):
        self.fields_canvas.configure(scrollregion=self.fields_canvas.bbox("all"))

    def _on_canvas_configure(self, e):
        self.fields_canvas.itemconfigure(self.fields_window, width=e.width)

    def _canvas_enter(self, _e):
        self.fields_canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    def _canvas_leave(self, _e):
        self.fields_canvas.unbind_all("<MouseWheel>")

    def _on_mousewheel(self, event):
        self.fields_canvas.yview_scroll(int(-event.delta / 120), "units")

    # ------------------------------------------------------------ database ----
    def choose_db(self):
        """Open a file dialog to pick a database file."""
        initial = self.config.get("last_database_path", "")
        path = filedialog.askopenfilename(
            title="Open SQLite Database",
            initialdir=os.path.dirname(initial) if initial else os.path.expanduser("~"),
            initialfile=os.path.basename(initial) if initial else "",
            filetypes=[("SQLite database", "*.db *.sqlite *.sqlite3"), ("All files", "*.*")],
        )
        if path:
            self.db_path_var.set(path)
            self.open_db_path(path, announce=True)

    def open_db_from_entry(self, event=None):
        """Open the database from the path typed/pasted in the entry box."""
        path = self.db_path_var.get().strip()
        if not path:
            return
        if not os.path.isfile(path):
            messagebox.showerror("Open Database", f"File not found:\n{path}")
            return
        self.open_db_path(path, announce=True)

    def on_db_drop(self, event):
        """Handle drag-and-drop onto the database path entry. Only .db files are accepted."""
        raw = event.data.strip()
        # tkinterdnd2 on Windows wraps paths containing spaces in curly braces
        if raw.startswith("{") and raw.endswith("}"):
            raw = raw[1:-1]
        # If multiple files were dropped, only consider the first one
        if "} {" in raw:
            raw = raw.split("} {")[0]

        path = raw
        if not path.lower().endswith(".db"):
            self.append_status(
                f"Only .db files are allowed. Dropped file was: {os.path.basename(path)}"
            )
            return REFUSE_DROP
        if not os.path.isfile(path):
            self.append_status(f"File not found: {path}")
            return REFUSE_DROP

        self.db_path_var.set(path)
        self.open_db_path(path, announce=True)
        return COPY

    def open_db_path(self, path, announce=True):
        try:
            conn = sqlite3.connect(path)
            conn.text_factory = str
        except Exception as e:
            msg = f"Could not open database:\n{path}\n\n{e}"
            if announce:
                messagebox.showerror("Open Database", msg)
            self.append_status(f"ERROR: {msg}")
            return

        if self.conn:
            self.conn.close()
        self.conn = conn
        self.db_path = path
        self.config["last_database_path"] = path
        save_config(self.config)
        self.db_path_var.set(path)
        self.db_label_var.set(f"Database: {path}")

        self.load_tables()
        self.append_status(f"Opened database: {path}")

    def load_tables(self):
        cur = self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view') "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        self.table_names = [r[0] for r in cur.fetchall()]
        if not self.table_names:
            self.append_status("No tables/views found in this database.")
            self.table_combo.configure(values=[])
            return
        self.table_combo.configure(values=self.table_names)
        chosen = "YepYep" if "YepYep" in self.table_names else self.table_names[0]
        self.table_var.set(chosen)
        self.rebuild_fields(chosen)

    def on_table_change(self, _event=None):
        table = self.table_var.get()
        if table and self.conn:
            self.rebuild_fields(table)

    def rebuild_fields(self, table):
        for child in self.fields_frame.winfo_children():
            child.destroy()
        self.field_rows = []
        self.fields_frame.columnconfigure(0, weight=1)
        self.fields_frame.columnconfigure(1, weight=1)

        cur = self.conn.execute(f'PRAGMA table_info("{table}")')
        cols = [r[1] for r in cur.fetchall()]
        if not cols:
            self.append_status(f"Table '{table}' has no columns.")
            return

        for i, col in enumerate(cols):
            row = FieldRow(self.fields_frame, self, table, col)
            row.frame.grid(row=i // 2, column=i % 2, sticky="ew", padx=6, pady=4)
            self.field_rows.append(row)
            self.root.update_idletasks()
            row.load_values(self.conn)

        self.chrome_btn.state(["disabled"])
        self.url_col_index = None
        self.result_headers = []
        self.tree.delete(*self.tree.get_children())

        # Populate column names dropdown for SQL editor with hardcoded values
        self.col_combo.configure(values=("YepYep", "Ethnicity", "Url", "Actor"))
        self.col_var.set("")

        self.append_status(f"Loaded {len(cols)} field(s) for table '{table}'.")

    # -------------------------------------------------------------- query ----
    def build_where(self):
        conditions = []
        for f in self.field_rows:
            if f.has_selection():
                conditions.append("(" + f.build_condition() + ")")
        if not conditions:
            return ""
        joiner = self.operator_var.get().strip() or "AND"
        return " WHERE " + f" {joiner} ".join(conditions)

    def run_query(self):
        if not self.conn or not self.table_var.get():
            self.append_status("Open a database file and choose a table first.")
            return

        table = self.table_var.get()
        where = self.build_where()
        sql = f'SELECT * FROM "{table}"' + where
        t0 = time.perf_counter()
        try:
            cur = self.conn.execute(sql)
            rows = cur.fetchall()
            headers = [d[0] for d in cur.description]
        except Exception as e:
            self.append_status(f"ERROR: {e}")
            self.append_status(f"SQL: {sql}")
            return
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        self.populate_tree(headers, rows)
        self.url_col_index = next((i for i, h in enumerate(headers) if h.lower() == "url"), None)

        if self.url_col_index is not None:
            self.chrome_btn.state(["!disabled"])
        else:
            self.chrome_btn.state(["disabled"])

        self.summary_var.set(f"{len(rows)} row(s) returned in {elapsed_ms:.0f} ms")
        self.append_status(f"Query OK in {elapsed_ms:.1f} ms - {len(rows)} row(s) returned.")
        self.append_status(f"SQL: {sql}")
        if self.url_col_index is None:
            self.append_status("Note: no 'Url' column found - 'Open Selected in Chrome' is disabled.")

    def populate_tree(self, headers, rows):
        self.tree.delete(*self.tree.get_children())
        self.tree["columns"] = headers
        self.result_headers = headers
        self.sort_state = {}

        widths = []
        for i, h in enumerate(headers):
            max_len = len(str(h))
            for r in rows[:150]:
                if i < len(r) and r[i] is not None:
                    v = str(r[i])
                    if len(v) > max_len:
                        max_len = len(v)
            widths.append(min(420, max(90, max_len * 8 + 26)))

        for i, h in enumerate(headers):
            self.tree.heading(h, text=h, command=lambda ci=i: self.sort_by(ci))
            self.tree.column(h, width=widths[i], anchor="w",
                             stretch=(i == len(headers) - 1))

        for r in rows:
            display = tuple("" if v is None else v for v in r)
            self.tree.insert("", "end", values=display)

    def sort_by(self, col_idx):
        if col_idx >= len(self.result_headers):
            return
        h = self.result_headers[col_idx]
        reverse = self.sort_state.get(col_idx, False)
        items = [(self.tree.set(rid, h), rid) for rid in self.tree.get_children("")]

        def key(pair):
            text = pair[0]
            try:
                return (1, float(text))
            except (ValueError, TypeError):
                return (0, text.casefold())

        items.sort(key=key, reverse=reverse)
        for idx, (_, rid) in enumerate(items):
            self.tree.move(rid, "", idx)
        self.sort_state[col_idx] = not reverse

    def clear_all_filters(self):
        for f in self.field_rows:
            f.clear()
        self.append_status("Cleared all field filters.")

    # -------------------------------------------------------------- sql editor ----
    def execute_sql(self):
        if not self.conn:
            self.append_status("Open a database file first.")
            return

        sql = self.sql_text.get("1.0", "end").strip()
        if not sql:
            self.append_status("Enter SQL to execute.")
            return

        t0 = time.perf_counter()
        try:
            cur = self.conn.execute(sql)
            if cur.description:
                rows = cur.fetchall()
                headers = [d[0] for d in cur.description]
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                self.populate_tree(headers, rows)
                self.url_col_index = next((i for i, h in enumerate(headers) if h.lower() == "url"), None)
                if self.url_col_index is not None:
                    self.chrome_btn.state(["!disabled"])
                else:
                    self.chrome_btn.state(["disabled"])
                self.summary_var.set(f"{len(rows)} row(s) returned in {elapsed_ms:.0f} ms")
                self.append_status(f"SQL OK in {elapsed_ms:.1f} ms - {len(rows)} row(s) returned.")
            else:
                self.conn.commit()
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                rowcount = cur.rowcount
                self.tree.delete(*self.tree.get_children())
                self.summary_var.set("")
                self.append_status(f"SQL OK in {elapsed_ms:.1f} ms - statement executed"
                                   + (f" ({rowcount} row(s) affected)." if rowcount is not None and rowcount >= 0 else "."))
        except Exception as e:
            self.append_status(f"ERROR: {e}")
            self.append_status(f"SQL: {sql}")
            return
        self.append_status(f"SQL: {sql}")

        # Save to history
        self._add_to_history(sql)

    def _add_to_history(self, sql):
        """Add SQL to history, save to JSON, and refresh dropdown."""
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        self.history.insert(0, {"ts": ts, "sql": sql})
        self.history = self.history[:HISTORY_MAX]
        save_history(self.history)
        self._refresh_history_combo()

    def _refresh_history_combo(self):
        """Update the history dropdown with current history entries."""
        display = [f"{h['ts']}  {h['sql'][:60]}" for h in self.history]
        self.history_combo.configure(values=display)
        if display:
            self.history_var.set(display[0])
        else:
            self.history_var.set("")

    def on_history_select(self, _event=None):
        """When a history item is selected in the dropdown, load it into the SQL area."""
        self.load_history_sql()

    def load_history_sql(self):
        """Load the selected history SQL into the SQL editor."""
        idx = self.history_combo.current()
        if idx < 0 or idx >= len(self.history):
            self.append_status("Select a history entry first.")
            return
        sql = self.history[idx]["sql"]
        self.sql_text.delete("1.0", "end")
        self.sql_text.insert("1.0", sql)
        self.append_status(f"Loaded history SQL from {self.history[idx]['ts']}.")

    def clear_history(self):
        """Clear all SQL history with confirmation."""
        if not self.history:
            self.append_status("History is already empty.")
            return
        if messagebox.askyesno("Clear History",
                               "Are you sure you want to clear all SQL history?\n\nThis cannot be undone."):
            self.history = []
            save_history(self.history)
            self._refresh_history_combo()
            self.append_status("SQL history cleared.")

    def inject_column(self):
        """Inject the selected column name at the cursor position."""
        col = self.col_var.get()
        if not col:
            self.append_status("Select a column name first.")
            return
        self._inject_text(col)

    def inject_keyword(self):
        """Inject the selected SQL keyword at the cursor position."""
        kw = self.kw_var.get()
        if not kw:
            self.append_status("Select a keyword first.")
            return
        self._inject_text(kw)

    def _inject_text(self, text):
        """Insert text at the cursor position, adding spaces around it if there's text before/after."""
        self.sql_text.focus_set()
        try:
            pos = self.sql_text.index("insert")
        except tk.TclError:
            pos = "1.0"
        before = self.sql_text.get("1.0", pos)
        after = self.sql_text.get(pos, "end-1c")

        # Determine if we need leading/trailing spaces
        lead = " " if before and not before.endswith((" ", "\n", "\t")) else ""
        trail = " " if after and not after.startswith((" ", "\n", "\t")) else ""

        insert_text = lead + text + trail
        self.sql_text.insert(pos, insert_text)
        self.append_status(f"Injected '{text}' at cursor.")

    def clear_sql(self):
        self.sql_text.delete("1.0", "end")
        self.append_status("SQL editor cleared.")

    # ---------------------------------------------------------------- misc ----
    def append_status(self, msg):
        self.status_text.configure(state="normal")
        self.status_text.insert("end", msg + "\n")
        self.status_text.see("end")
        self.status_text.configure(state="disabled")

    def open_in_chrome(self):
        if self.url_col_index is None:
            messagebox.showinfo("Open in Chrome", "The current result set has no 'Url' column.")
            return

        selected = self.tree.selection()
        if not selected:
            self.append_status("No rows selected in the results table.")
            return

        urls = []
        skipped = 0
        for iid in selected:
            vals = self.tree.item(iid, "values")
            if self.url_col_index < len(vals):
                raw = str(vals[self.url_col_index]).strip()
                if raw.lower().startswith(("http://", "https://")):
                    urls.append(raw)
                else:
                    skipped += 1

        if not urls:
            self.append_status("None of the selected rows contain an http(s) URL to open.")
            return

        try:
            max_tabs = self.max_tabs_var.get()
        except tk.TclError:
            max_tabs = self.config.get("default_max_tabs", 10)
        abs_max = self.config.get("absolute_max_tabs", 20)
        max_tabs = min(max(max_tabs, 1), abs_max)

        if len(urls) > max_tabs:
            urls = urls[:max_tabs]
            self.append_status(f"Selected rows contained {len(selected)} URL(s) - limited to {max_tabs} tab(s).")

        method = launch_chrome(self.config.get("chrome_path", "") or "", urls)
        msg = f"Opened {len(urls)} tab(s) in {method}."
        if skipped:
            msg += f" Skipped {skipped} row(s) without an http(s) URL."
        self.append_status(msg)

    def on_close(self):
        save_config(self.config)
        if self.conn:
            self.conn.close()
        self.root.destroy()


def main():
    root = TkinterDnD.Tk()
    app = YepYepApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
