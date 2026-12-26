-- Applied at start-up. Every statement is safe to run again.
DEFINE ANALYZER IF NOT EXISTS plain TOKENIZERS class, blank FILTERS lowercase, ascii, snowball(english);

DEFINE TABLE IF NOT EXISTS mission SCHEMALESS;
DEFINE INDEX IF NOT EXISTS mission_created ON mission FIELDS created_at;

-- One row per frame. This is the video index.
DEFINE TABLE IF NOT EXISTS frame SCHEMALESS;
DEFINE FIELD IF NOT EXISTS mission ON frame TYPE string;
DEFINE FIELD IF NOT EXISTS index ON frame TYPE int;
DEFINE FIELD IF NOT EXISTS ts ON frame TYPE datetime;
DEFINE FIELD IF NOT EXISTS caption ON frame TYPE string;
DEFINE FIELD IF NOT EXISTS labels ON frame TYPE array<string>;
DEFINE FIELD IF NOT EXISTS colors ON frame TYPE array<string>;
DEFINE FIELD IF NOT EXISTS zones ON frame TYPE array<string>;
DEFINE FIELD IF NOT EXISTS embedding ON frame TYPE array<float>;
DEFINE INDEX IF NOT EXISTS frame_order ON frame FIELDS mission, index UNIQUE;
DEFINE INDEX IF NOT EXISTS frame_time ON frame FIELDS mission, ts;
DEFINE INDEX IF NOT EXISTS frame_text ON frame FIELDS caption FULLTEXT ANALYZER plain BM25;
DEFINE INDEX IF NOT EXISTS frame_vector ON frame FIELDS embedding HNSW DIMENSION 384 DIST COSINE;

DEFINE TABLE IF NOT EXISTS event SCHEMALESS;
DEFINE FIELD IF NOT EXISTS ts ON event TYPE datetime;
DEFINE INDEX IF NOT EXISTS event_time ON event FIELDS mission, ts;

DEFINE TABLE IF NOT EXISTS alert SCHEMALESS;
DEFINE FIELD IF NOT EXISTS ts ON alert TYPE datetime;
DEFINE FIELD IF NOT EXISTS status ON alert TYPE string ASSERT $value IN ["open", "acknowledged"];
DEFINE INDEX IF NOT EXISTS alert_time ON alert FIELDS mission, ts;

DEFINE TABLE IF NOT EXISTS entity SCHEMALESS;
DEFINE INDEX IF NOT EXISTS entity_mission ON entity FIELDS mission;

-- entity -> seen_in -> frame, for "show me every frame with this truck".
DEFINE TABLE IF NOT EXISTS seen_in TYPE RELATION IN entity OUT frame;
