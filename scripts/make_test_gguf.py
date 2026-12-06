#!/usr/bin/env python3
"""Build a tiny RANDOM-WEIGHT llama GGUF for protocol tests (transport only - it has no knowledge).

usage: python3 scripts/make_test_gguf.py <vocab.gguf (tokenizer source)> <out.gguf>
"""
import sys

import numpy as np
import gguf

# Hermes/Qwen-style template so llama-server's tool-call handling (grammar for tool_choice) is exercised.
CHATML = (
    "{%- if tools %}<|im_start|>system\nYou can call functions.\n<tools>\n{%- for tool in tools %}\n{{ tool | tojson }}"
    "\n{%- endfor %}\n</tools>\nReturn calls as <tool_call>\n{\"name\": <function-name>, \"arguments\": <args-json-object>}"
    "\n</tool_call><|im_end|>\n{% endif %}"
    "{%- for message in messages %}"
    "{%- if message.role == 'assistant' and message.tool_calls %}<|im_start|>assistant"
    "{%- for tc in message.tool_calls %}\n<tool_call>\n{\"name\": \"{{ tc.function.name }}\", \"arguments\": "
    "{{ tc.function.arguments | tojson }}}\n</tool_call>{%- endfor %}<|im_end|>\n"
    "{%- elif message.role == 'tool' %}<|im_start|>user\n<tool_response>\n{{ message.content }}\n</tool_response><|im_end|>\n"
    "{%- else %}<|im_start|>{{ message.role }}\n{{ message.content }}<|im_end|>\n{%- endif %}"
    "{%- endfor %}{%- if add_generation_prompt %}<|im_start|>assistant\n{%- endif %}")


def main(src, out, n_embd=64, n_layer=2, n_head=4, n_ff=128, ctx=1024, seed=7):
    rd = gguf.GGUFReader(src)
    toks = rd.fields["tokenizer.ggml.tokens"].contents()
    w = gguf.GGUFWriter(out, arch="llama")
    w.add_name("wonba-protocol-test (random weights)")
    w.add_context_length(ctx)
    w.add_embedding_length(n_embd)
    w.add_block_count(n_layer)
    w.add_feed_forward_length(n_ff)
    w.add_head_count(n_head)
    w.add_head_count_kv(n_head)
    w.add_layer_norm_rms_eps(1e-5)
    w.add_rope_dimension_count(n_embd // n_head)
    w.add_file_type(gguf.LlamaFileType.ALL_F32)
    for f in rd.fields.values():
        if not f.name.startswith("tokenizer.") or f.name == "tokenizer.chat_template":
            continue
        vt = f.types[0]
        sub = f.types[1] if vt == gguf.GGUFValueType.ARRAY else None
        w.add_key_value(f.name, f.contents(), vt, sub)
    w.add_chat_template(CHATML)
    rng = np.random.default_rng(seed)

    def r(*shape):
        return (rng.standard_normal(shape) * 0.02).astype(np.float32)

    nv = len(toks)
    w.add_tensor("token_embd.weight", r(nv, n_embd))
    w.add_tensor("output_norm.weight", np.ones(n_embd, np.float32))
    w.add_tensor("output.weight", r(nv, n_embd))
    for i in range(n_layer):
        p = f"blk.{i}."
        w.add_tensor(p + "attn_norm.weight", np.ones(n_embd, np.float32))
        for t in ("attn_q", "attn_k", "attn_v", "attn_output"):
            w.add_tensor(p + t + ".weight", r(n_embd, n_embd))
        w.add_tensor(p + "ffn_norm.weight", np.ones(n_embd, np.float32))
        w.add_tensor(p + "ffn_gate.weight", r(n_ff, n_embd))
        w.add_tensor(p + "ffn_up.weight", r(n_ff, n_embd))
        w.add_tensor(p + "ffn_down.weight", r(n_embd, n_ff))
    w.write_header_to_file()
    w.write_kv_data_to_file()
    w.write_tensors_to_file()
    w.close()
    return out


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    print(main(sys.argv[1], sys.argv[2]))
