"""The language of the web pages: English or Arabic
(docs/engineering/design-system.md#languages).

A page is shown in the first language that applies:

1. `?lang=en` or `?lang=ar` in the URL: the language switch on every page links
   there. The page then also sets the language cookie, so the choice persists.
2. The language cookie, from an earlier switch.
3. The browser's `Accept-Language` header.
4. English.

The cookie only holds `en` or `ar`; any other value, in the cookie or the URL, is
ignored. It is `HttpOnly`, `SameSite=Lax`, and `Secure` with the `__Host-` prefix
over HTTPS, like the other cookies of the pages.
"""

from collections.abc import Mapping

LANGUAGES = ("en", "ar")
"""The languages with a `strings/<lang>.json`, in the order the switch lists them."""
DEFAULT_LANGUAGE = "en"
LANGUAGE_PARAMETER = "lang"
LANGUAGE_COOKIE = "giu_lang"
LANGUAGE_COOKIE_MAX_AGE = 365 * 24 * 60 * 60

_MAX_HEADER_LENGTH = 1024
_MAX_RANGES = 32


def supported(value: str | None) -> str | None:
    """`value` if it is one of `LANGUAGES`, else `None`."""
    return value if value in LANGUAGES else None


def negotiate(accept_language: str | None) -> str:
    """The supported language the browser prefers, from its `Accept-Language`.

    Matches on the primary subtag (`ar-EG` is `ar`), by quality value, and in the
    header's order between equal values. `*` and unknown languages don't match.
    """
    ranges: list[tuple[float, int, str]] = []
    header = (accept_language or "")[:_MAX_HEADER_LENGTH]
    for position, item in enumerate(header.split(",")[:_MAX_RANGES]):
        tag, _, params = item.partition(";")
        language = tag.strip().split("-")[0].lower()
        if supported(language) is None:
            continue
        quality = 1.0
        for param in params.split(";"):
            name, _, value = param.partition("=")
            if name.strip().lower() == "q":
                try:
                    quality = float(value.strip())
                except ValueError:
                    quality = 0.0
        if 0 < quality <= 1:
            ranges.append((-quality, position, language))
    return min(ranges)[2] if ranges else DEFAULT_LANGUAGE


def choose(
    query: Mapping[str, str],
    cookies: Mapping[str, str],
    cookie_name: str,
    accept: str | None,
) -> tuple[str, bool]:
    """The page's language, and whether it came from the URL (and so is to be saved)."""
    chosen = supported(query.get(LANGUAGE_PARAMETER))
    if chosen is not None:
        return chosen, True
    saved = supported(cookies.get(cookie_name))
    if saved is not None:
        return saved, False
    return negotiate(accept), False


def plural_category(language: str, n: int) -> str:
    """The CLDR plural category of the whole number `n` in `language`.

    Arabic has six (zero, one, two, few, many, other); English two (one, other).
    """
    if language != "ar":
        return "one" if n == 1 else "other"
    if n in (0, 1, 2):
        return ("zero", "one", "two")[n]
    if 3 <= n % 100 <= 10:
        return "few"
    if 11 <= n % 100 <= 99:
        return "many"
    return "other"
