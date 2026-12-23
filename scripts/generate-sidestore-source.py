#!/usr/bin/env python3
"""Generate and validate the AltStore / SideStore v2 Source JSON for MatchDesk."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import plistlib
import re
import sys
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request
import zipfile


ROOT = Path(__file__).resolve().parents[1]

DEFAULT_REPO = "matchallcode/matchdesk"
DEFAULT_BRANCH = "prototype/matchdesk-brand"
DEFAULT_ASSET_NAME = "MatchDesk-iOS-iPadOS-unsigned.ipa"
DEFAULT_OUTPUT = Path("docs/sidestore/apps.json")
DEFAULT_ICON_REPO_PATH = (
    "flutter/ios/Runner/Assets.xcassets/AppIcon.appiconset/Icon-App-1024x1024@1x.png"
)

DEFAULT_SOURCE_NAME = "MatchDesk"
DEFAULT_SOURCE_IDENTIFIER = "com.maximora.matchdesk.source"
DEFAULT_SOURCE_SUBTITLE = "MatchDesk iOS & iPadOS releases for SideStore and AltStore"
DEFAULT_SOURCE_DESCRIPTION = (
    "Official MatchDesk SideStore and AltStore source. Combines RustDesk remote "
    "desktop, embedded Moonlight low-latency game streaming, and embedded Tailnet "
    "in a single standalone iOS/iPadOS app with zero app extensions."
)

DEFAULT_APP_NAME = "MatchDesk"
DEFAULT_BUNDLE_ID = "com.maximora.rustdeskmoonlight.ipad"
DEFAULT_DEVELOPER_NAME = "MatchAll"
DEFAULT_APP_SUBTITLE = "Remote desktop & embedded Moonlight game streaming"
DEFAULT_APP_DESCRIPTION = (
    "MatchDesk unifies RustDesk remote desktop control and embedded Moonlight game "
    "streaming (with optional in-app Tailnet) in a single iPhone and iPad app. "
    "It ships with zero app extensions (1 App ID slot in SideStore), preserving "
    "settings, Tailnet login, and Sunshine pairing across refreshes and updates."
)
DEFAULT_TINT_COLOR = "#2355D8"
DEFAULT_CATEGORY = "utilities"
DEFAULT_MIN_OS_VERSION = "15.0"

DEFAULT_ENTITLEMENTS: tuple[str, ...] = ()
DEFAULT_PRIVACY_PERMISSIONS: dict[str, str] = {
    "NSBluetoothAlwaysUsageDescription": (
        "Connect compatible Bluetooth input devices during game streaming."
    ),
    "NSCameraUsageDescription": "This app needs camera access to scan QR codes",
    "NSLocalNetworkUsageDescription": (
        "Connect to your selected computer for game streaming."
    ),
    "NSPhotoLibraryUsageDescription": (
        "This app needs photo library access to get QR codes from image"
    ),
}

# Valid AltStore / SideStore StoreCategory values (AltStoreCore / SideStore StoreCategory.swift).
VALID_CATEGORIES = frozenset(
    {
        "developer",
        "entertainment",
        "games",
        "lifestyle",
        "photo-video",
        "social",
        "utilities",
        "other",
    }
)

# Entitlements incompatible with free Personal Team / unsigned SideStore distribution.
UNSUPPORTED_FREE_TEAM_ENTITLEMENTS = frozenset(
    {
        "aps-environment",
        "com.apple.developer.networking.wifi-info",
        "com.apple.developer.networking.networkextension",
        "com.apple.developer.networking.vpn.api",
        "com.apple.developer.icloud-container-identifiers",
        "com.apple.developer.associated-domains",
        "com.apple.developer.applesignin",
        "com.apple.developer.usernotifications.time-sensitive",
    }
)

HEX_COLOR_RE = re.compile(r"^#?[0-9A-Fa-f]{6}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
NUMERIC_VERSION_RE = re.compile(r"^\d+(?:\.\d+)*$")
TAG_VERSION_RE = re.compile(r"^v?(\d+(?:\.\d+)+)(?:[-+].*)?$")
IPA_VERSION_BUILD_RE = re.compile(
    r"(?:IPA|MatchDesk-iOS-iPadOS-unsigned\.ipa)[^\n]*?\b(\d+(?:\.\d+)+)\s*\((\d+)\)",
    re.IGNORECASE,
)
EXPLICIT_BUILD_RE = re.compile(
    r"(?:CFBundleVersion|buildVersion)\s*[:=]\s*['\"]?(\d+(?:\.\d+)*)['\"]?",
    re.IGNORECASE,
)
MIN_OS_RE = re.compile(
    r"(?:MinimumOSVersion|iOS(?:/iPadOS)?|iPadOS)\s*[:：]?\s*(\d+(?:\.\d+)*)",
    re.IGNORECASE,
)
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:https?://[^)\s]+)\)")
SKIP_SECTION_HEADINGS = frozenset({"选择下载", "下载", "download", "downloads"})


@dataclass(frozen=True)
class IpaMetadata:
    """Metadata extracted from Payload/<App>.app/Info.plist inside an IPA."""

    bundle_identifier: str
    display_name: str
    version: str
    build_version: str
    min_os_version: str
    privacy_permissions: dict[str, str]
    app_extensions: tuple[str, ...]
    size: int | None = None
    sha256: str | None = None


def raw_github_url(repo: str, branch: str, path: str) -> str:
    clean_path = path.lstrip("/")
    return f"https://raw.githubusercontent.com/{repo}/{branch}/{clean_path}"


def normalize_iso8601_utc(value: str) -> str:
    """Parse an ISO-8601 timestamp and return canonical UTC 'YYYY-MM-DDTHH:MM:SSZ'."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Timestamp must be a non-empty ISO-8601 string")
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid ISO-8601 timestamp: {value!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso8601_utc(value: str) -> datetime:
    normalized = normalize_iso8601_utc(value)
    return datetime.fromisoformat(normalized[:-1] + "+00:00")


def parse_numeric_tuple(value: str) -> tuple[int, ...]:
    if not value or not NUMERIC_VERSION_RE.match(value):
        return (0,)
    return tuple(int(part) for part in value.split("."))


def normalize_min_os_version(value: str | None) -> str:
    if not value or not isinstance(value, str):
        return DEFAULT_MIN_OS_VERSION
    cleaned = value.strip()
    if not NUMERIC_VERSION_RE.match(cleaned):
        raise ValueError(f"Invalid minOSVersion: {value!r}")
    if "." not in cleaned:
        return f"{cleaned}.0"
    return cleaned


def extract_sha256_from_asset(
    asset: dict[str, Any],
    sha256sums_text: str | None = None,
) -> str | None:
    """Extract lowercase 64-char SHA-256 from GitHub release asset digest or SHA256SUMS."""
    digest = asset.get("digest")
    if isinstance(digest, str) and digest.strip():
        raw = digest.strip()
        if raw.lower().startswith("sha256:"):
            candidate = raw.split(":", 1)[1].strip().lower()
            if SHA256_RE.match(candidate):
                return candidate
        elif SHA256_RE.match(raw.lower()):
            return raw.lower()

    asset_name = str(asset.get("name") or "")
    if sha256sums_text and asset_name:
        for line in sha256sums_text.splitlines():
            parts = line.strip().split()
            if len(parts) >= 2:
                candidate = parts[0].lower()
                filename = parts[-1].lstrip("*")
                if filename == asset_name and SHA256_RE.match(candidate):
                    return candidate
    return None


def extract_release_version_and_build(
    release: dict[str, Any],
    asset_name: str = DEFAULT_ASSET_NAME,
) -> tuple[str | None, str | None]:
    """Extract (marketing_version, build_version) from release body and tag."""
    body = str(release.get("body") or "")
    tag = str(release.get("tag_name") or "").strip()

    version: str | None = None
    build_version: str | None = None

    for line in body.splitlines():
        if asset_name in line or "IPA" in line or "iPhone" in line or "iPad" in line:
            match = IPA_VERSION_BUILD_RE.search(line)
            if match:
                version = match.group(1)
                build_version = match.group(2)
                break

    if not build_version:
        explicit = EXPLICIT_BUILD_RE.search(body)
        if explicit:
            build_version = explicit.group(1)

    if not version:
        tag_match = TAG_VERSION_RE.match(tag)
        if tag_match:
            version = tag_match.group(1)

    return version, build_version


def extract_min_os_from_body(body: str) -> str | None:
    for line in (body or "").splitlines():
        if "IPA" in line or "iOS" in line or "iPadOS" in line or "MinimumOSVersion" in line:
            match = MIN_OS_RE.search(line)
            if match:
                return normalize_min_os_version(match.group(1))
    return None


def clean_release_description(
    release: dict[str, Any],
    max_length: int = 2000,
) -> str:
    """Produce a clean, mobile-friendly release description for SideStore/AltStore."""
    title = str(release.get("name") or release.get("tag_name") or "").strip()
    body = str(release.get("body") or "").replace("\r\n", "\n").replace("\r", "\n")

    output_lines: list[str] = []
    skipping_section = False
    seen_title = False

    for raw_line in body.splitlines():
        line = raw_line.strip()

        # Skip markdown download tables and table separators.
        if line.startswith("|"):
            continue

        # Detect headings.
        if line.startswith("#"):
            heading_text = line.lstrip("#").strip()
            heading_key = heading_text.lower()
            if heading_key in SKIP_SECTION_HEADINGS:
                skipping_section = True
                continue
            skipping_section = False
            if line.startswith("# ") and not output_lines:
                seen_title = True
                output_lines.append(heading_text)
                output_lines.append("")
            elif heading_text:
                if output_lines and output_lines[-1] != "":
                    output_lines.append("")
                output_lines.append(heading_text)
            continue

        if skipping_section:
            continue

        # Strip noisy CI/checksum/link-only footer lines.
        if (
            "SHA-256 校验清单" in line
            or line.startswith("构建记录见")
            or line.startswith("[与上一版比较]")
            or line.startswith("- [查看本版完整改动]")
            or re.fullmatch(
                r"(?:\[[^\]]+\]\(https?://[^)\s]+\))(?:\s*[·|]\s*\[[^\]]+\]\(https?://[^)\s]+\))*",
                line,
            )
        ):
            continue

        if not line:
            if output_lines and output_lines[-1] != "":
                output_lines.append("")
            continue

        # Simplify markdown formatting for clean rendering in SideStore.
        cleaned = re.sub(r"\[查看发布提交\]\(https?://[^)\s]+\)", "", line)
        cleaned = MD_LINK_RE.sub(r"\1", cleaned)
        cleaned = cleaned.replace("**", "").replace("`", "")
        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
        if cleaned:
            output_lines.append(cleaned)

    while output_lines and output_lines[-1] == "":
        output_lines.pop()

    if not output_lines:
        text = title or "MatchDesk release."
    elif title and not seen_title:
        text = f"{title}\n\n" + "\n".join(output_lines)
    else:
        text = "\n".join(output_lines)

    if len(text) > max_length:
        truncated = text[: max_length - 1].rsplit("\n", 1)[0].rstrip()
        if len(truncated) < max_length // 2:
            truncated = text[: max_length - 1].rstrip()
        # Avoid leaving a dangling short section header after truncation.
        lines = truncated.splitlines()
        while len(lines) >= 2 and lines[-2] == "" and len(lines[-1]) <= 24:
            lines = lines[:-2]
        text = "\n".join(lines).rstrip() + "…"

    return text


def inspect_ipa_archive(
    archive: zipfile.ZipFile,
    *,
    size: int | None = None,
    sha256: str | None = None,
) -> IpaMetadata:
    """Extract Info.plist metadata and appex list from an open IPA ZipFile."""
    names = archive.namelist()
    app_plists = [
        name
        for name in names
        if name.startswith("Payload/")
        and name.endswith(".app/Info.plist")
        and name.count("/") == 2
    ]
    if not app_plists:
        raise ValueError("IPA archive does not contain Payload/<App>.app/Info.plist")

    plist_data = plistlib.loads(archive.read(app_plists[0]))
    if not isinstance(plist_data, dict):
        raise ValueError("IPA Info.plist root must be a dictionary")

    bundle_id = str(plist_data.get("CFBundleIdentifier") or "").strip()
    display_name = str(
        plist_data.get("CFBundleDisplayName") or plist_data.get("CFBundleName") or ""
    ).strip()
    version = str(plist_data.get("CFBundleShortVersionString") or "").strip()
    build_version = str(plist_data.get("CFBundleVersion") or "").strip()
    min_os = normalize_min_os_version(
        str(plist_data.get("MinimumOSVersion") or DEFAULT_MIN_OS_VERSION)
    )

    if not bundle_id:
        raise ValueError("IPA Info.plist is missing CFBundleIdentifier")
    if not version:
        raise ValueError("IPA Info.plist is missing CFBundleShortVersionString")
    if not build_version:
        raise ValueError("IPA Info.plist is missing CFBundleVersion")

    privacy_permissions = {
        key: str(value).strip()
        for key, value in sorted(plist_data.items())
        if isinstance(key, str)
        and key.startswith("NS")
        and key.endswith("UsageDescription")
        and isinstance(value, str)
        and value.strip()
    }

    appex_dirs = sorted(
        {
            part
            for name in names
            for part in name.split("/")
            if part.endswith(".appex")
        }
    )

    return IpaMetadata(
        bundle_identifier=bundle_id,
        display_name=display_name or DEFAULT_APP_NAME,
        version=version,
        build_version=build_version,
        min_os_version=min_os,
        privacy_permissions=privacy_permissions,
        app_extensions=tuple(appex_dirs),
        size=size,
        sha256=sha256,
    )


def compute_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_ipa(ipa_path: Path) -> IpaMetadata:
    """Inspect a local .ipa file, returning Info.plist metadata, size, and SHA-256."""
    if not ipa_path.is_file():
        raise FileNotFoundError(f"IPA file not found: {ipa_path}")
    size = ipa_path.stat().st_size
    sha256 = compute_sha256(ipa_path)
    with zipfile.ZipFile(ipa_path, "r") as archive:
        return inspect_ipa_archive(archive, size=size, sha256=sha256)


class _HttpRangeFile(io.RawIOBase):
    """Seekable read-only file backed by HTTP Range requests for partial ZIP reads."""

    def __init__(
        self,
        url: str,
        size: int,
        *,
        timeout: int = 30,
        opener: Callable[..., Any] = urllib.request.urlopen,
    ) -> None:
        self._url = url
        self._size = size
        self._pos = 0
        self._timeout = timeout
        self._opener = opener

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            target = offset
        elif whence == io.SEEK_CUR:
            target = self._pos + offset
        elif whence == io.SEEK_END:
            target = self._size + offset
        else:
            raise ValueError(f"Unsupported seek whence: {whence}")
        if target < 0:
            raise ValueError("Negative seek position")
        self._pos = target
        return self._pos

    def tell(self) -> int:
        return self._pos

    def read(self, size: int = -1) -> bytes:
        if size == 0 or self._pos >= self._size:
            return b""
        end = self._size - 1 if size < 0 else min(self._size - 1, self._pos + size - 1)
        request = urllib.request.Request(
            self._url,
            headers={
                "Range": f"bytes={self._pos}-{end}",
                "User-Agent": "matchdesk-sidestore-source-generator",
            },
        )
        with self._opener(request, timeout=self._timeout) as response:
            status = getattr(response, "status", 206)
            if status not in (200, 206):
                raise RuntimeError(f"Unexpected HTTP status {status} during range read")
            data = response.read()
        self._pos += len(data)
        return data


def inspect_remote_ipa_info_plist(
    download_url: str,
    *,
    timeout: int = 30,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> IpaMetadata:
    """Read Info.plist from a remote IPA using HTTP Range requests (avoids full download)."""
    head_req = urllib.request.Request(
        download_url,
        method="HEAD",
        headers={"User-Agent": "matchdesk-sidestore-source-generator"},
    )
    with opener(head_req, timeout=timeout) as response:
        final_url = response.geturl()
        content_length = response.headers.get("Content-Length")
        if not content_length or not content_length.isdigit():
            raise RuntimeError(f"Remote IPA did not report Content-Length: {download_url}")
        size = int(content_length)

    range_file = _HttpRangeFile(final_url, size, timeout=timeout, opener=opener)
    with zipfile.ZipFile(range_file, "r") as archive:
        return inspect_ipa_archive(archive, size=size)


def _next_link(link_header: str | None) -> str | None:
    if not link_header:
        return None
    for part in link_header.split(","):
        segments = [seg.strip() for seg in part.split(";")]
        if len(segments) >= 2 and segments[1] == 'rel="next"':
            url = segments[0]
            if url.startswith("<") and url.endswith(">"):
                return url[1:-1]
    return None


def fetch_github_releases(
    repo: str,
    *,
    token: str | None = None,
    api_base: str = "https://api.github.com",
    timeout: int = 30,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> list[dict[str, Any]]:
    """Fetch all non-draft GitHub Releases (including pre-releases) with pagination."""
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "matchdesk-sidestore-source-generator",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    url: str | None = f"{api_base.rstrip('/')}/repos/{repo}/releases?per_page=100"
    releases: list[dict[str, Any]] = []
    while url:
        request = urllib.request.Request(url, headers=headers)
        with opener(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, list):
                raise ValueError("GitHub releases API response must be a JSON array")
            releases.extend(payload)
            url = _next_link(response.headers.get("Link"))
    return releases


def fetch_text_url(
    url: str,
    *,
    timeout: int = 30,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> str:
    request = urllib.request.Request(
        url, headers={"User-Agent": "matchdesk-sidestore-source-generator"}
    )
    with opener(request, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="replace")


def _build_source_document(
    *,
    versions: list[dict[str, Any]],
    repo: str,
    branch: str,
    bundle_id: str = DEFAULT_BUNDLE_ID,
    source_identifier: str = DEFAULT_SOURCE_IDENTIFIER,
    icon_url: str | None = None,
    source_url: str | None = None,
    website: str | None = None,
    privacy_permissions: dict[str, str] | None = None,
    entitlements: list[str] | tuple[str, ...] = DEFAULT_ENTITLEMENTS,
) -> dict[str, Any]:
    resolved_icon_url = icon_url or raw_github_url(repo, branch, DEFAULT_ICON_REPO_PATH)
    resolved_source_url = source_url or raw_github_url(repo, branch, str(DEFAULT_OUTPUT))
    resolved_website = website or f"https://github.com/{repo}"
    resolved_privacy = dict(
        sorted((privacy_permissions or DEFAULT_PRIVACY_PERMISSIONS).items())
    )

    return {
        "name": DEFAULT_SOURCE_NAME,
        "identifier": source_identifier,
        "subtitle": DEFAULT_SOURCE_SUBTITLE,
        "description": DEFAULT_SOURCE_DESCRIPTION,
        "iconURL": resolved_icon_url,
        "website": resolved_website,
        "sourceURL": resolved_source_url,
        "tintColor": DEFAULT_TINT_COLOR,
        "featuredApps": [bundle_id],
        "apps": [
            {
                "name": DEFAULT_APP_NAME,
                "bundleIdentifier": bundle_id,
                "developerName": DEFAULT_DEVELOPER_NAME,
                "subtitle": DEFAULT_APP_SUBTITLE,
                "localizedDescription": DEFAULT_APP_DESCRIPTION,
                "iconURL": resolved_icon_url,
                "tintColor": DEFAULT_TINT_COLOR,
                "category": DEFAULT_CATEGORY,
                "appPermissions": {
                    "entitlements": list(entitlements),
                    "privacy": resolved_privacy,
                },
                "versions": versions,
            }
        ],
        "news": [],
    }


def build_source_from_releases(
    releases: list[dict[str, Any]],
    *,
    repo: str = DEFAULT_REPO,
    branch: str = DEFAULT_BRANCH,
    asset_name: str = DEFAULT_ASSET_NAME,
    bundle_id: str = DEFAULT_BUNDLE_ID,
    source_identifier: str = DEFAULT_SOURCE_IDENTIFIER,
    icon_url: str | None = None,
    source_url: str | None = None,
    website: str | None = None,
    include_prereleases: bool = True,
    inspect_remote_ipa: bool = True,
    remote_ipa_inspector: Callable[[str], IpaMetadata] | None = None,
    sha256sums_fetcher: Callable[[str], str] | None = None,
    local_ipa_metadata: IpaMetadata | None = None,
    max_versions: int | None = None,
) -> dict[str, Any]:
    """Convert GitHub Releases JSON into a validated SideStore / AltStore v2 Source dict."""
    inspector = remote_ipa_inspector or inspect_remote_ipa_info_plist

    if local_ipa_metadata and local_ipa_metadata.bundle_identifier != bundle_id:
        raise ValueError(
            f"Local IPA bundle ID {local_ipa_metadata.bundle_identifier!r} does not "
            f"match expected {bundle_id!r}"
        )

    candidates: list[tuple[datetime, tuple[int, ...], tuple[int, ...], str, dict[str, Any]]] = []
    privacy_permissions: dict[str, str] = dict(DEFAULT_PRIVACY_PERMISSIONS)
    if local_ipa_metadata and local_ipa_metadata.privacy_permissions:
        privacy_permissions = dict(local_ipa_metadata.privacy_permissions)

    for release in releases:
        if not isinstance(release, dict):
            continue
        if release.get("draft"):
            continue
        if release.get("prerelease") and not include_prereleases:
            continue

        assets = release.get("assets") or []
        ipa_asset = next(
            (a for a in assets if isinstance(a, dict) and a.get("name") == asset_name),
            None,
        )
        if ipa_asset is None:
            continue

        download_url = str(ipa_asset.get("browser_download_url") or "").strip()
        size = ipa_asset.get("size")
        if not isinstance(size, int) or size <= 0:
            raise ValueError(
                f"Release {release.get('tag_name')!r} asset {asset_name!r} has invalid size: {size!r}"
            )

        sha256sums_text: str | None = None
        sha256 = extract_sha256_from_asset(ipa_asset)
        if sha256 is None and sha256sums_fetcher is not None:
            sums_asset = next(
                (a for a in assets if isinstance(a, dict) and a.get("name") == "SHA256SUMS"),
                None,
            )
            if sums_asset and sums_asset.get("browser_download_url"):
                sha256sums_text = sha256sums_fetcher(str(sums_asset["browser_download_url"]))
                sha256 = extract_sha256_from_asset(ipa_asset, sha256sums_text)

        version, build_version = extract_release_version_and_build(release, asset_name)
        min_os_version = extract_min_os_from_body(str(release.get("body") or ""))

        # If a local IPA was provided and matches this release's sha256 or size, use its plist.
        matched_local_ipa = (
            local_ipa_metadata is not None
            and (
                (sha256 is not None and local_ipa_metadata.sha256 == sha256)
                or (sha256 is None and local_ipa_metadata.size == size)
            )
        )
        if matched_local_ipa and local_ipa_metadata is not None:
            version = local_ipa_metadata.version
            build_version = local_ipa_metadata.build_version
            min_os_version = local_ipa_metadata.min_os_version
            if sha256 is None and local_ipa_metadata.sha256:
                sha256 = local_ipa_metadata.sha256
        elif (not version or not build_version or not min_os_version) and inspect_remote_ipa:
            remote_meta = inspector(download_url)
            if remote_meta.bundle_identifier != bundle_id:
                raise ValueError(
                    f"Remote IPA for {release.get('tag_name')!r} has bundle ID "
                    f"{remote_meta.bundle_identifier!r}, expected {bundle_id!r}"
                )
            version = version or remote_meta.version
            build_version = build_version or remote_meta.build_version
            min_os_version = min_os_version or remote_meta.min_os_version
            if remote_meta.privacy_permissions and not local_ipa_metadata:
                privacy_permissions = dict(remote_meta.privacy_permissions)

        if not version:
            raise ValueError(
                f"Could not determine version for release {release.get('tag_name')!r}"
            )
        if not build_version:
            raise ValueError(
                f"Could not determine buildVersion for release {release.get('tag_name')!r}. "
                "Include it in release notes or enable IPA inspection."
            )

        raw_date = str(release.get("published_at") or release.get("created_at") or "").strip()
        date_iso = normalize_iso8601_utc(raw_date)
        date_dt = parse_iso8601_utc(date_iso)

        entry: dict[str, Any] = {
            "version": version,
            "buildVersion": str(build_version),
            "date": date_iso,
            "localizedDescription": clean_release_description(release),
            "downloadURL": download_url,
            "size": size,
            "minOSVersion": normalize_min_os_version(min_os_version),
        }
        if sha256:
            entry["sha256"] = sha256

        tag_name = str(release.get("tag_name") or "")
        candidates.append(
            (
                date_dt,
                parse_numeric_tuple(version),
                parse_numeric_tuple(str(build_version)),
                tag_name,
                entry,
            )
        )

    if not candidates:
        raise ValueError(f"No matching releases with asset {asset_name!r} were found")

    # Sort newest first: date desc, then marketing version desc, buildVersion desc, tag desc.
    candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3]), reverse=True)
    versions = [item[4] for item in candidates]
    if max_versions is not None:
        if max_versions <= 0:
            raise ValueError("max_versions must be positive")
        versions = versions[:max_versions]

    source = _build_source_document(
        versions=versions,
        repo=repo,
        branch=branch,
        bundle_id=bundle_id,
        source_identifier=source_identifier,
        icon_url=icon_url,
        source_url=source_url,
        website=website,
        privacy_permissions=privacy_permissions,
    )
    validate_source(source)
    return source


def build_source_from_local_ipa(
    ipa_path: Path,
    *,
    download_url: str,
    date: str,
    localized_description: str,
    repo: str = DEFAULT_REPO,
    branch: str = DEFAULT_BRANCH,
    source_identifier: str = DEFAULT_SOURCE_IDENTIFIER,
    icon_url: str | None = None,
    source_url: str | None = None,
    website: str | None = None,
) -> dict[str, Any]:
    """Build a standalone single-version SideStore / AltStore v2 Source from a local IPA."""
    meta = inspect_ipa(ipa_path)
    if meta.app_extensions:
        raise ValueError(
            f"Expected zero .appex extensions in MatchDesk IPA, found: {meta.app_extensions}"
        )
    if meta.size is None or meta.size <= 0:
        raise ValueError("Local IPA size must be positive")

    version_entry: dict[str, Any] = {
        "version": meta.version,
        "buildVersion": meta.build_version,
        "date": normalize_iso8601_utc(date),
        "localizedDescription": localized_description.strip() or f"{meta.display_name} {meta.version} ({meta.build_version})",
        "downloadURL": download_url,
        "size": meta.size,
        "minOSVersion": meta.min_os_version,
    }
    if meta.sha256:
        version_entry["sha256"] = meta.sha256

    source = _build_source_document(
        versions=[version_entry],
        repo=repo,
        branch=branch,
        bundle_id=meta.bundle_identifier,
        source_identifier=source_identifier,
        icon_url=icon_url,
        source_url=source_url,
        website=website,
        privacy_permissions=meta.privacy_permissions or DEFAULT_PRIVACY_PERMISSIONS,
    )
    validate_source(source)
    return source


def _validate_https_url(value: Any, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty HTTPS URL")
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError(f"{field} must be a valid https:// URL, got {value!r}")


def _validate_non_empty_str(value: Any, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")


def validate_source(source: dict[str, Any]) -> None:
    """Strictly validate an AltStore / SideStore v2 Source JSON structure."""
    if not isinstance(source, dict):
        raise ValueError("Source root must be a JSON object")

    for field in ("name", "identifier", "subtitle", "description", "tintColor"):
        _validate_non_empty_str(source.get(field), f"source.{field}")

    if not HEX_COLOR_RE.match(source["tintColor"]):
        raise ValueError(f"source.tintColor must be a 6-digit hex color: {source['tintColor']!r}")

    _validate_https_url(source.get("iconURL"), "source.iconURL")
    _validate_https_url(source.get("website"), "source.website")
    if "sourceURL" in source:
        _validate_https_url(source.get("sourceURL"), "source.sourceURL")

    apps = source.get("apps")
    if not isinstance(apps, list) or not apps:
        raise ValueError("source.apps must be a non-empty list")

    news = source.get("news")
    if not isinstance(news, list):
        raise ValueError("source.news must be a list")

    bundle_ids: set[str] = set()
    for app_index, app in enumerate(apps):
        prefix = f"apps[{app_index}]"
        if not isinstance(app, dict):
            raise ValueError(f"{prefix} must be an object")

        for field in (
            "name",
            "bundleIdentifier",
            "developerName",
            "subtitle",
            "localizedDescription",
            "tintColor",
        ):
            _validate_non_empty_str(app.get(field), f"{prefix}.{field}")

        if not HEX_COLOR_RE.match(app["tintColor"]):
            raise ValueError(f"{prefix}.tintColor must be a 6-digit hex color")

        _validate_https_url(app.get("iconURL"), f"{prefix}.iconURL")

        category = app.get("category")
        if category not in VALID_CATEGORIES:
            raise ValueError(
                f"{prefix}.category must be one of {sorted(VALID_CATEGORIES)}, got {category!r}"
            )

        bundle_id = app["bundleIdentifier"]
        if bundle_id in bundle_ids:
            raise ValueError(f"Duplicate app bundleIdentifier: {bundle_id!r}")
        bundle_ids.add(bundle_id)

        permissions = app.get("appPermissions")
        if not isinstance(permissions, dict):
            raise ValueError(f"{prefix}.appPermissions must be an object")

        entitlements = permissions.get("entitlements")
        if not isinstance(entitlements, list) or not all(
            isinstance(item, str) and item.strip() for item in entitlements
        ):
            raise ValueError(f"{prefix}.appPermissions.entitlements must be a list of strings")

        forbidden = sorted(set(entitlements) & UNSUPPORTED_FREE_TEAM_ENTITLEMENTS)
        if forbidden:
            raise ValueError(
                f"{prefix}.appPermissions.entitlements contains unsupported free-team "
                f"entitlements: {forbidden}"
            )

        privacy = permissions.get("privacy")
        if not isinstance(privacy, dict) or not privacy:
            raise ValueError(f"{prefix}.appPermissions.privacy must be a non-empty object")
        for key, desc in privacy.items():
            if not (isinstance(key, str) and key.startswith("NS") and key.endswith("UsageDescription")):
                raise ValueError(
                    f"{prefix}.appPermissions.privacy key must be NS*UsageDescription, got {key!r}"
                )
            _validate_non_empty_str(desc, f"{prefix}.appPermissions.privacy.{key}")

        versions = app.get("versions")
        if not isinstance(versions, list) or not versions:
            raise ValueError(f"{prefix}.versions must be a non-empty list")

        seen_version_ids: set[tuple[str, str]] = set()
        previous_date: datetime | None = None
        for ver_index, entry in enumerate(versions):
            vprefix = f"{prefix}.versions[{ver_index}]"
            if not isinstance(entry, dict):
                raise ValueError(f"{vprefix} must be an object")

            _validate_non_empty_str(entry.get("version"), f"{vprefix}.version")
            _validate_non_empty_str(entry.get("buildVersion"), f"{vprefix}.buildVersion")
            _validate_non_empty_str(
                entry.get("localizedDescription"), f"{vprefix}.localizedDescription"
            )
            _validate_https_url(entry.get("downloadURL"), f"{vprefix}.downloadURL")

            size = entry.get("size")
            if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
                raise ValueError(f"{vprefix}.size must be a positive integer")

            min_os = entry.get("minOSVersion")
            if not isinstance(min_os, str) or not NUMERIC_VERSION_RE.match(min_os):
                raise ValueError(f"{vprefix}.minOSVersion must be a numeric OS version string")

            date_val = entry.get("date")
            date_dt = parse_iso8601_utc(date_val)
            if previous_date is not None and date_dt > previous_date:
                raise ValueError(
                    f"{prefix}.versions must be sorted newest-first "
                    f"({vprefix}.date {date_val!r} is newer than previous entry)"
                )
            previous_date = date_dt

            version_id = (entry["version"], entry["buildVersion"])
            if version_id in seen_version_ids:
                raise ValueError(
                    f"Duplicate (version, buildVersion) pair in {prefix}.versions: {version_id}"
                )
            seen_version_ids.add(version_id)

            if "sha256" in entry:
                sha256_val = entry["sha256"]
                if not isinstance(sha256_val, str) or not SHA256_RE.match(sha256_val):
                    raise ValueError(
                        f"{vprefix}.sha256 must be a lowercase 64-char hex string"
                    )

    featured = source.get("featuredApps")
    if featured is not None:
        if not isinstance(featured, list) or not all(
            isinstance(item, str) and item in bundle_ids for item in featured
        ):
            raise ValueError("source.featuredApps must only reference bundleIdentifiers in source.apps")


def format_source_json(source: dict[str, Any]) -> str:
    return json.dumps(source, ensure_ascii=False, indent=2) + "\n"


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate and validate MatchDesk's AltStore / SideStore v2 apps.json source."
    )
    parser.add_argument(
        "--repo",
        default=DEFAULT_REPO,
        help=f"GitHub repository in owner/name format (default: {DEFAULT_REPO})",
    )
    parser.add_argument(
        "--branch",
        default=DEFAULT_BRANCH,
        help=f"Git branch used for raw.githubusercontent.com URLs (default: {DEFAULT_BRANCH})",
    )
    parser.add_argument(
        "--asset-name",
        default=DEFAULT_ASSET_NAME,
        help=f"IPA release asset filename to index (default: {DEFAULT_ASSET_NAME})",
    )
    parser.add_argument(
        "--releases-json",
        type=Path,
        help="Read GitHub Releases JSON array from a local file (offline mode)",
    )
    parser.add_argument(
        "--ipa",
        type=Path,
        help="Inspect a local IPA file for Info.plist metadata and permissions",
    )
    parser.add_argument(
        "--download-url",
        help="Download HTTPS URL when generating a standalone source directly from --ipa",
    )
    parser.add_argument(
        "--date",
        help="ISO-8601 release timestamp when generating directly from --ipa",
    )
    parser.add_argument(
        "--notes",
        default="",
        help="Release notes text when generating directly from --ipa",
    )
    parser.add_argument(
        "--icon-url",
        help="Override the HTTPS PNG iconURL for the source and app",
    )
    parser.add_argument(
        "--source-url",
        help="Override the canonical HTTPS sourceURL embedded in apps.json",
    )
    parser.add_argument(
        "--website",
        help="Override the HTTPS website URL",
    )
    parser.add_argument(
        "--exclude-prereleases",
        action="store_true",
        help="Ignore GitHub pre-releases (default includes pre-releases)",
    )
    parser.add_argument(
        "--no-remote-ipa-inspect",
        action="store_true",
        help="Do not use HTTP Range requests to inspect remote IPAs missing buildVersion",
    )
    parser.add_argument(
        "--max-versions",
        type=int,
        help="Limit the number of versions emitted in apps[0].versions",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / DEFAULT_OUTPUT,
        help=f"Destination apps.json path (default: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit non-zero if --output differs from the freshly generated JSON",
    )
    parser.add_argument(
        "--validate-only",
        type=Path,
        help="Validate an existing apps.json file and exit",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.validate_only is not None:
        raw = json.loads(args.validate_only.read_text(encoding="utf-8"))
        validate_source(raw)
        print(f"Valid SideStore/AltStore v2 source: {args.validate_only}")
        return 0

    if args.ipa is not None and args.releases_json is None and args.download_url is not None:
        if not args.date:
            parser.error("--date is required when generating standalone output from --ipa and --download-url")
        source = build_source_from_local_ipa(
            args.ipa,
            download_url=args.download_url,
            date=args.date,
            localized_description=args.notes,
            repo=args.repo,
            branch=args.branch,
            icon_url=args.icon_url,
            source_url=args.source_url,
            website=args.website,
        )
    else:
        local_ipa_meta = inspect_ipa(args.ipa) if args.ipa is not None else None
        if args.releases_json is not None:
            releases = json.loads(args.releases_json.read_text(encoding="utf-8"))
            if not isinstance(releases, list):
                raise ValueError("--releases-json must contain a JSON array of releases")
            inspect_remote = False
            sums_fetcher = None
        else:
            token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
            releases = fetch_github_releases(args.repo, token=token)
            inspect_remote = not args.no_remote_ipa_inspect
            sums_fetcher = fetch_text_url

        source = build_source_from_releases(
            releases,
            repo=args.repo,
            branch=args.branch,
            asset_name=args.asset_name,
            icon_url=args.icon_url,
            source_url=args.source_url,
            website=args.website,
            include_prereleases=not args.exclude_prereleases,
            inspect_remote_ipa=inspect_remote,
            sha256sums_fetcher=sums_fetcher,
            local_ipa_metadata=local_ipa_meta,
            max_versions=args.max_versions,
        )

    rendered = format_source_json(source)
    if args.check:
        if not args.output.is_file():
            print(f"Missing output file: {args.output}", file=sys.stderr)
            return 1
        existing = args.output.read_text(encoding="utf-8")
        if existing != rendered:
            print(f"SideStore source is out of date: {args.output}", file=sys.stderr)
            return 1
        print(f"Up to date: {args.output}")
        return 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered, encoding="utf-8")
    count = len(source["apps"][0]["versions"])
    latest = source["apps"][0]["versions"][0]
    print(
        f"Wrote {args.output} ({count} versions; latest: "
        f"{latest['version']} ({latest['buildVersion']}))"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
