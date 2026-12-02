"""Estimated LLM cost from per-model token prices (F12).

The prices live in config/model_prices.json with their source and the date they
were checked. The free tier this project uses is billed $0: the estimate is
what the same calls would cost on the paid tier.
"""

import json

TOKENS_PER_MILLION = 1000000.0


class ModelPrices(object):
    """Per-model USD prices per 1M input and output tokens, plus where they came from."""

    def __init__(self, models, source=None, checked_on=None, tier=None):
        self.models = dict(models)
        self.source = source
        self.checked_on = checked_on
        self.tier = tier

    def price_for(self, model):
        """(input, output) USD per 1M tokens, or None for a model without a price.

        An exact name wins; otherwise the longest priced name that model starts
        with followed by "-" (so "gemini-3.5-flash-lite-001" uses
        "gemini-3.5-flash-lite", never "gemini-3.5-flash").
        """
        if not model:
            return None
        entry = self.models.get(model)
        if entry is None:
            prefixes = [name for name in self.models if model.startswith(name + "-")]
            if prefixes:
                entry = self.models[max(prefixes, key=len)]
        if entry is None:
            return None
        return entry["input_usd_per_million"], entry["output_usd_per_million"]

    def call_cost(self, model, input_tokens, output_tokens):
        """USD for one call, or None if the model has no price."""
        price = self.price_for(model)
        if price is None:
            return None
        return ((input_tokens or 0) * price[0] + (output_tokens or 0) * price[1]) / TOKENS_PER_MILLION

    def estimate(self, calls):
        """(cost_usd, unpriced_models) for [{model, input_tokens, output_tokens}, ...].

        cost_usd sums the priced calls; it is None when there were calls but none
        could be priced, and 0.0 for no calls. unpriced_models lists the models
        without a price, sorted.
        """
        total, priced, unpriced = 0.0, 0, set()
        for call in calls:
            cost = self.call_cost(call.get("model"), call.get("input_tokens"), call.get("output_tokens"))
            if cost is None:
                unpriced.add(call.get("model") or "unknown")
                continue
            total += cost
            priced += 1
        if calls and not priced:
            return None, sorted(unpriced)
        return total, sorted(unpriced)

    def as_dict(self):
        """What GET /usage shows: the prices and their source and date."""
        return {
            "source": self.source, "checked_on": self.checked_on, "tier": self.tier,
            "models": {name: dict(entry) for name, entry in self.models.items()},
        }


def load_model_prices(path):
    """ModelPrices from the JSON file; ValueError for a missing file or a malformed entry (a startup error).

    The file: {"source": str, "checked_on": "YYYY-MM-DD", "tier": str, "models": {model: {
    "input_usd_per_million": number >= 0, "output_usd_per_million": number >= 0, "note": optional str}}}.
    """
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except OSError as exc:
        raise ValueError("Cannot read model prices file {0}: {1}".format(path, exc))
    except json.JSONDecodeError as exc:
        raise ValueError("Model prices file {0} is not valid JSON: {1}".format(path, exc))
    if not isinstance(raw, dict) or not isinstance(raw.get("models"), dict):
        raise ValueError("Model prices file {0} needs a \"models\" object".format(path))
    models = {}
    for name, entry in raw["models"].items():
        if not isinstance(entry, dict):
            raise ValueError("Model {0!r} in {1} needs an object of prices".format(name, path))
        for field in ("input_usd_per_million", "output_usd_per_million"):
            value = entry.get(field)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                raise ValueError("Model {0!r} in {1} needs a non-negative {2!r}".format(name, path, field))
        models[name] = {key: value for key, value in entry.items()}
    return ModelPrices(models, source=raw.get("source"), checked_on=raw.get("checked_on"), tier=raw.get("tier"))
