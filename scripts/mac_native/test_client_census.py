"""Portable census build checks, outside the retired Python unit suite."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from scripts.mac_native import suite_client_census
from scripts.mac_native.toolchain import PINS, environment, parse_pins

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import client_census
import client_census_sockets


class DarwinSocketTests(unittest.TestCase):
    @staticmethod
    def kernel_socket(*, options: int = 0, state: int = 2, family: int = 1,
                      kind: int = 3, peer: int = 0x1234AbCd, conn_so: int = 0x9876,
                      bound: bytes = b"") -> bytes:
        # Independent fixture of XNU's 64-bit socket_fdinfo wire layout:
        # proc_fileinfo=24, vinfo_stat=136, socket_info.soi_proto=240.
        data = bytearray(792)
        struct.pack_into("<i", data, 184, family)
        struct.pack_into("<H", data, 188, options)
        struct.pack_into("<H", data, 192, state)
        struct.pack_into("<i", data, 256, kind)
        struct.pack_into("<QQ", data, 264, conn_so, peer)
        data[280:280 + len(bound)] = bound
        return bytes(data)

    def observe(self, internet: str, unix: str, kernel: bytes | Exception | None = None,
                *, system: str = "darwin", machine: str = "arm64") -> tuple[list[dict], dict]:
        def query(pid: int, fd: int, flavor: int, buffer: object, size: int) -> int:
            self.assertIn(pid, (99755, 99756))
            self.assertTrue(isinstance(fd, int) and fd >= 0)
            self.assertEqual((flavor, size), (3, 792))
            if isinstance(kernel, Exception):
                raise kernel
            ctypes.memmove(buffer, kernel, min(len(kernel), size))
            return len(kernel)

        library = Mock()
        library.proc_pidfdinfo.side_effect = query
        with (patch("client_census_sockets.subprocess.run", side_effect=[
            subprocess.CompletedProcess([], 0 if internet else 1, internet, ""),
            subprocess.CompletedProcess([], 0 if unix else 1, unix, ""),
        ]), patch("ctypes.CDLL", side_effect=OSError("libproc unavailable") if kernel is None else None,
                  return_value=library),
              patch("sys.platform", system), patch("platform.machine", return_value=machine)):
            return client_census_sockets.darwin_sockets({99755, 99756})

    def test_build111_oracle_and_internet_roles(self) -> None:
        # Exact positive-oracle fields from QA build111, including the Unix
        # listener's absent T fields. Product phases never ran in that build.
        internet = (
            "p99756\nf4\ntIPv4\nPTCP\nn127.0.0.1:56380\nTST=LISTEN\n"
            "TQR=0\nTQS=0\n"
            "TSO=ACCEPTCONN,PQLEN=0,QLEN=0,QLIM=128,RCVBUF=1048576,REUSEADDR,SNDBUF=1048576\n"
            "TSS=UNKNOWN=0x100\nTTF=MSS=512,UNKNOWN=0xa0\n"
            "f5\ntIPv6\nPTCP\nn[::1]:56383\nTST=LISTEN\nTQR=0\nTQS=0\n"
            "TSO=ACCEPTCONN,PQLEN=0,QLEN=0,QLIM=128,RCVBUF=1048576,REUSEADDR,SNDBUF=1048576\n"
            "TSS=UNKNOWN=0x100\nTTF=MSS=1024,UNKNOWN=0xa0\n"
        )
        unix = "p99756\nf6\ntunix\nn/tmp/hr-native-oracle-1426194682/oracle\n"
        # Additional synthetic Internet rows guard the unchanged TCP/UDP rule.
        connections = (
            "p99755\nf7\ntIPv4\nPTCP\nn127.0.0.1:50000->127.0.0.1:56367\nTST=ESTABLISHED\n"
            "f8\ntIPv6\nPTCP\nn[::1]:50001->[::1]:56367\nTST=ESTABLISHED\n"
            "f9\ntIPv4\nPUDP\nn*:50002\n"
        )
        sockets, raw = self.observe(internet + connections, unix)
        self.assertEqual([row["fd"] for row in sockets if row["listener"]], ["4", "5", "6"])
        oracle = {"listeners": [row for row in sockets if row["listener"]]}
        client_census_sockets.check_oracle(oracle, abstract=False)
        with self.assertRaisesRegex(RuntimeError, "client tree owns"):
            client_census_sockets.check_clean(oracle, None)
        self.assertEqual([(row["fd"], row["family"], row["remote"], row["state"])
                          for row in sockets if row["fd"] in ("7", "8", "9")], [
            ("7", "tcp", "127.0.0.1:56367", "ESTABLISHED"),
            ("8", "tcp", "[::1]:56367", "ESTABLISHED"),
            ("9", "udp", "", ""),
        ])
        self.assertEqual(raw["commands"][0]["stdout"], internet + connections)
        self.assertEqual(raw["commands"][1]["stdout"], unix)

    def test_unix_peer_roles_fail_closed(self) -> None:
        # lsof text alone is ambiguous; supply libproc bytes at the OS boundary.
        # Only the named oracle above is a build111 runtime observation.
        cases = [
            ("connected", "n->0x1234AbCd\n", "", False),
            ("named", "n/tmp/oracle\n", "", True),
            ("missing-name", "", "", True),
            ("empty-name", "n\n", "", True),
            ("no-peer", "n->(none)\n", "", True),
            ("no-address", "nno address\n", "", True),
            ("unknown-family", "nunknown sun_family (99)\n", "", True),
            ("null-peer", "n->0x0000\n", "", True),
            ("malformed-peer", "n->0xnothex\n", "", True),
            ("arrow-in-path", "n/tmp/oracle->0x1234\n", "", True),
            ("ambiguous-relative-name", "n->0x1234\n", "", True),
            ("explicit-listen", "n->0x1234\n", "TST=LISTEN\n", True),
            ("explicit-accept", "n->0x1234\n", "TSO=ACCEPTCONN\n", True),
        ]
        for label, name, flags, listener in cases:
            with self.subTest(role=label):
                kernel = self.kernel_socket() if label == "connected" else None
                sockets, _ = self.observe("", "p99755\nf0\ntunix\n" + name + flags, kernel)
                self.assertEqual(len(sockets), 1)
                self.assertEqual(sockets[0]["listener"], listener)
                observation = {"listeners": [row for row in sockets if row["listener"]], "established_tcp": []}
                if listener:
                    with self.assertRaisesRegex(RuntimeError, "client tree owns"):
                        client_census_sockets.check_clean(observation, None)
                else:
                    client_census_sockets.check_clean(observation, None)
                    self.assertEqual(sockets[0]["remote"], "0x1234AbCd")

    def test_identical_unix_names_require_kernel_evidence(self) -> None:
        # Both a bound relative filename and an unnamed socketpair can have
        # exactly this NAME. Observe the real parser and clean guard, mocking
        # only lsof and the libproc C call, never the role decision.
        unix = "p99755\nf6\ntunix\nn->0x1234\n"
        bound = b"\x0a\x01->0x1234"
        cases = [
            ("bound-relative-listener", self.kernel_socket(peer=0x1234, options=2, state=0, bound=bound), True),
            ("bound-connected", self.kernel_socket(peer=0x1234, bound=bound), True),
            ("accepting-with-peer", self.kernel_socket(peer=0x1234, options=2), True),
            ("genuine-inherited-peer", self.kernel_socket(peer=0x1234), False),
            ("not-connected", self.kernel_socket(peer=0x1234, state=0), True),
            ("contradictory-state", self.kernel_socket(peer=0x1234, state=0x2002), True),
            ("null-peer", self.kernel_socket(peer=0), True),
            ("null-connected-socket", self.kernel_socket(peer=0x1234, conn_so=0), True),
            ("nonzero-bound-tail", self.kernel_socket(peer=0x1234, bound=bytes(254) + b"x"), True),
            ("changed-peer", self.kernel_socket(peer=0x5678), True),
            ("wrong-family", self.kernel_socket(peer=0x1234, family=2), True),
            ("wrong-kind", self.kernel_socket(peer=0x1234, kind=2), True),
            ("query-failure", OSError("descriptor query denied"), True),
            ("short-query", bytes(791), True),
            ("library-unavailable", None, True),
        ]
        for label, kernel, listener in cases:
            with self.subTest(role=label):
                sockets, _ = self.observe("", unix, kernel)
                self.assertEqual(sockets[0]["listener"], listener)
                observation = {"listeners": [row for row in sockets if row["listener"]], "established_tcp": []}
                if listener:
                    with self.assertRaisesRegex(RuntimeError, "client tree owns"):
                        client_census_sockets.check_clean(observation, None)
                else:
                    client_census_sockets.check_clean(observation, None)
                    self.assertEqual(sockets[0]["remote"], "0x1234")
        for system, machine in (("linux", "arm64"), ("darwin", "unsupported")):
            with self.subTest(system=system, machine=machine):
                sockets, _ = self.observe("", unix, self.kernel_socket(peer=0x1234), system=system, machine=machine)
                self.assertTrue(sockets[0]["listener"])
                with self.assertRaisesRegex(RuntimeError, "client tree owns"):
                    client_census_sockets.check_clean({"listeners": sockets}, None)

    def test_native_host_requires_connected_helper_in_same_oracle_run(self) -> None:
        # Exercise the actual host phase/guard loop, with a real coordinating
        # subprocess. Only Darwin's process/socket observations are supplied;
        # the parser, libproc decoding and acceptance assertions all run.
        events = [dict(phase=name, helper_pid=99755, oracle_pid=99756) for name in
                  ("oracle", "oracle-removed", "launch", "hrp1-version-handshake",
                   "joined", "successful-stream-open", "stream-abort", "teardown")]
        host = ("import json, sys\n"
                "for event in json.loads(sys.argv[1]):\n"
                " print(json.dumps(event), flush=True)\n"
                " if sys.stdin.readline() != 'continue\\n': break\n")
        internet = "p99755\nf7\ntIPv4\nPTCP\nn127.0.0.1:50000->127.0.0.1:56367\nTST=ESTABLISHED\n"
        oracle_tcp = "p99756\nf4\ntIPv4\nPTCP\nn127.0.0.1:56380\nTST=LISTEN\n"
        oracle_unix = "p99756\nf6\ntunix\nn/tmp/hr-native-oracle/oracle\n"
        cases = [("connected-helper", None), ("host-only", "no kernel-proven inherited connected Unix"),
                 ("wrong-descriptor", "no kernel-proven inherited connected Unix"),
                 ("query-failure", "PRODUCT DEFECT"), ("missing-filesystem-oracle", "oracle missed filesystem Unix")]
        cases += [("absent-at-" + phase, "no kernel-proven inherited connected Unix") for phase in
                  ("launch", "joined", "successful-stream-open", "stream-abort")]
        for label, failure in cases:
            with self.subTest(case=label):
                peer = "p99755\nf0\ntunix\nn->0x1234\n"
                if label == "host-only":
                    peer = peer.replace("p99755", "p99756")
                if label == "wrong-descriptor":
                    peer = peer.replace("f0", "f9")
                connected, raw = self.observe(internet, peer,
                    OSError("query failed") if label == "query-failure" else self.kernel_socket(peer=0x1234))
                oracle, oracle_raw = self.observe(oracle_tcp,
                    "" if label == "missing-filesystem-oracle" else oracle_unix)
                samples = []
                for event in events:
                    phase = event["phase"]
                    rows = oracle if phase == "oracle" else connected
                    if label == "absent-at-" + phase:
                        rows = [row for row in rows if row["family"] != "unix"]
                    samples.append(dict(processes={"99755": {}, "99756": {}}, sockets=rows,
                        listeners=[row for row in rows if row["listener"]],
                        established_tcp=[row for row in rows if row["state"] == "ESTABLISHED"],
                        lsof=oracle_raw if phase == "oracle" else raw))
                report: dict = {}
                with (patch("sys.platform", "darwin"),
                      patch("client_census.snapshot", side_effect=samples),
                      patch("client_census.process_table", return_value={})):
                    def run_host() -> None:
                        client_census.host_run([sys.executable, "-c", host, json.dumps(events)],
                            dict(os.environ), {"pid": 99757, "upstream": "127.0.0.1:56367"}, "joined", report)

                    if failure:
                        with self.assertRaisesRegex((AssertionError, RuntimeError), failure):
                            run_host()
                    else:
                        run_host()
                        phases = report["runs"][0]["phases"]
                        self.assertTrue(phases[0]["zero_listener_guard_rejected_oracle"])
                        for row in phases:
                            if row["event"]["phase"] in ("launch", "joined", "successful-stream-open", "stream-abort"):
                                self.assertIn("inherited_connected_unix", row)
                                self.assertEqual([peer["fd"] for peer in row["inherited_connected_unix"]], ["0"])
                                self.assertFalse(row["observation"]["listeners"])


class CensusBuildTests(unittest.TestCase):
    def failure(self) -> subprocess.CompletedProcess:
        # Real captured process output, including invalid UTF-8 and output over
        # the excerpt cap. No network, Go build, Swift or host cache is needed.
        return subprocess.run([sys.executable, "-c",
            "import os; os.write(1, b'o'*6000+b'\\xffstdout reason'); "
            "os.write(2, b'e'*6000+b'\\xffstderr reason'); raise SystemExit(17)"],
            capture_output=True, check=False, timeout=5)

    def assert_failure(self, row: dict, result: subprocess.CompletedProcess) -> None:
        self.assertEqual(row["exit_code"], 17)
        for stream in ("stdout", "stderr"):
            raw = getattr(result, stream)
            self.assertEqual(row[stream + "_bytes"], len(raw))
            self.assertEqual(row[stream + "_sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(row.get(stream + "_tail"), raw[-4096:].decode("utf-8", errors="replace"))
            self.assertTrue(row[stream + "_tail"].endswith(stream + " reason"))

    def test_each_failed_helper_step_retains_bounded_diagnostics(self) -> None:
        failed = self.failure()
        for index in range(5):
            with self.subTest(step=index), tempfile.TemporaryDirectory() as directory:
                report: dict = {}
                results = [subprocess.CompletedProcess([], 0, b"ok", b"") for _ in range(index)] + [failed]
                with (patch("client_census.shutil.which", return_value="/synthetic/go"),
                      patch("client_census.subprocess.run", side_effect=results)):
                    with self.assertRaisesRegex(RuntimeError, "helper build failed"):
                        client_census.build_helpers(Path(directory), report)
                self.assertEqual(len(report["build_commands"]), index + 1)
                self.assert_failure(report["build_commands"][-1], failed)
                for row in report["build_commands"][:-1]:
                    self.assertNotIn("stdout_tail", row)
                    self.assertNotIn("stderr_tail", row)
                    self.assertEqual(row["stdout_bytes"], 2)
                    self.assertEqual(row["stdout_sha256"], hashlib.sha256(b"ok").hexdigest())
                    self.assertEqual(row["stderr_bytes"], 0)
                    self.assertEqual(row["stderr_sha256"], hashlib.sha256(b"").hexdigest())

    def test_failed_native_compile_retains_bounded_diagnostics(self) -> None:
        failed = self.failure()
        report: dict = {}
        with patch("scripts.mac_native.suite_client_census.subprocess.run", return_value=failed):
            with self.assertRaisesRegex(RuntimeError, "fixture compile failed"):
                suite_client_census.run(report)
        self.assert_failure(report["client_census"]["native_compile"], failed)

    def test_native_helpers_use_provisioned_go_and_private_caches(self) -> None:
        report: dict = {}
        calls: list[tuple[list[str], dict]] = []
        private: dict = {}

        def provision(scratch: Path, pins: dict, deadline: float, attempts: list) -> dict:
            self.assertEqual(pins, parse_pins(PINS.read_text()))
            self.assertGreater(deadline, time.monotonic())
            scratch.mkdir(mode=0o700)
            attempts.append({"artifact": "go", "sha256_verified": True})
            private.update(environment(scratch, pins, dict(os.environ)))
            return dict(private)

        def execute(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess:
            calls.append((argv, kwargs))
            if "-o" in argv:
                Path(argv[argv.index("-o") + 1]).write_bytes(b"synthetic executable")
            return subprocess.CompletedProcess(argv, 0, b"ok", b"")

        # Stop at upstream launch: exercise the real suite -> census -> helper
        # build path, without pretending to execute a Darwin binary on Linux.
        inherited = {"GOROOT": "/host/go", "GOPATH": "/host/gopath",
            "GOCACHE": "/host/cache", "GOMODCACHE": "/host/modules",
            "GOTOOLCHAIN": "auto", "GOWORK": "/host/go.work", "GOFLAGS": "-mod=vendor"}
        with (patch.dict(os.environ, inherited),
              patch("scripts.mac_native.toolchain.provision", side_effect=provision) as installer,
              patch("client_census.shutil.which", return_value="/opt/homebrew/bin/go"),
              patch("client_census.subprocess.run", side_effect=execute),
              patch("client_census.subprocess.Popen", side_effect=RuntimeError("upstream boundary"))):
            with self.assertRaisesRegex(RuntimeError, "upstream boundary"):
                suite_client_census.run(report)
        installer.assert_called_once()
        self.assertEqual(len(calls), 6)  # Swift plus all five helper steps.
        go = str(Path(private["GOROOT"]) / "bin/go")
        self.assertEqual(calls[1][0], [go, "version"])
        self.assertEqual(calls[2][0][-2:], ["--go", go])
        for argv, kwargs in calls[1:]:
            env = kwargs["env"]
            for key in ("GOROOT", "GOPATH", "GOCACHE", "GOMODCACHE"):
                self.assertEqual(env[key], private[key])
                self.assertTrue(Path(env[key]).is_relative_to(Path(go).parents[2]))
            self.assertEqual(env["GOTOOLCHAIN"], "local")
            self.assertEqual(env["GOWORK"], "off")
            self.assertEqual(set(env["GOFLAGS"].split()), {"-mod=readonly", "-modcacherw"})
            self.assertNotIn("/opt/homebrew/bin/go", argv)
        self.assertEqual(report["client_census"]["provisioning_attempts"],
                         [{"artifact": "go", "sha256_verified": True}])


if __name__ == "__main__":
    unittest.main()
