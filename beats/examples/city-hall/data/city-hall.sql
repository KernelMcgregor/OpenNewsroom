-- A fictional city-hall database for tests and the step-3 demo (docs/memory.md Part 3).
-- Built into SQLite at test time, so no binary lives in git. All names are made up.
CREATE TABLE members (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  title TEXT,
  ward INTEGER,
  email TEXT                       -- private-looking: the owner may switch it off
);
CREATE TABLE votes (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  held_on DATE,
  result TEXT
);
CREATE TABLE member_votes (        -- a bridge: excluding it breaks members <-> votes
  member_id INTEGER NOT NULL REFERENCES members (id),
  vote_id INTEGER NOT NULL REFERENCES votes (id),
  choice TEXT,
  PRIMARY KEY (member_id, vote_id)
);
CREATE VIEW vote_tallies AS
  SELECT vote_id, choice, COUNT(*) AS n FROM member_votes GROUP BY vote_id, choice;

INSERT INTO members VALUES
  (1, 'Maria Alvarez', 'Council President', 3, 'malvarez@city.example'),
  (2, 'Dev Okafor', 'Council Member', 5, 'dokafor@city.example'),
  (3, 'Lena Brooks', 'Council Member', 1, 'lbrooks@city.example');
INSERT INTO votes VALUES
  (5531, 'Transit budget', '2026-11-18', 'passed'),
  (5530, 'Library hours', '2026-11-04', NULL);
INSERT INTO member_votes VALUES
  (1, 5531, 'yes'), (2, 5531, 'no'), (3, 5531, 'yes'),
  (1, 5530, 'yes');
