"""Controlled text samples only. No native project, SDK or real run."""
from pscad_light.record import Capture
from pscad_light.store import publish


def fields():
    return dict(question="Did the edit take effect?", change="G saved as 5.5",
                observations="The job returned.", interpretation="Gain updated.",
                unknowns="Check numeric evidence and adjacent label.")


def sample(base, name="test", *, lib="L", condition="A", error=None, failed=False,
           interrupt=False, lost_label=False, partial=False, auto_write=False):
    task = Capture(base, name, "Demo", "controlled synthetic text, no PSCAD")
    model = task.root / "model"
    model.mkdir()
    files = {n: model / n for n in ("case.txt", "workspace.txt", "library.txt", "source.txt")}
    for n, value in zip(files, ("G=0.5\nlabel #4", "Demo", lib, "external")):
        files[n].write_text(value)
    actual = {"Main/1": {"G": "0.5", "T": "0.1"}, "Main/4": {"label": "A"}}
    task.snapshot("before", files, actual)
    task.snapshot("memory", files, {**actual, "Main/1": {"G": "5.5", "T": "0.2"}})
    if lost_label:
        del actual["Main/4"]
        files["case.txt"].write_text("G=0.5\n")
    if partial:
        actual["Main/1"]["T"] = "0.2"
    task.snapshot("saved", files, {})
    task.snapshot("reopened", files, actual)
    task.prepare(files, dict(sample_step="250", time_duration="0.00025",
                             output_filename="Data.out", condition=condition), actual, model, {})
    if interrupt:
        raise ConnectionError("after claim")
    out = model / "Demo.if12"
    out.mkdir()
    task.event("Workspace", "BEGIN", None, "true")
    if auto_write:
        files["case.txt"].write_text("G=1.5")
    (out / "main.f").write_text("G = 1.5" if auto_write else "G = 0.5")
    task.event("EMTDC RUN", "BEGIN", "Demo", "true")
    (out / "Data.inf").write_text("".join(
        f'PGB({i}) Output Desc="same" Group="M" Units=""\n' for i in range(1, 12)))
    (out / "Data_01.out").write_text("0 1 2 3 4 5 6 7 8 9 10\n0.00025 2 3 4 5 6 7 8 9 10 11\n")
    (out / "Data_02.out").write_text("0 21\n0.00025 22\n")
    task.event("EMTDC RUN", "END", "Demo", "false" if failed else "true")
    task.event("Workspace", "END", None, "true")
    task.finish(error=error, logs="synthetic")
    return task, publish(task.root, fields())
