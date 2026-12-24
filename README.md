# FMANEverything

A [fman](https://fman.io) plugin that integrates with [Everything](https://www.voidtools.com/) search to quickly find files.

## Features

- Press Alt+E for the live search: hits appear while you type (from the 3rd
  character), each with its folder under the name (needs fman++)
- Type "everything" in the command palette for the prompt-based search: enter a
  search term (minimum 3 characters) and the hits open as a result list
- The prompt remembers your last search term and preselects it, so Enter repeats
  the search and typing replaces it
- Type "Everything in this folder" or press Alt+Shift+E for the live search in the
  current folder and its subfolders only
- The live search window stays open while you work in the panes: Tab moves between
  it and the panes, and its `–` button minimizes it to the status bar
- View search results in a custom view
- Navigate to files or directories by clicking on them

## Requirements

- [Everything](https://www.voidtools.com/) must be installed. If it is closed, a search
  starts it.

## Installation

1. Install the plugin from fman's [Plugin Repository](https://fman.io/docs/plugins)
2. Make sure Everything is installed

**(Optional) Using the API Server:**

If you prefer to use the Everything API server instead of the bundled DLL for searching, you can install it from [https://github.com/BenjaminKobjolke/everything-api](https://github.com/BenjaminKobjolke/everything-api). Ensure the API server is running before using the plugin. You may need to configure the plugin settings to point to the API endpoint.

## Usage

### Live search (Alt+E)

Press Alt+E and start typing. From the 3rd character on, the window lists the
matching files and folders (at most 100), each with its folder shown below the
name, and updates as you type.

- Enter on a file opens its folder with the cursor on the file.
- Enter on a folder opens that folder.
- Shift+Enter shows all hits in the pane as the result list described below, so
  copy, move and delete work on them.

The window behaves like fman's progress windows:

- Tab leaves it for the panes, and Tab from the last pane comes back to it.
  Clicking a pane does not close it.
- `–` minimizes it to the status bar. Click its icon there or press the shortcut
  again to bring it back with its search term and hits. With the keyboard, press
  Shift+Tab in the search field and then Space.
- Esc closes it. Enter closes it too and opens the hit in the pane you started
  the search from.

The live search needs fman++ (it uses the picker's live refresh and Shift+Enter).
In classic fman, use the prompt-based search below. An fman++ without
`show_quicksearch_window` shows the live search as a popup, which closes when you
click outside. When nothing matches, the message appears as a row in the window.

When Everything is closed or has crashed, the search starts it by itself, at most once
every 5 minutes. If it closes again within that time, the row asks you to press Enter.

When Everything does not answer, the row offers to fix it: press Enter to restart
Everything. This takes 30 seconds to appear, because a slow search cannot be told from a
frozen app any earlier. If the answer still arrives later, searching works again without
a restart. After Enter, the window stays on your search term, shows "Restarting
Everything..." and runs the search again when Everything is ready. You can close the
window meanwhile; the restart still finishes.

After a start, Everything may need minutes to load its index. The row then shows what
Everything's own status bar says (for example "Updating database...") and how long it
has been running, and the hits appear by themselves when it is done. Everything does
not report a percentage. If its window was never opened, there is no status bar to
read, and the row says "Loading its index.".

- A frozen Everything app is ended and started again. This needs no administrator
  rights. The app cannot save its index then, so it may need minutes to catch up.
- The app is ended only while the search it did not answer is still waiting.
- The Everything service is started only if it is stopped. Windows then asks for
  administrator rights.
- If the restart fails, the row says why, and Enter tries again.

How this works is described in [docs/EVERYTHING_RESTART.md](docs/EVERYTHING_RESTART.md).

### Prompt-based search

1. Type "everything" in the command palette
2. Enter a search term in the prompt dialog (minimum 3 characters)
3. The plugin will search for files and directories matching your search term
4. Results will be displayed in a custom view with columns for:
   - Name: The filename
   - Path: The directory containing the file
   - Size: The file size
   - Date Modified: When the file was last modified
5. Click on a result to navigate to it:
   - For files: You'll be navigated to the parent directory with the file selected
   - For folders: You'll be navigated directly to the folder

The prompt is prefilled with the term you entered last and it is fully selected,
so pressing Enter runs it again, and typing (or Del) replaces it. This means a
search dismissed by an error dialog is not lost — fix the cause, run it again,
Enter. The live search (Alt+E) prefills the same term. The term is kept for the
current fman session only.

In the result list, the file keys act on the real files of the selected hits:
F5 copies and F6 moves them to the other pane, Delete moves them to the recycle
bin and Shift+Delete deletes them for good, Shift+F6 renames the hit under the
cursor. Hits that were moved away or deleted leave the list.

### Search the current folder only

Type "Everything in this folder" in the command palette or press Alt+Shift+E. This
opens the [live search](#live-search-alte) with the folder you are in as its title.
It covers that folder and all its subfolders — files from other folders and drives
stay out. Shift+Enter shows the hits in the same result list.

The command is only available in folders on disk; it is hidden in the palette
elsewhere, e.g. inside a result list. The search term is shared with Alt+E, so
switching between the two keeps what you typed.

## When a search fails

The search runs before the pane navigates, so a problem is reported as a **dialog**
and you stay where you are — the pane is never replaced by an empty list.

The same messages also appear as a row in the pane (**Name** = what is wrong,
**Path** = what to do about it) if you navigate back into a search result whose
results are no longer cached, where a dialog cannot safely be shown.

| Message | Meaning |
|---|---|
| `Everything is not running, or fman cannot reach it.` | Everything answered nothing at all. Either it closed again within 5 minutes of being started by a search, or it runs **as administrator** while fman does not. The two are indistinguishable through the SDK, so the message covers both. |
| `Everything is still loading its index.` | Everything runs and is loading or updating its index. The second line says what it is doing. Wait; nothing is broken. |
| `Everything has no index loaded.` | The **Everything service is stopped**, so the index never loads. Press Alt+E, then Enter on the message to start it, or run `sc start Everything` as administrator. A search issued in this state never returns, so the plugin refuses it up front. |
| `Everything is running but fman cannot reach it.` | A call into Everything hung and was abandoned, usually because the Everything app itself is frozen (its service can still be running). Search stays disabled until the call returns or you restart Everything with Alt+E and Enter, see [Live search](#live-search-alte). |
| `Everything DLL not found.` / `Wrong Everything DLL bitness.` | Fix `dll_path` in `settings.json`. For the two bundled DLLs the plugin picks the one matching fman by itself, so a bitness error means `dll_path` points at a DLL of your own. |
| `No files matching '…'.` | The search worked; nothing matched. Not an error. |

If the DLL is unusable the plugin still tries the API server, and says so in the
Path column rather than reporting a bare connection error.

While an IPC call hangs, every later search fails at once instead of waiting again.
Restarting Everything yourself does not always free the hung call. Restarting it from
the live search (Alt+E, then Enter on the message) does, so fman does not need a
restart.

## Debugging

The plugin logs to a file in your system's temporary directory:

- Windows: `%TEMP%\fman_everything.log`
- macOS/Linux: `/tmp/fman_everything.log`

To check the failure handling without running fman:

```
python check_everything.py
```

To check with the real Everything DLL that a frozen app can be recovered (Windows,
needs pywin32; uses a fake Everything on an invisible desktop, not yours):

```
python check_restart_integration.py
```

## License

MIT
