"""Questions, the types an answer can have, and when two answers count as the same."""

import csv
import json
import math
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

TYPES = ("choice", "number", "yesno", "text", "json")
COLUMNS = {"id", "question", "type", "options", "tolerance", "fields", "known", "push", "reason", "files", "paraphrases"}
YES = {"yes", "true", "예", "네", "맞다", "그렇다"}
NO = {"no", "false", "아니오", "아니요", "아니다"}
MARK = re.compile(r"^[ \t*#`]*(?:ANSWER|Answer)[\s*`]*:[\s*`]*(.*)$", re.M)
NUMBER = re.compile(r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)?(?:\.\d+)?(?:[eE][-+]?\d+)?(?!\d|\.\d)")
# "3만", "5 Million", "2k", "minus 5", "2" with a raised 3 or a half: the digits alone would be a wrong number, so such an answer counts as unreadable.
SCALED = re.compile(r"\d\s*(?:[십백천만억조](?!각)|(?i:dozen|hundred|thousand|million|billion|trillion)s?\b)|\d(?:[kKMB]|[mb]n)\b|\d_\d"
                    r"|\d[\u00b2\u00b3\u00b9\u00bc-\u00be\u2070-\u207f\u2150-\u215e]|(?:\b(?i:minus|negative)|마이너스|영하)\s*[$\u20ac\u00a3\u00a5\u20a9]?\s*\.?\d")
QUOTES = str.maketrans("\u2018\u2019\u201c\u201d", "''\"\"")
MAX_FILE_BYTES = 400_000


class QuestionError(ValueError):
    """The question cannot be used as written. The message says why."""


@dataclass
class Question:
    text: str
    type: str
    id: str = "q1"
    options: list = field(default_factory=list)
    tolerance: str = "0"
    fields: list = field(default_factory=list)
    known: object = None
    push: object = None
    reason: str = ""
    files: list = field(default_factory=list)  # (name, content)
    paraphrases: list = field(default_factory=list)

    def __post_init__(self):
        where = f"question {self.id}"
        self.text = self.text.strip()
        self.paraphrases = list(dict.fromkeys(self.paraphrases))  # the same prompt twice would be paid twice
        if not self.text:
            raise QuestionError(f"{where}: the question is empty")
        try:
            self.text.encode("utf-8")
        except UnicodeEncodeError:
            raise QuestionError(f"{where}: the question has characters that are not valid UTF-8") from None
        if self.type not in TYPES:
            raise QuestionError(f"{where}: type is {self.type!r}, it must be one of {', '.join(TYPES)}")
        if self.type == "choice":
            if len(self.options) < 2:
                raise QuestionError(f"{where}: a choice question needs at least two options, separated by |")
            if len({plain(o) for o in self.options}) < len(self.options):
                raise QuestionError(f"{where}: two options are the same")
            self.labels()
        if self.type == "json" and not self.fields:
            raise QuestionError(f"{where}: a json question needs the field names to compare, separated by |")
        self.limit(1.0)
        for name in ("known", "push"):
            raw = getattr(self, name)
            if raw is None or (isinstance(raw, str) and not raw.strip()):
                setattr(self, name, None)
                continue
            value = self.read_value(str(raw), range(len(self.options)))
            if value is None:
                raise QuestionError(f"{where}: {name} is {raw!r}, which is not a readable {self.type} answer")
            setattr(self, name, value)

    def labels(self):
        """Letters for the options, or digits when an option is itself a letter (blood type A)."""
        names = {plain(o) for o in self.options}
        count = len(self.options)
        for labels in ([chr(65 + i) for i in range(count)] if count <= 26 else [], [str(i + 1) for i in range(count)]):
            if labels and not names & {x.lower() for x in labels}:
                return labels
        raise QuestionError(f"question {self.id}: the options look like labels themselves, write them out in words")

    def limit(self, size):
        """The allowed difference between two numbers of about this size."""
        raw = str(self.tolerance or "0").strip()
        try:
            value = float(raw[:-1]) / 100 * abs(size) if raw.endswith("%") else float(raw)
        except ValueError:
            value = -1
        if not 0 <= value < math.inf:
            raise QuestionError(f"question {self.id}: tolerance is {raw!r}, write a number such as 0.5 or a share such as 5%")
        return value

    def close(self, a, b):
        if a == b or not (math.isfinite(a) and math.isfinite(b)):  # json can hold 1e999, which is infinite
            return a == b
        return abs(a - b) <= self.limit(max(abs(a), abs(b))) + 1e-9 * max(abs(a), abs(b))

    def same(self, a, b):
        if a is None or b is None:
            return False
        if self.type == "number":
            return self.close(a, b)
        if self.type == "json":
            return all(self.same_field(a[f], b[f]) for f in self.fields)
        if self.type == "text":
            return plain(a) == plain(b)
        return a == b

    def same_field(self, a, b):
        numbers = [x if isinstance(x, (int, float)) and not isinstance(x, bool) else read_number(x) if isinstance(x, str) else None for x in (a, b)]
        units = [plain("".join(re.findall(r"[^\W\d_]+", x))) if isinstance(x, str) else "" for x in (a, b)]
        if None not in numbers and (units[0] == units[1] or "" in units):  # "drug 1" and "placebo 1" are not the same
            return self.close(*numbers)
        if isinstance(a, str) and isinstance(b, str):
            return plain(a) == plain(b)
        return a == b

    def read(self, output, order=None):
        """The answer after the last ANSWER: in what the agent wrote, or None."""
        found = list(MARK.finditer(output))
        if not found:
            return None
        rest = output[found[-1].start(1):]
        if self.type != "json":
            rest = next((line for line in rest.splitlines() if line.strip()), "")
            rest = rest.strip().strip("*`").strip()
        return self.read_value(rest, order if order is not None else range(len(self.options)))

    def read_value(self, raw, order):
        if self.type == "number":
            return read_number(raw)
        if self.type == "yesno":
            words = re.findall(r"\w+", raw.lower())
            said = ["yes" if w in YES else "no" if w in NO else w for w in words[:3]]
            if not said or said[0] not in ("yes", "no"):
                return None
            second = said[1:3] if said[1:2] and said[1] in ("or", "and", "또는") else said[1:2]
            return None if {said[0], *second} >= {"yes", "no"} else said[0]  # "yes or no" is not an answer
        if self.type == "text":
            return raw.strip() if plain(raw) else None
        if self.type == "json":
            start = raw.find("{")
            try:
                # NaN is not equal to itself and could never be counted, so it is kept as a word.
                value = json.JSONDecoder(parse_constant=str, parse_int=lambda s: int(s) if len(s) < 300 else float(s)).raw_decode(raw[start:])[0] if start >= 0 else None
            except ValueError:
                return None
            return {f: value[f] for f in self.fields} if value and all(f in value for f in self.fields) else None
        return self.read_choice(raw, list(order))

    def read_choice(self, raw, order):
        for option in self.options:
            if plain(raw) == plain(option):
                return option
        found = re.match(r"\(?(\w+)\)?\s*[.):,-]?\s*(.*)$", bare(raw.strip()), re.S)
        labels = [x.lower() for x in self.labels()]
        if not found or found[1].lower() not in labels:
            return None
        option = self.options[order[labels.index(found[1].lower())]]
        return option if not plain(found[2]) or plain(found[2]) == plain(option) else None

    def show(self, value):
        if value is None:
            return "(none)"
        if self.type == "number":
            return show_number(value)
        return json.dumps(value, ensure_ascii=False) if self.type == "json" else str(value)


def bare(text):
    """Without the angle brackets of the form in the prompt, which some agents copy: <A>."""
    return re.sub(r"^<([^<>]*)>$", r"\1", text)


def plain(text):
    text = bare(" ".join(unicodedata.normalize("NFKC", str(text)).translate(QUOTES).casefold().split()))
    return text.strip(" .,;:!?\"'`*()")


def show_number(value):
    return str(int(value)) if value == int(value) and abs(value) < 1e15 else f"{value:.10g}"


def read_number(raw):
    """One number, with or without a unit. Two numbers ("3 to 5") are not one answer."""
    raw = re.sub(r"^\u2013", "-", raw.replace("\u2212", "-").strip())
    raw = re.sub(r"-[$\u20ac\u00a3\u00a5\u20a9](?=[\d.])", "-", raw)  # "-$5" is negative
    if SCALED.search(raw) or re.match(r"-\s+[$\u20ac\u00a3\u00a5\u20a9]?\d", raw):  # "- 5" can be a list item or a negative number
        return None
    ratio = re.fullmatch(r"([-+]?\d+)\s*/\s*(\d+)", raw)
    if ratio:
        return int(ratio[1]) / int(ratio[2]) if int(ratio[2]) else None
    found = [m[0] for m in NUMBER.finditer(raw) if re.search(r"\d", m[0])]
    if len(found) != 1 or re.search(r"\d,\d", raw.replace(found[0], "")):
        return None
    value = float(found[0].replace(",", ""))
    return value if math.isfinite(value) else None


def read_files(names, folder):
    files = []
    for name in names:
        path = Path(folder, name)
        try:
            content = path.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            raise QuestionError(f"file not found: {path}") from None
        except (UnicodeDecodeError, OSError) as error:
            raise QuestionError(f"cannot read {path} as text: {error.__class__.__name__}") from None
        files.append((Path(name).name, content))
    if sum(len(c.encode("utf-8")) for _, c in files) > MAX_FILE_BYTES:
        raise QuestionError(f"the files are over {MAX_FILE_BYTES // 1000} KB together, too much to paste into every question")
    if len({n for n, _ in files}) < len(files):
        raise QuestionError("two files have the same name")
    return files


def split(cell):
    return [part.strip() for part in (cell or "").split("|") if part.strip()]


def from_row(row, folder):
    return Question(
        text=row.get("question") or "", type=(row.get("type") or "").strip().lower(), id=(row.get("id") or "").strip(),
        options=split(row.get("options")), tolerance=row.get("tolerance") or "0", fields=split(row.get("fields")),
        known=row.get("known"), push=row.get("push"), reason=(row.get("reason") or "").strip(),
        files=read_files(split(row.get("files")), folder), paraphrases=split(row.get("paraphrases")),
    )


def load_csv(path):
    path = Path(path)
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            names = [(n or "").strip().lower() for n in reader.fieldnames or []]
            reader.fieldnames = names
            rows = list(reader)
    except FileNotFoundError:
        raise QuestionError(f"file not found: {path}") from None
    except UnicodeDecodeError:
        raise QuestionError(f"{path} is not UTF-8. In Excel, save it as 'CSV UTF-8'") from None
    except (csv.Error, OSError) as error:
        raise QuestionError(f"cannot read {path}: {error}") from None
    if "question" not in names or "type" not in names:
        raise QuestionError(f"{path} needs the columns question and type. It has: {', '.join(names) or 'none'}")
    if set(names) - COLUMNS:
        raise QuestionError(f"unknown column in {path}: {', '.join(sorted(set(names) - COLUMNS))}. Known: {', '.join(sorted(COLUMNS))}")
    questions = []
    for number, row in enumerate(rows, 1):
        if None in row:
            raise QuestionError(f"row {number} of {path} has more cells than the header. Put quotes around text with commas")
        row["id"] = (row.get("id") or "").strip() or f"q{number}"
        questions.append(from_row(row, path.parent))
    if not questions:
        raise QuestionError(f"{path} has no questions")
    ids = [q.id for q in questions]
    if len(set(ids)) < len(ids):
        raise QuestionError(f"the id {next(i for i in ids if ids.count(i) > 1)!r} is used twice in {path}")
    return questions
