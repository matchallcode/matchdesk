import hashlib
import importlib.util
import io
import json
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest
import zipfile


SCRIPT = Path(__file__).with_name("generate-sidestore-source.py")
SPEC = importlib.util.spec_from_file_location("generate_sidestore_source", SCRIPT)
GENERATOR = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = GENERATOR
SPEC.loader.exec_module(GENERATOR)

REPO_ROOT = SCRIPT.parent.parent
LIVE_APPS_JSON = REPO_ROOT / "docs/sidestore/apps.json"


def _make_ipa_bytes(
    *,
    bundle_id: str = "com.maximora.rustdeskmoonlight.ipad",
    display_name: str = "MatchDesk",
    version: str = "1.5.6",
    build_version: str = "1064",
    min_os: str = "15.0",
    privacy: dict[str, str] | None = None,
    include_appex: bool = False,
) -> bytes:
    plist = {
        "CFBundleIdentifier": bundle_id,
        "CFBundleDisplayName": display_name,
        "CFBundleName": display_name,
        "CFBundleShortVersionString": version,
        "CFBundleVersion": build_version,
        "MinimumOSVersion": min_os,
        "RustDeskEmbeddedTailnet": True,
    }
    plist.update(
        privacy
        if privacy is not None
        else {
            "NSCameraUsageDescription": "This app needs camera access to scan QR codes",
            "NSPhotoLibraryUsageDescription": (
                "This app needs photo library access to get QR codes from image"
            ),
            "NSLocalNetworkUsageDescription": (
                "Connect to your selected computer for game streaming."
            ),
            "NSBluetoothAlwaysUsageDescription": (
                "Connect compatible Bluetooth input devices during game streaming."
            ),
        }
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Payload/Runner.app/Info.plist", plistlib.dumps(plist))
        zf.writestr("Payload/Runner.app/Runner", b"fake-arm64-binary")
        if include_appex:
            zf.writestr("Payload/Runner.app/PlugIns/Tunnel.appex/Info.plist", b"")
    return buf.getvalue()


def _sample_release(
    *,
    tag: str,
    name: str,
    published_at: str,
    body: str,
    size: int = 39150827,
    digest: str | None = None,
    prerelease: bool = True,
    draft: bool = False,
    include_ipa: bool = True,
) -> dict:
    assets = []
    if include_ipa:
        asset = {
            "name": "MatchDesk-iOS-iPadOS-unsigned.ipa",
            "size": size,
            "browser_download_url": (
                f"https://github.com/matchallcode/matchdesk/releases/download/"
                f"{tag}/MatchDesk-iOS-iPadOS-unsigned.ipa"
            ),
        }
        if digest is not None:
            asset["digest"] = digest
        assets.append(asset)
    assets.append(
        {
            "name": "SHA256SUMS",
            "size": 512,
            "browser_download_url": (
                f"https://github.com/matchallcode/matchdesk/releases/download/{tag}/SHA256SUMS"
            ),
        }
    )
    return {
        "tag_name": tag,
        "name": name,
        "prerelease": prerelease,
        "draft": draft,
        "published_at": published_at,
        "body": body,
        "assets": assets,
    }


class SideStoreSourceGeneratorTest(unittest.TestCase):
    def test_generates_newest_first_v2_source_and_skips_non_ipa_and_drafts(self):
        sha_old = "a" * 64
        sha_new = "b" * 64
        releases = [
            _sample_release(
                tag="v1.5.6-preview.3",
                name="MatchDesk 1.5.6 Preview 3 · Build 78",
                published_at="2026-12-21T10:59:05Z",
                size=39150463,
                digest=f"sha256:{sha_old}",
                body=(
                    "# MatchDesk 1.5.6 预览版 3 · Build 78\n\n"
                    "修复 macOS 修饰键粘滞。\n\n"
                    "## 选择下载\n\n"
                    "| 平台 | 安装包 |\n"
                    "| --- | --- |\n"
                    "| iPhone 和 iPad | [通用 IPA 1.5.6 (1063)](https://example.com/a.ipa)，要求 iOS/iPadOS 15 或更高版本。 |\n\n"
                    "## 本版变化\n\n"
                    "- 修复修饰键粘滞。\n"
                ),
            ),
            _sample_release(
                tag="host-v0.5.6",
                name="MatchDesk Windows Host 0.5.6",
                published_at="2026-12-22T01:00:00Z",
                body="Windows host only",
                include_ipa=False,
            ),
            _sample_release(
                tag="v1.5.6-preview.5",
                name="Draft Release",
                published_at="2026-12-23T00:00:00Z",
                body="| iPhone | [通用 IPA 1.5.6 (1065)](https://example.com/d.ipa) |",
                draft=True,
            ),
            _sample_release(
                tag="v1.5.6-preview.4",
                name="MatchDesk 1.5.6 Preview 4 · Build 79",
                published_at="2026-12-22T07:51:43Z",
                size=39150827,
                digest=f"sha256:{sha_new}",
                body=(
                    "# MatchDesk 1.5.6 预览版 4 · Build 79\n\n"
                    "本版修复 macOS 显示器切换后远程画面卡住的问题。[查看提交](https://github.com/matchallcode/matchdesk/commit/abc)\n\n"
                    "## 选择下载\n\n"
                    "| 平台 | 安装包 |\n"
                    "| --- | --- |\n"
                    "| iPhone 和 iPad | [通用 IPA 1.5.6 (1064)](https://example.com/b.ipa)，要求 iOS/iPadOS 15 或更高版本。 |\n\n"
                    "## 本版变化\n\n"
                    "- 重建采集流。\n\n"
                    "[SHA-256 校验清单](https://example.com/SHA256SUMS)\n"
                ),
            ),
        ]

        source = GENERATOR.build_source_from_releases(releases, inspect_remote_ipa=False)
        GENERATOR.validate_source(source)

        self.assertEqual(source["name"], "MatchDesk")
        self.assertEqual(source["identifier"], "com.maximora.matchdesk.source")
        self.assertEqual(source["tintColor"], "#2355D8")
        self.assertEqual(source["featuredApps"], ["com.maximora.rustdeskmoonlight.ipad"])
        self.assertEqual(source["news"], [])
        self.assertTrue(source["iconURL"].startswith("https://raw.githubusercontent.com/"))
        self.assertTrue(source["iconURL"].endswith(".png"))

        self.assertEqual(len(source["apps"]), 1)
        app = source["apps"][0]
        self.assertEqual(app["bundleIdentifier"], "com.maximora.rustdeskmoonlight.ipad")
        self.assertEqual(app["category"], "utilities")
        self.assertEqual(app["appPermissions"]["entitlements"], [])
        self.assertEqual(
            set(app["appPermissions"]["privacy"].keys()),
            {
                "NSBluetoothAlwaysUsageDescription",
                "NSCameraUsageDescription",
                "NSLocalNetworkUsageDescription",
                "NSPhotoLibraryUsageDescription",
            },
        )

        versions = app["versions"]
        self.assertEqual([v["buildVersion"] for v in versions], ["1064", "1063"])
        self.assertEqual(versions[0]["version"], "1.5.6")
        self.assertEqual(versions[0]["date"], "2026-12-22T07:51:43Z")
        self.assertEqual(versions[0]["size"], 39150827)
        self.assertEqual(versions[0]["minOSVersion"], "15.0")
        self.assertEqual(versions[0]["sha256"], sha_new)
        # Markdown download tables and checksum footers should be stripped.
        self.assertNotIn("| 平台 |", versions[0]["localizedDescription"])
        self.assertNotIn("SHA-256 校验清单", versions[0]["localizedDescription"])
        self.assertIn("重建采集流", versions[0]["localizedDescription"])

    def test_falls_back_to_remote_ipa_inspector_when_build_version_missing(self):
        releases = [
            _sample_release(
                tag="v1.5.3-preview.1",
                name="MatchDesk 1.5.3 预览版 1",
                published_at="2026-12-02T14:55:54Z",
                size=38878212,
                digest="sha256:" + "c" * 64,
                body="本版来自主线提交，仅给出 IPA 文件名，不含 build 号。",
            )
        ]

        inspected_urls = []

        def fake_inspector(url: str):
            inspected_urls.append(url)
            return GENERATOR.IpaMetadata(
                bundle_identifier="com.maximora.rustdeskmoonlight.ipad",
                display_name="MatchDesk",
                version="1.5.3",
                build_version="1036",
                min_os_version="15.0",
                privacy_permissions=dict(GENERATOR.DEFAULT_PRIVACY_PERMISSIONS),
                app_extensions=(),
                size=38878212,
            )

        source = GENERATOR.build_source_from_releases(
            releases,
            inspect_remote_ipa=True,
            remote_ipa_inspector=fake_inspector,
        )
        self.assertEqual(len(inspected_urls), 1)
        v0 = source["apps"][0]["versions"][0]
        self.assertEqual(v0["version"], "1.5.3")
        self.assertEqual(v0["buildVersion"], "1036")
        self.assertEqual(v0["minOSVersion"], "15.0")

    def test_falls_back_to_sha256sums_when_asset_digest_missing(self):
        expected_sha = "d" * 64
        releases = [
            _sample_release(
                tag="v1.5.6-preview.4",
                name="MatchDesk 1.5.6 Preview 4",
                published_at="2026-12-22T07:51:43Z",
                digest=None,
                body="| iPhone | [通用 IPA 1.5.6 (1064)](https://example.com/a.ipa) |",
            )
        ]

        def fake_sums_fetcher(url: str) -> str:
            self.assertTrue(url.endswith("/SHA256SUMS"))
            return (
                f"{'1' * 64}  MatchDesk-Android-aarch64.apk\n"
                f"{expected_sha}  MatchDesk-iOS-iPadOS-unsigned.ipa\n"
            )

        source = GENERATOR.build_source_from_releases(
            releases,
            inspect_remote_ipa=False,
            sha256sums_fetcher=fake_sums_fetcher,
        )
        self.assertEqual(source["apps"][0]["versions"][0]["sha256"], expected_sha)

    def test_inspects_local_ipa_and_builds_standalone_source(self):
        ipa_bytes = _make_ipa_bytes(version="1.5.6", build_version="1064", min_os="15.0")
        expected_sha = hashlib.sha256(ipa_bytes).hexdigest()
        with tempfile.TemporaryDirectory() as tmpdir:
            ipa_path = Path(tmpdir) / "MatchDesk-iOS-iPadOS-unsigned.ipa"
            ipa_path.write_bytes(ipa_bytes)

            meta = GENERATOR.inspect_ipa(ipa_path)
            self.assertEqual(meta.bundle_identifier, "com.maximora.rustdeskmoonlight.ipad")
            self.assertEqual(meta.version, "1.5.6")
            self.assertEqual(meta.build_version, "1064")
            self.assertEqual(meta.min_os_version, "15.0")
            self.assertEqual(meta.app_extensions, ())
            self.assertEqual(meta.sha256, expected_sha)

            source = GENERATOR.build_source_from_local_ipa(
                ipa_path,
                download_url="https://github.com/matchallcode/matchdesk/releases/download/v1.5.6-preview.4/MatchDesk-iOS-iPadOS-unsigned.ipa",
                date="2026-12-22T07:51:43+00:00",
                localized_description="Local IPA release notes.",
            )
            GENERATOR.validate_source(source)
            v0 = source["apps"][0]["versions"][0]
            self.assertEqual(v0["version"], "1.5.6")
            self.assertEqual(v0["buildVersion"], "1064")
            self.assertEqual(v0["date"], "2026-12-22T07:51:43Z")
            self.assertEqual(v0["size"], len(ipa_bytes))
            self.assertEqual(v0["sha256"], expected_sha)

    def test_rejects_local_ipa_with_appex_in_standalone_mode(self):
        ipa_bytes = _make_ipa_bytes(include_appex=True)
        with tempfile.TemporaryDirectory() as tmpdir:
            ipa_path = Path(tmpdir) / "bad.ipa"
            ipa_path.write_bytes(ipa_bytes)
            with self.assertRaisesRegex(ValueError, "appex"):
                GENERATOR.build_source_from_local_ipa(
                    ipa_path,
                    download_url="https://example.com/bad.ipa",
                    date="2026-12-22T07:51:43Z",
                    localized_description="Bad",
                )

    def test_local_ipa_enriches_matching_release_offline(self):
        ipa_bytes = _make_ipa_bytes(version="1.5.3", build_version="1036", min_os="15.0")
        sha = hashlib.sha256(ipa_bytes).hexdigest()
        with tempfile.TemporaryDirectory() as tmpdir:
            ipa_path = Path(tmpdir) / "MatchDesk-iOS-iPadOS-unsigned.ipa"
            ipa_path.write_bytes(ipa_bytes)
            releases_path = Path(tmpdir) / "releases.json"
            out_path = Path(tmpdir) / "apps.json"

            releases = [
                _sample_release(
                    tag="v1.5.3-preview.1",
                    name="MatchDesk 1.5.3 预览版 1",
                    published_at="2026-12-02T14:55:54Z",
                    size=len(ipa_bytes),
                    digest=f"sha256:{sha}",
                    body="No build version in release notes.",
                )
            ]
            releases_path.write_text(json.dumps(releases), encoding="utf-8")

            rc = GENERATOR.main(
                [
                    "--releases-json",
                    str(releases_path),
                    "--ipa",
                    str(ipa_path),
                    "--output",
                    str(out_path),
                ]
            )
            self.assertEqual(rc, 0)
            written = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(written["apps"][0]["versions"][0]["buildVersion"], "1036")

            # --check should succeed on identical regenerated output (deterministic).
            rc_check = GENERATOR.main(
                [
                    "--releases-json",
                    str(releases_path),
                    "--ipa",
                    str(ipa_path),
                    "--output",
                    str(out_path),
                    "--check",
                ]
            )
            self.assertEqual(rc_check, 0)

    def test_remote_range_reader_parses_info_plist_via_range_requests(self):
        ipa_bytes = _make_ipa_bytes(version="1.5.3", build_version="1036", min_os="15.0")
        range_headers = []

        class FakeResponse:
            def __init__(self, body: bytes, status: int, headers: dict[str, str], url: str):
                self._body = body
                self.status = status
                self.headers = headers
                self._url = url

            def geturl(self) -> str:
                return self._url

            def read(self) -> bytes:
                return self._body

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_opener(req, timeout=30):
            if req.get_method() == "HEAD":
                return FakeResponse(
                    b"",
                    200,
                    {"Content-Length": str(len(ipa_bytes)), "Accept-Ranges": "bytes"},
                    "https://cdn.example.com/MatchDesk.ipa",
                )
            rng = req.headers["Range"]
            range_headers.append(rng)
            start_s, end_s = rng.removeprefix("bytes=").split("-")
            chunk = ipa_bytes[int(start_s) : int(end_s) + 1]
            return FakeResponse(chunk, 206, {"Content-Length": str(len(chunk))}, req.full_url)

        meta = GENERATOR.inspect_remote_ipa_info_plist(
            "https://github.com/matchallcode/matchdesk/releases/download/v1.5.3-preview.1/MatchDesk-iOS-iPadOS-unsigned.ipa",
            opener=fake_opener,
        )
        self.assertGreaterEqual(len(range_headers), 1)
        self.assertEqual(meta.version, "1.5.3")
        self.assertEqual(meta.build_version, "1036")
        self.assertEqual(meta.bundle_identifier, "com.maximora.rustdeskmoonlight.ipad")

    def test_validator_rejects_unsupported_entitlements_and_duplicate_builds(self):
        releases = [
            _sample_release(
                tag="v1.5.6-preview.4",
                name="MatchDesk 1.5.6 Preview 4",
                published_at="2026-12-22T07:51:43Z",
                digest="sha256:" + "e" * 64,
                body="| iPhone | [通用 IPA 1.5.6 (1064)](https://example.com/a.ipa) |",
            )
        ]
        source = GENERATOR.build_source_from_releases(releases, inspect_remote_ipa=False)

        bad_entitlement = json.loads(json.dumps(source))
        bad_entitlement["apps"][0]["appPermissions"]["entitlements"] = ["aps-environment"]
        with self.assertRaisesRegex(ValueError, "unsupported free-team entitlements"):
            GENERATOR.validate_source(bad_entitlement)

        bad_wifi = json.loads(json.dumps(source))
        bad_wifi["apps"][0]["appPermissions"]["entitlements"] = [
            "com.apple.developer.networking.wifi-info"
        ]
        with self.assertRaisesRegex(ValueError, "unsupported free-team entitlements"):
            GENERATOR.validate_source(bad_wifi)

        bad_dup = json.loads(json.dumps(source))
        bad_dup["apps"][0]["versions"].append(dict(bad_dup["apps"][0]["versions"][0]))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            GENERATOR.validate_source(bad_dup)

        bad_order = json.loads(json.dumps(source))
        newer = dict(bad_order["apps"][0]["versions"][0])
        newer["buildVersion"] = "1065"
        newer["date"] = "2026-12-23T00:00:00Z"
        bad_order["apps"][0]["versions"].append(newer)
        with self.assertRaisesRegex(ValueError, "newest-first"):
            GENERATOR.validate_source(bad_order)

        bad_http = json.loads(json.dumps(source))
        bad_http["iconURL"] = "http://example.com/icon.png"
        with self.assertRaisesRegex(ValueError, "https://"):
            GENERATOR.validate_source(bad_http)

    def test_exclude_prereleases_and_max_versions(self):
        releases = [
            _sample_release(
                tag="v1.6.0-preview.1",
                name="MatchDesk 1.6.0 Preview 1",
                published_at="2026-12-23T00:00:00Z",
                digest="sha256:" + "1" * 64,
                prerelease=True,
                body="| iPhone | [通用 IPA 1.6.0 (1070)](https://example.com/160.ipa) |",
            ),
            _sample_release(
                tag="v1.5.6",
                name="MatchDesk 1.5.6",
                published_at="2026-12-22T00:00:00Z",
                digest="sha256:" + "2" * 64,
                prerelease=False,
                body="| iPhone | [通用 IPA 1.5.6 (1064)](https://example.com/156.ipa) |",
            ),
        ]

        stable_only = GENERATOR.build_source_from_releases(
            releases, include_prereleases=False, inspect_remote_ipa=False
        )
        self.assertEqual(
            [(v["version"], v["buildVersion"]) for v in stable_only["apps"][0]["versions"]],
            [("1.5.6", "1064")],
        )

        capped = GENERATOR.build_source_from_releases(
            releases, include_prereleases=True, inspect_remote_ipa=False, max_versions=1
        )
        self.assertEqual(
            [(v["version"], v["buildVersion"]) for v in capped["apps"][0]["versions"]],
            [("1.6.0", "1070")],
        )

    def test_fetch_github_releases_follows_link_pagination(self):
        pages = {
            "https://api.github.com/repos/matchallcode/matchdesk/releases?per_page=100": (
                [{"tag_name": "v2"}],
                '<https://api.github.com/repos/matchallcode/matchdesk/releases?per_page=100&page=2>; rel="next"',
            ),
            "https://api.github.com/repos/matchallcode/matchdesk/releases?per_page=100&page=2": (
                [{"tag_name": "v1"}],
                None,
            ),
        }

        class FakeResp:
            def __init__(self, data, link):
                self._data = json.dumps(data).encode("utf-8")
                self.headers = {"Link": link} if link else {}

            def read(self):
                return self._data

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_opener(req, timeout=30):
            self.assertEqual(req.headers.get("Authorization"), "Bearer secret-token")
            data, link = pages[req.full_url]
            return FakeResp(data, link)

        result = GENERATOR.fetch_github_releases(
            "matchallcode/matchdesk", token="secret-token", opener=fake_opener
        )
        self.assertEqual([r["tag_name"] for r in result], ["v2", "v1"])

    def test_cli_standalone_ipa_and_validate_only(self):
        ipa_bytes = _make_ipa_bytes(version="1.5.6", build_version="1064", min_os="15.0")
        with tempfile.TemporaryDirectory() as tmpdir:
            ipa_path = Path(tmpdir) / "MatchDesk-iOS-iPadOS-unsigned.ipa"
            ipa_path.write_bytes(ipa_bytes)
            out_path = Path(tmpdir) / "apps.json"

            rc = GENERATOR.main(
                [
                    "--ipa",
                    str(ipa_path),
                    "--download-url",
                    "https://github.com/matchallcode/matchdesk/releases/download/v1.5.6-preview.4/MatchDesk-iOS-iPadOS-unsigned.ipa",
                    "--date",
                    "2026-12-22T07:51:43Z",
                    "--notes",
                    "Standalone offline build",
                    "--output",
                    str(out_path),
                ]
            )
            self.assertEqual(rc, 0)
            self.assertEqual(GENERATOR.main(["--validate-only", str(out_path)]), 0)

    def test_committed_apps_json_is_valid_if_present(self):
        if not LIVE_APPS_JSON.is_file():
            self.skipTest("docs/sidestore/apps.json has not been generated yet")
        data = json.loads(LIVE_APPS_JSON.read_text(encoding="utf-8"))
        GENERATOR.validate_source(data)
        self.assertEqual(data["apps"][0]["bundleIdentifier"], "com.maximora.rustdeskmoonlight.ipad")
        self.assertEqual(data["apps"][0]["appPermissions"]["entitlements"], [])


if __name__ == "__main__":
    unittest.main()
