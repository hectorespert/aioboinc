# Changelog

## Unreleased

- **Changed** every function and method to annotate its arguments and what it returns, so a program
  that checks its types with `mypy --strict` can call `connect()`, `authorize()`, `close()` and the
  requests that change something without `no-untyped-call` errors. `authorize()` returns
  `Literal[True]`, and those requests, such as `set_run_mode()` or `update_project()`,
  `Literal[True] | Element`, as `evaluate_reply()` does. Nothing changes at run time. mypy now
  checks the package in strict mode.

## 0.12.2

- **Fixed** tasks that find the connection down and each call `connect()` and `authorize()` at
  once, such as a poll and a command of the same program. Each `connect()` opened a connection of
  its own, the last one replacing the others without closing them, and against a real BOINC client
  both tasks failed with `BOINCConnectionError`. Now calls to `connect()` made at once open one
  connection, and each task authorizes it in turn.

## 0.12.1

- **Fixed** an empty reply of `exchange_versions()`, `get_acct_mgr_info()`, `get_cc_status()` or
  `get_host_info()`: it is now `{}`, with the flags `False` where the reply has them, as an empty
  list is `[]`. `get_host_info()` and `exchange_versions()` returned its text, such as `"\n"`, and
  `get_cc_status()` and `get_acct_mgr_info()` raised `TypeError`. A real client always fills them,
  so only a broken client or a fake server sent one (#65).

## 0.12.0

- **Added** `get_state()`, the whole state of the BOINC client in one reply: the host, the projects
  and their apps, app versions, workunits and tasks, as a list of each kind, the network and time
  statistics, and the global preferences in use. It returns a `ClientState`, with `App`,
  `AppVersion`, `Workunit`, `FileRef`, `CoprocUsage`, `JobKeyword`, `NetStats`, `TimeStats`,
  `GlobalPreferences` and `DayPrefs`, all importable from `aioboinc`.
- **Added** the types of the replies of `exchange_versions()`, `get_cc_status()` and
  `get_disk_usage()`: `Version`, `CcStatus`, `DiskUsage` and `ProjectDiskUsage`, importable from
  `aioboinc`. They are `TypedDict`, so the replies are still the same dicts, and an editor or mypy
  now knows their keys and the type of each.
- **Added** the type of the reply of `get_host_info()`: `HostInfo`, with `WslDistro` and `WslGpu`.
- **Added** the types of the attributes of `Project`, from `get_project_status()`.
- **Added** the type of the reply of `get_results()`: `Result`, with `ActiveTask`.
- **Added** the types of the replies of `get_messages()` and `get_notices()`: `Message`, and
  `Notices` with `Notice`.
- **Added** the types of the replies of `get_file_transfers()`, `get_statistics()`,
  `get_daily_xfer_history()`, `get_old_results()`, `get_newer_version()` and `get_acct_mgr_info()`:
  `FileTransfer`, with `PersistentFileXfer` and `FileXfer`, `ProjectStatistics`, with
  `DailyStatistics`, `DailyXfer`, `OldResult`, `NewerVersion` and `AcctMgrInfo`. With them every
  reply is typed.
- **Changed** the flags of a `Project` that BOINC sends only when they are set, such as
  `suspended_via_gui`, `dont_request_more_work` or `attached_via_acct_mgr`, to be `False` when it
  does not, instead of raising `AttributeError`. The values it sends only sometimes,
  `download_backoff`, `upload_backoff`, `ams_resource_share_new`, `venue`, and `disk_usage` and
  `disk_share` before BOINC 7.16.8, are `None` then. `getattr(project, "suspended_via_gui", False)`
  can be `project.suspended_via_gui`.
- **Changed** the flags of a task that BOINC sends only when they are set, such as
  `suspended_via_gui`, `ready_to_report` or `scheduler_wait`, and those of its `active_task`, such
  as `too_large`, to be there, `False`, when it does not. `"ready_to_report" in task` is now always
  true; `task["ready_to_report"]` says whether it is.
- **Changed** `manager_must_quit` of `get_cc_status()`, and `have_credentials` and
  `cookie_required` of `get_acct_mgr_info()`, to be there, `False`, when BOINC does not send them,
  like the flags of a project or a task.
- **Fixed** `p_calculated` of `get_host_info()` coming as a `float`. It is when the CPU benchmarks
  last ran, so it is now a `datetime` in UTC, or `None` if they never ran, like the other times.
- **Changed** `coprocs` of `get_host_info()` from a list to a dict by the name of the resource, as
  in `rsc_backoff_time` of a project: `NVIDIA`, `ATI`, `intel_gpu` or `apple_gpu`. The list did not
  say which kind of GPU each one was. `info["coprocs"][0]` becomes, for example,
  `info["coprocs"]["NVIDIA"]`.
- **Fixed** `get_host_info()` keeping only the last of some elements BOINC repeats: the OpenCL
  properties of the CPU, one for each OpenCL platform, and the WSL distributions of a Windows host.
  `opencl_cpu_prop` and `wsl` are now a list of all of them.
- **Fixed** two fields of a WSL distribution in `get_host_info()`, on Windows: `distro_version`
  came as a `str`, and is now an `int`, and only the last of its GPUs was kept, and `wsl_gpu` is
  now a list of all of them.

## 0.11.0

- **Added** `run_benchmarks()`, `read_cc_config()`, `read_global_prefs_override()` and
  `reset_host_info()`, to run the CPU benchmarks and to have BOINC read again its configuration,
  its preferences or the description of the host.

## 0.10.0

- **Added** `update_project()`, `suspend_project()`, `resume_project()`, `no_new_tasks()` and
  `allow_new_tasks()`, which take a `Project` from `get_project_status()` or its master URL, and
  raise `BOINCCommandError` for a project the BOINC client is not attached to.
- **Added** `reset_project()`, `detach_project()`, `detach_project_when_done()` and
  `dont_detach_project_when_done()`, which take a project the same way. Resetting and detaching
  lose the work done on its tasks; detaching when done keeps it.
- **Added** `retry_file_transfer()` and `abort_file_transfer()`, which take the `project_url` and
  `name` of a transfer from `get_file_transfers()`. Aborting fails the tasks that need the file.
- **Added** `get_notices()` and `get_notices_public()`, which return the notices newer than a
  sequence number, oldest first, under `notices`. When BOINC has removed notices, `refresh` is
  `True` and `notices` holds all of them, to replace those got before.
- **Added** `get_statistics()`, which returns the credit of the user and of the host for each day,
  by project, as the Statistics tab of the BOINC Manager draws it.
- **Added** `get_daily_xfer_history()`, which returns the bytes uploaded and downloaded each day,
  with the day as a `date`.
- **Added** `get_old_results()`, which returns the tasks reported and deleted in the last hour,
  which `get_results()` no longer has.
- **Added** `get_newer_version()`, which returns the newest version of the BOINC client, if newer
  than the one running, and the page to download it from.
- **Added** `get_acct_mgr_info()`, which returns the account manager the BOINC client uses, if
  any.
- **Fixed** text that is not ASCII, such as accented letters, coming garbled, as `BiologÃ­a` for
  `Biología`. The BOINC client writes UTF-8, which was read as ISO-8859-1. Replies are now read as
  UTF-8, with a byte that is not UTF-8 becoming `\ufffd` instead of failing the reply, and requests
  are written as UTF-8.

## 0.9.0

- **Added** `Mode`, `RPCClient` and `Project` to the names importable from `aioboinc`, as in
  `from aioboinc import Mode`. They were only in the modules `aioboinc.rpc_client` and
  `aioboinc._parse`, the second private; importing them from there still works.
- **Added** `async with` to `RPCClient`. `async with RPCClient(host, password) as client:` connects
  on entering and closes the connection on leaving, even on an error, so it is no longer left open
  when a request raises. On a client from `init_rpc_client()` it keeps the connection there is.
- **Fixed** a reply that is not the one to the query being returned as if it were. `get_cc_status()`
  answered with `<results>` returned the list of tasks, and a query answered with `<success/>`
  returned `""` or an empty list. Each query now checks the element of its reply, such as
  `<cc_status>` for `get_cc_status()`, and raises `BOINCProtocolError` otherwise, dropping the
  connection like the other protocol errors.
- **Changed** the states and reasons in the replies from `int` to enums, importable from
  `aioboinc`: `Mode` for `task_mode`, `gpu_mode`, `network_mode` and their `*_perm`,
  `SuspendReason` for the suspend reasons, `NetworkStatus`, `ResultState` for the `state` of a
  task, `ActiveTaskState`, `SchedulerState`, `MessagePriority` for `pri`, `RpcReason` for
  `sched_rpc_pending`, and `DockerType`. They are `IntEnum`, so they still compare equal to the
  number, and a number an enum does not have, from a newer BOINC client, stays an `int`. `Mode` is
  now an `IntEnum` too, with the numbers BOINC uses, so `Mode.ALWAYS.value` is `1`, not
  `"always"`.
- **Removed** the module `aioboinc._constants` with its `Constants` and `SUSPEND_REASON`, which
  were not used, and the script that generated them. The enums above replace them.

## 0.8.0

- **Fixed** numbers and times that came as strings, because the parser did not know their
  elements. Found by checking every number the BOINC client writes in the replies of the queries
  here, and confirmed against a running client:
  - `get_file_transfers()`: `nbytes`, `max_nbytes`, `bytes_xferred`, `last_bytes_xferred` and
    `file_offset` as `float` bytes, `status` as `int`, `project_backoff` as `float` seconds, and
    `estimated_xfer_time_remaining` as `timedelta`, like `time_so_far`.
  - `get_project_status()`: `disk_share` and `ams_resource_share_new` as `float`, and
    `download_backoff` and `upload_backoff` as `float` seconds.
  - `get_results()`: `completed_time` as `datetime` in UTC, and `virtual_size` of the active task
    as `float` bytes, like `swap_size`.
  - `get_host_info()`: `docker_type` and `docker_compose_type` as `int`; the properties of an AMD
    GPU, such as `localRAM`, `engineClock` or `numberOfSIMD`, and `ncores` and `metal_support` of
    an Apple GPU, as `int`; `doublePrecision` of an AMD GPU as `bool`.
- **Fixed** the links to the GUI RPC protocol in the README and the docstrings. They pointed at the
  old BOINC wiki, which answers 404; they point at the BOINC wiki on GitHub.

## 0.7.0

- **Fixed** flags that came as the strings `"0"` and `"1"`, because the parser did not know them:
  `manager_must_quit` of `get_cc_status()`, and `have_cal` of an AMD GPU and `have_metal` of an
  Apple GPU in the `coprocs` of `get_host_info()`. They are `bool`.
- **Changed** `ams_password_error` of `get_cc_status()` from `int` to `bool`, like the other flags.
  `bool` is an `int`, so comparing it with `0` or `1` still works.
- **Fixed** the elements a project of `get_project_status()` has once for each resource, such as
  CPU or NVIDIA, keeping only the last resource. `rsc_backoff_time` and `rsc_backoff_interval` were
  a dict with the `name` and `value` of that one, as strings; they are a dict by the name of the
  resource, of the `datetime` until which the project does not ask for work for it, or `None`, and
  of the seconds it backs off for, as `float`. `no_rsc_apps`, `no_rsc_ams`, `no_rsc_pref` and
  `no_rsc_config` were the name of the last resource, and missing when there was none; they are a
  list of the names, empty when there is none.

## 0.6.1

- **Changed** the error for an IPv6 address as `host`. BOINC listens on IPv4 only, and it raised
  `BOINCConnectionError` with `Address family for hostname not supported`; it now says so, without
  trying to connect. The docstring of `init_rpc_client()` and the README say it too.

## 0.6.0

- **Changed** times, such as the `time` of a message or the `report_deadline` of a task, to be
  aware `datetime` in UTC. They were naive, in the time zone of the host running this client, which
  need not be the one BOINC runs on, and could not be compared with an aware `datetime` such as
  `datetime.now(UTC)` without a `TypeError`. They name the same instant: convert them with
  `astimezone()` to show them in local time.
- **Changed** a time that BOINC sends as `0`, because it is not set, to be `None`. It was
  1970-01-01. Among them are `min_rpc_time` and `next_rpc_time` of a project with no backoff and no
  request pending, and `project_files_downloaded_time`.

## 0.5.0

- **Fixed** `get_disk_usage()` leaving out the totals of the disk. It returned only the usage of
  each project, under `project`; it now returns `d_total`, `d_free`, `d_boinc` and `d_allowed`
  next to it, in bytes.
- **Fixed** numbers, flags and a time that came as strings, because the parser did not know their
  elements:
  - `gpu_mode` from `get_cc_status()` came as `"2"`, while `task_mode` and `network_mode` were
    already `int`.
  - From `get_host_info()`: `timezone` (seconds from UTC) and `n_usable_coprocs` are `int`, and
    `wsl_available` a `bool`. In each GPU under `coprocs`, `have_cuda` is a `bool`, `available_ram`
    and the memory sizes are `float`, and the other CUDA properties and the `pci_info` ids are `int`.
  - From `get_project_status()`: `sched_priority` is a `float`, and `project_files_downloaded_time`
    a `datetime`, like the other times.
- **Added** docstrings to every public method, saying what it returns and raises, and sections on
  the methods and the errors to the README. The docstring of `resume_result()` said it suspended
  the task.

## 0.4.0

- **Changed** the minimum Python version to 3.11. Python 3.10 reached its end of life in October
  2026, and Home Assistant needs 3.13 or later.
- **Added** exceptions of its own, importable from `aioboinc`, so that callers can tell a wrong
  password from a host that is down. Every one of them is a `BOINCError`:
  - `BOINCAuthError`: the password is wrong or missing, or the request needs `authorize()` first.
  - `BOINCCommandError`: BOINC answered the request with an error, such as `no such result`.
  - `BOINCConnectionError`: the host could not be reached or the connection was lost. It is also a
    `ConnectionError`.
  - `BOINCTimeoutError`: the host did not answer in time. It is also a `BOINCConnectionError` and
    a `TimeoutError`, so code that catches `TimeoutError` still catches it.
  - `BOINCProtocolError`: what answered is not a BOINC client: its reply is not XML, is empty, or
    is not the one `authorize()` expects. It is also a `BOINCConnectionError`.
- **Changed** the base `BOINCClientError` to be called `BOINCError`. The old name is kept as an
  alias, so code that catches it still does, and now catches the other errors too.
- **Changed** `authorize()` to raise `BOINCAuthError` when the password is wrong or there is none.
  It returned `False`. It still returns `True` when it succeeds. After a wrong password BOINC hangs
  up, so the connection is dropped: `connect()` again before trying another password. It is also
  dropped when anything else stops `authorize()` between its two steps, since BOINC hangs up on a
  second `auth1` too.
- **Changed** a request that BOINC refuses for want of `authorize()` to raise `BOINCAuthError`.
  Control requests returned `False`, and queries returned an empty answer, such as `[]` from
  `get_project_status()`, as if there were nothing to show.
- **Changed** the errors from the connection to `BOINCConnectionError`, and the connection is
  dropped on all of them. A refused connection or an unknown host raised `OSError` subclasses such
  as `ConnectionRefusedError` or `socket.gaierror`, which are now its `__cause__`; code that
  catches `OSError` or `ConnectionError` still catches them. A host that hung up before replying
  raised `asyncio.IncompleteReadError`. A reply that was not XML raised
  `xml.etree.ElementTree.ParseError`, and now raises `BOINCProtocolError`.
- **Fixed** an error, or anything other than a nonce, in reply to the first step of `authorize()`
  raising `TypeError`. It raises `BOINCCommandError` or `BOINCProtocolError`.
- **Fixed** an empty reply raising `IndexError`. It raises `BOINCProtocolError`.
- **Fixed** the system giving up on a connection, with `[Errno 110] Connection timed out`, being
  reported as the timeout of the client running out, even with `timeout=None`. It raises
  `BOINCConnectionError`, with the system's error as its `__cause__`.
- **Added** the `py.typed` marker, so that type checkers such as mypy read the annotations of the
  package instead of treating everything it exports as `Any`.

## 0.3.0

- **Fixed** requests made at once on the same client, for example with `asyncio.gather()`, failing
  with `RuntimeError: readuntil() called while another coroutine is already waiting`. They now wait
  for their turn, and `authorize()` keeps its two steps together so no request takes their replies.
- **Added** a timeout, 30 seconds by default, to connect and to get each reply. Past it,
  `TimeoutError` is raised instead of waiting forever. Set it with `init_rpc_client(..., timeout=)`,
  or turn it off with `timeout=None`.
- **Fixed** a request that times out, is cancelled or fails before its reply arrives leaving that
  reply to be read by the next request as its own. The connection is now dropped instead, and
  `connected` becomes `False`: call `connect()` and `authorize()` again to go on.
- **Changed** `RPCClient.connected` to a read-only property that tells whether there is a
  connection. It stayed `True` after the connection was lost, so `connect()` did not open a new one,
  including when the BOINC client had hung up or the connection had been reset.

## 0.2.0

- **Fixed** flags that are `0` in the reply, such as `p_vm_extensions_disabled` or `have_opencl`,
  being read as `True`. Every flag was `True`, whatever its value.
- **Fixed** `sched_rpc_pending`, `send_time_stats_log` and `send_job_log` being read as flags. They
  are numbers: `sched_rpc_pending` is the reason a scheduler request is pending.
- **Fixed** an empty text, such as `team_name`, `ip_addr` or the `project` of a message from the client
  itself, being read as `True`. It is now `""`. An empty element is still `True` when it is one of
  the flags the BOINC client sends as `<flag/>`, such as `report_immediately` or
  `suspended_via_gui`.
- **Changed** an empty list, such as `get_results()` with no tasks or `get_file_transfers()` with no
  transfers, to be `[]`. It was the string `"\n"`, or `""` when the client sent it as `<results/>`.
  Code that checks for `"\n"` or `isinstance(..., list)` before using the list no longer needs to.

## 0.1.0

First release on PyPI, as `aioboinc`. It is [nielstron/pyboinc](https://github.com/nielstron/pyboinc)
at its last commit (`f8a31de`, 2022-10-16) plus:

- **Renamed** the package from `pyboinc` to `aioboinc`, to match the name it is installed by.
  Code written against the original needs its imports changed from `pyboinc` to `aioboinc`.
- **Fixed** `set_run_mode()`, `set_network_mode()` and `set_gpu_mode()`. All three raised `TypeError`
  before sending anything, so none of them could ever have worked. The duration is now sent, so a
  temporary change is temporary.
- **Fixed** a reply that does not come from a BOINC client going unnoticed when Python runs with
  `-O`, because the check was an `assert`.
- **Fixed** `Project` not being usable in a set or as a dictionary key.
- **Added** `RPCClient.close()`. The connection was never closed, which leaked a socket for every
  client created.
- Tests run against a fake BOINC client instead of needing a real one on `localhost`, and cover
  every request the client can make.
- Requires Python 3.10 or later.
