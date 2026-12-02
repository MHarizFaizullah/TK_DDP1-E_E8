"""CAS 2.0 at the host/context documented by RISTEK; TLS verification enabled."""
import re
import httpx
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

NS = "{http://www.yale.edu/tp/cas}"


class InvalidTicket(Exception):
    pass


class SSOUnavailable(Exception):
    pass


def parse_identity(body):
    try:
        root = ElementTree.fromstring(body)
    except (ElementTree.ParseError, DefusedXmlException) as exc:
        raise SSOUnavailable("Respons CAS tidak valid") from exc
    successes = root.findall(NS + "authenticationSuccess")
    if root.tag != NS + "serviceResponse" or len(successes) != 1 or root.find(NS + "authenticationFailure") is not None:
        raise InvalidTicket
    success = successes[0]
    users = success.findall(NS + "user")
    username = (users[0].text or "").strip().lower() if len(users) == 1 else ""
    if not re.fullmatch(r"[a-z0-9._-]{1,100}", username):
        raise InvalidTicket
    attributes = success.find(NS + "attributes")
    details = {}
    if attributes is not None:
        for attribute in attributes:
            key = attribute.tag.rsplit("}", 1)[-1]
            if key in details:
                raise InvalidTicket
            details[key] = attribute.text or ""
    return {
        "username": username, "name": (details.get("nama") or username)[:256],
        "npm": details.get("npm", "")[:64],
        "sso_role": details.get("peran_user", "").strip().lower()[:100],
    }


async def verify_ticket(config, ticket, service):
    if not ticket.startswith("ST-") or len(ticket) > 4096:
        raise InvalidTicket
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15, connect=5), follow_redirects=False) as client:
            async with client.stream("GET", config.cas_url + "serviceValidate",
                                     params={"ticket": ticket, "service": service}) as response:
                if response.status_code != 200:
                    raise SSOUnavailable
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > 128 * 1024:
                        raise SSOUnavailable
        return parse_identity(bytes(body))
    except httpx.HTTPError as exc:
        raise SSOUnavailable from exc
