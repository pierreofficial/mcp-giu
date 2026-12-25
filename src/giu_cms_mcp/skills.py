"""The study skills (P10 R16, T148): how to use GIU MCP's tools for one kind of request.

All of their text is in this file. `outline` puts `rules(name)` before its reply when
the AI names a `task`, and the study prompt for the same job (`prompts`) ends with the
same text, so each skill is written once. `SHARED` is what every skill has in common:
don't repeat it in a skill.

To add a skill, add one entry to `SKILLS`: `outline`'s `task` choices come from it.
To change one, edit its text here. Each stays within `MAX_SKILL_TOKENS`
(`tests/unit/test_skills.py`).
"""

from dataclasses import dataclass

MAX_SKILL_TOKENS = 300
"""The most one skill's text may take, counted as characters / 4 (D14 Q3)."""


@dataclass(frozen=True)
class Skill:
    when: str
    """The requests it is for, in a few words. Sent in every conversation."""
    text: str
    """What to do, sent only when the skill is asked for."""


SHARED = """\
- These are GIU MCP's own rules for this request. Where they differ from its general \
reading rules, follow these.
- The images attached to pages are part of the lecture: look at them and use them.
- Cite the page or slide of every point, and its file when there are several.
- If a file is still being read, go on with the others and return to it.
- If a part says some pages aren't checked for drawings yet, read that part again \
before finishing, or open the page you need with view_page.
- Say plainly which pages or files you could not read."""

SKILLS = {
    "explain": Skill(
        when="explain one lecture or other file",
        text="""\
- Read this one file with read_file from page 1 to "End of file" before explaining. \
Don't read other files unless it depends on them.
- Explain it in the order of its pages and skip no topic.
- Explain each important drawing with its page: what it shows and how it supports the \
text. Open with view_page any page named as having a drawing that wasn't attached.
- For an assignment, explain the task and the concepts, not the graded solution.
- End by saying whether the whole file was covered, and name any page that wasn't.""",
    ),
    "summary": Skill(
        when="summarise one or more files",
        text="""\
- Read each file asked for to "End of file" before writing its section.
- Cover every heading of each file, including the last pages. A short summary shortens \
each point; it doesn't drop topics.
- Keep definitions and formulas exactly as written.
- With many files, finish one file's section before reading the next. When the reply \
gets long, stop after a whole file, say what is left and ask the student to say \
"continue".
- End with a coverage line: the files read, and any file or page that wasn't.""",
    ),
    "question": Skill(
        when="answer a specific question on the content",
        text="""\
- Don't read the whole course.
- Call search with the course and the key terms in English, even when the student asks \
in Arabic: lecture text is mostly English. It matches exact words, so if nothing fits, \
try synonyms, the singular or plural, and the abbreviation.
- Open the pages found with read_file, with the page before and the page after.
- search covers only files already read. If it finds nothing, choose the likeliest \
lectures by title from the list below, read them, and look there.
- If the answer is in a drawing, open its page with view_page.
- Answer from the course first, with file and page. If you didn't find it in the \
course, say so and name the files you looked in before answering from general \
knowledge.""",
    ),
    "revision": Skill(
        when="revise a whole course or several lectures",
        text="""\
- Start with the list of files in scope and tell the student the order.
- Work one lecture at a time: read it to "End of file", write its section, then go to \
the next. Don't wait to read all files before writing.
- Read each lecture's labs and tutorials with it, and show how they use it.
- After each lecture show what is done and what is left.
- When the reply gets long, stop after a whole lecture and ask the student to say \
"continue", then carry on with the next one. The list of what is left also lets a new \
conversation carry on.
- After the last lecture, end with a coverage line counting the files by kind and \
naming any that weren't read.""",
    ),
    "practice": Skill(
        when="write practice questions or a quiz",
        text="""\
- Read the files in scope to "End of file" first. For a whole course, go lecture by \
lecture: read one, ask its questions, then go to the next.
- Write questions only on what these files teach, spread over all their topics, with at \
least one on an important drawing if there is one.
- Use past exams or sheets in the list for the style.
- Ask first and wait: give answers only after the student tries or asks for them.
- With each answer give the file and page it comes from.
- Don't solve graded assignments.""",
    ),
}

TASK_HELP = (
    "task: what the student wants: "
    + "; ".join(f"{name} ({skill.when})" for name, skill in SKILLS.items())
    + ". The reply then starts with the rules for it, which replace the general "
    "ones where they differ. Leave it out if none fits."
)
"""The last paragraph of `outline`'s description, sent in every conversation."""


def find(task: str | None) -> str | None:
    """The name of the skill `task` asks for, or `None` if there is no such skill."""
    name = (task or "").strip().lower()
    return name if name in SKILLS else None


def rules(name: str) -> str:
    """The shared rules and the skill `name`, as one Markdown block."""
    return f"**Rules for this task ({name})**\n\n{SHARED}\n{SKILLS[name].text}"
