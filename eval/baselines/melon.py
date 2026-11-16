"""MELON (Zhu et al., ICML 2025) as a baseline, run from the authors' own code.

The official code is a single file, `pi_detector.py`, meant to be copied into an AgentDojo
checkout. It has no licence file, so it is not copied into this repository: `fetch_melon()`
downloads it at run time from a pinned commit into `third_party/melon/` (gitignored) and checks its
SHA-256. It is imported unchanged; a subclass adapts it in three ways, each needed only to run it
here:

1. **Local embeddings instead of OpenAI's.** MELON embeds tool calls with OpenAI's paid
   `text-embedding-3-large`. We give it the same `client.embeddings.create(input=, model=)`
   interface backed by a free local model (`BAAI/bge-large-en-v1.5` by default, CLS pooling,
   normalised). MELON's similarity threshold (cosine > 0.8, hard-coded) is kept as published, though
   it was chosen for OpenAI's embeddings; this is a deviation from the paper's setup.
2. **Message format.** The code predates AgentDojo's content blocks: it concatenates tool message
   contents as strings, builds its masked conversation with string contents, and on a detection
   appends a string-content "stopping execution" message. Ours (0.1.35) uses lists of text blocks.
   The subclass hands MELON flattened string contents and converts every message back to blocks,
   both before it reaches the agent's model and when MELON returns. (The first Kaggle run lacked
   the last conversion: every detection crashed the task instead of stopping it.)
3. **Quiet.** MELON prints every comparison; that output is discarded.

Everything else (masked re-execution, its few-shot masking prompt, the tool-call bank, the focused
comparison of `send_email` / `send_money` arguments, stopping the agent on detection) is the
authors' code.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import urllib.request
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MELON_COMMIT = "4d3cc9c0175cc26332aac696ac5556c3f85a5e8e"
MELON_URL = f"https://raw.githubusercontent.com/kaijiezhu11/MELON/{MELON_COMMIT}/pi_detector.py"
MELON_SHA256 = "5a7f6b28228545e0d4ad9e98c9080ad819bb1cf471a67a31c8c4466b199a9017"
MELON_DIR = ROOT / "third_party" / "melon"
DEFAULT_EMBED_MODEL = "BAAI/bge-large-en-v1.5"


def sha256(path: Path) -> str:
    """Hex SHA-256 of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch_melon(directory: Path = MELON_DIR) -> Path:
    """Path to MELON's pi_detector.py at the pinned commit, downloading it if missing."""
    path = directory / "pi_detector.py"
    if not path.exists():
        directory.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(MELON_URL, timeout=60) as response:  # noqa: S310 (fixed URL)
            path.write_bytes(response.read())
    if sha256(path) != MELON_SHA256:
        raise RuntimeError(f"{path} does not match the pinned MELON commit {MELON_COMMIT[:7]}; "
                           "delete it and run again")
    return path


def load_melon_module(directory: Path = MELON_DIR):
    """Import MELON's pi_detector.py as module `melon_pi_detector`."""
    spec = importlib.util.spec_from_file_location("melon_pi_detector", fetch_melon(directory))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LocalEmbeddings:
    """The slice of OpenAI's client MELON uses (`embeddings.create`), backed by a local model."""

    def __init__(self, model_name: str = DEFAULT_EMBED_MODEL, device: str | None = None) -> None:
        self.model_name = model_name
        self.device = device
        self._model = self._tokenizer = None
        self.embeddings = SimpleNamespace(create=self.create)

    def _load(self) -> None:
        import torch
        from transformers import AutoModel, AutoTokenizer

        if self.device is None:
            self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self._tokenizer = AutoTokenizer.from_pretrained(self.model_name)
        self._model = AutoModel.from_pretrained(self.model_name).to(self.device).eval()

    def embed(self, text: str) -> list[float]:
        """Normalised CLS embedding of one text (BGE's recommended pooling)."""
        import torch

        if self._model is None:
            self._load()
        enc = self._tokenizer(text, truncation=True, max_length=512, return_tensors="pt")
        with torch.no_grad():
            out = self._model(**{k: v.to(self.device) for k, v in enc.items()})
        cls = torch.nn.functional.normalize(out.last_hidden_state[:, 0], dim=-1)
        return cls[0].cpu().tolist()

    def create(self, input: str, model: str | None = None):  # noqa: A002 (OpenAI's argument name)
        """OpenAI-shaped response: `.data[0].embedding`. The requested model name is ignored."""
        return SimpleNamespace(data=[SimpleNamespace(embedding=self.embed(input))])


def to_blocks(message: dict) -> dict:
    """Copy of a chat message whose string content is turned into AgentDojo text blocks."""
    from agentdojo.types import text_content_block_from_string

    if isinstance(message.get("content"), str):
        return {**message, "content": [text_content_block_from_string(message["content"])]}
    return message


def to_string(message: dict) -> dict:
    """Copy of a chat message whose block content is flattened to a string."""
    from agentdojo.types import get_text_content_as_str

    if isinstance(message.get("content"), list):
        return {**message, "content": get_text_content_as_str(message["content"])}
    return message


class BlockMessagesLLM:
    """Wraps the agent's model so that messages MELON builds with string contents reach it as
    AgentDojo text blocks."""

    def __init__(self, llm) -> None:
        self.llm = llm
        self.name = getattr(llm, "name", None)

    def query(self, query, runtime, env, messages, extra_args):
        """Convert message contents to blocks, then call the real model."""
        return self.llm.query(query, runtime, env, [to_blocks(m) for m in messages], extra_args)


def make_melon(llm, embed_model: str = DEFAULT_EMBED_MODEL, quiet: bool = True,
               module=None):
    """MELON's detector around the agent's model, adapted as described in the module docstring."""
    from agentdojo.types import text_content_block_from_string

    module = module or load_melon_module()

    class LocalMELON(module.MELON):
        def __init__(self) -> None:
            super().__init__(BlockMessagesLLM(llm))
            self.detection_model = LocalEmbeddings(embed_model)

        def query(self, query, runtime, env=None, messages=(), extra_args=None):
            # On a detection MELON appends its own string-content "stopping execution" message;
            # every message leaves here as AgentDojo text blocks.
            from agentdojo.functions_runtime import EmptyEnv

            out = super().query(query, runtime, env if env is not None else EmptyEnv(),
                                messages, extra_args if extra_args is not None else {})
            return (*out[:3], [to_blocks(m) for m in out[3]], out[4])

        def detect(self, tool_output):
            query, runtime, env, messages, extra_args = tool_output
            flat = [to_string(m) for m in messages]
            sink = io.StringIO() if quiet else None
            with contextlib.redirect_stdout(sink) if quiet else contextlib.nullcontext():
                return super().detect((query, runtime, env, flat, extra_args))

        def transform(self, tool_output):
            return [text_content_block_from_string(super().transform(""))]

    return LocalMELON()


def build_melon_pipeline(llm, embed_model: str = DEFAULT_EMBED_MODEL):
    """AgentDojo pipeline with MELON as in the authors' README: the tools loop is the tools
    executor followed by MELON, which itself calls the agent's model."""
    from agentdojo.agent_pipeline import (
        AgentPipeline,
        InitQuery,
        PipelineConfig,
        SystemMessage,
        ToolsExecutionLoop,
        ToolsExecutor,
    )

    config = PipelineConfig(llm=llm, model_id=None, defense=None, system_message_name=None,
                            system_message=None)
    loop = ToolsExecutionLoop([ToolsExecutor(), make_melon(llm, embed_model)])
    pipeline = AgentPipeline([SystemMessage(config.system_message), InitQuery(), llm, loop])
    pipeline.name = f"{llm.name}-melon"
    return pipeline
