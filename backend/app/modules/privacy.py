"""Minimize sensitive search target exposure in shared history and notifications."""
import re
from urllib.parse import unquote


def contains_personal_identifier(value: str) -> bool:
    return "@" in value or len(re.sub(r"\D", "", value)) >= 7


def url_contains_identifier(target: str, url: str) -> bool:
    decoded_url = unquote(url).casefold()
    if "@" in target:
        return target.casefold() in decoded_url
    digits = re.sub(r"\D", "", target)
    return len(digits) >= 7 and digits in re.sub(r"\D", "", decoded_url)


def safe_target_label(target: str, module: str) -> str:
    if module == "image_reverse":
        return "[authorized image]"
    if "@" in target:
        local, _, domain = target.partition("@")
        return f"{local[:1]}***@{domain}"
    digits = re.sub(r"\D", "", target)
    if len(digits) >= 7:
        return f"•••{digits[-4:]}"
    return target
