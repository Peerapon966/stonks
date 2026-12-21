"""Shared security utilities: SSRF protection, rate limiting, URL/image validation, and secret redaction."""

import base64
import ipaddress
import re
import socket
import struct
import time
from collections import deque
from typing import Any, Deque, Dict, List, Optional
from urllib.parse import urlparse

MAX_CHAT_IMAGES = 3
MAX_CHAT_IMAGE_DATA_URI_CHARS = 3_000_000  # ~2.2MB decoded
MAX_CHAT_IMAGE_BYTES = 2_300_000
MAX_IMAGE_DIMENSION = 8192

_IMAGE_DATA_URI_RE = re.compile(
    r"^data:image/(png|jpeg|jpg|webp|gif);base64,([A-Za-z0-9+/=\s]+)$",
    re.IGNORECASE,
)
_SAFE_HTTP_URL_RE = re.compile(r"^https?://[^\s<>\"'\\]+$", re.IGNORECASE)
_SECRET_QUERY_RE = re.compile(
    r"([?&](?:token|api_key|apikey|key|secret|password|access_token)=)([^&\s]+)",
    re.IGNORECASE,
)
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]{8,}", re.IGNORECASE)
_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata.goog",
    "instance-data",
}
_PRIVATE_PROXY_NETS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),  # Tailscale CGNAT
    ipaddress.ip_network("fc00::/7"),
)


def is_safe_http_url(url: Any) -> bool:
    """Return True iff `url` is a clean http:// or https:// URL (blocks javascript:, data:, etc.)."""
    if not isinstance(url, str):
        return False
    clean = url.strip()
    if not clean or len(clean) > 2048 or any(ord(c) < 32 for c in clean):
        return False
    if not _SAFE_HTTP_URL_RE.match(clean):
        return False
    parsed = urlparse(clean)
    return parsed.scheme.lower() in ("http", "https") and bool(parsed.netloc)


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_safe_external_url(raw_url: str, *, allow_http: bool = False) -> str:
    """
    Validate a user-supplied external base URL against SSRF vectors.
    Rejects non-HTTP(S) schemes, credentials in URL, localhost/metadata hostnames,
    literal private/loopback/link-local IPs, and DNS records resolving to non-global IPs.
    """
    url = str(raw_url or "").strip().rstrip("/")
    if not url:
        raise ValueError("URL is required.")
    if len(url) > 300 or any(ord(c) < 32 or c.isspace() for c in url):
        raise ValueError("Invalid URL format.")

    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    allowed_schemes = ("https", "http") if allow_http else ("https",)
    if scheme not in allowed_schemes:
        raise ValueError(
            "URL must start with https://"
            if not allow_http
            else "URL must start with https:// or http://"
        )
    if parsed.username or parsed.password:
        raise ValueError("URL must not contain embedded credentials.")

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise ValueError("URL must include a valid hostname.")
    if host in _BLOCKED_HOSTNAMES or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError("Local or internal hostnames are not allowed.")

    # Direct IP literal check
    try:
        ipaddress.ip_address(host)
        if _is_forbidden_ip(host):
            raise ValueError("Private, loopback, or metadata IP addresses are not allowed.")
        return url
    except ValueError as exc:
        if "not allowed" in str(exc):
            raise

    # DNS resolution check (fail closed if any resolved record is non-public)
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if scheme == "https" else 80), type=socket.SOCK_STREAM)
        for info in infos:
            sockaddr = info[4]
            if sockaddr and _is_forbidden_ip(str(sockaddr[0])):
                raise ValueError("URL resolves to a private, loopback, or internal IP address.")
    except socket.gaierror:
        # Allow DNS resolution failures to be handled by the HTTP layer (or mocked in offline tests)
        pass

    return url


def redact_url_secrets(text: Any) -> str:
    """Strip query-string tokens and Bearer secrets from exception/log text."""
    s = str(text or "")
    s = _SECRET_QUERY_RE.sub(r"\1[REDACTED]", s)
    s = _BEARER_RE.sub(r"\1[REDACTED]", s)
    return s


def _extract_image_dimensions(fmt: str, data: bytes) -> Optional[tuple[int, int]]:
    """Lightweight stdlib dimension parser for PNG, GIF, WEBP, and JPEG (prevents decompression bombs)."""
    try:
        if fmt == "png" and len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", data[16:24])
            return w, h
        if fmt == "gif" and len(data) >= 10 and data[:6] in (b"GIF87a", b"GIF89a"):
            w, h = struct.unpack("<HH", data[6:10])
            return w, h
        if fmt == "webp" and len(data) >= 30 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            chunk = data[12:16]
            if chunk == b"VP8X" and len(data) >= 30:
                w = 1 + int.from_bytes(data[24:27], "little")
                h = 1 + int.from_bytes(data[27:30], "little")
                return w, h
            if chunk == b"VP8 " and len(data) >= 30:
                w, h = struct.unpack("<HH", data[26:30])
                return w & 0x3FFF, h & 0x3FFF
            if chunk == b"VP8L" and len(data) >= 25:
                bits = struct.unpack("<I", data[21:25])[0]
                return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if fmt in ("jpeg", "jpg") and len(data) >= 4 and data[:2] == b"\xff\xd8":
            idx = 2
            n = len(data)
            while idx + 4 <= n:
                if data[idx] != 0xFF:
                    break
                while idx < n and data[idx] == 0xFF:
                    idx += 1
                if idx >= n:
                    break
                marker = data[idx]
                idx += 1
                if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                    continue
                if idx + 2 > n:
                    break
                seg_len = struct.unpack(">H", data[idx : idx + 2])[0]
                if seg_len < 2 or idx + seg_len > n:
                    break
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    if idx + 7 <= n:
                        h, w = struct.unpack(">HH", data[idx + 3 : idx + 7])
                        return w, h
                    break
                idx += seg_len
    except Exception:
        return None
    return None


def _matches_magic_bytes(fmt: str, data: bytes) -> bool:
    if fmt == "png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if fmt in ("jpeg", "jpg"):
        return data.startswith(b"\xff\xd8\xff")
    if fmt == "gif":
        return data.startswith((b"GIF87a", b"GIF89a"))
    if fmt == "webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


def validate_chat_images(images: Optional[List[str]]) -> List[str]:
    """Decode base64 once, verify image magic bytes, byte size, and pixel dimensions."""
    if not images:
        return []
    cleaned: List[str] = []
    for raw in images:
        if not isinstance(raw, str):
            continue
        uri = raw.strip()
        if not uri:
            continue
        if len(uri) > MAX_CHAT_IMAGE_DATA_URI_CHARS:
            raise ValueError("Attached image is too large (max ~2 MB per image after compression).")
        m = _IMAGE_DATA_URI_RE.match(uri)
        if not m:
            raise ValueError("Only PNG, JPEG, WEBP, or GIF image attachments are supported.")
        fmt = m.group(1).lower()
        b64_payload = "".join(m.group(2).split())
        try:
            decoded = base64.b64decode(b64_payload, validate=True)
        except Exception as exc:
            raise ValueError("Attached image contains invalid base64 data.") from exc
        if not decoded or len(decoded) > MAX_CHAT_IMAGE_BYTES:
            raise ValueError("Attached image is empty or exceeds the 2.2 MB limit.")
        if not _matches_magic_bytes(fmt, decoded):
            raise ValueError("Attached image bytes do not match its declared image format.")
        dims = _extract_image_dimensions(fmt, decoded)
        if dims is not None:
            w, h = dims
            if w <= 0 or h <= 0 or w > MAX_IMAGE_DIMENSION or h > MAX_IMAGE_DIMENSION:
                raise ValueError(
                    f"Attached image dimensions ({w}x{h}) exceed the {MAX_IMAGE_DIMENSION}px safety limit."
                )
        cleaned.append(f"data:image/{fmt};base64,{b64_payload}")
        if len(cleaned) >= MAX_CHAT_IMAGES:
            break
    return cleaned


def is_trusted_proxy_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return any(ip in net for net in _PRIVATE_PROXY_NETS)


def get_client_ip(request: Any) -> str:
    """Extract client IP, trusting X-Forwarded-For only when direct peer is a private/Tailscale proxy."""
    peer_host = request.client.host if getattr(request, "client", None) and request.client.host else ""
    if peer_host and is_trusted_proxy_ip(peer_host):
        forwarded = request.headers.get("X-Forwarded-For") or ""
        if forwarded:
            first = forwarded.split(",")[0].strip()
            if first:
                return first[:64]
    return (peer_host or "unknown")[:64]


def is_https_request(request: Any) -> bool:
    proto = (request.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
    if proto == "https":
        return True
    url = getattr(request, "url", None)
    return bool(url and getattr(url, "scheme", "") == "https")


class SlidingWindowRateLimiter:
    """Bounded in-memory sliding-window rate limiter with automatic stale-key eviction."""

    def __init__(self, max_keys: int = 2048) -> None:
        self._buckets: Dict[str, Deque[float]] = {}
        self._max_keys = max_keys

    def allow(self, key: str, limit: int, window_seconds: float) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        if len(self._buckets) >= self._max_keys and key not in self._buckets:
            # Evict stale buckets before adding new ones
            stale = [k for k, q in self._buckets.items() if not q or q[-1] < cutoff]
            for k in stale:
                self._buckets.pop(k, None)
            if len(self._buckets) >= self._max_keys:
                self._buckets.clear()

        dq = self._buckets.setdefault(key, deque())
        while dq and dq[0] < cutoff:
            dq.popleft()
        if len(dq) >= limit:
            return False
        dq.append(now)
        return True

    def reset(self, key: Optional[str] = None) -> None:
        if key is None:
            self._buckets.clear()
        else:
            self._buckets.pop(key, None)


rate_limiter = SlidingWindowRateLimiter()
