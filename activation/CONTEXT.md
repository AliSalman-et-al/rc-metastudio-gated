# Activation

## Distribution

**Upstream**

The RC MetaStudio project that develops and publishes the application.

**Downstream**

The project that distributes RC MetaStudio with activation.

**Gated release**

A downstream RC MetaStudio release that requires activation before first use.

## Administration

**Owner**

The person with the Cloudflare login who deploys the Worker and adds or removes admins through D1.

**Admin**

A person who issues keys and manages recipient licenses through the Worker API.

**Admin token**

A private bearer credential issued by the owner to one admin. D1 stores its SHA-256 hash while the token is active.

**Recipient**

The person receiving an activation key. D1 records their name and email with the issued key.

**Workshop**

The label linking a key to a training cohort. The same email can have active keys for different workshops.

## Licensing

**Activation key**

A credential an admin gives a recipient to activate one device.

**Key ID**

The public reference an admin uses to manage an activation key.

**Device hash**

An anonymous fingerprint that identifies a device for licensing.

**Activation**

The association of an activation key with a device hash. The device receives a license when the association succeeds.

**License**

The device's renewable proof of activation. It can be used offline for a limited period after a successful check-in. A reset or revocation ends access when the device observes it at renewal.

**Renewal**

A check that the device is still entitled to use the license. A successful renewal starts a new period of offline access.

**Check-in interval**

The time after a successful activation or renewal before another check is due.

**Reset**

Removal of an association so the same key can activate a replacement device. The previous association can no longer renew.

**Revocation**

A permanent block on activation and renewal with a key.
