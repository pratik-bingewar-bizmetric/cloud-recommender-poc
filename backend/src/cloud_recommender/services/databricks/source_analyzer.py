"""Deterministic, language-aware static code analyzer for Databricks notebooks, Python, and SQL (Phase D4).

Security & Integrity Guarantees:
- Never executes, imports, or evaluates retrieved source code.
- Treats all source code, comments, SQL, and literals as untrusted data.
- Redacts potential secrets, API keys, tokens, and embedded URL credentials from all evidence.
- Supports Databricks notebook cell boundaries (# COMMAND ----------) and magic commands (%python, %sql, etc.).
- Applies false-positive safeguards (e.g. .limit() before .collect()) and records confidence rationale & missing evidence.
"""

import ast
import hashlib
import re
from datetime import UTC, datetime

from cloud_recommender.schemas.databricks_source import (
    SourceComplexityMetrics,
    SourceDependencies,
    SourceFinding,
    SourceFindingConfidence,
    SourceFindingSeverity,
)

ANALYZER_VERSION = "d4-v1"

# Secret redaction patterns
_RE_URL_CREDS = re.compile(r"(https?://)([^:@/\s]+):([^@/\s]+)@", re.IGNORECASE)
_RE_AWS_KEY = re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")
_RE_DAPI_TOKEN = re.compile(r"\bdapi[a-f0-9]{16,}\b", re.IGNORECASE)
_RE_BEARER = re.compile(r"(Bearer\s+)[A-Za-z0-9\-\._~\+\/]+=*", re.IGNORECASE)
_RE_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")
_RE_KV_SECRET = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|api_key|apikey|access_key|token|connection_string)\s*([=:])\s*(['\"])[^'\"]{4,}\3"
)

_SPARK_TRANSFORMATIONS = {
    "select",
    "filter",
    "where",
    "withColumn",
    "withColumnRenamed",
    "drop",
    "join",
    "crossJoin",
    "groupBy",
    "groupby",
    "agg",
    "repartition",
    "coalesce",
    "sort",
    "orderBy",
    "distinct",
    "dropDuplicates",
    "union",
    "unionByName",
    "cache",
    "persist",
}
_SPARK_ACTIONS = {
    "collect",
    "toPandas",
    "count",
    "show",
    "take",
    "first",
    "head",
    "save",
    "saveAsTable",
    "insertInto",
    "parquet",
    "delta",
    "csv",
    "json",
}


def redact_secrets(text: str) -> str:
    """Redact potential credentials, tokens, and embedded URL passwords from text."""
    if not text:
        return ""
    scrubbed = _RE_URL_CREDS.sub(r"\1[REDACTED_CREDS]@", text)
    scrubbed = _RE_AWS_KEY.sub("[REDACTED_AWS_KEY]", scrubbed)
    scrubbed = _RE_DAPI_TOKEN.sub("[REDACTED_DATABRICKS_TOKEN]", scrubbed)
    scrubbed = _RE_BEARER.sub(r"\1[REDACTED_TOKEN]", scrubbed)
    scrubbed = _RE_JWT.sub("[REDACTED_JWT]", scrubbed)
    scrubbed = _RE_KV_SECRET.sub(
        lambda m: (
            m.group(0)
            if "[REDACTED" in m.group(0)
            else f"{m.group(1)}{m.group(2)}{m.group(3)}[REDACTED]{m.group(3)}"
        ),
        scrubbed,
    )
    return scrubbed


def compute_sha256(content: str) -> str:
    """Compute SHA-256 hex digest of source text."""
    return hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()


def _split_notebook_cells(raw_source: str, default_lang: str) -> list[tuple[str, str, int]]:
    """Split Databricks SOURCE notebook into (language, cell_code, start_line) tuples."""
    lines = raw_source.splitlines()
    cells: list[tuple[str, list[str], int]] = []
    cur_lines: list[str] = []
    cur_start = 1

    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped in ("# COMMAND ----------", "-- COMMAND ----------", "// COMMAND ----------"):
            if cur_lines:
                cells.append((default_lang, cur_lines, cur_start))
            cur_lines = []
            cur_start = idx + 1
        elif idx == 1 and stripped in (
            "# Databricks notebook source",
            "-- Databricks notebook source",
        ):
            cur_start = idx + 1
            continue
        else:
            cur_lines.append(line)

    if cur_lines:
        cells.append((default_lang, cur_lines, cur_start))

    if not cells and raw_source.strip():
        cells.append((default_lang, lines, 1))

    parsed_cells: list[tuple[str, str, int]] = []
    for base_lang, cell_lines, start_ln in cells:
        if not cell_lines:
            continue
        first_non_empty = next((ln.strip() for ln in cell_lines if ln.strip()), "")
        lang = base_lang
        cleaned_lines: list[str] = []
        for ln in cell_lines:
            s = ln.strip()
            # Unwrap Databricks MAGIC prefix if present
            if s.startswith("# MAGIC "):
                inner = s[len("# MAGIC ") :]
                cleaned_lines.append(inner)
            elif s == "# MAGIC":
                cleaned_lines.append("")
            elif s.startswith("-- MAGIC "):
                cleaned_lines.append(s[len("-- MAGIC ") :])
            else:
                cleaned_lines.append(ln)

        # Detect magic directive on first line
        if cleaned_lines:
            head = cleaned_lines[0].strip().lower()
            if head.startswith("%sql"):
                lang = "sql"
                cleaned_lines[0] = cleaned_lines[0].strip()[4:]
            elif head.startswith("%python"):
                lang = "python"
                cleaned_lines[0] = cleaned_lines[0].strip()[7:]
            elif head.startswith("%run"):
                lang = "magic_run"
            elif head.startswith("%md"):
                lang = "markdown"
            elif head.startswith("%scala"):
                lang = "scala"
            elif head == "%r" or head.startswith("%r "):
                lang = "r"
            elif head.startswith("%sh"):
                lang = "shell"
            elif head.startswith("%fs"):
                lang = "dbfs_fs"
        elif first_non_empty.startswith("%"):
            lang = "other"

        parsed_cells.append((lang, "\n".join(cleaned_lines), start_ln))

    return parsed_cells


def _make_finding_id(workspace_id: str, job_id: str, task_key: str, rule_id: str, loc: str) -> str:
    raw = f"{workspace_id}:{job_id}:{task_key}:{rule_id}:{loc}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


class _PythonAstVisitor(ast.NodeVisitor):
    """AST visitor extracting complexity, dependencies, and PySpark/Python anti-patterns."""

    def __init__(self, cell_start_line: int, source_lines: list[str]) -> None:
        self.cell_start_line = cell_start_line
        self.source_lines = source_lines
        self.function_count = 0
        self.class_count = 0
        self.conditional_branches = 0
        self.loop_count = 0
        self.current_loop_depth = 0
        self.max_loop_depth = 0
        self.imports: list[str] = []
        self.spark_transformations = 0
        self.spark_actions = 0
        self.join_count = 0
        self.udf_count = 0
        self.table_reads: dict[str, list[int]] = {}
        self.cache_calls: list[int] = []
        self.unpersist_calls: list[int] = []
        self.notebook_runs: list[str] = []
        self.rw_paths: list[str] = []
        self.external_urls: list[str] = []
        self.unresolved_dynamics: list[str] = []
        self.raw_hits: list[dict[str, object]] = []

    def _line_text(self, lineno: int) -> str:
        idx = lineno - 1
        if 0 <= idx < len(self.source_lines):
            return redact_secrets(self.source_lines[idx].strip())[:240]
        return ""

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.function_count += 1
        for dec in node.decorator_list:
            dec_name = ast.unparse(dec) if hasattr(ast, "unparse") else ""
            if "udf" in dec_name.lower():
                self.udf_count += 1
                self.raw_hits.append(
                    {
                        "rule_id": "PY_UDF_USAGE",
                        "line": self.cell_start_line + node.lineno - 1,
                        "evidence": self._line_text(node.lineno),
                        "has_limit": False,
                    }
                )
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.function_count += 1
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.class_count += 1
        self.generic_visit(node)

    def visit_If(self, node: ast.If) -> None:
        self.conditional_branches += 1
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> None:
        self.loop_count += 1
        self.current_loop_depth += 1
        self.max_loop_depth = max(self.max_loop_depth, self.current_loop_depth)
        self.generic_visit(node)
        self.current_loop_depth -= 1

    def visit_While(self, node: ast.While) -> None:
        self.loop_count += 1
        self.current_loop_depth += 1
        self.max_loop_depth = max(self.max_loop_depth, self.current_loop_depth)
        self.generic_visit(node)
        self.current_loop_depth -= 1

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.imports.append(alias.name)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        mod = node.module or ""
        if mod:
            self.imports.append(mod)
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str):
            val = node.value.strip()
            if val.startswith(("s3://", "s3a://", "abfss://", "dbfs:/", "/Volumes/", "/mnt/")):
                self.rw_paths.append(redact_secrets(val))
            elif val.startswith(("http://", "https://", "jdbc:")):
                self.external_urls.append(redact_secrets(val))
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        abs_line = self.cell_start_line + node.lineno - 1
        evidence = self._line_text(node.lineno)
        call_text = ast.unparse(node) if hasattr(ast, "unparse") else evidence
        has_limit = ".limit(" in call_text

        if isinstance(func, ast.Attribute):
            attr = func.attr
            if attr in _SPARK_TRANSFORMATIONS:
                self.spark_transformations += 1
            if attr in _SPARK_ACTIONS:
                self.spark_actions += 1
            if attr in ("join", "crossJoin"):
                self.join_count += 1

            # Check dbutils.notebook.run
            if attr == "run" and "notebook" in call_text:
                if (
                    node.args
                    and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)
                ):
                    self.notebook_runs.append(node.args[0].value)
                else:
                    self.unresolved_dynamics.append(f"dbutils.notebook.run at line {abs_line}")

            # Table reads
            if attr == "table" and node.args:
                if isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    tbl = node.args[0].value
                    self.table_reads.setdefault(tbl, []).append(abs_line)
                else:
                    self.unresolved_dynamics.append(f"spark.table(dynamic) at line {abs_line}")

            # Cache / unpersist tracking
            if attr in ("cache", "persist"):
                self.cache_calls.append(abs_line)
            elif attr == "unpersist":
                self.unpersist_calls.append(abs_line)

            # Candidate patterns
            if attr == "collect":
                self.raw_hits.append(
                    {
                        "rule_id": "PY_COLLECT",
                        "line": abs_line,
                        "evidence": evidence,
                        "has_limit": has_limit,
                    }
                )
            elif attr == "toPandas":
                self.raw_hits.append(
                    {
                        "rule_id": "PY_TO_PANDAS",
                        "line": abs_line,
                        "evidence": evidence,
                        "has_limit": has_limit,
                    }
                )
            elif attr == "crossJoin":
                self.raw_hits.append(
                    {
                        "rule_id": "PY_CARTESIAN_JOIN",
                        "line": abs_line,
                        "evidence": evidence,
                        "has_limit": False,
                    }
                )
            elif attr == "repartition":
                self.raw_hits.append(
                    {
                        "rule_id": "PY_REPARTITION_SHUFFLE",
                        "line": abs_line,
                        "evidence": evidence,
                        "has_limit": False,
                    }
                )
            elif (
                attr == "coalesce"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and node.args[0].value == 1
            ):
                self.raw_hits.append(
                    {
                        "rule_id": "PY_COALESCE_SINGLE_PARTITION",
                        "line": abs_line,
                        "evidence": evidence,
                        "has_limit": False,
                    }
                )
            elif attr in ("sort", "orderBy"):
                self.raw_hits.append(
                    {
                        "rule_id": "PY_UNNECESSARY_SORT",
                        "line": abs_line,
                        "evidence": evidence,
                        "has_limit": has_limit,
                    }
                )
            elif attr == "udf":
                self.udf_count += 1
                self.raw_hits.append(
                    {
                        "rule_id": "PY_UDF_USAGE",
                        "line": abs_line,
                        "evidence": evidence,
                        "has_limit": False,
                    }
                )

            # Action inside loop
            if self.current_loop_depth > 0 and attr in _SPARK_ACTIONS:
                self.raw_hits.append(
                    {
                        "rule_id": "PY_ACTION_IN_LOOP",
                        "line": abs_line,
                        "evidence": evidence,
                        "has_limit": False,
                    }
                )

            # Overwrite write without partitionBy
            if (
                attr == "mode"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and str(node.args[0].value).lower() == "overwrite"
            ):
                if "partitionBy" not in call_text and "replaceWhere" not in call_text:
                    self.raw_hits.append(
                        {
                            "rule_id": "PY_FULL_RELOAD_WRITE",
                            "line": abs_line,
                            "evidence": evidence,
                            "has_limit": False,
                        }
                    )

        elif isinstance(func, ast.Name) and func.id == "udf":
            self.udf_count += 1
            self.raw_hits.append(
                {
                    "rule_id": "PY_UDF_USAGE",
                    "line": abs_line,
                    "evidence": evidence,
                    "has_limit": False,
                }
            )

        self.generic_visit(node)


_PY_RULE_METADATA: dict[str, dict[str, str]] = {
    "PY_COLLECT": {
        "category": "driver_memory_risk",
        "severity": "medium",
        "pattern": "Driver collection via .collect() detected",
        "impact": "Pulls all partition data to the Spark driver node; may cause driver OOM if dataset size grows.",
        "improvement": "Avoid .collect() on unbounded DataFrames; use distributed writes, aggregations, or .limit(N) if bounded sampling is intended.",
        "effort": "low",
        "validation": "Verify DataFrame row count and driver memory headroom before modifying.",
    },
    "PY_TO_PANDAS": {
        "category": "driver_memory_risk",
        "severity": "medium",
        "pattern": "Driver conversion via .toPandas() detected",
        "impact": "Transfers distributed Spark DataFrame into single-node driver memory.",
        "improvement": "Use Spark native aggregations, pandas API on Spark (pyspark.pandas), or Arrow-backed bounded extracts.",
        "effort": "medium",
        "validation": "Confirm dataset row count or switch to distributed processing.",
    },
    "PY_ACTION_IN_LOOP": {
        "category": "iteration_overhead",
        "severity": "high",
        "pattern": "Spark action executed inside a Python loop",
        "impact": "Triggers sequential Spark job scheduling and metadata overhead per iteration instead of vectorized execution.",
        "improvement": "Batch inputs using DataFrame union/join or parameterized SQL rather than per-item loop actions.",
        "effort": "medium",
        "validation": "Inspect loop iteration count and per-iteration Spark job duration.",
    },
    "PY_UDF_USAGE": {
        "category": "serialization_overhead",
        "severity": "medium",
        "pattern": "Python UDF usage detected",
        "impact": "Requires row-by-row Python-JVM serialization and bypasses Catalyst optimizer.",
        "improvement": "Replace standard Python UDFs with built-in pyspark.sql.functions or vectorized Pandas UDFs where applicable.",
        "effort": "medium",
        "validation": "Benchmark task CPU time with native Spark SQL functions vs UDF.",
    },
    "PY_CARTESIAN_JOIN": {
        "category": "shuffle_and_join",
        "severity": "high",
        "pattern": "Explicit .crossJoin() (Cartesian product) detected",
        "impact": "Produces O(N*M) intermediate rows and heavy network shuffle.",
        "improvement": "Add explicit join keys or range predicates, or confirm one side is a tiny broadcast lookup.",
        "effort": "medium",
        "validation": "Verify row counts of both sides of the cross join.",
    },
    "PY_REPARTITION_SHUFFLE": {
        "category": "shuffle_and_join",
        "severity": "low",
        "pattern": "Explicit .repartition() call detected",
        "impact": "Forces a full network shuffle; may be redundant if Adaptive Query Execution (AQE) is active.",
        "improvement": "Evaluate whether .repartition() is required for output file sizing or if AQE coalescing handles it.",
        "effort": "low",
        "validation": "Compare stage shuffle bytes with and without explicit repartition.",
    },
    "PY_COALESCE_SINGLE_PARTITION": {
        "category": "parallelism_bottleneck",
        "severity": "medium",
        "pattern": ".coalesce(1) detected",
        "impact": "Forces all upstream data processing onto a single Spark task/executor, eliminating parallelism.",
        "improvement": "Use .coalesce(1) only immediately before small single-file exports; otherwise allow multi-partition output.",
        "effort": "low",
        "validation": "Inspect output data volume and downstream reader requirements.",
    },
    "PY_UNNECESSARY_SORT": {
        "category": "shuffle_and_join",
        "severity": "low",
        "pattern": "Global .sort() / .orderBy() detected",
        "impact": "Requires range-partitioning shuffle across executors; unnecessary unless downstream requires strict global order.",
        "improvement": "Use sortWithinPartitions() if local ordering suffices, or remove ordering before unordered aggregations/writes.",
        "effort": "low",
        "validation": "Confirm whether downstream consumer depends on global row ordering.",
    },
    "PY_CACHE_WITHOUT_UNPERSIST": {
        "category": "memory_management",
        "severity": "low",
        "pattern": ".cache()/.persist() called without corresponding .unpersist()",
        "impact": "Retains cached blocks in executor memory/disk until job completion or eviction.",
        "improvement": "Call .unpersist() once the cached DataFrame is no longer reused, or remove caching if read only once.",
        "effort": "low",
        "validation": "Verify reuse count of the cached DataFrame.",
    },
    "PY_REPEATED_TABLE_READ": {
        "category": "redundant_io",
        "severity": "medium",
        "pattern": "Same table read multiple times in script",
        "impact": "Performs redundant storage scans unless Delta caching or explicit reuse is applied.",
        "improvement": "Read the table once into a shared DataFrame variable and reuse (with .cache() if branched).",
        "effort": "low",
        "validation": "Check Spark SQL query plan for duplicate FileScan nodes.",
    },
    "PY_FULL_RELOAD_WRITE": {
        "category": "write_amplification",
        "severity": "medium",
        "pattern": "Unpartitioned overwrite write (.mode('overwrite')) detected",
        "impact": "Rewrites the entire target table/path on every run instead of incremental or partition-level updates.",
        "improvement": "Consider Delta MERGE or dynamic partition overwrite / replaceWhere for incremental datasets.",
        "effort": "medium",
        "validation": "Verify whether target table requires full replacement or supports incremental keys.",
    },
}


def analyze_source_code(
    raw_source: str,
    language_hint: str,
    workspace_id: str,
    job_id: str,
    task_key: str,
    source_object_id: str | None = None,
    source_path: str | None = None,
    source_hash: str | None = None,
) -> tuple[SourceComplexityMetrics, SourceDependencies, list[SourceFinding]]:
    """Run deterministic, non-executing static analysis on notebook, Python, or SQL source."""
    now = datetime.now(UTC)
    lang_norm = (language_hint or "python").strip().lower()
    if lang_norm not in ("python", "sql", "scala", "r"):
        lang_norm = "python"

    lines = raw_source.splitlines()
    cells = _split_notebook_cells(raw_source, lang_norm)

    metrics = SourceComplexityMetrics(
        source_lines=len(lines),
        executable_code_lines=sum(
            1 for ln in lines if ln.strip() and not ln.strip().startswith(("#", "--"))
        ),
        notebook_cell_count=len(cells),
        static_analysis_coverage="full_ast_and_sql"
        if lang_norm in ("python", "sql")
        else "partial_text",
    )

    deps = SourceDependencies()
    findings: list[SourceFinding] = []
    seen_finding_keys: set[str] = set()

    def _add_finding(
        rule_id: str,
        lang: str,
        loc: str,
        evidence: str,
        category: str,
        severity: SourceFindingSeverity,
        pattern: str,
        impact: str,
        improvement: str,
        applicability: str,
        confidence: SourceFindingConfidence,
        rationale: str,
        missing_ev: str,
        effort: str,
        validation: str,
    ) -> None:
        fid = _make_finding_id(workspace_id, job_id, task_key, rule_id, loc)
        if fid in seen_finding_keys:
            return
        seen_finding_keys.add(fid)
        findings.append(
            SourceFinding(
                finding_id=fid,
                workspace_id=workspace_id,
                job_id=job_id,
                task_key=task_key,
                source_object_id=source_object_id,
                source_path=source_path,
                source_hash_or_revision=source_hash,
                language=lang,
                rule_id=rule_id,
                finding_category=category,
                severity=severity,
                source_location=loc,
                sanitized_evidence=redact_secrets(evidence),
                observed_pattern=pattern,
                potential_impact=impact,
                proposed_improvement=improvement,
                applicability_conditions=applicability,
                confidence=confidence,
                confidence_rationale=rationale,
                missing_evidence=missing_ev,
                estimated_implementation_effort=effort,
                validation_approach=validation,
                retrieval_timestamp=now,
            )
        )

    for cell_lang, cell_code, start_ln in cells:
        if cell_lang == "magic_run":
            target = cell_code.strip()[4:].strip()
            if target:
                deps.notebook_references.append(target)
            continue

        if cell_lang == "python":
            try:
                tree = ast.parse(cell_code)
            except SyntaxError:
                metrics.static_analysis_coverage = "partial_syntax_fallback"
                continue

            visitor = _PythonAstVisitor(start_ln, cell_code.splitlines())
            visitor.visit(tree)

            metrics.function_count += visitor.function_count
            metrics.class_count += visitor.class_count
            metrics.conditional_branches += visitor.conditional_branches
            metrics.loop_count += visitor.loop_count
            metrics.nested_loop_depth = max(metrics.nested_loop_depth, visitor.max_loop_depth)
            metrics.spark_transformation_count += visitor.spark_transformations
            metrics.spark_action_count += visitor.spark_actions
            metrics.join_count += visitor.join_count
            metrics.udf_usage_count += visitor.udf_count

            deps.python_imports.extend(visitor.imports)
            deps.dbutils_notebook_runs.extend(visitor.notebook_runs)
            deps.read_write_paths.extend(visitor.rw_paths)
            deps.external_service_references.extend(visitor.external_urls)
            deps.unresolved_dynamic_references.extend(visitor.unresolved_dynamics)
            for tbl_name in visitor.table_reads:
                deps.sql_table_references.append(tbl_name)

            # Process AST raw hits with false-positive safeguards
            for hit in visitor.raw_hits:
                rule_id = str(hit["rule_id"])
                line_no = int(hit["line"])  # type: ignore[call-overload]
                ev = str(hit["evidence"])
                has_limit = bool(hit.get("has_limit", False))
                meta = _PY_RULE_METADATA[rule_id]

                sev = SourceFindingSeverity(meta["severity"])
                conf = SourceFindingConfidence.MEDIUM
                rationale = "Observed directly in Python AST."
                applicability = "Applicable when the target DataFrame is non-trivial in size."
                if has_limit and rule_id in ("PY_COLLECT", "PY_TO_PANDAS", "PY_UNNECESSARY_SORT"):
                    sev = SourceFindingSeverity.LOW
                    conf = SourceFindingConfidence.LOW
                    rationale = (
                        "Call is bounded by .limit(); likely intentional small-result inspection."
                    )
                    applicability = (
                        "Only impactful if the .limit() bound is large or inside a tight loop."
                    )

                _add_finding(
                    rule_id=rule_id,
                    lang="python",
                    loc=f"line {line_no}",
                    evidence=ev,
                    category=meta["category"],
                    severity=sev,
                    pattern=meta["pattern"],
                    impact=meta["impact"],
                    improvement=meta["improvement"],
                    applicability=applicability,
                    confidence=conf,
                    rationale=rationale,
                    missing_ev="Actual runtime DataFrame row count and byte volume unavailable without execution telemetry.",
                    effort=meta["effort"],
                    validation=meta["validation"],
                )

            # Cache without unpersist
            if visitor.cache_calls and not visitor.unpersist_calls:
                meta = _PY_RULE_METADATA["PY_CACHE_WITHOUT_UNPERSIST"]
                _add_finding(
                    rule_id="PY_CACHE_WITHOUT_UNPERSIST",
                    lang="python",
                    loc=f"line {visitor.cache_calls[0]}",
                    evidence=f".cache()/.persist() at line(s) {visitor.cache_calls} without .unpersist()",
                    category=meta["category"],
                    severity=SourceFindingSeverity.LOW,
                    pattern=meta["pattern"],
                    impact=meta["impact"],
                    improvement=meta["improvement"],
                    applicability="Applies when cached DataFrames persist past their final downstream action.",
                    confidence=SourceFindingConfidence.MEDIUM,
                    rationale="AST detected cache/persist calls with zero matching unpersist calls in notebook.",
                    missing_ev="Executor memory pressure metrics.",
                    effort=meta["effort"],
                    validation=meta["validation"],
                )

            # Repeated table reads
            for tbl, line_list in visitor.table_reads.items():
                if len(line_list) > 1:
                    meta = _PY_RULE_METADATA["PY_REPEATED_TABLE_READ"]
                    _add_finding(
                        rule_id="PY_REPEATED_TABLE_READ",
                        lang="python",
                        loc=f"lines {', '.join(str(x) for x in line_list)}",
                        evidence=f"Table '{tbl}' read {len(line_list)} times",
                        category=meta["category"],
                        severity=SourceFindingSeverity.MEDIUM,
                        pattern=meta["pattern"],
                        impact=meta["impact"],
                        improvement=meta["improvement"],
                        applicability="Applies when the table is not already Delta-cached or small.",
                        confidence=SourceFindingConfidence.HIGH,
                        rationale=f"Same literal table name '{tbl}' passed to .table() {len(line_list)} times.",
                        missing_ev="Table byte size and Spark plan caching state.",
                        effort=meta["effort"],
                        validation=meta["validation"],
                    )

        elif cell_lang == "sql":
            sql_upper = cell_code.upper()
            sql_lines = cell_code.splitlines()
            stmts = [s.strip() for s in cell_code.split(";") if s.strip()]
            metrics.sql_statement_count += len(stmts)

            # Extract SQL table references
            tbl_matches = re.findall(
                r"(?i)\b(?:FROM|JOIN|INTO|TABLE)\s+([a-zA-Z0-9_.\-]+)", cell_code
            )
            tbl_counts: dict[str, int] = {}
            for tm in tbl_matches:
                if tm.upper() not in ("SELECT", "VALUES", "SET", "WHERE"):
                    deps.sql_table_references.append(tm)
                    tbl_counts[tm] = tbl_counts.get(tm, 0) + 1

            metrics.join_count += len(re.findall(r"(?i)\bJOIN\b", cell_code))

            for offset, ln in enumerate(sql_lines):
                abs_ln = start_ln + offset
                u = ln.upper()
                if re.search(r"\bSELECT\s+(?:DISTINCT\s+|ALL\s+)?\*", u):
                    _add_finding(
                        rule_id="SQL_SELECT_STAR",
                        lang="sql",
                        loc=f"line {abs_ln}",
                        evidence=ln.strip()[:200],
                        category="column_pruning",
                        severity=SourceFindingSeverity.LOW,
                        pattern="SELECT * projection detected",
                        impact="Reads all columns from Parquet/Delta files, bypassing columnar pruning.",
                        improvement="Project only required columns explicitly.",
                        applicability="Impactful on wide tables (>20 columns) or large scans.",
                        confidence=SourceFindingConfidence.HIGH,
                        rationale="Explicit SELECT * found in SQL statement.",
                        missing_ev="Table column count and file scan bytes.",
                        effort="low",
                        validation="Inspect table schema width and downstream column usage.",
                    )
                if "CROSS JOIN" in u:
                    _add_finding(
                        rule_id="SQL_CARTESIAN_JOIN",
                        lang="sql",
                        loc=f"line {abs_ln}",
                        evidence=ln.strip()[:200],
                        category="shuffle_and_join",
                        severity=SourceFindingSeverity.HIGH,
                        pattern="SQL CROSS JOIN detected",
                        impact="Generates Cartesian product of input relations.",
                        improvement="Verify join key predicates or ensure one relation is a small 1-row/lookup table.",
                        applicability="High risk unless one relation is strictly small.",
                        confidence=SourceFindingConfidence.HIGH,
                        rationale="CROSS JOIN keyword observed in SQL.",
                        missing_ev="Input relation row counts.",
                        effort="medium",
                        validation="Inspect EXPLAIN plan and input cardinalities.",
                    )
                if "SELECT DISTINCT" in u:
                    _add_finding(
                        rule_id="SQL_UNNECESSARY_DISTINCT",
                        lang="sql",
                        loc=f"line {abs_ln}",
                        evidence=ln.strip()[:200],
                        category="shuffle_and_join",
                        severity=SourceFindingSeverity.LOW,
                        pattern="SELECT DISTINCT detected",
                        impact="Forces a global hash/sort aggregate shuffle to deduplicate rows.",
                        improvement="Confirm whether upstream keys are already unique or deduplication is required.",
                        applicability="Applies when input is already unique by primary key.",
                        confidence=SourceFindingConfidence.LOW,
                        rationale="SELECT DISTINCT clause found; requires schema uniqueness context.",
                        missing_ev="Primary key / uniqueness constraints of source tables.",
                        effort="low",
                        validation="Check whether duplicates exist in source relation.",
                    )
                if "INSERT OVERWRITE" in u or "CREATE OR REPLACE TABLE" in u:
                    _add_finding(
                        rule_id="SQL_FULL_RELOAD",
                        lang="sql",
                        loc=f"line {abs_ln}",
                        evidence=ln.strip()[:200],
                        category="write_amplification",
                        severity=SourceFindingSeverity.MEDIUM,
                        pattern="Full-table overwrite / replace pattern detected",
                        impact="Rebuilds entire target table per execution instead of incremental MERGE.",
                        improvement="Evaluate Delta MERGE or partition-scoped replacement for large tables.",
                        applicability="Applies to growing historical tables.",
                        confidence=SourceFindingConfidence.MEDIUM,
                        rationale="Full overwrite DDL/DML detected.",
                        missing_ev="Target table size and daily delta ratio.",
                        effort="medium",
                        validation="Compare full table size vs daily changed row percentage.",
                    )

            if "ORDER BY" in sql_upper and "LIMIT" not in sql_upper:
                _add_finding(
                    rule_id="SQL_EXPENSIVE_SORT",
                    lang="sql",
                    loc=f"line {start_ln}",
                    evidence="ORDER BY without LIMIT in SQL cell",
                    category="shuffle_and_join",
                    severity=SourceFindingSeverity.LOW,
                    pattern="Unbounded SQL ORDER BY without LIMIT",
                    impact="Performs full global sort across all output rows.",
                    improvement="Remove ORDER BY if downstream storage/query does not depend on physical order.",
                    applicability="Applies to intermediate ETL tables or large unpaged queries.",
                    confidence=SourceFindingConfidence.MEDIUM,
                    rationale="ORDER BY present in SQL block without LIMIT.",
                    missing_ev="Result set cardinality.",
                    effort="low",
                    validation="Verify whether downstream requires sorted output.",
                )

            for tname, cnt in tbl_counts.items():
                if cnt > 1:
                    _add_finding(
                        rule_id="SQL_REPEATED_TABLE_SCAN",
                        lang="sql",
                        loc=f"line {start_ln}",
                        evidence=f"Table '{tname}' referenced {cnt} times in SQL cell",
                        category="redundant_io",
                        severity=SourceFindingSeverity.LOW,
                        pattern="Repeated table reference in SQL block",
                        impact="May scan the same table multiple times unless consolidated into a CTE.",
                        improvement="Consider consolidating repeated base scans into a single WITH CTE.",
                        applicability="Applies when filter predicates are identical or overlapping.",
                        confidence=SourceFindingConfidence.LOW,
                        rationale=f"Table '{tname}' appears {cnt} times in SQL FROM/JOIN clauses.",
                        missing_ev="Spark SQL physical plan scan reuse.",
                        effort="low",
                        validation="Review EXPLAIN plan for shared FileScan.",
                    )

    # Deduplicate dependencies
    deps.notebook_references = sorted(set(deps.notebook_references))
    deps.dbutils_notebook_runs = sorted(set(deps.dbutils_notebook_runs))
    deps.python_imports = sorted(set(deps.python_imports))
    deps.sql_table_references = sorted(set(deps.sql_table_references))
    deps.read_write_paths = sorted(set(deps.read_write_paths))
    deps.external_service_references = sorted(set(deps.external_service_references))
    deps.unresolved_dynamic_references = sorted(set(deps.unresolved_dynamic_references))

    metrics.import_dependencies = len(deps.python_imports)
    metrics.external_dependencies_count = len(deps.external_service_references) + len(
        deps.read_write_paths
    )

    return metrics, deps, findings
