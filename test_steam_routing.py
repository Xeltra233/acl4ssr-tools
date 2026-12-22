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

from fragment_to_mihomo_yaml import iter_rule_set_refs, validate_profile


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
        source = batch / "MESL-ACL4SSR.yaml"
        cls.source_profile = {
            "proxies": [
                {"name": "HK test", "type": "socks5", "server": "127.0.0.1", "port": 9},
            ],
            "dns": {
                "enable": True,
                "listen": "127.0.0.1:1053",
                "enhanced-mode": "fake-ip",
                "fake-ip-range": "198.18.0.1/16",
                "fake-ip-filter": ["*.lan", "rule-set:cn-domain"],
                "default-nameserver": ["1.1.1.1"],
                "nameserver": ["https://dns.example/dns-query"],
                "direct-nameserver": ["https://direct-dns.example/dns-query"],
                "proxy-server-nameserver": ["1.1.1.1"],
                "nameserver-policy": {
                    "rule-set:cn-domain": ["https://direct-dns.example/dns-query"],
                    "+.example.org": "https://dns.example/dns-query",
                },
                "respect-rules": True,
                "use-hosts": True,
            },
            "rule-providers": {
                "cn-domain": {
                    "type": "http",
                    "behavior": "domain",
                    "format": "yaml",
                    "url": "https://rules.example/cn-domain.yaml",
                    "path": "./ruleset/cn-domain.yaml",
                    "interval": 86400,
                },
                "Steam": {
                    "type": "http",
                    "behavior": "classical",
                    "format": "text",
                    "url": "https://raw.githubusercontent.com/ACL4SSR/ACL4SSR/master/Clash/Ruleset/Steam.list",
                    "path": "./ruleset/Steam.list",
                },
            },
            "proxy-groups": [
                {"name": "🐟 漏网之鱼", "type": "select", "proxies": ["DIRECT"]},
            ],
            "rules": ["MATCH,DIRECT"],
        }
        source.write_text(yaml.safe_dump(cls.source_profile, allow_unicode=True), encoding="utf-8")
        source_bytes_before = source.read_bytes()
        fragment = batch / "nodes.txt"
        fragment.write_text(
            yaml.safe_dump({"proxies": cls.source_profile["proxies"]}), encoding="utf-8"
        )
        cls.fragment_path = fragment
        cls.fragment_bytes_before = fragment.read_bytes()
        fragment_output = batch / "nodes.acl4ssr-full.yaml"
        cli_output = work / "cli.yaml"
        batch_output = batch / "MESL-ACL4SSR.acl4ssr-full.yaml"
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
        if source.read_bytes() != source_bytes_before:
            raise AssertionError("Batch conversion modified the source YAML")
        if not batch_output.is_file() or batch_output.resolve() == source.resolve():
            raise AssertionError(
                "Batch conversion did not preserve the source and write the suffixed output"
            )
        cls.source_path = source
        cls.source_bytes_before = source_bytes_before
        cls.batch_output_path = batch_output
        cls.profiles = {
            "cli": yaml.safe_load(cli_output.read_text(encoding="utf-8")),
            "batch": yaml.safe_load(batch_output.read_text(encoding="utf-8")),
            "fragment": yaml.safe_load(fragment_output.read_text(encoding="utf-8")),
        }
        cls.batch_output_bytes = {
            path: path.read_bytes() for path in (batch_output, fragment_output)
        }
        result = subprocess.run(
            commands[-1], cwd=work, env=env, capture_output=True,
            text=True, encoding="utf-8", timeout=10,
        )
        if result.returncode:
            raise AssertionError(
                f"Repeated batch conversion exited {result.returncode}:\n"
                f"{result.stdout}\n{result.stderr}"
            )

    def test_batch_preserves_mesl_source_and_writes_acl4ssr_output(self) -> None:
        self.assertEqual(self.source_path.name, "MESL-ACL4SSR.yaml")
        self.assertEqual(
            self.batch_output_path.name,
            "MESL-ACL4SSR.acl4ssr-full.yaml",
        )
        self.assertNotEqual(self.source_path.resolve(), self.batch_output_path.resolve())
        self.assertEqual(self.source_path.read_bytes(), self.source_bytes_before)

    def test_full_yaml_preserves_dns_and_referenced_providers(self) -> None:
        for entry in ("cli", "batch"):
            with self.subTest(entry=entry):
                profile = self.profiles[entry]
                self.assertEqual(profile["dns"], self.source_profile["dns"])
                self.assertEqual(
                    profile["rule-providers"]["cn-domain"],
                    self.source_profile["rule-providers"]["cn-domain"],
                )
                for provider in iter_rule_set_refs(profile["dns"]):
                    self.assertIn(provider, profile["rule-providers"])
                self.assertLess(list(profile).index("dns"), list(profile).index("proxies"))

    def test_node_fragment_does_not_invent_dns_or_modify_source(self) -> None:
        self.assertNotIn("dns", self.profiles["fragment"])
        self.assertEqual(self.fragment_path.read_bytes(), self.fragment_bytes_before)

    def test_repeated_batch_skips_generated_outputs(self) -> None:
        expected = {path.name for path in self.batch_output_bytes}
        actual = {path.name for path in self.source_path.parent.glob("*.acl4ssr-full.yaml")}
        self.assertEqual(actual, expected)
        for path, before in self.batch_output_bytes.items():
            with self.subTest(output=path.name):
                self.assertEqual(path.read_bytes(), before)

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
