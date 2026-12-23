"""Offline replay. Only RSS envelopes and the explicitly marked edge cases are synthetic."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import timedelta
from itertools import permutations
from pathlib import Path
from unittest.mock import patch, Mock
from xml.sax.saxutils import escape

import editorial
import prepare_v7
import research as r

FIX = Path(__file__).parent / "fixtures"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


LATE = read(FIX / "lote_233627.json")
EARLY = read(FIX / "lote_174454.json")
DRAFTS = read(FIX / "roteiros.json")
NOW = r.parse_date(LATE[0]["created_at"])
THEN = r.parse_date(EARLY[0]["created_at"])


def rss(row):
    return ("<rss><channel><item>" + "".join(
        f"<{k}>{escape(row[v])}</{k}>" for k, v in
        [("title", "title"), ("description", "description"), ("link", "link"), ("pubDate", "published_at")]
    ) + "</item></channel></rss>").encode()


def replay(root, rows, now=NOW, limit=5):
    config = read(FIX / "config.json")
    config["channel"]["max_queue_items_per_run"] = limit
    config["feeds"] = [dict(name=x["source"], category=x["category"], url=str(n)) for n, x in enumerate(rows)]
    r.write_json(root / "topics.json", config)
    with patch.object(r, "fetch", side_effect=lambda url: rss(rows[int(url)])), redirect_stdout(io.StringIO()):
        return r.main(root, now)


def as_item(row):
    return r.article(dict(row, published_at=r.parse_date(row["published_at"])))


class Batch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.seen = self.root / "seen.json"

    def test_real_hashes_and_scores(self):
        for row in LATE:
            self.assertEqual(row["id"].split("-")[-1], r.title_id(row["title"]))
            self.assertEqual(row["score"], r.score_item(as_item(row), NOW))

    def test_only_the_iss_pair_matches(self):
        matches = [(i, j) for i, a in enumerate(LATE) for j, b in enumerate(LATE)
                   if i < j and r.same_event(as_item(a), as_item(b))]
        self.assertEqual(matches, [(0, 2)])

    def test_roman_december_eight(self):
        rows = read(FIX / "roman_0812.json")
        matches = [(i, j) for i, a in enumerate(rows) for j, b in enumerate(rows)
                   if i < j and r.same_event(as_item(a), as_item(b))]
        self.assertEqual(matches, [(0, 3)])
        paths = replay(self.root, rows, r.parse_date(rows[0]["created_at"]))
        self.assertEqual(len(paths), 4)
        self.assertEqual(sum(len(read(p)["sources"]) for p in paths), 5)

    def test_empty_summaries_and_portuguese(self):
        a, b = [dict(as_item(LATE[i]), description="") for i in (0, 2)]
        self.assertTrue(r.same_event(a, b))
        pt = dict(b, title="NASA agenda caminhadas espaciais de emergência após falha na refrigeração da ISS")
        self.assertTrue(r.same_event(as_item(LATE[0]), pt))

    def test_atom_namespace_and_legacy_url(self):
        row = LATE[0]
        xml = f'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>{row["title"]}</title><link href="{row["link"]}"/><updated>{row["published_at"]}</updated></entry></feed>'
        self.assertEqual(r.parse_feed(xml.encode(), {})[0]["link"], row["link"])
        path = self.root / f'job_{row["id"]}.json'
        r.write_json(path, dict(row, status="ready_for_production", source_url=row["link"], summary=row["description"]))
        self.assertEqual(replay(self.root, [LATE[2]]), [])
        self.assertEqual(len(read(path)["sources"]), 2)

    def test_late_batch_and_sources(self):
        jobs = list(map(read, replay(self.root, LATE)))
        self.assertEqual(len(jobs), 4)
        self.assertEqual({j["id"] for j in jobs}, {LATE[n]["id"] for n in (0, 1, 3, 4)})
        iss, = [j for j in jobs if len(j["sources"]) == 2]
        self.assertEqual(iss["source"], "NASA News")
        self.assertEqual(iss["source_url"], LATE[0]["link"])
        self.assertEqual(iss["sources"], [dict(name=LATE[i]["source"], url=LATE[i]["link"]) for i in (0, 2)])
        self.assertEqual(len(read(self.seen)), 5)

    def test_all_120_orders(self):
        expected = None
        for rows in permutations(LATE):
            with tempfile.TemporaryDirectory() as temp:
                state = [p.read_bytes() for p in replay(Path(temp), rows)]
            expected = expected or state
            self.assertEqual(state, expected)

    def test_does_not_cut_before_grouping(self):
        jobs = list(map(read, replay(self.root, LATE, limit=4)))
        self.assertIn(LATE[3]["id"], {j["id"] for j in jobs})
        self.assertEqual(len(jobs), 4)

    def test_keep_processing_sources_after_top_four(self):
        rows = LATE + [dict(LATE[2], source="Secondary", link="https://extra.example/space")]
        jobs = list(map(read, replay(self.root, rows)))
        self.assertEqual(max(len(j["sources"]) for j in jobs), 3)

    def test_same_day_two_real_runs(self):
        self.assertEqual(len(replay(self.root, EARLY, THEN)), 4)
        self.assertEqual(replay(self.root, LATE), [])
        self.assertEqual(len(read(self.seen)), 4)
        self.assertFalse({r.title_id(x["title"]) for x in LATE} & read(self.seen).keys())

    def test_legacy_already_over_limit(self):
        for row in EARLY:
            r.write_json(self.root / ("job_" + row["id"] + ".json"),
                         dict(row, status="ready_for_production", source_url=row["link"], summary=row["description"]))
        self.assertEqual(replay(self.root, LATE), [])
        self.assertEqual(len(list(self.root.glob("job_*.json"))), 5)

    def test_sparse_run_fill_and_update(self):
        path, = replay(self.root, LATE[:1])
        self.assertEqual(len(replay(self.root, LATE[1:])), 3)
        self.assertEqual(len(read(path)["sources"]), 2)
        self.assertEqual(len(read(self.seen)), 5)

    def test_late_source_preserves_existing_script(self):
        path, = replay(self.root, [LATE[2]])
        job = read(path)
        job.update(status="ready_for_production", script="Manter esta narração.")
        r.write_json(path, job)
        self.assertFalse(replay(self.root, [LATE[0]]))
        self.assertEqual(read(path)["script"], job["script"])
        self.assertEqual(len(read(path)["sources"]), 2)

    def test_new_source_after_quota_is_full(self):
        paths = replay(self.root, [LATE[i] for i in (0, 1, 3, 4)])
        self.assertEqual(len(paths), 4)
        self.assertFalse(replay(self.root, [LATE[2]]))
        self.assertEqual(sum(len(read(p)["sources"]) for p in paths), 5)
        self.assertEqual(len(read(self.seen)), 5)

    def test_next_day_rewording_and_distinct_replacement(self):
        replay(self.root, LATE[:1])
        next_day = NOW + timedelta(hours=5)
        other = dict(LATE[2], title="Emergency spacewalks for the ISS after a cooling system failure")
        paths = replay(self.root, [other] + EARLY, next_day)
        self.assertEqual(len(paths), 4)
        self.assertTrue(all(read(p)["source_url"] != other["link"] for p in paths))
        self.assertEqual(len(read(self.seen)), 6)

    def test_immutable_completed_job(self):
        path, = replay(self.root, LATE[:1])
        r.write_json(path, dict(read(path), status="completed"))
        before = path.read_bytes()
        self.assertFalse(replay(self.root, [LATE[2]]))
        self.assertEqual(before, path.read_bytes())

    def test_replay_idempotent_and_recovery(self):
        paths = replay(self.root, LATE)
        before = [p.read_bytes() for p in paths]
        self.seen.unlink()
        self.assertFalse(replay(self.root, LATE))
        self.assertEqual(len(read(self.seen)), 5)
        self.assertEqual(before, [p.read_bytes() for p in paths])
        self.assertFalse(replay(self.root, LATE, NOW + timedelta(days=1)))

    def test_local_midnight(self):
        replay(self.root, EARLY, THEN)
        self.assertFalse(replay(self.root, LATE, r.parse_date("2026-12-23T02:59:59Z")))
        self.assertEqual(len(replay(self.root, LATE, r.parse_date("2026-12-23T03:00:00Z"))), 4)

    def test_limits_and_backfill(self):
        self.assertEqual(len(replay(self.root, LATE, limit=0)), 0)
        self.assertEqual(len(replay(self.root, LATE, limit=2)), 2)
        self.assertEqual(len(replay(self.root, LATE, limit=5)), 2)
        self.assertFalse(replay(self.root, EARLY))
        self.assertEqual(len(replay(self.root, EARLY, NOW + timedelta(days=1))), 4)

    def test_url_tracking_and_distinct_ids(self):
        main = LATE[0]["link"]
        self.assertEqual(r.canonical_url(main), r.canonical_url(main.rstrip("/") + "?utm_source=x#part"))
        self.assertNotEqual(r.canonical_url(main+"?id=1"), r.canonical_url(main+"?id=2"))
        other = dict(LATE[0], title="Entirely rewritten headline", link=main+"?fbclid=123")
        paths = replay(self.root, [LATE[0], other, other])
        self.assertEqual(len(paths), 1)
        self.assertEqual(len(read(paths[0])["sources"]), 1)
        self.assertEqual(len(read(self.seen)), 2)

    def test_different_events_and_window(self):
        for a, b in [
            ("Artemis II rocket tanking test at Kennedy", "Artemis III rocket tanking test at Kennedy"),
            ("NASA schedules emergency spacewalks for ISS cooling pump", "NASA schedules emergency spacewalks for ISS solar panels"),
            ("SpaceX delays orbital launch from Florida", "SpaceX cancels orbital launch from Florida"),
        ]:
            self.assertFalse(r.same_event(as_item(dict(LATE[0], title=a)), as_item(dict(LATE[2], title=b))))
        other = dict(as_item(LATE[2]), published_at=NOW + timedelta(days=5))
        self.assertFalse(r.same_event(as_item(LATE[0]), other))

    def test_real_techcrunch_consciousness_is_not_mit_robot_adam(self):
        tc = read(FIX / "techcrunch_2312.json")
        self.assertEqual(r.title_id(tc["title"]), "7a52bbcb2e881fa2")
        self.assertFalse(r.same_event(as_item(LATE[3]), as_item(tc)))
        path, = replay(self.root, [LATE[3]])
        before = path.read_bytes()
        self.assertEqual(len(replay(self.root, [tc], NOW + timedelta(hours=18))), 1)
        self.assertEqual(before, path.read_bytes())

    def test_same_generic_questions_and_boilerplate_do_not_merge(self):
        tc = read(FIX / "techcrunch_2312.json")
        desc = "It is not a new research report about science. Researchers ask questions."
        a = as_item(dict(tc, description=desc))
        b = as_item(dict(LATE[3], description=desc))
        self.assertFalse(r.same_event(a, b))

    def test_full_day_does_not_mark_unrelated_news_as_seen(self):
        tc = read(FIX / "techcrunch_2312.json")
        paths = replay(self.root, LATE)
        before = [p.read_bytes() for p in paths] + [self.seen.read_bytes()]
        self.assertFalse(replay(self.root, [tc]))
        self.assertEqual(before, [p.read_bytes() for p in paths] + [self.seen.read_bytes()])

    def test_generic_paraphrases(self):
        a = dict(LATE[0], title="Falcon rocket launch delayed by strong winds", description="")
        b = dict(LATE[2], title="Strong winds delay Falcon rocket launch", description="")
        self.assertTrue(r.same_event(as_item(a), as_item(b)))

    def test_persistent_exact_seen_and_invalid_state(self):
        key = r.title_id(LATE[1]["title"])
        r.write_json(self.seen, {key: THEN.isoformat()})
        self.assertEqual(len(replay(self.root, LATE)), 3)
        self.assertEqual(read(self.seen)[key], THEN.isoformat())
        self.seen.write_text("{", encoding="utf-8")
        with self.assertRaises(ValueError):
            replay(self.root, LATE)
        self.assertEqual(self.seen.read_text(), "{")

    def test_old_future_seo_and_missing_date(self):
        bad = [dict(LATE[0], published_at=d) for d in ("", "2026-12-01", "2026-12-24")]
        bad.append(dict(LATE[0], title="Top 10 best reviews 2026"))
        self.assertFalse(replay(self.root, bad))
        self.assertFalse(self.seen.exists())

    def test_v7_real_drafts(self):
        for path in replay(self.root, LATE):
            self.assertEqual(read(path)["status"], "pending_editorial")
            self.assertTrue(prepare_v7.prepare(path, DRAFTS))
            job = read(path)
            self.assertEqual(job["status"], "ready_for_production")
            self.assertEqual(editorial.validate_job(job), [])
            self.assertEqual(job["production"]["version"], "7.0")
            self.assertEqual(job["production"]["publishing_status"], "disabled_by_default")
            self.assertEqual(len(job["scene_plan"]), 8)
            self.assertEqual(sum(s["duration_seconds"] for s in job["scene_plan"]), 45)
            self.assertEqual(job["script"], " ".join(s["voice_line"] for s in job["scene_plan"]))
            self.assertEqual({f["source_url"] for f in job["editorial_facts"]}, {s["url"] for s in job["sources"]})
            self.assertFalse(prepare_v7.prepare(path, DRAFTS))

    def test_reject_invalid_draft_or_missing_evidence(self):
        path, = replay(self.root, [LATE[0], LATE[2]])
        key = r.title_id(LATE[0]["title"])
        before = path.read_bytes()
        self.assertFalse(prepare_v7.prepare(path, {}))
        for bad in (dict(DRAFTS[key], scene_plan=[]), dict(DRAFTS[key], facts=[]),
                    dict(DRAFTS[key], title=LATE[0]["title"])):
            with self.assertRaises(editorial.EditorialError):
                prepare_v7.prepare(path, {key: bad})
        self.assertEqual(path.read_bytes(), before)

    def test_mock_model_gets_both_sources(self):
        path, = replay(self.root, [LATE[0], LATE[2]])
        backend = Mock()
        backend.generate.return_value = DRAFTS[r.title_id(LATE[0]["title"])]
        self.assertTrue(prepare_v7.prepare(path, {}, backend))
        evidence = backend.generate.call_args.args[0]["evidence_text"]
        for n in (0, 2):
            self.assertIn(LATE[n]["description"], evidence)


if __name__ == "__main__":
    unittest.main()
