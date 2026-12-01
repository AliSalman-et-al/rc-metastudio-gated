CREATE TABLE activations (
    key_id TEXT PRIMARY KEY NOT NULL
        CHECK (length(key_id) = 12 AND key_id NOT GLOB '*[^ABCDEFGHJKLMNPQRSTUVWXYZ23456789]*'),
    device_hash TEXT NOT NULL
        CHECK (length(device_hash) = 64 AND device_hash NOT GLOB '*[^0-9a-f]*'),
    activated_at TEXT NOT NULL
        CHECK (strftime('%Y-%m-%dT%H:%M:%SZ', activated_at, '+0 seconds') IS activated_at)
);

CREATE TABLE revocations (
    key_id TEXT PRIMARY KEY NOT NULL
        CHECK (length(key_id) = 12 AND key_id NOT GLOB '*[^ABCDEFGHJKLMNPQRSTUVWXYZ23456789]*'),
    revoked_at TEXT NOT NULL
        CHECK (strftime('%Y-%m-%dT%H:%M:%SZ', revoked_at, '+0 seconds') IS revoked_at)
);
