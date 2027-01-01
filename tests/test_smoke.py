import argparse
import json
import tempfile
import unittest
from pathlib import Path

from main import _build_sidecar_metadata, _load_batch_jobs, _slugify


class SmokeTests(unittest.TestCase):
    def test_slugify_and_batch_parsing(self) -> None:
        self.assertEqual(_slugify("Top 3 Productivity Tips!"), "top_3_productivity_tips")

        defaults = argparse.Namespace(
            mode="short",
            lang="en",
            voice="auto",
            voice_mode="fixed",
            speed=1.0,
            speed_scope="video",
            voice_db=0.0,
            no_normalize=False,
            bgm="",
            bgm_db=-20.0,
            no_duck=False,
            skip_existing=False,
            force=False,
            no_metadata=False,
            stop_on_error=False,
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            batch_file = tmp_path / "jobs.json"
            batch_file.write_text(
                "\ufeff" + json.dumps([{"topic": "Test Job", "mode": "long", "lang": "te"}]),
                encoding="utf-8",
            )
            jobs = _load_batch_jobs(batch_file, defaults)
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0].topic, "Test Job")
            self.assertEqual(jobs[0].mode, "long")

            meta = _build_sidecar_metadata(
                jobs[0],
                "test_job",
                tmp_path / "test_job_long.mp4",
                {"title": "Sample", "description": "Desc", "scenes": [{"narration": "Hi"}]},
            )
            self.assertEqual(meta["schema_version"], "2.2")
            self.assertEqual(meta["chapters"][0]["title"], "Hi")


if __name__ == "__main__":
    unittest.main()
