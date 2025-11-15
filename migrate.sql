-- SQL statements to create tokens table for Postgres
CREATE TABLE IF NOT EXISTS tokens (
  id SERIAL PRIMARY KEY,
  realm_id VARCHAR(128),
  access_token TEXT,
  refresh_token TEXT,
  scope VARCHAR(256),
  token_type VARCHAR(64),
  created_at TIMESTAMP DEFAULT now(),
  raw JSONB
);
