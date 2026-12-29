"""10-class submental-oral articulatory lattice compiler, frozen prototype encoder, and anti-hallucination context-conditioned decoder."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
import re
import numpy as np

from echointent.context.snapshot import WorkspaceContext


class VisemeCluster(IntEnum):
    """10 articulatory clusters directly resolvable via submental 4-wire suprahyoid/tongue-root impedance."""

    SIL = 0           # Closed rest / inter-word pause / swallow-gated blank
    BILABIAL = 1      # b, p, m (isometric mentalis & lower orbicularis tension)
    LABIODENTAL = 2   # f, v (asymmetric lower-lip retraction against upper incisors)
    ALVEOLAR = 3      # d, t, n, l (anterior genioglossus tongue-tip lift to alveolar ridge)
    SIBILANT = 4      # z, c, s, zh, ch, sh, r (anterior mylohyoid floor bracing)
    PALATAL = 5       # j, q, x, y (tongue-blade arch toward hard palate)
    VELAR = 6         # g, k, h (hyoglossus/styloglossus posterior tongue-dorsum retraction)
    OPEN_VOWEL = 7    # a, ai, ao, an, ang (anterior digastric tension / low tongue posture)
    SPREAD_VOWEL = 8  # i, e, ei, en, eng, ie, in, ing (high-front tongue posture)
    ROUND_VOWEL = 9   # u, o, ou, uo, un, ong, v/ü, w (high-back tongue retraction + mentalis)


_DIGIT_TO_PINYIN = {
    "0": "ling",
    "1": "yi",
    "2": "er",
    "3": "san",
    "4": "si",
    "5": "wu",
    "6": "liu",
    "7": "qi",
    "8": "ba",
    "9": "jiu",
}

_INITIAL_PREFIXES: tuple[tuple[str, VisemeCluster], ...] = (
    ("zh", VisemeCluster.SIBILANT),
    ("ch", VisemeCluster.SIBILANT),
    ("sh", VisemeCluster.SIBILANT),
    ("b", VisemeCluster.BILABIAL),
    ("p", VisemeCluster.BILABIAL),
    ("m", VisemeCluster.BILABIAL),
    ("f", VisemeCluster.LABIODENTAL),
    ("v", VisemeCluster.LABIODENTAL),
    ("d", VisemeCluster.ALVEOLAR),
    ("t", VisemeCluster.ALVEOLAR),
    ("n", VisemeCluster.ALVEOLAR),
    ("l", VisemeCluster.ALVEOLAR),
    ("g", VisemeCluster.VELAR),
    ("k", VisemeCluster.VELAR),
    ("h", VisemeCluster.VELAR),
    ("j", VisemeCluster.PALATAL),
    ("q", VisemeCluster.PALATAL),
    ("x", VisemeCluster.PALATAL),
    ("z", VisemeCluster.SIBILANT),
    ("c", VisemeCluster.SIBILANT),
    ("s", VisemeCluster.SIBILANT),
    ("r", VisemeCluster.SIBILANT),
    ("w", VisemeCluster.ROUND_VOWEL),
    ("y", VisemeCluster.PALATAL),
)


def _token_to_visemes(token: str) -> list[VisemeCluster]:
    """Compile a single pinyin syllable, English word, or number into articulatory visemes."""
    tok = token.lower().strip()
    if not tok:
        return []

    if tok.isdigit():
        out: list[VisemeCluster] = []
        for ch in tok:
            out.extend(_token_to_visemes(_DIGIT_TO_PINYIN[ch]))
        return out

    # Walk left-to-right through consonant clusters and vowel nuclei so both
    # Pinyin ("gai", "timeout", "niunai") and English code tokens compile cleanly.
    seq: list[VisemeCluster] = []
    idx = 0
    while idx < len(tok):
        matched_init = False
        for prefix, cluster in _INITIAL_PREFIXES:
            if tok.startswith(prefix, idx):
                if not seq or seq[-1] != cluster:
                    seq.append(cluster)
                idx += len(prefix)
                matched_init = True
                break
        if matched_init:
            continue

        ch = tok[idx]
        if ch in ("a",):
            v = VisemeCluster.OPEN_VOWEL
        elif ch in ("u", "o", "ü"):
            v = VisemeCluster.ROUND_VOWEL
        elif ch in ("i", "e"):
            v = VisemeCluster.SPREAD_VOWEL
        else:
            idx += 1
            continue

        if not seq or seq[-1] != v:
            seq.append(v)
        idx += 1

    return seq


def romanize_to_visemes(romanized_utterance: str) -> tuple[VisemeCluster, ...]:
    """Convert space/underscore-separated Pinyin + English tokens into canonical Viseme sequence."""
    raw_tokens = re.findall(r"[A-Za-züÜ]+|\d+", romanized_utterance)
    visemes: list[VisemeCluster] = []
    for tok in raw_tokens:
        for v in _token_to_visemes(tok):
            visemes.append(v)
    return tuple(visemes)


@dataclass(frozen=True)
class CandidateIntent:
    """A candidate phrase/command with display text, romanized pronunciation, and action metadata."""

    text: str
    romanized: str
    action_type: str = "command"
    target_symbol: str = ""
    param_candidates: tuple[str, ...] = ()

    @property
    def visemes(self) -> tuple[VisemeCluster, ...]:
        return romanize_to_visemes(self.romanized)


@dataclass(frozen=True)
class DecodedResult:
    """Scored decoding outcome with physical-veto audit fields."""

    candidate: CandidateIntent
    total_score: float
    physical_log_prob: float
    context_bonus: float
    context_vetoed: bool
    needs_verification: bool


def synthesize_viseme_lattice(
    true_visemes: tuple[VisemeCluster, ...],
    frames_per_viseme: int = 4,
    target_prob: float = 0.72,
    seed: int = 7,
) -> np.ndarray:
    """Generate realistic frame-level Viseme posterior lattice [T, 10] with kinematic blur.

    Simulates the output of the lightweight CNN-CTC ultrasonic encoder where
    adjacent articulatory frames have realistic co-articulation noise and blanks.
    """
    num_classes = len(VisemeCluster)
    rng = np.random.default_rng(seed)
    rows: list[np.ndarray] = []

    def _make_frame(primary: VisemeCluster, peak: float) -> np.ndarray:
        noise = rng.dirichlet(np.ones(num_classes - 1)) * (1.0 - peak)
        dist = np.empty(num_classes, dtype=np.float64)
        j = 0
        for c in range(num_classes):
            if c == int(primary):
                dist[c] = peak
            else:
                dist[c] = noise[j]
                j += 1
        return dist

    rows.append(_make_frame(VisemeCluster.SIL, 0.80))
    for v in true_visemes:
        for _ in range(frames_per_viseme):
            rows.append(_make_frame(v, target_prob))
        rows.append(_make_frame(VisemeCluster.SIL, 0.55))

    return np.vstack(rows)


class ContextConditionedLatticeDecoder:
    """Jointly scores candidates over an ultrasonic Viseme Lattice + OS WorkspaceContext.

    Enforces a hard Physical Veto threshold (`physical_veto_threshold`) so strong screen
    priors NEVER override an incompatible mouth-motion sequence (preventing LLM hallucination).
    """

    def __init__(
        self,
        context_weight: float = 0.25,
        physical_veto_threshold: float = -0.95,
        max_oracle_deficit: float = 0.55,
        verification_threshold: float = -0.75,
    ) -> None:
        self.context_weight = context_weight
        self.physical_veto_threshold = physical_veto_threshold
        self.max_oracle_deficit = max_oracle_deficit
        self.verification_threshold = verification_threshold

    @staticmethod
    def compute_physical_log_likelihood(
        lattice_probs: np.ndarray, target_visemes: tuple[VisemeCluster, ...]
    ) -> float:
        """Compute length-normalized CTC forward log-likelihood of `target_visemes` on `lattice_probs`."""
        if not target_visemes:
            return -10.0

        probs = np.clip(np.asarray(lattice_probs, dtype=np.float64), 1e-8, 1.0)
        probs = probs / np.sum(probs, axis=1, keepdims=True)
        log_p = np.log(probs)
        t_steps = log_p.shape[0]

        # Build CTC extended label sequence with blanks: [SIL, v_1, SIL, v_2, ..., SIL]
        blank = int(VisemeCluster.SIL)
        ext = [blank]
        for v in target_visemes:
            ext.append(int(v))
            ext.append(blank)
        s_len = len(ext)

        neg_inf = -1e18
        alpha = np.full((t_steps, s_len), neg_inf, dtype=np.float64)
        alpha[0, 0] = log_p[0, ext[0]]
        if s_len > 1:
            alpha[0, 1] = log_p[0, ext[1]]

        for t in range(1, t_steps):
            for s in range(s_len):
                best_prev = alpha[t - 1, s]
                if s - 1 >= 0:
                    best_prev = np.logaddexp(best_prev, alpha[t - 1, s - 1])
                if s - 2 >= 0 and ext[s] != blank and ext[s] != ext[s - 2]:
                    best_prev = np.logaddexp(best_prev, alpha[t - 1, s - 2])
                alpha[t, s] = best_prev + log_p[t, ext[s]]

        final_ll = alpha[-1, -1]
        if s_len > 1:
            final_ll = float(np.logaddexp(final_ll, alpha[-1, -2]))

        # Normalize by frame count T so utterances of different lengths sit on a consistent [-inf, 0] scale
        return float(final_ll / max(t_steps, 1))

    @staticmethod
    def compute_context_bonus(candidate: CandidateIntent, context: WorkspaceContext) -> float:
        """Compute structured context overlap score in [0.0, 2.0] from active screen anchors."""
        anchors = context.all_anchor_tokens()
        if not anchors:
            return 0.0

        cand_tokens = {
            t.lower()
            for t in re.findall(
                r"[A-Za-z_][A-Za-z0-9_]*|\d+|[\u4e00-\u9fff]{2,}",
                f"{candidate.text} {candidate.target_symbol} {' '.join(candidate.param_candidates)}",
            )
        }
        hits = cand_tokens & anchors
        if not hits:
            return 0.0

        bonus = 0.65 * len(hits)
        if candidate.target_symbol and candidate.target_symbol.lower() in anchors:
            bonus += 0.55
        return float(min(bonus, 2.0))

    def decode(
        self,
        lattice_probs: np.ndarray,
        candidates: list[CandidateIntent],
        context: WorkspaceContext,
    ) -> list[DecodedResult]:
        """Rank candidates jointly with physical-veto anti-hallucination protection."""
        if not candidates:
            raise ValueError("candidates list must not be empty.")

        probs = np.clip(np.asarray(lattice_probs, dtype=np.float64), 1e-8, 1.0)
        probs = probs / np.sum(probs, axis=1, keepdims=True)
        oracle_ll = float(np.mean(np.max(np.log(probs), axis=1)))

        results: list[DecodedResult] = []
        for cand in candidates:
            phys_ll = self.compute_physical_log_likelihood(probs, cand.visemes)
            raw_ctx_bonus = self.compute_context_bonus(cand, context)

            # Anti-Hallucination Fuse: if physical mouth kinematics contradict this candidate
            # (either below absolute floor or far behind the lattice's actual frame-wise peaks),
            # strip its screen-context bonus completely so it cannot hijack decoding.
            below_floor = phys_ll < self.physical_veto_threshold
            exceeds_deficit = (oracle_ll - phys_ll) > self.max_oracle_deficit
            if (below_floor or exceeds_deficit) and raw_ctx_bonus > 0.0:
                vetoed = True
                effective_bonus = 0.0
            else:
                vetoed = False
                effective_bonus = self.context_weight * raw_ctx_bonus

            total = phys_ll + effective_bonus
            needs_verify = phys_ll < self.verification_threshold
            results.append(
                DecodedResult(
                    candidate=cand,
                    total_score=total,
                    physical_log_prob=phys_ll,
                    context_bonus=effective_bonus,
                    context_vetoed=vetoed,
                    needs_verification=needs_verify,
                )
            )

        results.sort(key=lambda r: r.total_score, reverse=True)
        return results


class SubmentalPrototypeEncoder:
    """Frozen canonical articulatory prototype encoder mapping [T, 2*C] Bio-Z features -> [T, 10] lattice.

    Weights remain completely frozen across days/sessions; cross-session electrode shift is
    handled upstream by `SpatialShiftAdapter` so no daily classifier retraining is needed.
    """

    def __init__(self, prototypes: np.ndarray, temperature: float = 1.25) -> None:
        protos = np.asarray(prototypes, dtype=np.float64)
        if protos.ndim != 2 or protos.shape[0] != len(VisemeCluster):
            raise ValueError(
                f"prototypes must have shape [{len(VisemeCluster)}, D], got {protos.shape}."
            )
        self.prototypes = protos
        self.temperature = temperature

    @classmethod
    def from_canonical_centroids(
        cls, centroids_complex: dict[VisemeCluster, np.ndarray], temperature: float = 1.25
    ) -> SubmentalPrototypeEncoder:
        """Build frozen encoder directly from canonical [dR, dX] cluster centroids."""
        sample_vec = next(iter(centroids_complex.values()))
        num_ch = int(np.asarray(sample_vec).shape[0])
        mat = np.zeros((len(VisemeCluster), 2 * num_ch), dtype=np.float64)
        for cluster in VisemeCluster:
            if cluster in centroids_complex:
                dz = np.asarray(centroids_complex[cluster], dtype=np.complex128)
                mat[int(cluster)] = np.concatenate([dz.real, dz.imag])
        return cls(prototypes=mat, temperature=temperature)

    @classmethod
    def fit_labelled_frames(
        cls,
        features: np.ndarray,
        labels: np.ndarray,
        temperature: float = 1.25,
    ) -> SubmentalPrototypeEncoder:
        """Estimate canonical prototypes from Day-0 labelled submental feature frames."""
        x = np.asarray(features, dtype=np.float64)
        y = np.asarray(labels, dtype=np.int64)
        mat = np.zeros((len(VisemeCluster), x.shape[1]), dtype=np.float64)
        for cluster in VisemeCluster:
            mask = y == int(cluster)
            if np.any(mask):
                mat[int(cluster)] = np.mean(x[mask], axis=0)
        return cls(prototypes=mat, temperature=temperature)

    def predict_lattice(self, features: np.ndarray) -> np.ndarray:
        """Convert [T, D] submental feature sequence into calibrated posterior lattice [T, 10]."""
        x = np.asarray(features, dtype=np.float64)
        if x.ndim != 2 or x.shape[1] != self.prototypes.shape[1]:
            raise ValueError(
                f"Expected features [T, {self.prototypes.shape[1]}], got {x.shape}."
            )
        # Squared Euclidean distance to frozen articulatory prototypes
        diff = x[:, None, :] - self.prototypes[None, :, :]
        sq_dist = np.sum(diff * diff, axis=-1)
        logits = -sq_dist / max(2.0 * (self.temperature**2), 1e-8)
        logits = logits - np.max(logits, axis=1, keepdims=True)
        exp_l = np.exp(logits)
        return exp_l / np.sum(exp_l, axis=1, keepdims=True)

