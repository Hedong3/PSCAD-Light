"""Zero-PSCAD quickstart using a temporary synthetic X4-format archive."""
import json
from pathlib import Path
import tempfile

from pscad_light.record import Capture
from pscad_light.review import Review
from pscad_light.store import publish


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="pscad-light-quickstart-") as tmp:
        root = Path(tmp)
        task = Capture(root, "demo", "Demo", "synthetic quickstart, no PSCAD")
        model = task.root / "model"
        model.mkdir()
        inputs = {"case.pscx": model / "case.pscx"}
        inputs["case.pscx"].write_text("G=0.5\n", encoding="utf-8")
        before = {"Main/1": {"G": "0.5"}}
        after = {"Main/1": {"G": "1.0"}}
        task.snapshot("before", inputs, before)
        inputs["case.pscx"].write_text("G=1.0\n", encoding="utf-8")
        task.snapshot("memory", inputs, after)
        task.snapshot("saved", inputs, after)
        task.snapshot("reopened", inputs, after)
        task.prepare(
            inputs,
            {"sample_step": "250", "time_duration": "0.00025", "output_filename": "Data.out"},
            after, model, {},
        )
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
            "experiment": {"input_status": exp["input_status"], "waveform_job": exp["waveform_job"],
                           "missing_or_changed": exp["missing_or_changed"]},
            "waveform": {"pgb": wave["pgb"], "total": wave["total"], "stats": wave["stats"]},
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
