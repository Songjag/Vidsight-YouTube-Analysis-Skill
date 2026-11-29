"""Normalize reported token counts; never infer tokens from content or bytes."""


def normalize_usage(data: dict | None, input_key: str, output_key: str,
                    total_key: str = "total_tokens", input_additions: tuple[str, ...] = ()) -> dict[str, int] | None:
    if not isinstance(data, dict):
        return None
    result = {}
    for target, key in (("input_tokens", input_key), ("output_tokens", output_key), ("total_tokens", total_key)):
        value = data.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            result[target] = value
    if "input_tokens" in result:
        result["input_tokens"] += sum(data[key] for key in input_additions
                                      if isinstance(data.get(key), int) and not isinstance(data[key], bool)
                                      and data[key] >= 0)
    if "total_tokens" not in result and {"input_tokens", "output_tokens"} <= result.keys():
        result["total_tokens"] = result["input_tokens"] + result["output_tokens"]
    return result or None
