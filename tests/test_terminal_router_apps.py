"""Tests for the Running Apps detector API (GET /api/apps)."""
from __future__ import annotations

import asyncio
import base64
import importlib.util
import ipaddress
import json
import os
import stat
import struct
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from holyclauder_router.apps import (  # noqa: E402
    APPS_CACHE_TTL_SECONDS,
    AppsService,
    DetectedApp,
    _extract_workspace_mount_source,
    _inspect_workspace_host_source,
    compose_project_dir_from_labels,
    detect_in_container_apps,
    detect_sibling_apps,
    is_workspace_container_path,
    map_compose_dir_to_workspace,
    normalize_posix_path,
    normalize_windows_path,
    parse_docker_containers_json,
    parse_proc_net_tcp,
)
from holyclauder_router.config import RouterConfig  # noqa: E402
from holyclauder_router.routing import is_apps_api_path  # noqa: E402

try:
    import aiohttp
    from aiohttp import ClientSession, web

    HAS_AIOHTTP = True
except ImportError:
    HAS_AIOHTTP = False


def _basic_header(password: str) -> str:
    token = base64.b64encode(f":{password}".encode("utf-8")).decode("ascii")
    return f"Basic {token}"


def _encode_proc_ipv4(ip_str: str) -> str:
    packed = ipaddress.IPv4Address(ip_str).packed
    word = struct.unpack("=I", packed)[0]
    return f"{word:08X}"


def _encode_proc_ipv6(ip_str: str) -> str:
    packed = ipaddress.IPv6Address(ip_str).packed
    words = struct.unpack("=4I", packed)
    return "".join(f"{w:08X}" for w in words)


def _proc_tcp_line(
    sl: int,
    ip_str: str,
    port: int,
    *,
    ipv6: bool = False,
    state: int = 0x0A,
    uid: int = 1000,
    inode: int = 10001,
) -> str:
    ip_hex = _encode_proc_ipv6(ip_str) if ipv6 else _encode_proc_ipv4(ip_str)
    rem_hex = ("0" * 32) if ipv6 else ("0" * 8)
    return (
        f"  {sl}: {ip_hex}:{port:04X} {rem_hex}:0000 {state:02X} "
        f"00000000:00000000 00:00000000 00000000  {uid}  0 {inode} 1 00000000 100 0 0 10 0"
    )


def _create_fake_pid(
    proc_root: Path,
    pid: int,
    *,
    inodes: list[int],
    argv: list[str],
    comm: str,
    cwd: str,
) -> None:
    pid_dir = proc_root / str(pid)
    fd_dir = pid_dir / "fd"
    fd_dir.mkdir(parents=True, exist_ok=True)
    for idx, inode in enumerate(inodes, start=3):
        os.symlink(f"socket:[{inode}]", fd_dir / str(idx))
    (pid_dir / "cmdline").write_bytes(b"\x00".join(a.encode("utf-8") for a in argv) + b"\x00")
    (pid_dir / "comm").write_text(f"{comm}\n", encoding="utf-8")
    os.symlink(cwd, pid_dir / "cwd")


class TestInContainerDetector(unittest.TestCase):
    def test_parses_ipv4_ipv6_dual_stack_labels_projects_and_excludes_reserved_and_db_ports(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory(prefix="hc-proc-test-") as tmp:
            proc_root = Path(tmp) / "proc"
            (proc_root / "net").mkdir(parents=True)

            tcp4_lines = [
                "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode",
                # Included: IPv4 Vite dev server (dual-stack with tcp6 below)
                _proc_tcp_line(0, "0.0.0.0", 5173, uid=1000, inode=20001),
                # Included: IPv4-only Python uvicorn server on 127.0.0.1
                _proc_tcp_line(1, "127.0.0.1", 8000, uid=1000, inode=20002),
                # Excluded: non-LISTEN (ESTABLISHED = 01)
                _proc_tcp_line(2, "127.0.0.1", 8080, state=0x01, uid=1000, inode=20003),
                # Excluded: root-owned process (uid=0)
                _proc_tcp_line(3, "0.0.0.0", 8081, uid=0, inode=20004),
                # Excluded: reserved core ports (22, 7681, 7682, 7683)
                _proc_tcp_line(4, "0.0.0.0", 22, uid=1000, inode=20005),
                _proc_tcp_line(5, "0.0.0.0", 7681, uid=1000, inode=20006),
                _proc_tcp_line(6, "127.0.0.1", 7682, uid=1000, inode=20007),
                _proc_tcp_line(7, "127.0.0.1", 7683, uid=1000, inode=20008),
                # Excluded: common DB/debug ports
                _proc_tcp_line(8, "127.0.0.1", 5432, uid=1000, inode=20009),
                _proc_tcp_line(9, "127.0.0.1", 3306, uid=1000, inode=20010),
                _proc_tcp_line(10, "127.0.0.1", 6379, uid=1000, inode=20011),
                _proc_tcp_line(11, "127.0.0.1", 27017, uid=1000, inode=20012),
                _proc_tcp_line(12, "127.0.0.1", 5672, uid=1000, inode=20013),
                _proc_tcp_line(13, "127.0.0.1", 9229, uid=1000, inode=20014),
            ]
            tcp6_lines = [
                "  sl  local_address                         remote_address                        st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode",
                # Dual-stack partner for port 5173
                _proc_tcp_line(0, "::", 5173, ipv6=True, uid=1000, inode=20021),
                # IPv6-only loopback server on [::1]:4321
                _proc_tcp_line(1, "::1", 4321, ipv6=True, uid=1000, inode=20022),
                # IPv4-mapped IPv6 server (::ffff:127.0.0.1:3000)
                _proc_tcp_line(2, "::ffff:127.0.0.1", 3000, ipv6=True, uid=1000, inode=20023),
                # IPv6 wildcard server on [::]:3001 (no tcp4 entry)
                _proc_tcp_line(3, "::", 3001, ipv6=True, uid=1000, inode=20024),
                # Excluded DB port on IPv6
                _proc_tcp_line(4, "::1", 6379, ipv6=True, uid=1000, inode=20025),
            ]

            (proc_root / "net" / "tcp").write_text("\n".join(tcp4_lines) + "\n", encoding="utf-8")
            (proc_root / "net" / "tcp6").write_text("\n".join(tcp6_lines) + "\n", encoding="utf-8")

            # Fake /proc/<pid> entries (including secret CLI flags that must NEVER leak!)
            _create_fake_pid(
                proc_root,
                101,
                inodes=[20001, 20021],
                argv=[
                    "/usr/local/bin/node",
                    "/workspace/todo-web/node_modules/.bin/vite",
                    "--host",
                    "0.0.0.0",
                    "--secret-token=TOP_SECRET_123",
                ],
                comm="node",
                cwd="/workspace/todo-web",
            )
            _create_fake_pid(
                proc_root,
                102,
                inodes=[20002],
                argv=["python3", "-m", "uvicorn", "app.main:app", "--port", "8000"],
                comm="python3",
                cwd="/workspace/api-backend/src",
            )
            _create_fake_pid(
                proc_root,
                103,
                inodes=[20022],
                argv=["node", "/workspace/astro-blog/node_modules/.bin/astro", "dev"],
                comm="node",
                cwd="/workspace/astro-blog",
            )
            _create_fake_pid(
                proc_root,
                104,
                inodes=[20023],
                argv=["node", "/workspace/shop/node_modules/next/dist/bin/next", "dev"],
                comm="node",
                cwd="/workspace",
            )
            _create_fake_pid(
                proc_root,
                105,
                inodes=[20024],
                argv=["python3", "-m", "http.server", "3001"],
                comm="python3",
                cwd="/workspace/.uploads",
            )

            apps = detect_in_container_apps(
                proc_root=proc_root,
                workspace_root="/workspace",
                owner_uid=1000,
            )

            by_port = {a.port: a for a in apps}
            self.assertEqual(sorted(by_port.keys()), [3000, 3001, 4321, 5173, 8000])

            # 5173: dual-stack Vite in /workspace/todo-web, zero secret leakage
            vite = by_port[5173]
            self.assertEqual(vite.source, "container")
            self.assertEqual(vite.family, "dual")
            self.assertEqual(vite.target_host, "127.0.0.1")
            self.assertFalse(vite.ipv6_only)
            self.assertEqual(vite.project, "todo-web")
            self.assertEqual(vite.process, "vite")
            self.assertEqual(vite.label, "todo-web (vite)")
            self.assertEqual(vite.preview_url, "/preview/5173/")
            self.assertEqual(vite.studio_url, "/studio?port=5173")
            self.assertEqual(vite.direct_url, "http://127.0.0.1:5173")
            self.assertEqual(vite.browser_url, "http://localhost:5173/")
            self.assertEqual(vite.browser_source, "container")
            self.assertEqual(vite.agent_cwd, "/workspace/todo-web")
            self.assertNotIn("agent_cwd", vite.to_public_dict())
            self.assertEqual(
                vite.to_public_dict()["browser_url"], "http://localhost:5173/"
            )
            self.assertNotIn("TOP_SECRET_123", json.dumps(vite.to_public_dict()))

            # 8000: IPv4-only uvicorn in /workspace/api-backend/src -> project api-backend
            api = by_port[8000]
            self.assertEqual(api.family, "ipv4")
            self.assertEqual(api.target_host, "127.0.0.1")
            self.assertEqual(api.project, "api-backend")
            self.assertEqual(api.process, "uvicorn")
            self.assertEqual(api.label, "api-backend (uvicorn)")

            # 4321: IPv6-only loopback [::1] Astro dev server
            astro = by_port[4321]
            self.assertEqual(astro.family, "ipv6")
            self.assertEqual(astro.bind, "::1")
            self.assertEqual(astro.target_host, "::1")
            self.assertTrue(astro.ipv6_only)
            self.assertEqual(astro.project, "astro-blog")
            self.assertEqual(astro.process, "astro")
            self.assertEqual(astro.label, "astro-blog (astro)")
            self.assertTrue(astro.to_public_dict().get("ipv6_only"))

            # 3000: IPv4-mapped IPv6 ::ffff:127.0.0.1 -> treated as ipv4, project from script argv
            nextjs = by_port[3000]
            self.assertEqual(nextjs.family, "ipv4")
            self.assertEqual(nextjs.target_host, "127.0.0.1")
            self.assertEqual(nextjs.project, "shop")
            self.assertEqual(nextjs.process, "next")
            self.assertEqual(nextjs.label, "shop (next)")
            self.assertEqual(nextjs.agent_cwd, "/workspace/shop")

            # 3001: IPv6 wildcard [::] in hidden .uploads dir -> project is None, process http.server
            py_srv = by_port[3001]
            self.assertEqual(py_srv.family, "ipv6")
            self.assertEqual(py_srv.bind, "::")
            self.assertEqual(py_srv.target_host, "::1")
            self.assertIsNone(py_srv.project)
            self.assertEqual(py_srv.process, "http.server")
            self.assertEqual(py_srv.label, "http.server")
            # No known project -> the agent still gets the workspace root.
            self.assertEqual(py_srv.agent_cwd, "/workspace")

    def test_parse_proc_net_tcp_handles_malformed_lines_cleanly(self) -> None:
        garbage = "\n".join(
            [
                "sl local_address rem_address st",
                "short line",
                "0: ZZZZZZZZ:1435 00000000:0000 0A 0:0 0:0 0 1000 0 12345",
                "1: 0100007F:ZZZZ 00000000:0000 0A 0:0 0:0 0 1000 0 12345",
                "2: 0100007F:1435 00000000:0000 ZZ 0:0 0:0 0 1000 0 12345",
                "3: 0100007F:1435 00000000:0000 0A 0:0 0:0 0 1000 0 0",
            ]
        )
        self.assertEqual(parse_proc_net_tcp(garbage, ipv6=False, owner_uid=1000), [])


class TestSiblingDockerDetector(unittest.TestCase):
    def test_parse_docker_containers_excludes_core_stack_and_db_brokers_and_deduplicates_ports(
        self,
    ) -> None:
        containers = [
            # Excluded: HolyClauder core container itself
            {
                "Id": "aaaa11112222333344445555",
                "Names": ["/holyclauder"],
                "Image": "holyclauder:local",
                "State": "running",
                "Labels": {
                    "com.docker.compose.project": "holyclauder",
                    "com.docker.compose.service": "holyclauder",
                },
                "Ports": [
                    {"IP": "127.0.0.1", "PrivatePort": 7681, "PublicPort": 7681, "Type": "tcp"},
                    {"IP": "127.0.0.1", "PrivatePort": 3000, "PublicPort": 3000, "Type": "tcp"},
                ],
            },
            # Excluded: core postgres
            {
                "Id": "bbbb11112222333344445555",
                "Names": ["/holyclauder-postgres-1"],
                "Image": "postgres:19.0-trixie",
                "State": "running",
                "Labels": {
                    "com.docker.compose.project": "holyclauder",
                    "com.docker.compose.service": "postgres",
                },
                "Ports": [
                    {"IP": "127.0.0.1", "PrivatePort": 5432, "PublicPort": 5432, "Type": "tcp"}
                ],
            },
            # Excluded: core pgadmin
            {
                "Id": "cccc11112222333344445555",
                "Names": ["/holyclauder-pgadmin-1"],
                "Image": "dpage/pgadmin4:9.12",
                "State": "running",
                "Labels": {
                    "com.docker.compose.project": "holyclauder",
                    "com.docker.compose.service": "pgadmin",
                },
                "Ports": [
                    {"IP": "127.0.0.1", "PrivatePort": 80, "PublicPort": 5050, "Type": "tcp"}
                ],
            },
            # Excluded: sibling app's own Redis cache (even if named "cache" via image)
            {
                "Id": "dddd11112222333344445555",
                "Names": ["/shop-cache-1"],
                "Image": "redis:7-alpine",
                "State": "running",
                "Labels": {
                    "com.docker.compose.project": "shop",
                    "com.docker.compose.service": "cache",
                },
                "Ports": [
                    {"IP": "127.0.0.1", "PrivatePort": 6379, "PublicPort": 16379, "Type": "tcp"}
                ],
            },
            # Excluded: sibling app's RabbitMQ broker
            {
                "Id": "eeee11112222333344445555",
                "Names": ["/shop-mq-1"],
                "Image": "rabbitmq:3-management",
                "State": "running",
                "Labels": {
                    "com.docker.compose.project": "shop",
                    "com.docker.compose.service": "rabbitmq",
                },
                "Ports": [
                    {"IP": "127.0.0.1", "PrivatePort": 15672, "PublicPort": 15672, "Type": "tcp"}
                ],
            },
            # Included: sibling web app with duplicate IPv4 + IPv6 entries, UDP, and unpublished port
            {
                "Id": "ffff11112222333344445555",
                "Names": ["/shop-web-1"],
                "Image": "shop-web:latest",
                "State": "running",
                "Labels": {
                    "com.docker.compose.project": "shop",
                    "com.docker.compose.service": "web",
                    "com.docker.compose.project.working_dir": "/workspace/shop",
                },
                "NetworkSettings": {
                    "Networks": {
                        "shop_default": {"IPAddress": "172.25.0.4"},
                        "holyclauder-preview": {"IPAddress": "172.26.0.2"},
                    }
                },
                "Ports": [
                    {"IP": "0.0.0.0", "PrivatePort": 3000, "PublicPort": 9000, "Type": "tcp"},
                    {"IP": "::", "PrivatePort": 3000, "PublicPort": 9000, "Type": "tcp"},
                    {"IP": "0.0.0.0", "PrivatePort": 3000, "PublicPort": 9000, "Type": "udp"},
                    {"PrivatePort": 9001, "Type": "tcp"},  # unpublished
                    {"IP": "127.0.0.1", "PrivatePort": 9229, "PublicPort": 9229, "Type": "tcp"},  # debug port
                ],
            },
            # Included: IPv6-only loopback Compose app, config_files fallback
            {
                "Id": "2222aaaa3333bbbb4444dddd",
                "Names": ["/dashboard-web-1"],
                "Image": "nginx:1.27-alpine",
                "State": "running",
                "Labels": {
                    "com.docker.compose.project": "dashboard",
                    "com.docker.compose.project.config_files": "/workspace/dashboard/compose.yaml",
                },
                "NetworkSettings": {
                    "Networks": {
                        "bridge": {"IPAddress": "172.17.0.9"},
                    }
                },
                "Ports": [
                    {"IP": "::1", "PrivatePort": 80, "PublicPort": 9080, "Type": "tcp"},
                ],
            },
            # Hidden: plain docker run container with no Compose labels
            {
                "Id": "1111aaaa2222bbbb3333cccc",
                "Names": ["/my-dashboard"],
                "Image": "nginx:1.27-alpine",
                "State": "running",
                "Labels": {},
                "NetworkSettings": {
                    "Networks": {
                        "bridge": {"IPAddress": "172.17.0.10"},
                    }
                },
                "Ports": [
                    {"IP": "::1", "PrivatePort": 80, "PublicPort": 9081, "Type": "tcp"},
                ],
            },
        ]

        apps = parse_docker_containers_json(
            containers,
            self_hostname="aaaa11112222",
            self_container_name="holyclauder",
        )
        self.assertEqual(len(apps), 2)
        self.assertEqual(sorted(a.port for a in apps), [9000, 9080])
        # The plain docker run container is hidden, never guessed.
        self.assertNotIn(9081, {a.port for a in apps})

        by_port = {a.port: a for a in apps}
        web_app = by_port[9000]
        self.assertEqual(web_app.source, "docker")
        self.assertEqual(web_app.family, "dual")
        self.assertEqual(web_app.label, "shop (web)")
        self.assertEqual(web_app.project, "shop")
        self.assertEqual(web_app.service, "web")
        self.assertEqual(web_app.container_name, "shop-web-1")
        self.assertEqual(web_app.private_port, 3000)
        self.assertEqual(web_app.public_port, 9000)
        self.assertEqual(web_app.preview_url, "/preview/9000/")
        self.assertEqual(web_app.studio_url, "/studio?port=9000")
        self.assertEqual(web_app.direct_url, "http://127.0.0.1:9000")
        self.assertEqual(web_app.agent_cwd, "/workspace/shop")
        self.assertNotIn("agent_cwd", web_app.to_public_dict())
        # The sibling shares the `holyclauder-preview` bridge, so Chromium
        # inside HolyClauder reaches it by Compose service DNS at the private
        # port, not by the host-side published port.
        self.assertEqual(web_app.browser_url, "http://web:3000/")
        self.assertEqual(web_app.browser_source, "sibling")
        self.assertEqual(
            web_app.to_public_dict()["browser_source"], "sibling"
        )
        # Internal networks are retained on DetectedApp for #50, not leaked in public dict
        self.assertEqual(web_app.networks.get("holyclauder-preview"), "172.26.0.2")
        self.assertNotIn("networks", web_app.to_public_dict())

        dash_app = by_port[9080]
        self.assertEqual(dash_app.source, "docker")
        self.assertEqual(dash_app.family, "ipv6")
        self.assertEqual(dash_app.label, "dashboard")
        self.assertEqual(dash_app.direct_url, "http://[::1]:9080")
        # config_files fallback maps /workspace/dashboard/compose.yaml to /workspace/dashboard.
        self.assertEqual(dash_app.agent_cwd, "/workspace/dashboard")
        # Not on a shared HolyClauder network -> reach the published port via
        # the Docker host gateway.
        self.assertEqual(
            dash_app.browser_url, "http://host.docker.internal:9080/"
        )
        self.assertEqual(dash_app.browser_source, "host")

    @unittest.skipUnless(HAS_AIOHTTP, "aiohttp not installed")
    def test_detect_sibling_apps_over_real_unix_socket_and_graceful_degradation(
        self,
    ) -> None:
        async def scenario() -> None:
            with tempfile.TemporaryDirectory(prefix="hc-dockersock-") as tmp:
                # 1. Missing socket -> graceful empty list, status="unmounted"
                missing = str(Path(tmp) / "does-not-exist.sock")
                apps_missing, status_missing = await detect_sibling_apps(
                    env={}, default_socket=missing
                )
                self.assertEqual(apps_missing, [])
                self.assertEqual(status_missing, "unmounted")

                # 2. Regular file instead of socket -> graceful empty list, status="error"
                reg_file = Path(tmp) / "not-a-sock"
                reg_file.write_text("hi", encoding="utf-8")
                apps_reg, status_reg = await detect_sibling_apps(
                    env={"DOCKER_HOST": f"unix://{reg_file}"}
                )
                self.assertEqual(apps_reg, [])
                self.assertEqual(status_reg, "error")

                # 3. External TCP DOCKER_HOST -> graceful empty list, status="external_host"
                apps_ext, status_ext = await detect_sibling_apps(
                    env={"DOCKER_HOST": "tcp://192.0.2.10:2375"}
                )
                self.assertEqual(apps_ext, [])
                self.assertEqual(status_ext, "external_host")

                # 4. Real Unix socket serving GET /containers/json
                sock_path = str(Path(tmp) / "docker.sock")
                requested_paths: list[str] = []

                async def containers_handler(request: web.Request) -> web.Response:
                    requested_paths.append(request.raw_path)
                    return web.json_response(
                        [
                            {
                                "Id": "9999000011112222",
                                "Names": ["/demo-frontend-1"],
                                "Image": "demo-frontend:dev",
                                "State": "running",
                                "Labels": {
                                    "com.docker.compose.project": "demo",
                                    "com.docker.compose.service": "frontend",
                                    "com.docker.compose.project.working_dir": "/workspace/demo",
                                },
                                "Ports": [
                                    {
                                        "IP": "127.0.0.1",
                                        "PrivatePort": 5173,
                                        "PublicPort": 9100,
                                        "Type": "tcp",
                                    },
                                    {
                                        "IP": "::1",
                                        "PrivatePort": 5173,
                                        "PublicPort": 9100,
                                        "Type": "tcp",
                                    },
                                ],
                            }
                        ]
                    )

                mock_docker = web.Application()
                mock_docker.router.add_get("/containers/json", containers_handler)
                runner = web.AppRunner(mock_docker)
                await runner.setup()
                site = web.UnixSite(runner, sock_path)
                await site.start()
                try:
                    apps_ok, status_ok = await detect_sibling_apps(
                        env={"DOCKER_HOST": f"unix://{sock_path}"}
                    )
                    self.assertEqual(status_ok, "ok")
                    self.assertEqual(requested_paths, ["/containers/json"])
                    self.assertEqual(len(apps_ok), 1)
                    self.assertEqual(apps_ok[0].port, 9100)
                    self.assertEqual(apps_ok[0].family, "dual")
                    self.assertEqual(apps_ok[0].label, "demo (frontend)")

                    # 5. Unreadable/unwritable socket (when non-root) -> permission_denied
                    if os.geteuid() != 0:
                        os.chmod(sock_path, 0o000)
                        try:
                            apps_perm, status_perm = await detect_sibling_apps(
                                env={"DOCKER_HOST": f"unix://{sock_path}"}
                            )
                            self.assertEqual(apps_perm, [])
                            self.assertEqual(status_perm, "permission_denied")
                        finally:
                            os.chmod(sock_path, stat.S_IRUSR | stat.S_IWUSR)
                finally:
                    await runner.cleanup()

        asyncio.run(scenario())


class TestWorkspacePathMapping(unittest.TestCase):
    def test_posix_normalization_collapses_dot_dotdot_and_duplicate_separators(
        self,
    ) -> None:
        self.assertEqual(
            normalize_posix_path("/workspace/./app//src/../lib"), "/workspace/app/lib"
        )
        self.assertEqual(normalize_posix_path("/workspace/"), "/workspace")
        self.assertEqual(normalize_posix_path("/workspace/sub/.."), "/workspace")
        self.assertEqual(normalize_posix_path("//workspace//app"), "/workspace/app")
        # Absolute paths clamp at the root; relative paths preserve leading
        # ``..`` segments so normalization is not lossy.
        self.assertEqual(normalize_posix_path("/../etc"), "/etc")
        self.assertEqual(normalize_posix_path("../app"), "../app")
        self.assertEqual(normalize_posix_path("../app/../lib"), "../lib")
        self.assertEqual(normalize_posix_path("a/../../b"), "../b")
        self.assertEqual(normalize_posix_path(".."), "..")
        self.assertIsNone(normalize_posix_path(""))
        self.assertIsNone(normalize_posix_path(None))

    def test_windows_normalization_uses_forward_slashes_and_drive_letter(self) -> None:
        self.assertEqual(
            normalize_windows_path("c:\\Users\\Me\\proj\\..\\app\\\\src"),
            "C:/Users/Me/app/src",
        )
        self.assertEqual(normalize_windows_path("D:/"), "D:/")
        self.assertIsNone(normalize_windows_path("/home/me/app"))
        self.assertIsNone(normalize_windows_path("relative\\path"))

    def test_compose_project_dir_prefers_working_dir_then_config_files(self) -> None:
        self.assertEqual(
            compose_project_dir_from_labels(
                {
                    "com.docker.compose.project.working_dir": "/workspace/app",
                    "com.docker.compose.config_files": "/other/compose.yaml",
                }
            ),
            "/workspace/app",
        )
        # Real Docker Compose project label, used when working_dir is absent.
        self.assertEqual(
            compose_project_dir_from_labels(
                {
                    "com.docker.compose.project.config_files": (
                        "/home/me/ws/app/compose.yaml,/home/me/ws/app/dev.yaml"
                    )
                }
            ),
            "/home/me/ws/app",
        )
        # The project-wide label wins over the legacy un-namespaced one.
        self.assertEqual(
            compose_project_dir_from_labels(
                {
                    "com.docker.compose.project.config_files": "/real/app/compose.yaml",
                    "com.docker.compose.config_files": "/legacy/app/compose.yaml",
                }
            ),
            "/real/app",
        )
        # Legacy label remains accepted for older Compose versions.
        self.assertEqual(
            compose_project_dir_from_labels(
                {
                    "com.docker.compose.config_files": (
                        "/home/me/ws/app/compose.yaml,/home/me/ws/app/dev.yaml"
                    )
                }
            ),
            "/home/me/ws/app",
        )
        self.assertEqual(
            compose_project_dir_from_labels(
                {"com.docker.compose.config_files": "C:\\Users\\Me\\ws\\app\\compose.yaml"}
            ),
            "C:/Users/Me/ws/app",
        )
        self.assertIsNone(compose_project_dir_from_labels({}))
        self.assertIsNone(compose_project_dir_from_labels(None))

    def test_container_workspace_paths_are_kept_without_a_host_source(self) -> None:
        self.assertEqual(
            map_compose_dir_to_workspace("/workspace/app"), "/workspace/app"
        )
        self.assertEqual(
            map_compose_dir_to_workspace("/workspace/./app/../app"), "/workspace/app"
        )
        self.assertEqual(map_compose_dir_to_workspace("/workspace"), "/workspace")
        self.assertIsNone(map_compose_dir_to_workspace("/workspaces/other"))

    def test_host_source_strips_and_reprefixes_posix_paths(self) -> None:
        source = "/home/me/holyclauder/workspace"
        self.assertEqual(
            map_compose_dir_to_workspace(
                f"{source}/app", workspace_host_source=source
            ),
            "/workspace/app",
        )
        self.assertEqual(
            map_compose_dir_to_workspace(source, workspace_host_source=source),
            "/workspace",
        )
        # POSIX comparisons are case-sensitive.
        self.assertIsNone(
            map_compose_dir_to_workspace(
                f"{source.upper()}/app", workspace_host_source=source
            )
        )
        # Prefix must land on a path boundary.
        self.assertIsNone(
            map_compose_dir_to_workspace(
                f"{source}-sibling/app", workspace_host_source=source
            )
        )
        # Outside the mount is hidden, never guessed.
        self.assertIsNone(
            map_compose_dir_to_workspace(
                "/home/me/other/app", workspace_host_source=source
            )
        )

    def test_windows_host_source_maps_case_insensitively(self) -> None:
        self.assertEqual(
            map_compose_dir_to_workspace(
                "C:\\Users\\Me\\Workspace\\MyApp",
                workspace_host_source="c:/users/me/workspace",
            ),
            "/workspace/MyApp",
        )
        self.assertIsNone(
            map_compose_dir_to_workspace(
                "D:\\Other\\MyApp",
                workspace_host_source="c:/users/me/workspace",
            )
        )

    def test_workspace_membership_helper(self) -> None:
        self.assertTrue(is_workspace_container_path("/workspace"))
        self.assertTrue(is_workspace_container_path("/workspace/app/../other"))
        self.assertFalse(is_workspace_container_path("/workspace-other"))
        self.assertFalse(is_workspace_container_path(None))
        self.assertTrue(
            is_workspace_container_path("/srv/ws/app", workspace_root="/srv/ws")
        )


class _FakeInspectResponse:
    def __init__(self, session: "_FakeInspectSession") -> None:
        self._session = session

    async def __aenter__(self) -> "_FakeInspectResponse":
        if self._session.delay:
            await asyncio.sleep(self._session.delay)
        return self

    async def __aexit__(self, *_exc: object) -> bool:
        return False

    @property
    def status(self) -> int:
        return self._session.status

    async def json(self, *, content_type: str | None = None) -> object:
        return self._session.payload


class _FakeInspectSession:
    def __init__(
        self,
        *,
        status: int = 200,
        payload: object = None,
        delay: float = 0.0,
    ) -> None:
        self.status = status
        self.payload = payload
        self.delay = delay
        self.requests = 0

    def get(self, _url: str) -> _FakeInspectResponse:
        self.requests += 1
        return _FakeInspectResponse(self)


class TestWorkspaceMountInspection(unittest.TestCase):
    def test_extract_workspace_mount_selects_the_normalized_workspace_mount(
        self,
    ) -> None:
        payload = {
            "Mounts": [
                {"Source": "/host/data", "Destination": "/data"},
                {"Source": "/host/ws", "Destination": "/workspace/"},
            ]
        }
        self.assertEqual(_extract_workspace_mount_source(payload), "/host/ws")
        # A mount nested under /workspace does not match the root, and the
        # exact root is selected regardless of mount order.
        nested = {
            "Mounts": [
                {"Source": "/host/nested", "Destination": "/workspace/sub"},
                {"Source": "/host/root", "Destination": "/workspace"},
            ]
        }
        self.assertEqual(_extract_workspace_mount_source(nested), "/host/root")
        self.assertIsNone(_extract_workspace_mount_source({"Mounts": []}))
        self.assertIsNone(
            _extract_workspace_mount_source(
                {
                    "Mounts": [
                        {"Source": "/host/sub", "Destination": "/workspace/sub"}
                    ]
                }
            )
        )
        self.assertEqual(
            _extract_workspace_mount_source(
                {
                    "Mounts": [
                        {"Source": "/srv/ws", "Destination": "/srv/ws/"}
                    ]
                },
                workspace_root="/srv/ws",
            ),
            "/srv/ws",
        )

    @unittest.skipUnless(HAS_AIOHTTP, "aiohttp not installed")
    def test_inspect_failure_degrades_to_none(self) -> None:
        session = _FakeInspectSession(status=500)
        result = asyncio.run(
            _inspect_workspace_host_source(session, ("first", "second"))
        )
        self.assertIsNone(result)
        self.assertEqual(session.requests, 2)

    @unittest.skipUnless(HAS_AIOHTTP, "aiohttp not installed")
    def test_inspect_stops_after_the_first_successful_payload(self) -> None:
        session = _FakeInspectSession(
            payload={
                "Mounts": [
                    {"Source": "/host/ws", "Destination": "/workspace"}
                ]
            }
        )
        result = asyncio.run(
            _inspect_workspace_host_source(session, ("first", "second"))
        )
        self.assertEqual(result, "/host/ws")
        self.assertEqual(session.requests, 1)

    @unittest.skipUnless(HAS_AIOHTTP, "aiohttp not installed")
    def test_inspect_budget_bounds_the_whole_candidate_loop(self) -> None:
        async def scenario() -> tuple[str | None, float, _FakeInspectSession]:
            session = _FakeInspectSession(delay=5.0)
            loop = asyncio.get_running_loop()
            started = loop.time()
            result = await _inspect_workspace_host_source(
                session, ("first", "second", "third"), budget=0.05
            )
            return result, loop.time() - started, session

        result, elapsed, session = asyncio.run(scenario())
        self.assertIsNone(result)
        self.assertLess(elapsed, 1.0)
        self.assertEqual(session.requests, 1)


class TestWorkspaceScopedSiblingDetection(unittest.TestCase):
    def test_parse_includes_only_compose_projects_under_the_workspace_host_source(
        self,
    ) -> None:
        host_source = "/home/me/holyclauder/workspace"

        def compose_container(
            cid: str, project: str, working_dir: str, public_port: int
        ) -> dict:
            return {
                "Id": cid,
                "Names": [f"/{project}-web-1"],
                "Image": f"{project}:dev",
                "State": "running",
                "Labels": {
                    "com.docker.compose.project": project,
                    "com.docker.compose.service": "web",
                    "com.docker.compose.project.working_dir": working_dir,
                },
                "Ports": [
                    {
                        "IP": "127.0.0.1",
                        "PrivatePort": 3000,
                        "PublicPort": public_port,
                        "Type": "tcp",
                    }
                ],
            }

        containers = [
            compose_container("a" * 12, "inside", f"{host_source}/inside", 9101),
            compose_container("b" * 12, "sub", f"{host_source}/team/sub", 9102),
            compose_container("c" * 12, "outside", "/home/me/other/outside", 9103),
            compose_container("d" * 12, "prefix", f"{host_source}-sibling/app", 9104),
            {
                "Id": "e" * 12,
                "Names": ["/plain"],
                "Image": "nginx:alpine",
                "State": "running",
                "Labels": {},
                "Ports": [
                    {
                        "IP": "127.0.0.1",
                        "PrivatePort": 80,
                        "PublicPort": 9105,
                        "Type": "tcp",
                    }
                ],
            },
        ]

        apps = parse_docker_containers_json(
            containers, workspace_host_source=host_source
        )
        by_port = {app.port: app for app in apps}
        self.assertEqual(sorted(by_port), [9101, 9102])
        self.assertEqual(by_port[9101].agent_cwd, "/workspace/inside")
        self.assertEqual(by_port[9102].agent_cwd, "/workspace/team/sub")

    def test_injected_sibling_apps_outside_the_workspace_are_dropped(self) -> None:
        def fake_container() -> list[DetectedApp]:
            return [
                DetectedApp(
                    port=5173,
                    source="container",
                    label="todo (vite)",
                    family="ipv4",
                    target_host="127.0.0.1",
                    preview_url="/preview/5173/",
                    studio_url="/studio?port=5173",
                    direct_url="http://127.0.0.1:5173",
                    project="todo",
                    agent_cwd="/workspace/todo",
                )
            ]

        def sibling(port: int, agent_cwd: str | None) -> DetectedApp:
            return DetectedApp(
                port=port,
                source="docker",
                label="shop (web)",
                family="ipv4",
                target_host="127.0.0.1",
                preview_url=f"/preview/{port}/",
                studio_url=f"/studio?port={port}",
                direct_url=f"http://127.0.0.1:{port}",
                project="shop",
                service="web",
                private_port=3000,
                public_port=port,
                host_ip="127.0.0.1",
                agent_cwd=agent_cwd,
            )

        async def fake_sibling() -> tuple[list[DetectedApp], str]:
            return (
                [
                    sibling(9101, "/workspace/shop"),
                    sibling(9102, None),
                    sibling(9103, "/not-workspace/shop"),
                    sibling(9104, "/workspace-other/shop"),
                ],
                "ok",
            )

        service = AppsService(
            container_detector=fake_container,
            sibling_detector=fake_sibling,
        )
        payload = asyncio.run(service.get_apps())
        self.assertEqual([app["port"] for app in payload["apps"]], [5173, 9101])
        # Public payload does not expose the internal agent directory.
        for app in payload["apps"]:
            self.assertNotIn("agent_cwd", app)

        async def lookup() -> None:
            self.assertIsNotNone(await service.find_app_by_port(9101))
            self.assertIsNone(await service.find_app_by_port(9102))
            self.assertIsNone(await service.find_app_by_port(9103))

        asyncio.run(lookup())


    @unittest.skipUnless(HAS_AIOHTTP, "aiohttp not installed")
    def test_detect_sibling_apps_self_inspect_and_override_precedence(self) -> None:
        async def scenario() -> None:
            host_source = "/home/me/holyclauder/workspace"
            inspect_hits: list[str] = []
            containers = [
                {
                    "Id": "aaaa000011112222",
                    "Names": ["/inside-web-1"],
                    "Image": "inside:dev",
                    "State": "running",
                    "Labels": {
                        "com.docker.compose.project": "inside",
                        "com.docker.compose.service": "web",
                        "com.docker.compose.project.working_dir": f"{host_source}/inside",
                    },
                    "Ports": [
                        {
                            "IP": "127.0.0.1",
                            "PrivatePort": 3000,
                            "PublicPort": 9101,
                            "Type": "tcp",
                        }
                    ],
                },
                {
                    "Id": "bbbb000011112222",
                    "Names": ["/outside-web-1"],
                    "Image": "outside:dev",
                    "State": "running",
                    "Labels": {
                        "com.docker.compose.project": "outside",
                        "com.docker.compose.service": "web",
                        "com.docker.compose.project.working_dir": "/home/me/other/outside",
                    },
                    "Ports": [
                        {
                            "IP": "127.0.0.1",
                            "PrivatePort": 3000,
                            "PublicPort": 9102,
                            "Type": "tcp",
                        }
                    ],
                },
                {
                    "Id": "cccc000011112222",
                    "Names": ["/plain"],
                    "Image": "nginx:alpine",
                    "State": "running",
                    "Labels": {},
                    "Ports": [
                        {
                            "IP": "127.0.0.1",
                            "PrivatePort": 80,
                            "PublicPort": 9103,
                            "Type": "tcp",
                        }
                    ],
                },
            ]

            async def inspect_handler(request: web.Request) -> web.Response:
                inspect_hits.append(request.raw_path)
                return web.json_response(
                    {
                        "Mounts": [
                            {
                                "Type": "bind",
                                "Source": host_source,
                                "Destination": "/workspace",
                            }
                        ]
                    }
                )

            async def containers_handler(_request: web.Request) -> web.Response:
                return web.json_response(containers)

            with tempfile.TemporaryDirectory(prefix="hc-wssock-") as tmp:
                sock_path = str(Path(tmp) / "docker.sock")
                mock_docker = web.Application()
                mock_docker.router.add_get("/containers/json", containers_handler)
                mock_docker.router.add_get(
                    "/containers/{candidate}/json", inspect_handler
                )
                runner = web.AppRunner(mock_docker)
                await runner.setup()
                site = web.UnixSite(runner, sock_path)
                await site.start()
                try:
                    apps, status = await detect_sibling_apps(
                        env={"DOCKER_HOST": f"unix://{sock_path}"}
                    )
                    self.assertEqual(status, "ok")
                    self.assertEqual([app.port for app in apps], [9101])
                    self.assertEqual(apps[0].agent_cwd, "/workspace/inside")
                    # Self-inspection was attempted through the socket.
                    self.assertTrue(inspect_hits)
                    self.assertTrue(
                        all(path.endswith("/json") for path in inspect_hits)
                    )

                    # An explicit override wins and skips self-inspection.
                    inspect_hits.clear()
                    apps_override, status_override = await detect_sibling_apps(
                        env={
                            "DOCKER_HOST": f"unix://{sock_path}",
                            "HOLYCLAUDER_WORKSPACE_HOST_PATH": host_source,
                        }
                    )
                    self.assertEqual(status_override, "ok")
                    self.assertEqual([app.port for app in apps_override], [9101])
                    self.assertEqual(inspect_hits, [])

                    # An empty override is treated as unset, so self-inspection
                    # still runs and still resolves the workspace source.
                    inspect_hits.clear()
                    apps_empty, status_empty = await detect_sibling_apps(
                        env={
                            "DOCKER_HOST": f"unix://{sock_path}",
                            "HOLYCLAUDER_WORKSPACE_HOST_PATH": "",
                        }
                    )
                    self.assertEqual(status_empty, "ok")
                    self.assertEqual([app.port for app in apps_empty], [9101])
                    self.assertTrue(inspect_hits)
                finally:
                    await runner.cleanup()

        asyncio.run(scenario())


class TestAppsServiceAndHttpApi(unittest.TestCase):
    def test_browser_and_router_ports_never_appear_in_app_inventory(self) -> None:
        overrides = {
            "HOLYCLAUDER_ROUTER_PORT": "18381",
            "HOLYCLAUDER_BROWSER_NOVNC_PORT": "16080",
            "HOLYCLAUDER_BROWSER_VNC_PORT": "15900",
            "HOLYCLAUDER_BROWSER_CONTAINER_PORT": "17684",
            "HOLYCLAUDER_BROWSER_CDP_PORT": "19222",
            "HOLYCLAUDER_BROWSER_BACKEND": "http://127.0.0.1:17080",
        }
        for extra in ({}, overrides):
            config = RouterConfig.from_env({"TTYD_PASSWORD": "pw", **extra})
            with tempfile.TemporaryDirectory(prefix="hc-apps-reserved-") as tmp:
                proc_root = Path(tmp) / "proc"
                (proc_root / "net").mkdir(parents=True)
                lines = [
                    "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode"
                ]
                for idx, port in enumerate(
                    sorted(config.reserved_app_ports) + [5173]
                ):
                    lines.append(
                        _proc_tcp_line(
                            idx,
                            "127.0.0.1",
                            port,
                            uid=1000,
                            inode=30000 + idx,
                        )
                    )
                (proc_root / "net" / "tcp").write_text(
                    "\n".join(lines) + "\n", encoding="utf-8"
                )
                service = AppsService(
                    proc_root=proc_root,
                    workspace_root="/workspace",
                    owner_uid=1000,
                    router_port=config.listen_port,
                    reserved_ports=config.reserved_app_ports,
                    env={},
                    default_socket=str(Path(tmp) / "missing-docker.sock"),
                )
                payload = asyncio.run(service.get_apps())
                ports = {app["port"] for app in payload["apps"]}
                self.assertEqual(ports, {5173}, extra)
                self.assertTrue(
                    ports.isdisjoint(config.reserved_app_ports | {7684, 9222})
                )

    def test_custom_detector_cannot_surface_a_reserved_port(self) -> None:
        def fake_container() -> list[DetectedApp]:
            return [
                DetectedApp(
                    port=7684,
                    source="container",
                    label="python",
                    family="ipv4",
                    target_host="127.0.0.1",
                    preview_url="/preview/7684/",
                    studio_url="/studio?port=7684",
                    direct_url="http://127.0.0.1:7684",
                )
            ]

        async def fake_sibling() -> tuple[list[DetectedApp], str]:
            return [], "unmounted"

        service = AppsService(
            container_detector=fake_container,
            sibling_detector=fake_sibling,
            reserved_ports=frozenset({7684}),
        )
        payload = asyncio.run(service.get_apps())
        self.assertEqual(payload["apps"], [])

    def test_create_app_and_get_preview_service_wire_reserved_ports(self) -> None:
        overrides = {
            "TTYD_PASSWORD": "apps-pass",
            "HOLYCLAUDER_ROUTER_PORT": "18381",
            "HOLYCLAUDER_BROWSER_NOVNC_PORT": "16080",
            "HOLYCLAUDER_BROWSER_VNC_PORT": "15900",
            "HOLYCLAUDER_BROWSER_CONTAINER_PORT": "17684",
            "HOLYCLAUDER_BROWSER_CDP_PORT": "19222",
            "HOLYCLAUDER_BROWSER_BACKEND": "http://127.0.0.1:17080",
        }
        previous_pw = os.environ.get("TTYD_PASSWORD")
        os.environ["TTYD_PASSWORD"] = "apps-pass"
        try:
            spec = importlib.util.spec_from_file_location(
                "terminal_router_apps_wiring_test",
                SCRIPTS_DIR / "terminal-router.py",
            )
            assert spec is not None and spec.loader is not None
            router_mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(router_mod)
        finally:
            if previous_pw is None:
                os.environ.pop("TTYD_PASSWORD", None)
            else:
                os.environ["TTYD_PASSWORD"] = previous_pw

        config = RouterConfig.from_env(overrides)
        expected = {16080, 15900, 17684, 19222, 17080, 18381}
        app = router_mod.create_app(config)
        apps_service = app["apps_service"]
        preview_service = app["preview_service"]
        for port in expected:
            self.assertIn(port, apps_service.reserved_ports)
            self.assertTrue(preview_service.is_reserved_port(port))
        for port in (22, 5432, 7681, 7682, 7683):
            self.assertTrue(preview_service.is_reserved_port(port))

        # The lazy builder used when a request arrives without a pre-wired
        # PreviewService must reach the same conclusion.
        bare_app = web.Application()
        bare_app["config"] = config
        rebuilt = router_mod._get_preview_service(bare_app)
        for port in expected | {22, 5432, 7681, 7682, 7683}:
            self.assertTrue(rebuilt.is_reserved_port(port), port)

    def test_ttl_cache_single_flight_refresh_fault_isolation_and_port_lookup(
        self,
    ) -> None:
        async def scenario() -> None:
            self.assertEqual(APPS_CACHE_TTL_SECONDS, 2.0)
            now_mono = [50.0]
            counts = {"container": 0, "sibling": 0}
            sibling_should_fail = [False]

            def fake_container() -> list[DetectedApp]:
                counts["container"] += 1
                return [
                    DetectedApp(
                        port=5173,
                        source="container",
                        label="todo (vite)",
                        family="ipv4",
                        target_host="127.0.0.1",
                        preview_url="/preview/5173/",
                        studio_url="/studio?port=5173",
                        direct_url="http://127.0.0.1:5173",
                        project="todo",
                        process="vite",
                        bind="0.0.0.0",
                    )
                ]

            async def fake_sibling() -> tuple[list[DetectedApp], str]:
                counts["sibling"] += 1
                await asyncio.sleep(0.03)
                if sibling_should_fail[0]:
                    raise RuntimeError("docker_socket_boom")
                return (
                    [
                        DetectedApp(
                            port=9000,
                            source="docker",
                            label="shop (web)",
                            family="dual",
                            target_host="127.0.0.1",
                            preview_url="/preview/9000/",
                            studio_url="/studio?port=9000",
                            direct_url="http://127.0.0.1:9000",
                            project="shop",
                            service="web",
                            container_id="abc123def456",
                            container_name="shop-web-1",
                            private_port=3000,
                            public_port=9000,
                            host_ip="127.0.0.1",
                            networks={"holyclauder-preview": "172.26.0.2"},
                            agent_cwd="/workspace/shop",
                        )
                    ],
                    "ok",
                )

            service = AppsService(
                container_detector=fake_container,
                sibling_detector=fake_sibling,
                ttl_seconds=APPS_CACHE_TTL_SECONDS,
                clock=lambda: now_mono[0],
            )

            # Single-flight: concurrent calls execute detectors only once
            r1, r2 = await asyncio.gather(service.get_apps(), service.get_apps())
            self.assertEqual(r1, r2)
            self.assertEqual(counts, {"container": 1, "sibling": 1})
            self.assertTrue(r1["ok"])
            self.assertTrue(r1["docker"]["available"])
            self.assertEqual([a["port"] for a in r1["apps"]], [5173, 9000])

            # Reusable lookup for /preview/<port>/ reuses cache
            target = await service.find_app_by_port(9000)
            self.assertIsNotNone(target)
            assert target is not None
            self.assertEqual(target.private_port, 3000)
            self.assertEqual(target.networks.get("holyclauder-preview"), "172.26.0.2")
            self.assertEqual(counts, {"container": 1, "sibling": 1})
            self.assertIsNone(await service.find_app_by_port(9999))

            # Within 2s TTL -> still cached
            now_mono[0] = 51.9
            await service.get_apps()
            self.assertEqual(counts, {"container": 1, "sibling": 1})

            # Explicit refresh bypasses TTL immediately
            await service.get_apps(refresh=True)
            self.assertEqual(counts, {"container": 2, "sibling": 2})

            # After 2s TTL expires -> re-detects; fault isolation preserves container apps
            sibling_should_fail[0] = True
            now_mono[0] = 54.5
            r3 = await service.get_apps()
            self.assertEqual(counts, {"container": 3, "sibling": 3})
            self.assertFalse(r3["docker"]["available"])
            self.assertEqual(r3["docker"]["status"], "error")
            self.assertEqual([a["port"] for a in r3["apps"]], [5173])

        asyncio.run(scenario())

    @unittest.skipUnless(HAS_AIOHTTP, "aiohttp not installed")
    def test_http_api_apps_auth_caching_refresh_and_methods(self) -> None:
        self.assertTrue(is_apps_api_path("/api/apps"))
        self.assertTrue(is_apps_api_path("/api/apps?refresh=1"))
        self.assertFalse(is_apps_api_path("/api/apps/extra"))

        async def scenario() -> None:
            previous_pw = os.environ.get("TTYD_PASSWORD")
            os.environ["TTYD_PASSWORD"] = "apps-pass"
            try:
                spec = importlib.util.spec_from_file_location(
                    "terminal_router_apps_http_test",
                    SCRIPTS_DIR / "terminal-router.py",
                )
                assert spec is not None and spec.loader is not None
                router_mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(router_mod)
            finally:
                if previous_pw is None:
                    os.environ.pop("TTYD_PASSWORD", None)
                else:
                    os.environ["TTYD_PASSWORD"] = previous_pw

            detect_hits = 0

            def fake_container() -> list[DetectedApp]:
                nonlocal detect_hits
                detect_hits += 1
                return [
                    DetectedApp(
                        port=5173,
                        source="container",
                        label="vibe-app (vite)",
                        family="ipv4",
                        target_host="127.0.0.1",
                        preview_url="/preview/5173/",
                        studio_url="/studio?port=5173",
                        direct_url="http://127.0.0.1:5173",
                        project="vibe-app",
                        process="vite",
                        bind="0.0.0.0",
                    )
                ]

            async def fake_sibling() -> tuple[list[DetectedApp], str]:
                return [], "unmounted"

            service = AppsService(
                container_detector=fake_container,
                sibling_detector=fake_sibling,
                ttl_seconds=2.0,
            )

            cfg = RouterConfig(password=b"apps-pass")
            app = router_mod.create_app(cfg, apps_service=service)
            runner = web.AppRunner(app)
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
            base_url = f"http://127.0.0.1:{port}"
            auth = {"Authorization": _basic_header("apps-pass")}

            try:
                async with ClientSession() as client:
                    # Unauthenticated -> 401
                    async with client.get(base_url + "/api/apps") as resp:
                        self.assertEqual(resp.status, 401)
                        self.assertEqual(
                            resp.headers.get("WWW-Authenticate"),
                            'Basic realm="holyclauder"',
                        )

                    # Authenticated GET -> 200 JSON, Cache-Control: no-store
                    async with client.get(base_url + "/api/apps", headers=auth) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                        data = await resp.json()
                        self.assertTrue(data["ok"])
                        self.assertEqual(data["docker"]["status"], "unmounted")
                        self.assertFalse(data["docker"]["available"])
                        self.assertEqual(len(data["apps"]), 1)
                        self.assertEqual(data["apps"][0]["port"], 5173)
                        self.assertEqual(data["apps"][0]["label"], "vibe-app (vite)")
                    self.assertEqual(detect_hits, 1)

                    # Second GET hits 2s TTL cache
                    async with client.get(base_url + "/api/apps", headers=auth) as resp:
                        self.assertEqual(resp.status, 200)
                    self.assertEqual(detect_hits, 1)

                    # ?refresh=1 bypasses cache
                    async with client.get(
                        base_url + "/api/apps?refresh=1", headers=auth
                    ) as resp:
                        self.assertEqual(resp.status, 200)
                    self.assertEqual(detect_hits, 2)

                    # HEAD -> 200 empty; POST -> 405
                    async with client.head(base_url + "/api/apps", headers=auth) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertEqual(await resp.read(), b"")
                    async with client.post(base_url + "/api/apps", headers=auth) as resp:
                        self.assertEqual(resp.status, 405)
                        self.assertEqual(resp.headers.get("Allow"), "GET, HEAD")
            finally:
                await runner.cleanup()

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
