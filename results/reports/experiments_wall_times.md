# Experiment wall times (python -m python.experiments.run_all_experiments)

n_sym (sweeps) = 512; cfg_hash after the run = `53c2ac036aba4e9883d020326866d5ef3d6ebfed`

| step | command | exit | wall [s] |
|---|---|---|---|
| A  experiment_cordic | `python -m python.experiments.experiment_cordic` | 0 | 10.0 |
| B  experiment_lut | `python -m python.experiments.experiment_lut --n-sym 512` | 0 | 3.5 |
| F  experiment_final (C -> D -> cap -> E -> derive -> wrappers -> ladder) | `python -m python.experiments.experiment_final --n-sym 512` | 0 | 117.2 |
| P  plot_baseline | `python -m python.experiments.plot_baseline` | 0 | 3.8 |
| S  results_summary | `python -m python.experiments.results_summary` | 0 | 0.4 |
| **total** | | 0 | **135.0** |
