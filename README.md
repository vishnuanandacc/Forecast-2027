# Forecast 2027: Antique Candle Co

Builds the data behind ACC's 2027 revenue forecast. Rules are in `CLAUDE.md`; each notebook's spec is in `prompts/`.

Run every tool as `python -m <tool>`, not `pip` or `jupyter` directly: Windows Application Control blocks the
`.exe` launchers a venv puts in `.venv\Scripts`, but `python.exe` itself is allowed.

## Set up (once)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

## Run

1. Put the raw extracts in `data/raw/` (file names and columns are listed in `config.yaml`).
2. Set the hashing salt for this session. Ask the team for the value; never write it in a file that gets committed.
   ```powershell
   $env:ACC_HASH_SALT = "<salt>"
   ```
3. Build the datasets:
   ```powershell
   python -m nbconvert --to notebook --execute --inplace notebooks/01_build_datasets.ipynb
   ```

Outputs go to `data/processed/` (datasets and `data_dictionary.md`) and `reports/validation_report.md`.
If a check fails, the run stops and the report says which check failed and by how much.
