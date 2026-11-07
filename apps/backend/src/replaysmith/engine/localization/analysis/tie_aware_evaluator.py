"""Tie-aware empirical benchmark evaluation for spectrum-based fault localization."""

import logging
from typing import Any, Dict, List, Optional, Set
from pydantic import BaseModel, Field

from replaysmith.engine.localization.models import SuspiciousLocation

logger = logging.getLogger("replaysmith.localization.tie_evaluator")


class TieGroupInfo(BaseModel):
    """Details of an equivalence group of statements sharing identical suspiciousness scores."""
    score: float = Field(..., description="Ochiai suspiciousness score for this tied group.")
    rank_interval: List[int] = Field(..., description="[r_min, r_max] inclusive 1-based display rank range.")
    size: int = Field(..., description="Number of statements sharing this score.")
    contains_ground_truth: bool = Field(default=False, description="True if ground truth defect is in this tie group.")
    locations: List[Dict[str, Any]] = Field(default_factory=list, description="Statement locations in this group.")


class TieAwareBenchmarkEvaluation(BaseModel):
    """Rigorously evaluated localization benchmark metrics distinguishing display rank from true discrimination."""
    defect_file: str = Field(..., description="Normalized path of target defect source file.")
    defect_lines: List[int] = Field(..., description="Executable line numbers containing ground truth defect.")
    total_executable_statements: int = Field(
        ...,
        description="Evaluation denominator: total executable statements in the evaluated scope.",
    )

    # 1. Deterministic Display Ranking (arbitrary secondary sort key e.g. line number)
    deterministic_display_rank: Optional[int] = Field(
        None,
        description="Ordinal position in deterministically sorted output (1-based).",
    )
    deterministic_mrr: float = Field(
        0.0,
        description="Reciprocal rank based on arbitrary display rank (1 / deterministic_display_rank).",
    )
    deterministic_exam_score: float = Field(
        0.0,
        description="EXAM score based on deterministic display rank (rank / denominator * 100%).",
    )

    # 2. Suspiciousness Score Rank (Dense Rank among distinct score thresholds)
    score_dense_rank: Optional[int] = Field(
        None,
        description="Rank among distinct suspiciousness score values (1 = highest score).",
    )

    # 3. Tied Group Metrics
    is_tied: bool = Field(False, description="True if the ground truth statement shares score with other statements.")
    in_top_tie_group: bool = Field(False, description="True if the defect belongs to the highest-scoring tie group.")
    tie_group_size: int = Field(1, description="Size of the tie group containing the defect.")
    rank_interval: List[int] = Field(default_factory=list, description="[r_min, r_max] display rank bounds of the tie group.")

    # 4. Tie-Aware Ranks
    optimistic_rank: Optional[int] = Field(
        None,
        description="Best-case rank in the tied group (r_min).",
    )
    expected_rank: Optional[float] = Field(
        None,
        description="Expected average rank under uniform random inspection within the tied group ((r_min + r_max) / 2).",
    )
    conservative_rank: Optional[int] = Field(
        None,
        description="Worst-case rank in the tied group (r_max).",
    )

    # 5. Tie-Aware Top-K (Conservative / Worst-case guarantees)
    conservative_top_1: bool = Field(
        False,
        description="True ONLY if the defect is uniquely ranked 1 or all tied statements fit within Top 1 (r_max <= 1).",
    )
    conservative_top_3: bool = Field(
        False,
        description="True ONLY if all tied statements fit within Top 3 (r_max <= 3).",
    )
    conservative_top_5: bool = Field(
        False,
        description="True ONLY if all tied statements fit within Top 5 (r_max <= 5).",
    )

    # 6. Optimistic Top-K (Best-case / Traditional unadjusted)
    optimistic_top_1: bool = Field(
        False,
        description="True if the tie group begins at rank 1 (r_min <= 1).",
    )
    optimistic_top_3: bool = Field(
        False,
        description="True if the tie group begins at or before rank 3 (r_min <= 3).",
    )
    optimistic_top_5: bool = Field(
        False,
        description="True if the tie group begins at or before rank 5 (r_min <= 5).",
    )

    # 7. Tie-Aware Reciprocal Rank (Publication Standard)
    expected_mrr: float = Field(
        0.0,
        description=(
            "Expected Reciprocal Rank under uniform random ordering within the tied group: "
            "(1 / |T|) * sum_{r=r_min}^{r_max} (1 / r)."
        ),
    )
    conservative_mrr: float = Field(
        0.0,
        description="Worst-case Reciprocal Rank in tied group (1 / r_max).",
    )

    # 8. Tie-Aware EXAM Scores
    expected_exam_score: float = Field(
        0.0,
        description="Expected EXAM score (expected_rank / denominator * 100%).",
    )
    conservative_exam_score: float = Field(
        0.0,
        description="Conservative worst-case EXAM score (conservative_rank / denominator * 100%).",
    )

    # 9. Audit Details & Diagnostics
    matched_statements: List[Dict[str, Any]] = Field(default_factory=list)
    tie_groups_summary: List[Dict[str, Any]] = Field(default_factory=list)
    evaluation_notes: List[str] = Field(default_factory=list)


class TieAwareEvaluator:
    """Evaluates fault localization rankings against known ground-truth defects with tie calibration."""

    @classmethod
    def evaluate(
        cls,
        ranked_locations: List[SuspiciousLocation],
        defect_file: str,
        defect_lines: List[int],
        total_executable_statements: int,
    ) -> TieAwareBenchmarkEvaluation:
        """Perform comprehensive, tie-aware benchmark evaluation.

        Args:
            ranked_locations: Sorted list of SuspiciousLocation instances.
            defect_file: Path to source file containing ground truth fault.
            defect_lines: List of line numbers belonging to the fault.
            total_executable_statements: Denominator count of executable statements in scope.

        Returns:
            TieAwareBenchmarkEvaluation instance.
        """
        norm_defect_file = defect_file.replace("\\", "/").lstrip("/")
        defect_lines_set = set(defect_lines)
        denom = max(1, total_executable_statements)

        # 1. Group ranked locations into equivalence classes by Ochiai score
        tie_groups: List[TieGroupInfo] = []
        if ranked_locations:
            current_score = round(ranked_locations[0].ochiai_score, 6)
            current_locs: List[SuspiciousLocation] = []

            for loc in ranked_locations:
                loc_score = round(loc.ochiai_score, 6)
                if abs(loc_score - current_score) < 1e-6:
                    current_locs.append(loc)
                else:
                    # Flush previous group
                    r_min = current_locs[0].rank
                    r_max = current_locs[-1].rank
                    has_gt = any(
                        cls._is_ground_truth(l, norm_defect_file, defect_lines_set)
                        for l in current_locs
                    )
                    tie_groups.append(
                        TieGroupInfo(
                            score=current_score,
                            rank_interval=[r_min, r_max],
                            size=len(current_locs),
                            contains_ground_truth=has_gt,
                            locations=[
                                {"file": l.file_path, "line": l.line_number, "rank": l.rank}
                                for l in current_locs
                            ],
                        )
                    )
                    current_score = loc_score
                    current_locs = [loc]

            if current_locs:
                r_min = current_locs[0].rank
                r_max = current_locs[-1].rank
                has_gt = any(
                    cls._is_ground_truth(l, norm_defect_file, defect_lines_set)
                    for l in current_locs
                )
                tie_groups.append(
                    TieGroupInfo(
                        score=current_score,
                        rank_interval=[r_min, r_max],
                        size=len(current_locs),
                        contains_ground_truth=has_gt,
                        locations=[
                            {"file": l.file_path, "line": l.line_number, "rank": l.rank}
                            for l in current_locs
                        ],
                    )
                )

        # 2. Locate ground-truth defect within tie groups
        defect_group: Optional[TieGroupInfo] = None
        score_dense_rank: Optional[int] = None
        best_display_rank: Optional[int] = None
        matched_statements: List[Dict[str, Any]] = []

        for group_idx, group in enumerate(tie_groups, start=1):
            if group.contains_ground_truth:
                if defect_group is None:
                    defect_group = group
                    score_dense_rank = group_idx
                for loc_info in group.locations:
                    loc_file = loc_info["file"].replace("\\", "/").lstrip("/")
                    if (loc_file.endswith(norm_defect_file) or norm_defect_file.endswith(loc_file)) and loc_info["line"] in defect_lines_set:
                        if best_display_rank is None or loc_info["rank"] < best_display_rank:
                            best_display_rank = loc_info["rank"]
                        matched_statements.append({
                            "rank": loc_info["rank"],
                            "file_path": loc_info["file"],
                            "line_number": loc_info["line"],
                            "ochiai_score": group.score,
                            "tie_group_size": group.size,
                        })

        notes: List[str] = []

        if defect_group is None or best_display_rank is None:
            notes.append("Ground-truth defect was NOT found among the returned ranked locations.")
            return TieAwareBenchmarkEvaluation(
                defect_file=defect_file,
                defect_lines=defect_lines,
                total_executable_statements=denom,
                deterministic_display_rank=None,
                deterministic_mrr=0.0,
                deterministic_exam_score=0.0,
                score_dense_rank=None,
                is_tied=False,
                in_top_tie_group=False,
                tie_group_size=0,
                rank_interval=[],
                optimistic_rank=None,
                expected_rank=None,
                conservative_rank=None,
                conservative_top_1=False,
                conservative_top_3=False,
                conservative_top_5=False,
                optimistic_top_1=False,
                optimistic_top_3=False,
                optimistic_top_5=False,
                expected_mrr=0.0,
                conservative_mrr=0.0,
                expected_exam_score=0.0,
                conservative_exam_score=0.0,
                matched_statements=[],
                tie_groups_summary=[g.model_dump() for g in tie_groups[:5]],
                evaluation_notes=notes,
            )

        r_min, r_max = defect_group.rank_interval
        group_size = defect_group.size
        is_tied = (group_size > 1)
        in_top_tie_group = (defect_group == tie_groups[0])

        # Ranks
        opt_rank = r_min
        cons_rank = r_max
        exp_rank = (r_min + r_max) / 2.0

        # Deterministic display metrics
        det_mrr = round(1.0 / best_display_rank, 4)
        det_exam = round((best_display_rank / denom) * 100.0, 4)

        # Top-K
        cons_top_1 = (cons_rank <= 1)
        cons_top_3 = (cons_rank <= 3)
        cons_top_5 = (cons_rank <= 5)

        opt_top_1 = (opt_rank <= 1)
        opt_top_3 = (opt_rank <= 3)
        opt_top_5 = (opt_rank <= 5)

        # Expected Reciprocal Rank under uniform random ordering within tie group:
        # E[1/r] = (1 / |T|) * sum_{r=r_min}^{r_max} (1 / r)
        expected_rr = sum(1.0 / r for r in range(r_min, r_max + 1)) / group_size
        cons_mrr = 1.0 / cons_rank

        # EXAM Scores
        exp_exam = round((exp_rank / denom) * 100.0, 4)
        cons_exam = round((cons_rank / denom) * 100.0, 4)

        if is_tied:
            notes.append(
                f"NOTICE: Ground-truth fault belongs to a tied equivalence class of {group_size} statements "
                f"sharing Ochiai={defect_group.score:.4f} spanning ranks {r_min} to {r_max}."
            )
            notes.append(
                f"Display rank #{best_display_rank} is determined by deterministic tie-breaking (e.g. ascending line number), "
                f"NOT algorithmic discrimination."
            )
            notes.append(
                f"Under uniform inspection within the tied group: expected rank is {exp_rank:.1f} "
                f"(expected MRR={expected_rr:.4f}, expected EXAM={exp_exam:.2f}%). "
                f"Conservative Top-1 is {cons_top_1}, Conservative Top-5 is {cons_top_5}."
            )
        else:
            notes.append(
                f"Defect location is uniquely distinguished at rank #{best_display_rank} without ties "
                f"(Ochiai={defect_group.score:.4f})."
            )

        return TieAwareBenchmarkEvaluation(
            defect_file=defect_file,
            defect_lines=defect_lines,
            total_executable_statements=denom,
            deterministic_display_rank=best_display_rank,
            deterministic_mrr=det_mrr,
            deterministic_exam_score=det_exam,
            score_dense_rank=score_dense_rank,
            is_tied=is_tied,
            in_top_tie_group=in_top_tie_group,
            tie_group_size=group_size,
            rank_interval=[r_min, r_max],
            optimistic_rank=opt_rank,
            expected_rank=round(exp_rank, 4),
            conservative_rank=cons_rank,
            conservative_top_1=cons_top_1,
            conservative_top_3=cons_top_3,
            conservative_top_5=cons_top_5,
            optimistic_top_1=opt_top_1,
            optimistic_top_3=opt_top_3,
            optimistic_top_5=opt_top_5,
            expected_mrr=round(expected_rr, 4),
            conservative_mrr=round(cons_mrr, 4),
            expected_exam_score=exp_exam,
            conservative_exam_score=cons_exam,
            matched_statements=matched_statements,
            tie_groups_summary=[g.model_dump() for g in tie_groups[:10]],
            evaluation_notes=notes,
        )

    @staticmethod
    def _is_ground_truth(loc: SuspiciousLocation, norm_defect_file: str, defect_lines_set: Set[int]) -> bool:
        loc_file = loc.file_path.replace("\\", "/").lstrip("/")
        matches_file = loc_file.endswith(norm_defect_file) or norm_defect_file.endswith(loc_file)
        return matches_file and (loc.line_number in defect_lines_set)

