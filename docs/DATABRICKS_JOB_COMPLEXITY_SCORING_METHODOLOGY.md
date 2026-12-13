# Databricks Job Complexity Scoring Methodology

> **Date:** 1 December 2026  
> **Scoring Version:** `d6-complexity-v1`  
> **Implementation:** `backend/src/cloud_recommender/services/databricks/optimization_service.py` (`assess_job_complexity`)

---

## 1. Core Principles

1. **Independence of Dimensions:** Workload category, job complexity (`Small` | `Medium` | `Large` | `Insufficient evidence`), implementation effort (`Low` | `Medium` | `High`), and recommendation priority (`Critical` | `High` | `Medium` | `Low`) are computed independently.
2. **Never Treat Unavailable Metrics as Zero:** Missing execution history, inaccessible source code, or blocked billing telemetry are marked `available: false, score: null` and excluded from the denominator (`available_max`).
3. **Preliminary Classification Labeling:** Any assessment with one or more missing signals sets `is_preliminary = true` and records exact `missing_signals`.

---

## 2. Weighted Scoring Dimensions (Max 100 Points)

| Dimension | Max Score | Signal Source | Missing Handling |
| :--- | :---: | :--- | :--- |
| `task_count` | 20 | D3 Job Tasks | Always available |
| `dag_depth` | 15 | D3 Task `depends_on` graph | Always available |
| `execution_history` | 15 | D3 Run count, success rate, p90 duration | `null` if `HISTORY_UNAVAILABLE` or 0 runs |
| `source_complexity` | 15 | D4 Accessible job-associated `source_lines` + findings | `null` if no accessible job source |
| `dependencies` | 10 | D3 `python_wheel_task` / D4 `python_imports` | `null` if no source & no wheel |
| `compute_requirements` | 10 | D3 Serverless / Automated / All-Purpose mix | `null` if no compute metadata |
| `schedule_and_concurrency` | 10 | D3 Quartz schedule & `max_concurrent_runs` | Always available |
| `billing_and_data_volume` | 5 | D5 `billing_coverage == AVAILABLE` | `null` if billing blocked |

---

## 3. Classification Thresholds

- `evidence_completeness = available_max / 100.0`
- If `evidence_completeness < 0.35`: **`Insufficient evidence`** (`total_score = null`)
- Otherwise `normalized_score = round((raw_score / available_max) * 100)`:
  - `< 35`: **`Small`**
  - `35–69`: **`Medium`**
  - `>= 70`: **`Large`**

