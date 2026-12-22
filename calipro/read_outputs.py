# -*- coding: utf-8 -*-
"""
Created on Wed Oct 21 15:36:52 2026

@author: mmunip

This file reads the ABM output file (Output_Biomarkers.csv)
into the format used by eval_model_performance.


"""

import numpy as np
import pandas as pd

# Viability as the LIVE/DEAD assay would see it: dead cells stop being
# stainable as serum DNase degrades their DNA, modelled as first-order loss
# with this half-life. 0.56 d in 10% FBS (Zhou et al. 2011, Biotechnol J
# 6:513, Fig. 3), scaled x10 for the 1% FBS culture medium. Same value and
# method as the NM pipeline (ABM.py, DEAD_CELL_HALF_LIFE_DAYS).
DEAD_CELL_HALF_LIFE_DAYS = 5.6
CLEARED_VIABILITY_COL = 'Viability Cleared(%)'


def add_cleared_viability(t, half_life_days=DEAD_CELL_HALF_LIFE_DAYS):
    """
    Add CLEARED_VIABILITY_COL to one run's output table:
    live / (live + dead cells still stainable) x 100. Deaths per timepoint
    are the increase in the cumulative 'Dead Cells'; each decays by
    exp(-ln 2 * dt / half-life) per step. With an infinite half-life this
    equals the ABM's own 'Viability Rate(%)'.
    """
    dead = t['Dead Cells'].to_numpy(dtype=float)
    live = t['Live Cells'].to_numpy(dtype=float)
    dt = np.diff(t['Day'].to_numpy(dtype=float), prepend=0.0)
    deaths = np.diff(dead, prepend=0.0)
    present = np.empty_like(dead)
    acc = 0.0
    for i in range(len(dead)):
        acc = acc * np.exp(-np.log(2) * dt[i] / half_life_days) + deaths[i]
        present[i] = acc
    total = live + present
    with np.errstate(invalid='ignore', divide='ignore'):
        t[CLEARED_VIABILITY_COL] = np.where(total > 0, 100.0 * live / total, np.nan)
    return t

def read_outputs(files):
    """

    Parameters
    ----------
    files : list of str
        paths to the output csv of each run, in the same order as the rows
        of paramMatrix (file i is run i)

    Returns
    -------
    model_out : dict
        {output column name: timepoints x runs array}, one entry for every
        column in the output files (e.g. 'Total Cells')
    days : ndarray
        day of each timepoint (row), from the 'Day' column

    """
    # read every run's output table
    tables = [pd.read_csv(f) if f is not None else None for f in files]
    # strip stray spaces from column names (e.g. ' Total Cells')
    for t in tables:
        if t is not None:
            t.columns = [c.strip() for c in t.columns]
            if {'Live Cells', 'Dead Cells', 'Day'} <= set(t.columns):
                add_cleared_viability(t)
    ok = [t for t in tables if t is not None]
    if not ok:
        raise ValueError("no model output to read: every run failed")


    # all runs must record the same timepoints to be compared
    # (index by position: comparing DataFrames with == is elementwise, so list.index can't be used)
    first = files[next(i for i, t in enumerate(tables) if t is not None)]
    days = ok[0]['Day'].to_numpy()
    for f, t in zip(files, tables):
        if t is not None and (len(t) != len(days) or not np.allclose(t['Day'], days)):
            raise ValueError(f"{f}: timepoints differ from {first}")

    # one timepoints x runs array per output column
    missing = np.full(len(days), np.nan)
    model_out = {col: np.column_stack([t[col].to_numpy(dtype=float) if t is not None else missing
                                   for t in tables])
             for col in ok[0].columns}

    return model_out, days
