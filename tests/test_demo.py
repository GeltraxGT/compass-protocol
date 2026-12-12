"""Slice C demo tests: files exist, zero external resources, required
labels/controls present. Static checks only — no browser needed in CI."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
INDEX = WEB / "index.html"
SCRIPT = WEB / "compass.js"
STYLE = WEB / "style.css"


def read(path):
    return path.read_text(encoding="utf-8")


class DemoFiles(unittest.TestCase):
    def test_files_exist(self):
        for path in (INDEX, SCRIPT, STYLE):
            self.assertTrue(path.is_file(), f"missing {path}")
            self.assertGreater(path.stat().st_size, 500, f"suspiciously small {path}")

    def test_index_references_local_assets_only(self):
        html = read(INDEX)
        self.assertIn('href="style.css"', html)
        self.assertIn('src="compass.js"', html)

    def test_no_external_resources(self):
        # Zero external resources: no absolute or protocol-relative URLs,
        # no CSS imports/fetches, no remote fonts or images anywhere in web/.
        patterns = [
            r"https?://",
            r"""(?:src|href)\s*=\s*["']//""",
            r"@import",
            r"url\s*\(",
            r"\bfetch\s*\(",
            r"XMLHttpRequest",
            r"WebSocket",
        ]
        for path in (INDEX, SCRIPT, STYLE):
            text = read(path)
            for pattern in patterns:
                self.assertIsNone(
                    re.search(pattern, text),
                    f"{path.name} matches external-resource pattern {pattern!r}",
                )


class DemoLabelsAndControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX)
        cls.js = read(SCRIPT)
        cls.css = read(STYLE)

    def test_labelled_simulation(self):
        self.assertIn("In-browser simulation", self.html)
        self.assertIn("not byte-identical", self.html)
        self.assertIn("simulation", self.html.lower())

    def test_loading_state(self):
        self.assertIn('id="loading"', self.html)
        self.assertIn("Loading simulation", self.html)
        # JS clears the loading state after the first frame.
        self.assertIn("loading.hidden", self.js)

    def test_canvas_terrain_and_needle(self):
        self.assertIn('<canvas id="terrain"', self.html)
        self.assertIn('<canvas id="needle"', self.html)
        self.assertIn("true", self.html.lower())
        self.assertIn("perceived", self.html.lower())
        self.assertIn("trueBearing", self.js)
        self.assertIn("perceivedBearing", self.js)

    def test_declination_slider(self):
        self.assertIn('type="range" id="declination"', self.html)
        self.assertIn('for="declination"', self.html)
        self.assertIn("Declination", self.html)

    def test_wells_and_shift_controls(self):
        self.assertIn('type="range" id="wells"', self.html)
        self.assertIn('id="shift"', self.html)
        self.assertIn("Shift gradient mid-route", self.html)

    def test_addressed_vs_compass_toggle(self):
        for mode in ("compass", "addressed", "both"):
            self.assertIn(f'name="mode" id="mode-{mode}"', self.html)
        self.assertIn("addressed vs compass", self.html.lower())

    def test_counters_in_words(self):
        for word in ("Steps", "Status", "Regret", "Escapes"):
            self.assertIn(word, self.html)
        for element_id in (
            "compass-steps", "compass-status", "compass-regret",
            "addressed-steps", "addressed-status", "addressed-regret",
        ):
            self.assertIn(f'id="{element_id}"', self.html)
        # Outcomes are words, not colour alone.
        self.assertIn("Success", self.js)
        self.assertIn("Trapped in a local minimum", self.js)
        self.assertIn("stale address", self.js)

    def test_playback_controls(self):
        for element_id in ("play", "step", "run-end", "reset", "new-terrain"):
            self.assertIn(f'id="{element_id}"', self.html)

    def test_keyboard_and_reduced_motion(self):
        self.assertIn("Keyboard", self.html)
        self.assertIn("keydown", self.js)
        self.assertIn("prefers-reduced-motion", self.css)
        self.assertIn("prefers-reduced-motion", self.js)
        self.assertIn("reduced motion", self.html.lower())

    def test_status_live_region(self):
        self.assertIn('id="status-line"', self.html)
        self.assertIn('aria-live="polite"', self.html)


if __name__ == "__main__":
    unittest.main()
