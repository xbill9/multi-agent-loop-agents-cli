"""Offline: the renderer turns each spec into valid Python, and fails loudly on template drift."""

import ast
import unittest
from pathlib import Path

import yaml

from loopgen import render

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = '''import os
MODEL = "gemini-4-hydrogen"


def get_weather(query: str) -> str:
    return ""


root_agent = Agent(name="x", model=MODEL, tools=[get_weather])

_plugins = []
app = App(root_agent=root_agent, name="app", plugins=_plugins)
'''


def leaves():
    loop = yaml.safe_load((ROOT / "specs/loop.yaml").read_text())
    out = {}
    for rel in loop["agents"]:
        s = yaml.safe_load((ROOT / rel).read_text())
        out[s["name"]] = s
    return loop, out


class RenderTest(unittest.TestCase):
    def test_leaves_parse_and_drop_demo(self):
        _, specs = leaves()
        for name, spec in specs.items():
            src = render.patch_agent_py(TEMPLATE, "m-1", render.leaf_agent_block(spec))
            ast.parse(src)
            self.assertNotIn("get_weather", src, name)
            self.assertIn('MODEL = "m-1"', src)
            self.assertIn(f'name="{name}"', src)
            self.assertIn("_plugins = []", src)

    def test_judge_schema(self):
        _, specs = leaves()
        block = render.leaf_agent_block(specs["judge"])
        self.assertIn('status: Literal["pass", "fail"]', block)
        self.assertIn("output_schema=JudgeFeedback", block)

    def test_orchestrator(self):
        loop, specs = leaves()
        block = render.orchestrator_block(loop["orchestrator"], specs, loop["local_ports"])
        ast.parse("import os\n" + block)
        self.assertIn("max_iterations=3", block)
        self.assertIn("sub_agents=[researcher, judge, research_loop_exit]", block)
        self.assertIn('save_output("judge_feedback")', block)

    def test_unknown_agent_rejected(self):
        loop, specs = leaves()
        orch = {**loop["orchestrator"], "pipeline": {"name": "p", "steps": [{"agent": "nobody"}]}}
        with self.assertRaises(ValueError):
            render.orchestrator_block(orch, specs, loop["local_ports"])

    def test_template_drift(self):
        with self.assertRaises(render.TemplateDrift):
            render.patch_agent_py("MODEL = \"x\"\nroot_agent = 1\n", "m", "block")

    def test_eval_code_metrics_define_evaluate(self):
        _, specs = leaves()
        for name, spec in specs.items():
            for m in (spec.get("evals") or {}).get("metrics", []):
                ns = {}
                exec(m["code"], ns)
                self.assertTrue(callable(ns.get("evaluate")), f"{name}/{m['name']}")

    def test_judge_metric(self):
        _, specs = leaves()
        ns = {}
        exec(specs["judge"]["evals"]["metrics"][0]["code"], ns)
        ref = {"role": "model", "parts": [{"text": '{"status": "fail", "feedback": ""}'}]}
        self.assertEqual(ns["evaluate"]({"reference": ref, "response": {"parts": [{"text": '{"status":"fail","feedback":"x"}'}]}})["score"], 1.0)
        self.assertEqual(ns["evaluate"]({"reference": ref, "response": {"parts": [{"text": '{"status":"pass","feedback":"x"}'}]}})["score"], 0.0)


if __name__ == "__main__":
    unittest.main()
