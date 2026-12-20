import http.client
import ipaddress
import json
import socket
from urllib.parse import urlsplit, urlunsplit


KNOWN = {"mcp.slack.com": "slack", "google-mcp.devin.ai": "google-productivity"}
MAX_METADATA_BYTES = 256 * 1024


def web_url(value):
    if not isinstance(value, str) or any(c.isspace() or ord(c) < 32 for c in value):
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme in ("https", "http") and parts.hostname and parts.username is None:
            _ = parts.port
            return parts
    except ValueError:
        pass
    return None


def well_known(parts, path):
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def connect_address(addresses, timeout):
    for family, socktype, protocol, _, address in addresses:
        try:
            sock = socket.socket(family, socktype, protocol)
        except OSError:
            continue
        try:
            sock.settimeout(timeout)
            sock.connect(address)
            return sock
        except OSError:
            sock.close()
    raise OSError("could not connect to a checked address")


def get_json(url, timeout, allow_private):
    parts = web_url(url)
    if not parts or parts.query or parts.fragment or "$" in url:
        return None
    https = parts.scheme == "https"
    if not https and not allow_private:
        return None
    port = parts.port if parts.port is not None else (443 if https else 80)
    try:
        addresses = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
        ips = [ipaddress.ip_address(entry[4][0].split("%", 1)[0]) for entry in addresses]
        ips = [getattr(ip, "ipv4_mapped", None) or ip for ip in ips]
        if not ips or (not https and not all(ip.is_loopback for ip in ips)):
            return None
        if not allow_private and any(not ip.is_global or ip.is_multicast for ip in ips):
            return None
        connection_type = http.client.HTTPSConnection if https else http.client.HTTPConnection
        connection = connection_type(parts.hostname, port, timeout=timeout)
        # Pin the checked addresses without changing the Host header or TLS server name.
        connection._create_connection = lambda *_: connect_address(addresses, timeout)
        try:
            connection.request("GET", parts.path, headers={"Accept": "application/json"})
            response = connection.getresponse()
            if response.status != 200:
                return None
            body = response.read(MAX_METADATA_BYTES + 1)
            if response.length not in (None, 0):
                return None
        finally:
            connection.close()
        if len(body) <= MAX_METADATA_BYTES:
            data = json.loads(body)
            if isinstance(data, dict):
                return data
    except (OSError, ValueError, RecursionError, http.client.HTTPException):
        pass
    return None


def probe_metadata(url, timeout, allow_private):
    resource = web_url(url)
    if not resource or resource.query or resource.fragment:
        return "unknown"
    resource_path = resource.path if resource.path != "/" else ""
    metadata_path = "/.well-known/oauth-protected-resource"
    for path in dict.fromkeys((metadata_path + resource_path, metadata_path)):
        metadata = get_json(well_known(resource, path), timeout, allow_private)
        if metadata is None or metadata.get("resource") != url:
            continue
        issuers = metadata.get("authorization_servers")
        if isinstance(issuers, list) and issuers:
            break
    else:
        return "unknown"

    results = set()
    for issuer in issuers:
        parts = web_url(issuer)
        if (not parts or parts.query or parts.fragment
                or (resource.scheme == "https" and parts.scheme != "https")):
            results.add("unknown")
            continue
        path = parts.path.rstrip("/")
        candidates = (
            "/.well-known/oauth-authorization-server" + path,
            "/.well-known/openid-configuration" + path,
            path + "/.well-known/openid-configuration",
        )
        for candidate in dict.fromkeys(candidates):
            metadata = get_json(well_known(parts, candidate), timeout, allow_private)
            if metadata is not None and metadata.get("issuer") == issuer:
                endpoint = web_url(metadata.get("registration_endpoint"))
                if endpoint and (parts.scheme != "https" or endpoint.scheme == "https"):
                    results.add("supported")
                elif "registration_endpoint" not in metadata:
                    results.add("not_advertised")
                else:
                    results.add("unknown")
                break
        else:
            results.add("unknown")
    if "supported" in results:
        return "supported"
    if results == {"not_advertised"}:
        return "not_advertised"
    return "unknown"


def inspect_oauth(url, enabled, timeout, allow_private):
    resource = web_url(url)
    provider = KNOWN.get(resource.hostname) if resource else None
    if provider:
        return "not_advertised", "known provider", provider
    if not enabled:
        return "skipped", "offline", None
    if not resource or resource.query or resource.fragment or "$" in url:
        return "unknown", "URL not safe to probe without interpolation", None
    status = probe_metadata(url, timeout, allow_private)
    return status, "well-known metadata", None
