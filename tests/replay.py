"""Run in the project root with python -B tests/replay.py <new-directory>."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_research import DRAFTS, EARLY, LATE, NOW, THEN, prepare_v7, read, replay


def run(dest):
    dest.mkdir(parents=True, exist_ok=False)
    late, day = dest / "isolado", dest / "dia"
    late.mkdir()
    day.mkdir()
    jobs = replay(late, LATE)
    for p in jobs:
        if not prepare_v7.prepare(p, DRAFTS):
            raise RuntimeError(p.name)
        job = read(p)
        print(job["id"], job["title"], len(job["sources"]), job["status"])
    print("Isolado |", len(jobs), "pautas |", len(read(late / "seen.json")), "títulos registrados")
    print("Dia | primeira rodada", len(replay(day, EARLY, THEN)), "| segunda", len(replay(day, LATE, NOW)))
    print("Repetição do lote isolado |", len(replay(late, LATE)), "novas pautas")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    run(Path(sys.argv[1]))
