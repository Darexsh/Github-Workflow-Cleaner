
import tkinter as tk
from tkinter import ttk, messagebox
import subprocess
import threading
import shutil
import queue
import json
import re
import webbrowser
import os

from datetime import datetime, timedelta, timezone


# ============================================================
# CONFIGURATION
# ============================================================

APP_NAME = "GitHub Workflow Cleaner"
WINDOW_SIZE = (900, 760)
MIN_WINDOW_SIZE = (720, 640)

GITHUB_HOST = "github.com"
LOGIN_URL = "https://github.com/login/device"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

BACKGROUND = "#f3f6fb"
CARD_BACKGROUND = "#ffffff"
TEXT_COLOR = "#172033"
MUTED_COLOR = "#667085"
BORDER_COLOR = "#e2e8f0"
ACCENT_COLOR = "#3157d5"
LOG_BACKGROUND = "#111827"
LOG_FOREGROUND = "#e5e7eb"
DELETE_COLOR = "#b42332"


# ============================================================
# APPLICATION STATE
# ============================================================

events = queue.Queue()
cancel_event = threading.Event()

repositories = []
workflow_runs = []

loaded_repository = None
busy = False
authenticated = False
authenticated_username = None
login_process = None

gh_path = shutil.which("gh")


# ============================================================
# GITHUB CLI
# ============================================================

def run_gh(*args):
    if not gh_path:
        raise RuntimeError("GitHub CLI is not installed.")

    env = os.environ.copy()
    env["GH_PROMPT_DISABLED"] = "1"
    env["GH_NO_UPDATE_NOTIFIER"] = "1"
    env["NO_COLOR"] = "1"

    result = subprocess.run(
        [gh_path, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=NO_WINDOW,
        env=env,
        timeout=120
    )

    if result.returncode != 0:
        raise RuntimeError(
            result.stderr.strip()
            or result.stdout.strip()
            or "GitHub CLI command failed."
        )

    return result.stdout.strip()


def github_api(endpoint, *args):
    return run_gh(
        "api",
        "--hostname", GITHUB_HOST,
        endpoint,
        *args
    )


def parse_json_stream(output):
    """Decode consecutive JSON values, including pretty-printed objects."""
    decoder = json.JSONDecoder()
    values = []
    offset = 0

    while offset < len(output):
        while offset < len(output) and output[offset].isspace():
            offset += 1

        if offset == len(output):
            break

        value, offset = decoder.raw_decode(output, offset)
        values.append(value)

    return values


def emit(event, value=None):
    events.put((event, value))


def log(message):
    emit("log", message)


def set_status(message):
    emit("status", message)


def start_worker(function, *args):
    threading.Thread(
        target=function,
        args=args,
        daemon=True
    ).start()


# ============================================================
# AUTHENTICATION
# ============================================================

def check_authentication():
    global gh_path

    gh_path = shutil.which("gh")

    if not gh_path:
        emit("missing_gh")
        return

    log("Checking GitHub authentication...")
    set_status("Checking authentication...")

    try:
        username = github_api(
            "user",
            "--jq", ".login"
        )

        log(f"Authenticated as {username}.")
        emit("authenticated", username)

    except Exception:
        log("GitHub authentication required.")
        emit("login_required")


def login_worker():
    global login_process

    try:
        log("Starting GitHub browser authentication...")
        set_status("Waiting for GitHub login...")

        env = os.environ.copy()
        env.pop("GH_PROMPT_DISABLED", None)
        env["GH_NO_UPDATE_NOTIFIER"] = "1"
        env["NO_COLOR"] = "1"

        if not gh_path:
            raise RuntimeError("GitHub CLI is not installed.")

        login_process = subprocess.Popen(
            [
                gh_path,
                "auth", "login",
                "--hostname", GITHUB_HOST,
                "--git-protocol", "https",
                "--web"
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=NO_WINDOW,
            env=env
        )

        login_output = login_process.stdout
        if login_output is None:
            raise RuntimeError("Failed to capture GitHub login output.")

        for line in login_output:
            line = line.strip()

            if not line:
                continue

            log(line)

            match = re.search(
                r"\b[A-Z0-9]{4}-[A-Z0-9]{4}\b",
                line
            )

            if match:
                emit("device_code", match.group())

        return_code = login_process.wait()

        if return_code != 0:
            raise RuntimeError(
                "GitHub login failed or was cancelled."
            )

        log("GitHub login completed.")
        check_authentication()

    except Exception as error:
        log(f"LOGIN ERROR: {error}")
        emit("login_required")

    finally:
        login_process = None


def login():
    if busy:
        return

    set_busy(True)
    start_worker(login_worker)


def logout_worker(username):
    try:
        log(f"Logging out {username} from GitHub CLI...")
        set_status("Logging out of GitHub...")

        run_gh(
            "auth", "logout",
            "--hostname", GITHUB_HOST,
            "--user", username
        )

        log(f"Removed {username} from GitHub CLI on this computer.")
        emit("logged_out")

    except Exception as error:
        log(f"LOGOUT ERROR: {error}")
        set_status("GitHub logout failed.")

    finally:
        emit("finished")


def logout():
    if busy or not authenticated or not authenticated_username:
        return

    set_busy(True)
    start_worker(logout_worker, authenticated_username)


# ============================================================
# REPOSITORIES
# ============================================================

def load_repositories():
    try:
        set_status("Loading repositories...")
        log("Fetching accessible repositories...")

        output = github_api(
            "user/repos?per_page=100"
            "&affiliation=owner,collaborator,organization_member",
            "--paginate",
            "--jq", ".[].full_name"
        )

        result = sorted(
            set(output.splitlines()),
            key=str.lower
        )

        log(f"Loaded {len(result)} repositories.")
        emit("repositories", result)

    except Exception as error:
        log(f"ERROR: {error}")
        set_status("Repository loading failed.")
        emit("finished")


def refresh_repositories():
    if busy or not authenticated:
        return

    set_busy(True)
    start_worker(load_repositories)


def update_repository_dropdown(event=None):
    selected_owner = owner_var.get()

    if selected_owner == "All owners":
        values = repositories
    else:
        values = [
            repo for repo in repositories
            if repo.split("/")[0] == selected_owner
        ]

    repo_combo["values"] = values
    repo_var.set("")
    invalidate_runs()


def search_repositories(event=None):
    search = repo_var.get().lower()
    selected_owner = owner_var.get()

    values = [
        repo for repo in repositories
        if search in repo.lower()
        and (
            selected_owner == "All owners"
            or repo.split("/")[0] == selected_owner
        )
    ]

    repo_combo["values"] = values
    invalidate_runs()


def repository_selected(event=None):
    invalidate_runs()
    fetch_selected_repository()


# ============================================================
# WORKFLOW RUNS
# ============================================================

def invalidate_runs():
    global workflow_runs, loaded_repository

    workflow_runs = []
    loaded_repository = None

    total_var.set("0")
    success_var.set("0")
    failed_var.set("0")
    matching_var.set("0")

    workflow_combo["values"] = ["All workflows"]
    workflow_var.set("All workflows")

    delete_button.config(state="disabled")


def fetch_selected_repository():
    target = repo_var.get().strip()

    if busy:
        return

    if target not in repositories:
        messagebox.showwarning(
            "Invalid repository",
            "Select a repository from the dropdown.",
            parent=root
        )
        return

    invalidate_runs()
    set_busy(True)
    start_worker(fetch_workflow_runs, target)


def fetch_workflow_runs(target):
    try:
        set_status("Loading workflow runs...")
        log(f"Fetching workflow runs from {target}...")

        output = github_api(
            f"repos/{target}/actions/runs?per_page=100",
            "--paginate",
            "--jq", ".workflow_runs[]"
        )

        runs = []

        for value in parse_json_stream(output):
            if isinstance(value, list):
                runs.extend(value)
            else:
                runs.append(value)

        unique_runs = {
            run["id"]: run for run in runs
        }

        runs = list(unique_runs.values())

        runs.sort(
            key=lambda run: run.get("created_at", ""),
            reverse=True
        )

        log(f"Found {len(runs)} workflow runs.")
        emit("workflow_runs", (target, runs))

    except Exception as error:
        log(f"ERROR: {error}")
        set_status("Unable to load workflow runs.")
        emit("finished")


# ============================================================
# FILTERS
# ============================================================

def get_matching_runs():
    selected_workflow = workflow_var.get()
    mode = mode_var.get()

    runs = list(workflow_runs)

    if selected_workflow != "All workflows":
        runs = [
            run for run in runs
            if workflow_label(run) == selected_workflow
        ]

    if mode == "Failed runs":
        runs = [
            run for run in runs
            if run.get("conclusion") == "failure"
        ]

    elif mode == "Successful runs":
        runs = [
            run for run in runs
            if run.get("conclusion") == "success"
        ]

    elif mode == "Older than X days":
        days = int(amount_var.get())

        if days < 0:
            raise ValueError("Days cannot be negative.")

        cutoff = datetime.now(timezone.utc) - timedelta(
            days=days
        )

        runs = [
            run for run in runs
            if datetime.fromisoformat(
                run["created_at"].replace("Z", "+00:00")
            ) < cutoff
        ]

    elif mode == "Keep latest X runs":
        keep = int(amount_var.get())

        if keep < 0:
            raise ValueError("Amount cannot be negative.")

        runs = runs[keep:]

    # Do not attempt to delete active workflow runs.
    return [
        run for run in runs
        if run.get("status") == "completed"
    ]


def workflow_label(run):
    name = run.get("name") or "Unnamed workflow"
    workflow_id = run.get("workflow_id", "?")

    return f"{name} ({workflow_id})"


def update_preview(*args):
    if mode_var.get() == "Older than X days":
        amount_label.config(text="Days:")
        amount_entry.config(
            state="disabled" if busy else "normal"
        )

    elif mode_var.get() == "Keep latest X runs":
        amount_label.config(text="Keep:")
        amount_entry.config(
            state="disabled" if busy else "normal"
        )

    else:
        amount_label.config(text="Amount:")
        amount_entry.config(state="disabled")

    try:
        matching = get_matching_runs()
        matching_var.set(str(len(matching)))

        can_delete = (
            authenticated
            and not busy
            and loaded_repository == repo_var.get()
            and len(matching) > 0
        )

        delete_button.config(
            state="normal" if can_delete else "disabled"
        )

    except (ValueError, KeyError, TypeError):
        matching_var.set("Invalid")
        delete_button.config(state="disabled")


# ============================================================
# DELETION
# ============================================================

def confirm_deletion():
    if busy:
        return

    target = repo_var.get().strip()

    if target != loaded_repository:
        messagebox.showwarning(
            "Repository changed",
            "Reload the repository before deleting runs.",
            parent=root
        )
        return

    try:
        matching = get_matching_runs()

    except ValueError:
        messagebox.showwarning(
            "Invalid amount",
            "Enter a valid positive number or zero.",
            parent=root
        )
        return

    if not matching:
        return

    confirmed = messagebox.askyesno(
        "Confirm deletion",
        f"Repository:\n{target}\n\n"
        f"Workflow:\n{workflow_var.get()}\n\n"
        f"Deletion mode:\n{mode_var.get()}\n\n"
        f"Workflow runs to delete: {len(matching)}\n\n"
        "Associated logs and artifacts will also be deleted.\n\n"
        "This operation cannot be undone.\n\n"
        "Continue?",
        icon="warning",
        default="no",
        parent=root
    )

    if not confirmed:
        log("Deletion cancelled.")
        return

    cancel_event.clear()
    progress["value"] = 0

    set_busy(True, allow_cancel=True)

    start_worker(
        delete_workflow_runs,
        target,
        matching
    )


def delete_workflow_runs(target, runs):
    deleted = 0
    failed = 0
    deleted_ids = []

    try:
        total = len(runs)

        log("")
        log(f"Deleting {total} workflow runs from {target}...")

        for index, run in enumerate(runs, 1):

            if cancel_event.is_set():
                log("Deletion stopped by user.")
                break

            run_id = run["id"]
            run_name = run.get("name", "Unknown")

            set_status(f"Processing {index} of {total}")

            log(f"Deleting {run_name} - {run_id}...")

            try:
                github_api(
                    f"repos/{target}/actions/runs/{run_id}",
                    "-X", "DELETE"
                )

                deleted += 1
                deleted_ids.append(run_id)

                log(f"Deleted run {run_id}.")

            except Exception as error:
                failed += 1
                log(f"FAILED: {error}")

            emit("progress", index / total * 100)

        remaining = total - deleted - failed

        log("")
        log("Operation finished.")
        log(f"Deleted: {deleted}")
        log(f"Failed: {failed}")
        log(f"Not processed: {remaining}")

        emit(
            "deletion_result",
            (deleted, failed, remaining, deleted_ids)
        )

    finally:
        emit("finished")


def cancel_deletion():
    cancel_event.set()
    cancel_button.config(state="disabled")
    status_var.set("Stopping after current request...")


# ============================================================
# GUI STATE
# ============================================================

def set_busy(value, allow_cancel=False):
    global busy

    busy = value

    connected_state = (
        "normal" if authenticated and not value
        else "disabled"
    )

    combo_state = (
        "readonly" if authenticated and not value
        else "disabled"
    )

    owner_combo.config(state=combo_state)
    repo_combo.config(state=connected_state)
    workflow_combo.config(state=combo_state)
    mode_combo.config(state=combo_state)

    refresh_button.config(state=connected_state)
    load_button.config(state=connected_state)

    login_button.config(
        state="disabled" if value or authenticated
        else "normal"
    )
    logout_button.config(state=connected_state)

    cancel_button.config(
        state="normal" if allow_cancel
        else "disabled"
    )

    update_preview()


def update_statistics():
    total_var.set(str(len(workflow_runs)))

    success_var.set(str(sum(
        run.get("conclusion") == "success"
        for run in workflow_runs
    )))

    failed_var.set(str(sum(
        run.get("conclusion") == "failure"
        for run in workflow_runs
    )))

    update_preview()


def clear_log():
    log_box.config(state="normal")
    log_box.delete("1.0", tk.END)
    log_box.config(state="disabled")


def copy_log():
    root.clipboard_clear()
    root.clipboard_append(
        log_box.get("1.0", tk.END)
    )


def show_device_code(code):
    root.clipboard_clear()
    root.clipboard_append(code)

    webbrowser.open(LOGIN_URL)

    messagebox.showinfo(
        "GitHub authentication",
        f"Your GitHub device code:\n\n{code}\n\n"
        "The code has been copied to your clipboard.\n\n"
        "Complete authentication in your browser.",
        parent=root
    )


# ============================================================
# EVENT PROCESSING
# ============================================================

def process_events():
    global authenticated
    global authenticated_username
    global repositories
    global workflow_runs
    global loaded_repository

    try:
        while True:
            event, value = events.get_nowait()

            if event == "log":
                timestamp = datetime.now().strftime("%H:%M:%S")

                log_box.config(state="normal")

                log_box.insert(
                    tk.END,
                    f"[{timestamp}] {value}\n"
                )

                log_box.see(tk.END)
                log_box.config(state="disabled")

            elif event == "status":
                status_var.set(value)

            elif event == "progress":
                progress["value"] = value

            elif event == "missing_gh":
                authenticated = False
                authenticated_username = None

                auth_var.set("GitHub CLI not installed")
                auth_label.config(foreground="#b22222")

                set_busy(False)
                login_button.config(state="disabled")

                status_var.set("GitHub CLI required")

                if messagebox.askyesno(
                    "GitHub CLI required",
                    "GitHub CLI is not installed.\n\n"
                    "Open the download page?",
                    parent=root
                ):
                    webbrowser.open("https://cli.github.com/")

            elif event == "login_required":
                authenticated = False
                authenticated_username = None

                auth_var.set("Not logged in")
                auth_label.config(foreground="#b22222")

                set_busy(False)
                status_var.set("Please log in to GitHub.")

                if messagebox.askyesno(
                    "GitHub login",
                    "You are not authenticated with GitHub.\n\n"
                    "Log in now?",
                    parent=root
                ):
                    login()

            elif event == "device_code":
                show_device_code(value)

            elif event == "authenticated":
                authenticated = True
                authenticated_username = value

                auth_var.set(f"Connected as {value}")
                auth_label.config(foreground="#218838")

                set_busy(True)
                start_worker(load_repositories)

            elif event == "logged_out":
                authenticated = False
                authenticated_username = None
                repositories = []

                auth_var.set("Not logged in")
                auth_label.config(foreground="#b22222")

                owner_combo["values"] = ["All owners"]
                owner_var.set("All owners")
                repo_combo["values"] = []
                repo_var.set("")
                invalidate_runs()

                set_busy(False)
                status_var.set("Signed out of GitHub CLI on this computer.")

            elif event == "repositories":
                repositories = value

                owners = sorted(
                    {
                        repo.split("/")[0]
                        for repo in repositories
                    },
                    key=str.lower
                )

                owner_combo["values"] = [
                    "All owners", *owners
                ]

                owner_var.set("All owners")

                update_repository_dropdown()

                set_busy(False)

                status_var.set(
                    f"Ready - {len(repositories)} repositories"
                )

            elif event == "workflow_runs":
                loaded_repository, workflow_runs = value

                names = sorted(
                    {
                        workflow_label(run)
                        for run in workflow_runs
                    },
                    key=str.lower
                )

                workflow_combo["values"] = [
                    "All workflows", *names
                ]

                workflow_var.set("All workflows")

                set_busy(False)
                update_statistics()

                status_var.set(
                    f"Ready - {len(workflow_runs)} workflow runs"
                )

            elif event == "deletion_result":
                deleted, failed, remaining, deleted_ids = value

                deleted_ids = set(deleted_ids)

                workflow_runs = [
                    run for run in workflow_runs
                    if run["id"] not in deleted_ids
                ]

                update_statistics()

                status_var.set(
                    f"Deleted: {deleted} | Failed: {failed}"
                )

                messagebox.showinfo(
                    "Operation finished",
                    f"Deleted: {deleted}\n"
                    f"Failed: {failed}\n"
                    f"Not processed: {remaining}",
                    parent=root
                )

            elif event == "finished":
                set_busy(False)

    except queue.Empty:
        pass

    root.after(100, process_events)


# ============================================================
# CLOSE APPLICATION
# ============================================================

def close():
    if busy:
        messagebox.showwarning(
            "Operation running",
            "Please wait for the current operation to finish.",
            parent=root
        )
        return

    root.destroy()


# ============================================================
# BUILD GUI
# ============================================================

root = tk.Tk()
root.title(APP_NAME)
root.configure(bg=BACKGROUND)
root.resizable(True, True)
root.minsize(*MIN_WINDOW_SIZE)

style = ttk.Style(root)
if "clam" in style.theme_names():
    style.theme_use("clam")

style.configure(".", font=("Segoe UI", 9))
style.configure("TFrame", background=BACKGROUND)
style.configure("App.TFrame", background=BACKGROUND)
style.configure("Surface.TFrame", background=CARD_BACKGROUND)
style.configure(
    "TLabel",
    background=BACKGROUND,
    foreground=TEXT_COLOR,
    font=("Segoe UI", 9)
)
style.configure(
    "Surface.TLabel",
    background=CARD_BACKGROUND,
    foreground=TEXT_COLOR,
    font=("Segoe UI", 9)
)
style.configure(
    "Muted.Surface.TLabel",
    background=CARD_BACKGROUND,
    foreground=MUTED_COLOR,
    font=("Segoe UI", 8)
)
style.configure(
    "Title.TLabel",
    background=BACKGROUND,
    foreground=TEXT_COLOR,
    font=("Segoe UI", 20, "bold")
)
style.configure(
    "Subtitle.TLabel",
    background=BACKGROUND,
    foreground=MUTED_COLOR,
    font=("Segoe UI", 9)
)
style.configure(
    "Muted.TLabel",
    background=BACKGROUND,
    foreground=MUTED_COLOR,
    font=("Segoe UI", 9)
)
style.configure(
    "Eyebrow.TLabel",
    background=BACKGROUND,
    foreground=ACCENT_COLOR,
    font=("Segoe UI", 8, "bold")
)
style.configure(
    "Metric.TLabel",
    background=CARD_BACKGROUND,
    foreground=TEXT_COLOR,
    font=("Segoe UI", 18, "bold")
)
style.configure(
    "Card.TLabelframe",
    background=CARD_BACKGROUND,
    bordercolor=BORDER_COLOR,
    borderwidth=1,
    relief="solid"
)
style.configure(
    "Card.TLabelframe.Label",
    background=CARD_BACKGROUND,
    foreground="#475467",
    font=("Segoe UI", 8, "bold")
)
style.configure(
    "TButton",
    font=("Segoe UI", 9, "bold"),
    padding=(9, 5),
    relief="flat",
    borderwidth=0,
    background="#e9eef7",
    foreground=TEXT_COLOR
)
style.map(
    "TButton",
    background=[
        ("disabled", "#e9edf3"),
        ("pressed", "#d8e0ef"),
        ("active", "#dfe7f5")
    ],
    foreground=[("disabled", "#98a2b3")]
)
style.configure(
    "Accent.TButton",
    background=ACCENT_COLOR,
    foreground="#ffffff"
)
style.map(
    "Accent.TButton",
    background=[
        ("disabled", "#aebbe8"),
        ("pressed", "#2445b4"),
        ("active", "#284bc3")
    ],
    foreground=[("disabled", "#f4f6fc")]
)
style.configure(
    "TCombobox",
    font=("Segoe UI", 9),
    padding=(5, 3),
    fieldbackground=CARD_BACKGROUND,
    background=CARD_BACKGROUND,
    foreground=TEXT_COLOR,
    arrowcolor=MUTED_COLOR
)
style.map(
    "TCombobox",
    fieldbackground=[("disabled", "#f2f4f7"), ("readonly", CARD_BACKGROUND)],
    foreground=[("disabled", MUTED_COLOR)]
)
style.configure(
    "TEntry",
    font=("Segoe UI", 9),
    padding=(5, 3),
    fieldbackground=CARD_BACKGROUND,
    foreground=TEXT_COLOR
)
style.configure(
    "Horizontal.TProgressbar",
    troughcolor="#e7ecf4",
    background=ACCENT_COLOR,
    bordercolor=BACKGROUND,
    lightcolor=ACCENT_COLOR,
    darkcolor=ACCENT_COLOR
)
style.configure(
    "Vertical.TScrollbar",
    background="#374151",
    troughcolor="#1f2937",
    bordercolor=LOG_BACKGROUND,
    arrowcolor=LOG_FOREGROUND
)

main = ttk.Frame(root, padding=16, style="App.TFrame")
main.pack(fill="both", expand=True)


# Header

header = ttk.Frame(main, style="App.TFrame")
header.pack(fill="x", pady=(0, 10))

ttk.Label(
    header,
    text=APP_NAME,
    style="Title.TLabel"
).pack(anchor="w")

ttk.Label(
    header,
    text="Review runs and remove old workflow history across your repositories.",
    style="Subtitle.TLabel"
).pack(anchor="w", pady=(1, 0))


# Authentication

auth_frame = ttk.LabelFrame(
    main,
    text="GitHub Account",
    padding=9,
    style="Card.TLabelframe"
)
auth_frame.pack(fill="x", pady=(0, 8))

auth_var = tk.StringVar(value="Checking authentication...")

auth_label = ttk.Label(
    auth_frame,
    textvariable=auth_var,
    font=("Segoe UI", 9, "bold"),
    style="Surface.TLabel"
)
auth_label.pack(side="left")

login_button = ttk.Button(
    auth_frame,
    text="Login",
    command=login,
    style="Accent.TButton"
)
login_button.pack(side="right")

logout_button = ttk.Button(
    auth_frame,
    text="Logout",
    command=logout,
    state="disabled"
)
logout_button.pack(side="right", padx=(0, 8))


# Repository selection

repo_frame = ttk.LabelFrame(
    main,
    text="Repository",
    padding=10,
    style="Card.TLabelframe"
)
repo_frame.pack(fill="x", pady=(0, 8))

repo_fields = ttk.Frame(repo_frame, style="Surface.TFrame")
repo_fields.pack(fill="x", pady=(0, 7))
repo_fields.columnconfigure(0, weight=1)
repo_fields.columnconfigure(1, weight=2)

owner_field = ttk.Frame(repo_fields, style="Surface.TFrame")
owner_field.grid(row=0, column=0, sticky="ew", padx=(0, 8))

ttk.Label(
    owner_field,
    text="Owner / Organization",
    style="Muted.Surface.TLabel"
).pack(anchor="w", pady=(0, 2))

owner_var = tk.StringVar(value="All owners")

owner_combo = ttk.Combobox(
    owner_field,
    textvariable=owner_var,
    state="readonly"
)
owner_combo.pack(fill="x")

owner_combo.bind(
    "<<ComboboxSelected>>",
    update_repository_dropdown
)

repo_field = ttk.Frame(repo_fields, style="Surface.TFrame")
repo_field.grid(row=0, column=1, sticky="ew")

ttk.Label(
    repo_field,
    text="Repository (type to search)",
    style="Muted.Surface.TLabel"
).pack(anchor="w", pady=(0, 2))

repo_var = tk.StringVar()

repo_combo = ttk.Combobox(
    repo_field,
    textvariable=repo_var
)
repo_combo.pack(fill="x")

repo_combo.bind(
    "<KeyRelease>",
    search_repositories
)

repo_combo.bind(
    "<<ComboboxSelected>>",
    repository_selected
)

repo_combo.bind(
    "<Return>",
    lambda event: fetch_selected_repository()
)

repo_buttons = ttk.Frame(repo_frame, style="Surface.TFrame")
repo_buttons.pack(fill="x")

refresh_button = ttk.Button(
    repo_buttons,
    text="Refresh Repositories",
    command=refresh_repositories
)
refresh_button.pack(side="left")

load_button = ttk.Button(
    repo_buttons,
    text="Load Workflow Runs",
    command=fetch_selected_repository,
    style="Accent.TButton"
)
load_button.pack(side="right")


# Statistics

stats_frame = ttk.Frame(main, style="App.TFrame")
stats_frame.pack(fill="x", pady=(0, 8))

total_var = tk.StringVar(value="0")
success_var = tk.StringVar(value="0")
failed_var = tk.StringVar(value="0")
matching_var = tk.StringVar(value="0")


def create_stat(parent, title, variable, color):
    frame = ttk.LabelFrame(
        parent,
        text=title,
        padding=(8, 5),
        style="Card.TLabelframe"
    )

    frame.pack(
        side="left",
        fill="both",
        expand=True,
        padx=2
    )

    ttk.Label(
        frame,
        textvariable=variable,
        foreground=color,
        style="Metric.TLabel"
    ).pack()


create_stat(
    stats_frame, "Total runs", total_var, TEXT_COLOR
)

create_stat(
    stats_frame, "Successful", success_var, "#16845b"
)

create_stat(
    stats_frame, "Failed", failed_var, "#c0394b"
)

create_stat(
    stats_frame, "To delete", matching_var, "#b54708"
)


# Deletion filters

filter_frame = ttk.LabelFrame(
    main,
    text="Deletion Filters",
    padding=10,
    style="Card.TLabelframe"
)
filter_frame.pack(fill="x", pady=(0, 8))

filters_row = ttk.Frame(filter_frame, style="Surface.TFrame")
filters_row.pack(fill="x")
filters_row.columnconfigure(0, weight=5)
filters_row.columnconfigure(1, weight=4)
filters_row.columnconfigure(2, minsize=92)

workflow_field = ttk.Frame(filters_row, style="Surface.TFrame")
workflow_field.grid(row=0, column=0, sticky="ew", padx=(0, 8))

ttk.Label(
    workflow_field,
    text="Workflow",
    style="Muted.Surface.TLabel"
).pack(anchor="w", pady=(0, 2))

workflow_var = tk.StringVar(value="All workflows")

workflow_combo = ttk.Combobox(
    workflow_field,
    textvariable=workflow_var,
    values=["All workflows"],
    state="readonly"
)
workflow_combo.pack(fill="x")

workflow_combo.bind(
    "<<ComboboxSelected>>",
    update_preview
)

mode_field = ttk.Frame(filters_row, style="Surface.TFrame")
mode_field.grid(row=0, column=1, sticky="ew")

ttk.Label(
    mode_field,
    text="Deletion mode",
    style="Muted.Surface.TLabel"
).pack(anchor="w", pady=(0, 2))

mode_var = tk.StringVar(value="All runs")

mode_combo = ttk.Combobox(
    mode_field,
    textvariable=mode_var,
    state="readonly",
    values=[
        "All runs",
        "Failed runs",
        "Successful runs",
        "Older than X days",
        "Keep latest X runs"
    ]
)

mode_combo.pack(fill="x")

mode_combo.bind(
    "<<ComboboxSelected>>",
    update_preview
)

amount_field = ttk.Frame(filters_row, style="Surface.TFrame")
amount_field.grid(row=0, column=2, sticky="ew", padx=(8, 0))

amount_label = ttk.Label(
    amount_field,
    text="Amount:",
    style="Muted.Surface.TLabel"
)
amount_label.pack(anchor="w", pady=(0, 2))

amount_var = tk.StringVar(value="30")

amount_entry = ttk.Entry(
    amount_field,
    textvariable=amount_var,
    width=7
)
amount_entry.pack(fill="x")

amount_var.trace_add("write", update_preview)


# Delete button

delete_button = tk.Button(
    main,
    text="Delete Matching Workflow Runs",
    command=confirm_deletion,
    bg=DELETE_COLOR,
    fg="white",
    activebackground="#8e1c2a",
    activeforeground="white",
    disabledforeground="#cccccc",
    font=("Segoe UI", 11, "bold"),
    relief="flat",
    height=2,
    cursor="hand2",
    bd=0,
    highlightthickness=0
)
delete_button.pack(fill="x", pady=(0, 8))


# Output log

log_header = ttk.Frame(main, style="App.TFrame")
log_header.pack(fill="x", pady=(0, 3))

ttk.Label(
    log_header,
    text="Output Log",
    font=("Segoe UI", 9, "bold")
).pack(side="left")

ttk.Button(
    log_header,
    text="Clear",
    command=clear_log
).pack(side="right")

ttk.Button(
    log_header,
    text="Copy",
    command=copy_log
).pack(side="right", padx=5)

log_frame = ttk.Frame(main)
log_frame.pack(fill="both", expand=True)

scrollbar = ttk.Scrollbar(
    log_frame,
    style="Vertical.TScrollbar"
)
scrollbar.pack(side="right", fill="y")

log_box = tk.Text(
    log_frame,
    height=14,
    bg=LOG_BACKGROUND,
    fg=LOG_FOREGROUND,
    font=("Consolas", 9),
    relief="flat",
    state="disabled",
    wrap="word",
    padx=10,
    pady=6,
    borderwidth=0,
    highlightthickness=1,
    highlightbackground=BORDER_COLOR,
    highlightcolor=ACCENT_COLOR,
    insertbackground=LOG_FOREGROUND,
    selectbackground=ACCENT_COLOR,
    yscrollcommand=scrollbar.set
)
log_box.pack(side="left", fill="both", expand=True)

scrollbar.config(command=log_box.yview)


# Progress bar

progress = ttk.Progressbar(
    main,
    mode="determinate",
    maximum=100,
    style="Horizontal.TProgressbar"
)
progress.pack(fill="x", pady=(5, 5))


# Status bar

bottom = ttk.Frame(main)
status_var = tk.StringVar(value="Starting...")

ttk.Separator(main).pack(fill="x", pady=(3, 10))
bottom.pack(fill="x")

ttk.Label(
    bottom,
    textvariable=status_var,
    style="Muted.TLabel"
).pack(side="left")

ttk.Button(
    bottom,
    text="Close",
    command=close
).pack(side="right")

cancel_button = ttk.Button(
    bottom,
    text="Cancel",
    command=cancel_deletion,
    state="disabled"
)
cancel_button.pack(side="right", padx=8)


# ============================================================
# CENTER WINDOW AND START APPLICATION
# ============================================================

root.update_idletasks()

width = min(WINDOW_SIZE[0], root.winfo_screenwidth() - 40)
height = min(WINDOW_SIZE[1], root.winfo_screenheight() - 80)

x = (root.winfo_screenwidth() - width) // 2
y = (root.winfo_screenheight() - height) // 2

root.geometry(f"{width}x{height}+{x}+{y}")

root.protocol("WM_DELETE_WINDOW", close)

set_busy(True)

root.after(100, process_events)

root.after(
    300,
    lambda: start_worker(check_authentication)
)

root.mainloop()
