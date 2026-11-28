CREATE TABLE active_session (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	started_at DATETIME, 
	last_active DATETIME, 
	last_formulation TEXT, 
	PRIMARY KEY (id)
);
CREATE UNIQUE INDEX ix_active_session_user_id ON active_session (user_id);
CREATE TABLE active_message (
	id INTEGER NOT NULL, 
	session_id INTEGER NOT NULL, 
	role VARCHAR(16) NOT NULL, 
	content TEXT NOT NULL, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(session_id) REFERENCES active_session (id)
);
CREATE TABLE sessions (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	started_at DATETIME, 
	ended_at DATETIME, 
	summary TEXT, 
	primary_table VARCHAR(64), 
	risk_level VARCHAR(16), 
	message_count INTEGER, mood_score REAL DEFAULT 0.0, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_sessions_user_id ON sessions (user_id);
CREATE TABLE progress_notes (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	created_at DATETIME, 
	note_type VARCHAR(32) NOT NULL, 
	content TEXT NOT NULL, 
	related_table VARCHAR(64), 
	PRIMARY KEY (id)
);
CREATE INDEX ix_progress_notes_user_id ON progress_notes (user_id);
CREATE TABLE clinical_hypotheses (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	hypothesis TEXT NOT NULL, 
	confidence FLOAT, 
	evidence_count INTEGER, 
	created_at DATETIME, 
	updated_at DATETIME, 
	decay_after_days INTEGER, 
	is_active BOOLEAN, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_clinical_hypotheses_user_id ON clinical_hypotheses (user_id);
CREATE TABLE pattern_flags (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	primary_table VARCHAR(64) NOT NULL, 
	trigger_hint TEXT, 
	session_id INTEGER, 
	created_at DATETIME, 
	is_active BOOLEAN, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_pattern_flags_user_id ON pattern_flags (user_id);
