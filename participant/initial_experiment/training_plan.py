"""Fixed controller instructions and comparable A/B optimizer exposure schedule."""

PROMPT = ("Find and approach the shirt on the table. Grasp opposite edges with the two robots. "
          "Hold one side and turn the shirt upside down with the V-neck pointing down. "
          "Guide the two sleeves over both wrists and continue to both elbows.")
SCHEMA = "phyrc-initial-experiment-v1"
BLOCK_ROWS = 6400
BLOCKS = 4
SEED = 42


def initial_schedule(manifest, n, batch):
    """Return per-update row order. Sampling is uniform without replacement within each block."""
    import numpy as np

    if manifest["instruction"] != PROMPT or manifest.get("round") not in ("A", "B"):
        raise ValueError("Initial Experiment requires the frozen A/B task prompt and round")
    if n < BLOCK_ROWS or batch < 1 or BLOCK_ROWS % batch:
        raise ValueError("Each training block must contain 6,400 distinct starts in full batches")
    blocks = []
    for block in range(BLOCKS):
        rng = np.random.default_rng(np.random.SeedSequence([SEED, block]))
        blocks.append(rng.permutation(n)[:BLOCK_ROWS])
    return np.concatenate(blocks), {k * BLOCK_ROWS // batch for k in range(BLOCKS + 1)}
