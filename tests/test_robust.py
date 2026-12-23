"""A box which stops answering must be detected quickly and must not block the application."""
import os
import sys
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from DigitalBox.dasConnect import (  # noqa: E402
    MAX_COMMAND_FAILURES,
    MAX_READ_FAILURES,
    GuardedPort,
    SerialConnect,
    WifiEsp32Connect,
)

DIGITAL_IN_ANSWER = b"0 0 0 0 \n"


class FakeSerial:
    def __init__(self, answers=(), error=None):
        self.answers = list(answers)
        self.error = error
        self.writes = []

    def write(self, data):
        if self.error:
            raise self.error
        self.writes.append(data)

    def readline(self):
        return self.answers.pop(0) if self.answers else b""

    def reset_input_buffer(self):
        pass

    def close(self):
        self.closed = True


class FakeSocket:
    def __init__(self, answer=b"", error=None):
        self.answer = answer
        self.error = error
        self.sent = []

    def send(self, data):
        self.sent.append(data)

    def recv(self, size):
        if self.error:
            raise self.error
        return self.answer

    def close(self):
        self.closed = True


def serial_box(port):
    box = SerialConnect("COM_TEST")
    box.ack = True
    box.ser = GuardedPort(port, box)
    box.lost_calls = 0

    def lost():
        box.lost_calls += 1

    box.on_connection_lost = lost
    return box


def wifi_box(sock):
    box = WifiEsp32Connect("127.0.0.1")
    box.ser = GuardedPort(sock, box)
    box.lost_calls = 0

    def lost():
        box.lost_calls += 1

    box.on_connection_lost = lost
    return box


class SerialBoxTests(unittest.TestCase):
    def test_box_without_answers_is_lost_and_then_fails_at_once(self):
        port = FakeSerial()
        box = serial_box(port)
        for _ in range(MAX_COMMAND_FAILURES - 1):
            self.assertFalse(box._send_command("SET_MAIN,1", retries=1, read_attempts=1))
        with self.assertRaises(ConnectionError):  # this failure loses the box
            box._send_command("SET_MAIN,1", retries=1, read_attempts=1)
        self.assertTrue(box.lost)
        self.assertEqual(box.lost_calls, 1)
        writes = len(port.writes)
        started = time.monotonic()
        with self.assertRaises(ConnectionError):
            box.main = 1
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertEqual(len(port.writes), writes)  # the lost box is not touched any more
        self.assertEqual(box.lost_calls, 1)  # reported only once

    def test_one_failed_command_does_not_lose_the_box(self):
        box = serial_box(FakeSerial())
        self.assertFalse(box._send_command("A", retries=1, read_attempts=1))
        self.assertFalse(box.lost)
        box.ser._port.answers.append(b"OK\r\n")
        self.assertTrue(box._send_command("A", retries=1, read_attempts=1))
        self.assertEqual(box.command_failures, 0)

    def test_port_error_loses_the_box_at_once(self):
        box = serial_box(FakeSerial(error=OSError("device disappeared")))
        with self.assertRaises(ConnectionError):
            box._send_command("SET_MAIN,1")
        self.assertTrue(box.lost)
        self.assertEqual(box.lost_calls, 1)

    def test_silent_box_is_lost_after_failed_input_readings(self):
        box = serial_box(FakeSerial())
        for _ in range(MAX_READ_FAILURES):
            with self.assertRaises(Exception):
                box.digital_in[:]
        self.assertTrue(box.lost)
        self.assertEqual(box.lost_calls, 1)

    def test_valid_reading_resets_the_failures(self):
        box = serial_box(FakeSerial([b"", b"", DIGITAL_IN_ANSWER]))
        for _ in range(2):
            with self.assertRaises(Exception):
                box.digital_in[:]
        self.assertEqual(len(box.digital_in[:]), 32)
        self.assertEqual(box.read_failures, 0)
        self.assertFalse(box.lost)


class WifiBoxTests(unittest.TestCase):
    def test_closed_connection_loses_the_box_at_once(self):
        box = wifi_box(FakeSocket(answer=b""))
        with self.assertRaises(ConnectionError):
            box.digital_in[:]
        self.assertTrue(box.lost)
        self.assertEqual(box.lost_calls, 1)
        with self.assertRaises(ConnectionError):
            box.main = 1  # no data is sent to a lost box

    def test_timeouts_lose_the_box_after_several_readings(self):
        box = wifi_box(FakeSocket(error=TimeoutError()))
        for _ in range(MAX_READ_FAILURES):
            with self.assertRaises(TimeoutError):
                box.digital_in[:]
        self.assertTrue(box.lost)
        self.assertEqual(box.lost_calls, 1)

    def test_disconnect_of_a_lost_box_does_not_raise(self):
        box = wifi_box(FakeSocket(error=TimeoutError()))
        box._report_lost("test")
        box.disconnect()


class ResponsiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_call_returns_the_result_and_raises_the_errors(self):
        from src.responsive import call_responsive
        self.assertEqual(call_responsive(lambda a, b: a + b, 1, 2), 3)
        with self.assertRaises(ValueError):
            call_responsive(lambda: int("x"))

    def test_call_does_not_wait_longer_than_the_timeout(self):
        from src.responsive import call_responsive
        started = time.monotonic()
        with self.assertRaises(TimeoutError):
            call_responsive(time.sleep, 5, timeout=0.2)
        self.assertLess(time.monotonic() - started, 2)

    def test_events_are_processed_while_waiting(self):
        from PyQt6.QtCore import QTimer
        from src.responsive import responsive_sleep
        fired = []
        QTimer.singleShot(10, lambda: fired.append(True))
        responsive_sleep(0.2)
        self.assertEqual(fired, [True])

    def test_quiet_swallows_errors(self):
        from src.responsive import quiet
        self.assertIsNone(quiet(int, "x"))


if __name__ == "__main__":
    unittest.main()
