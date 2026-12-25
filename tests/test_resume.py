"""Run with python3 -m unittest discover tests. No network access."""
import csv
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dy_comments as app


class Terminal(io.StringIO):
    def isatty(self):
        return True


class Resume(unittest.TestCase):
    def test_reservation_survives_interrupt(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            first = app.Journal(path, ["a"], Decimal(".02"))
            ref, token, _ = first.start("list", {}, Decimal(".02"))
            first.db.close()
            resumed = app.Journal(path, ["a"], Decimal(".02"))
            self.assertEqual(token, resumed.start("list", {}, Decimal(".02"))[1])
            with self.assertRaises(app.Stop):
                resumed.start("list", {"cursor": "next"}, Decimal(".02"))
            resumed.db.close()
            with self.assertRaises(app.Stop):
                app.Journal(path, ["other"], Decimal(".02"))

    def test_resume_only_fetches_missing_pages(self):
        requests = []
        responses = [({'items': [{'id': 'a', 'post_id': '1000000000000000', 'metrics': {'comments': 1}}]}, None), ({'items': [{'id': 'b', 'parent_id': 'a'}]}, 'next'), ({'items': [{'id': 'b'}, {'id': 'c', 'parent_id': 'a'}]}, None)]
        price = "0.002"

        def online(request, timeout):
            if "/catalog/" in request.full_url:
                return io.BytesIO(json.dumps({"data": {"capability": {"pricing": {"price": price}}}}).encode())
            self.assertEqual(request.get_header("X-source"), app.SOURCE)
            requests.append(request.full_url)
            data, cursor = responses.pop(0)
            return io.BytesIO(json.dumps({"data": data, "page": {"has_more": bool(cursor), "next_cursor": cursor},
                                          "meta": {"billing": {"amount": price}}}).encode())

        with tempfile.TemporaryDirectory() as folder, patch.object(app, "urlopen", online), \
                patch.object(app.time, "sleep"), patch.dict("os.environ", {"DATAXAPI_API_KEY": "fake-key-only"}), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            def execute(limit):
                args = ["dy_comments.py", "1000000000000000", "--replies", "--reply-pages", "2", "--resume", "--yes", "--out", folder, "--max-spend", limit]
                with patch.object(sys, "argv", args):
                    return app.main()

            self.assertEqual(execute("0.004"), 1)
            self.assertEqual(len(requests), 2)
            self.assertEqual(execute("0.50"), 0)
            self.assertEqual(len(requests), 3)
            self.assertIn("cursor=next", requests[-1])
            self.assertEqual(execute("0.50"), 0)
            self.assertEqual(len(requests), 3)
            with next(Path(folder).rglob("*.csv")).open(encoding="utf-8-sig") as output:
                self.assertEqual([row["comment_id"] for row in csv.DictReader(output)], ["a", "b", "c"])
            self.assertNotIn(b"fake-key-only", (Path(folder) / ".pages.sqlite3").read_bytes())

    def test_expired_reservation_stops(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            first = app.Journal(path, ["a"], Decimal(".02"))
            with patch.object(app.time, "time", return_value=0):
                first.start("list", {}, Decimal(".02"))
            first.db.close()
            resumed = app.Journal(path, ["a"], Decimal(".02"))
            with self.assertRaises(app.Stop):
                resumed.start("list", {}, Decimal(".02"))
            resumed.db.close()

    def test_quote_first_then_go_on_without_paying_twice(self):
        """Without --yes only a quote; cut off, the same command goes on; complete, nothing is left behind."""
        requests, tokens, errors = [], [], io.StringIO()
        answers = [({"items": [{"id": "a", "post_id": "1000000000000000"}]}, "next"), KeyboardInterrupt(),
                   ({"items": [{"id": "b", "post_id": "1000000000000000"}]}, None)]
        price = "0.002"

        def online(request, timeout):
            if "/catalog/" in request.full_url:
                return io.BytesIO(json.dumps({"data": {"capability": {"pricing": {"price": price}}}}).encode())
            requests.append(request.full_url)
            tokens.append(request.get_header("Idempotency-key"))
            answer = answers.pop(0)
            if isinstance(answer, BaseException):
                raise answer
            data, cursor = answer
            return io.BytesIO(json.dumps({"data": data, "page": {"has_more": bool(cursor), "next_cursor": cursor},
                                          "meta": {"billing": {"amount": price}}}).encode())

        with tempfile.TemporaryDirectory() as folder, patch.object(app, "urlopen", online), \
                patch.object(app.time, "sleep"), patch.dict("os.environ", {"DATAXAPI_API_KEY": "fake-key-only"}):
            def execute(*extra, screen=io.StringIO):
                shown = screen()
                errors.seek(0), errors.truncate()
                with patch.object(sys, "argv", ["dy_comments.py", "1000000000000000", "--pages", "2", "--out", folder, *extra]), redirect_stdout(shown), redirect_stderr(errors):
                    return app.main(), shown.getvalue() + errors.getvalue()

            code, shown = execute()
            self.assertEqual((code, requests, list(Path(folder).iterdir())), (3, [], []))  # a job must notice
            self.assertIn("没有开始取：同意报价请加 --yes\n", errors.getvalue())
            with patch.object(sys, "stdin", Terminal()), patch("builtins.input", return_value="") as asked:
                self.assertEqual((execute(screen=Terminal)[0], requests), (0, []))  # asked, and said no
                asked.assert_called_once()
            self.assertEqual(execute("--dry-run")[0], 0)
            code, shown = execute("--yes")
            self.assertEqual((code, len(requests)), (1, 2))
            self.assertIn("停在第 2 页评论，要的是前 2 页", shown)
            code, shown = execute("--yes")
            self.assertEqual((code, len(requests)), (0, 3), shown)
            self.assertEqual(tokens[1], tokens[2])  # the call that was cut off keeps its number
            self.assertEqual(list(Path(folder).glob(".*")), [])
