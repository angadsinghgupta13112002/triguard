# Running the evaluation on Kaggle (free)

Kaggle gives every verified account about **30 GPU hours per week** on two NVIDIA T4 GPUs (16 GB
each). The notebook `kaggle/triguard_kaggle.ipynb` runs the sweeps listed in its cell 1 (`SWEEPS`) there
with gpt-oss 20B, one model server per GPU, two runs at a time. Nothing here costs money.

## One-time setup (already done for our account)

1. Free account at kaggle.com, phone verified (Settings → Phone verification).
2. A notebook's Settings show **GPU T4 x2** and **Internet On** as available.

## Each time you run it

1. **Build the bundle** on the Mac (after committing):
   `bash scripts/make_kaggle_bundle.sh` → `dist/triguard-kaggle.zip` (about 0.5 GB: code + detector).
2. **Upload it as a dataset:** kaggle.com → Create → **New Dataset** → drop the zip in → title
   `triguard-bundle` → keep it **Private** → Create. Kaggle unpacks the zip automatically.
3. **Import the notebook:** Create → **New Notebook** → File → **Import Notebook** →
   `kaggle/triguard_kaggle.ipynb`.
4. **Attach the data:** right panel → **Add Input** → Your Datasets → `triguard-bundle`.
5. **Settings:** Accelerator **GPU T4 x2**, Internet **On**.
6. **Pilot first (interactive, about 20-30 minutes):** run cells 1–5 one by one. Cell 5 prints the
   time per task on each GPU and the GPU memory used. Send these to Claude before the full run.
7. **Full run (unattended):** **Save Version → Save & Run All (Commit)**. It runs in the background
   (you can close the browser) for up to 12 hours. The sweep resumes if re-run, so a session that
   ends early loses nothing that finished.
8. **Download the results:** open the saved version → **Output** → `triguard-results.zip`. Give it to
   Claude, or unzip it into `runs/` on the Mac and run
   `.venv/bin/python -m eval.plots runs/sweeps/<sweep name>.json` for each sweep in `SWEEPS`.

## If something goes wrong

| Symptom | What to do |
| --- | --- |
| Cell 2: "Add the triguard-bundle dataset as an input" | Step 4 was skipped |
| Cell 4: the model does not fit or Ollama errors | Change `MODEL_TAG` in cell 1 to `qwen3:14b`, `MODEL` to `qwen3-14b-16k`, `REASONING` to `None` |
| Cell 5 takes far more than a minute per task | Stop; send cell 5's output to Claude before using more quota |
| The full run stopped early | Run it again (Save & Run All): finished runs are skipped |

Quota note: GPU time counts only while a GPU session is running. Stop the session (power icon) when
you are only reading results.
