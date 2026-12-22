"""Private stdio worker launched with the user's MLX interpreter and no network."""

import base64
import io
import json
import os
import socket
import sys
from collections import OrderedDict


def main():
    # Keep library diagnostics off the protocol pipe and out of reports.
    output = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", 0))
        except PermissionError:
            pass
        else:
            raise SystemExit("Network isolation unavailable.")

    import mlx.core as mx
    from mlx_vlm import __version__, apply_chat_template, generate, load
    from PIL import Image

    def send(**payload):
        print(json.dumps(payload), file=output, flush=True)

    try:
        import llguidance.hf  # noqa: F401
        from mlx_vlm.structured import build_json_schema_logits_processor
    except ImportError:
        send(offline=True, version=__version__, structured=False)
        return

    send(offline=True, version=__version__, structured=True)
    model = None
    rendered_prompts = OrderedDict()
    cached_schema = None
    constraint_template = None
    while line := sys.stdin.buffer.readline(768 * 1024):
        if not line.endswith(b"\n"):
            raise SystemExit("Oversized request.")
        request = json.loads(line)
        if model is None:
            model, processor = load(sys.argv[1], trust_remote_code=False, local_files_only=True)
        schema = json.dumps(request["schema"])
        if schema != cached_schema or constraint_template is None:
            constraint_template = build_json_schema_logits_processor(
                getattr(processor, "tokenizer", processor), request["schema"]
            )
            cached_schema = schema
        clone_constraint = getattr(constraint_template, "clone", None)
        constraint = clone_constraint() if callable(clone_constraint) else constraint_template
        # A processor used for generation must be rebuilt before the next frame.
        if constraint is constraint_template:
            constraint_template = None
        picture = base64.b64decode(request["image"], validate=True)
        with Image.open(io.BytesIO(picture), formats=["JPEG"]) as image:
            raw_prompt = request["prompt"]
            if raw_prompt not in rendered_prompts:
                rendered_prompts[raw_prompt] = apply_chat_template(
                    processor, model.config, raw_prompt, num_images=1, enable_thinking=False
                )
                if len(rendered_prompts) > 2:
                    rendered_prompts.popitem(last=False)
            rendered_prompts.move_to_end(raw_prompt)
            result = generate(
                model,
                processor,
                prompt=rendered_prompts[raw_prompt],
                image=[image.convert("RGB")],
                logits_processors=[constraint],
                max_tokens=128,
                temperature=0,
                verbose=False,
            )
        send(text=result.text, peak_bytes=mx.get_peak_memory())


if __name__ == "__main__":
    main()
