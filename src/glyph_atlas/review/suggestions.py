"""Local image-only suggestions. No transcription or existing label is used as model input.

NDLkotenOCR-Lite PARSeq preprocessing/decoding follows ndl-lab/ndlkotenocr-lite,
revision ede4283845cdc0ba2bda8b7ebfc3dc80b33c92c8 (National Diet Library, CC BY 4.0).
The optional Atlas classifier supplies alternatives for individual characters.
"""
from __future__ import annotations

import hashlib
import os
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from .. import refs

ROOT = Path(__file__).resolve().parents[3]
MODEL = ROOT / "cache/models/ndlkotenocr-lite"
LOCK = threading.Lock()

#: Scripts outside the NDLkotenOCR and Atlas classifier (Japanese Han + kana) alphabets.
UNSUPPORTED_SCRIPTS = frozenset({"tangut", "hangul", "gugyeol", "seal"})


def supports_script(script: str | None) -> bool:
    """Whether the CJK/kana visual recognisers cover `script`."""
    return script not in UNSUPPORTED_SCRIPTS


def decode(logits: np.ndarray, alphabet: str, *, limit: int | None = 32) -> list[dict]:
    """Decode EOS-terminated tokens and a few single-position alternatives.

    `limit` caps the decoded length; a crop in review is a few characters, while a whole
    transcription line (`line_match`) is read to its end-of-sequence token, as upstream does.

    These are model suggestions, not calibrated confidence estimates or separate OCR runs.
    """
    values = np.asarray(logits)[0]
    if values.ndim != 2 or values.shape[1] != len(alphabet) + 1:
        raise ValueError("OCR alphabet and output disagree")
    values = values.astype(np.float64)
    values -= values.max(axis=1, keepdims=True)
    probs = np.exp(values)
    probs /= probs.sum(axis=1, keepdims=True)
    tokens = probs.argmax(axis=1).tolist()
    length = tokens.index(0) if 0 in tokens else len(tokens)
    if limit is not None:
        length = min(length, limit)
    if not length:
        return []
    best = tokens[:length]
    candidates = [(best, float(np.log(probs[np.arange(length), best]).clip(-100).mean()))]
    for position in range(length):
        for token in np.argsort(probs[position])[-3:][::-1]:
            if token == 0 or token == best[position] or probs[position, token] < .015:
                continue
            alternative = best.copy()
            alternative[position] = int(token)
            score = float(np.log(probs[np.arange(length), alternative]).clip(-100).mean())
            candidates.append((alternative, score))
    output = []
    for seq, score in sorted(candidates, key=lambda c: -c[1]):
        text = "".join(alphabet[i - 1] for i in seq).strip()
        if text and text not in [c["text"] for c in output]:
            output.append({"text": text, "score": round(float(np.exp(score)), 5), "engine": "NDLkotenOCR"})
    return output[:3]


def preprocess(image: Image.Image, size: tuple[int, int]) -> np.ndarray:
    image = image.convert("RGB")
    if image.height > image.width:
        image = image.transpose(Image.Transpose.ROTATE_90)
    # Match the upstream RGB-to-BGR channel order and [-1, 1] normalisation.
    pixels = np.asarray(image.resize(size), dtype=np.float32)[:, :, ::-1] / 127.5 - 1
    return np.ascontiguousarray(pixels.transpose(2, 0, 1)[None])


def classifier_path() -> Path:
    override = os.environ.get("ATLAS_CLASSIFIER_MODEL")
    if override:
        return Path(override)
    return ROOT / "models/classifier/artifacts/classifier.onnx"


#: The families whose forms CODH trained as one class. A kana family is not one of them: か, its
#: hentaigana and カ are separate classes, and a vote for か is a vote for か alone.
MERGED_RELATIONS = frozenset({"shinjitai-kyujitai"})


@lru_cache(maxsize=8192)
def _class_family(name: str) -> tuple[str, tuple[str, ...]]:
    if not name.startswith("U+"):
        return name, ()
    info = refs.grapheme_info(name)
    if info is None or info["relation"] not in MERGED_RELATIONS:
        return name, (refs.to_char(name),)
    # The classes were trained on no small seal form, so a vote is for none.
    return info["code_point"], tuple(member["char"] for member in refs.transcribed(info["members"]))


def classifier_results(classes, probabilities) -> tuple[list[dict], dict]:
    """CODH-trained class probabilities support a family when its forms were merged. A family's
    candidates are the members the classifier has a class for and the ones graphemes.yaml states
    (學 was trained under 学's class): the rest of a large family (the rare 異寫字 of 仮) were never
    learned, and the vote names the family for them."""
    groups = {}
    for name, probability in zip(classes, probabilities, strict=True):
        family, members = _class_family(name)
        group = groups.setdefault(family, {"family": family, "members": members, "classed": set(), "score": 0.})
        group["score"] += float(probability)
        if name.startswith("U+"):
            group["classed"] |= {refs.to_char(name), *refs.curated_members(name)}
    ordered = sorted(groups.values(), key=lambda group: -group["score"])
    top = ordered[0]
    scope = "family" if len(top["members"]) > 1 else "character" if top["members"] else "other"
    vote = {"text": top["members"][0] if scope == "character" else None,
            "score": round(top["score"], 5), "engine": "Atlas classifier", "identity_scope": scope}
    if top["members"]:
        vote.update(family=top["family"], members=list(top["members"]))
    candidates = []
    for group in ordered[:5]:
        if group["score"] < .015:
            continue
        ambiguous = len(group["members"]) > 1
        for member in [member for member in group["members"] if member in group["classed"]][:5]:
            candidate = {"text": member, "engine": "Atlas classifier", "verified": False,
                         "identity_scope": "family" if ambiguous else "character", "family": group["family"]}
            if ambiguous:
                candidate["family_score"] = round(group["score"], 5)
            else:
                candidate["score"] = round(group["score"], 5)
            candidates.append(candidate)
    return candidates, vote


@lru_cache(maxsize=1)
def _visual_classifier(directory: str, stamp: int, size: int):
    """The families' head and encoder, or None when they cannot be loaded; either is kept until
    `classifier.json` changes, so a broken encoder is not reread on every request."""
    from ..visual_classifier import VisualClassifier
    try:
        return VisualClassifier(Path(directory))
    except Exception:  # noqa: BLE001 — onnxruntime's errors derive from Exception alone
        return None


def visual_candidate(image: Image.Image, vote: dict) -> dict | None:
    """An anchored embedding result remains a proposal, with distances kept separate."""
    if vote.get("identity_scope") != "family":
        return None
    from ..visual_families import directory
    path = directory() / "classifier.json"
    try:
        stat = path.stat()
        head = _visual_classifier(str(path.parent), stat.st_mtime_ns, stat.st_size)
        if head is None:
            return None
        embedding = head.embed(image)
        prediction = head.predict(embedding, vote["family"])
    except Exception:  # noqa: BLE001 — a visual form is extra; its failure keeps the other suggestions
        return None
    text = prediction.get("written_character")
    if not text or text not in vote["members"] or not prediction.get("within_support"):
        return None
    return {"text": text, "engine": "Atlas visual form", "identity_scope": "character",
            "verified": False, "family": vote["family"], "visual_prediction": prediction}


def rank(candidates: list[dict], votes: list[dict] = ()) -> list[dict]:
    """The order a reviewer sees: symbol readings, then the two models' answers alternately.

    On single crops the Atlas classifier's first answer is right far more often than NDL's, whose
    model reads lines (on CODH's held-out books, 88% against 53% top-1; see
    `models/benchmark/`), so the classifier leads each pair. NDL's answers stay in the list,
    where they add characters the classifier cannot name.

    A candidate both models give is listed once, under NDL, so the classifier's first answer is
    found through its vote: when NDL holds that answer, it leads. Ranking a stored result again
    gives the same order.
    """
    symbols = [c for c in candidates if c.get("basis") == "symbol-parts"]
    atlas = [c for c in candidates if c.get("basis") != "symbol-parts" and c.get("engine") != "NDLkotenOCR"]
    ndl = [c for c in candidates if c.get("basis") != "symbol-parts" and c.get("engine") == "NDLkotenOCR"]
    top = next((v.get("text") for v in votes if v.get("engine") == "Atlas classifier"), None)
    shared = next((c for c in ndl if top and c["text"] == top), None)
    if shared and top not in [c["text"] for c in atlas]:
        ndl.remove(shared)
        atlas.insert(0, shared)
    pairs = [c for i in range(max(len(atlas), len(ndl))) for c in (atlas[i:i + 1] + ndl[i:i + 1])]
    return symbols + pairs


class Recognizer:
    def __init__(self, *, sequence_on_cpu: bool = False, sequence_threads: int = 2):
        """`sequence_on_cpu` runs NDL's sequence model on the CPU even where CUDA is available: it reads one
        small crop at a time, and on this model the CPU answers in about half the GPU's time."""
        import onnxruntime as ort
        import yaml

        ort.set_default_logger_severity(3)
        directory = Path(os.environ.get("ATLAS_OCR_MODEL_DIR", MODEL))
        self.sequence = None
        self.classifier = None
        self.engines = []
        available = ort.get_available_providers()
        providers = ["CPUExecutionProvider"]
        if "CUDAExecutionProvider" in available:
            ort.preload_dlls()
            providers = [("CUDAExecutionProvider", {"gpu_mem_limit": 768 * 1024 * 1024,
                                                   "arena_extend_strategy": "kSameAsRequested"}),
                         "CPUExecutionProvider"]
        options = ort.SessionOptions()
        options.log_severity_level = 3
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        model = directory / "parseq.onnx"
        alphabet = directory / "characters.yaml"
        if model.is_file() and alphabet.is_file():
            sequence_options = options
            if sequence_on_cpu:
                sequence_options = ort.SessionOptions()
                sequence_options.log_severity_level = 3
                sequence_options.intra_op_num_threads = sequence_threads
                sequence_options.inter_op_num_threads = 1
                # Idle threads sleep instead of spinning: beside other workers on the same cores, four
                # workers read as fast or faster and use less CPU.
                sequence_options.add_session_config_entry("session.intra_op.allow_spinning", "0")
            self.sequence = ort.InferenceSession(str(model), sess_options=sequence_options,
                                                 providers=["CPUExecutionProvider"] if sequence_on_cpu else providers)
            self.alphabet = yaml.safe_load(alphabet.read_text())["model"]["charset_train"]
            self.engines.append({"name": "NDLkotenOCR", "sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
                                 "provider": self.sequence.get_providers()[0]})
        classifier = classifier_path()
        if classifier.is_file():
            from ..classify import Classifier
            session = ort.InferenceSession(str(classifier), sess_options=options, providers=providers)
            self.classifier = Classifier(classifier, session=session)
            self.engines.append({"name": "Atlas classifier", "sha256": hashlib.sha256(classifier.read_bytes()).hexdigest(),
                                 "provider": session.get_providers()[0]})

    def read(self, image: Image.Image) -> dict:
        from ..symbol_parts import recognize_parts

        result = self._read_base(image)
        partition = recognize_parts(image, self._read_base)
        if partition:
            result["symbol_partition"] = partition
            combined = [*partition["candidates"], *result["candidates"]]
            seen = set()
            result["candidates"] = [c for c in combined if not (c["text"] in seen or seen.add(c["text"]))][:6]
        result["candidates"] = rank(result["candidates"], result["votes"])
        return result

    def _read_base(self, image: Image.Image) -> dict:
        candidates = []
        votes = []
        if self.sequence is not None:
            input = self.sequence.get_inputs()[0]
            pixels = preprocess(image, (input.shape[3], input.shape[2]))
            output = self.sequence.run(None, {input.name: pixels})[0]
            decoded = decode(output, self.alphabet)
            candidates.extend(decoded)
            if decoded:
                votes.append(decoded[0])
        if self.classifier is not None:
            probabilities = self.classifier.probabilities(image)
            alternatives, vote = classifier_results(self.classifier.classes, probabilities)
            votes.append(vote)
            visual = visual_candidate(image, vote)
            if visual:
                alternatives.insert(0, visual)
            for candidate in alternatives:
                if candidate["text"] not in [c["text"] for c in candidates]:
                    candidates.append(candidate)
        return {"status": "ready" if self.engines else "unavailable", "candidates": candidates[:6],
                "engines": self.engines, "votes": votes}


@lru_cache(maxsize=1)
def recognizer() -> Recognizer:
    return Recognizer()


@lru_cache(maxsize=512)
def infer(path: str, stamp: int, box: tuple[float, ...] | None) -> dict:
    """Serialize GPU work and cache by immutable image identity and exact crop geometry."""
    with LOCK:
        from .atlas import decoded_image
        source = decoded_image(path, stamp)
        if box:
            x, y, w, h = box
            source = source.crop((max(0, int(x)), max(0, int(y)), min(source.width, int(x + w)),
                                  min(source.height, int(y + h))))
        if source.mode != "RGB":
            source = source.convert("RGB")
        return recognizer().read(source)
