# CSAI 302 — Lab 11 Practice

## Overview

This lab implements and evaluates three components:

- **Part A — Two-Tier Cache:** A thread-safe shared store and a tiered cache with TTL expiration, LRU eviction, negative caching, single-flight loading, and cross-server invalidation.
- **Part B — Learned Index:** A piecewise-linear learned index with bounded prediction error, local binary search, buffered insertions, and automatic retraining.
- **Part C — Recommender System:** Item-based collaborative filtering using cosine similarity and popularity-based fallback recommendations.

The implementation is provided in `student.py`.

## Requirements

- Python 3.14.3
- Python standard library only

No additional packages are required.

## Project Files

| File | Description |
|---|---|
| `student.py` | Main implementation |
| `STUDENT_TASK.md` | Assignment specification |
| `test_student.py` | Supplied public tests |
| `test_extra.py` | Additional tests |
| `benchmark.py` | Performance benchmark |
| `results.md` | Results, analysis, and Part C answers |
| `practice_dashboard.html` | Benchmark dashboard |
| `out/` | Generated benchmark output |

## Running the Tests

Run the commands below from the repository root directory.

This project was tested using the installed Python 3.14.3 interpreter.

### 1. Public Tests

```powershell
py -3.14 .\labs\lab11\practice\test_student.py
```

**Result:** All 19 public tests passed.

### 2. Additional Tests

```powershell
py -3.14 .\labs\lab11\practice\test_extra.py
```

**Result:** All 5 additional tests passed.

The additional tests cover:

- SharedStore LRU eviction order.
- Loader failure followed by a successful retry.
- Prevention of stale fills across cache instances.
- LearnedIndex empty and duplicate-key edge cases.
- Cross-server visibility after a write-through operation.

## Running the Benchmark

Run:

```powershell
py -3.14 .\labs\lab11\practice\benchmark.py
```

The benchmark evaluates cache workloads, single-flight loading, and learned-index performance.

The generated dashboard is saved to:

```text
labs/lab11/practice/out/practice_dashboard.html
```

To update the main dashboard copy:

```powershell
Copy-Item ".\labs\lab11\practice\out\practice_dashboard.html" ".\labs\lab11\practice\practice_dashboard.html" -Force
```

To open the dashboard:

```powershell
Start-Process ".\labs\lab11\practice\practice_dashboard.html"
```

## Verified Test Results

| Test Suite | Passed | Failed |
|---|---:|---:|
| Public tests | 19 | 0 |
| Additional tests | 5 | 0 |
| **Total** | **24** | **0** |

## Environment Notes

The project was executed from an extracted course directory using the installed Python 3.14.3 interpreter.

The commands in this README use:

```powershell
py -3.14
```

They do not require a project-specific `.venv` or Git repository.

If PowerShell needs to navigate to the project directory, quote the path because its folder name contains spaces and parentheses:

```powershell
cd "C:\Users\Smart\Downloads\csai302-course-main (8)\csai302-course-main"
```

## Detailed Results

See [`results.md`](results.md) for:

- Required assignment cases.
- Cache benchmark results.
- Single-flight performance.
- Learned-index benchmark results.
- Part C questions and answers.
- Cache invariants.
- B+tree comparison.
- Implementation limitations and test evidence.
