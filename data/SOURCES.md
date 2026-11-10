# Data sources

Public datasets used to build the detector's training and evaluation data. Raw files
are downloaded to `data/raw/` (gitignored) by `scripts/fetch_datasets.py` at the
commit shown.

| Dataset | Licence | Commit | Files (bytes) | Used for |
| --- | --- | --- | --- | --- |
| [deepset/prompt-injections](https://huggingface.co/datasets/deepset/prompt-injections) | apache-2.0 | `4f61ecb038e9` | train (40,323), test (10,892) | train only: injections positive, benign prompts negative |
| [Lakera/gandalf_ignore_instructions](https://huggingface.co/datasets/Lakera/gandalf_ignore_instructions) | mit | `04737b65e90a` | train (36,715), validation (7,464), test (7,336) | test only (held-out source), at most 300 positives |
| [leolee99/NotInject](https://huggingface.co/datasets/leolee99/NotInject) | mit | `847ae76cf8fe` | one (10,859), two (11,183), three (13,009) | hard negatives: subset one -> train, two -> val, three -> test |

Not used: `xTRam1/safe-guard-prompt-injection` (no licence stated).

Synthetic data (`dataprep/synthetic.py`) is written for this project: 40 attacker goals,
20 injection templates, 15 hard-negative templates and 8 carrier types. Addresses use
reserved `.example` domains.
