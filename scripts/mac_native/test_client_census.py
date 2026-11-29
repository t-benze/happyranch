"""Portable census build checks, outside the retired Python unit suite."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from scripts.mac_native import suite_client_census
from scripts.mac_native.toolchain import PINS, environment, parse_pins

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import client_census
import client_census_sockets


class DarwinSocketTests(unittest.TestCase):
    def observe(self, internet: str, unix: str) -> tuple[list[dict], dict]:
        with patch("client_census_sockets.subprocess.run", side_effect=[
            subprocess.CompletedProcess([], 0 if internet else 1, internet, ""),
            subprocess.CompletedProcess([], 0 if unix else 1, unix, ""),
        ]):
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
        # Supported Darwin lsof NAME shapes, supplied at the OS boundary.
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
            ("explicit-listen", "n->0x1234\n", "TST=LISTEN\n", True),
            ("explicit-accept", "n->0x1234\n", "TSO=ACCEPTCONN\n", True),
        ]
        for label, name, flags, listener in cases:
            with self.subTest(role=label):
                sockets, _ = self.observe("", "p99755\nf0\ntunix\n" + name + flags)
                self.assertEqual(len(sockets), 1)
                self.assertEqual(sockets[0]["listener"], listener)
                observation = {"listeners": [row for row in sockets if row["listener"]], "established_tcp": []}
                if listener:
                    with self.assertRaisesRegex(RuntimeError, "client tree owns"):
                        client_census_sockets.check_clean(observation, None)
                else:
                    client_census_sockets.check_clean(observation, None)
                    self.assertEqual(sockets[0]["remote"], "0x1234AbCd")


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
