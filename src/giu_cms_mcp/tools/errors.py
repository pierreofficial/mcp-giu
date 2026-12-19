"""Turn CMS and parser failures into tool errors with stable codes.

The AI reads the error and tells the student what happened
(docs/engineering/design-system.md#errors). The message holds a code and a
fixed sentence: never a stack trace, a URL, a username or anything from the
CMS. Anything not mapped here is a crash, which the SDK reports without its text.
"""

import logging
from collections.abc import Iterator
from contextlib import contextmanager

import requests
from mcp.server.mcpserver.exceptions import ToolError

from giu_cms_mcp.cms.client import CmsAuthError
from giu_cms_mcp.cms.error_page import NotFound
from giu_cms_mcp.cms.rate_limiter import RateLimitedError
from giu_cms_mcp.parsers.errors import LayoutChanged

logger = logging.getLogger(__name__)


def tool_error(code: str, message: str) -> ToolError:
    """A tool error in the design system's form: the code, then a plain sentence."""
    return ToolError(f"**Error `{code}`:** {message}")


@contextmanager
def cms_errors(not_found: str) -> Iterator[None]:
    """Map failures inside the block to tool errors.

    `not_found` is the sentence for the CMS's error page, saying what wasn't found.
    """
    try:
        yield
    except CmsAuthError:
        raise tool_error(
            "auth_invalid",
            "The CMS rejected your university username or password, so the "
            "server stopped and won't try them again. Update the password and "
            "reconnect.",
        ) from None
    except NotFound:
        raise tool_error(NotFound.code, not_found) from None
    except LayoutChanged as error:
        logger.error("CMS layout changed: %s page", error.page)
        raise tool_error(
            LayoutChanged.code,
            "The CMS page changed and can't be read for now. The team has been "
            "alerted.",
        ) from None
    except RateLimitedError:
        raise tool_error(
            RateLimitedError.code,
            "Too many CMS requests in the last minute. Try again shortly.",
        ) from None
    except requests.RequestException:
        raise tool_error(
            "cms_unavailable",
            "The CMS didn't answer. Try again later.",
        ) from None
