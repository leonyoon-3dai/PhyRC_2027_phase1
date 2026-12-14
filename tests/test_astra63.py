"""CPU-only compatibility checks. No model or Docker is invoked."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

import numpy as np

from participant.collection import codex_actor
from participant.score_first import astra63 as a


class Astra63Test(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.binary = next(key for key, version in a.CLI.items() if version == "codex-cli 0.177.4")
        self.choice = {"action": [[0.] * 9 for _ in range(2)], "steps": 20, "observation": "table"}

    def test_isolated_allowlist_and_pin(self):
        actor = a.adapter(self.binary)
        self.assertEqual(actor.SUPPORTED_MODEL_EFFORTS, {(a.MODEL, "ultra")})
        self.assertEqual(actor.SUPPORTED_CLI, "codex-cli 0.177.4")
        self.assertNotIn((a.MODEL, "ultra"), codex_actor.SUPPORTED_MODEL_EFFORTS)
        self.assertEqual(codex_actor.SUPPORTED_CLI, "codex-cli 0.166.0")
        with self.assertRaises(KeyError):
            a.adapter("unreviewed")

    def test_public_state(self):
        frame = self.root / "frame.npz"
        data = {name: np.zeros(shape, dtype) for name, (shape, dtype) in a.FIELDS.items()}
        data["rgb"] = np.zeros((3, 256, 256, 3), np.uint8)
        data["previous_action"][:, 8] = (1, -1)
        np.savez(frame, **data)
        images, state = a.public_inputs(frame, self.root)
        self.assertEqual(len(images), 3)
        self.assertEqual(sum(np.size(v) for v in state.values()), 32)
        self.assertEqual(state["previous_gripper_action"], [1., -1.])
        self.assertNotIn("previous_action", state)
        np.savez(frame, **data, seed=42)
        with self.assertRaises(ValueError):
            a.public_inputs(frame, self.root)
        data["joint_position"][0, 4] = np.nan
        np.savez(frame, **data)
        with self.assertRaises(ValueError):
            a.public_inputs(frame, self.root)

    def test_strict_choice(self):
        a.check_choice(self.choice)
        for changes in ({"steps": True}, {"steps": 0}, {"steps": 21}, {"steps": 1.5},
                        {"observation": None}, {"action": [[0] * 9]}, {"tool": "x"}):
            with self.assertRaises(ValueError):
                a.check_choice({**self.choice, **changes})
        for x in (True, "1", np.nan, np.inf, -1.000000001, 1.1):
            self.choice["action"][1][0] = x
            with self.assertRaises(ValueError):
                a.check_choice(self.choice)

    def fixture(self):
        actor = self.root / "actor"
        session = str(uuid.uuid4())
        home = actor / "codex_home"
        events = actor / "actor_events"
        events.mkdir(parents=True)
        (home / "sessions").mkdir(parents=True)
        trace = home / "sessions" / "rollout.jsonl"
        record = dict(dispatched=0, same_session=True, credentials_removed=True, requested_model=a.MODEL,
                      effort=a.EFFORT, cli_version=a.CLI[self.binary], binary_sha256=self.binary,
                      examples_sha256=a.EXAMPLES_SHA256, prefix_sha256=a.PREFIX_SHA256,
                      turns=[dict(step=i) for i in range(3)])
        (self.root / "probe.json").write_text(json.dumps(record))
        with trace.open("w") as stream:
            for i in range(3):
                turn_id = str(uuid.uuid4())
                usage = dict(input_tokens=100 + 10 * i)
                lines = [dict(type="thread.started", thread_id=session), dict(type="turn.started"),
                         dict(type="item.completed", item={"type": "agent_message"}),
                         dict(type="turn.completed", usage=usage)]
                (events / f"{i:06d}.jsonl").write_text("\n".join(map(json.dumps, lines)))
                (home / f"decision-{i:06d}.json").write_text(json.dumps(self.choice))
                context = dict(model=a.MODEL, effort=a.EFFORT, turn_id=turn_id)
                token = dict(thread_id=session, model=a.MODEL, turn_id=turn_id, response_id=str(i),
                             thread_token_usage=usage)
                print(json.dumps(dict(type="turn_context", payload=context)), file=stream)
                print(json.dumps(dict(type="token_usage_record", payload=token)), file=stream)
        return trace, events / "000001.jsonl"

    def test_model_evidence(self):
        trace, _ = self.fixture()
        result = a.verify_probe(self.root, self.binary)
        self.assertEqual([t["cli_usage_model"] for t in result["turns"]], [a.MODEL] * 3)
        self.assertIsNone(result["turns"][0]["response_model"])
        lines = trace.read_text().splitlines()
        for index, change in [(2, {"effort": "low"}), (3, {"model": "other"}), (3, {"response_id": ""}),
                              (3, {"thread_id": "other"}), (3, {"turn_id": "other"}),
                              (3, {"thread_token_usage": {"input_tokens": 200}})]:
            changed = lines.copy()
            row = json.loads(changed[index])
            row["payload"].update(change)
            changed[index] = json.dumps(row)
            trace.write_text("\n".join(changed))
            with self.assertRaises(ValueError):
                a.verify_probe(self.root, self.binary)
        trace.write_text("\n".join(lines[:-1]))
        with self.assertRaises(ValueError):
            a.verify_probe(self.root, self.binary)

    def test_reject_tools_errors_switch_or_credentials(self):
        _, event = self.fixture()
        original = event.read_text()
        for old, new in (("agent_message", "command_execution"), ("agent_message", "error"),
                         ("turn.completed", "turn.failed")):
            event.write_text(original.replace(old, new))
            with self.assertRaises(codex_actor.ActorError):
                a.verify_probe(self.root, self.binary)
        event.write_text(original.replace('"turn.completed"', '"turn.completed", "model": "other"'))
        with self.assertRaises(ValueError):
            a.verify_probe(self.root, self.binary)
        event.write_text(original)
        (self.root / "actor/codex_home/auth.json").touch()
        with self.assertRaises(ValueError):
            a.verify_probe(self.root, self.binary)

    def test_live_failure_marker_and_no_action(self):
        self.fixture()
        box = self.root / "mailbox"
        box.mkdir()
        (box / "0000.npz").touch()
        launch = dict(model="astra63", stage=3, seed=18207, steps=1200, instruction=a.INSTRUCTION,
                      prefix_sha256=a.PREFIX_SHA256, examples_sha256=a.EXAMPLES_SHA256)
        (self.root / "launch.json").write_text(json.dumps(launch))
        real_digest = a.digest
        binary = self.root / "codex"
        with patch.object(a, "digest", lambda p: self.binary if p == binary else real_digest(p)), \
             patch.object(a, "adapter") as adapter, patch.object(a, "decide", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                a.run(box, self.root / "private", binary, a.BASE / "examples-A.json", self.root)
            adapter.return_value.Actor.return_value.__exit__.assert_called_once()
        self.assertEqual(list(box.glob("*.json")), [box / "actor-error.json"])
        self.assertEqual(json.loads((box / "actor-error.json").read_text()), {"error": "TimeoutError"})

    def test_probe_never_writes_actions(self):
        box = self.root / "mailbox"
        box.mkdir()
        for i in (0, 8, 13):
            (box / f"{i:04d}.npz").touch()
        launch = dict(model="astra", stage=3, seed=18207, steps=1200, instruction=a.INSTRUCTION,
                      prefix_sha256=a.PREFIX_SHA256, examples_sha256=a.EXAMPLES_SHA256)
        (self.root / "launch.json").write_text(json.dumps(launch))
        real_digest = a.digest
        binary = self.root / "codex"
        with patch.object(a, "digest", lambda p: self.binary if p == binary else real_digest(p)), \
             patch.object(a, "adapter") as adapter, patch.object(a, "decide", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                a.run(box, self.root / "private", binary, a.BASE / "examples-A.json")
            adapter.return_value.Actor.return_value.__exit__.assert_called_once()
            with self.assertRaises(ValueError):
                a.run(box, self.root / "private2", binary, a.BASE / "examples-A.json", self.root)
        self.assertEqual(list(box.glob("*.json")), [])


if __name__ == "__main__":
    unittest.main()
