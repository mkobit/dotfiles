"""Delete the guests when a signal other than Ctrl-C stops the runner."""

import os
import signal
from collections.abc import Generator
from contextlib import contextmanager
from types import FrameType

STOP_SIGNALS = (signal.SIGTERM, signal.SIGHUP) if os.name == "posix" else (signal.SIGTERM,)


def _interrupt(number: int, frame: FrameType | None) -> None:
    # A closed terminal can send the signal more than one time, and that must not stop the cleanup.
    for other in STOP_SIGNALS:
        signal.signal(other, signal.SIG_IGN)
    if os.name == "posix" and number == signal.SIGHUP:
        # A write to a closed terminal fails.
        with open(os.devnull, "wb") as null:
            for stream in (1, 2):
                if os.isatty(stream):
                    os.dup2(null.fileno(), stream)
    signal.raise_signal(signal.SIGINT)


@contextmanager
def stop_signals_interrupt() -> Generator[None]:
    """Handle SIGTERM and SIGHUP as Ctrl-C, which cancels the trials and deletes their guests.

    An ignored SIGTERM or SIGHUP stays ignored, so `nohup` works. A shell starts a background job with SIGINT
    ignored. Then SIGINT gets its usual handler here, because the other signals need it.
    """
    interrupt = signal.getsignal(signal.SIGINT)
    if interrupt is signal.SIG_IGN:
        signal.signal(signal.SIGINT, signal.default_int_handler)
    before = {number: signal.getsignal(number) for number in STOP_SIGNALS}
    handled = [number for number, handler in before.items() if handler is not signal.SIG_IGN]
    for number in handled:
        signal.signal(number, _interrupt)
    try:
        yield
    finally:
        for number in handled:
            signal.signal(number, before[number])
        signal.signal(signal.SIGINT, interrupt)
