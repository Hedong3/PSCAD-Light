"""Zero-PSCAD quickstart using a temporary synthetic X4-format archive."""

import json
from pathlib import Path
import sys
import tempfile

try:
    from pscad_light.record import Capture
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from pscad_light.record import Capture
from pscad_light.review import Review
from pscad_light.store import publish


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="pscad-light-quickstart-") as tmp:
        task = Capture(Path(tmp), "demo", "Demo", "synthetic quickstart, no PSCAD")
        model = task.root / "model"
        model.mkdir()
        case = model / "case.pscx"
        inputs = {"case.pscx": case}
        case.write_text("G=0.5\n", encoding="utf-8")
        task.snapshot("before", inputs, {"Main/1": {"G": "0.5"}})
        case.write_text("G=1.0\n", encoding="utf-8")
        after = {"Main/1": {"G": "1.0"}}
        for stage in ("memory", "saved", "reopened"):
            task.snapshot(stage, inputs, after)
        settings = {"sample_step": "250", "time_duration": "0.00025", "output_filename": "Data.out"}
        task.prepare(inputs, settings, after, model, {})
        out = model / "Demo.if12"
        out.mkdir()
        task.event("Workspace", "BEGIN", None, "true")
        (out / "main.f").write_text("G = 1.0\n", encoding="utf-8")
        task.event("EMTDC RUN", "BEGIN", "Demo", "true")
        (out / "Data.inf").write_text(
            "".join(f'PGB({i}) Output Desc="ch{i}" Group="M" Units=""\n' for i in range(1, 12)),
            encoding="utf-8",
        )
        (out / "Data_01.out").write_text(
            "0 1 2 3 4 5 6 7 8 9 10\n0.00025 2 3 4 5 6 7 8 9 10 11\n", encoding="utf-8"
        )
        (out / "Data_02.out").write_text("0 21\n0.00025 22\n", encoding="utf-8")
        task.event("EMTDC RUN", "END", "Demo", "true")
        task.event("Workspace", "END", None, "true")
        task.finish(logs="synthetic quickstart ok")
        pin = publish(task.root, {
            "question": "Did synthetic gain update?",
            "change": "G 0.5 -> 1.0",
            "observations": "2 synthetic samples written.",
            "interpretation": "Demo archive verified.",
            "unknowns": "No real PSCAD solver run.",
        })
        review = Review(task.root, pin)
        note = review.notebook()
        job_id = note["ref"]["job_id"]
        exp = review.experiment(job_id)
        wave = review.waveform(job_id, [1, 11], summary=True)
        print(json.dumps({
            "notebook": {"revision": note["revision"], "ref": note["ref"], "fields": note["fields"]},
            "experiment": {k: exp[k] for k in ("input_status", "waveform_job", "missing_or_changed")},
            "waveform": {k: wave[k] for k in ("pgb", "total", "stats")},
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
