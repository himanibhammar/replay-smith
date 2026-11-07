"""Tie-aware empirical benchmark evaluation for spectrum-based fault localization."""

import logging
from typing import Any, Dict, List, Optional, Set, Tuple
from pydantic import BaseModel, Field

from replaysmith.engine.localization.models import (
    LocalizationDiscriminationGrade,
    LocalizationDiscriminationSummary,
    SpectrumAdequacyGrade,
    SuspiciousLocation,
)

logger = logging.getLogger("replaysmith.localization.tie_evaluator")


def calculate_expected_top_k_probability(
    r_min: int,
    r_max: int,
    k: int,
) -> float:
    """Calculate the exact probability that a defect uniformly distributed in [r_min, r_max] ranks <= k.

    Args:
        r_min: 1-based minimum display rank of the tied group.
        r_max: 1-based maximum display rank of the tied group.
        k: Positive integer rank threshold (e.g. 1, 3, 5).

    Returns:
        Probability in range [0.0, 1.0].
    """
    if r_max < r_min or r_min < 1 or k < 1:
        return 0.0
    if k < r_min:
        return 0.0
    if k >= r_max:
        return 1.0
    group_size = r_max - r_min + 1
    favorable = k - r_min + 1
    return favorable / group_size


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

    # 6b. Expected Top-K Probabilities (Mathematical Expectation)
    expected_top_1_prob: float = Field(
        0.0,
        description="Probability that defect ranks <= 1 under uniform inspection (0.0 to 1.0).",
    )
    expected_top_3_prob: float = Field(
        0.0,
        description="Probability that defect ranks <= 3 under uniform inspection (0.0 to 1.0).",
    )
    expected_top_5_prob: float = Field(
        0.0,
        description="Probability that defect ranks <= 5 under uniform inspection (0.0 to 1.0).",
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

    # 10. Localization Discrimination (Dimension B)
    unique_suspiciousness_scores_count: int = Field(
        0,
        description="Total distinct Ochiai score values across the ranked locations.",
    )
    highest_score_tie_group_size: int = Field(
        0,
        description="Size of the equivalence class with the highest suspiciousness score.",
    )
    highest_suspiciousness_score: float = Field(
        0.0,
        description="Highest suspiciousness score observed.",
    )
    is_defect_distinguishable: bool = Field(
        False,
        description="True if the ground-truth defect is uniquely distinguished (tie group size == 1).",
    )
    discrimination_grade: LocalizationDiscriminationGrade = Field(
        LocalizationDiscriminationGrade.INSUFFICIENT,
        description="Scientific grade measuring how well the defect is discriminated from other statements.",
    )
    discrimination_reasons: List[str] = Field(
        default_factory=list,
        description="Diagnostic explanations and rubric justifications for discrimination grade.",
    )


class TieAwareEvaluator:
    """Evaluates fault localization rankings against known ground-truth defects with tie calibration."""

    @classmethod
    def grade_discrimination(
        cls,
        tie_groups: List[TieGroupInfo],
        defect_group: Optional[TieGroupInfo],
        best_display_rank: Optional[int],
        spectrum_adequacy: Optional[SpectrumAdequacyGrade] = None,
    ) -> Tuple[LocalizationDiscriminationGrade, List[str]]:
        """Calibrated rubric grading localization discrimination power across 7 distinct cases.

        Cases:
        1. Unique defect at rank 1 -> HIGH
        2. Unique defect below rank 1 -> MEDIUM (Top-3) / LIMITED (Top-5) / LOW (>5) (Never HIGH!)
        3. Small tie group at the top (size 2-4, r_min=1) -> MEDIUM
        4. Small tie group at a lower rank (size 2-4, r_min>1) -> LIMITED (Top-5) / LOW (>5)
        5. Large tie group (size 5-20 at top -> LIMITED; size > 20 -> LOW)
        6. Defect not present in rankings -> INSUFFICIENT
        7. Inadequate spectra -> Warning note attached, dimensions remain independent
        """
        reasons: List[str] = []

        # Case 7: Note inadequate spectra if present
        if spectrum_adequacy in (SpectrumAdequacyGrade.INSUFFICIENT, SpectrumAdequacyGrade.LOW):
            reasons.append(
                f"CAUTION: Spectrum Adequacy is {spectrum_adequacy.value}. "
                "Localization rankings and discrimination grades are uncertified due to inadequate execution spectra."
            )

        # Case 6: Defect not present in rankings
        if defect_group is None or best_display_rank is None:
            reasons.append("INSUFFICIENT: Ground-truth defect was not found among the returned ranked locations.")
            return LocalizationDiscriminationGrade.INSUFFICIENT, reasons

        group_size = defect_group.size
        r_min, r_max = defect_group.rank_interval
        in_top_tie_group = bool(tie_groups and defect_group == tie_groups[0])
        highest_score = tie_groups[0].score if tie_groups else 0.0

        p1 = calculate_expected_top_k_probability(r_min, r_max, 1)
        p3 = calculate_expected_top_k_probability(r_min, r_max, 3)
        p5 = calculate_expected_top_k_probability(r_min, r_max, 5)

        # Case 1: Unique defect at rank 1
        if in_top_tie_group and group_size == 1 and r_min == 1:
            grade = LocalizationDiscriminationGrade.HIGH
            reasons.append(
                f"HIGH: Defect is uniquely distinguished at rank #1 without ties (Ochiai={defect_group.score:.4f}). "
                f"Expected Top-1 probability is 100.0%."
            )

        # Case 3: Small tie group at the top (size 2-4, r_min=1)
        elif in_top_tie_group and 2 <= group_size <= 4 and r_min == 1:
            grade = LocalizationDiscriminationGrade.MEDIUM
            reasons.append(
                f"MEDIUM: Defect is isolated to a small top equivalence cluster of {group_size} statements "
                f"(Ochiai={defect_group.score:.4f}, ranks [{r_min}, {r_max}]). "
                f"Expected Top-1 probability: {p1 * 100.0:.1f}%, Top-3: {p3 * 100.0:.1f}%."
            )

        # Case 5: Large tie group at the top (size 5-20, r_min=1)
        elif in_top_tie_group and 5 <= group_size <= 20 and r_min == 1:
            grade = LocalizationDiscriminationGrade.LIMITED
            reasons.append(
                f"LIMITED: Defect is tied across a basic block / execution path of {group_size} statements "
                f"(Ochiai={defect_group.score:.4f}, ranks [{r_min}, {r_max}]). "
                f"Expected Top-1 probability: {p1 * 100.0:.2f}%, Top-3: {p3 * 100.0:.2f}%, Top-5: {p5 * 100.0:.2f}%. "
                f"Causal statement is not distinguishable from surrounding statements via spectrum contrast alone."
            )

        # Case 2: Unique defect below rank 1 (size == 1, r_min > 1)
        # Avoid awarding HIGH solely because a defect has a unique score if it is not ranked first!
        elif group_size == 1 and r_min > 1:
            if r_max <= 3:
                grade = LocalizationDiscriminationGrade.MEDIUM
                reasons.append(
                    f"MEDIUM: Defect is uniquely identified at rank #{r_min} (Top-3, Ochiai={defect_group.score:.4f}), "
                    f"below top-ranked statement(s) (top score {highest_score:.4f})."
                )
            elif r_max <= 5:
                grade = LocalizationDiscriminationGrade.LIMITED
                reasons.append(
                    f"LIMITED: Defect is uniquely identified at rank #{r_min} (Top-5, Ochiai={defect_group.score:.4f}), "
                    f"below top-ranked statement(s) (top score {highest_score:.4f})."
                )
            else:
                grade = LocalizationDiscriminationGrade.LOW
                reasons.append(
                    f"LOW: Defect is uniquely identified at rank #{r_min} (Ochiai={defect_group.score:.4f}), "
                    f"significantly below top-ranked statement(s) (top score {highest_score:.4f})."
                )

        # Case 4: Small tie group at a lower rank (size 2-4, r_min > 1)
        elif 2 <= group_size <= 4 and r_min > 1:
            if r_max <= 5:
                grade = LocalizationDiscriminationGrade.LIMITED
                reasons.append(
                    f"LIMITED: Defect is in a small tie group of {group_size} statements at lower ranks [{r_min}, {r_max}] "
                    f"(Ochiai={defect_group.score:.4f} vs top score {highest_score:.4f})."
                )
            else:
                grade = LocalizationDiscriminationGrade.LOW
                reasons.append(
                    f"LOW: Defect is in a tie group of {group_size} statements at lower ranks [{r_min}, {r_max}] "
                    f"(Ochiai={defect_group.score:.4f} vs top score {highest_score:.4f})."
                )

        # Case 5b: Very large tie group (size > 20) or arbitrary lower rank
        else:
            grade = LocalizationDiscriminationGrade.LOW
            reasons.append(
                f"LOW: Large unpruned equivalence group of {group_size} statements (ranks [{r_min}, {r_max}], "
                f"Ochiai={defect_group.score:.4f} vs top score {highest_score:.4f})."
            )

        return grade, reasons

    @classmethod
    def evaluate(
        cls,
        ranked_locations: List[SuspiciousLocation],
        defect_file: str,
        defect_lines: List[int],
        total_executable_statements: int,
        spectrum_adequacy: Optional[SpectrumAdequacyGrade] = None,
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
        unique_scores_count = len(tie_groups)
        highest_group_size = tie_groups[0].size if tie_groups else 0
        highest_score = tie_groups[0].score if tie_groups else 0.0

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
                expected_top_1_prob=0.0,
                expected_top_3_prob=0.0,
                expected_top_5_prob=0.0,
                expected_mrr=0.0,
                conservative_mrr=0.0,
                expected_exam_score=0.0,
                conservative_exam_score=0.0,
                unique_suspiciousness_scores_count=unique_scores_count,
                highest_score_tie_group_size=highest_group_size,
                highest_suspiciousness_score=highest_score,
                is_defect_distinguishable=False,
                discrimination_grade=LocalizationDiscriminationGrade.INSUFFICIENT,
                discrimination_reasons=["Ground-truth defect was NOT found among the returned ranked locations."],
                matched_statements=[],
                tie_groups_summary=[g.model_dump() for g in tie_groups[:5]],
                evaluation_notes=notes,
            )

        r_min, r_max = defect_group.rank_interval
        group_size = defect_group.size
        is_tied = (group_size > 1)
        in_top_tie_group = (defect_group == tie_groups[0])
        is_defect_distinguishable = (group_size == 1)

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

        # Expected Top-K Probabilities
        exp_top_1_prob = round(calculate_expected_top_k_probability(r_min, r_max, 1), 4)
        exp_top_3_prob = round(calculate_expected_top_k_probability(r_min, r_max, 3), 4)
        exp_top_5_prob = round(calculate_expected_top_k_probability(r_min, r_max, 5), 4)

        # Expected Reciprocal Rank under uniform random ordering within tie group:
        # E[1/r] = (1 / |T|) * sum_{r=r_min}^{r_max} (1 / r)
        expected_rr = sum(1.0 / r for r in range(r_min, r_max + 1)) / group_size
        cons_mrr = 1.0 / cons_rank

        # EXAM Scores
        exp_exam = round((exp_rank / denom) * 100.0, 4)
        cons_exam = round((cons_rank / denom) * 100.0, 4)

        # Dimension B: Localization Discrimination Rubric Evaluation
        disc_grade, disc_reasons = cls.grade_discrimination(
            tie_groups=tie_groups,
            defect_group=defect_group,
            best_display_rank=best_display_rank,
            spectrum_adequacy=spectrum_adequacy,
        )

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
            notes.append(
                f"Expected Top-K Probabilities: Top-1={exp_top_1_prob * 100.0:.2f}%, "
                f"Top-3={exp_top_3_prob * 100.0:.2f}%, Top-5={exp_top_5_prob * 100.0:.2f}%."
            )
        else:
            notes.append(
                f"Defect location is uniquely distinguished at rank #{best_display_rank} without ties "
                f"(Ochiai={defect_group.score:.4f})."
            )
            notes.append(
                f"Expected Top-1 probability: {exp_top_1_prob * 100.0:.1f}%."
            )

        for reason in disc_reasons:
            if "CAUTION:" in reason:
                notes.append(reason)

        notes.append(
            f"Dimension B (Localization Discrimination): {disc_grade.value}. {disc_reasons[-1]}"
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
            expected_top_1_prob=exp_top_1_prob,
            expected_top_3_prob=exp_top_3_prob,
            expected_top_5_prob=exp_top_5_prob,
            expected_mrr=round(expected_rr, 4),
            conservative_mrr=round(cons_mrr, 4),
            expected_exam_score=exp_exam,
            conservative_exam_score=cons_exam,
            unique_suspiciousness_scores_count=unique_scores_count,
            highest_score_tie_group_size=highest_group_size,
            highest_suspiciousness_score=highest_score,
            is_defect_distinguishable=is_defect_distinguishable,
            discrimination_grade=disc_grade,
            discrimination_reasons=disc_reasons,
            matched_statements=matched_statements,
            tie_groups_summary=[g.model_dump() for g in tie_groups[:10]],
            evaluation_notes=notes,
        )

    @staticmethod
    def _is_ground_truth(loc: SuspiciousLocation, norm_defect_file: str, defect_lines_set: Set[int]) -> bool:
        loc_file = loc.file_path.replace("\\", "/").lstrip("/")
        matches_file = loc_file.endswith(norm_defect_file) or norm_defect_file.endswith(loc_file)
        return matches_file and (loc.line_number in defect_lines_set)

    @classmethod
    def build_discrimination_summary(
        cls,
        ranked_locations: List[SuspiciousLocation],
        tie_eval: Optional[TieAwareBenchmarkEvaluation] = None,
    ) -> LocalizationDiscriminationSummary:
        """Construct Dimension B: Localization Discrimination summary."""
        if tie_eval is not None:
            return LocalizationDiscriminationSummary(
                grade=tie_eval.discrimination_grade,
                unique_suspiciousness_scores_count=tie_eval.unique_suspiciousness_scores_count,
                highest_scoring_tie_group_size=tie_eval.highest_score_tie_group_size,
                highest_suspiciousness_score=tie_eval.highest_suspiciousness_score,
                is_defect_distinguishable=tie_eval.is_defect_distinguishable,
                expected_rank=tie_eval.expected_rank,
                expected_mrr=tie_eval.expected_mrr,
                expected_top_1_prob=tie_eval.expected_top_1_prob,
                expected_top_3_prob=tie_eval.expected_top_3_prob,
                expected_top_5_prob=tie_eval.expected_top_5_prob,
                reasons=tie_eval.discrimination_reasons,
            )

        # Unlabeled / general localization run without known ground-truth
        if not ranked_locations:
            return LocalizationDiscriminationSummary(
                grade=LocalizationDiscriminationGrade.INSUFFICIENT,
                unique_suspiciousness_scores_count=0,
                highest_scoring_tie_group_size=0,
                highest_suspiciousness_score=0.0,
                is_defect_distinguishable=False,
                reasons=["INSUFFICIENT: No ranked locations available to assess discrimination."],
            )

        scores = [round(loc.ochiai_score, 6) for loc in ranked_locations]
        unique_scores_count = len(set(scores))
        top_score = scores[0]
        top_group_size = sum(1 for s in scores if abs(s - top_score) < 1e-6)

        p1 = round(calculate_expected_top_k_probability(1, top_group_size, 1), 4)
        p3 = round(calculate_expected_top_k_probability(1, top_group_size, 3), 4)
        p5 = round(calculate_expected_top_k_probability(1, top_group_size, 5), 4)
        exp_rank = round((1 + top_group_size) / 2.0, 4)
        exp_mrr = round(sum(1.0 / r for r in range(1, top_group_size + 1)) / top_group_size, 4)

        reasons: List[str] = []
        if top_group_size == 1:
            grade = LocalizationDiscriminationGrade.HIGH
            reasons.append(f"HIGH: Top-scoring location is uniquely distinguished at Ochiai={top_score:.4f}.")
        elif 2 <= top_group_size <= 4:
            grade = LocalizationDiscriminationGrade.MEDIUM
            reasons.append(f"MEDIUM: Top score Ochiai={top_score:.4f} is shared by a small cluster of {top_group_size} statements.")
        elif 5 <= top_group_size <= 20:
            grade = LocalizationDiscriminationGrade.LIMITED
            reasons.append(
                f"LIMITED: Top score Ochiai={top_score:.4f} is shared by {top_group_size} statements in a straight-line basic block. "
                f"Expected Top-1 probability is {p1 * 100.0:.2f}%."
            )
        else:
            grade = LocalizationDiscriminationGrade.LOW
            reasons.append(f"LOW: Top score Ochiai={top_score:.4f} is shared by a large equivalence group of {top_group_size} statements.")

        return LocalizationDiscriminationSummary(
            grade=grade,
            unique_suspiciousness_scores_count=unique_scores_count,
            highest_scoring_tie_group_size=top_group_size,
            highest_suspiciousness_score=top_score,
            is_defect_distinguishable=(top_group_size == 1),
            expected_rank=exp_rank,
            expected_mrr=exp_mrr,
            expected_top_1_prob=p1,
            expected_top_3_prob=p3,
            expected_top_5_prob=p5,
            reasons=reasons,
        )

