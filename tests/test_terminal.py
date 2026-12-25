import unittest

from tessera.input import InputParser
from tessera.screen import TesseraRenderer
from tessera.terminal import Application


class _DummyTerminal:
    def __init__(self) -> None:
        self.writes: list[str] = []
        self._unix = True

    def size(self) -> tuple[int, int]:
        return (40, 10)

    def write(self, text: str) -> None:
        self.writes.append(text)


class _DummyApp(Application):
    def __init__(self) -> None:
        self.terminal = _DummyTerminal()
        self.parser = InputParser()
        self.renderer = TesseraRenderer()
        self._frame = 0
        self._cursor_visible = False

    def draw(self, screen):
        screen.put(0, 0, "hello")
        return (5, 0)


class TerminalRenderTest(unittest.TestCase):
    def test_render_frame_exists_and_draws(self) -> None:
        app = _DummyApp()
        app._render_frame()
        self.assertEqual(app.frame, 1)
        self.assertTrue(app.terminal.writes)
        self.assertIn("hello", "".join(app.terminal.writes))


if __name__ == "__main__":
    unittest.main()
