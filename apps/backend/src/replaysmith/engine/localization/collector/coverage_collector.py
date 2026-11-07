"""Coverage collector and normalizer for runtime execution traces."""

import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Union

from replaysmith.engine.localization.models import (
    CoverageCollectionStatus,
    FileCoverageData,
    TestExecutionCoverage,
    TestExecutionOutcome,
)

logger = logging.getLogger("replaysmith.localization.collector")

# Directories and patterns to exclude from application coverage
IGNORED_PATH_PATTERNS = [
    re.compile(r"[\\/]site-packages[\\/]"),
    re.compile(r"[\\/]\.venv[\\/]"),
    re.compile(r"[\\/]dist-packages[\\/]"),
    re.compile(r"[\\/]lib[\\/]python\d"),
    re.compile(r"^<.*>$"),  # e.g. <string>, <frozen ...>
    re.compile(r"[\\/]pytest[\\/]"),
    re.compile(r"[\\/]_pytest[\\/]"),
    re.compile(r"[\\/]pluggy[\\/]"),
]


class CoverageCollector:
    """Collects, sanitizes, and normalizes statement coverage into structured domain models."""

    def __init__(
        self,
        source_root: Optional[Union[str, Path]] = None,
        source_prefixes: Optional[List[str]] = None,
    ) -> None:
        self.source_root = Path(source_root).resolve() if source_root else None
        # Common source directory prefixes that might appear in Docker containers or absolute host paths
        self.source_prefixes = source_prefixes or [
            "/app/src/",
            "/app/",
            "src/",
            "demo-shop/src/",
            "demo_shop/src/",
            "apps/backend/src/",
        ]

    def normalize_file_path(self, raw_path: str) -> str:
        """Normalize an absolute or container-specific file path to a relative application path.
        
        Examples:
            '/app/src/demo_shop/services/checkout_service.py' -> 'demo_shop/services/checkout_service.py'
            'D:\\data\\vs code\\demo-shop\\src\\demo_shop\\api.py' -> 'demo_shop/api.py'
        """
        # Convert backslashes to forward slashes
        clean = raw_path.replace("\\", "/").strip()

        # If source_root is configured, try making path relative to it
        if self.source_root:
            try:
                candidate = Path(raw_path).resolve()
                rel = candidate.relative_to(self.source_root)
                return str(rel).replace("\\", "/")
            except (ValueError, OSError):
                pass

        # Check known container/build prefixes
        for prefix in self.source_prefixes:
            norm_prefix = prefix.replace("\\", "/")
            if norm_prefix in clean:
                idx = clean.find(norm_prefix)
                clean = clean[idx + len(norm_prefix) :]
                break

        # Remove leading slashes
        clean = clean.lstrip("/")

        # Redact any drive letters on Windows (e.g. D:/... if not stripped)
        clean = re.sub(r"^[a-zA-Z]:/", "", clean)

        return clean

    def is_application_file(self, raw_path: str) -> bool:
        """Check whether a given file path belongs to application source code (not stdlib or 3rd-party)."""
        clean = raw_path.replace("\\", "/")
        for pattern in IGNORED_PATH_PATTERNS:
            if pattern.search(clean):
                return False
        return True

    def process_raw_coverage_data(
        self, raw_data: Dict[str, Any]
    ) -> Dict[str, FileCoverageData]:
        """Convert a raw dictionary of coverage into normalized FileCoverageData models.
        
        Accepts:
            - {"files": {filepath: [lines]}}
            - {filepath: [lines]}
            - {filepath: {"executed_lines": [...], "missing_lines": [...]}}
        """
        files_dict = raw_data.get("files", raw_data)
        if not isinstance(files_dict, dict):
            return {}

        results: Dict[str, FileCoverageData] = {}
        for raw_file, details in files_dict.items():
            if not isinstance(raw_file, str) or not self.is_application_file(raw_file):
                continue

            norm_path = self.normalize_file_path(raw_file)
            if not norm_path:
                continue

            executed: List[int] = []
            missing: List[int] = []
            total: int = 0

            if isinstance(details, list):
                # Simple list of executed line numbers
                executed = sorted(list({int(line) for line in details if isinstance(line, (int, str)) and str(line).isdigit()}))
                total = len(executed)
            elif isinstance(details, dict):
                # Dict with executed_lines and/or missing_lines
                raw_exec = details.get("executed_lines", details.get("lines", []))
                raw_miss = details.get("missing_lines", [])
                executed = sorted(list({int(l) for l in raw_exec if isinstance(l, (int, str)) and str(l).isdigit()}))
                missing = sorted(list({int(l) for l in raw_miss if isinstance(l, (int, str)) and str(l).isdigit()}))
                total = details.get("total_statements", len(executed) + len(missing))

            ratio = float(len(executed)) / float(total) if total > 0 else (1.0 if executed else 0.0)

            # If the normalized path already exists (e.g. from multiple instances), merge
            if norm_path in results:
                existing = results[norm_path]
                merged_exec = sorted(list(set(existing.executed_lines) | set(executed)))
                merged_miss = sorted(list(set(existing.missing_lines) & set(missing)))
                tot = max(existing.total_statements, total, len(merged_exec) + len(merged_miss))
                rat = float(len(merged_exec)) / float(tot) if tot > 0 else 1.0
                results[norm_path] = FileCoverageData(
                    file_path=norm_path,
                    executed_lines=merged_exec,
                    missing_lines=merged_miss,
                    total_statements=tot,
                    coverage_ratio=round(rat, 4),
                )
            else:
                results[norm_path] = FileCoverageData(
                    file_path=norm_path,
                    executed_lines=executed,
                    missing_lines=missing,
                    total_statements=total,
                    coverage_ratio=round(ratio, 4),
                )

        return results

    def parse_coverage_file(self, coverage_file_path: Union[str, Path]) -> Dict[str, FileCoverageData]:
        """Parse an on-disk SQLite .coverage data file."""
        cov_path = Path(coverage_file_path).resolve()
        if not cov_path.exists():
            logger.warning("Coverage file does not exist: %s", cov_path)
            return {}

        try:
            import coverage
            cov_data = coverage.CoverageData(basename=str(cov_path))
            cov_data.read()

            raw_dict: Dict[str, List[int]] = {}
            for file_name in cov_data.measured_files():
                lines = cov_data.lines(file_name) or []
                raw_dict[file_name] = lines

            return self.process_raw_coverage_data(raw_dict)
        except Exception as exc:
            logger.error("Failed to parse coverage file %s: %s", cov_path, exc)
            return {}

    def build_test_execution_coverage(
        self,
        execution_id: str,
        test_name: str,
        outcome: TestExecutionOutcome,
        raw_coverage_data: Optional[Dict[str, Any]] = None,
        coverage_file: Optional[Union[str, Path]] = None,
        test_type: str = "test",
        source_revision: str = "unknown",
        application_variant: str = "buggy",
        environment_id: str = "default",
        exit_code: int = 0,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> TestExecutionCoverage:
        """Construct a complete TestExecutionCoverage record."""
        files_cov: Dict[str, FileCoverageData] = {}

        if raw_coverage_data:
            files_cov.update(self.process_raw_coverage_data(raw_coverage_data))

        if coverage_file:
            files_cov.update(self.parse_coverage_file(coverage_file))

        total_lines = sum(len(f.executed_lines) for f in files_cov.values())
        status = CoverageCollectionStatus.SUCCESS if total_lines > 0 else CoverageCollectionStatus.FAILED

        return TestExecutionCoverage(
            execution_id=execution_id,
            test_name=test_name,
            test_type=test_type,
            outcome=outcome,
            exit_code=exit_code,
            source_revision=source_revision,
            application_variant=application_variant,
            environment_id=environment_id,
            files_coverage=files_cov,
            collection_status=status,
            total_executed_lines=total_lines,
            metadata=metadata or {},
        )

