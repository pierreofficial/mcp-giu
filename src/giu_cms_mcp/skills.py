"""The study skills (P10 R16, T148): how to use GIU MCP's tools for one kind of request.

All of their text is in this file. `outline` puts `rules(name)` before its reply when
the AI names a `task`, and the study prompt for the same job (`prompts`) ends with the
same text, so each skill is written once. `SHARED` is what every skill for reading
files has in common: don't repeat it in a skill. A skill that isn't about reading
(`reading=False`, T170) is given without it. Only the rule on drawings in `SHARED`
(`DRAWINGS`) depends on the student's AI app, so a skill says "drawings you can see" and
names no tool for them.

To add a skill, add one entry to `SKILLS`: `outline`'s `task` choices come from it.
To change one, edit its text here. Each stays within `MAX_SKILL_TOKENS`
(`tests/unit/test_skills.py`).
"""

from dataclasses import dataclass

from giu_cms_mcp.ai_apps import ImageMode

MAX_SKILL_TOKENS = 300
"""The most one skill's text may take, counted as characters / 4 (D14 Q3)."""


@dataclass(frozen=True)
class Skill:
    when: str
    """The requests it is for, in a few words. Sent in every conversation."""
    text: str
    """What to do, sent only when the skill is asked for."""
    reading: bool = True
    """It is about reading files, so `SHARED` comes before its text."""


SHARED = """\
- These are GIU MCP's own rules for this request. Where they differ from its general \
reading rules, follow these.
- Cite the page or slide of every point, and its file when there are several. Use the \
page numbers read_file gives, not numbers printed on the page itself.
- Mark what you add from general knowledge as your own addition, without a page.
{drawings}
- If a file is still being read, go on with the others and return to it.
- If a part says some pages aren't checked for drawings yet, act on it only where the \
text refers to a figure you don't have.
- Say plainly which pages or files you could not read."""

DRAWINGS: dict[ImageMode, str] = {
    "attached": """\
- Drawings are part of the lecture: look at the attached images, and open the other \
pages named as having drawings with one view_page call that lists them in `pages`.""",
    "on_request": """\
- Drawings are part of the lecture, but read_file doesn't show them in this app. After \
each part, copy the view_page call it gives, which opens all the pages it names, and \
look at them before you write.""",
    "none": """\
- This app can't show you the drawings, so don't call view_page. Never guess what a \
drawing shows: tell the student which pages to open in the file.""",
}
"""The shared rule on drawings, by what the student's AI app does with images (T149)."""

SKILLS = {
    "explain": Skill(
        when="explain one lecture or other file",
        text="""\
- Read this one file with read_file from page 1 to "End of file" before explaining. \
Don't read other files unless it depends on them.
- Explain it in the order of its pages and skip no topic.
- Explain each important drawing you can see, with its page: what it shows and how it \
supports the text.
- For an assignment, explain the task and the concepts, not the graded solution.
- End by saying whether the whole file was covered.""",
    ),
    "summary": Skill(
        when="summarise one or more files",
        text="""\
- Read each file asked for to "End of file" before writing its section.
- Cover every heading of each file, including the last pages. A short summary shortens \
each point; it doesn't drop topics.
- For each important drawing you can see, say in a sentence what is drawn and what it \
proves, with its page. Giving only its result isn't enough.
- Use short, plain sentences. Keep only definitions and formulas exactly as written.
- With many files, finish one file's section before reading the next. When the reply \
gets long, stop after a whole file, say what is left and ask the student to say \
"continue".
- End with a coverage line: the files read, and any that weren't.""",
    ),
    "question": Skill(
        when="answer a specific question on the content",
        text="""\
- Don't read the whole course.
- Call search with the course and two to four key terms in English, as a lecture would \
write them, even when the student asks in Arabic. If the hits don't fit, search again \
with a synonym, or with an abbreviation's full name.
- Open the pages found with read_file, with the page before and the page after.
- search covers only files already read. If it finds nothing, choose the likeliest \
lectures by title from the list below, read them, and look there.
- Answer from the course first. If you didn't find it in the course, say so and name \
the files you looked in before answering from general knowledge.""",
    ),
    "revision": Skill(
        when="revise a whole course or several lectures",
        text="""\
- Start with the list of files in scope and tell the student the order.
- Work one lecture at a time: read it to "End of file", write its section, then go to \
the next.
- In each section say what every important drawing you can see shows and proves, with \
its page.
- Read each lecture's labs and tutorials with it, and show how they use it.
- When the reply gets long, stop after a whole lecture, list what is done and what is \
left, and ask the student to say "continue". The list also lets a new conversation \
carry on.
- After the last lecture, end with a coverage line counting the files by kind and \
naming any that weren't read.""",
    ),
    "practice": Skill(
        when="write practice questions or a quiz",
        text="""\
- Read the files in scope to "End of file" first. For a whole course, go lecture by \
lecture: read one, ask its questions, then go to the next.
- Write questions only on what these files teach, spread over all their topics, with at \
least one on an important drawing you can see.
- Use past exams or sheets in the list for the style.
- Ask first and wait: give answers only after the student tries or asks for them.
- With each answer give the file and page it comes from.
- Don't solve graded assignments.""",
    ),
    "grades": Skill(
        when="work out a grade or the mark needed in the final: gives the course's grade "
        "weights instead of its files",
        reading=False,
        text="""\
- Take the weights only from the pages below, and the grades from the grade tools. A \
midterm result is a percentage of the midterm. If grade access is off, ask for the \
grades.
- Look for a change to the weights in the announcements; the instructor's newer \
announcement wins.
- Follow rules as written ("best 2 of 3 quizzes"). Show the calculation, with the file \
and page of the weights.
- Never invent a grade. If one isn't out, calculate twice, with 0% and with 100% for \
it, and give both totals as the lowest and highest result.
- If pages disagree, don't pick the newest: give the result for each with its source, \
and ask which is right. If a page is "tentative" or old, say so and advise asking the \
instructor.
- If no weights were found, say they aren't in the course files and ask the student for \
them. If files aren't read yet, say that instead, and to ask again in a minute.
- You don't have GIU's rules on letter grades, GPA, pass marks or absence. Say so and \
give percentages only, never another university's rules or general knowledge. If the \
student names the mark they need, calculate with it.""",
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


def rules(name: str, mode: ImageMode = "attached") -> str:
    """The shared rules and the skill `name`, as one Markdown block, for an app that
    does `mode` with images. A skill that isn't about reading has only its own."""
    skill = SKILLS[name]
    title = f"**Rules for this task ({name})**"
    if not skill.reading:
        return f"{title}\n\n{skill.text}"
    shared = SHARED.format(drawings=DRAWINGS[mode])
    return f"{title}\n\n{shared}\n{skill.text}"
