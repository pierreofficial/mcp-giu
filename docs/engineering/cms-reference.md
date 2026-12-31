# CMS reference

What we know about `https://cms.giu-uni.de` and how the server talks to it. Source: an authenticated, read-only investigation on 2026-12-19. Background and the "no API" verdict: [D01](../tdr/D01-http-scraping-with-ntlm.md).

> **No real CMS HTML in this repository.** Selectors and structures below are described in words and in synthetic snippets. Test fixtures are hand-written with fake data ([testing](testing.md#fixtures)).

## Platform

| Property | Value |
|---|---|
| Stack | ASP.NET WebForms on IIS 10, server-rendered HTML |
| Auth | NTLM / Negotiate. Domain `GIUAS` (accounts show as `GIUAS\<username>`) |
| Session cookie | `ASP.NET_SessionId` |
| Login with NT hash | Works (verified) |
| Fresh login cost | About 2.3 s |
| JavaScript needed to read data | No |
| API | None (`/api`, `/swagger`, `/odata`, `/help`, `/cmis`, `/_vti_bin/cmis/rest`, `/mobile`, `/Services/` → 404; `*.asmx`, `?WSDL` → generic error page) |

## Authentication

- A `requests.Session()` with `HttpNtlmAuth(username, secret)` (password in the first investigation, NT hash in production) works. The client is `CmsClient` in `giu_cms_mcp.cms.client`.
- `GET /` → `302` → `/apps/student/HomePageStn.aspx` (200) on success.
- Wrong credentials → **401**. Never retry ([security](security.md#lockout-protection)).
- NTLM authenticates the connection, not the `ASP.NET_SessionId` cookie. A request without the cookie still gets the page (200) and a new cookie.
- **Session expiry shows as a 401 NTLM challenge, never as a 302 to a login page** (there is no login page). After 26 minutes idle, the next request got `401` (anonymous, on a new connection) → `401` (NTLM challenge) → `200`, with no new cookie. `requests-ntlm` answers the challenge from the stored NT hash, so expiry needs no extra handling. A 401 that remains after that handshake means the credentials were rejected: stop, never retry. Verified live on 2026-12-19.

## Error-page detection

Unknown or missing pages return **HTTP 200** with the site's generic error page. Status codes can't be trusted.

The same error page is served for a missing page and for a server-side failure (both verified live on 2026-12-19). Its structure:

- a heading `h4.mt-2` holding `div.text-danger` "An error has occurred" and a span "Please try to login again.";
- `div#lasterror2` holding the .NET exception: `Message:`, `Source:`, `StackTrace:` and `All:` lines.

The message differs by cause:

| Request | `#lasterror2` message |
|---|---|
| A missing page, for example `/apps/student/NoSuchPage.aspx` | `System.Web.HttpException`: "The file '…' does not exist." |
| A course page with an unknown course ID | `System.Web.HttpUnhandledException` (an inner `FormatException`); no "does not exist" text |

Rules for the CMS client:

1. After every 200 HTML response, check for the error page before parsing: both the "An error has occurred" text and the `#lasterror2` element (the text alone could appear in an announcement). `CmsClient.get` does this for every response, in `cms/error_page.py` ([T014](../tasks/T014-error-page-detection.md)).
2. If found, raise `NotFound` (error code `not_found`; the tool reports "not found"), not a parser error, whatever the message in `#lasterror2` ([T014](../tasks/T014-error-page-detection.md) Q1). The exception text is never kept in the error or the logs.
3. If the page is neither the error page nor has the expected structure, raise `LayoutChanged` (alert, see [operations](operations.md#parser-breakage)).
4. An expired session shows as a 401 NTLM challenge, which the client answers once from the NT hash ([authentication](#authentication)); there is no 302 to a login page. A 401 that remains after that handshake means the credentials were rejected: invalidate the entry and never retry.

## Pages

All student pages are under `/apps/student/`.

| Data | URL | Parser | Milestone |
|---|---|---|---|
| Home (sidebar courses, unseen content) | `HomePageStn.aspx` | `home` | M1 / M5 |
| All courses incl. previous seasons | `ViewAllCourseStn.aspx` | `all_courses` | M2 |
| Course page | `CourseViewStn.aspx?id={courseId}&sid={seasonId}` | `course_page` | M2 |
| Notification feed | `AllNotification.aspx` | `notifications` | M2 |
| Notification detail | `NotificationStn.aspx?id={notificationId}` | `notification` | M2 |
| Group chat | `Chat/StnGroupChat.aspx?id={courseId}&sid={seasonId}` | `chat` | M3 |
| Files | `/Uploads/{seasonId}/{courseId}/{weekId}/GIU_{courseId}_{seasonId}_{weekId}_{timestamp}.{ext}` | (download) | M4 |

### Course list (sidebar and `HomePageStn.aspx`)

Checked live on 2026-12-19 ([T012](../tasks/T012-list-courses-current.md)). The `home` parser reads the home page table; the sidebar is only a structure check. `list_courses` reads this table only when the [all-courses page](#all-courses-viewallcoursestnaspx) marks no season as current ([T159](../tasks/T159-one-course-list-page.md)).

- **Sidebar** (every page): `ul.vertical-nav-menu`, with one link per current course at `li > ul > li > a`, each holding an `<i>` icon. Link: `CourseViewStn.aspx?id={courseId}&sid={seasonId}`. The label is `(|CODE|)` followed by a short title, with no space after `|)` and no course ID, so it isn't used for names.
- **Home page table**: `table` whose ID ends with `GridViewcourses` (in full `ContentPlaceHolderright_ContentPlaceHoldercontent_GridViewcourses`). Header row of `th`: an unlabelled column with a "View" submit button (never used), **Name, Active, Season, ID, SeasonId**. One row per current course; the parser finds columns by header text.
- Name format: `(|CODE|) Name (courseId)`, for example `(|CSEN 401|) Example Course Name (2617)` (synthetic example). The code may lack a space.
- **Current season ID**: the SeasonId column of this table. Every row is in the current season, and the sidebar links' `sid` carry the same ID. The "Active" column of `ViewAllCourseStn.aspx` can't tell it (see below).
- A student with no current courses: no course links and no table, which is an empty list. Course links without the table, or no sidebar, is `layout_changed`.
- The home page also has the unseen-content tables `GridViewunseen` and `GridViewunseencontent`; see [Unseen content](#unseen-content-homepagestnaspx).

### Unseen content (`HomePageStn.aspx`)

Checked live on 2026-12-20 ([T047](../tasks/T047-unseen-content-parser.md)). `parsers.home.parse_unseen` reads it from the same home page GET.

| Element | Selector / shape |
|---|---|
| Card | `div.card` with header "Unviewed Course Content:", holding a `div.tab-content` with two tabs, "by Courses" (`a[href="#tab-animated-0"]`) and "By Content" (`a[href="#tab-animated-1"]`) |
| Counts per course | in `div#tab-animated-0`, a `table` whose ID ends with `GridViewunseen`. Header row of `th`: **CourseName, UnSeen_Content** |
| CourseName | `(\|CODE\|) Name (courseId)`, the same format as the course tables |
| UnSeen_Content | `{unseen} / {total}`. For two courses checked, `unseen` was the number of items with `data-seen="no"` on the course page and `total` the number of items on it |
| Latest unseen items | in `div#tab-animated-1`, a `table` whose ID ends with `GridViewunseencontent`, followed by the text "The Last 15 Unviewed Course Materials.". Header row of `th`: **Course, Content_Title, Type, Date, Teacher** |
| Content_Title | the course page's item title without its `{n} - ` prefix |
| Type | the course page's content type, for example `Lecture slides`, `Lab manual`, `Quiz` |
| Date | `M/D/YYYY h:mm:ss AM` with no zero padding, like the notification feed; no time zone |
| Teacher | a staff account name such as `first.last` |

- The counts table had one row per current course, in a different order from the courses table, and no row with 0 unseen was seen (every course had unseen content).
- The latest-items table had 15 rows while 94 items were unseen, newest first and not grouped by course. It holds only the last 15; the full list is on the course pages (`data-seen="no"`).
- Cells are plain text: no links, buttons or content IDs. An item is matched to its course page by course ID and title.
- The home page has no `senddata1`, `Goajax2`, PageMethods or signalr; reading it marks nothing seen. `senddata1` stays blocked ([allow-list](#allow-list)).
- Not seen live: a student with nothing unseen. ASP.NET leaves an empty GridView out, so the parser reads a missing table as no rows when its tab is there with no table in it, or when the student has no current courses. A missing tab while the student has courses, another table in the tab, latest items without the counts table, or unseen counts without the latest-items table, is `layout_changed`.

### All courses (`ViewAllCourseStn.aspx`)

Checked live on 2026-12-20 ([T016](../tasks/T016-all-courses-previous-seasons.md)). The `all_courses` parser reads every season; `list_courses` uses it for every `season`, and for `season="current"` lists the season marked **Current Season** ([T159](../tasks/T159-one-course-list-page.md)).

- One table per season, IDs ending `GridView1_{n}` (in full `ContentPlaceHolderright_ContentPlaceHoldercontent_r1_GridView1_{n}`), with columns: an unlabelled button column, **Name, Active, ID, SeasonId**. The seasons are not in date order (checked 2026-12-19). Name has the same `(|CODE|) Name (courseId)` format as the home page.
- Each table sits in its own `div.card`. The card header `div.dropdown-menu-header` holds `div.menu-header-title` with text `Season : {seasonId} , Title: {Winter|Spring} {YYYY}`, and a right-aligned `div.menu-header-title.text-right` that is empty except on the current season's card, where it reads **Current Season** (it matched the home page's SeasonId). Every row's SeasonId equals its card's season.
- **Active** is `Active` for every course the student didn't drop, in every season, and `Canceled` for a dropped course (no button). It doesn't mark the current season; the card's **Current Season** label does.
- Higher season IDs were later seasons in the checked account; `list_courses` lists seasons newest (highest ID) first.
- Not seen live: a season card with no rows, or a student with no seasons. The parser treats no tables with no sidebar course links as an empty list, and course links without any table as `layout_changed`.
- Previous-season course pages open directly with `CourseViewStn.aspx?id=&sid=`. **No postback is needed.**

### Course page (`CourseViewStn.aspx`)

Checked live on 2026-12-20 ([T017](../tasks/T017-course-page-parser.md)) over every course of one student, current and previous seasons: 34 pages, 409 weeks, 1658 items. The `course_page` parser reads it. A page is about 200 KB of HTML. The same URL serves previous seasons. A course the student dropped (`Canceled` on `ViewAllCourseStn.aspx`) returns the generic error page, which is `not_found`.

| Element | Selector / shape |
|---|---|
| Course label | label ending `LabelCourseName`: `(\|CODE\|) Name (courseId)`, the same format as the course tables; its ID equals the hidden course ID |
| Season title | label ending `LabelseasonName`, for example `Winter 2026` |
| Week count | label ending `Labeltotalweeks`, equal to the number of `div.weeksdata` on every page checked. `Labelposts` never matched the item count, and `Labelunseencontent` and `Labelstatus` are not used |
| Course announcements (rich HTML: headings, links, tables) | `#ContentPlaceHolderright_ContentPlaceHoldercontent_desc`, may be empty |
| Hidden course and season IDs | inputs `HiddenFieldcourseid`, `HiddenFieldseasonid` (ASP.NET may prefix the IDs; match by suffix). `HiddenFieldstaffid` and `HiddenFieldcomplaintid` are not used |
| Week container | `div.card.weeksdata` (one per week), newest week first. Its `data-id` is empty or not a number, so weeks have no usable ID |
| Week heading | the one `h2` in `div.card-header`, text `Week: YYYY-M-D` (no zero padding) |
| Week announcement / description | `<div><strong>Announcement</strong></div><p>…</p>` (the block is `display:none` when empty) and the same with "Description" |
| Week content | after a `<strong><span>Content</span></strong>` label, one `div.card > div.card-body` per item. A week without content has an empty `<strong>` and no cards |
| Content card | `div#content{contentId}` containing `<strong>{n} - {title}</strong> ({type})`, followed by a description div that may hold external links |
| File link | `a.contentbtn[data-contentid][data-seen][href]` "Download Content", the file URL under `/Uploads/`. `href` is empty for an item without a file |
| Video | `input.vodbutton.contentbtn[data-url][data-contentid]` "Watch Video". **Every card has one, with `data-url` equal to the download `href`.** It is shown only on video items, which hide the download link instead |
| Seen mark | `data-seen` `yes` or `no` on both buttons, also shown as `i.fa-eye` / `i.fa-eye-slash` |

- Content types seen: Lecture slides, Lecture notes, Tutorial notes, Lab manual, Supplementary notes, Exercise, Assignment (written `Assignment ` with a trailing space), Assignment solution, Quiz, Quiz solution, Exam, Exam solution, Project, VoD, Other.
- File types seen: PDF (most), ZIP, PPTX, DOCX, PPT, XLSX, PNG, RAR. Videos are files too: MP4, MKV and WMV under `/Uploads/`. **No Dacast IDs were found**; the `VoD` items play `/Uploads/` files.
- 19 items had neither a file nor a video. 20 items had external links (Google Docs, Drive and Forms, GitHub, SharePoint, Medium). External links are returned, never fetched.
- Content IDs are unique on a page. The CMS reuses content across courses, so an item's `/Uploads/` path can carry another course's or season's IDs; the parser doesn't check them.
- The announcements block is staff rich text (often pasted from Word or Google Docs: emphasis in inline `style`s, `<br>` line breaks, tables with `rowspan`/`colspan`, Arabic `dir="rtl"` paragraphs). It may be empty or hold only `&nbsp;` and `<br>`. `parsers.announcements.announcements_markdown` ([T018](../tasks/T018-announcements-to-markdown.md)) converts it to Markdown as-is and treats it as untrusted:
  - no HTML reaches the output; scripts, styles, forms, embeds and comments are dropped, and text is escaped (including characters that would start a heading, quote or list);
  - links keep only `http`, `https`, `mailto` and `tel` targets, made absolute against the course page (`/Uploads/…` becomes `https://cms.giu-uni.de/Uploads/…`); other links keep only their text, and an `iframe` becomes a bare link;
  - a table's first row is its header; a cell spanning rows is repeated in each row, and a cell's lines are joined with `; `. A one-cell (layout) table is rendered as its content;
  - a block with nothing visible converts to `_No announcements._`.
- The per-week "Announcement" block is kept as plain text by the course page parser (T017), not converted.

Synthetic shape (not real HTML):

```html
<div class="card mb-5 weeksdata" data-id="">
  <div class="card-header"><h2 class="text-big">Week: 2026-11-30</h2></div>
  <div class="p-3">
    <div style="display:none;"><div><strong>Announcement</strong></div><p></p></div>
    <div><div><strong>Description</strong></div><p>Week 9</p></div>
    <div>
      <strong><span>Content</span></strong>
      <div class="card mb-2"><div class="card-body">
        <div id="content1234"><strong>3 - Lab 5 manual</strong> (Lab manual)</div>
        <div>Fake description for a test fixture.</div>
        <div>
          <a class="btn contentbtn" data-contentid="1234" data-seen="no" download
             href="/Uploads/70/2617/9999/GIU_2617_70_9999_20261130120000.pdf">Download Content</a>
          <input type="button" value="Watch Video" class="btn vodbutton contentbtn" style="display:none;"
                 data-contentid="1234" data-seen="no"
                 data-url="/Uploads/70/2617/9999/GIU_2617_70_9999_20261130120000.pdf" />
        </div>
      </div></div>
    </div>
  </div>
</div>
```

### Notification feed (`AllNotification.aspx`)

Checked live (read-only, counts only) on 2026-12-20 for [T022](../tasks/T022-notifications-feed.md); parsed by `src/giu_cms_mcp/parsers/notifications.py`.

- One table, ID ending `grv_CourseContentCount` (classes `table table-hover table-striped table-bordered`), inside the usual page with the `ul.vertical-nav-menu` sidebar. All rows (about 30, covering about three weeks) are in the HTML; no paging needed.
- Rows are newest first, with notification IDs descending.
- Header row (`th` cells), found by text: an unlabelled button column, then **Title**, **Announcement** (the type: Content, Week, Announcement, ...), **Details**, **Date**, **username** (the poster), **Course** `(|CODE|) Name (courseId)`, **Season** (the seasonId) and **ID** (the notificationId). Every row has the same number of `td` cells.
- The button column holds an `input type=submit value=View`: a postback, never used (see the detail page below).
- **Date** is `M/D/YYYY h:mm:ss AM` (no zero padding of month, day or hour), in CMS local time with no time zone.
- **Details** is a one-line description, such as `Week: M/D/YYYY ... course: (|CODE|) ...` or `... course: '(|CODE|) Name (courseId)' ...`.
- An announcement edit appears only as "Update: Announcement" with type Announcement ([D10](../tdr/D10-on-demand-announcement-tracking.md)).

### Notification detail (`NotificationStn.aspx?id=`)

Checked live (read-only, counts only) on 2026-12-20 for [T023](../tasks/T023-notification-detail.md); parsed by `src/giu_cms_mcp/parsers/notification.py`.

- The feed's "View" button is a postback that simply 302-redirects here. **Use the direct GET; never post back.**
- A direct GET returns 200 HTML with no redirect: the usual page with the `ul.vertical-nav-menu` sidebar and one card of labelled fields. It has no `senddata1`, `Goajax2`, PageMethods or SignalR calls, so reading it marks nothing seen. The only `__doPostBack` is the page template's own.
- The fields are found by element ID suffix (the IDs start `ContentPlaceHolderright_ContentPlaceHoldercontent_`):

  | Suffix | Element | Holds |
  |---|---|---|
  | `HiddenFieldid` | hidden `input` | `value` = the notificationId |
  | `LabelTitle` | `span` | the Title, same as the feed's Title |
  | `LabelFlagged` | `span` | the Flag, `Normal` in every sample |
  | `LabelAnnoData` | `span` | the Summary, which is the feed's type (Content, Announcement, ...) |
  | `desc` | `div` | the Details, the feed's Details text (plain text in every sample) |

  `Label2`, `Label3`, `Labelannco` and `Label1` are the bold captions ("Title:", "Flagged :", "Summary:", "Details:"); `Labelstatus` is an empty status line.
- The page has no date, course or poster: those are only in the feed.
- An unknown ID returns the generic error page (HTTP 200 with `#lasterror2`, see [Error-page detection](#error-page-detection)), so it is `NotFound`.

### Group chat (`Chat/StnGroupChat.aspx`)

Checked live (read-only, structure only) on 2026-12-20 for [T024](../tasks/T024-chat-protocol-discovery.md). The only calls made were the page GET, `GetallPosts` and `getolderposts`. **Every chat the account could see (11 chats, current and previous season) was empty**, so the markup of a post was not seen; see the open items.

**Page.** `GET /apps/student/Chat/StnGroupChat.aspx?id={courseId}&sid={seasonId}`. It lives in the `Chat/` subfolder, so `/apps/student/*.aspx` does not cover it; it has its own allow-list entry ([T025](../tasks/T025-chat-allow-list-entries.md)).

- The sidebar of every page has one chat link per current course with the same `id`/`sid` as the course link (6 of 6 checked). There's also a list of all the student's chats, current and previous seasons, at `Chat/StnGroupChatlist.aspx`: one table with one `widget-heading` link per chat. The client doesn't need it, because the chat link is built from the course and season IDs.
- The page returns 200 HTML with no redirect: the usual layout, `LabelCourseName` (`(|CODE|) Name (courseId)`), an empty `#chatbody` (with a loading spinner) that the page's script fills, and a message box (`#postingtext`, `#Buttonaddpost`) that is never used.
- The page loads `/Scripts/jquery.signalR-2.4.3.js` and `/signalr/hubs`, and its script connects to the SignalR hub `groupChatHub` on load to send and receive live messages. A client only parses the HTML and never runs these scripts.
- Hidden inputs, found by **plain `id`** (only the `name` has the `ctl00$ctl00$ContentPlaceHolderright$ContentPlaceHoldercontent$` prefix):

  | `id` | Holds | Request field |
  |---|---|---|
  | `HiddenFieldcourseid` | course ID, equal to the URL `id` | `courseid` |
  | `HiddenFieldseasonid` | season ID, equal to the URL `sid` | `seasonid` |
  | `HiddenFieldgroupID` | opaque group token: 16 hex pairs joined by `-` (47 characters) | `group` |
  | `HiddenFieldstaffIdEncrypted` | opaque user token, same shape, different from the group token | `userencrypted` |
  | `HiddenFieldstaffid` | the student's numeric CMS user ID | `userid` |
  | `HiddenFieldparentID` | empty; only used to send a reply | (not used) |

  The tokens and the user ID come only from the page, so a client GETs the page before calling the PageMethods. They identify the student: **never log them**.

**PageMethods.** ASP.NET page methods on the same page, called by the page's own jQuery `$.ajax`:

- Request: `POST /apps/student/Chat/StnGroupChat.aspx/{Method}` with no query string, `Content-Type: application/json; charset=utf-8`, and a JSON object body. The values are the hidden inputs' strings.
- Response: 200, `Content-Type: application/json; charset=utf-8`, body `{"d": <string>}`. `<`, `>` and `'` inside `d` arrive JSON-escaped (`\u003c`, `\u003e`, `\u0027`), which any JSON parser decodes.

| Method | URL | Body | `d` |
|---|---|---|---|
| `GetallPosts` | `/apps/student/Chat/StnGroupChat.aspx/GetallPosts` | `{"courseid", "seasonid", "group", "userencrypted", "userid"}` | HTML: the newest posts inside one `div.chat-box-wrapper` |
| `getolderposts` | `/apps/student/Chat/StnGroupChat.aspx/getolderposts` | `{"id", "courseid", "seasonid", "group", "userencrypted", "userid"}`; `id` is the smallest post ID shown, a number | HTML with the next older posts, or the string `End` when there are none |
| `GetaPost` | `…/GetaPost` | `{"id", …same five}` | One post's HTML, for live updates and the reply dialog. **Not called, not allowed:** a client doesn't need it |
| `DeleteaPost` | `…/DeleteaPost` | `{"id", …same five}` | `Done` when deleted. **Blocked** |

- An **empty chat** is exactly `{"d":"<div class='chat-box-wrapper'></div>"}` (all 11 chats). `getolderposts` with `id` 0, which is what the page sends when no post is shown, returned `{"d":"End"}`.
- **Paging** (read from the page's script): the "View Old (40 Messages)" button finds the smallest `data-id` among the `.maincardchat` elements shown, calls `getolderposts` with it, and prepends the result above the posts already shown. It hides the button when `d` is `End`. Posts are numbered by an increasing integer ID. The page scrolls to the bottom after `GetallPosts`, so posts are probably oldest first, with 40 per call (inferred from the button text, not seen).
- **Post markup**, as far as the page's script relies on it (not seen live):
  - each post is an element with class `maincardchat` and `data-id="{postId}"`;
  - `#M{postId}` is the post's scroll anchor and `#C{postId}` holds its text;
  - `.Replybutton[data-id]` opens the reply dialog, and `.Deletebutton[data-id]` deletes (probably only on the student's own posts);
  - a deleted post's `#C{postId}` is replaced on screen by `<p>This message has been deleted</p>`;
  - messages are sent through SignalR with `>` and `<` already replaced by `&gt;` and `&lt;`, so post text is HTML-escaped;
  - a reply carries its parent post's ID.

  Where the sender name and time are, their formats, and how replies and deleted posts are rendered by the server are **unknown**.

Synthetic fixtures in `tests/fixtures/cms/chat/`:

- `page.html`: the chat page with its hidden inputs.
- `get_all_posts_empty.json` and `get_older_posts_end.json`: byte-for-byte the live shapes.
- `get_all_posts_normal.json`, `get_older_posts_normal.json` (IDs below the normal ones) and `get_all_posts_edge.json` (Arabic, long multi-line, escaped HTML, a link): these follow the script's contract above. The sender (`small.opacity-6` before `div.chat-box#C{id}`) and time (`small.opacity-6` after it, `M/D/YYYY h:mm:ss AM`) are **assumptions** borrowed from the page's theme and the notification feed. Check them live before relying on them ([T026](../tasks/T026-get-group-chat-tool.md)).
- `page_layout_changed.html` (the page without the group and user tokens) and `get_all_posts_layout_changed.json` (posts in another markup, no `.maincardchat`): what a changed layout looks like.

**Parser** (`parsers/chat.py`, [T026](../tasks/T026-get-group-chat-tool.md)). It is built on the assumed post markup, so it is strict: a changed layout raises `LayoutChanged` (page type `group_chat`), which alerts ([operations](operations.md#alerts)), instead of showing an empty or partial chat.

- The page: the five hidden inputs above, found by plain `id`. A missing or empty one is `layout_changed`; the error page is `not_found`. The tool also checks that the page's course and season IDs are the ones asked for.
- A PageMethod answer: `d` is `End` (no older posts) or HTML. Each `.maincardchat[data-id]` is a post: the text is `#C{postId}`, the sender the `small` just before it, the time the `small` just after it (`%m/%d/%Y %I:%M:%S %p`, time zone unknown). `<br>` is a line break and spaces collapse. A text of exactly `This message has been deleted` is a deleted post.
- HTML with no `.maincardchat` is an empty chat only if it is nothing or empty `div.chat-box-wrapper` elements. **Any other content (text or other elements) is `layout_changed`**, so a markup change can't pass as an empty chat. So is a post without its text, a sender or a time in the expected format, a body that isn't `{"d": <string>}`, and an "older" post whose ID is not below the one asked for.
- Replies are shown like any post: where a reply's parent is shown is not known.

### Files (`/Uploads/...`)

- Direct GET with the same NTLM session (verified `application/pdf`).
- The URL carries an upload timestamp, so a changed file has a new URL ([D06](../tdr/D06-shared-file-cache-access-rule.md)).
- Older uploads are named `GUC_{n}_{n}_{n}_{YYYY-MM-DDTHH_MM_SS}_{n}.{ext}`, and reused content keeps the path of the course and season it was first uploaded to.
- Plain GETs don't trigger the "seen" (`senddata1`) or rating (`Goajax2`) calls.

## PageMethods and scripts

| Name | Page | Effect | Status |
|---|---|---|---|
| `Goajax2` | `CourseViewStn.aspx` | Rates content | **Blocked** |
| `senddata1` | Course page click handlers | Marks content "seen" | **Blocked** |
| `GetallPosts` | Group chat | Reads recent posts | Allowed (POST) |
| `getolderposts` | Group chat | Reads older posts | Allowed (POST) |
| `GetaPost` | Group chat | Reads one post (live updates, reply dialog) | Not allowed (not needed) |
| `DeleteaPost` | Group chat | Deletes a post | **Blocked** |
| SignalR hub `groupChatHub` (`/signalr`) | Group chat | Live chat: sends, receives and deletes posts | **Blocked** |

The main JavaScript bundle contains only library code (jQuery, Google Maps, calendar, DataTables).

## Allowed and blocked requests

The authoritative list is [D08](../tdr/D08-read-only-request-allow-list.md). Summary:

| Allowed | Blocked |
|---|---|
| `GET /` (login check) | Any form postback (`__VIEWSTATE`, `__EVENTTARGET`) |
| `GET /apps/student/*.aspx` | `Goajax2`, `senddata1`, `DeleteaPost` |
| `GET /Uploads/...` | SignalR (`/signalr`, WebSocket) |
| `GET /apps/student/Chat/StnGroupChat.aspx` (chat page) | `GetaPost` and any other chat PageMethod |
| `POST /apps/student/Chat/StnGroupChat.aspx/GetallPosts` | Any other POST, any `PUT`/`PATCH`/`DELETE` |
| `POST /apps/student/Chat/StnGroupChat.aspx/getolderposts` | |
| | Any host other than `cms.giu-uni.de` |
| | "Report an Issue", complaints, chat posts, ratings |

The check is `check_request` in [`src/giu_cms_mcp/cms/allow_list.py`](../../src/giu_cms_mcp/cms/allow_list.py) ([T007](../tasks/T007-cms-request-allow-list.md)). How it matches:

- Only `https://cms.giu-uni.de` (port 443): no other scheme, host, port, or user info in the URL.
- `*` in `/apps/student/*.aspx` is one path segment of letters, digits and `_`. Subfolders such as `Chat/` are not covered and need their own exact entry.
- The group chat has three exact entries, no wildcards ([T025](../tasks/T025-chat-allow-list-entries.md)): `GET /apps/student/Chat/StnGroupChat.aspx` (the page) and `POST /apps/student/Chat/StnGroupChat.aspx/GetallPosts` and `/getolderposts` (the read PageMethods). These two POSTs are the only POSTs allowed. Any other path under `Chat/` (for example `StnGroupChatlist.aspx`, `GetaPost`, a trailing `/`) is blocked.
- A query string is allowed only on `/apps/student/*.aspx` and the chat page. `GET /`, `GET /Uploads/...` and the two chat POSTs have none. A GET has no body.
- Paths are matched without case, like IIS. Paths with `.` or `..` segments, empty segments, backslashes, control characters, or an encoded `/` or `\` are blocked.
- These are blocked before any allow rule is checked, so a wider rule added later can't let them through: `Goajax2`, `senddata1` and `DeleteaPost` anywhere in the decoded path or query; a `signalr` path segment; any query key starting with `__` and ASP.NET postback fields (`__VIEWSTATE`, `__EVENTTARGET`, `__EVENTARGUMENT`, `__EVENTVALIDATION`, `__CALLBACKID`, `__CALLBACKPARAM`) in the body; a body that is not text or bytes (a stream can't be inspected); an `Upgrade` or `Connection: upgrade` header; method-override headers (`X-HTTP-Method-Override`, `X-HTTP-Method`, `X-Method-Override`).
- A blocked request raises `BlockedRequestError`, whose message names only the method and the path (no query, no body).

## Student portal: allowed and blocked requests

The student portal (`portal.giu-uni.de`, M11) has its own gate, decided in [D16](../tdr/D16-portal-access.md) (decisions 4 and 5): `check_request` in [`src/giu_cms_mcp/portal/allow_list.py`](../../src/giu_cms_mcp/portal/allow_list.py) ([T089](../tasks/T089-portal-allow-list.md)). The portal client calls it on every request, redirect hop and NTLM leg.

| Allowed (GET only, exact paths) | Blocked |
|---|---|
| `/`, `/GIUb/Default.aspx`, `/GIUb/EXTStudent/Home.aspx` (session bootstrap, no query) | `BusReservation.aspx`, `GermanPlacementReservation.aspx` anywhere |
| `/GIUb/EXTStudent/GroupSchedule_m.aspx` | `AccountAccess.aspx`, anything under `/WWW/AdmissionApplication/` |
| `/GIUb/EXTStudent/ClassAttendance_ViewStudentAttendance_b.aspx` | `Integration/AssessmentIntegration.aspx` |
| `/GIUb/EXTStudent/CheckGrade_m.aspx`, `ViewExamSeat_m.aspx` | A query or body field naming a button or submit (`btnSubmit`, `Buttonremove`, `btnUpload`, `Commit`, `Register`, `Pay Now`, `Print`) |
| `/GIUb/EXTStudent/EvaluateStaff_m.aspx`, `EvaluateCourse_m.aspx` | Any postback (`__VIEWSTATE`, `__EVENTTARGET` and the other CMS postback fields), any `__` or `$` field, except the exact [read-only postbacks](#student-portal-read-only-postbacks) |
| `/GIUb/EXTStudent/Transcript_m.aspx`, `CheckGradePreviousSemester_m.aspx` (read before a postback, [T096](../tasks/T096-portal-postback-rule.md)) | |
| Service pages for [T095](../tasks/T095-get-portal-service-status.md), all under `/GIUb/EXTStudent/`: `ChangeGroupRequest_m.aspx`, `SummerLanguageCoursesRegistration_m.aspx`, `Electives/StudentElevtivesSelection.aspx`, `MajorDeclarationV2.aspx`, `UploadThesisTopicFile_m.aspx`, `Summer/Registration_m.aspx`, `ExamExcuseFinal.aspx`, `ExamExcuse_m.aspx`, `StudentRemarkingRequest.aspx` | Any multipart body or `multipart/*` content type |
| | `/WWW/SystemMessage.aspx` (the reason is read from the redirect's `Location`) and every other page |
| | Every method but GET (except the read-only postbacks); a GET with a body |
| | Any host other than `portal.giu-uni.de`, including `assessment.giu-uni.de` |

How it matches:

- Only `https://portal.giu-uni.de` (port 443), no user info in the URL.
- The **deny list is checked first** and wins over every allow rule, so a wider rule added later can't let it through. Page names are matched anywhere in the path and query after decoding until stable, without case. Button names are matched in query and body field names and values, decoded, lowercased and without spaces (so `Pay Now` is `paynow`); the broader tokens `submit`, `button` and `btn` are blocked too. They are not matched in the path, because allowed service pages are named `...Registration_m.aspx`. Method-override (`X-HTTP-Method-Override`, `X-HTTP-Method`, `X-Method-Override`), `Upgrade` and `Connection: upgrade` headers are blocked, as on the CMS.
- **Path normalisation:** percent-decode once, lowercase (IIS ignores case), drop one trailing `/`. A path with `..`, a `;` path parameter, a backslash, a control character, an empty or `.` segment, or a `%` left after decoding (a double-encoded character) is blocked.
- A query is allowed on the tool and service pages only, never on the three bootstrap pages.
- A blocked request raises `BlockedPortalRequestError` (a `BlockedRequestError` whose message is `Blocked portal request: METHOD /path`), increments the portal's blocked count, logs `portal_request_blocked` with the method and path only, and fires the `portal_request_blocked` alert ([operations](operations.md#alerts)). `check_request` records the block itself, so the client must not record it again.

## Student portal: client and session

`PortalClient` in [`src/giu_cms_mcp/portal/client.py`](../../src/giu_cms_mcp/portal/client.py) ([T088](../tasks/T088-portal-client.md)) reads the portal as the student. The session pool keeps one per student next to their CMS session, built from the same vault credentials; tools call `UserContext.portal_get(path)`.

| Page | Path | Notes |
|---|---|---|
| Entry | `/` | `302` to `/GIUb/Default.aspx` |
| Default | `/GIUb/Default.aspx` | `302` to the student home |
| Student home | `/GIUb/EXTStudent/Home.aspx` | `200`. The end of the bootstrap |
| Tool pages | `/GIUb/EXTStudent/*_m.aspx` and the others in the [allow-list](#student-portal-allowed-and-blocked-requests) | Read by the M11 tools |
| Service closed | `/WWW/SystemMessage.aspx?err=<reason>` | Only ever seen as a redirect target. Never opened |

Quirks:

- **NTLM with the NT hash works**, like the CMS: `HttpNtlmAuth` with the username and the vault's hash. Checked live on 2026-12-20 (`GET /` `302`, `Default.aspx` `302`, `Home.aspx` `200`; [T088](../tasks/T088-portal-client.md) Q5).
- **Bootstrap:** a new session sends `GET /` and follows its redirects to `Home.aspx` before the first page. A warm session goes straight to the page. A page request that lands back on `/` or `Default.aspx` means the session expired: the client bootstraps once more and asks again, then gives up with `portal_unavailable`.
- **`User-Agent`:** ASP.NET serves downlevel markup to unknown browsers, so every request sends one desktop Chrome string (`DEFAULT_PORTAL_USER_AGENT`, overridable with `PORTAL_USER_AGENT`), the same for every student.
- **Closed services:** a page that is closed redirects to `/WWW/SystemMessage.aspx?err=...`. The client reads the `err` reason from the `Location` header (decoded, whitespace collapsed, at most 200 characters), raises `PortalServiceClosed(path, reason)` and never follows the redirect. Tools report it as `service_closed` with the portal's words.
- **401:** never retried. The student gets `auth_invalid` ("The student portal refused your login, so the server won't try it again until you reconnect GIU MCP. Your CMS connection is not affected."). The 401 sets `users.portal_auth_failed_at` under the per-student login lock, so neither `web` nor the notifier sends a portal login for that student until they sign in again ([T122](../tasks/T122-password-stopped-alert.md); it replaced T088's one-hour in-memory pause). The vault entry is **not** invalidated, because the same hash may still work on the CMS. A student whose CMS login was refused sends nothing to the portal either.
- **Other failures:** any status other than `200` or a redirect, no answer, or more than 5 redirects raise `PortalUnavailableError` (`portal_unavailable`).
- **Every hop is checked:** the client runs the portal `check_request`, the portal kill switch and the CMS kill switch before each request, each redirect hop and each NTLM leg.
- **Logs:** `portal_request` (method, path, status, duration) for every request, `portal_request_failed` (error type only), `portal_auth_rejected`, `portal_service_closed`, `portal_session_restarted`, `portal_too_many_redirects`, `portal_user_refused` and `portal_login_blocked`, all with the path only: never a query string, the closed reason, a page body, a username or a hash.

## Student portal: read-only postbacks

Decided in [D16](../tdr/D16-portal-access.md) (decision 10, option C) and built in [T096](../tasks/T096-portal-postback-rule.md). The detail pages show their data only after a dropdown is chosen; the page posts itself back (`onchange` `__doPostBack`). The portal allow-list lets through only these exact postbacks, all under `/GIUb/EXTStudent/`:

| Page | Dropdown (`__EVENTTARGET`) | Only after | Tool |
|---|---|---|---|
| `CheckGrade_m.aspx` | `ctl00$ContentPlaceHolder1$smCrsLst` | a GET | [T097](../tasks/T097-get-course-grades.md) |
| `ClassAttendance_ViewStudentAttendance_b.aspx` | `DDL_Courses` | a GET | [T098](../tasks/T098-get-attendance-detail.md) |
| `Transcript_m.aspx` | `ctl00$ContentPlaceHolder1$stdYrLst` | a GET | [T099](../tasks/T099-get-transcript.md) |
| `CheckGradePreviousSemester_m.aspx` | `ctl00$ContentPlaceHolder1$ddl_season` | a GET | [T100](../tasks/T100-get-previous-semester-grades.md) |
| `CheckGradePreviousSemester_m.aspx` | `ctl00$ContentPlaceHolder1$smCrsLst` | the season postback on the same page | [T100](../tasks/T100-get-previous-semester-grades.md) |

**The body.** Exactly these fields, URL-encoded (`application/x-www-form-urlencoded`), no query string: `__EVENTTARGET` (the dropdown), an empty `__EVENTARGUMENT`, `__VIEWSTATE`, `__VIEWSTATEGENERATOR` and `__EVENTVALIDATION` as served on the page just read, and the dropdown with one of its `<option>` values. The pages also carry `__LASTFOCUS`, `__PREVIOUSPAGE` and other hidden fields (`H_AlertText`, `hdnStdAppSsnId`, `hdnFirstChecks`); they are never sent. The supervised check of 2026-12-21 found the portal accepts this minimal body on every page.

**The client** (`PortalClient.select(path, target, value)` and `select_steps(path, steps)` in [`portal/client.py`](../../src/giu_cms_mcp/portal/client.py); tools call `await ctx.portal_select(path, (target, value), ...)`):

- Reads the page with GET first, in the same session, and builds the body from that page only (`read_postback_form` in [`portal/forms.py`](../../src/giu_cms_mcp/portal/forms.py)). The chained course step reuses the page the season postback just returned, so it sends no GET; any other request in between (a GET, another page's postback) means the step is refused.
- **Page reuse** ([T143](../tasks/T143-wait-instead-of-refusing.md), tool calls only): on `CheckGrade_m.aspx` and `ClassAttendance_ViewStudentAttendance_b.aspx`, the form read with GET is kept in the student's own client for up to 60 seconds, and the next choices are posted from it without another GET. Every choice starts from the GET, never from another choice's answer. The answer is used only if the dropdown marks exactly the posted value as `selected`. Otherwise, or when the portal answers with an error or a redirect, the client reads the page again, posts once more, and stops reusing that page for the rest of the session's life (`portal_page_reuse_refused`). A new session, new credentials or no answer forget the page. The notifier doesn't reuse pages.
- `value` may be a function that picks one of the `Option(value, text)`s, so a tool can choose by the option's text.
- A value that is not one of the dropdown's options raises `PortalSelectionError` (`not_found`), and a disabled dropdown (`disabled` or class `aspNetDisabled`) raises `PortalSelectionLocked` (`service_closed`). Neither sends the POST.
- A pair that isn't listed, a query string, or the chained step without the step before it is refused before any request: counted, logged and alerted like any blocked request.
- The POST never follows a redirect: `SystemMessage.aspx` is `service_closed` with the portal's reason, a redirect to `/` or `Default.aspx` (session expired) marks the session for a new bootstrap and, like any other redirect or status, is `portal_unavailable` (logged as `portal_postback_redirected`). A 401 is handled like any portal 401.
- **Cost:** the POST is one request against the per-user limit and one slot of the global portal cap, like a GET. A selection costs two requests (GET and POST), or one on a reused page, the chained one three; a refused value or a locked dropdown costs only the GET.

**The gate** (`check_request(..., postback=grant)` in [`portal/allow_list.py`](../../src/giu_cms_mcp/portal/allow_list.py)): the client hands over a `PostbackGrant` built from the page it read (its path, the postback that produced it, its state values and its enabled dropdowns' option values), for the POST and its NTLM legs only. The deny list runs first and still wins: denied page names anywhere, a button or submit name in any field name or in any value other than the three state fields (their random base64 often contains `btn`), multipart, method-override and upgrade headers. Then the POST passes only if the pair is listed, the grant is for that page and step, the field set is exactly the one above, each field appears once, `__EVENTARGUMENT` is empty, the state fields equal the page's, and the value is one of that dropdown's enabled options. A grant on a GET, or any other method, is blocked. Without a grant every postback field is blocked, as before.

### Detail pages (structure only)

Seen in the supervised check of 2026-12-21 with the owner's account (one GET and one selection per page, minimal bodies, no `SystemMessage.aspx` redirect). Every page has `__EVENTTARGET`, `__EVENTARGUMENT`, `__LASTFOCUS` (not on the transcript), `__VIEWSTATE`, `__VIEWSTATEGENERATOR`, `__PREVIOUSPAGE` and `__EVENTVALIDATION`, and the form posts to `./<page>.aspx`. The synthetic copies are served by `FakePortal.serve_detail_pages()` in `tests/fake_portal.py`.

- **Course grades (`CheckGrade_m.aspx`).** Dropdown `select#ContentPlaceHolder1_smCrsLst` (name `ctl00$ContentPlaceHolder1$smCrsLst`): a placeholder with an empty value ("Choose a Course"), then one option per course with a 4-digit value and text shaped like `XXX-XXXXX.Course Name`. After the postback, `tr#ContentPlaceHolder1_nttTr` holds a `table` (`border=1`) whose first row is the header, as `td` cells with `strong` text: **Quiz/Assignment**, **Element Name**, **Grade**, **Prof./Lecturer/TA**. Only the header row was seen live, so the data rows are assumed to be four `td` cells. The midterm table `ContentPlaceHolder1_midDg` and `ContentPlaceHolder1_countLbl` are on the page before and after the postback.
- **Attendance per session (`ClassAttendance_ViewStudentAttendance_b.aspx`).** Dropdown `select#DDL_Courses` (name `DDL_Courses`): placeholder value `0` ("[Choose Course]"), then one option per course with a 6-digit value and text shaped like `Season YYYY - CODE NNN - Course Name`. The page has an extra hidden field `H_AlertText`. After the postback, `table#DG_StudentCourseAttendance` follows the warnings table (`DG_AbsenceReport`, still there): a header row of `td` cells **RowNumber**, **Attendance**, **SessionDsc** (`#E7E7FF` on `#4A3C8C`), then one row per session: a number, `Attended` or `Absent`, and a description shaped like `L01 - CODE 101 - Course Name L - 1XX P001 Practical @YYYY.MM.DD - Regular - Slot1 - 1h`. Read by `get_attendance_detail` ([T098](../tasks/T098-get-attendance-detail.md)) and parsed by [`parsers/attendance_detail.py`](../../src/giu_cms_mcp/parsers/attendance_detail.py): the selected `DDL_Courses` option must be the chosen course, columns are found by header text, and the session type and date come from the `Type @YYYY.MM.DD` part of `SessionDsc` (kept whole when it doesn't match). No table is no sessions only if the page says so ("no records", "no data" or "no sessions"); otherwise, like a missing column, an empty attendance cell or a row with a different number of cells, it is `layout_changed`. The page shows no total number of sessions, so the tool gives no absence percentage.
- **Transcript (`Transcript_m.aspx`).** Dropdown `select#ContentPlaceHolder1_stdYrLst` (name `ctl00$ContentPlaceHolder1$stdYrLst`): placeholder with an empty value ("Choose a study year"), then one option per study year with a 2-digit value and text `YYYY-YYYY`. Seen **disabled** (class `aspNetDisabled`) while the student had staff evaluations pending: `span#ContentPlaceHolder1_msgLbl` says "You have not evaluated the following staff members..." and names them. The page also has `choiceTbl`, `declareTR`, `lblAction`, `msgLbl2`, `Label1` and the hidden `hdnStdAppSsnId` and `hdnFirstChecks`. No postback was sent to the disabled dropdown, so **the result layout is unknown**: the fake portal's `table#ContentPlaceHolder1_transcriptGrid` (Course, Grade, Credit Hours) is a placeholder, and [T099](../tasks/T099-get-transcript.md) must check the real one live once the dropdown is enabled.
- **Previous-semester grades (`CheckGradePreviousSemester_m.aspx`).** Step 1: dropdown `select#ContentPlaceHolder1_ddl_season` (name `ctl00$ContentPlaceHolder1$ddl_season`): placeholder with an empty value ("Choose Season"), then one option per season with a 2-digit value and text like `Winter YYYY`. After it, the page shows `ContentPlaceHolder1_stdNmLbl`, `ContentPlaceHolder1_countLbl`, `ContentPlaceHolder1_midDg` and the course dropdown `ctl00$ContentPlaceHolder1$smCrsLst`. Step 2 (the course) was **not verified live**: both seasons tried had no courses. It is assumed to show the same grade table as `CheckGrade_m.aspx`, which is what the fake portal serves; [T100](../tasks/T100-get-previous-semester-grades.md) is built on that assumption and it is still to be checked live ([open items](#open-items)).

## Student portal: exam seats (`ViewExamSeat_m.aspx`)

`GET /GIUb/EXTStudent/ViewExamSeat_m.aspx`, read by `get_exam_seats` ([T092](../tasks/T092-get-exam-seats.md)) and parsed by [`parsers/exam_seats.py`](../../src/giu_cms_mcp/parsers/exam_seats.py). Checked live on 2026-12-21 with the owner's account (service open, no seats published yet):

- The page title is `span#lbl_title` "Exam Seat". The seats are `table#Table2` (`border=1`), nested in a cell of `table#Table1` inside `div#aci`.
- The first row is the header, as `td` cells: `Course Name - Season`, `Exam Day`, `Date`, `Start Time`, `End Time`, `Hall`, `Seat`, `Exam Type`. Each following row is one exam. The parser finds columns by header text, without case, and also accepts `Start` and `End`.
- **No seats published:** the table has only its header row. That is not an error; the tool says so and points to the CMS for the timetable.
- The format of the date and time cells has not been seen yet. The parser keeps the portal's text and adds an ISO date only when it is certain: an ISO or month-name date, or a numeric date whose day/month order the `Exam Day` weekday settles. Rows are sorted by that date and the start time; rows without one go last.
- No `Table2`, a missing or repeated header, or a row with a different number of cells is `layout_changed`. A closed service redirects to `SystemMessage.aspx` like every portal page (`service_closed`).

## Student portal: attendance warnings

`GET /GIUb/EXTStudent/ClassAttendance_ViewStudentAttendance_b.aspx` (title "GIU AS- Class Attendance"), read by `get_attendance_warnings` ([T091](../tasks/T091-get-attendance-warnings.md)). Seen live on 2026-12-20:

- The warnings are `table#DG_AbsenceReport`, nested in the page's layout tables. The page also has a course drop-down (`select#DDL_Courses`) for per-course attendance, which the tool doesn't use.
- The first row is the header, written as `td` cells, not `th`: `SettingsTitle`, `Code`, `Name`, `AbsenceLevel`. Each other row is one course with a warning, with four cells. `AbsenceLevel` is a single digit: 1 first warning, 2 second warning, 3 dropped from the course (more than 25% absence).
- `SettingsTitle` is the season's settings label, for example `Winter 2026 XXX-XX-Settings` (fake value). Every row seen had the same one.
- The parser (`parsers/attendance_warnings.py`) finds the columns by their header text. A header-only table means no warnings. A missing table also means no warnings if the page says "no warnings", "no records" or "no data"; otherwise it is `layout_changed`, as is a missing column, a row with a different number of cells, an empty code or a level that isn't a number.
- Open: the page with **no** warnings was never seen live (the account checked had warnings).

## Student portal: timetable (`GroupSchedule_m.aspx`)

`/GIUb/EXTStudent/GroupSchedule_m.aspx`, read by `get_my_schedule` ([T090](../tasks/T090-get-my-schedule.md)) and parsed by [`parsers/portal_schedule.py`](../../src/giu_cms_mcp/parsers/portal_schedule.py). Checked live on 2026-12-20.

- **One table, `id="Table1"`.** The first row is the header: an empty cell, then one cell per period (7) with the period's name and time in two `div`s ("First Period", `8:15-9:45`).
- **Day rows:** `ContentPlaceHolder1_rw{n}`, the day's name (Saturday to Thursday) and then one cell per period in header order. A day with no classes at all is `ContentPlaceHolder1_altR{n}`: the name and one cell spanning the periods that says "Free". A last row with an empty name (Friday) has no classes.
- **Class cells:** each class is a small table with one row of three cells: the course name, the room, and the group with the session type (Lecture, Lab or Tutorial) on its last line. A cell can hold more than one class.
- **Free cells:** an empty table plus `ContentPlaceHolder1_lblR{r}C{c}` saying "Free". Only free cells carry that label, so periods are read by their position in the row, not by label.
- A missing table or header, no day rows, an unknown day name, a day row with the wrong number of cells or a class row of another shape is `layout_changed`.

## Student portal: midterm results (`CheckGrade_m.aspx`)

`GET /GIUb/EXTStudent/CheckGrade_m.aspx`, read by `get_midterm_results` ([T093](../tasks/T093-get-midterm-results.md)) and parsed by `parse_midterm_results` in [`src/giu_cms_mcp/parsers/midterm_results.py`](../../src/giu_cms_mcp/parsers/midterm_results.py). Checked live, structure only, on 2026-12-21 with the service open:

- **Table `ContentPlaceHolder1_midDg`:** a header row of `td` cells (not `th`), **Course** and **Percentage**, then one row of two `td` cells per course. Columns are found by header text, not position.
- **Course:** the portal's full course label, parts joined by ` - `. Shown as is.
- **Percentage:** a decimal with no `%` sign (four decimals). Shown rounded to two decimals with a `%`. An empty cell means not published yet; anything else that isn't a number is `layout_changed`.
- **Course list `ContentPlaceHolder1_smCrsLst`** (a placeholder option, then the courses) and `ContentPlaceHolder1_countLbl`: the list's postback shows one course's detailed grades ([read-only postbacks](#student-portal-read-only-postbacks), [T097](../tasks/T097-get-course-grades.md)). It is not used here: the plain GET is enough.
- **Empty state (not seen live):** a table with only its header row, or no table on a page whose course list has no course, means no results are published yet. No table on any other page is `layout_changed`.
- **Closed:** the page redirects to the system message page like the other services, which is `service_closed`.

## Student portal: course grades (`CheckGrade_m.aspx` postback)

`get_course_grades` ([T097](../tasks/T097-get-course-grades.md)) GETs `CheckGrade_m.aspx`, matches its `course` argument to one option of `ContentPlaceHolder1_smCrsLst` and posts back that choice ([read-only postbacks](#student-portal-read-only-postbacks)); [`parsers/course_grades.py`](../../src/giu_cms_mcp/parsers/course_grades.py) reads the answer. The layout is the one in [detail pages](#detail-pages-structure-only); the fixtures are synthetic.

- **Course labels seen live (2026-12-23)** are shaped `GIU-Cairo.<faculty> - <program and semester> - <code> <course name>`, for example `GIU-Cairo.Informatics and Computer Science - Data Science 5th - ICS501 Software Project I`.
- **Matching** runs on the GET's options, before anything is posted, so an unknown or ambiguous course costs one request: the whole label, then the code (before the first `.`), then the name (after it), then part of the label. No match is `not_found`, several are `ambiguous`; both list the courses offered.
- **Grade table:** `tr#ContentPlaceHolder1_nttTr` > `table`, a header row with **Quiz/Assignment**, **Element Name**, **Grade**, **Prof./Lecturer/TA** (found by text, each exactly once), then one row per item. Every column is returned; the grade is kept as shown. **Seen live (2026-12-23):** Quiz/Assignment is filled only on the first row of a group and blank on the rows after it; an item that isn't graded yet shows the maximum alone (`/ 40`), and a grade is `35 / 40`. The notifier skips the rows not graded and carries the group's name down ([T141](../tasks/T141-clearer-telegram-messages.md)); the tool returns every row as shown. A header-only table means no grades published yet (not seen live).
- **Checks:** the answer's selected option must be the course posted. No grade row, a missing or repeated column, a row with another number of cells or an empty element name is `layout_changed`.

## Student portal: previous-semester grades (`CheckGradePreviousSemester_m.aspx` postbacks)

`get_previous_semester_grades` ([T100](../tasks/T100-get-previous-semester-grades.md)) GETs `CheckGradePreviousSemester_m.aspx`, matches its `season` argument to one option of `ctl00$ContentPlaceHolder1$ddl_season` and posts it back, then, when `course` is given, matches it to one option of the course list that answer shows and posts that back too ([read-only postbacks](#student-portal-read-only-postbacks)); [`parsers/previous_semester.py`](../../src/giu_cms_mcp/parsers/previous_semester.py) reads the answers. The fixtures are synthetic.

- **Matching** runs on the options of the page in hand, before its postback: an unknown or ambiguous season costs the GET, an unknown or ambiguous course the GET and the season postback. Seasons and courses match like `get_course_grades`'s courses; no match is `not_found`, several are `ambiguous`; both list the options.
- **After the season:** the season list must show the season posted as selected; the course list's options (after the empty-valued placeholder) are the season's courses, and `ContentPlaceHolder1_midDg`, when present, is read like [midterm results](#student-portal-midterm-results-checkgrade_maspx).
- **After the course:** the course list must show the course posted as selected; the grade table is read with `parsers/course_grades.py` ([course grades](#student-portal-course-grades-checkgrade_maspx-postback)). This step was **not verified live** (see [open items](#open-items)); anything else is `layout_changed`.

## Student portal: evaluations (`EvaluateStaff_m.aspx`, `EvaluateCourse_m.aspx`)

Seen live (read-only GETs) on 2026-12-21 while evaluations were open. `get_pending_evaluations` reads both ([T094](../tasks/T094-get-pending-evaluations.md)); the parser is [`parsers/portal_evaluations.py`](../../src/giu_cms_mcp/parsers/portal_evaluations.py) and the fixtures are synthetic, in `tests/fixtures/portal/evaluations/`.

- Each page has a title `span#lbl_title` ("Evaluate Staff", "Evaluate Course"), an empty `span#ContentPlaceHolder1_stdNmLbl` and `span#ContentPlaceHolder1_msgLbl`, and one dropdown inside `table#Table2`.
- Staff: `select#ContentPlaceHolder1_stfIdLst` (name `ctl00$ContentPlaceHolder1$stfIdLst`), labelled "Staff:". Course: `select#ContentPlaceHolder1_crsIdLst`, labelled "Current Course Names:".
- The first option is a placeholder with an empty value ("Choose Staff Member", "Choose Course"). Every other option is one staff member or course: a numeric value and the name as text. Staff options give the name only, not the course.
- With nothing pending the dropdown holds only the placeholder. A missing dropdown, a missing placeholder, or an option without a value or a name is `layout_changed`.
- Choosing an option posts the page back (`onchange` `__doPostBack`) to open the evaluation form. That postback is not on the [read-only postback](#student-portal-read-only-postbacks) list and the form's submit is blocked by the deny list, so the tool only reads the options.
- Outside the evaluation period the portal redirects to `SystemMessage.aspx`; the tool reports "not open now" with the portal's reason and doesn't cache that result.

## Student portal: transcript (`Transcript_m.aspx`)

Read by `get_transcript` ([T099](../tasks/T099-get-transcript.md)) with one GET and one `stdYrLst` selection ([read-only postbacks](#student-portal-read-only-postbacks)); parsed by [`parsers/transcript.py`](../../src/giu_cms_mcp/parsers/transcript.py). The dropdown is described under [detail pages](#detail-pages-structure-only).

- **Locked:** a disabled dropdown means staff evaluations are pending. Nothing is posted; the tool says the transcript unlocks once they are done and lists them ([evaluations](#student-portal-evaluations-evaluatestaff_maspx-evaluatecourse_maspx)).
- **Years:** the options other than the empty-value placeholder, each labelled `YYYY-YYYY`; another label is `layout_changed`. The default is the latest year.
- **Result (PLACEHOLDER, not seen live):** the chosen year selected in the dropdown, `table#ContentPlaceHolder1_transcriptGrid` with a header row **Course**, **Grade**, **Credit Hours** (found by text) and one row per course, and the GPA as `... GPA: <number>` in a `ContentPlaceHolder1_*` label (the fake portal's `ContentPlaceHolder1_gpaLbl`, "Cumulative GPA"). Anything else is `layout_changed` until the live re-check in the open items below.

## Politeness

- One reused session per student; no parallel logins for the same student.
- Per-user rate limit (30 requests per minute, burst 10) and a global cap of 5 requests per second for the whole server (`GIU_CMS_GLOBAL_RPS`, [T059](../tasks/T059-global-cms-cap.md)). The per-user limit is `RateLimiter` in `cms/rate_limiter.py` ([T010](../tasks/T010-per-user-rate-limiter.md)): a token bucket of 10 that refills at 30 per minute sets the burst, and a sliding 60-second window keeps any minute at 30. `SessionPool.get` checks it before each request; in a tool call, a request over the limit waits its turn, about 15 seconds in all per call, and one that can't be sent in that time raises `RateLimitedError` (error code `rate_limited`) without being sent ([T143](../tasks/T143-wait-instead-of-refusing.md), [operations](operations.md#rate-limits)). Outside a tool call, and in `sync` and `get_portal_service_status`, it is refused at once. One `SessionPool.get` counts as one request, including its NTLM handshake legs and redirect hops. Student portal requests use the same per-user allowance but count one request per hop, the session bootstrap included ([T088](../tasks/T088-portal-client.md)); NTLM legs don't count. The global cap is `GlobalRateLimiter` in the same module: a token bucket of 5 that refills at 5 per second, with a sliding one-second window so no second sends more than 5. `SessionPool` checks it after the per-user limit; a request of a tool call waits for a slot until 40 seconds after the call started (`CALL_MAX_CAP_WAIT_SECONDS`, [T158](../tasks/T158-wait-for-the-cms-cap.md)), any other request up to 2 seconds, and one that can't get a slot in time raises `RateLimitedError` without being sent. File downloads after a reply have an allowance of their own, 40 a minute per student, and only take global slots nobody is waiting for ([T163](../tasks/T163-load-course-on-open.md), [operations](operations.md#course-loading)). Portal requests pass a separate global cap (`GIU_PORTAL_GLOBAL_RPS`), one slot per hop, and always wait up to 2 seconds for a slot.
- Kill switch pauses all CMS traffic ([operations](operations.md#kill-switch)), and the portal too. The portal has its own switch as well, which pauses the portal only.
- `User-Agent`: an honest, fixed string identifying the service (decide the exact value in M1).

## Open items

| Item | Milestone |
|---|---|
| Markup of a group chat **post** (sender, time, text, replies, deleted posts): every chat seen live was empty ([T024](../tasks/T024-chat-protocol-discovery.md)). [T026](../tasks/T026-get-group-chat-tool.md) parses the assumed markup and reports any other markup as `layout_changed` (alerted). Check on a chat with posts and update the fixtures and parser if it differs | M3 |
| Markup of an **empty** notification feed (never seen live). The parser reads a header-only table as empty and a missing table as `layout_changed`; [T022](../tasks/T022-notifications-feed.md) | M2 |
| Rich (HTML) notification **Details** (only plain text seen live). `get_notification` converts the block like a course's announcements block in case it has markup; [T023](../tasks/T023-notification-detail.md) | M2 |
| Portal **evaluation** dropdowns are assumed to list only what is not yet evaluated, so a finished evaluation leaves the list. Not checked live, because that needs a submission. Check after an evaluation is done; [T094](../tasks/T094-get-pending-evaluations.md) | M11 |
| Portal **transcript result** layout: the study-year dropdown was disabled (staff evaluations pending), so no postback was sent and the result was never seen. The fake portal's `ContentPlaceHolder1_transcriptGrid` and GPA label are placeholders, and `get_transcript` parses that layout ([transcript](#student-portal-transcript-transcript_maspx)). Check it live once the dropdown is enabled (also whether the GPA is on every year's page) and update the fake and the parser; [T099](../tasks/T099-get-transcript.md) | M12 |
| Portal **previous-semester course step**: the seasons tried had no courses, so step 2 and its grade table were never seen. Assumed to match `CheckGrade_m.aspx`; [T100](../tasks/T100-get-previous-semester-grades.md) is built on that assumption (synthetic pages, no live check) and returns `layout_changed` otherwise. Check live with a season that has courses | M12 |
| Portal **course grade rows**: only the header of the grade table under `ContentPlaceHolder1_nttTr` was seen live. Rows are assumed to be four `td` cells; check live; [T097](../tasks/T097-get-course-grades.md) | M12 |
