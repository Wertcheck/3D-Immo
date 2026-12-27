-- Inhalte liegen nur noch verschlüsselt in der Datenbank (P-02, ADR-0018). Jede `bytea`-Spalte ist ein von der
-- Anwendung verschlüsselter Text (sealing.py); den Schlüssel kennt PostgreSQL nie.
--
-- Vorhandene Inhalte kann diese Migration nicht verschlüsseln und weist sie ab: Sie übernimmt
-- `python -m immo_api.encryption convert` in eine neue Datenbank (docs/architecture/ENCRYPTION.md).
CREATE FUNCTION immo.unencrypted(anyelement) RETURNS bytea LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Bestand ist unverschlüsselt' USING ERRCODE = 'object_not_in_prerequisite_state';
END $$;

ALTER TABLE immo.users ADD CHECK (subject ~ '^h1:[0-9a-f]{64}$');  -- HMAC, nie die Kennung selbst

-- Längen prüft die API; am Verschlüsselten wären sie nicht zu erkennen.
ALTER TABLE immo.organizations DROP CONSTRAINT organizations_name_check,
    ALTER COLUMN name TYPE bytea USING immo.unencrypted(name);
ALTER TABLE immo.projects DROP CONSTRAINT projects_name_check,
    ALTER COLUMN name TYPE bytea USING immo.unencrypted(name);
ALTER TABLE immo.buildings DROP CONSTRAINT buildings_name_check,
    ALTER COLUMN name TYPE bytea USING immo.unencrypted(name);
ALTER TABLE immo.revisions ALTER COLUMN document TYPE bytea USING immo.unencrypted(document);
ALTER TABLE immo.conflict_states ALTER COLUMN document TYPE bytea USING immo.unencrypted(document);
ALTER TABLE immo.assets DROP CONSTRAINT assets_name_check,
    ALTER COLUMN name TYPE bytea USING immo.unencrypted(name),
    ALTER COLUMN sha256 TYPE bytea USING immo.unencrypted(sha256),  -- Prüfsumme des Originals: verriete bekannte Dateien
    ALTER COLUMN reason TYPE bytea USING immo.unencrypted(reason),
    ALTER COLUMN info TYPE bytea USING immo.unencrypted(info);
ALTER TABLE immo.variants DROP CONSTRAINT variants_name_check,
    ALTER COLUMN name TYPE bytea USING immo.unencrypted(name),
    ALTER COLUMN document TYPE bytea USING immo.unencrypted(document);
ALTER TABLE immo.variant_revisions ALTER COLUMN document TYPE bytea USING immo.unencrypted(document);
ALTER TABLE immo.shares DROP CONSTRAINT shares_name_check,
    ALTER COLUMN name TYPE bytea USING immo.unencrypted(name);
ALTER TABLE immo.share_items ALTER COLUMN title TYPE bytea USING immo.unencrypted(title);
ALTER TABLE immo.analyses ALTER COLUMN result TYPE bytea USING immo.unencrypted(result);
DROP FUNCTION immo.unencrypted(anyelement);

-- Länge des Klartexts, für Kontingente: Kopf (5), Nonce (12) und Prüfwert (16) sind zusammen 33 Byte (sealing.Vault.seal).
CREATE FUNCTION immo.plain_size(p_sealed bytea) RETURNS bigint
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
    SELECT octet_length(p_sealed)::bigint - 33
$$;
REVOKE ALL ON FUNCTION immo.plain_size(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION immo.plain_size(bytea) TO immo_app;

-- Bekannter Text, verschlüsselt mit dem Schlüssel dieser Datenbank: Ein falscher fällt beim Start auf.
CREATE TABLE immo.key_check (
    id smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    sealed bytea NOT NULL
);
ALTER TABLE immo.key_check ENABLE ROW LEVEL SECURITY;
ALTER TABLE immo.key_check FORCE ROW LEVEL SECURITY;
GRANT SELECT, INSERT ON immo.key_check TO immo_definer;
CREATE POLICY definer_all ON immo.key_check TO immo_definer USING (true) WITH CHECK (true);

-- Legt den Prüfwert in einer leeren Datenbank an; fehlt er in einer benutzten, liefert sie NULL.
CREATE FUNCTION immo.key_check(p_new bytea) RETURNS bytea
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    INSERT INTO immo.key_check (sealed) SELECT p_new
        WHERE NOT EXISTS (SELECT FROM immo.organizations) ON CONFLICT DO NOTHING;
    RETURN (SELECT k.sealed FROM immo.key_check k);
END $$;
REVOKE ALL ON FUNCTION immo.key_check(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION immo.key_check(bytea) TO immo_app;
GRANT CREATE ON SCHEMA immo TO immo_definer;
ALTER FUNCTION immo.key_check(bytea) OWNER TO immo_definer;
REVOKE CREATE ON SCHEMA immo FROM immo_definer;
