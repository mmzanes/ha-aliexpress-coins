"""Run from the repo root with PYTHONPATH=aliexpress_coins python -m unittest discover -s tests."""
import tempfile
import unittest
from unittest.mock import patch

import app


class TaskRetryTests(unittest.IsolatedAsyncioTestCase):
    async def run_repeated_task(self, progress):
        """Run do_tasks on a 3-visit task whose timesJoined follows progress, one per reload."""
        task = {"taskId": 1, "mainTitle": "View Super discounts", "type": 0,
                "materialUrl": "https://m.aliexpress.com/", "timesLimit": 3}
        deliveries = [[dict(task, timesJoined=n)] for n in progress]
        run = {"earned": [], "completes": []}
        with tempfile.TemporaryDirectory() as tmp, patch.object(app, "SEEN_FILE", tmp + "/seen"), \
                patch.object(app, "load_task_list", side_effect=deliveries), \
                patch.object(app, "do_task") as tap:
            result = await app.do_tasks(None, None, run)
        return tap.await_count, result

    async def test_three_required_visits(self):
        count, result = await self.run_repeated_task([0, 1, 2, 3])
        self.assertEqual(count, 3)
        self.assertEqual(result["done"], ["View Super discounts"])

    async def test_retry_limit_without_progress(self):
        count, result = await self.run_repeated_task([0, 1, 1, 1])
        self.assertEqual(count, 3)
        self.assertEqual(result["failed"], ["View Super discounts"])


if __name__ == "__main__":
    unittest.main()
