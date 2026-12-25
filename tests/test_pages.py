"""The website's own files load, and private files do not."""
import re
import unittest

from helpers import CampusTest


class Pages(CampusTest):
    def test_home_page_and_everything_it_links_to(self):
        with self.visitor().get("/") as response:
            self.assertEqual(response.status_code, 200)
            html = response.get_data(as_text=True)
        self.assertIn("CampusConnect", html)
        files = set(re.findall(r'(?:src|href)="(/static/[^"]+)"', html))
        self.assertTrue(files)
        for path in files:
            with self.subTest(path=path), self.visitor().get(path) as response:
                self.assertEqual(response.status_code, 200)

    def test_private_files_are_not_served(self):
        for path in ("/backend/db.py", "/database/campus.db", "/static/../backend/db.py",
                     "/static/%2e%2e/database/campus.db"):
            with self.subTest(path=path):
                self.assertEqual(self.visitor().get(path).status_code, 404)


if __name__ == "__main__":
    unittest.main()
