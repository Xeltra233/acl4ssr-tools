"""Check the Steam routing contract through both real conversion entry points."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml

from fragment_to_mihomo_yaml import validate_profile


ROOT = Path(__file__).resolve().parent
GAME = "🎮 游戏平台"


class SteamRoutingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        temporary = tempfile.TemporaryDirectory(prefix=".steam-routing-test-", dir=ROOT)
        cls.addClassCleanup(temporary.cleanup)
        work = Path(temporary.name)
        batch = work / "batch"
        batch.mkdir()
        for name in (
            "fragment_to_mihomo_yaml.py",
            "convert_txt_to_acl4ssr_full.py",
            "ACL4SSR_Online_Full.ini",
        ):
            shutil.copyfile(ROOT / name, batch / name)
        source = batch / "nodes.txt"
        source.write_text(
            "proxies:\n"
            "  - name: HK test\n"
            "    type: socks5\n"
            "    server: 127.0.0.1\n"
            "    port: 9\n",
            encoding="utf-8",
        )
        cli_output = work / "cli.yaml"
        env = dict(os.environ, PYTHONUTF8="1", ACL4SSR_SKIP_PY_PAUSE="1")
        commands = (
            [
                sys.executable,
                str(ROOT / "fragment_to_mihomo_yaml.py"),
                str(source),
                "--acl4ssr-template",
                str(ROOT / "ACL4SSR_Online_Full.ini"),
                "-o",
                str(cli_output),
            ],
            [sys.executable, str(batch / "convert_txt_to_acl4ssr_full.py")],
        )
        for command in commands:
            result = subprocess.run(
                command,
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=10,
            )
            if result.returncode:
                raise AssertionError(
                    f"Converter exited {result.returncode}:\n{result.stdout}\n{result.stderr}"
                )
        cls.profiles = {
            "cli": yaml.safe_load(cli_output.read_text(encoding="utf-8")),
            "batch": yaml.safe_load(
                (batch / "nodes.acl4ssr-full.yaml").read_text(encoding="utf-8")
            ),
        }

    def test_steam_and_download_providers_use_game_policy(self) -> None:
        for entry, profile in self.profiles.items():
            with self.subTest(entry=entry):
                self.assertEqual(validate_profile(profile), [])
                for provider in ("Steam", "SteamCN"):
                    rules = [
                        rule for rule in profile["rules"]
                        if rule.split(",")[:2] == ["RULE-SET", provider]
                    ]
                    self.assertEqual(rules, [f"RULE-SET,{provider},{GAME}"])

    def test_captured_steam_hosts_precede_broad_cloud_rules(self) -> None:
        specific_rules = (
            f"DOMAIN-SUFFIX,steamserver.net,{GAME}",
            f"DOMAIN,steamcloudhk2.blob.core.windows.net,{GAME}",
            f"DOMAIN,steamcloud-hkg.oss-accelerate.aliyuncs.com,{GAME}",
            f"RULE-SET,SteamCN,{GAME}",
            f"RULE-SET,Steam,{GAME}",
        )
        for entry, profile in self.profiles.items():
            rules = profile["rules"]
            for specific in specific_rules:
                with self.subTest(entry=entry, rule=specific):
                    self.assertEqual(rules.count(specific), 1)
                    for provider in ("Microsoft", "ChinaDomain", "ChinaCompanyIp"):
                        broad_index = next(
                            index for index, rule in enumerate(rules)
                            if rule.split(",")[:2] == ["RULE-SET", provider]
                        )
                        self.assertLess(rules.index(specific), broad_index)

    def test_shared_cloud_and_certificate_services_are_not_swept_into_games(self) -> None:
        shared = (
            "windows.net", "blob.core.windows.net", "aliyuncs.com",
            "oss-accelerate.aliyuncs.com", "ocsp.pki.goog", "ocsp.digicert.com",
        )
        for entry, profile in self.profiles.items():
            with self.subTest(entry=entry):
                game_rules = [
                    rule.split(",") for rule in profile["rules"]
                    if rule.split(",")[-1] == GAME
                ]
                for rule in game_rules:
                    if rule[0] in {"DOMAIN", "DOMAIN-SUFFIX", "DOMAIN-KEYWORD"}:
                        self.assertNotIn(rule[1], shared)
                    self.assertNotIn(rule[0], {"IP-CIDR", "IP-CIDR6", "DST-PORT"})


if __name__ == "__main__":
    unittest.main()
