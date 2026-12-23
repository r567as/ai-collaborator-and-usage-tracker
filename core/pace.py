"""How long an assistant may work in one go, and what the hub tells it on the way. All limits are here."""
from datetime import datetime, timedelta
import re
import threading
import time

from . import runner

HOUR = 3600
ROUND, GRACE = 2 * HOUR, HOUR // 2  # After two hours the hub asks for a stage report. Half an hour later the step is stopped.
QUIET = HOUR // 2  # A program that shows nothing at all for this long is taken for dead.
TOTAL = 12 * HOUR  # The working time of one turn. Then the user decides whether it goes on.
HANDOFF = 30000  # Characters of one answer that are passed on. The whole text is in the transcript.
RETRIES, WAITS = 3, (5, 30, 120)  # How often a failed step of long work is tried again, and the seconds before each try

OVERDUE = "A step went on for too long without a report, so it was stopped"
LONG = "This has taken 12 hours of work, so it was saved and paused"

FROM = ("This message comes from AI Collaborator itself, not from the user. The user gets no alert about it. Don't drop what you are doing. ")
REPORT = (FROM + "You have been working for about two hours. Bring the current piece to a point where it can be left safely, within half an hour. "
          "Then end this round with a stage report: what is done, what you checked, what is left and how to go on. "
          "Decide yourself whether another round is needed, and don't ask the user about it. If the task is to finish something and it isn't finished, go on. "
          "To go on, put <more-{token}/> alone on a line at the end of the report. The next round then starts right away with your report. "
          "If everything is done, give the complete final answer without that line. "
          "Your next reply is the only one that is kept, so it must be complete. After half an hour without it, the step is stopped as faulty.")
HAND_IN = (FROM + "You have been working on this step for about two hours. You won't be cut off. Find a good place to stop soon, save your work there in a state that can be checked, "
           "and hand it in for review now, even if the step isn't finished. Say what is done, how to check it and what is left. The rest is done in the next round. "
           "Your next reply is the only one that is kept, so it must be complete.")
SAVE = (FROM + "This task has now taken 12 hours of work, which is the limit. The user is asked whether it should go on. "
        "Save your work within half an hour in a state that can be picked up later. Then end with a report: what is done, what you checked, what is left and how to go on. "
        "{go_on}Your next reply is the only one that is kept, so it must be complete.")
GO_ON = "If anything is left, put <more-{token}/> alone on a line at the end. "


class Overdue(runner.Paused):
    """No report half an hour after the hub asked for one."""


class TooLong(runner.Paused):
    """The working time of this turn is used up. The user decides."""


class Clock:
    """The working time of one turn. Time asleep and time spent waiting for the user don't count."""
    def __init__(self):
        self.lock, self.at, self.total = threading.Lock(), None, 0.0

    def tick(self):
        with self.lock:
            now = time.monotonic()
            if self.at is not None:
                self.total += min(now - self.at, 5)
            self.at = now
            return self.total


class Pace:
    """One call to one assistant. hand_in: a review follows anyway, so it is never cut off for a missing report."""
    def __init__(self, clock, token, hand_in=False, box=None, patience=0):
        self.clock, self.token, self.hand_in, self.box, self.patience = clock, token, hand_in, box, patience
        self.at, self.now, self.last, self.heard = None, 0.0, None, 0.0
        self.told = self.saving = None

    def tick(self, watch):
        now, total = time.monotonic(), self.clock.tick()
        if self.at is not None:  # A computer that was asleep must not count as a program that was silent.
            self.now += min(now - self.at, 5)
        self.at = now
        if watch.last != self.last:
            self.last, self.heard = watch.last, self.now
        # A program without a readable stream may be silent until it is done, so the user can give it more time.
        quiet = QUIET if watch.streams else max(QUIET, self.patience)
        if self.now - self.heard >= quiet:
            raise runner.RunError(f"No sign of life for {round(quiet / 60)} minutes")
        if self.saving is None and total >= TOTAL:
            self.saving = self.now
            self.tell(watch, SAVE.replace("{go_on}", "" if self.hand_in else GO_ON))
        if self.saving is not None:
            if self.now - self.saving >= GRACE:
                raise TooLong
        elif self.told is None:
            if self.now >= ROUND:
                self.told = self.now
                self.tell(watch, HAND_IN if self.hand_in else REPORT)
        elif not self.hand_in and self.now - self.told >= GRACE:
            raise Overdue

    def tell(self, watch, text):
        text = text.replace("{token}", self.token)
        if not watch.tell(text) and self.box:
            try:
                self.box.write_text(text, encoding="utf8")
            except OSError:
                pass  # The limits still hold.

    def note(self):
        """For a program that can't be reached while it works. It looks for the message itself."""
        if not self.box:
            return ""
        first = max(0, min(ROUND, TOTAL - self.clock.total))
        begin = datetime.now().astimezone()
        when = begin + timedelta(seconds=first)
        return (f"\n\n=== If this takes long ===\nIt is {begin:%H:%M} now. The hub can't reach you while you work. If you are still working at {when:%H:%M}, "
                f"read the file {self.box}. The hub itself leaves a message there, and you should follow it. "
                "Check the time between larger pieces of work. If the file isn't there yet, look again after the next piece.")


def more(text, token):
    """Whether an answer ends by asking for another round. Returns (answer without the mark, True or False)."""
    found = re.search(rf"\s*<more-{token}\s*/>\s*$", text)
    return (text[:found.start()].rstrip(), True) if found else (text, False)
