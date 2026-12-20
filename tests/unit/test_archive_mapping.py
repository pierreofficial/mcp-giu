"""`archive-map.yaml` parsing and folder lookup, on a synthetic folder tree (T076)."""

from pathlib import Path

import pytest

from giu_cms_mcp.archive.mapping import (
    ARCHIVE_MAP_FILENAME,
    SEMESTER_UNKNOWN,
    ArchiveMap,
    ArchiveMapError,
    FolderMapping,
    load_archive_map,
    parse_archive_map,
    semester_label,
    top_level_folder,
)

MAP = """\
CSEN 401 Exams:
  course: CSEN 401
  kind: exam
  semester: Spring 2025
CSEN 401 Quizzes:
  course: CSEN 401
  kind: quiz
CSEN 702 Notes:
  course: CSEN 702
  kind: notes
  semester: 2024
Semester 6:
  course: DMET 502
  kind: course_material
  semester: Winter 2024
Bachelor Thesis:
  kind: thesis
Internship:
  kind: internship
  semester: Summer 2025
"""

# Generated placeholder files; no real exams.
TREE = [
    "CSEN 401 Exams/2025/midterm.pdf",
    "CSEN 401 Exams/final.pdf",
    "CSEN 401 Quizzes/quiz-1.pdf",
    "CSEN 702 Notes/week-5.docx",
    "Semester 6/lecture-1.pptx",
    "Bachelor Thesis/structure.pdf",
    "Internship/report.docx",
    "Random Stuff/unknown.pdf",
    "Random Stuff/more/other.txt",
    "loose-file.pdf",
]


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    root = tmp_path / "archive"
    for rel_path in TREE:
        path = root / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic " + rel_path.encode())
    (root / ARCHIVE_MAP_FILENAME).write_text(MAP, encoding="utf-8")
    return root


def _walk(folder: Path) -> list[str]:
    return [p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()]


def test_a_synthetic_tree_gets_courses_kinds_and_semesters(folder: Path) -> None:
    result = load_archive_map(folder).map_paths(_walk(folder))

    labels = {
        m.rel_path: (m.mapping.course_code, m.mapping.kind, m.mapping.semester)
        for m in result.mapped
    }
    assert labels == {
        "CSEN 401 Exams/2025/midterm.pdf": ("CSEN 401", "exam", "Spring 2025"),
        "CSEN 401 Exams/final.pdf": ("CSEN 401", "exam", "Spring 2025"),
        "CSEN 401 Quizzes/quiz-1.pdf": ("CSEN 401", "quiz", None),
        "CSEN 702 Notes/week-5.docx": ("CSEN 702", "notes", "2024"),
        "Semester 6/lecture-1.pptx": ("DMET 502", "course_material", "Winter 2024"),
        "Bachelor Thesis/structure.pdf": (None, "thesis", None),
        "Internship/report.docx": (None, "internship", "Summer 2025"),
    }
    assert semester_label(None) == SEMESTER_UNKNOWN == "semester unknown"
    assert semester_label("Spring 2025") == "Spring 2025"


def test_thesis_and_internship_get_their_own_category_without_a_course(
    folder: Path,
) -> None:
    archive_map = load_archive_map(folder)

    assert archive_map.lookup("Bachelor Thesis/structure.pdf") == FolderMapping(
        folder="Bachelor Thesis", kind="thesis", course_code=None, semester=None
    )
    assert archive_map.lookup("Internship/report.docx") == FolderMapping(
        folder="Internship", kind="internship", course_code=None, semester="Summer 2025"
    )
    for problem_map, field in [
        ("Thesis:\n  kind: thesis\n  course: CSEN 401\n", "thesis material has no"),
        ("Intern:\n  kind: internship\n  course: CSEN 401\n", "internship material"),
        ("Exams:\n  kind: exam\n", "'course' is missing"),
    ]:
        with pytest.raises(ArchiveMapError, match=field):
            parse_archive_map(problem_map)


def test_unmapped_entries_are_skipped_and_listed_in_the_report(folder: Path) -> None:
    archive_map = load_archive_map(folder)
    result = archive_map.map_paths(_walk(folder))

    assert result.unmapped == (
        "Random Stuff/more/other.txt",
        "Random Stuff/unknown.pdf",
        "loose-file.pdf",
    )
    assert result.unmapped_folders == ("", "Random Stuff")
    assert archive_map.lookup("Random Stuff/unknown.pdf") is None
    assert archive_map.lookup("loose-file.pdf") is None
    assert ARCHIVE_MAP_FILENAME not in result.unmapped
    assert result.report_lines() == [
        "Unmapped files (folder not in archive-map.yaml, skipped): 3",
        "  Random Stuff/more/other.txt",
        "  Random Stuff/unknown.pdf",
        "  loose-file.pdf",
    ]
    # Nothing is guessed from names: a near match is another folder.
    for near_match in ["csen 401 exams/a.pdf", "CSEN401 Exams/a.pdf", "CSEN 401/a.pdf"]:
        assert archive_map.lookup(near_match) is None


def test_map_entries_with_no_files_are_reported() -> None:
    archive_map = parse_archive_map(MAP)
    result = archive_map.map_paths(["CSEN 401 Exams/final.pdf"])

    assert result.unused_folders == (
        "Bachelor Thesis",
        "CSEN 401 Quizzes",
        "CSEN 702 Notes",
        "Internship",
        "Semester 6",
    )
    assert result.report_lines()[-6:] == [
        "Folders in archive-map.yaml with no files: 5",
        "  Bachelor Thesis",
        "  CSEN 401 Quizzes",
        "  CSEN 702 Notes",
        "  Internship",
        "  Semester 6",
    ]


def test_every_bad_entry_is_named_in_one_error() -> None:
    text = """\
Good:
  course: CSEN 401
  kind: exam
Typo Kind:
  course: CSEN 401
  kind: exams
Typo Field:
  course: CSEN 401
  kind: quiz
  semster: Spring 2025
No Kind:
  course: CSEN 401
Bad Semester:
  course: CSEN 401
  kind: notes
  semester: [Spring, 2025]
Not A Mapping: CSEN 401
2025:
  course: CSEN 401
  kind: exam
"""
    with pytest.raises(ArchiveMapError) as caught:
        parse_archive_map(text)

    problems = caught.value.problems
    assert problems == (
        (
            "folder 'Typo Kind': unknown kind 'exams'; one of exam, quiz, notes, "
            "course_material, thesis, internship"
        ),
        "folder 'Typo Field': unknown field 'semster'; allowed: course, kind, semester",
        (
            "folder 'No Kind': 'kind' is missing; one of exam, quiz, notes, "
            "course_material, thesis, internship"
        ),
        (
            "folder 'Bad Semester': 'semester' must be text, for example 'Spring 2025', "
            "or left out"
        ),
        (
            "folder 'Not A Mapping': must have 'kind' and, except for thesis and "
            "internship, 'course'"
        ),
        "folder 2025: the folder name must be text; put it in quotes",
    )
    assert str(caught.value).startswith("archive-map.yaml is not valid:\n- ")


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "it maps no folders"),
        ("{}", "it maps no folders"),
        ("- CSEN 401\n", "must map folder names"),
        ("Exams: [unclosed\n", "not valid YAML"),
        ("A:\n  kind: thesis\nA:\n  kind: internship\n", "'A' is given twice"),
        ("A/B:\n  kind: thesis\n", "folder 'A/B': must be the name of one top-level"),
        ("A:\n  kind: exam\n  course: '  '\n", "'course' must be a course code"),
        ("A:\n  kind: [thesis]\n", r"folder 'A': unknown kind \['thesis'\]"),
        ("A: !!python/object:os.system\n  kind: thesis\n", "not valid YAML"),
    ],
)
def test_invalid_files_are_rejected(text: str, message: str) -> None:
    with pytest.raises(ArchiveMapError, match=message):
        parse_archive_map(text)


def test_anchors_and_merge_keys_work_without_counting_as_duplicates() -> None:
    archive_map = parse_archive_map(
        "A: &exam\n  course: CSEN 401\n  kind: exam\n"
        "B:\n  <<: *exam\n  kind: quiz\n  semester: Spring 2025\n"
    )

    assert archive_map.folders["B"] == FolderMapping(
        folder="B", kind="quiz", course_code="CSEN 401", semester="Spring 2025"
    )


def test_a_missing_mapping_file_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ArchiveMapError, match="there is no archive-map.yaml"):
        load_archive_map(tmp_path)


@pytest.mark.parametrize(
    "rel_path", ["", "/abs/a.pdf", "a//b.pdf", "../a.pdf", "a/./b"]
)
def test_paths_outside_the_folder_are_refused(rel_path: str) -> None:
    with pytest.raises(ValueError, match="Not a relative path"):
        top_level_folder(rel_path)
    with pytest.raises(ValueError):
        ArchiveMap({}).lookup(rel_path)
