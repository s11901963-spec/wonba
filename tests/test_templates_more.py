"""New coding templates: a REST API with a SQLite database and a desktop (Tkinter) app, created and tested for real."""
import unittest

from helpers import make_app, cleanup


class TemplateTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app()

    def tearDown(self):
        cleanup(self.app)

    def _create_and_test(self, name, template):
        r = self.app.projects.create(name, template, "اختبار القالب")
        self.assertTrue(r.get("ok"), r)
        t = self.app.projects.test(name, browser=False)
        return r, t

    def test_python_api_with_database(self):
        r, t = self._create_and_test("todo-api", "python-api")
        self.assertTrue(t.get("ok"), t)
        self.assertIn("OK", str(t))

    def test_desktop_app(self):
        r, t = self._create_and_test("todo-desktop", "desktop-app")
        self.assertTrue(t.get("ok"), t)
        from pathlib import Path
        self.assertTrue((Path(r["path"]) / "build_windows.bat").exists(), r)


if __name__ == "__main__":
    unittest.main()
