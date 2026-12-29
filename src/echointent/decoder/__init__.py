"""Articulatory lattice compiler, frozen submental prototype encoder, and context-conditioned decoder."""

from echointent.decoder.viseme_lattice import (
    CandidateIntent,
    ContextConditionedLatticeDecoder,
    DecodedResult,
    SubmentalPrototypeEncoder,
    VisemeCluster,
    romanize_to_visemes,
    synthesize_viseme_lattice,
)

__all__ = [
    "CandidateIntent",
    "ContextConditionedLatticeDecoder",
    "DecodedResult",
    "SubmentalPrototypeEncoder",
    "VisemeCluster",
    "romanize_to_visemes",
    "synthesize_viseme_lattice",
]
