import ipaddress
import re
import socket
from urllib.parse import urlparse

import dns.name
import dns.resolver
from email_validator import EmailNotValidError, validate_email


USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,30}$")
DOMAIN_LABEL_RE = re.compile(r"^(?!-)[A-Za-z0-9-]{1,63}(?<!-)$")


def normalize_username(value: str) -> str:
    value = value.strip().lstrip("@").strip()
    if not USERNAME_RE.fullmatch(value):
        raise ValueError("Username must be 1–30 letters, digits, dots, underscores, or hyphens")
    return value


def normalize_domain(value: str) -> str:
    candidate = value.strip().lower().rstrip(".")
    parsed = urlparse(candidate if "://" in candidate else f"//{candidate}")
    host = parsed.hostname or ""
    if not host or len(host) > 253:
        raise ValueError("Enter a valid public domain name")
    if host.endswith(".local") or host in {"localhost", "localhost.localdomain"}:
        raise ValueError("Private and local hostnames are not supported")
    try:
        ipaddress.ip_address(host)
        raise ValueError("Enter a domain name, not an IP address")
    except ValueError as exc:
        if str(exc) == "Enter a domain name, not an IP address":
            raise
    try:
        ascii_host = host.encode("idna").decode("ascii")
        if not all(DOMAIN_LABEL_RE.fullmatch(label) for label in ascii_host.split(".")):
            raise ValueError
        parsed_name = dns.name.from_text(ascii_host)
        if len(parsed_name.labels) < 2 or any(not label for label in parsed_name.labels[:-1]):
            raise ValueError
    except Exception as exc:
        raise ValueError("Enter a valid public domain name") from exc
    return ascii_host


def normalize_email(value: str) -> str:
    try:
        return validate_email(value.strip(), check_deliverability=False).normalized
    except EmailNotValidError as exc:
        raise ValueError("Enter a valid email address") from exc


def normalize_phone(value: str) -> str:
    digits = re.sub(r"[^0-9+]", "", value.strip())
    if not re.fullmatch(r"\+?[1-9][0-9]{6,14}", digits):
        raise ValueError("Enter a phone number in international format, for example +442071838750")
    return digits


def safe_public_url(value: str) -> str:
    parsed = urlparse(value.strip())
    if parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Only public HTTPS URLs are supported")
    host = parsed.hostname.rstrip(".").lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError("Private and local addresses are not supported")
    try:
        ip = ipaddress.ip_address(host)
        if not ip.is_global:
            raise ValueError("Private and reserved addresses are not supported")
    except ValueError as exc:
        if str(exc) == "Private and reserved addresses are not supported":
            raise
        try:
            addresses = {info[4][0] for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
        except OSError as dns_exc:
            raise ValueError("The public hostname could not be resolved") from dns_exc
        if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
            raise ValueError("Private and reserved addresses are not supported")
    return value.strip()

