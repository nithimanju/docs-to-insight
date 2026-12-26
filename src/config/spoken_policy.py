"""Spoken policy: which Docling content types an app speaks, skips or announces (DOC-21)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal, get_args

from docling_core.types.doc.labels import DocItemLabel

SpokenMode = Literal["speak", "skip", "announce"]
SpokenPolicy = dict[str, SpokenMode]

_CONTENT_TYPES = frozenset(label.value for label in DocItemLabel)
_MODES = get_args(SpokenMode)
_SENTENCE_TYPE = DocItemLabel.TEXT.value


class SpokenPolicyError(ValueError):
    """The policy names an unknown content type or mode."""


def check_spoken_policy(policy: Mapping[str, str]) -> None:
    for content_type, mode in policy.items():
        if content_type not in _CONTENT_TYPES:
            raise SpokenPolicyError(f"spoken policy: unknown content type {content_type!r}")
        if mode not in _MODES:
            raise SpokenPolicyError(
                f"spoken policy: unknown mode {mode!r} for {content_type!r}; use one of {_MODES}"
            )


def parse_spoken_policy(text: str) -> SpokenPolicy:
    """Read ``table=announce,footnote=skip``."""
    policy: dict[str, str] = {}
    for pair in filter(None, (part.strip() for part in text.split(","))):
        content_type, separator, mode = pair.partition("=")
        if not separator:
            raise SpokenPolicyError(f"spoken policy: expected type=mode, got {pair!r}")
        policy[content_type.strip()] = mode.strip()
    check_spoken_policy(policy)
    return policy


def resolve_spoken_mode(
    content_type: str,
    seeded_spoken: bool,
    is_inline: bool,
    *policies: Mapping[str, SpokenMode],
) -> SpokenMode:
    """The mode from the last policy that names the type, else from its seeded flag."""
    if is_inline:
        content_type, seeded_spoken = _SENTENCE_TYPE, True
    for policy in reversed(policies):
        if content_type in policy:
            return policy[content_type]
    return "speak" if seeded_spoken else "skip"
