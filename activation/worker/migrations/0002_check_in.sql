ALTER TABLE activations ADD COLUMN checked_at TEXT
    CHECK (strftime('%Y-%m-%dT%H:%M:%SZ', checked_at, '+0 seconds') IS checked_at);

UPDATE activations SET checked_at = activated_at;
