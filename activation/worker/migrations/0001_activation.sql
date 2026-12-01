CREATE TABLE admins (
    admin_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE,
    token_hash TEXT CHECK (token_hash IS NULL OR
        (length(token_hash) = 64 AND token_hash NOT GLOB '*[^0-9a-f]*')),
    created_at TEXT NOT NULL,
    removed_at TEXT,
    CHECK ((removed_at IS NULL) = (token_hash IS NOT NULL))
);
CREATE UNIQUE INDEX active_admin_name ON admins(name) WHERE removed_at IS NULL;
CREATE UNIQUE INDEX active_admin_token ON admins(token_hash) WHERE token_hash IS NOT NULL;

CREATE TABLE keys (
    key_id TEXT PRIMARY KEY NOT NULL
        CHECK (length(key_id) = 12 AND key_id NOT GLOB '*[^ABCDEFGHJKLMNPQRSTUVWXYZ23456789]*'),
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    workshop TEXT NOT NULL COLLATE NOCASE,
    issued_by INTEGER NOT NULL REFERENCES admins(admin_id),
    issued_at TEXT NOT NULL,
    revoked_by INTEGER REFERENCES admins(admin_id),
    revoked_at TEXT,
    CHECK ((revoked_at IS NULL) = (revoked_by IS NULL))
);
CREATE UNIQUE INDEX active_recipient_workshop ON keys(email, workshop) WHERE revoked_at IS NULL;
CREATE INDEX keys_email ON keys(email);

CREATE TABLE activations (
    key_id TEXT PRIMARY KEY NOT NULL REFERENCES keys(key_id),
    device_hash TEXT NOT NULL
        CHECK (length(device_hash) = 64 AND device_hash NOT GLOB '*[^0-9a-f]*'),
    activated_at TEXT NOT NULL
        CHECK (strftime('%Y-%m-%dT%H:%M:%SZ', activated_at, '+0 seconds') IS activated_at),
    checked_at TEXT NOT NULL
        CHECK (strftime('%Y-%m-%dT%H:%M:%SZ', checked_at, '+0 seconds') IS checked_at)
);

CREATE TABLE audit (
    audit_id INTEGER PRIMARY KEY,
    admin_id INTEGER REFERENCES admins(admin_id),
    action TEXT NOT NULL,
    target TEXT,
    at TEXT NOT NULL
);

-- The owner writes directly through D1. The lifecycle event commits with the change.
CREATE TRIGGER audit_admin_add AFTER INSERT ON admins
BEGIN
    INSERT INTO audit (action, target, at) VALUES ('admin_add', NEW.name, NEW.created_at);
END;

CREATE TRIGGER audit_admin_remove AFTER UPDATE OF removed_at ON admins
WHEN OLD.removed_at IS NULL AND NEW.removed_at IS NOT NULL
BEGIN
    INSERT INTO audit (action, target, at) VALUES ('admin_remove', NEW.name, NEW.removed_at);
END;
