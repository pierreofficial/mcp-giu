"""A fake CMS transport for tests: NTLM login, a few pages, and a request log.

`FakeCms` is a `requests` transport adapter. It answers the NTLM handshake like
IIS (401 with a challenge, then checks the NTLMv2 response against the NT hash
it was given), serves the login redirect and pages by path, and records every
request it receives. The fixture in `conftest.py` asserts that every recorded
request passed the allow-list.

All values are fake.
"""

import base64
import hashlib
import hmac
import io
import os
import struct
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

import requests
from requests.adapters import BaseAdapter
from requests.structures import CaseInsensitiveDict

FAKE_USERNAME = "fake.student"
FAKE_PASSWORD = "Fake-Passw0rd!"
FAKE_DOMAIN = "GIUAS"
HOME_PATH = "/apps/student/HomePageStn.aspx"
HOME_HTML = "<html><body><h1>Fake home page</h1></body></html>"

_SIGNATURE = b"NTLMSSP\x00"
_NEGOTIATE_UNICODE = 0x00000001
_REQUEST_TARGET = 0x00000004
_NEGOTIATE_NTLM = 0x00000200
_TARGET_TYPE_DOMAIN = 0x00010000
_NEGOTIATE_TARGET_INFO = 0x00800000
_NEGOTIATE_VERSION = 0x02000000


@dataclass(frozen=True)
class Page:
    """A fake response: status, headers and body.

    `read_delay` makes each read of the body sleep that many seconds (a slow download).
    With a `gate`, the body can't be read until the gate is set; closing the response
    ends the wait with an error, as closing a socket does.
    """

    status: int = 200
    body: str | bytes = ""
    headers: Mapping[str, str] = field(default_factory=dict)
    read_delay: float = 0.0
    gate: threading.Event | None = None


def redirect(location: str) -> Page:
    return Page(status=302, headers={"Location": location})


@dataclass(frozen=True)
class RecordedRequest:
    method: str
    url: str
    body: str | bytes | None
    headers: Mapping[str, str | bytes]
    ntlm_message_type: int | None
    thread_id: int


class FakeCms(BaseAdapter):
    """Fake CMS transport. Mount it through `CmsClient(transport=...)`.

    `login_delay` is how long the request that completes a fresh NTLM login takes
    (the whole login, as the real CMS's 2.3 s); `response_delay` is how long every
    other answer that isn't a 401 takes. Both sleep outside the lock, so one
    account's slow answer doesn't hold up another's. `logins` counts fresh logins.
    """

    def __init__(
        self,
        nt_hash: bytes,
        username: str = FAKE_USERNAME,
        *,
        response_delay: float = 0.0,
        login_delay: float = 0.0,
    ) -> None:
        super().__init__()
        self._nt_hash = nt_hash
        self._username = username
        self._lock = threading.Lock()
        self._challenge: bytes | None = None
        self.response_delay = response_delay
        self.login_delay = login_delay
        self.logins = 0
        self.authenticated = False
        self.requests: list[RecordedRequest] = []
        self.pages: dict[str, Page] = {
            "/": redirect(HOME_PATH),
            HOME_PATH: Page(body=HOME_HTML),
        }
        # A handler answers by path from the request itself (a POST's body),
        # before `pages`.
        self.handlers: dict[str, Callable[[requests.PreparedRequest], Page]] = {}

    def authenticate_messages(self) -> list[RecordedRequest]:
        """The recorded NTLM type-3 messages: one per login attempt."""
        return [r for r in self.requests if r.ntlm_message_type == 3]

    def send(
        self,
        request: requests.PreparedRequest,
        stream: bool = False,
        timeout: None | float | tuple[float, float] | tuple[float, None] = None,
        verify: bool | str = True,
        cert: None | bytes | str | tuple[bytes | str, bytes | str] = None,
        proxies: Mapping[str, str] | None = None,
    ) -> requests.Response:
        with self._lock:
            token = _ntlm_token(request.headers.get("Authorization"))
            message_type = _message_type(token)
            self.requests.append(
                RecordedRequest(
                    method=request.method or "",
                    url=request.url or "",
                    body=request.body,
                    headers=dict(request.headers),
                    ntlm_message_type=message_type,
                    thread_id=threading.get_ident(),
                )
            )
            logins = self.logins
            page = self._handle(request, token, message_type)
            if self.logins != logins:
                delay = self.login_delay
            else:
                delay = 0.0 if page.status == 401 else self.response_delay
        if delay:
            time.sleep(delay)
        return _response(request, page, self)

    def close(self) -> None:
        pass

    def _handle(
        self,
        request: requests.PreparedRequest,
        token: bytes | None,
        message_type: int | None,
    ) -> Page:
        if not self.authenticated:
            if token is not None and message_type == 1:
                return self._challenge_page(token)
            if token is not None and message_type == 3 and self._verify(token):
                self.authenticated = True
                self.logins += 1
            else:
                return Page(status=401, headers={"WWW-Authenticate": "NTLM"})
        # A page served at its full path and query wins, so tests can serve one
        # course page per courseId; else any query gets the page at the path.
        full = request.path_url or "/"
        path = full.split("?", 1)[0]
        if path in self.handlers:
            return self.handlers[path](request)
        if full in self.pages:
            return self.pages[full]
        return self.pages.get(path, Page(status=404, body="Not found"))

    def _challenge_page(self, negotiate: bytes) -> Page:
        (client_flags,) = struct.unpack_from("<I", negotiate, 12)
        self._challenge = os.urandom(8)
        target_name = FAKE_DOMAIN.encode("utf-16-le")
        target_info = (
            _av_pair(2, FAKE_DOMAIN.encode("utf-16-le"))
            + _av_pair(1, b"F\x00A\x00K\x00E\x00")
            + _av_pair(0, b"")
        )
        flags = (
            (client_flags & ~_NEGOTIATE_VERSION)
            | _NEGOTIATE_UNICODE
            | _NEGOTIATE_NTLM
            | _REQUEST_TARGET
            | _TARGET_TYPE_DOMAIN
            | _NEGOTIATE_TARGET_INFO
        )
        header_length = 48
        message = (
            _SIGNATURE
            + struct.pack("<I", 2)
            + _fields(len(target_name), header_length)
            + struct.pack("<I", flags)
            + self._challenge
            + b"\x00" * 8
            + _fields(len(target_info), header_length + len(target_name))
            + target_name
            + target_info
        )
        encoded = base64.b64encode(message).decode()
        return Page(status=401, headers={"WWW-Authenticate": f"NTLM {encoded}"})

    def _verify(self, authenticate: bytes) -> bool:
        """Check an NTLMv2 type-3 message against the expected user and NT hash."""
        if self._challenge is None:
            return False
        challenge, self._challenge = self._challenge, None
        nt_response = _field(authenticate, 20)
        domain = _field(authenticate, 28).decode("utf-16-le")
        user = _field(authenticate, 36).decode("utf-16-le")
        if user.lower() != self._username.lower() or domain.upper() != FAKE_DOMAIN:
            return False
        if len(nt_response) <= 16:
            return False
        proof, blob = nt_response[:16], nt_response[16:]
        response_key = hmac.new(
            self._nt_hash, (user.upper() + domain).encode("utf-16-le"), hashlib.md5
        ).digest()
        expected = hmac.new(response_key, challenge + blob, hashlib.md5).digest()
        return hmac.compare_digest(proof, expected)


class _Raw(io.BytesIO):
    def __init__(self, page: Page) -> None:
        super().__init__(
            page.body.encode() if isinstance(page.body, str) else page.body
        )
        self._read_delay = page.read_delay
        self._gate = page.gate
        self._shut_down = False

    def read(self, size: int | None = -1) -> bytes:
        while self._gate is not None and not self._gate.wait(0.01):
            if self.closed or self._shut_down:
                raise OSError("The connection was closed.")
        if self._read_delay:
            time.sleep(self._read_delay)
        return super().read(size)

    def release_conn(self) -> None:
        pass

    def shutdown(self) -> None:
        self._shut_down = True


def _response(
    request: requests.PreparedRequest, page: Page, adapter: BaseAdapter
) -> requests.Response:
    response = requests.Response()
    response.status_code = page.status
    response.headers = CaseInsensitiveDict(page.headers)
    response.raw = _Raw(page)
    response.encoding = "utf-8"
    response.url = request.url or ""
    response.request = request
    response.connection = adapter  # type: ignore[assignment]
    return response


def _ntlm_token(header: str | bytes | None) -> bytes | None:
    if header is None:
        return None
    text = header.decode() if isinstance(header, bytes) else header
    scheme, _, value = text.partition(" ")
    if scheme.upper() not in ("NTLM", "NEGOTIATE") or not value:
        return None
    return base64.b64decode(value)


def _message_type(token: bytes | None) -> int | None:
    if token is None or len(token) < 12 or not token.startswith(_SIGNATURE):
        return None
    (message_type,) = struct.unpack_from("<I", token, 8)
    return int(message_type)


def _av_pair(av_id: int, value: bytes) -> bytes:
    return struct.pack("<HH", av_id, len(value)) + value


def _fields(length: int, offset: int) -> bytes:
    return struct.pack("<HHI", length, length, offset)


def _field(message: bytes, at: int) -> bytes:
    length, _, offset = struct.unpack_from("<HHI", message, at)
    return message[offset : offset + length]
