"""Indian vehicle registration numbers: cleaning OCR output, combining reads, and matching a target.

Pure Python (no OpenCV, no model), so it is tested on its own and used by both the worker and the API.

Formats recognised (spaces, dots and dashes are ignored):
  standard  SS NN XXX NNNN   state code, 1-2 digit district, 0-3 series letters, 4 digits
            e.g. DL 8C AF 1234 -> DL8CAF1234, KL 49 8262 -> KL498262, KA 01 A 1234
  Bharat    YY BH NNNN XX    e.g. 22 BH 1234 AA

OCR confuses some letters and digits (O/0, I/1, S/5, B/8, G/6, Z/2...). Where the format says a
character must be a digit (or a letter), a confusable character is changed and the change is
counted. A read is never silently turned into something else: the raw OCR text is kept, and every
correction is reported. Matching against a target registration keeps exact, close and partial
results apart, and only an exact match of a cleanly read plate is called "exact".
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field

STATE_CODES = frozenset(
    "AN AP AR AS BR CG CH CT DD DL DN GA GJ HP HR JH JK KA KL LA LD MH ML MN MP MZ NL OD OR PB PY RJ SK TG TN TR TS UK UA UP WB".split()
)

# What a character probably is when the format needs the other kind.
TO_DIGIT = {"O": "0", "D": "0", "Q": "0", "U": "0", "I": "1", "L": "1", "J": "1", "Z": "2", "S": "5", "B": "8", "G": "6", "A": "4", "T": "7"}
TO_LETTER = {"0": "O", "1": "I", "2": "Z", "5": "S", "8": "B", "6": "G", "4": "A", "7": "T"}
# Pairs OCR commonly mixes up, in either direction; a difference here counts as half a character.
CONFUSABLE = frozenset(
    frozenset(p) for p in ["O0", "D0", "Q0", "OD", "OQ", "I1", "L1", "J1", "IL", "Z2", "S5", "B8", "G6", "A4", "T7", "MN", "VY", "UV", "KX", "EF", "CG", "PR", "HN"]
)

_NON_ALNUM = re.compile(r"[^A-Z0-9]")


def clean(text: str) -> str:
    """Upper case, letters and digits only."""
    return _NON_ALNUM.sub("", (text or "").upper())


@dataclass(frozen=True)
class Plate:
    """A registration number recovered from OCR text."""

    text: str  # normalised, e.g. DL8CAF1234
    raw: str  # what the OCR returned
    corrections: int  # characters changed to fit the format
    format: str  # standard | bharat

    @property
    def display(self) -> str:
        return display(self.text)


def display(text: str) -> str:
    """DL8CAF1234 -> DL 8 CAF 1234, for people to read."""
    m = re.fullmatch(r"([A-Z]{2})(\d{1,2})([A-Z]{0,3})(\d{4})", text)
    if m:
        return " ".join(g for g in m.groups() if g)
    m = re.fullmatch(r"(\d{2})(BH)(\d{4})([A-Z]{1,2})", text)
    return " ".join(m.groups()) if m else text


def _fit(chunk: str, kinds: str) -> tuple[str, int] | None:
    """Make `chunk` fit a pattern of 'L' (letter) and 'D' (digit); returns the text and the number of changes."""
    out, changes = [], 0
    for ch, kind in zip(chunk, kinds, strict=True):
        if kind == "D":
            if ch.isdigit():
                out.append(ch)
            elif ch in TO_DIGIT:
                out.append(TO_DIGIT[ch])
                changes += 1
            else:
                return None
        elif ch.isalpha():
            out.append(ch)
        elif ch in TO_LETTER:
            out.append(TO_LETTER[ch])
            changes += 1
        else:
            return None
    return "".join(out), changes


def _patterns(n: int) -> list[tuple[str, str]]:
    found = []
    for district in (1, 2):
        series = n - 2 - district - 4
        if 0 <= series <= 3:
            found.append(("standard", "LL" + "D" * district + "L" * series + "DDDD"))
    if n in (9, 10):
        found.append(("bharat", "DDLL" + "DDDD" + "L" * (n - 8)))
    return found


def parse(raw: str, max_corrections: int = 2) -> Plate | None:
    """The most plausible Indian registration number inside an OCR string, or None.

    Looks at every substring of plausible length (OCR often adds 'IND', a dealer name or a
    neighbouring sign), keeps those that fit a format with a valid state code and at most
    `max_corrections` changed characters, and prefers fewer changes, then longer numbers.
    """
    text = clean(raw)
    variants = {text, text.replace("IND", "")}
    best: tuple[tuple[int, int, int], Plate] | None = None
    for variant in variants:
        for n in range(7, 11):
            for start in range(0, len(variant) - n + 1):
                chunk = variant[start : start + n]
                for name, kinds in _patterns(n):
                    fitted = _fit(chunk, kinds)
                    if not fitted:
                        continue
                    value, changes = fitted
                    if changes > max_corrections:
                        continue
                    if name == "standard" and value[:2] not in STATE_CODES:
                        continue
                    if name == "bharat" and value[2:4] != "BH":
                        continue
                    # Fewer corrections first, then the longer reading, then the earlier one.
                    rank = (changes, -n, start)
                    if best is None or rank < best[0]:
                        best = (rank, Plate(value, raw, changes, name))
    return best[1] if best else None


@dataclass
class Read:
    """One OCR read of a plate, in one frame."""

    raw: str
    ocr_confidence: float
    detector_confidence: float
    plate: Plate | None = None

    @property
    def weight(self) -> float:
        return self.ocr_confidence * self.detector_confidence / (1 + (self.plate.corrections if self.plate else 2))


@dataclass
class Consensus:
    """What a vehicle's plate reads add up to."""

    text: str | None  # the best formatted reading, if any read fitted a format
    support: int  # how many reads gave exactly that text
    reads: int  # how many plate reads there were in total
    confidence: float  # mean OCR confidence of the supporting reads
    corrections: int  # fewest corrections among the supporting reads
    alternatives: list[str] = field(default_factory=list)  # other formatted readings, most supported first
    partial: str | None = None  # longest unformatted reading, when nothing fitted a format

    @property
    def status(self) -> str:
        """read: a formatted reading supported by at least two frames, or one clean read;
        uncertain: a formatted reading on weaker evidence; partial: only fragments; none."""
        if self.text:
            return "read" if self.support >= 2 or (self.corrections == 0 and self.confidence >= 0.9) else "uncertain"
        return "partial" if self.partial else "none"


def consensus(reads: list[Read]) -> Consensus:
    if not reads:
        return Consensus(None, 0, 0, 0.0, 0)
    for r in reads:
        if r.plate is None:
            r.plate = parse(r.raw)
    weights: dict[str, float] = defaultdict(float)
    groups: dict[str, list[Read]] = defaultdict(list)
    for r in reads:
        if r.plate:
            weights[r.plate.text] += r.weight
            groups[r.plate.text].append(r)
    if not weights:
        fragments = sorted((clean(r.raw) for r in reads), key=len, reverse=True)
        partial = fragments[0] if fragments and len(fragments[0]) >= 3 else None
        return Consensus(None, 0, len(reads), 0.0, 0, partial=partial)
    ordered = sorted(weights, key=lambda t: (-weights[t], t))
    best = groups[ordered[0]]
    return Consensus(
        text=ordered[0],
        support=len(best),
        reads=len(reads),
        confidence=round(sum(r.ocr_confidence for r in best) / len(best), 4),
        corrections=min(r.plate.corrections for r in best if r.plate),
        alternatives=ordered[1:4],
    )


# ---- matching a target registration ---------------------------------------------------------


def normalise_query(text: str) -> str:
    """What an investigator typed, as plate characters; '?' stands for an unknown character."""
    return re.sub(r"[^A-Z0-9?]", "", (text or "").upper())


def _sub_cost(a: str, b: str) -> float:
    if a == b or a == "?" or b == "?":
        return 0.0
    return 0.5 if frozenset((a, b)) in CONFUSABLE else 1.0


def distance(a: str, b: str) -> float:
    """Edit distance where commonly confused characters (O/0, B/8...) cost half."""
    prev = [float(j) for j in range(len(b) + 1)]
    for i, ca in enumerate(a, 1):
        cur = [float(i)]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + _sub_cost(ca, cb)))
        prev = cur
    return prev[-1]


def _longest_common(a: str, b: str) -> str:
    best = ""
    for i in range(len(a)):
        for j in range(i + len(best) + 1, len(a) + 1):
            if a[i:j] in b:
                best = a[i:j]
            else:
                break
    return best


@dataclass(frozen=True)
class PlateMatch:
    kind: str  # exact | close | partial
    read: str  # the reading compared
    distance: float
    detail: str  # in words, for the investigator


def match(target: str, read: str | None, partial: str | None = None, *, uncertain: bool = False) -> PlateMatch | None:
    """Compare a target registration with what was read on one vehicle.

    exact   - every character agrees (and the target has no '?'), on a cleanly read plate
    close   - within 1.5 of edit distance (e.g. one wrong character, or up to three O/0-type mix-ups)
    partial - only a fragment of 4+ characters was readable, and it occurs in the target
    """
    target = normalise_query(target)
    if len(target) < 4:
        return None
    if read:
        d = distance(target, read)
        if d == 0 and "?" not in target and not uncertain:
            return PlateMatch("exact", read, 0.0, f"Read as {display(read)}: the same registration number.")
        if d == 0:
            why = "the plate was read on weak evidence" if uncertain else "the search has unknown characters"
            return PlateMatch("close", read, 0.0, f"Read as {display(read)}; it agrees, but {why}.")
        if d <= 1.5:
            diffs = sum(1 for x, y in zip(target, read, strict=False) if x != y) + abs(len(target) - len(read))
            return PlateMatch("close", read, d, f"Read as {display(read)}: differs from the target in {diffs} character{'s' if diffs != 1 else ''}.")
    # A plate read in full as a different number is a different number, even if its last four
    # digits agree. Fragments are compared only when no full reading was possible.
    if partial and not read:
        common = max((_longest_common(clean(partial), piece) for piece in target.split("?")), key=len)
        if len(common) >= 4:
            return PlateMatch("partial", partial, distance(target, partial), f"Only '{common}' could be read on this plate, and it occurs in the target. The rest was not readable.")
    return None
