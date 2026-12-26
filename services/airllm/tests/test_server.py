"""Runs real AirLLM on a tiny, randomly initialised model made on the spot. Its words are nonsense;
what is checked is that layers stream, a reply comes back, and the API has the right shape."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from airllm_server.app import AirLLMEngine, create_app


@pytest.fixture(scope="session")
def tiny_model(tmp_path_factory) -> Path:
    from tokenizers import Tokenizer, decoders, models, pre_tokenizers, trainers
    from transformers import PreTrainedTokenizerFast, Qwen3Config, Qwen3ForCausalLM

    folder = tmp_path_factory.mktemp("tiny")
    raw = Tokenizer(models.BPE(unk_token="<unk>"))
    raw.pre_tokenizer, raw.decoder = pre_tokenizers.ByteLevel(add_prefix_space=False), decoders.ByteLevel()
    raw.train_from_iterator(["a person waited at the gate"] * 20, trainers.BpeTrainer(
        vocab_size=300, special_tokens=["<unk>", "<pad>", "<eos>"], initial_alphabet=pre_tokenizers.ByteLevel.alphabet()))
    tokenizer = PreTrainedTokenizerFast(tokenizer_object=raw, unk_token="<unk>", pad_token="<pad>", eos_token="<eos>")
    tokenizer.chat_template = "{% for m in messages %}{{ m['role'] }}: {{ m['content'] }}\n{% endfor %}assistant: "
    tokenizer.save_pretrained(folder)
    Qwen3ForCausalLM(Qwen3Config(vocab_size=len(tokenizer), hidden_size=32, intermediate_size=64, num_hidden_layers=2, num_attention_heads=2,
                                 num_key_value_heads=2, head_dim=16, max_position_embeddings=512, eos_token_id=2, pad_token_id=1,
                                 tie_word_embeddings=False)).save_pretrained(folder)
    return folder


def test_a_real_model_answers_over_the_api(tiny_model: Path) -> None:
    client = TestClient(create_app(AirLLMEngine(str(tiny_model), context=200), default_limit=4))
    assert client.get("/v1/models").json()["data"][0]["id"] == str(tiny_model)
    r = client.post("/v1/chat/completions", json={"model": "x", "temperature": 0, "messages": [{"role": "user", "content": "Who is at the gate?"}]})
    assert r.status_code == 200, r.text
    assert isinstance(r.json()["choices"][0]["message"]["content"], str)
    assert 1 <= r.json()["usage"]["completion_tokens"] <= 4
    long = client.post("/v1/chat/completions", json={"messages": [{"role": "user", "content": "gate " * 400}]})
    assert long.status_code == 400 and "leaves no room" in long.json()["detail"]
    assert client.post("/v1/chat/completions", json={"stream": True, "messages": [{"role": "user", "content": "x"}]}).status_code == 400
