# Prototype results

Totals only: no names, file names or pictures. The tool is explained in `prototype/README.md`.

## Face model (T02)

**Decision on 2026-12-30:** Face uses **SFace**. The owner agreed. On these photos it is as accurate as AuraFace, also for children, and it is much faster and smaller.

Measured on the owner's MacBook: 206 photos, 869 faces found, of which 3 were not faces. Only 38 other faces were sorted: 28 of 2 people, and 10 strangers.

| | SFace | AuraFace |
|---|---|---|
| Added automatically and right | 96.1% | 95.8% |
| Known people's faces added | 88.4% | 86.8% |
| Known people's faces added or offered | 90.6% | 90.4% |
| The same, children only | 88.7% | 88.5% |
| New faces the user is asked about | 2.5% | 4.7% |
| Upper limit | 0.481 | 0.430 |
| Lower limit | 0.448 | 0.348 |
| Time per face | 5 ms | 47 ms |
| Time for 1,000 photos | 2.4 min | 5.3 min |
| Peak memory | 190 MB | 507 MB |

Reading a photo took 64 ms, and finding its faces 57 ms.

**Still open:** the sample is too small to set the matching limits or to say that the targets are met, because one face changes a result by several percent. Until the owner has sorted at least 5 people with 10 faces each and 50 strangers, 0.481 and 0.448 are placeholders.
