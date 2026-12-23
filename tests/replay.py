"""Run with the isolated interpreter, -I -B, outside the checkout."""
import ast
import asyncio
import hashlib
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import sys

import pscad_light
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


PROBE = r"""
import sys, atexit, runpy, json
activity = []
listeners = []
def hook(event, args):
    if event in ('socket.connect', 'socket.bind','subprocess.Popen','os.system'):
        frame = sys._getframe(1)
        stack = []
        while frame and len(stack) < 5:
            stack.append(frame.f_code.co_name)
            frame = frame.f_back
        activity.append([event,str(args[1:2]),stack])
        if event == 'socket.bind':
            listeners.append(args[0])
        if event == 'socket.connect':
            assert any(s.fileno() >= 0 and s.getsockname() == args[1] for s in listeners)
            assert args[1][0] == '127.0.0.1'
    if event == 'open' and 'pipe\\' in str(args[0]).lower():
        activity.append(['pipe',str(args[0])])
sys.addaudithook(hook)
@atexit.register
def report():
    loaded = sorted(m for m in sys.modules if m.startswith(('pscad','mhrc','mhi')))
    print('audit',json.dumps([loaded,activity]),file=sys.stderr)
runpy.run_module('pscad_light',run_name='__main__')
"""


def graph():
    assert importlib.util.find_spec("pscad_mcp") is None
    root = Path(pscad_light.__file__).parent
    assert (root / "skills/pscad-sdk-edit/SKILL.md").is_file()
    print(importlib.metadata.requires("pscad-light"))
    for f in sorted(root.glob("*.py")):
        edges = set()
        for node in ast.walk(ast.parse(f.read_bytes())):
            if isinstance(node, ast.ImportFrom):
                edges.update([node.module] if node.module else [n.name for n in node.names])
            if isinstance(node, ast.Import):
                edges.update(n.name for n in node.names)
        assert not any(s.startswith(("pscad_mcp", "mhrc", "_host", "_sdk_host", "writeback")) for s in edges)
        print(f.stem, sorted(edges))


async def replay(root, revision, instrument):
    def hashes():
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.iterdir()}

    baseline = hashes()
    mode = ["-c", PROBE] if instrument else ["-m", "pscad_light"]
    server = StdioServerParameters(command=sys.executable,
        args=["-I", "-B", *mode, "serve", str(root), revision])
    async with stdio_client(server) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tools = await client.list_tools()
        assert {t.name for t in tools.tools} == {"notebook", "experiment", "waveform", "evidence"}
        for tool in tools.tools:
            assert tool.annotations is not None
            assert tool.annotations.read_only_hint is True
            assert tool.annotations.open_world_hint is False

        async def query(tool, **kw):
            answer = await client.call_tool(tool, kw)
            assert not answer.is_error, answer.content
            return answer.structured_content

        note = await query("notebook")
        job = note["ref"]["job_id"]
        receipt = await query("experiment", job_id=job)
        assert receipt["waveform_job"] == job and not receipt["missing_or_changed"]
        assert (await client.call_tool("experiment", {"job_id": "other"})).is_error
        assert (await client.call_tool("evidence", dict(job_id=job, section="compiled",
                name="missing.f"))).is_error
        assert (await client.call_tool("evidence", dict(job_id=job, section="model",
                name="../job.json", stage="before"))).is_error
        assert (await client.call_tool("publish", {})).is_error
        record = receipt["record"]
        source = next(n for n in record["compiled"] if n.lower().endswith("/main.f"))
        await query("evidence", job_id=job, section="compiled", name=source)
        if record["origin"].startswith("controlled"):
            assert "5.5" in note["fields"]["change"]
            assert receipt["stages"]["reopened"]["facts"]["Main/1"]["G"] == "0.5"
            assert (await query("evidence", job_id=job, section="compiled",
                                name=source))["lines"] == ["G = 0.5"]
            series = await query("waveform", job_id=job, pgb=[1, 11])
            assert series["rows"] == [["0","1","21"],["0.00025","2","22"]]
        else:
            index = receipt["native"]["index"]
            await query("evidence", job_id=job, section="index", name=index + "x")
            diff = await query("evidence", job_id=job, section="model", stage="dispatch",
                               compare_to="after", name=record["project"] + ".pscx")
            print("disk diff lines", diff["total_lines"])
            selected = [2, 3, 4]
            raw = (root / (record["outputs"][index[:-4] + "_01.out"] + ".blob")).read_bytes()
            expected = [line.split() for line in raw.decode("ascii").splitlines()[1:]]
            actual = []
            for start in range(0, len(expected), 100):
                page = await query("waveform", job_id=job, pgb=selected, offset=start)
                assert page["waveform_job"] == job
                actual.extend(page["rows"])
            assert len(actual) == len(expected) == 801
            assert actual == [[row[i] for i in [0, *selected]] for row in expected]
            print("rows", len(actual), "PGB", selected, "matches", len(actual)*len(selected))
        print(job, receipt["input_status"])
    assert hashes() == baseline


if __name__ == "__main__":
    graph()
    asyncio.run(replay(Path(sys.argv[1]).resolve(), sys.argv[2], "--audit" in sys.argv))
