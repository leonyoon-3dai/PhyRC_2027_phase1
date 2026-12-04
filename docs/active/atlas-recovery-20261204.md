# Atlas recovery for December 4, 2026

This branch recovers the source files archived in the final private Hugging Face snapshot, sealed at 16:30:07 KST on December 4, 2026.

- Dataset `leonayoon/phyrc-dressing-atlas`
- Backup branch `atlas-final-20261204`
- Backup revision `0bd22b99f5d2b5543ece5a0e036dcaf753a8eeaf`

With read access to the dataset, restore and verify the data from the repository root.

```bash
python3 participant/ops/atlas_clean_server.py restore --data-only --backup-branch atlas-final-20261204 --revision 0bd22b99f5d2b5543ece5a0e036dcaf753a8eeaf
python3 participant/ops/atlas_clean_server.py verify
```

The collection window was drained. The last left and right runs were 263 at 48 transitions and 266 at 256 transitions. The snapshot's `output/atlas/next-session.json` records the approved start checkpoints and saved plans for runs 265 and 268.

See the [December 4 report (한국어)](20261204-atlas-review.ko.md) and the [observatory runbook (한국어)](atlas-observatory.ko.md). Run `python3 participant/ops/atlas_clean_server.py resume` after restore verification when the saved plans are approved. It prepares the GPU runtime before releasing the approved run IDs.
