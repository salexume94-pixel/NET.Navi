"""Optional email signup links; this module has no mailbox integration."""
from dataclasses import dataclass
import tkinter as tk
from tkinter import messagebox
import webbrowser

BG, PANEL, FG, MUTED, ACCENT = "#17191d", "#202227", "#e4e5e7", "#aeb2ba", "#749cf2"
FONT = ("Segoe UI", 10)
# Provider-owned direct signup endpoints only; no tracking parameters.
# Google Account Help: https://support.google.com/accounts/answer/27441
# Microsoft Support: https://support.microsoft.com/en-us/accounts-billing/manage/how-to-sign-in-to-hotmail
PROVIDERS = ("Gmail", "Outlook")
NO_MAILBOX = "No mailbox connected"


def signup_url(provider):
    if provider == "Gmail":
        return "https://accounts.google.com/signup"
    if provider == "Outlook":
        return "https://signup.live.com/"
    raise ValueError("Select an available email provider.")


@dataclass(frozen=True)
class SignupResult:
    state: str
    message: str


def open_signup(provider, *, authorize, opener=None, url=None):
    """Open only the exact provider-owned signup page after fresh approval.

    The browser acts separately from Ella; successfully issuing an open request
    neither proves the page loaded nor creates or connects a mailbox.
    """
    try:
        expected = signup_url(provider)
    except ValueError:
        return SignupResult("refused", "Choose Gmail or Outlook first.")
    if url is not None and url != expected:
        return SignupResult("refused", "Unrecognized signup address. Nothing opened.")
    try:
        if not callable(authorize) or authorize(provider, expected) is not True:
            return SignupResult("cancelled", "Cancelled. Nothing opened.")
    except Exception:
        return SignupResult("refused", "Authorization could not be verified. Nothing opened.")
    if opener is None:
        opener = webbrowser.open_new_tab
    try:
        launched = opener(expected)
    except Exception:
        launched = False
    if launched is not True:
        return SignupResult("error", "Browser could not be opened. No mailbox connected.")
    return SignupResult("requested", f"{provider} signup requested in your browser. No mailbox connected.")


def build_inbox(parent, *, on_status=lambda s: None, authorize=None, opener=None, on_result=None):
    """Create a lightweight chooser without any I/O or persistent state."""
    panel = tk.Frame(parent, bg=BG)
    panel.columnconfigure(0, weight=1)
    card = tk.Frame(panel, bg=PANEL, padx=22, pady=20)
    card.grid(row=0, column=0, sticky="ew", padx=20, pady=20)
    card.columnconfigure(0, weight=1)

    def label(text, row, *, color=FG, font=FONT, pad=(0, 8)):
        widget = tk.Label(card, text=text, bg=PANEL, fg=color, font=font,
                          justify="left", anchor="w", wraplength=560)
        widget.grid(row=row, column=0, sticky="ew", pady=pad)

    label("Inbox", 0, font=("Segoe UI", 20, "bold"))
    label(NO_MAILBOX, 1, color=ACCENT, font=("Segoe UI", 12, "bold"))
    label("Choose a free personal email provider and open its official account signup page in your browser.", 2)
    label("Ella does not create an account, read or send email, or collect passwords, verification codes or API keys. Complete account setup yourself in the browser. This is not a mailbox connection.", 3, color=MUTED)
    selection = tk.StringVar(master=card, value="")
    result_message = tk.StringVar(master=card, value="Select a provider to continue.")
    choices = tk.Frame(card, bg=PANEL)
    choices.grid(row=4, column=0, sticky="ew", pady=(6, 12))
    for provider in PROVIDERS:
        tk.Radiobutton(choices, text=provider, variable=selection, value=provider,
                       bg=PANEL, fg=FG, activebackground=PANEL, activeforeground=FG,
                       selectcolor=BG, font=FONT, anchor="w").pack(side="left", padx=(0, 24))

    def confirm(provider, url):
        if authorize is not None:
            return authorize(provider, url)
        return messagebox.askyesno(
            "Open official signup page?",
            f"Open {provider} signup in your default browser?\n\n{url}\n\n"
            "This opens one page only. Ella will not create or connect an account.",
            parent=panel.winfo_toplevel(),
        )

    def perform():
        result = open_signup(selection.get(), authorize=confirm, opener=opener)
        result_message.set(result.message)
        on_status(result.message)
        if on_result is not None:
            on_result(result)

    button = tk.Button(card, text="Open signup page", command=perform, state="disabled",
                       bg=ACCENT, fg=BG, activebackground="#a1bbf7", activeforeground=BG,
                       relief="flat", padx=16, pady=7, font=("Segoe UI", 10, "bold"))
    button.grid(row=5, column=0, sticky="w", pady=(0, 12))

    def selected(*_):
        button.configure(state="normal" if selection.get() in PROVIDERS else "disabled")
        result_message.set("Nothing opens until you confirm.")

    selection.trace_add("write", selected)
    tk.Label(card, textvariable=result_message, bg=PANEL, fg=MUTED, font=FONT,
             anchor="w", justify="left", wraplength=560).grid(row=6, column=0, sticky="ew")
    return panel
