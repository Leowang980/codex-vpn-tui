import curses
import unittest

from screen import Row, cells, field, fit, home, picker, width


class Terminal:
    """Record complete frames while exercising the same render and input paths."""
    def __init__(self, keys, size=(24, 80)):
        self.keys, self.size = iter(keys), size
        self.frames = []

    def getmaxyx(self):
        return self.size

    def erase(self):
        self.lines = []

    def refresh(self):
        self.frames.append(tuple(self.lines))

    def addstr(self, y, x, text, style):
        assert 0 <= y < self.size[0] and 0 <= x <= self.size[1] - width(text)
        self.lines.append(text)

    def get_wch(self):
        return next(self.keys)


INK = dict.fromkeys(("title", "plain", "muted", "good", "warn", "accent"), 0)


class ScreenTests(unittest.TestCase):
    def test_unicode_clipping(self):
        self.assertEqual(list(cells("🇸🇬")), [("🇸🇬", 2)])
        self.assertEqual(width("新加坡"), 6)
        self.assertEqual(fit("a🇸🇬香港", 4), "a🇸🇬…")
        self.assertEqual(fit("/very/long/项目", 5, tail=True), "…项目")
        self.assertEqual(fit("e\u0301", 1), "e\u0301")

    def test_launch_using_filtered_command_and_empty_search(self):
        for size in [(10, 28), (24, 80), (36, 132)]:
            with self.subTest(size=size):
                term = Terminal([*"/zzz", "\x15", *"latency", "\t", "\r"], size)
                self.assertEqual(home(term, INK, True, 7890, "新加坡", "codex", ""), "latency")
                self.assertTrue(any("没有匹配的命令" in f for f in term.frames))

    def test_home_supports_agy_and_install_agy_commands(self):
        term = Terminal([curses.KEY_DOWN, "\r"])
        self.assertEqual(home(term, INK, True, 7890, "新加坡", "codex", ""), "agy")
        term = Terminal([*"/install-agy", "\r"])
        self.assertEqual(home(term, INK, True, 7890, "新加坡", "codex", ""), "install-agy")

    def test_current_node_search_with_q_and_cancel(self):
        rows = [Row("当前", current=True), Row("queue"), Row("日本")]
        term = Terminal(["/", "q", "\r"])
        self.assertEqual(picker(term, INK, "选择节点", rows, search=True), 1)
        term = Terminal(["/", "q", "\x1b", curses.KEY_DOWN, "\r"])
        self.assertEqual(picker(term, INK, "选择节点", rows, search=True, initial=1), 2)

    def test_field_keeps_secrets_out_of_all_frames(self):
        term = Terminal([*"private", "\x15", *"token", "\r"])
        self.assertEqual(field(term, INK, "订阅", secret=True), "token")
        for frame in term.frames:
            for line in frame:
                self.assertNotIn("pri", line)
                self.assertNotIn("tok", line)


if __name__ == "__main__":
    unittest.main()
