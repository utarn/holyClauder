"""Tests for shared self-container identification (Preview + Running Apps)."""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from holyclauder_router.apps import (  # noqa: E402
    AppsService,
    detect_sibling_apps,
    parse_docker_containers_json,
)
from holyclauder_router.preview import PreviewService  # noqa: E402
from holyclauder_router.self_id import (  # noqa: E402
    DEFAULT_CONTAINER_NAME,
    detect_self_container_id,
    resolve_self_container,
)

try:
    from aiohttp import web

    HAS_AIOHTTP = True
except ImportError:  # pragma: no cover - aiohttp is pinned in runtime image
    HAS_AIOHTTP = False

CID_A = "a" * 64
CID_B = "b" * 64


def _empty_siblings() -> tuple[list, str]:
    return [], "unmounted"


class TestDetectSelfContainerId(unittest.TestCase):
    def test_mountinfo_id_wins_over_cgroup(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hc-selfid-") as tmp:
            mountinfo = Path(tmp) / "mountinfo"
            cgroup = Path(tmp) / "cgroup"
            mountinfo.write_text(
                f"123 45 0:80 /docker/containers/{CID_A}/hostname "
                "/etc/hostname rw - ext4 /dev/sda1 rw\n",
                encoding="utf-8",
            )
            cgroup.write_text(f"0::/docker-{CID_B}.scope\n", encoding="utf-8")
            self.assertEqual(
                detect_self_container_id(str(mountinfo), str(cgroup)), CID_A
            )

    def test_cgroup_is_used_when_mountinfo_has_no_id(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hc-selfid-") as tmp:
            mountinfo = Path(tmp) / "mountinfo"
            cgroup = Path(tmp) / "cgroup"
            mountinfo.write_text("not a container mount\n", encoding="utf-8")
            cgroup.write_text(
                f"0::/system.slice/docker-{CID_B}.scope\n", encoding="utf-8"
            )
            self.assertEqual(
                detect_self_container_id(str(mountinfo), str(cgroup)), CID_B
            )

    def test_missing_or_unrelated_proc_files_return_none(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hc-selfid-") as tmp:
            mountinfo = Path(tmp) / "mountinfo"
            cgroup = Path(tmp) / "cgroup"
            mountinfo.write_text("rootfs / rootfs rw 0 0\n", encoding="utf-8")
            cgroup.write_text("0::/user.slice/session-1.scope\n", encoding="utf-8")
            self.assertIsNone(
                detect_self_container_id(str(mountinfo), str(cgroup))
            )
        self.assertIsNone(
            detect_self_container_id(
                "/nonexistent/mountinfo", "/nonexistent/cgroup"
            )
        )


class TestResolveSelfContainer(unittest.TestCase):
    def _resolve(self, **kwargs):
        with tempfile.TemporaryDirectory(prefix="hc-selfid-") as tmp:
            kwargs.setdefault("mountinfo_path", str(Path(tmp) / "mountinfo"))
            kwargs.setdefault("cgroup_path", str(Path(tmp) / "cgroup"))
            return resolve_self_container(**kwargs)

    def test_default_stack_uses_hostname_then_default_name(self) -> None:
        identity = self._resolve(env={}, gethostname=lambda: "router-host")
        self.assertIsNone(identity.container_id)
        self.assertEqual(identity.container_name, DEFAULT_CONTAINER_NAME)
        self.assertEqual(identity.hostname, "router-host")
        self.assertEqual(identity.candidates, ("router-host", "holyclauder"))

    def test_renamed_parallel_stack_identifies_by_configured_name(self) -> None:
        identity = self._resolve(
            env={
                "HOLYCLAUDER_CONTAINER_NAME": "my-stack",
                "HOSTNAME": "node-abc",
            },
            gethostname=lambda: "node-abc",
        )
        self.assertEqual(identity.container_name, "my-stack")
        self.assertEqual(identity.hostname, "node-abc")
        self.assertEqual(
            identity.candidates,
            ("my-stack", "node-abc", "holyclauder"),
        )

    def test_mountinfo_id_precedes_the_configured_name(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hc-selfid-") as tmp:
            mountinfo = Path(tmp) / "mountinfo"
            mountinfo.write_text(
                f"/var/lib/docker/containers/{CID_A}/config.v2.json",
                encoding="utf-8",
            )
            identity = resolve_self_container(
                env={"HOLYCLAUDER_CONTAINER_NAME": "my-stack"},
                mountinfo_path=str(mountinfo),
                cgroup_path=str(Path(tmp) / "missing-cgroup"),
                gethostname=lambda: "node-abc",
            )
        self.assertEqual(identity.container_id, CID_A)
        self.assertEqual(identity.container_name, "my-stack")
        self.assertEqual(identity.candidates[0], CID_A)
        self.assertEqual(
            identity.candidates,
            (CID_A, "my-stack", "node-abc", "holyclauder"),
        )

    def test_explicit_container_id_overrides_proc_detection(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hc-selfid-") as tmp:
            mountinfo = Path(tmp) / "mountinfo"
            mountinfo.write_text(
                f"/var/lib/docker/containers/{CID_A}/config.v2.json",
                encoding="utf-8",
            )
            identity = resolve_self_container(
                env={},
                container_id=CID_B,
                mountinfo_path=str(mountinfo),
                cgroup_path=str(Path(tmp) / "missing-cgroup"),
                gethostname=lambda: "router-host",
            )
        self.assertEqual(identity.container_id, CID_B)
        self.assertEqual(identity.candidates[0], CID_B)

    def test_blank_configured_name_falls_back_to_default(self) -> None:
        identity = self._resolve(
            env={"HOLYCLAUDER_CONTAINER_NAME": "   "},
            gethostname=lambda: "router-host",
        )
        self.assertEqual(identity.container_name, DEFAULT_CONTAINER_NAME)
        self.assertEqual(identity.candidates, ("router-host", "holyclauder"))

    def test_environment_hostname_precedes_system_hostname(self) -> None:
        identity = self._resolve(
            env={"HOSTNAME": "env-host"}, gethostname=lambda: "sys-host"
        )
        self.assertEqual(identity.hostname, "env-host")
        self.assertEqual(
            identity.candidates, ("env-host", "sys-host", "holyclauder")
        )


class TestPreviewUsesSharedIdentity(unittest.TestCase):
    def _preview(self, *, env: dict[str, str], container_id: str | None) -> PreviewService:
        apps_service = AppsService(
            container_detector=lambda: [],
            sibling_detector=_empty_siblings,
        )
        return PreviewService(
            apps_service,
            env=env,
            self_container_id=container_id,
            host_gateway_host="127.0.0.1",
        )

    def test_renamed_stack_candidates_order(self) -> None:
        preview = self._preview(
            env={
                "HOLYCLAUDER_CONTAINER_NAME": "my-stack",
                "HOSTNAME": "node-abc",
            },
            container_id=CID_A,
        )
        candidates = preview._self_inspect_candidates()
        self.assertEqual(candidates[0], CID_A)
        self.assertEqual(candidates[1], "my-stack")
        self.assertIn("node-abc", candidates)
        self.assertEqual(candidates[-1], "holyclauder")

    def test_renamed_stack_is_matched_in_container_list(self) -> None:
        preview = self._preview(
            env={"HOLYCLAUDER_CONTAINER_NAME": "my-stack"},
            container_id=None,
        )
        containers = [
            {
                "Id": CID_A,
                "Names": ["/my-stack"],
                "Labels": {},
                "NetworkSettings": {
                    "Networks": {
                        "holyclauder_holyclauder-preview": {
                            "NetworkID": "net-preview-1",
                            "IPAddress": "172.26.0.9",
                        }
                    }
                },
            },
            {
                "Id": CID_B,
                "Names": ["/shop-web-1"],
                "Labels": {},
                "NetworkSettings": {
                    "Networks": {
                        "shop_default": {
                            "NetworkID": "net-shop-1",
                            "IPAddress": "172.25.0.4",
                        }
                    }
                },
            },
        ]
        self.assertEqual(
            preview._extract_self_networks_from_list(containers),
            {"holyclauder_holyclauder-preview": "net-preview-1"},
        )


class TestAppsUsesSharedIdentity(unittest.TestCase):
    @staticmethod
    def _container(
        container_id: str,
        name: str,
        *,
        labels: dict[str, str] | None = None,
        port: int = 3000,
    ) -> dict[str, object]:
        if labels is None:
            labels = {
                "com.docker.compose.project": "demo",
                "com.docker.compose.service": "web",
                "com.docker.compose.project.working_dir": f"/workspace/{name}",
            }
        return {
            "Id": container_id,
            "Names": [f"/{name}"],
            "Image": "demo:latest",
            "State": "running",
            "Labels": labels,
            "Ports": [
                {
                    "IP": "127.0.0.1",
                    "PrivatePort": port,
                    "PublicPort": port,
                    "Type": "tcp",
                }
            ],
        }

    def test_exact_self_container_id_is_excluded(self) -> None:
        self_container = self._container(CID_A, "my-stack")
        sibling = self._container(CID_B, "shop-web-1")
        apps = parse_docker_containers_json(
            [self_container, sibling],
            self_container_id=CID_A,
        )
        self.assertEqual([app.container_name for app in apps], ["shop-web-1"])

    def test_renamed_container_name_is_excluded_without_id(self) -> None:
        # No compose core label and no ID: only the resolved container name
        # from HOLYCLAUDER_CONTAINER_NAME can exclude this container.
        self_container = self._container(CID_A, "my-stack")
        sibling = self._container(CID_B, "shop-web-1")
        apps = parse_docker_containers_json(
            [self_container, sibling],
            self_container_name="my-stack",
        )
        self.assertEqual([app.container_name for app in apps], ["shop-web-1"])

    def test_hostname_prefix_fallback_still_excludes_self(self) -> None:
        self_container = self._container(f"{CID_A}0123456789abcdef", "hc")
        sibling = self._container(CID_B, "shop-web-1")
        apps = parse_docker_containers_json(
            [self_container, sibling],
            self_hostname=CID_A[:12],
        )
        self.assertEqual([app.container_name for app in apps], ["shop-web-1"])

    @unittest.skipUnless(HAS_AIOHTTP, "aiohttp not installed")
    def test_detect_sibling_apps_excludes_renamed_stack_over_socket(self) -> None:
        async def scenario() -> None:
            with tempfile.TemporaryDirectory(prefix="hc-selfid-sock-") as tmp:
                sock_path = str(Path(tmp) / "docker.sock")

                async def containers_handler(_request: web.Request) -> web.Response:
                    return web.json_response(
                        [
                            {
                                "Id": CID_A,
                                "Names": ["/my-stack"],
                                "Image": "holyclauder:local",
                                "State": "running",
                                "Labels": {
                                    "com.docker.compose.service": "holyclauder"
                                },
                                "Ports": [],
                            },
                            {
                                "Id": CID_B,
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
                                    }
                                ],
                            },
                        ]
                    )

                mock_docker = web.Application()
                mock_docker.router.add_get("/containers/json", containers_handler)
                runner = web.AppRunner(mock_docker)
                await runner.setup()
                site = web.UnixSite(runner, sock_path)
                await site.start()
                try:
                    apps, status = await detect_sibling_apps(
                        env={
                            "DOCKER_HOST": f"unix://{sock_path}",
                            "HOLYCLAUDER_CONTAINER_NAME": "my-stack",
                            "HOSTNAME": "my-stack-host",
                        }
                    )
                finally:
                    await runner.cleanup()

                self.assertEqual(status, "ok")
                self.assertEqual([app.port for app in apps], [9100])
                self.assertEqual(apps[0].container_name, "demo-frontend-1")

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
