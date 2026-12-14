"""Offline V9 host tests. No CLI, credentials, subprocess, simulator or file writes."""
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

from participant.score_first import v9_host as host


CHOICE = dict(right_bias_mm=0, mid_height_mm=55, stand_off_mm=160, width_mm=385, right_lead_mm=30, right_high_mm=-55,
              r0_roll_deg=62, r1_roll_deg=-62, duration_ticks=60, method="tilt")
MODEL = "gpt-6.3-astra"
PIN = next(key for key, version in host.astra63.CLI.items() if version == "codex-cli 0.177.4")
PRIVATE = Path("/tmp/v9-host-test/mock-private")


class TestHost(unittest.TestCase):
    def setUp(self):
        def replace(obj, name, **kwargs):
            p = patch.object(obj, name, **kwargs)
            self.addCleanup(p.stop)
            return p.start()

        replace(host, "event_evidence", return_value="0"*64)
        self.factory = replace(host.codex_actor, "Actor")
        self.binary = replace(host.codex_actor, "project_binary", return_value=Path("/mock/cli"))
        self.digest = replace(host.astra63, "digest", return_value=PIN)
        self.mkdir = replace(Path, "mkdir")
        replace(host.codex_client.Image.Image, "save")
        replace(host.codex_client, "dump")
        replace(np, "savez_compressed")
        self.invoke = self.factory.return_value.__enter__.return_value.invoke
        self.invoke.side_effect = self.reply
        self.changes = {}
        self.obs = {k: np.zeros(shape, dtype) for k, (dtype, shape) in host.RGBD_FIELDS.items()}
        self.obs["depth"][1, 2, 3, 0] = .625
        self.obs["depth_valid"][1, 2, 3, 0] = True

    def reply(self, prompt, images, schema):
        i = self.invoke.call_count
        return {**dict(decision=CHOICE.copy(), session_id="private-session", model=MODEL, effort="ultra",
                       cli_version="codex-cli 0.177.4", cli_usage_model=MODEL, response_model=None,
                       prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
                       usage=dict(input_tokens=50*i, cached_input_tokens=20*i, cache_write_input_tokens=0,
                                  output_tokens=6*i, reasoning_output_tokens=i, total_tokens=56*i),
                       prompt=prompt, private_metadata="private-value"), **self.changes}

    def test_lazy_and_single_use(self):
        actor = host.Decisions(PRIVATE)
        with self.assertRaises(RuntimeError):
            actor.decide(self.obs, 0)
        with actor:
            pass
        self.mkdir.assert_not_called()
        self.binary.assert_not_called()
        self.factory.assert_not_called()
        with self.assertRaises(RuntimeError):
            actor.__enter__()
        with self.assertRaises(ValueError):
            host.Decisions(host.ROOT / "private")

    def test_first_request_after_turn_and_resume(self):
        with host.Decisions(PRIVATE) as actor:
            first = actor.decide(self.obs, 1040)
            self.changes["response_model"] = MODEL
            last = actor.decide(self.obs, 1799)
        self.binary.assert_called_once_with(host.ROOT)
        self.digest.assert_called_once_with(Path("/mock/cli"))
        self.factory.assert_called_once_with(PRIVATE / "actor", MODEL, "ultra", 360, binary_path=Path("/mock/cli"))
        self.factory.return_value.__exit__.assert_called_once()
        self.assertEqual(self.invoke.call_count, 2)
        self.assertEqual(first["step"], 1040)
        self.assertEqual(first["decision"], CHOICE)
        self.assertEqual(first["binary_sha256"], PIN)
        self.assertIsNone(first["response_model"])
        self.assertEqual(last["response_model"], MODEL)
        self.assertEqual(last["usage"]["input_tokens"], 100)
        self.assertEqual(set(last), {"step", "decision", "model", "effort", "cli_version", "binary_sha256",
                                     "cli_usage_model", "response_model", "prompt_sha256", "usage", "events_sha256"})
        self.assertNotIn("private", json.dumps(last))
        prompt, images, schema = self.invoke.call_args_list[0].args
        self.assertNotIn("seed", prompt.lower())
        self.assertNotIn(str(PRIVATE), prompt)
        self.assertIn("wearer's right is R1", prompt)
        packet = json.loads(prompt.removeprefix(host.PROMPT))
        self.assertEqual([x.stem for x in images], packet["rgb_image_order"])
        self.assertEqual(len(images), 5)
        self.assertEqual(packet["depth_16x16_grid_m"]["robot_0_wrist"][0][0], .625)
        self.assertIsNone(packet["depth_16x16_grid_m"]["robot_1_wrist"][0][0])
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(set(schema["properties"]), set(CHOICE))
        self.assertEqual(set(schema["required"]), set(CHOICE))

    def test_public_allowlist_and_every_shape_and_dtype(self):
        for key, (dtype, shape) in host.RGBD_FIELDS.items():
            for change in (np.zeros((*shape, 1), dtype), np.zeros(shape, np.int16)):
                with self.subTest(key=key, shape=change.shape, dtype=change.dtype), \
                        host.Decisions(PRIVATE) as actor, self.assertRaises(ValueError):
                    actor.decide({**self.obs, key: change}, 0)
        invalid = [dict(self.obs, seed=1), dict(self.obs, score=0),
                   {k: v for k, v in self.obs.items() if k != "joint_position"},
                   dict(self.obs, simulation_time_s=np.array(np.nan)),
                   dict(self.obs, previous_action=np.full((2, 9), 1.1, np.float32))]
        for obs in invalid:
            with host.Decisions(PRIVATE) as actor, self.assertRaises(ValueError):
                actor.decide(obs, 0)
        self.factory.assert_not_called()
        self.mkdir.assert_not_called()

    def test_step_and_replay_rejection(self):
        for step in (-1, 1800, 1.0, True):
            with host.Decisions(PRIVATE) as actor, self.assertRaises(ValueError):
                actor.decide(self.obs, step)
        self.factory.assert_not_called()
        for step in (12, 11):
            with host.Decisions(PRIVATE) as actor:
                actor.decide(self.obs, 12)
                with self.assertRaises(ValueError):
                    actor.decide(self.obs, step)
        self.assertEqual(self.invoke.call_count, 2)

    def test_closed_integer_schema(self):
        for key, (lo, hi) in host.BOUNDS.items():
            for x in (lo, hi):
                self.assertEqual(host._decision({**CHOICE, key: x})[key], x)
            for x in (lo-1, hi+1, True, float(lo), str(hi)):
                with self.subTest(key=key, x=x), self.assertRaises(ValueError):
                    host._decision({**CHOICE, key: x})
        for choice in (None, {}, dict(CHOICE, method="release"), dict(CHOICE, text="extra")):
            with self.assertRaises(ValueError):
                host._decision(choice)

    def test_identity_usage_and_schema_fail_closed(self):
        for changes in (dict(model="other"), dict(effort="low"), dict(cli_version="other"),
                        dict(cli_usage_model=None), dict(response_model="other"),
                        dict(prompt_sha256="wrong"), dict(session_id=""), dict(usage={}),
                        dict(decision=dict(CHOICE, duration_ticks=False))):
            self.changes = changes
            with self.subTest(change=changes), host.Decisions(PRIVATE) as actor:
                with self.assertRaises(ValueError):
                    actor.decide(self.obs, 0)
                with self.assertRaises(RuntimeError):
                    actor.decide(self.obs, 1)

    def test_fresh_usage_required_and_private_session_must_match(self):
        for field in ("session_id", "usage"):
            self.changes = {}
            with host.Decisions(PRIVATE) as actor:
                first = actor.decide(self.obs, 0)
                self.changes[field] = "switched" if field == "session_id" else first["usage"]
                with self.assertRaises(ValueError):
                    actor.decide(self.obs, 10)
        prior = {"input_tokens": 10, "output_tokens": 4}
        for current in (dict(prior, input_tokens=9), dict(prior, output_tokens=5), dict(prior, output_tokens=True),
                        dict(prior, input_tokens=15, output_tokens=5, unknown=1)):
            with self.assertRaises(ValueError):
                host._usage(current, prior)

    def test_unpinned_binary_and_actor_failure(self):
        self.digest.return_value = "unexpected"
        with host.Decisions(PRIVATE) as actor, self.assertRaises(KeyError):
            actor.decide(self.obs, 0)
        self.factory.assert_not_called()
        self.digest.return_value = PIN
        self.invoke.side_effect = TimeoutError
        with self.assertRaises(TimeoutError), host.Decisions(PRIVATE) as actor:
            actor.decide(self.obs, 0)
        self.factory.return_value.__exit__.assert_called_once()
        self.invoke.assert_called_once()


def test_completed_event_must_agree(tmp_path):
    import pytest
    path = tmp_path/"events.jsonl"
    for item in (None, dict(CHOICE, width_mm=320), CHOICE):
        body = dict(type="agent_message", text=json.dumps(item))
        path.write_text(json.dumps(dict(type="item.completed", item=body))+"\n")
        if item != CHOICE:
            with pytest.raises(ValueError):
                host.event_evidence(path, CHOICE)
        else:
            assert host.event_evidence(path, CHOICE) == hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == "__main__":
    unittest.main()
