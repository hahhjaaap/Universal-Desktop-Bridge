"""Construct companion schemas without tightening legacy validation."""

S = {"type": "string"}
INTEGER = {"type": "integer"}
B = {"type": "boolean"}


def schema(name, description, properties, required=(), *, strict=True):
    spec = dict(type="object", properties=properties)
    if required or strict:
        spec["required"] = list(required)
    if strict:
        spec["additionalProperties"] = False
    return dict(name=name, description=description, inputSchema=spec)


def legacy(name, description, required=(), **properties):
    return schema(name, description, properties, required, strict=False)
