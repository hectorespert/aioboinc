"""
Client for the GUI RPC protocol of a BOINC client

init_rpc_client() connects one. Its methods make the requests, authorize() among them, and wait
for their replies. For what a reply holds, see
https://github.com/BOINC/boinc/wiki/GuiRpcProtocol#requests-and-replies
"""

import asyncio
import xml.etree.ElementTree as ET
from hashlib import md5
from typing import Any, Literal, cast

from ._constants import Mode
from ._parse import Project, parse_generic, parse_project, parse_result, parse_state, with_flags
from ._raw_client import DEFAULT_TIMEOUT, GUI_RPC_DEFAULT_PORT, _RPCClientRaw
from ._tag import Tag
from ._types import (
    AcctMgrInfo,
    CcStatus,
    ClientState,
    DailyXfer,
    DiskUsage,
    FileTransfer,
    HostInfo,
    Message,
    NewerVersion,
    Notices,
    OldResult,
    ProjectStatistics,
    Result,
    Version,
)
from .exceptions import BOINCAuthError, BOINCClientError, BOINCCommandError, BOINCProtocolError

__all__ = ["BOINCClientError", "Mode", "RPCClient", "init_rpc_client"]


async def init_rpc_client(
    # timeout is not a limit on this call, which asyncio.timeout() around it would replace, but
    # the one the client keeps for connecting and for every request afterwards.
    host: str, password: str | None = None, port: int = GUI_RPC_DEFAULT_PORT,
    timeout: float | None = DEFAULT_TIMEOUT,  # noqa: ASYNC109
) -> "RPCClient":
    """
    Create a client and connect it to a BOINC client

    Connecting does not authorize: call authorize() next.

    Args:
        host: Name or IPv4 address of the host the BOINC client runs on. BOINC listens on IPv4
            only, so a name is resolved to its IPv4 addresses, and an IPv6 address raises
            BOINCConnectionError.
        password: The GUI RPC password, from gui_rpc_auth.cfg in the BOINC data directory.
            authorize() uses it unless it is given another.
        port: Port the BOINC client listens on.
        timeout: Seconds to connect, and to get each reply afterwards, before raising
            BOINCTimeoutError. None waits forever.

    Returns:
        The connected RPCClient.

    Raises:
        BOINCConnectionError: The host could not be reached.
        BOINCTimeoutError: The host did not accept the connection in time.
    """
    c = RPCClient(host, password, port, timeout)
    await c.connect()
    return c


def _append_project_element(root: ET.Element, project_url: Project | str, name: str) -> None:
    url = ET.SubElement(root, Tag.PROJECT_URL)
    url.text = str(project_url)
    name_e = ET.SubElement(root, Tag.NAME)
    name_e.text = name


class RPCClient:
    """
    Client for the GUI RPC protocol of a BOINC client

    Made by init_rpc_client(), which connects it, or used as an async context manager, which
    connects it on entering and closes it on leaving, even on an error:

        async with RPCClient(host, password) as client:
            await client.authorize()
            ...

    Each method sends one request and waits for its reply. Requests made at once, for example with
    asyncio.gather(), wait for their turn. A reply is parsed into dicts and lists keyed by the
    names of its XML elements, and the type of each value depends on its element: numbers become
    int or float, flags bool, times datetime in UTC or None when not set, the CPU and elapsed
    times of a task and the time so far and left of a transfer timedelta, and empty texts "".
    Other durations, such as the *_mode_delay of get_cc_status() or the backoffs, are float
    seconds. An element the parser does not know stays a str. For what
    each reply holds, see
    https://github.com/BOINC/boinc/wiki/GuiRpcProtocol#requests-and-replies

    The queries need authorize() first only when the client is on another host. The requests
    that change something always do.

    Every request raises:
        BOINCAuthError: The request needs authorize() first. The connection is kept.
        BOINCCommandError: BOINC answered with an error, such as "no such result". The connection
            is kept, except in authorize().
        BOINCConnectionError: The connection could not be used or was lost, or the reply was not
            one, or not the one to the request (BOINCProtocolError), or did not come in time
            (BOINCTimeoutError). The connection is dropped: connect() and authorize() again to go
            on.

    Attributes:
        password: The password authorize() uses when it is given none.
    """

    def __init__(
        self, host: str, password: str | None = None, port: int = GUI_RPC_DEFAULT_PORT,
        timeout: float | None = DEFAULT_TIMEOUT,
    ) -> None:
        """
        Create a client, without connecting it: use it with async with, or call connect()

        Takes the same arguments as init_rpc_client().
        """
        self._raw_client = _RPCClientRaw(host, port, timeout)
        # One connection carries one exchange at a time: a reply has no id to match it to its
        # request, so requests made at once wait for their turn.
        self._lock = asyncio.Lock()
        # Tasks that find the connection down and connect() at once open only one
        self._connect_lock = asyncio.Lock()
        self.password = password

    async def __aenter__(self) -> "RPCClient":
        # A client from init_rpc_client() is connected already, and keeps its connection
        await self.connect()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    @property
    def connected(self) -> bool:
        """
        Whether there is a connection to the BOINC client

        It is lost by closing it, and by a request that times out, is cancelled or fails on the
        way: connect() again to go on.
        """
        return self._raw_client.connected

    async def connect(self) -> None:
        """
        Connect to the BOINC client, unless already connected

        Connecting does not authorize: call authorize() next. Calls made at once, for example by
        tasks that each find the connection down, open only one connection: the others wait for
        it and use it. Each can then authorize() it, as BOINC accepts authorizing a connection
        again once it is authorized.

        Raises:
            BOINCConnectionError: The host could not be reached.
            BOINCTimeoutError: The host did not accept the connection in time.
        """
        async with self._connect_lock:
            if not self.connected:
                await self._raw_client.connect()

    async def close(self) -> None:
        """
        Close the connection to the BOINC client

        The client can be connected again afterwards.
        """
        await self._raw_client.close()

    async def authorize(self, password: str | None = None) -> Literal[True]:
        """
        Authorize the connection with the GUI RPC password

        Without it BOINC refuses the requests that change something, and every request from
        another host. It lasts as long as the connection: after a new connect(), call it again.

        Args:
            password: The password to use, kept for the next calls. Without one, the last one
                given, here or to init_rpc_client(), is used.

        Returns:
            True.

        Raises:
            BOINCAuthError: There is no password, and the connection is kept; or BOINC rejected
                it, and the connection is dropped, since BOINC hangs up then: connect() again
                before trying another.
            BOINCCommandError: BOINC answered the first step with an error. The connection is
                dropped, as it is whenever authorize() stops half way, since BOINC hangs up on a
                second try on the same one: connect() again before retrying.
            BOINCConnectionError: As for any request. The connection is dropped.
        """
        # Both steps in one turn, so no other request takes the reply to either of them. The
        # password is chosen inside it too, so a call waiting for its turn cannot change it.
        async with self._lock:
            if password is not None:
                self.password = password
            if self.password is None:
                raise BOINCAuthError(f"No password to authorize at {self._raw_client.host} with")
            try:
                return await self._authorize(self.password)
            except BaseException:
                # The server hangs up after a failed authorization, and after a second auth1. So
                # whatever stops the two steps half way, the next try needs a new connection.
                self._raw_client._abort()
                raise

    async def _authorize(self, password: str) -> Literal[True]:
        host = self._raw_client.host
        nonce = self._check_reply((await self._raw_client.request(ET.Element(Tag.AUTH1)))[0])
        if nonce.tag != Tag.NONCE or nonce.text is None:
            raise BOINCProtocolError(f"{host} did not answer auth1 with a nonce")
        auth2 = ET.Element(Tag.AUTH2)
        nonce_hash = ET.SubElement(auth2, Tag.NONCE_HASH)
        salted = nonce.text + password
        nonce_hash.text = md5(bytes(salted, encoding="UTF8")).hexdigest()
        reply = (await self._raw_client.request(auth2))[0]
        if reply.tag == Tag.UNAUTHORIZED:
            raise BOINCAuthError(f"{host} rejected the password")
        if self._check_reply(reply).tag != Tag.AUTHORIZED:
            raise BOINCProtocolError(f"{host} did not answer auth2 with authorized")
        return True

    async def _request(self, req: ET.Element, reply_tag: str | None = None) -> ET.Element:
        """
        Raises BOINCAuthError if the server refuses the request for want of authorize(),
        BOINCCommandError if it answers with an error, and BOINCProtocolError if the reply is not
        reply_tag, when one is given
        """
        return (await self._request_reply(req, reply_tag))[0]

    async def _request_reply(self, req: ET.Element, reply_tag: str | None = None) -> ET.Element:
        """
        As _request(), returning the boinc_gui_rpc_reply element, for a reply of more than one
        element
        """
        async with self._lock:
            whole = await self._raw_client.request(req)
            reply = self._check_reply(whole[0])
            if reply_tag is not None and reply.tag != reply_tag:
                # Not the reply to this request, so what comes next on the connection cannot be
                # trusted to be the reply to the next one either. Dropped while holding the lock,
                # so that no request waiting for its turn goes out on it.
                self._raw_client._abort()
                raise BOINCProtocolError(
                    f"{self._raw_client.host} answered {req.tag} with {reply.tag}, not {reply_tag}"
                )
        return whole

    @staticmethod
    def _check_reply(reply: ET.Element) -> ET.Element:
        if reply.tag == Tag.UNAUTHORIZED:
            raise BOINCAuthError("Not authorized: call authorize() with the right password first")
        elif reply.tag == Tag.ERROR:
            raise BOINCCommandError(reply.text)
        return reply

    async def _request_auth(self, req: ET.Element) -> Literal[True] | ET.Element:
        """
        Returns:
            True if answer was a single "success" tag
            The reply if answer was a non-trivial reply
        Raises BOINCAuthError if answer was a single "unauthorized" tag, and BOINCCommandError on
        error
        """
        return self.evaluate_reply(await self._request(req))

    @staticmethod
    def evaluate_reply(reply: ET.Element) -> Literal[True] | ET.Element:
        """
        Read the reply to a request that changes something

        Returns:
            True if the reply is success, and the reply itself otherwise.

        Raises:
            BOINCAuthError: The reply is unauthorized.
            BOINCCommandError: The reply is an error.
        """
        return True if RPCClient._check_reply(reply).tag == Tag.SUCCESS else reply

    async def exchange_versions(self) -> Version:
        """
        Get the version of the BOINC client

        Returns:
            A Version, a dict with major, minor and release, such as
            {"major": 7, "minor": 16, "release": 3}.
        """
        req = ET.Element(Tag.EXCHANGE_VERSIONS)
        return cast(Version, parse_generic(await self._request(req, Tag.SERVER_VERSION)))

    async def get_acct_mgr_info(self) -> AcctMgrInfo:
        """
        Get the account manager the BOINC client uses to choose its projects, such as BAM! or
        Science United, if any

        Returns:
            An AcctMgrInfo, a dict with acct_mgr_url and acct_mgr_name, "" without an account
            manager. have_credentials is True when BOINC has the login to it, and cookie_required,
            with cookie_failure_url, when the account manager needs a cookie from its website.
        """
        req = ET.Element(Tag.ACCT_MGR_INFO)
        reply = parse_generic(await self._request(req, Tag.ACCT_MGR_INFO))
        return cast(AcctMgrInfo, with_flags(reply, (Tag.HAVE_CREDENTIALS, Tag.COOKIE_REQUIRED)))

    async def get_cc_status(self) -> CcStatus:
        """
        Get the state of the BOINC client: its modes, why it is suspended, and its network

        Returns:
            A CcStatus, a dict with task_mode, task_suspend_reason, gpu_mode, network_mode and
            network_status among others. The modes and their *_perm are a Mode, the suspend reasons
            a SuspendReason, NOT_SUSPENDED when it is not, and network_status a NetworkStatus.
            task_mode_delay, gpu_mode_delay and network_mode_delay are the seconds left of a
            temporary mode, as float, and 0 without one. ams_password_error, disallow_attach and
            simple_gui_only are bool, and manager_must_quit is True only when an update asks the
            BOINC Manager to quit.
        """
        req = ET.Element(Tag.GET_CC_STATUS)
        reply = parse_generic(await self._request(req, Tag.CC_STATUS))
        return cast(CcStatus, with_flags(reply, (Tag.MANAGER_MUST_QUIT,)))

    async def get_daily_xfer_history(self) -> list[DailyXfer]:
        """
        Get how many bytes BOINC has uploaded and downloaded each day

        Returns:
            A list with a dict for each day with transfers, newest first, as BOINC keeps them, with
            when, the date in the time zone of the host BOINC runs on, and up and down, the bytes
            uploaded and downloaded, as float. BOINC keeps a year of them.
        """
        req = ET.Element(Tag.GET_DAILY_XFER_HISTORY)
        # The days come as repeated <dx> elements, which a dict keeps only the last of
        return [parse_generic(c) for c in await self._request(req, Tag.DAILY_XFERS)]

    async def get_disk_usage(self) -> DiskUsage:
        """
        Get how much of the disk BOINC and each project use, in bytes

        Returns:
            A DiskUsage, a dict with:
                project: A list with a dict for each project, with its master_url and disk_usage.
                d_total: Size of the disk.
                d_free: Free space on the disk.
                d_boinc: Space BOINC uses, leaving the projects out.
                d_allowed: Space BOINC may use, under its preferences.
        """
        req = ET.Element(Tag.GET_DISK_USAGE)
        rep = await self._request(req, Tag.DISK_USAGE_SUMMARY)
        # The projects come as repeated <project> elements, which a dict keeps only the last of,
        # so they are gathered in a list. The totals of the disk follow them.
        res: dict[str, Any] = {Tag.PROJECT: []}
        for c in rep:
            if c.tag == Tag.PROJECT:
                res[Tag.PROJECT].append(parse_generic(c))
            else:
                res[c.tag] = parse_generic(c)
        return cast(DiskUsage, res)

    async def get_file_transfers(self) -> list[FileTransfer]:
        """
        Get the files being uploaded or downloaded

        Returns:
            A list with a dict for each transfer, [] when there is none.
        """
        req = ET.Element(Tag.GET_FILE_TRANSFERS)
        return cast(list[FileTransfer], parse_generic(await self._request(req, Tag.FILE_TRANSFERS)))

    async def get_host_info(self) -> HostInfo:
        """
        Get the description of the host: its CPU, memory, disk, operating system and GPUs

        Returns:
            A HostInfo, a dict with domain_name, p_ncpus, p_model, m_nbytes, os_name and coprocs
            among others.
            p_calculated is when the CPU benchmarks last ran, as datetime in UTC, or None if never.
            coprocs is a dict of the GPUs by the name of their resource, as in the rsc_backoff_time
            of a project: NVIDIA, ATI, intel_gpu or apple_gpu. There is one of each kind, with how
            many there are in count.
            opencl_cpu_prop, the OpenCL properties of the CPU, is a list with one for each OpenCL
            platform, there only when there is one, and wsl, on Windows, a list of the WSL
            distributions.
            docker_type and docker_compose_type are a DockerType.
        """
        req = ET.Element(Tag.GET_HOST_INFO)
        return cast(HostInfo, parse_generic(await self._request(req, Tag.HOST_INFO)))

    async def get_message_count(self) -> int:
        """
        Get the sequence number of the newest message of the event log

        Returns:
            The number, an int. It is also the count of messages since the client started.
        """
        req = ET.Element(Tag.GET_MESSAGE_COUNT)
        return cast(int, parse_generic(await self._request(req, Tag.SEQNO)))

    async def get_messages(self, seqno: int = 0, translatable: bool = False) -> list[Message]:
        """
        Get the messages of the event log newer than a sequence number

        Args:
            seqno: Only the messages with a greater sequence number are returned. 0, the default,
                returns them all; get_message_count() - 3, the last three.
            translatable: Keep the _("...") markers around the text that the BOINC Manager
                translates. By default they are removed.

        Returns:
            A list with a dict for each message, oldest first, with project, pri, a
            MessagePriority, seqno, body and time. project is "" for a message from the client
            itself.
        """
        req = ET.Element(Tag.GET_MESSAGES)
        s = ET.SubElement(req, Tag.SEQNO)
        s.text = str(seqno)
        if translatable:
            ET.SubElement(req, Tag.TRANSLATABLE)
        return cast(list[Message], parse_generic(await self._request(req, Tag.MSGS)))

    async def get_state(self) -> ClientState:
        """
        Get the whole state of the BOINC client in one reply: the host, the projects and their apps,
        app versions, workunits and tasks, and the global preferences in use

        It is the largest reply, hundreds of kilobytes with many tasks. For what the other queries
        return, they are cheaper.

        Returns:
            A ClientState, a dict with:
                host_info: As get_host_info() returns it.
                projects: A list of the projects, as get_project_status() returns them.
                apps, app_versions, workunits: Lists of the apps, app versions and workunits of
                    every project, each with its project_url, a Project, as a task has.
                results: A list of the tasks, as get_results() returns them.
                net_stats, time_stats: The use of the network, and how much the client runs and
                    computes.
                global_preferences: The computing preferences in use.
                platform_name, platforms, core_client_major_version, core_client_minor_version,
                core_client_release, executing_as_daemon: The client and its platforms.
            and have_cuda, have_ati, and host_venue when the host has one.
        """
        req = ET.Element(Tag.GET_STATE)
        return cast(ClientState, parse_state(await self._request(req, Tag.CLIENT_STATE)))

    async def get_statistics(self) -> list[ProjectStatistics]:
        """
        Get the credit of the user and of the host for each day, by project, as the Statistics tab
        of the BOINC Manager draws it

        Returns:
            A list with a dict for each project, with:
                master_url: The URL of the project.
                daily_statistics: A list with a dict for each day, oldest first, with day, the
                    datetime in UTC of the midnight that begins it, and user_total_credit,
                    user_expavg_credit, host_total_credit and host_expavg_credit, as float, as
                    of the last reply of the project's scheduler that day. Only the days with a
                    reply are there, from the last save_stats_days of the BOINC configuration,
                    30 by default. When older days are dropped, the last of them is kept, dated
                    the first day of that window.
        """
        req = ET.Element(Tag.GET_STATISTICS)
        # The days come as repeated <daily_statistics> elements, which a dict keeps only the last
        # of, so they are gathered in a list.
        return [
            {
                "master_url": p.findtext(Tag.MASTER_URL, ""),
                "daily_statistics": [parse_generic(d) for d in p.findall(Tag.DAILY_STATISTICS)],
            }
            for p in await self._request(req, Tag.STATISTICS)
        ]

    async def get_newer_version(self) -> NewerVersion:
        """
        Get the newest version of the BOINC client, when it is newer than the one running

        BOINC asks the BOINC website for it before answering, so the reply may take seconds, and
        longer without network: give the client a timeout long enough.

        Returns:
            A dict with:
                newer_version: The version, such as "8.2.11", or "" when the one running is the
                    newest. When BOINC cannot reach the website, it is what it found the last
                    time.
                download_url: The page to download it from.
        """
        req = ET.Element(Tag.GET_NEWER_VERSION)
        # The two come as elements of their own, side by side in the reply
        reply = await self._request_reply(req, Tag.NEWER_VERSION)
        return cast(NewerVersion, {c.tag: parse_generic(c) for c in reply})

    async def get_notices(self, seqno: int = 0) -> Notices:
        """
        Get the notices newer than a sequence number, as the Notices tab of the BOINC Manager
        shows them: from the projects' news feeds, their schedulers and the client itself

        It needs authorize(), even from the host BOINC runs on; get_notices_public() does not.

        Args:
            seqno: Only the notices with a greater sequence number are returned. 0, the default,
                returns them all. Pass the greatest seqno got so far to get only the new ones.

        Returns:
            A dict with:
                refresh: True when BOINC has removed notices since the last call on this
                    connection. notices then holds all of them, to replace those got before
                    rather than be added to them.
                notices: A list with a dict for each notice, oldest first, with seqno, title,
                    description, an HTML text, create_time and arrival_time, as datetime in UTC,
                    project_name, "" for a notice of the client itself, category, client or
                    scheduler for theirs and "" for news, link and is_private.
        """
        return await self._get_notices(Tag.GET_NOTICES, seqno)

    async def get_notices_public(self, seqno: int = 0) -> Notices:
        """
        Get the notices that are not private, which needs no authorize()

        Args:
            seqno: As for get_notices().

        Returns:
            As get_notices(), leaving out the notices whose is_private is True.
        """
        return await self._get_notices(Tag.GET_NOTICES_PUBLIC, seqno)

    async def _get_notices(self, tag: str, seqno: int) -> Notices:
        req = ET.Element(tag)
        s = ET.SubElement(req, Tag.SEQNO)
        s.text = str(seqno)
        notices = [parse_generic(c) for c in await self._request(req, Tag.NOTICES)]
        # When notices have been removed, BOINC sends first a notice with seqno -1, which is not
        # one, and then all of them, as RPC_CLIENT::get_notices() in lib/gui_rpc_client_ops.cpp reads
        # it.
        refresh = any(n.get(Tag.SEQNO) == -1 for n in notices)
        return {
            "refresh": refresh,
            "notices": [n for n in notices if n.get(Tag.SEQNO) != -1],
        }

    async def get_old_results(self) -> list[OldResult]:
        """
        Get the tasks BOINC has reported and deleted in the last hour or so, which get_results() no
        longer has

        Returns:
            A list with a dict for each task, oldest first, with project_url, a Project,
            result_name, app_name and exit_status, elapsed_time and cpu_time, as timedelta, and
            completed_time and create_time, as datetime in UTC. create_time is when BOINC deleted
            it, after the project acknowledged its report. BOINC drops a task an hour after that,
            when it deletes another.
        """
        req = ET.Element(Tag.GET_OLD_RESULTS)
        # The tasks come as repeated <old_result> elements, which a dict keeps only the last of
        return [parse_generic(c) for c in await self._request(req, Tag.OLD_RESULTS)]

    async def get_project_status(self) -> list[Project]:
        """
        Get the projects the BOINC client is attached to

        Returns:
            A list with a Project for each one. Its fields are attributes, such as project_name or
            user_total_credit, and it compares equal to its master_url. rsc_backoff_time and
            rsc_backoff_interval are a dict by resource, such as CPU or NVIDIA: the datetime until
            which the project does not ask for work for it, or None, and the seconds it backs off
            for, as float. no_rsc_apps, no_rsc_ams, no_rsc_pref and no_rsc_config are a list of the
            resources each applies to, empty when none. sched_rpc_pending is a RpcReason, NONE
            when BOINC is not to contact the project. A flag BOINC sends only when it is set, such
            as suspended_via_gui or dont_request_more_work, is False when it does not, and a value
            it sends only sometimes, such as download_backoff, None.
        """
        req = ET.Element(Tag.GET_PROJECT_STATUS)
        return [parse_project(c) for c in await self._request(req, Tag.PROJECTS)]

    async def get_results(self, active_only: bool = False) -> list[Result]:
        """
        Get the tasks

        Args:
            active_only: Only the tasks BOINC has started and that have not finished, leaving out
                those waiting to start and those done.

        Returns:
            A list with a dict for each task, [] when there is none, with name, project_url,
            report_deadline and active_task among others. project_url is a Project, state a
            ResultState, and the active_task_state and scheduler_state of active_task an
            ActiveTaskState and a SchedulerState. A flag BOINC sends only when it is set, such as
            suspended_via_gui or ready_to_report, is False when it does not, and so are those of
            active_task. active_task is there only for a task BOINC has started.
        """
        req = ET.Element(Tag.GET_RESULTS)
        if active_only:
            ET.SubElement(req, Tag.ACTIVE_ONLY)
        return [cast(Result, parse_result(c)) for c in await self._request(req, Tag.RESULTS)]

    ######################################################################
    # Controlling the server
    ######################################################################

    async def abort_result(self, project_url: Project | str, name: str) -> Literal[True] | ET.Element:
        """
        Abort a task: BOINC stops it and reports it to its project as aborted. It cannot be undone.

        Args:
            project_url: The task's project, as a Project or its master URL, such as the
                project_url of a task from get_results().
            name: The task's name.

        Returns:
            True, or the reply when BOINC answers something other than success, as for
            evaluate_reply().
        """
        req = ET.Element(Tag.ABORT_RESULT)
        _append_project_element(req, project_url, name)
        return await self._request_auth(req)

    async def suspend_result(self, project_url: Project | str, name: str) -> Literal[True] | ET.Element:
        """
        Suspend a task until resume_result()

        Args:
            project_url: The task's project, as a Project or its master URL, such as the
                project_url of a task from get_results().
            name: The task's name.

        Returns:
            True, or the reply when BOINC answers something other than success, as for
            evaluate_reply().
        """
        req = ET.Element(Tag.SUSPEND_RESULT)
        _append_project_element(req, project_url, name)
        return await self._request_auth(req)

    async def resume_result(self, project_url: Project | str, name: str) -> Literal[True] | ET.Element:
        """
        Resume a task suspended by suspend_result()

        Args:
            project_url: The task's project, as a Project or its master URL, such as the
                project_url of a task from get_results().
            name: The task's name.

        Returns:
            True, or the reply when BOINC answers something other than success, as for
            evaluate_reply().
        """
        req = ET.Element(Tag.RESUME_RESULT)
        _append_project_element(req, project_url, name)
        return await self._request_auth(req)

    async def update_project(self, project: Project | str) -> Literal[True] | ET.Element:
        """
        Contact the project now, to report the tasks done and ask for work, as Update in the BOINC
        Manager, even if it is backed off

        Args:
            project: The project, as a Project from get_project_status() or its master URL.

        Returns:
            True, or the reply when BOINC answers something other than success, as for
            evaluate_reply(). A project the BOINC client is not attached to raises
            BOINCCommandError.
        """
        return await self._project_op(Tag.PROJECT_UPDATE, project)

    async def suspend_project(self, project: Project | str) -> Literal[True] | ET.Element:
        """
        Stop computing and transferring the tasks of a project until resume_project()

        Args:
            project: The project, as a Project from get_project_status() or its master URL.

        Returns:
            True, or the reply when BOINC answers something other than success, as for
            evaluate_reply(). A project the BOINC client is not attached to raises
            BOINCCommandError.
        """
        return await self._project_op(Tag.PROJECT_SUSPEND, project)

    async def resume_project(self, project: Project | str) -> Literal[True] | ET.Element:
        """
        Resume a project suspended by suspend_project()

        Args:
            project: The project, as a Project from get_project_status() or its master URL.

        Returns:
            True, or the reply when BOINC answers something other than success, as for
            evaluate_reply(). A project the BOINC client is not attached to raises
            BOINCCommandError.
        """
        return await self._project_op(Tag.PROJECT_RESUME, project)

    async def no_new_tasks(self, project: Project | str) -> Literal[True] | ET.Element:
        """
        Stop asking a project for work, as No new tasks in the BOINC Manager, until
        allow_new_tasks(). The tasks it has are still computed and reported.

        Args:
            project: The project, as a Project from get_project_status() or its master URL.

        Returns:
            True, or the reply when BOINC answers something other than success, as for
            evaluate_reply(). A project the BOINC client is not attached to raises
            BOINCCommandError.
        """
        return await self._project_op(Tag.PROJECT_NOMOREWORK, project)

    async def allow_new_tasks(self, project: Project | str) -> Literal[True] | ET.Element:
        """
        Ask a project for work again after no_new_tasks(), as Allow new tasks in the BOINC Manager

        Args:
            project: The project, as a Project from get_project_status() or its master URL.

        Returns:
            True, or the reply when BOINC answers something other than success, as for
            evaluate_reply(). A project the BOINC client is not attached to raises
            BOINCCommandError.
        """
        return await self._project_op(Tag.PROJECT_ALLOWMOREWORK, project)

    async def reset_project(self, project: Project | str) -> Literal[True] | ET.Element:
        """
        Reset a project, as Reset project in the BOINC Manager: abort its tasks, without reporting
        them, and delete its files, which it downloads again. It stays attached. It cannot be
        undone, and the work done on its tasks is lost.

        Args:
            project: The project, as a Project from get_project_status() or its master URL.

        Returns:
            True, or the reply when BOINC answers something other than success, as for
            evaluate_reply(). A project the BOINC client is not attached to raises
            BOINCCommandError.
        """
        return await self._project_op(Tag.PROJECT_RESET, project)

    async def detach_project(self, project: Project | str) -> Literal[True] | ET.Element:
        """
        Detach from a project, as Remove in the BOINC Manager: reset it and forget it. It cannot be
        undone, and the work done on its tasks is lost; to keep it, see detach_project_when_done().

        Args:
            project: The project, as a Project from get_project_status() or its master URL.

        Returns:
            True, or the reply when BOINC answers something other than success, as for
            evaluate_reply(). A project the BOINC client is not attached to raises
            BOINCCommandError, and so does one attached via an account manager, which only the
            account manager can detach.
        """
        return await self._project_op(Tag.PROJECT_DETACH, project)

    async def detach_project_when_done(self, project: Project | str) -> Literal[True] | ET.Element:
        """
        Detach from a project once its tasks are done and reported, without asking it for work
        meanwhile, as no_new_tasks() does. Until then dont_detach_project_when_done() cancels it.
        A project attached via an account manager is detached after the next request to the
        account manager.

        Args:
            project: The project, as a Project from get_project_status() or its master URL.

        Returns:
            True, or the reply when BOINC answers something other than success, as for
            evaluate_reply(). A project the BOINC client is not attached to raises
            BOINCCommandError.
        """
        return await self._project_op(Tag.PROJECT_DETACH_WHEN_DONE, project)

    async def dont_detach_project_when_done(self, project: Project | str) -> Literal[True] | ET.Element:
        """
        Cancel detach_project_when_done(), and ask the project for work again, as
        allow_new_tasks() does

        Args:
            project: The project, as a Project from get_project_status() or its master URL.

        Returns:
            True, or the reply when BOINC answers something other than success, as for
            evaluate_reply(). A project the BOINC client is not attached to raises
            BOINCCommandError.
        """
        return await self._project_op(Tag.PROJECT_DONT_DETACH_WHEN_DONE, project)

    async def retry_file_transfer(self, project_url: Project | str, name: str) -> Literal[True] | ET.Element:
        """
        Retry an upload or a download now, as Retry Now in the BOINC Manager, ending the backoff of
        the file and of the transfers of its project

        Args:
            project_url: The transfer's project, as a Project or its master URL, such as the
                project_url of a transfer from get_file_transfers().
            name: The name of the file, such as the name of a transfer from get_file_transfers().

        Returns:
            True, or the reply when BOINC answers something other than success, as for
            evaluate_reply(). A project, a file or a transfer BOINC does not have raises
            BOINCCommandError.
        """
        return await self._file_transfer_op(Tag.RETRY_FILE_TRANSFER, project_url, name)

    async def abort_file_transfer(self, project_url: Project | str, name: str) -> Literal[True] | ET.Element:
        """
        Abort an upload or a download, as Abort Transfer in the BOINC Manager. The tasks that need
        the file fail, and the work done on them is lost. It cannot be undone.

        Args:
            project_url: The transfer's project, as a Project or its master URL, such as the
                project_url of a transfer from get_file_transfers().
            name: The name of the file, such as the name of a transfer from get_file_transfers().

        Returns:
            True, or the reply when BOINC answers something other than success, as for
            evaluate_reply(). A project, a file or a transfer BOINC does not have raises
            BOINCCommandError.
        """
        return await self._file_transfer_op(Tag.ABORT_FILE_TRANSFER, project_url, name)

    async def _file_transfer_op(self, tag: str, project_url: Project | str, name: str) -> Literal[True] | ET.Element:
        req = ET.Element(tag)
        url = ET.SubElement(req, Tag.PROJECT_URL)
        url.text = str(project_url)
        filename = ET.SubElement(req, Tag.FILENAME)
        filename.text = name
        return await self._request_auth(req)

    async def _project_op(self, tag: str, project: Project | str) -> Literal[True] | ET.Element:
        req = ET.Element(tag)
        url = ET.SubElement(req, Tag.PROJECT_URL)
        url.text = str(project)
        return await self._request_auth(req)

    async def quit(self) -> Literal[True] | ET.Element:
        """
        Stop the BOINC client, and with it every task

        It stops the program on the host, not this client. Starting it again has to be done on the
        host.

        Returns:
            True, or the reply when BOINC answers something other than success.
        """
        return await self._request_auth(ET.Element(Tag.QUIT))

    async def network_available(self) -> Literal[True] | ET.Element:
        """
        Retry now the network communication BOINC has deferred, such as transfers that failed

        Returns:
            True, or the reply when BOINC answers something other than success.
        """
        return await self._request_auth(ET.Element(Tag.NETWORK_AVAILABLE))

    async def run_benchmarks(self) -> Literal[True] | ET.Element:
        """
        Run the CPU benchmarks now, as Run CPU benchmarks in the BOINC Manager, even when the
        configuration skips them. BOINC suspends the tasks while they run, with the suspend reason
        BENCHMARKS, and its log says when they start and end; get_host_info() has the results.

        Returns:
            True, or the reply when BOINC answers something other than success. It is True too
            when the benchmarks are already running, which BOINC only notes in its log.
        """
        return await self._request_auth(ET.Element(Tag.RUN_BENCHMARKS))

    async def read_cc_config(self) -> Literal[True] | ET.Element:
        """
        Read again the configuration files of the BOINC client, cc_config.xml and the app_config.xml
        of the projects, as Read config files in the BOINC Manager, after changing them

        Returns:
            True, or the reply when BOINC answers something other than success.
        """
        # BOINC writes every task after the success, which _request() leaves out
        return await self._request_auth(ET.Element(Tag.READ_CC_CONFIG))

    async def read_global_prefs_override(self) -> Literal[True] | ET.Element:
        """
        Read again the computing preferences of global_prefs_override.xml, as Read local prefs
        file in the BOINC Manager, after changing it

        Returns:
            True, or the reply when BOINC answers something other than success.
        """
        return await self._request_auth(ET.Element(Tag.READ_GLOBAL_PREFS_OVERRIDE))

    async def reset_host_info(self) -> Literal[True] | ET.Element:
        """
        Find out again the description of the host, such as its CPUs, memory and disks, for a
        change BOINC has not noticed, as after adding memory to a virtual machine

        Returns:
            True, or the reply when BOINC answers something other than success.
        """
        return await self._request_auth(ET.Element(Tag.RESET_HOST_INFO))

    async def set_language(self, language: str) -> Literal[True] | ET.Element:
        """
        Set the language of the user, which BOINC sends to the projects in its requests to them

        Args:
            language: The language, as a code such as "es". It goes in the Accept-Language header
                of those requests.

        Returns:
            True, or the reply when BOINC answers something other than success.
        """
        req = ET.Element(Tag.SET_LANGUAGE)
        a = ET.SubElement(req, Tag.LANGUAGE)
        a.text = language
        return await self._request_auth(req)

    async def set_run_mode(self, mode: Mode, duration: float = 0) -> Literal[True] | ET.Element:
        """
        Set when BOINC may compute

        Args:
            mode: The mode, a Mode.
            duration: Seconds the mode lasts before going back to the permanent one. 0, the
                default, makes it the permanent one.

        Returns:
            True, or the reply when BOINC answers something other than success.
        """
        req = ET.Element(Tag.SET_RUN_MODE)
        ET.SubElement(req, mode.name.lower())
        a = ET.SubElement(req, Tag.DURATION)
        a.text = str(duration)
        return await self._request_auth(req)

    async def set_network_mode(self, mode: Mode, duration: float = 0) -> Literal[True] | ET.Element:
        """
        Set when BOINC may use the network

        Args:
            mode: The mode, a Mode.
            duration: Seconds the mode lasts before going back to the permanent one. 0, the
                default, makes it the permanent one.

        Returns:
            True, or the reply when BOINC answers something other than success.
        """
        req = ET.Element(Tag.SET_NETWORK_MODE)
        ET.SubElement(req, mode.name.lower())
        a = ET.SubElement(req, Tag.DURATION)
        a.text = str(duration)
        return await self._request_auth(req)

    async def set_gpu_mode(self, mode: Mode, duration: float = 0) -> Literal[True] | ET.Element:
        """
        Set when BOINC may use the GPU

        Args:
            mode: The mode, a Mode.
            duration: Seconds the mode lasts before going back to the permanent one. 0, the
                default, makes it the permanent one.

        Returns:
            True, or the reply when BOINC answers something other than success.
        """
        req = ET.Element(Tag.SET_GPU_MODE)
        ET.SubElement(req, mode.name.lower())
        a = ET.SubElement(req, Tag.DURATION)
        a.text = str(duration)
        return await self._request_auth(req)
