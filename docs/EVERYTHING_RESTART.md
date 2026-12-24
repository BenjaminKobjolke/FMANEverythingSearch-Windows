# Restarting Everything from the live search

When Everything is closed, a search starts it. When it does not answer, the Alt+E search
window offers to restart it, shows what Everything is doing and then runs the search
again. fman does not need a restart.

This file explains how that works. For using it, see
[Live search](../README.md#live-search-alte) in the README.

## App and service

Everything consists of two processes, and both use `Everything.exe`:

| Process | Task | Admin rights to start |
|---|---|---|
| Service (`-svc`) | Reads the drives. Holds no index and answers no searches. | Yes |
| App (`-startup`) | Holds the index and answers searches, also without a window. | No |

Searching therefore always needs the app. In the hang this feature was built for, the
app was frozen while the service kept running, so restarting only the service would
not have helped.

## What the window shows

| State | Row | Enter |
|---|---|---|
| App closed | None, the search starts it | |
| App closed again within 5 minutes, or unreachable | `Everything is not running, or fman cannot reach it.` | Starts Everything if it is closed |
| Search not answered within 30 seconds | `Everything is running but fman cannot reach it.` | Restarts Everything |
| Service stopped, no index | `Everything has no index loaded.` | Starts the service (UAC prompt) |
| Restart running | `Restarting Everything...` | Nothing, the window stays |
| Index loading | `Everything is still loading its index.` | Nothing, the window stays |
| Restart failed | The reason, for example `Everything runs as administrator.` | Tries again |

While the index loads, the second line is updated every 2 seconds, for example:
`Updating database... Started 9:42 minutes ago. The search starts by itself.`
The first part is the text of Everything's own status bar. Everything reports no
percentage. Without a search window there is no status bar to read, and the line says
`Loading its index.` instead.

## Starting a closed app

Before each search, `_start_closed_app` in `search.py` looks for Everything's window. If
there is none, it starts the app and waits up to 30 seconds until it answers. This also
covers the prompt-based search.

- It never starts the service, so no administrator prompt appears while you type.
- It does nothing if any Everything window exists, even one of an app fman may not access.
- It starts the app at most once every 5 minutes (`AUTO_START_PAUSE_SECONDS`), so an app
  that crashes while loading is not started over and over.

## Detecting a frozen app

A call into the Everything DLL can block forever, so it runs on a thread that can be
abandoned (`_call_with_timeout` in `core.py`).

The only criterion is time: a call that has not returned within 30 seconds
(`SEARCH_SECONDS` in `search.py`) counts as hung. Healthy searches have taken up to 14
seconds.

Asking the app's window for a sign of life does not work. An earlier version did that and
gave up on a search after 3 seconds whose results arrived after 11.6 seconds.

While the call is blocked, later searches fail at once. If it returns late, the app was
only slow: the next search runs normally, and no restart is needed.

Before the message appears, the plugin checks whether the optional API server accepts
connections. The limit is 0.3 seconds per address, because Windows otherwise takes
about 4 seconds to report that nothing listens on `localhost`.

## What a restart does

`restart_and_wait` in `search.py` runs these steps on a background thread:

1. Find `Everything.exe`: the running app, else the installation path in the registry.
   If there is none, stop before ending anything.
2. If the call is still blocked, end the app it is waiting for. An app that was started
   since is left alone.
3. Free the blocked DLL call, see below.
4. Start the service if it is stopped. Windows asks for administrator rights.
5. Start the app if it is not running, even if the prompt in step 4 was declined.
6. Wait up to 30 seconds until the app answers.

Loading the index is not part of the wait. The search that follows reports it as
status and is repeated until the index is ready.

fman closes the window on every Enter, so the plugin opens it again after Enter on a
restart or status row. A window you had moved is then back at its default position.

Closing the window does not stop a restart, so Everything is never left ended.

### Freeing the blocked DLL call

`Everything_QueryW` waits for its answer on a thread of its own and holds the DLL's
lock meanwhile, so every later search would block too. There are two cases:

- The call is stuck sending the query: it returns when the frozen app is ended.
- The query was sent, but the answer never comes: it returns only after `WM_QUIT` is
  posted to the thread that owns the DLL's `EVERYTHING_DLL` window.

The plugin posts `WM_QUIT` only to windows of fman's own process.

## Limits

- Ending a frozen app loses the index changes it had not saved. The next start reads
  them again, which can take many minutes on large or many drives.
- A search that takes longer than 30 seconds looks like a hang. Enter then ends an app
  that is only slow.
- An app that crashes during a search is noticed only after the 30 seconds, and may need
  Enter.
- An app that runs as administrator cannot be ended by a normal fman.
- The prompt-based searches have no restart action. Their message points to Alt+E.
- Everything 1.5 alpha is not supported; it uses other window and service names.

## Files

| File | Content |
|---|---|
| `everything/live.py` | Window rows, repeated search while the index loads |
| `everything/commands.py` | Reopens the window after Enter on a restart or status row |
| `everything/search.py` | Hang state, automatic start, `restart_and_wait` |
| `everything/restart.py` | Restart steps and their error messages |
| `everything/windows.py` | Windows calls: windows, processes, service, status bar |
| `everything/api.py` | Search through the API server, connection check |

## Tests

```
python check_everything.py
```

Runs all checks, including `check_live_search.py` and `check_restart.py`. Windows calls
are replaced by fakes, so no process or service is touched.

```
python check_restart_integration.py
```

Uses the real DLL and a fake Everything that freezes or never sends the results. It runs on an
invisible private desktop, where your real Everything cannot be found. Needs Windows
and pywin32. Run it after changing `restart.py`, `windows.py` or the hang handling in
`search.py`.
