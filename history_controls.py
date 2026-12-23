"""Explicit typed-console controls for encrypted conversation history.

The caller owns routing and consent. Neither voice input nor model output may
call this module. Backup names are deliberately restricted to a private,
single-purpose directory; no caller-supplied paths are accepted.
"""
import os
from pathlib import Path
import re
import stat
import unicodedata

from local_history import MAX_USER, MAX_ASSISTANT
from recall_evidence import safe_text, private_like

_USAGE = ("History commands: /history list, /history edit N, /history delete N, "
          "/history backup NAME, /history restore NAME, /history search TEXT, /history read N. Turn numbers start at 1.")
_CANCELLED = "History action cancelled. No change was made."
_FAILED = "History action could not be verified. No automatic retry was attempted."
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}\Z", re.ASCII)
_RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])\Z", re.I | re.ASCII)
_NUMBER = re.compile(r"[1-9][0-9]{0,5}\Z", re.ASCII)


def _valid_name(name):
    if not _NAME.fullmatch(name) or _RESERVED.fullmatch(name):
        raise ValueError("Invalid backup name")
    return name + ".dat"


def _is_link_or_reparse(info):
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0)
                    & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)))


def _safe_directory(path, create):
    """Best-effort preflight for a trusted app directory on an ordinary FS.

    Check every existing ancestor rather than resolving links. Not a sandbox
    against a concurrent process with permission to replace the directory.
    """
    absolute = Path(path).absolute()
    if ".." in absolute.parts:
        raise ValueError("Invalid directory")
    for component in (*reversed(absolute.parents), absolute):
        try:
            info = component.lstat()
        except FileNotFoundError:
            if not create:
                raise
            component.mkdir()
            info = component.lstat()
        if _is_link_or_reparse(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError("Unsafe directory")
    return absolute


def _backup_path(private_dir, name, *, restore):
    filename = _valid_name(name)
    folder = _safe_directory(Path(private_dir) / "history-backups",
                             create=not restore)
    # Check differently-cased filesystem names before asking the store to
    # operate. These are aliases on case-insensitive Windows volumes.
    matches = [entry for entry in folder.iterdir()
               if entry.name.casefold() == filename.casefold()]
    destination = folder / filename
    if restore:
        if len(matches) != 1 or matches[0].name != filename:
            raise ValueError("Backup not found or name ambiguous")
        info = destination.lstat()
        if (_is_link_or_reparse(info) or not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1):
            raise ValueError("Unsafe backup")
        return destination, (info.st_dev, info.st_ino, info.st_size,
                             info.st_mtime_ns, info.st_ctime_ns)
    if matches or os.path.lexists(destination):
        raise FileExistsError("Backup already exists")
    return destination, None


def _private_text(value, is_sensitive):
    return value.lstrip().startswith("/") or bool(private_like(value,is_sensitive))


def _display(value, is_sensitive):
    if _private_text(value, is_sensitive):
        return "[Potentially sensitive text withheld]"
    # Do not emit escape sequences, bidi overrides, or other non-printable
    # terminal controls from conversation content.
    return "".join(char if char.isprintable() else repr(char)[1:-1]
                   for char in value)


def _show_turn(index, turn, is_sensitive, output_fn):
    output_fn(f"Turn {index + 1}")
    output_fn("  User: " + _display(turn["user"], is_sensitive))
    output_fn("  Assistant: " + _display(turn["assistant"], is_sensitive))


def _valid_edit(value, bound, is_sensitive):
    if (not isinstance(value, str) or not value.strip() or len(value) > bound
            or not safe_text(value,is_sensitive)
            or any(unicodedata.category(char).startswith("C")
                   for char in value)):
        return False
    try:
        value.encode("utf-8", "strict")
    except UnicodeError:
        return False
    return True


def _confirm(input_fn, prompt):
    return input_fn(prompt + " Type YES to confirm: ").strip().casefold() == "yes"


def handle_history_command(text, store, private_dir, is_sensitive,
                           input_fn=input, output_fn=print) -> bool:
    """Handle typed controls without contacting a model; return True if consumed.

    /history on and /history off remain the caller's consent controls. Other
    malformed /history commands are consumed rather than sent to the model.
    """
    parts = text.strip().split()
    if not parts or parts[0].casefold() != "/history":
        return False
    if len(parts) == 2 and parts[1].casefold() in ("on", "off"):
        return False
    if len(parts) < 2:
        output_fn(_USAGE)
        return True

    action = parts[1].casefold()
    mutation_started = False
    try:
        if action in ("search","read"):
            # Explicit recall is distinct from owner maintenance/listing.
            # Screen query and entire turns before matching, including restored data.
            query = text.strip().split(maxsplit=2)[2].strip() if len(parts)>=3 else ""
            if action=="search" and (not query or len(query)>160
                    or private_like(query,is_sensitive)
                    or any(unicodedata.category(c).startswith("C") for c in query)):
                output_fn("Enter a non-sensitive search phrase (1-160 characters).")
                return True
            if action=="read" and (len(parts)!=3 or not _NUMBER.fullmatch(parts[2])):
                output_fn("Enter a valid saved turn number.")
                return True

            def render(turns):
                safe = [(i,t) for i,t in enumerate(turns)
                        if all(safe_text(t[k],is_sensitive) for k in ("user","assistant"))]
                if action=="read":
                    hits=[(i,t) for i,t in safe if i==int(parts[2])-1]
                else:
                    needle=query.casefold()
                    hits=[(i,t) for i,t in safe if needle in t["user"].casefold()]
                    hits=hits[-3:]
                if not hits:
                    output_fn("No matching available saved conversation. It may be absent, excluded or no longer retained.")
                    return
                lines=["Saved conversation excerpts (not verified facts; current turn numbers):"]
                for i,t in hits:
                    lines.extend((f"Turn {i+1}", "  User: "+_display(t["user"],is_sensitive),
                                  "  Assistant: "+_display(t["assistant"],is_sensitive)))
                output_fn("\n".join(lines))
            if not store.readback(Path(private_dir)/"history-enabled", render):
                output_fn("Recall is disabled. Type /history on to enable it, or use /history list for explicit maintenance.")
        elif action == "list" and len(parts) == 2:
            turns, _ = store.snapshot()
            if not turns:
                output_fn("No saved conversation turns.")
            for index, turn in enumerate(turns):
                _show_turn(index, turn, is_sensitive, output_fn)
        elif action in ("edit", "delete") and len(parts) == 3:
            if not _NUMBER.fullmatch(parts[2]):
                output_fn("Enter a valid turn number from /history list.")
                return True
            index = int(parts[2]) - 1
            turns, revision = store.snapshot()
            if index >= len(turns):
                output_fn("Turn not found. Use /history list.")
                return True
            output_fn("Review the currently selected saved turn:")
            _show_turn(index, turns[index], is_sensitive, output_fn)
            if action == "edit":
                user = input_fn("New user text: ")
                assistant = input_fn("New assistant text: ")
                if (not _valid_edit(user, MAX_USER, is_sensitive)
                        or not _valid_edit(assistant, MAX_ASSISTANT, is_sensitive)):
                    output_fn("Edit rejected: empty, too long, sensitive, or command-like text.")
                    return True
                if not _confirm(input_fn, f"Replace saved turn {index + 1}?"):
                    output_fn(_CANCELLED)
                    return True
                mutation_started = True
                changed = store.edit_turn(index, user, assistant,
                                          expected_revision=revision)
            else:
                if not _confirm(input_fn, f"Delete saved turn {index + 1}?"):
                    output_fn(_CANCELLED)
                    return True
                mutation_started = True
                changed = store.delete_turn(index, expected_revision=revision)
            if changed:
                output_fn(f"Saved turn {index + 1} " +
                          ("edited." if action == "edit" else "deleted."))
            else:
                output_fn("History changed or turn not found. Use /history list and try again.")
        elif action == "backup" and len(parts) == 3:
            destination, _ = _backup_path(private_dir, parts[2], restore=False)
            mutation_started = True
            store.backup(destination)
            output_fn("Encrypted backup created. It remains a separate copy.")
        elif action == "restore" and len(parts) == 3:
            source, identity = _backup_path(private_dir, parts[2], restore=True)
            revision = store.revision()
            backup_revision = store.backup_revision(source)
            if not _confirm(input_fn, "Replace active conversation history with this backup?"):
                output_fn(_CANCELLED)
                return True
            verified, new_identity = _backup_path(private_dir, parts[2], restore=True)
            if verified != source or new_identity != identity:
                output_fn("Backup changed during confirmation. Restore not attempted.")
                return True
            mutation_started = True
            result = store.restore(source, expected_revision=revision,
                                   expected_backup_revision=backup_revision)
            if result is False:
                output_fn("History changed. Restore not performed.")
            else:
                output_fn("Encrypted history restored. Saved notes were not changed.")
        else:
            output_fn(_USAGE)
    except (KeyboardInterrupt, EOFError):
        output_fn(_FAILED if mutation_started else _CANCELLED)
    except Exception:
        # Crypto errors can include sensitive content or filesystem paths.
        # Report a fixed status only and never attempt a plaintext fallback.
        output_fn(_FAILED)
    return True
