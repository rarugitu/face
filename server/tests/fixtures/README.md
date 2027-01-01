Only generated or openly licensed images and movies belong here. Never use the owner's photos or movies.

| File | Source |
|---|---|
| `rotated.heic` | Generated: a blue picture, stored on its side. Upright, it is taller than wide and has a red corner at the top right. `deploy/smoke-test.sh` uses it to check HEIC support in the built image. |
| `astronaut.jpg` | NASA's portrait of the astronaut Eileen Collins, in the public domain (NASA Great Images database, https://flic.kr/p/r9qvLn). Taken from `skimage/data/astronaut.png` in scikit-image 0.26.0 and saved as JPEG. The tests of the face models use it, and `deploy/smoke-test.sh` too. NASA does not endorse Face. |
| `movie-h264.mov` | Generated with `make_movie` in `made_movies.py`: three seconds of a blue picture, stored on its side. Upright, it is taller than wide and has a red corner at the top right. `deploy/smoke-test.sh` uses it to check FFmpeg in the built image. |
| `movie-hdr.mov` | Generated in the same way: three seconds of one colour like skin, stored on its side in HEVC with 10 bits and HDR (HLG). `deploy/smoke-test.sh` uses it too. |
| `movie-face.mov` | Generated in the same way, in HEVC with silence as its sound: 12 seconds, with the portrait above at 0:02 to 0:05 and from 0:10 on, and nothing between. The journeys scan and play it. Chromium plays only its sound. |
| `movie-face.webm` | The same pictures in VP9, made with PyAV. The journeys give it to Chromium instead, to test playing there. |
