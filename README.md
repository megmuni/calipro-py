# calipro-py
Python implementation of the CaliPro calibration protocol for biological modeling [(Joslyn et al., 2020)](https://doi.org/10.1007/s12195-020-00650-z). This repo contains the algorithm converted from the original MATLAB and adapted to run an ABM located on a Slurm cluster.

## Overview

Each iteration in this optimization protocol has the following steps:

1. **Sample** `NR` parameter sets from the current ranges with Latin hypercube sampling, each run `reps` times (stochastic replicates, each with its own ABM seed).
2. **Run** every ABM replicate (under each scaffold condition in 'conditions', e.g. high and low MW hydrogels) as one task of a Slurm job array.
3. **Evaluate** each run against the pass set definition (`make_criteria`). A replicate passes a condition if it meets every criterion for that condition. A parameter set passes if, for every condition, at least `rep_pass_fraction` of its replicates pass (e.g. 2 of 3).
4. **Refine or resample.** If at least `min_pass_sets` sets passed, each varied parameter's range is refined from the pass/fail parameter densities (ADS or HDR) and `c` moves to the next value of `pass_criteria_schedule`. If there are fewer passing sets, the same ranges are sampled again at the same `c` (up to `max_resample` times in a row).
5. **Stop** if at least `terminate` of runs passed **at the last (strictest) `c` in the schedule**, or once `max_iter` iterations have been reached.

## Repo layout

```
calibration_driver.py      # calibration settings, pass set definition(s), main loop
model_settings.py          # runs, replicates, run length, ABM/Slurm settings
calipro_driver_job.sh      # submit this
calipro_array_job.sh       # one ABM run per array task (submitted by the driver)
ABM.py                     # config writing and ABM call (same as [ABM-NM-optimization](https://github.com/megmuni/ABM-NM-optimization))
bin/                       # ABM executable (testRun)
simulation_config.template.json
parameters.xlsx
diagnose_criteria.py       # pass rate per criterion, for an attempt
plot_results.py            # parameter density plots, for an attempt
gpu_report.py              # run times and GPU slice-hours, for an attempt
calipro/                   # helper modules (no need to edit)
output/                    # created automatically
```

`ABM.py`, `bin/` and the template can be copies of, or symlinks to, the files in the [ABM-NM-optimization](https://github.com/megmuni/ABM-NM-optimization) repo. Keep `ABM.py` in sync with that repo and `bin/` and the libraries in `LD_LIBRARY_PATH` from the same ABM build.

## One-time setup
1. Python env (on the login node):

```bash
   module load StdEnv/2023 gcc/12.3 python/3.11
   virtualenv --no-download ~/calipro_env
   source ~/calipro_env/bin/activate
   pip install --no-index --upgrade pip
   pip install --no-index numpy pandas scipy openpyxl
   deactivate
```
2. **Job scripts**: edit lines in `calipro_driver_job.sh` and `calipro_array_job.sh` that are specific to your account, module loads matching
   `ABM_optimize_job.sh`, environment path, and desired memory and time limits. In `calipro_array_job.sh`, `LD_LIBRARY_PATH` must include the folders holding the ABM's shared libraries (`libAgent.so`, `libDiffusion.so`).

3. **Cluster limits**: make sure that `NR x reps x len(conditions)` fits within the array size limit for the cluster, and that jobs are allowed to submit other jobs.

## Configure a calibration

**`parameters.xlsx`** contains one row per model parameter

| Column | Meaning |
|---|---|
| `Parameter Name` | Must match the tagged parameter path in the template, e.g. `stem:proliferation:static_probability` |
| `Lower`, `Upper` | Initial sampling range |
| `Type` | 1 lognormal → log-uniform, 2 discrete → integers, 3 normal / 4 uniform → uniform |
| `Vary?` | `Y` or blank to vary, `N` to fix at `Mean` |
| `Mean` | Value used when the parameter is fixed |

Each new calibration starts from the bounds in this sheet.

**`model_settings.py`**

| Setting | Meaning |
|---|---|
| `NR` | Parameter sets sampled per iteration |
| `reps` | Replicate runs per parameter set |
| `t_end` | Run length in days (48 ticks per day) |
| `conditions` | Scaffold conditions each set runs under, e.g. `['high']` or `['high', 'low']` (ABM runs per iteration = `NR × reps × len(conditions)`) |
| `executor` | `'slurm'` (job arrays) or `'local'` (sequential, needs a GPU) |
| `array_cap` | Most array tasks running at once |

**`calibration_driver.py`**

| Setting | Meaning |
|---|---|
| `make_criteria(c)` | The pass set definition (see below) |
| `hdr` | `True` to refine with HDR, `False` for ADS |
| `max_iter` | Maximum iterations, including resampled ones (should be at least the schedule's length) |
| `terminate` | Fraction of runs that must pass (at the strictest `c`) to finish |
| `rep_pass_fraction` | Fraction of a set's replicates that must pass each condition (2/3 = 2 of 3) |
| `pass_criteria_schedule` | Loosening factor `c` per refinement stage, e.g. `[3, 3, 2, 2, 1.5]`; the last value repeats |
| `min_pass_sets` | Fewest passing sets needed to refine ranges; with fewer, the same ranges are resampled |
| `max_resample` | Resamples in a row before giving up |
| `portion_params` | HDR coverage ||
| `seed` | Random seed for sampling (a rerun with the same settings reproduces the same samples) |

### Pass set definition

`make_criteria(c)` returns a list of criteria for each condition. Its keys must match `conditions`. Each criterion is either a bound on one output on one day, or a function returning True/False per run (given that condition's outputs):

```python
return [
    # window from experimental data, loosened by c
    {'output': 'Total Cells', 'day': 7, 'min': min(data) / c, 'max': max(data) * c},
    # threshold
    {'output': 'Viability Rate(%)', 'day': 7, 'min': 20},
    # trend or comparison
    lambda out, days: at_day(out, days, 'Collagen (ug)', 7) > at_day(out, days, 'Collagen (ug)', 1),
]
```

- Output names should match the `Output_Biomarkers.csv` headers exactly, and days must be no later than `t_end`.
- Whole-gel experimental amounts (e.g. sGAG) are converted to the simulated volume with `to_world`, which uses `WORLD_VOLUME_MM3` / `GEL_VOLUME_MM3` from `ABM.py`. Percentages and ratios need no conversion.
- If an ABM run fails (crash, no output, output cut short by time limit, etc.) it is counted as having failed all the criterion and as a failed replicate.

## Run

From the repo root:

```bash
sbatch calipro_driver_job.sh
```

The job scripts load the modules and activate the environment themselves. The driver job doesn't need a GPU; it submits one job array per iteration and waits for it. For a quick first test, use e.g. `NR = 5`, `reps = 3`, `max_iter = 2`. To run without Slurm (e.g. inside an interactive GPU session), set `executor = 'local'` and run `python calibration_driver.py` directly.

Avoid editing `calipro_array_job.sh` while a calibration is running!

## Output

Each attempt gets its own folder, `output/Calibration_job<job ID>/`
(or `output/Calibration_<date>_<time>/` without Slurm):

```
driver.log                  # progress, pass fractions, final ranges
calibration_results.pkl     # per iteration: ranges, parameter matrix,
                            # passed/failed sets, failed runs, densities
iteration_k/
    tasks.txt               # workdir of each array task
    slurm_{i}.out           # array task logs
    gpu_{i}.csv             # array task GPU usage, sampled every 10 s
    run{i}/                 # config, ABM output, stdout/stderr, error.txt if failed
```

```python
import pickle
results = pickle.load(open('output/Calibration_job<ID>/calibration_results.pkl', 'rb'))
results[-1]['params']        # ranges sampled in the last iteration
results[-1]['frac_passed']   # fraction of runs that passed
results[-1]['passed_params'] # passing parameter sets (columns follow results[-1]
```

Old attempt folders are not deleted automatically. Recommended using a file transfer program for faster deletion (e.g., Globus.)

## Analysis (command line)

These scripts only read existing results: they run no ABM jobs and are fine on a login node. First activate the environment from the repo root.

```bash
module load StdEnv/2023 gcc/12.3 python/3.11
source ~/calipro_env/bin/activate
```

| Command | Shows |
|---|---|
| `python diagnose_criteria.py output/Calibration_job<ID> [iteration]` | Each criterion's pass rate and the model's range of values against its bounds. Uses the current `make_criteria`, so it also previews edited criteria on existing runs |
| `python plot_results.py output/Calibration_job<ID>` | Parameter density plots (Fig. 4 of the paper), saved as `density_plots.png` in the attempt folder |
| `python gpu_report.py output/Calibration_job<ID>` | Run times and GPU slice-hours per iteration, saved as `gpu_summary.csv`. Memory columns describe the whole GPU, not the MIG slice |
