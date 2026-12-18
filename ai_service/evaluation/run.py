"""Measure how well the configured Ollama model understands admin messages.

Run from the ``ai_service`` folder while Ollama is running:
    python -m evaluation.run
    python -m evaluation.run --model qwen2.5:7b

Entity scoring checks that every expected entity is returned with the expected
value. Extra entities are reported too, because they can change an operation.
"""

import argparse
import asyncio
import json
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from statistics import mean
from typing import Any

from app.ollama_client import (
    OllamaConfigurationError,
    OllamaIntentClient,
    OllamaResponseError,
    OllamaUnavailable,
)
from app.settings import settings


DATASET = Path(__file__).with_name("dataset.jsonl")


def normalize(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: normalize(item)
            for key, item in value.items()
            if item is not None
        }
    if isinstance(value, list):
        return [normalize(item) for item in value]
    if isinstance(value, bool):
        return value
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return str(value).strip().casefold()


async def evaluate(model: str | None, dataset: Path) -> int:
    config = settings.model_copy(update={"ollama_model": model}) if model else settings
    client = OllamaIntentClient(config)
    cases = [
        json.loads(line)
        for line in dataset.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    intent_hits = exact_hits = invalid = 0
    durations = []
    for case in cases:
        started = time.perf_counter()
        try:
            result = await client.classify(case["message"])
        except (OllamaUnavailable, OllamaConfigurationError) as exc:
            print(f"Evaluasi berhenti: {exc}")
            return 1
        except OllamaResponseError:
            invalid += 1
            print(f"[JSON TIDAK VALID] {case['message']}")
            continue
        finally:
            durations.append(time.perf_counter() - started)

        expected = normalize(case["entities"])
        actual = normalize(
            result.entities.model_dump(mode="json", exclude_none=True)
        )
        intent_ok = result.intent == case["intent"]
        intent_hits += intent_ok
        if intent_ok and actual == expected:
            exact_hits += 1
            continue
        print(f"[SALAH] {case['message']}")
        if not intent_ok:
            print(f"    intent: {result.intent}; seharusnya {case['intent']}")
        for key in sorted(expected.keys() | actual.keys()):
            if expected.get(key) != actual.get(key):
                print(
                    f"    {key}: {actual.get(key)}; "
                    f"seharusnya {expected.get(key)}"
                )

    total = len(cases)
    print(f"\nModel: {config.ollama_model}")
    print(f"Jumlah kalimat: {total}")
    print(f"Intent benar: {intent_hits / total:.1%}")
    print(f"Intent dan semua entitas benar: {exact_hits / total:.1%}")
    print(f"JSON tidak valid: {invalid / total:.1%}")
    print(f"Waktu rata-rata: {mean(durations):.2f} detik")
    print(f"Waktu terlama: {max(durations):.2f} detik")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", help="tag model; default OLLAMA_MODEL")
    parser.add_argument("--dataset", type=Path, default=DATASET)
    args = parser.parse_args()
    return asyncio.run(evaluate(args.model, args.dataset))


if __name__ == "__main__":
    raise SystemExit(main())
