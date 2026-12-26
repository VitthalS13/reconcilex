# Grouped orders example

Synthetic data. The two internal records total USD 100.00 and the two captures
total USD 100.00. The capture fees are USD 1.70 and USD 0.90 under a 2% + 0.30
per-capture policy. The bank credit equals the combined net of USD 97.40.

Import each CSV with its respective source type. Create a reconciliation run
using **Grouped orders · manual review** with USD, fee rate 0.02, fixed fee
0.30, window 3 days and 2 decimal places. Inspect order O1 and settlement B1.
The order is pending manual approval. The group establishes no individual
pairings between I1/I2 and P1/P2. The example is synthetic and can be used
to explore the workflow.
