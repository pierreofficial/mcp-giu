"""A fake student portal transport for tests (T088).

`FakePortal` is the fake CMS's NTLM server with the portal's pages: `GET /`
redirects through `/GIUb/Default.aspx` to the student home page. All values are
fake.
"""

from urllib.parse import urlsplit

from fake_cms import FAKE_USERNAME, FakeCms, Page, redirect

PORTAL_DEFAULT_PATH = "/GIUb/Default.aspx"
PORTAL_HOME_PATH = "/GIUb/EXTStudent/Home.aspx"
PORTAL_HOME_HTML = "<html><body><h1>Fake portal home</h1></body></html>"
SCHEDULE_PATH = "/GIUb/EXTStudent/GroupSchedule_m.aspx"
SCHEDULE_HTML = "<html><body><table id='fake-schedule'></table></body></html>"


class FakePortal(FakeCms):
    """Fake portal transport. Mount it through `PortalClient(transport=...)`."""

    def __init__(self, nt_hash: bytes, username: str = FAKE_USERNAME) -> None:
        super().__init__(nt_hash, username)
        self.pages = {
            "/": redirect(PORTAL_DEFAULT_PATH),
            PORTAL_DEFAULT_PATH: redirect(PORTAL_HOME_PATH),
            PORTAL_HOME_PATH: Page(body=PORTAL_HOME_HTML),
            SCHEDULE_PATH: Page(body=SCHEDULE_HTML),
        }

    def paths(self) -> list[str]:
        """The path of each request the client sent, without the NTLM handshake legs.

        The first leg of a login carries no NTLM message, like every request
        sent on an authenticated connection, so each request counts once.
        """
        return [
            urlsplit(request.url).path
            for request in self.requests
            if request.ntlm_message_type is None
        ]
