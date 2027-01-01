-- One row or more in every table of version 0017. Everything here is made up.
INSERT INTO users (id, name, password_hash, iam_id, iam_name, role) OVERRIDING SYSTEM VALUE
VALUES
    (1, 'Owner', 'not a real hash', NULL, 'owner in iam', 'owner'),
    (2, 'Eve', NULL, 'a number from iam', NULL, 'family');

INSERT INTO visitor_access (id, is_open) VALUES (1, true);

INSERT INTO sources (id, kind, name, check_requested_at, checked_at, problem) OVERRIDING SYSTEM VALUE
VALUES
    (1, 'folder', 'photos', NULL, '2026-01-01 00:00:00+00', 'unavailable'),
    (2, 'uploads', 'uploads', NULL, NULL, NULL);

INSERT INTO places (id, name, country_code, latitude, longitude, city_id, population)
VALUES
    (3094802, 'Kraków', 'PL', 50.06143, 19.93658, NULL, 755050),
    (1, 'A district', 'PL', 50.07, 20.02, 3094802, 0);

INSERT INTO photos (id, content_hash, width, height, taken_at, latitude, longitude, place_id,
    matched_with, match_again)
OVERRIDING SYSTEM VALUE
VALUES
    (1, sha256('one'), 4032, 3024, '2023-07-01 12:30:00', 50.05, 19.94, 3094802,
        'model-a 0.6 0.5 0.6', true),
    (2, sha256('two'), 800, 600, NULL, NULL, NULL, NULL, NULL, false);

INSERT INTO photos (id, content_hash, width, height, copy_of) OVERRIDING SYSTEM VALUE
VALUES (3, sha256('one, smaller'), 1600, 1200, 1);

INSERT INTO photos (id, content_hash, width, height, kind, length_ms, preview_at_ms)
OVERRIDING SYSTEM VALUE
VALUES (4, sha256('movie'), 1920, 1080, 'movie', 12500, 3000);

INSERT INTO photo_looks (photo_id, look, compared_with, disagrees)
VALUES
    (1, array_fill(100, ARRAY[192])::vector, '1', false),
    (2, NULL, NULL, false),
    (3, array_fill(101, ARRAY[192])::vector, '1', true);

INSERT INTO different_pictures (id, photo_id, other_id, user_id, said_at) OVERRIDING SYSTEM VALUE
VALUES
    (1, 2, 1, 2, '2026-01-01 00:00:00+00'),
    (2, 2, 3, NULL, '2026-01-01 00:00:00+00');

INSERT INTO photo_files (id, source_id, photo_id, path, size, modified_ns, missing_since)
OVERRIDING SYSTEM VALUE
VALUES
    (1, 1, 1, 'summer/one.jpg', 2000000, 1688207400123456789, NULL),
    (2, 1, 1, 'copies/one.jpg', 2000000, 1688207400123456789, '2026-01-01 00:00:00+00'),
    (3, 2, 2, '2023/07/202307011230.png', 90000, 1688207400000000000, NULL),
    (4, 1, NULL, 'damaged.jpg', 12, 1688207400000000000, NULL);

INSERT INTO lookalikes (photo_id, look, compared_with, group_id)
VALUES
    (1, array_fill(100, ARRAY[192])::vector, '1', 1),
    (2, NULL, NULL, NULL),
    (3, array_fill(101, ARRAY[192])::vector, '1', 1);

INSERT INTO lookalike_choices (photo_id, choice, photo_file_id, favourite_id, files, user_id,
    chosen_at)
VALUES
    (1, 'favourite', 1, NULL, 2, 2, '2026-01-01 00:00:00+00'),
    (2, 'kept', NULL, NULL, 1, NULL, '2026-01-01 00:00:00+00'),
    (3, 'other', NULL, 1, 1, 1, '2026-01-01 00:00:00+00');

INSERT INTO uploads (photo_file_id, content_hash, name)
VALUES (3, sha256('two'), 'Two.PNG');

INSERT INTO uploaders (id, photo_file_id, user_id) OVERRIDING SYSTEM VALUE
VALUES (1, 3, 1), (2, 3, 2), (3, 3, NULL);

INSERT INTO faces (id, photo_id, "left", top, "right", bottom, landmarks, confidence)
OVERRIDING SYSTEM VALUE
VALUES
    (1, 1, 0.1, 0.1, 0.2, 0.25, '{.12,.15,.18,.15,.15,.18,.13,.22,.17,.22}', 0.98),
    (2, 1, 0.5, 0.1, 0.6, 0.25, '{.52,.15,.58,.15,.55,.18,.53,.22,.57,.22}', 0.91);

INSERT INTO faces (id, photo_id, "left", top, "right", bottom, landmarks, confidence, copy_of)
OVERRIDING SYSTEM VALUE
VALUES (3, 3, 0.1, 0.1, 0.2, 0.25, '{.12,.15,.18,.15,.15,.18,.13,.22,.17,.22}', 0.97, 1);

INSERT INTO faces (id, photo_id, "left", top, "right", bottom, landmarks, confidence,
    seen_from_ms, seen_at_ms, seen_to_ms)
OVERRIDING SYSTEM VALUE
VALUES (4, 4, 0.1, 0.1, 0.2, 0.25, '{.12,.15,.18,.15,.15,.18,.13,.22,.17,.22}', 0.97,
    1000, 3000, 7000);

INSERT INTO face_vectors (face_id, model, vector)
VALUES (1, 'model-a', '[0.1,0.2,0.3]'), (1, 'model-b', '[0.5,0.5]'), (2, 'model-a', '[0.3,0.2,0.1]');

INSERT INTO people (id, name, hidden, main_face_id) OVERRIDING SYSTEM VALUE
VALUES (1, 'Anna', false, 1), (2, NULL, true, NULL);

INSERT INTO face_people (face_id, person_id, decided_by, similarity)
VALUES (1, 1, 'user', NULL), (2, 2, 'software', 0.61);

INSERT INTO questions (face_id, person_id, similarity)
VALUES (2, 2, 0.57);

INSERT INTO answers (id, face_id, person_id, answer, user_id) OVERRIDING SYSTEM VALUE
VALUES (1, 1, 1, 'yes', 1), (2, 2, 1, 'no', 1), (3, 2, 2, 'not sure', NULL);

INSERT INTO undone_answers (answer_id, user_id)
VALUES (3, 1);

INSERT INTO scan_jobs (id, photo_file_id, state, attempts, reason) OVERRIDING SYSTEM VALUE
VALUES (1, 1, 'done', 1, NULL), (2, 4, 'skipped', 3, 'damaged'), (3, 3, 'waiting', 0, NULL);

INSERT INTO sessions (token_hash, user_id, expires_at)
VALUES (sha256('token'), 1, '2100-01-01 00:00:00+00');

INSERT INTO failed_logins (name_hash, failures, last_at)
VALUES (sha256('owner'), 3, '2026-01-01 00:00:00+00');

INSERT INTO unfinished_deletions (path, content_hash, size, modified_ns, asked_at, not_before)
VALUES
    ('2026/01/202601011200.jpg', sha256('deleted'), 100, 1700000000000000000,
        '2026-01-01 00:00:00+00', NULL),
    ('2026/01/202601011200-2.jpg', sha256('arriving'), 100, 1700000000000000000,
        '2026-01-01 00:00:00+00', '2026-01-01 01:00:00+00'),
    (encode(sha256('older'), 'hex'), sha256('older'), NULL, NULL, '2026-01-01 00:00:00+00', NULL);

INSERT INTO helper_attempts (secret_hash, code_hash, expires_at, user_id)
VALUES
    (sha256('secret'), sha256('BCDFGHJK'), '2100-01-01 00:00:00+00', NULL),
    (sha256('allowed'), sha256('LMNPQRST'), '2100-01-01 00:00:00+00', 1);

INSERT INTO helper_logins (token_hash, user_id, expires_at)
VALUES (sha256('helper'), 1, '2100-01-01 00:00:00+00');

INSERT INTO leases (job_id, helper_id, key, ends_at, size, modified_ns)
VALUES (3, 1, 'lease', '2100-01-01 00:00:00+00', 100, 1700000000000000000);

INSERT INTO nightly_backup (id, tried_at, problem, good_at, good_size)
VALUES (1, '2026-01-02 02:30:00+00', 'folder', '2026-01-01 02:30:00+00', 1000000);

INSERT INTO preview_space (id, size, counted_at) VALUES (1, 300000, '2026-01-01 00:00:00+00');
