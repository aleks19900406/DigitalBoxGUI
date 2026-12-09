"""Helpers that keep the GUI repainting while a blocking device call or a pause runs in the GUI thread.

In a worker thread they behave like a plain sleep() / direct call, so the same code can run in both."""
import threading
from time import monotonic, sleep

from PyQt6.QtCore import QEventLoop
from PyQt6.QtWidgets import QApplication

POLL = 0.02  # seconds between two event processing rounds


def _in_gui_thread():
    return threading.current_thread() is threading.main_thread() and QApplication.instance() is not None


def _process_events(allow_input=False):
    # without input events a second click can not start the same action again
    flags = QEventLoop.ProcessEventsFlag.AllEvents if allow_input else QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents
    QApplication.instance().processEvents(flags)


class Cancelled(Exception):
    """The user cancelled the call which was waited for."""


def responsive_sleep(seconds):
    """sleep() which does not freeze the window."""
    if not _in_gui_thread():
        sleep(seconds)
        return
    end = monotonic() + seconds
    while True:
        left = end - monotonic()
        if left <= 0:
            return
        _process_events()
        sleep(min(POLL, left))


def call_responsive(function, *args, timeout=None, cancel=None, allow_input=False, **kwargs):
    """
    Run a blocking call in a thread and wait for it without freezing the window.
    Returns the result, raises the same exception as the call or TimeoutError when it takes too long
    (the abandoned call keeps running in its daemon thread).
    cancel: callable, when it returns True the waiting ends with Cancelled.
    allow_input: mouse/keyboard stay active while waiting (the caller must handle a repeated action).
    """
    if not _in_gui_thread():
        return function(*args, **kwargs)
    outcome = {}

    def run():
        try:
            outcome["value"] = function(*args, **kwargs)
        except BaseException as error:
            outcome["error"] = error

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    end = None if timeout is None else monotonic() + timeout
    while thread.is_alive():
        if end is not None and monotonic() >= end:
            raise TimeoutError(f"{getattr(function, '__name__', 'call')} did not finish in {timeout} s")
        if cancel is not None and cancel():
            raise Cancelled()
        _process_events(allow_input)
        thread.join(POLL)
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("value")


def quiet(function, *args, **kwargs):
    """Call function, an error (e.g. closing a device which is already gone) is only printed."""
    try:
        return function(*args, **kwargs)
    except Exception as error:
        print(f"{getattr(function, '__name__', 'call')} failed: {error}")
        return None
