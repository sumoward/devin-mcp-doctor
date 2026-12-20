import json
from urllib.error import URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


KNOWN = {"mcp.slack.com": "slack", "google-mcp.devin.ai": "google-productivity"}
MAX_METADATA_BYTES = 256 * 1024


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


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


def get_json(url, timeout):
    opener = build_opener(NoRedirects())
    try:
        with opener.open(Request(url, headers={"Accept": "application/json"}), timeout=timeout) as response:
            body = response.read(MAX_METADATA_BYTES + 1)
        if len(body) <= MAX_METADATA_BYTES:
            data = json.loads(body)
            if isinstance(data, dict):
                return data
    except (URLError, OSError, ValueError, RecursionError):
        pass
    return None


def probe_metadata(url, timeout):
    resource = web_url(url)
    if not resource or resource.query or resource.fragment:
        return "unknown"
    resource_path = resource.path if resource.path != "/" else ""
    metadata_path = "/.well-known/oauth-protected-resource"
    for path in dict.fromkeys((metadata_path + resource_path, metadata_path)):
        metadata = get_json(well_known(resource, path), timeout)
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
            metadata = get_json(well_known(parts, candidate), timeout)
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


def inspect_oauth(url, enabled, timeout):
    resource = web_url(url)
    provider = KNOWN.get(resource.hostname) if resource else None
    if provider:
        return "not_advertised", "known provider", provider
    if not enabled:
        return "skipped", "offline", None
    if not resource or resource.query or resource.fragment or "$" in url:
        return "unknown", "URL not safe to probe without interpolation", None
    status = probe_metadata(url, timeout)
    return status, "well-known metadata", None
