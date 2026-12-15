"""The part of an answer that the user may see while the model is still writing it.

The model writes the answer, then a separator line and the quote lines, or only NOT_FOUND.
Those are for the server, so they are held back. A line is shown as soon as it is clear that
it is part of the answer, often after its first few characters.

When the stream ends, parse_answer reads the whole output, and its text is the one to keep.
This class only decides what to show in the meantime.
"""

import re

from app.modules.answering.citations import NOT_FOUND, QUOTE_LINE, SEPARATOR

# The beginning of a quote line: "[S1]", "- [S", "[".
_QUOTE_START = re.compile(r"[-*]?\s*(?:\[\s*(?:S\d*\s*\]?)?)?", re.IGNORECASE)
_SEPARATOR_START = re.compile(r"-+|_+|\*+")


class VisibleText:
    def __init__(self) -> None:
        self._line = ""  # the line being written
        self._shown = 0  # characters of it that were shown
        self._held: list[str] = []  # complete lines that may be quote lines
        self._started = False  # some of the answer has been shown
        self._closed = False  # after a separator or NOT_FOUND nothing more is shown
        self._separated = False

    def feed(self, delta: str) -> str:
        """Returns the text to show now. Often empty."""
        shown = []
        for part in re.split(r"(\n)", delta):
            if part == "\n":
                shown.append(self._end_line())
            elif part:
                self._line += part
                shown.append(self._continue_line())
        return "".join(shown)

    def finish(self) -> str:
        shown = self._end_line(complete=False)
        if not self._started and not self._closed and not self._separated and self._held:
            # The whole answer was lines that start with a source: parse_answer keeps them.
            shown += self._show("".join(self._held))
        return shown

    def _continue_line(self) -> str:
        if self._closed:
            return ""
        if self._shown:
            return self._take_rest()
        if self._undecided(self._line):
            return ""
        shown = self._show("".join(self._held) + self._line)
        self._held = []
        self._shown = len(self._line)
        return shown

    def _end_line(self, *, complete: bool = True) -> str:
        line, shown = self._line, self._shown
        self._line, self._shown = "", 0
        ending = "\n" if complete else ""
        if self._closed:
            return ""
        if shown:
            return line[shown:] + ending
        if self._says_not_found(line):
            self._closed = True
            return ""
        if SEPARATOR.fullmatch(line):
            # Everything before the separator is the answer, also lines that start with [S1].
            self._closed = self._separated = True
            shown_text = self._show("".join(self._held))
            self._held = []
            return shown_text
        if not line.strip() or QUOTE_LINE.match(line):
            self._held.append(line + ending)
            return ""
        shown_text = self._show("".join(self._held) + line + ending)
        self._held = []
        return shown_text

    def _take_rest(self) -> str:
        rest = self._line[self._shown :]
        self._shown = len(self._line)
        return rest

    def _undecided(self, line: str) -> bool:
        """Whether the line can still turn out to be a separator, a quote line or NOT_FOUND."""
        text = line.strip()
        if self._at_start() and NOT_FOUND.startswith(text.upper()):
            return True
        if self._says_not_found(line):
            self._closed = True
            return True
        return (
            not text
            or bool(_SEPARATOR_START.fullmatch(text))
            or bool(_QUOTE_START.fullmatch(text))
            or bool(QUOTE_LINE.match(text))
        )

    def _says_not_found(self, line: str) -> bool:
        return self._at_start() and line.strip().upper().startswith(NOT_FOUND)

    def _at_start(self) -> bool:
        """Nothing but white space so far, so the line is the start of the output."""
        return not self._started and not "".join(self._held).strip()

    def _show(self, text: str) -> str:
        if not self._started:
            text = text.lstrip()  # parse_answer strips the output too
            self._started = bool(text)
        return text
