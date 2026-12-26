-- Dateien, Konfliktstände, Byte-Kontingent, Löschung mit Journal.

-- Gelöscht wird über Fremdschlüssel: die App darf nur Wurzelobjekte löschen, RLS begrenzt sie auf den
-- eigenen Mandanten, und die Kaskade folgt zusammengesetzten Schlüsseln mit tenant_id.
ALTER TABLE immo.memberships DROP CONSTRAINT memberships_tenant_id_fkey,
    ADD FOREIGN KEY (tenant_id) REFERENCES immo.organizations ON DELETE CASCADE;
ALTER TABLE immo.projects DROP CONSTRAINT projects_tenant_id_fkey,
    ADD FOREIGN KEY (tenant_id) REFERENCES immo.organizations ON DELETE CASCADE;
ALTER TABLE immo.buildings DROP CONSTRAINT buildings_tenant_id_project_id_fkey,
    ADD FOREIGN KEY (tenant_id, project_id) REFERENCES immo.projects (tenant_id, id) ON DELETE CASCADE;
ALTER TABLE immo.revisions DROP CONSTRAINT revisions_tenant_id_building_id_fkey,
    ADD FOREIGN KEY (tenant_id, building_id) REFERENCES immo.buildings (tenant_id, id) ON DELETE CASCADE;
-- Audit überlebt die Organisation.
ALTER TABLE immo.audit_log DROP CONSTRAINT audit_log_tenant_id_fkey;

-- Letzter Stand jedes Konflikts je Revision; ersetzt das Laden des ganzen Verlaufs (Revision.conflicts).
CREATE TABLE immo.conflict_states (
    tenant_id uuid NOT NULL,
    building_id uuid NOT NULL,
    id text COLLATE "C" NOT NULL,
    seq integer NOT NULL,
    status text NOT NULL,
    resolution text,
    document text NOT NULL,  -- immo_model.Conflict als JSON
    PRIMARY KEY (building_id, id, seq),
    FOREIGN KEY (tenant_id, building_id) REFERENCES immo.buildings (tenant_id, id) ON DELETE CASCADE
);

CREATE TABLE immo.assets (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    project_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('floorplan', 'photo')),
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
    content_type text NOT NULL CHECK (content_type IN ('image/png', 'image/jpeg', 'application/pdf')),
    size bigint NOT NULL CHECK (size > 0),
    sha256 text NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'ready', 'rejected')),
    reason text,
    info jsonb,                      -- technische Angaben aus der Prüfung (Maße, Seiten)
    preview_size bigint NOT NULL DEFAULT 0,
    -- Schlüssel stehen vor dem ersten Schreiben fest: jedes Objekt gehört zu einer Zeile.
    quarantine_key text NOT NULL,
    original_key text NOT NULL,
    preview_key text NOT NULL,
    created_by uuid NOT NULL REFERENCES immo.users,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, project_id) REFERENCES immo.projects (tenant_id, id) ON DELETE CASCADE
);
CREATE INDEX ON immo.assets (tenant_id, project_id, id);
CREATE INDEX ON immo.assets (created_at) WHERE status <> 'ready';

-- Zu löschende Objekte. Zeilen bleiben, bis kein laufender Upload das Objekt mehr neu anlegen kann.
CREATE TABLE immo.object_deletions (
    key text PRIMARY KEY,
    tenant_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON immo.object_deletions (created_at);

-- Löschjournal: nur IDs und Zeitpunkte, bleibt nach der Löschung.
CREATE TABLE immo.deletion_journal (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('organization', 'project', 'building', 'asset')),
    object_id uuid NOT NULL,
    at timestamptz NOT NULL DEFAULT now()
);

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['conflict_states','assets','object_deletions','deletion_journal'] LOOP
        EXECUTE format('ALTER TABLE immo.%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE immo.%I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format($p$CREATE POLICY tenant_isolation ON immo.%I TO immo_app
            USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)$p$, t);
    END LOOP;
END $$;

-- Verbrauch je Gebäude: Revisionen und Konfliktstände.
ALTER TABLE immo.buildings ADD COLUMN bytes bigint NOT NULL DEFAULT 0;
-- Bestand nachtragen; FORCE bindet auch den Besitzer und wird nur in dieser Transaktion gelöst.
ALTER TABLE immo.buildings NO FORCE ROW LEVEL SECURITY;
ALTER TABLE immo.revisions NO FORCE ROW LEVEL SECURITY;
ALTER TABLE immo.conflict_states NO FORCE ROW LEVEL SECURITY;
INSERT INTO immo.conflict_states (tenant_id, building_id, id, seq, status, resolution, document)
    SELECT DISTINCT ON (r.building_id, c.value ->> 'id', r.seq)
           r.tenant_id, r.building_id, c.value ->> 'id', r.seq, c.value ->> 'status', c.value ->> 'resolution',
           c.value::text
    FROM immo.revisions r
    CROSS JOIN LATERAL (VALUES (0, r.document::json -> 'conflicts'),
                               (1, r.document::json -> 'snapshot' -> 'conflicts')) AS part (rank, list)
    CROSS JOIN LATERAL json_array_elements(part.list) AS c
    ORDER BY r.building_id, c.value ->> 'id', r.seq, part.rank DESC;
UPDATE immo.buildings b SET bytes =
    (SELECT coalesce(sum(octet_length(r.document)), 0) FROM immo.revisions r WHERE r.building_id = b.id)
    + (SELECT coalesce(sum(octet_length(c.document)), 0) FROM immo.conflict_states c WHERE c.building_id = b.id);
ALTER TABLE immo.buildings FORCE ROW LEVEL SECURITY;
ALTER TABLE immo.revisions FORCE ROW LEVEL SECURITY;
ALTER TABLE immo.conflict_states FORCE ROW LEVEL SECURITY;

GRANT DELETE ON immo.organizations, immo.projects, immo.buildings TO immo_app;  -- Revisionen nur per Kaskade
GRANT UPDATE (bytes) ON immo.buildings TO immo_app;
GRANT SELECT, INSERT ON immo.conflict_states TO immo_app;
GRANT SELECT, INSERT, DELETE, UPDATE (status, reason, info, size, sha256, preview_size) ON immo.assets TO immo_app;
GRANT SELECT, INSERT ON immo.object_deletions TO immo_app;
GRANT INSERT ON immo.deletion_journal TO immo_app;  -- nur anfügbar

GRANT SELECT (tenant_id, id, status, created_at, quarantine_key, original_key, preview_key), DELETE
    ON immo.assets TO immo_definer;
GRANT UPDATE (id) ON immo.assets TO immo_definer;  -- nur für FOR UPDATE; die Policy lässt keine Änderung zu
GRANT SELECT, INSERT, DELETE ON immo.object_deletions TO immo_definer;
CREATE POLICY definer_read ON immo.assets FOR SELECT TO immo_definer USING (true);
CREATE POLICY definer_lock ON immo.assets FOR UPDATE TO immo_definer USING (status <> 'ready') WITH CHECK (false);
CREATE POLICY definer_expire ON immo.assets FOR DELETE TO immo_definer USING (status <> 'ready');
CREATE POLICY definer_all ON immo.object_deletions TO immo_definer USING (true) WITH CHECK (true);

CREATE FUNCTION immo.locate_asset(p_user uuid, p_asset uuid) RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT a.tenant_id FROM immo.assets a
    JOIN immo.memberships m ON m.tenant_id = a.tenant_id AND m.user_id = p_user
    WHERE a.id = p_asset
$$;

-- Jede gelöschte Zeile, auch per Kaskade, meldet ihre Objekte zur Löschung an.
CREATE FUNCTION immo.queue_objects() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    INSERT INTO immo.object_deletions (key, tenant_id)
        SELECT k, old.tenant_id FROM unnest(ARRAY[old.quarantine_key, old.original_key, old.preview_key]) AS k
        ON CONFLICT (key) DO NOTHING;
    RETURN NULL;
END $$;
CREATE TRIGGER queue_objects AFTER DELETE ON immo.assets FOR EACH ROW EXECUTE FUNCTION immo.queue_objects();

-- Aufräumen über alle Mandanten; liefert nur Objektschlüssel.
CREATE FUNCTION immo.expire_uploads(p_age interval) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    DELETE FROM immo.assets WHERE id IN (
        SELECT a.id FROM immo.assets a WHERE a.status <> 'ready' AND a.created_at < now() - p_age
        FOR UPDATE SKIP LOCKED)
$$;
CREATE FUNCTION immo.due_objects(p_age interval, p_limit integer) RETURNS SETOF text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT d.key FROM immo.object_deletions d WHERE d.created_at < now() - p_age ORDER BY d.created_at LIMIT p_limit
$$;
CREATE FUNCTION immo.forget_objects(p_keys text[]) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    DELETE FROM immo.object_deletions d WHERE d.key = ANY (p_keys)
$$;

GRANT CREATE ON SCHEMA immo TO immo_definer;
DO $$
DECLARE f text;
BEGIN
    FOREACH f IN ARRAY ARRAY['locate_asset(uuid,uuid)', 'queue_objects()', 'expire_uploads(interval)',
                             'due_objects(interval,integer)', 'forget_objects(text[])'] LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION immo.%s FROM PUBLIC', f);
        EXECUTE format('GRANT EXECUTE ON FUNCTION immo.%s TO immo_app', f);
        EXECUTE format('ALTER FUNCTION immo.%s OWNER TO immo_definer', f);
    END LOOP;
END $$;
REVOKE CREATE ON SCHEMA immo FROM immo_definer;
