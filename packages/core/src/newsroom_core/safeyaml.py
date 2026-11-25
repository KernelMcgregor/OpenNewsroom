"""Safe YAML for files we don't fully trust: story frontmatter and beat packs.

yaml.SafeLoader, plus: timestamps stay strings (schemas expect them as written), aliases are
refused (no alias bombs) and duplicate keys are refused (no silently dropped values).
"""

from collections.abc import Hashable
from typing import Any

import yaml


class SafeLoader(yaml.SafeLoader):
    """Safe YAML that keeps timestamps as strings and refuses aliases and duplicate keys."""

    def compose_node(self, parent: yaml.Node | None, index: Any) -> yaml.Node | None:
        if self.check_event(yaml.AliasEvent):
            mark = self.peek_event().start_mark  # type: ignore[no-untyped-call]
            raise yaml.composer.ComposerError(None, None, "aliases are not allowed", mark)
        return super().compose_node(parent, index)

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Hashable, Any]:
        seen: set[Hashable] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if isinstance(key, Hashable):
                if key in seen:
                    raise yaml.constructor.ConstructorError(
                        None, None, f"duplicate key {key!r}", key_node.start_mark
                    )
                seen.add(key)
        return super().construct_mapping(node, deep)


SafeLoader.yaml_implicit_resolvers = {
    first: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def safe_load(text: str) -> Any:
    """Parse YAML text. Raises yaml.YAMLError on bad input."""
    return yaml.load(text, Loader=SafeLoader)  # SafeLoader subclasses yaml.SafeLoader
