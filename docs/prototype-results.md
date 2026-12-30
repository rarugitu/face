# Prototype results

Totals only: no names, file names or pictures. The tool is explained in `prototype/README.md`.

## Face model, limits and targets (T02)

**Decision on 2026-12-30:** Face uses **SFace**. The owner agreed. On these photos it is as accurate as AuraFace, also for children, and it is much faster and smaller.

Measured on the owner's MacBook: 206 photos, 869 faces found.

**Also agreed on 2026-12-30:** Face starts with an upper limit of **0.583** and a lower limit of **0.555**. The accuracy targets in section 6 of the PRD stay as they are. Both are checked again in the trial with 1,000 photos (T23).

### Second measurement, on 2026-12-30

219 faces sorted: 73 of 5 people, and 146 of strangers and of people with 5 faces or fewer. Another 12 were not faces.

| | SFace | AuraFace |
|---|---|---|
| Added automatically and right | 95.8% | 95.8% |
| Known people's faces added | 88.7% | 83.2% |
| Known people's faces added or offered | 89.8% | 89.9% |
| The same, children only | 87.9% | 88.1% |
| New faces the user is asked about | 2.0% | 4.0% |
| **Upper limit** | **0.583** | 0.521 |
| **Lower limit** | **0.555** | 0.428 |
| Time per face | 5 ms | 48 ms |
| Time for 1,000 photos | 2.4 min | 5.4 min |
| Peak memory | 196 MB | 511 MB |

Reading a photo took 64 ms, and finding its faces 57 ms.

### How to read this

- The tool chooses the limits so that 95% of the added faces are right and 90% of the known faces are added or offered. Those two rows therefore come out near the targets by design. The rows that compare the models are "Known people's faces added" and "New faces the user is asked about". SFace is better in both.
- A real library has far more strangers than this sample, and each of them can be mistaken for someone. Expect more wrong faces than here, and check the limits again in the trial with 1,000 photos (T23).
- The limits moved by about 0.1 since the first measurement, so they are a starting point, not a final value.
- Faces that the tool did not find at all are not counted.

### First measurement, on 2026-12-30

Only 38 sorted faces: 28 of 2 people, and 10 others. Too few for the limits, but enough to choose the model.

| | SFace | AuraFace |
|---|---|---|
| Added automatically and right | 96.1% | 95.8% |
| Known people's faces added | 88.4% | 86.8% |
| Known people's faces added or offered | 90.6% | 90.4% |
| The same, children only | 88.7% | 88.5% |
| New faces the user is asked about | 2.5% | 4.7% |
| Upper limit | 0.481 | 0.430 |
| Lower limit | 0.448 | 0.348 |
