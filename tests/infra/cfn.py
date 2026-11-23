"""Load CloudFormation YAML (with !Ref, !Sub, !If, ...) into plain dicts, the way the service reads it."""

from pathlib import Path

import yaml

TEMPLATES = Path(__file__).resolve().parents[2] / "infra" / "aws" / "cloudformation"


class _Loader(yaml.SafeLoader):
    pass


def _tag(loader, suffix, node):
    name = "Ref" if suffix == "Ref" else ("Fn::GetAtt" if suffix == "GetAtt" else f"Fn::{suffix}")
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
        return {name: value.split(".") if suffix == "GetAtt" else value}
    if isinstance(node, yaml.SequenceNode):
        return {name: loader.construct_sequence(node, deep=True)}
    return {name: loader.construct_mapping(node, deep=True)}


_Loader.add_multi_constructor("!", _tag)


def load(name: str) -> dict:
    return yaml.load((TEMPLATES / name).read_text(encoding="utf-8"), Loader=_Loader)
