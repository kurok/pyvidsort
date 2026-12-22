import base64
import io
import json
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pyvidsort import mlx_worker


class Constraint:
    def __init__(self, grammar):
        self.grammar = grammar
        self.tokens = []


class CloneableConstraint(Constraint):
    def clone(self):
        return CloneableConstraint(self.grammar)


class MLXWorkerSetupTests(unittest.TestCase):
    def run_requests(self, requests, constraint_type):
        output = io.StringIO()
        compiled = []
        rendered = []
        frames = []

        def build_constraint(_tokenizer, schema):
            constraint = constraint_type(json.dumps(schema))
            compiled.append(constraint)
            return constraint

        def render(_processor, _config, prompt, *, num_images, enable_thinking):
            rendered.append((prompt, num_images, enable_thinking))
            return f"rendered {prompt}"

        def generate(_model, _processor, *, prompt, image, logits_processors, **_):
            (constraint,) = logits_processors
            self.assertEqual(constraint.tokens, [])
            constraint.tokens.append(1)
            frames.append((prompt, image[0], constraint))
            return SimpleNamespace(text=image[0].decode())

        core = SimpleNamespace(get_peak_memory=lambda: 0)
        structured = SimpleNamespace(build_json_schema_logits_processor=build_constraint)
        modules = {
            "mlx": SimpleNamespace(core=core),
            "mlx.core": core,
            "mlx_vlm": SimpleNamespace(
                __version__="test",
                apply_chat_template=render,
                generate=generate,
                load=lambda *_args, **_kwargs: (SimpleNamespace(config=None), object()),
            ),
            "mlx_vlm.structured": structured,
            "llguidance": SimpleNamespace(hf=object()),
            "llguidance.hf": object(),
            "PIL": SimpleNamespace(
                Image=SimpleNamespace(
                    open=lambda picture, **_: nullcontext(
                        SimpleNamespace(convert=lambda _: picture.read())
                    )
                )
            ),
        }
        lines = b"".join(
            (
                json.dumps(
                    {"prompt": prompt, "schema": schema, "image": base64.b64encode(image).decode()}
                )
                + "\n"
            ).encode()
            for prompt, schema, image in requests
        )
        fake_sys = SimpleNamespace(
            stdin=SimpleNamespace(buffer=io.BytesIO(lines)),
            stdout=Mock(),
            stderr=Mock(),
            argv=["worker", "model"],
        )
        probe = Mock()
        probe.bind.side_effect = PermissionError
        with (
            patch.dict("sys.modules", modules),
            patch.object(mlx_worker, "os", Mock(fdopen=Mock(return_value=output))),
            patch.object(mlx_worker, "sys", fake_sys),
            patch.object(mlx_worker.socket, "socket", return_value=nullcontext(probe)),
        ):
            mlx_worker.main()
        replies = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(
            [reply["text"] for reply in replies[1:]], [image.decode() for _, _, image in requests]
        )
        return compiled, rendered, frames

    def test_repeated_setup_uses_pristine_constraint_for_each_frame(self):
        compiled, rendered, frames = self.run_requests(
            [
                ("tag", {"type": "object"}, b"first"),
                ("tag", {"type": "object"}, b"second"),
            ],
            CloneableConstraint,
        )

        self.assertEqual(rendered, [("tag", 1, False)])
        self.assertEqual(len(compiled), 1)
        self.assertEqual(compiled[0].tokens, [])
        self.assertIsNot(frames[0][2], frames[1][2])

    def test_changed_prompt_or_schema_invalidates_setup(self):
        _, _, frames = self.run_requests(
            [
                ("tag", {"type": "object"}, b"first"),
                ("caption", {"type": "object"}, b"second"),
                ("caption", {"type": "string"}, b"third"),
            ],
            CloneableConstraint,
        )

        self.assertEqual(
            [(prompt, constraint.grammar) for prompt, _, constraint in frames],
            [
                ("rendered tag", '{"type": "object"}'),
                ("rendered caption", '{"type": "object"}'),
                ("rendered caption", '{"type": "string"}'),
            ],
        )

    def test_constraint_without_clone_is_rebuilt_for_each_frame(self):
        compiled, rendered, frames = self.run_requests(
            [
                ("tag", {"type": "object"}, b"first"),
                ("tag", {"type": "object"}, b"second"),
            ],
            Constraint,
        )

        self.assertEqual(rendered, [("tag", 1, False)])
        self.assertEqual([constraint for _, _, constraint in frames], compiled)
        self.assertIsNot(frames[0][2], frames[1][2])
