-- Gestaltungsvarianten und Freigabelinks.

CREATE TABLE immo.variants (
    id uuid PRIMARY KEY,
    tenant_id uuid NOT NULL,
    building_id uuid NOT NULL,
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
    revision integer NOT NULL,
    building_revision_id text NOT NULL,
    document text NOT NULL,  -- immo_interior.Variant als JSON
    created_by uuid NOT NULL REFERENCES immo.users,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, building_id, id),
    FOREIGN KEY (tenant_id, building_id) REFERENCES immo.buildings (tenant_id, id) ON DELETE CASCADE
);

CREATE TABLE immo.shares (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    project_id uuid NOT NULL,
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
    token_hash text NOT NULL UNIQUE,  -- SHA-256 eines Tokens mit 256 Bit
    expires_at timestamptz NOT NULL,
    created_by uuid NOT NULL REFERENCES immo.users,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (expires_at <= created_at + interval '31 days'),
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, project_id) REFERENCES immo.projects (tenant_id, id) ON DELETE CASCADE
);
CREATE INDEX ON immo.shares (tenant_id, project_id, id);
CREATE INDEX ON immo.shares (tenant_id, created_by);
CREATE INDEX ON immo.shares (expires_at);

-- Beendete Freigaben. Eigene Tabelle ohne Fremdschlüssel: Beenden wartet so nie auf Zeilen, die eine lange
-- Löschung gerade sperrt. Zeilen und Dateien der Freigabe räumt `clear_shares` später weg.
CREATE TABLE immo.share_ends (
    tenant_id uuid NOT NULL,
    share_id uuid NOT NULL,
    at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, share_id)
);

-- Steigt, wenn alle Freigaben des Projekts enden; eine gerade entstehende Freigabe erkennt das daran.
ALTER TABLE immo.projects ADD COLUMN share_epoch integer NOT NULL DEFAULT 0;
GRANT UPDATE (share_epoch) ON immo.projects TO immo_app;

-- Positivliste. Jeder Eintrag ist eine beim Erstellen erzeugte Datei eines festen Stands.
CREATE TABLE immo.share_items (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    share_id uuid NOT NULL,
    position integer NOT NULL,
    kind text NOT NULL CHECK (kind IN ('plan_svg', 'model_glb')),
    title text NOT NULL,
    building_id uuid NOT NULL,
    building_revision_id text NOT NULL,
    variant_id uuid,
    object_key text NOT NULL,
    size bigint NOT NULL,
    FOREIGN KEY (tenant_id, share_id) REFERENCES immo.shares (tenant_id, id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, building_id) REFERENCES immo.buildings (tenant_id, id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, building_id, variant_id) REFERENCES immo.variants (tenant_id, building_id, id)
        ON DELETE CASCADE
);
CREATE INDEX ON immo.share_items (tenant_id, share_id);
CREATE INDEX ON immo.share_items (tenant_id, building_id, variant_id);

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['variants','shares','share_ends','share_items'] LOOP
        EXECUTE format('ALTER TABLE immo.%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE immo.%I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format($p$CREATE POLICY tenant_isolation ON immo.%I TO immo_app
            USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)$p$, t);
    END LOOP;
END $$;

ALTER TABLE immo.deletion_journal DROP CONSTRAINT deletion_journal_kind_check,
    ADD CHECK (kind IN ('organization', 'project', 'building', 'asset', 'variant', 'share'));

GRANT SELECT, INSERT, DELETE, UPDATE (revision, building_revision_id, document) ON immo.variants TO immo_app;
-- der Token-Hash ist für die App nur schreibbar
GRANT SELECT (id, tenant_id, project_id, name, expires_at, created_by, created_at), INSERT, DELETE
    ON immo.shares TO immo_app;
GRANT SELECT, INSERT ON immo.share_ends TO immo_app;  -- nur anfügbar: ein Ende gilt für immer
GRANT SELECT, INSERT ON immo.share_items TO immo_app;  -- Inhalte unveränderlich, Löschen nur mit der Freigabe

GRANT SELECT (tenant_id, id) ON immo.variants TO immo_definer;
GRANT SELECT (tenant_id) ON immo.organizations TO immo_definer;
GRANT SELECT (tenant_id, id, project_id, token_hash, expires_at, created_by), DELETE, UPDATE (id) ON immo.shares TO immo_definer;
GRANT SELECT (tenant_id, share_id, object_key) ON immo.share_items TO immo_definer;
GRANT SELECT, INSERT, DELETE ON immo.share_ends TO immo_definer;
GRANT INSERT ON immo.deletion_journal TO immo_definer;
CREATE POLICY definer_read ON immo.share_items FOR SELECT TO immo_definer USING (true);
CREATE POLICY definer_all ON immo.share_ends TO immo_definer USING (true) WITH CHECK (true);
CREATE POLICY definer_share ON immo.deletion_journal FOR INSERT TO immo_definer WITH CHECK (kind = 'share');
CREATE POLICY definer_read ON immo.variants FOR SELECT TO immo_definer USING (true);
CREATE POLICY definer_read ON immo.shares FOR SELECT TO immo_definer USING (true);
CREATE POLICY definer_lock ON immo.shares FOR UPDATE TO immo_definer USING (true) WITH CHECK (false);
CREATE POLICY definer_end ON immo.shares FOR DELETE TO immo_definer USING (true);

CREATE FUNCTION immo.locate_variant(p_user uuid, p_variant uuid) RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT v.tenant_id FROM immo.variants v
    JOIN immo.memberships m ON m.tenant_id = v.tenant_id AND m.user_id = p_user
    WHERE v.id = p_variant
$$;
CREATE FUNCTION immo.locate_share(p_user uuid, p_share uuid) RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT s.tenant_id FROM immo.shares s
    JOIN immo.memberships m ON m.tenant_id = s.tenant_id AND m.user_id = p_user
    WHERE s.id = p_share
        AND NOT EXISTS (SELECT FROM immo.share_ends e WHERE e.tenant_id = s.tenant_id AND e.share_id = s.id)
$$;

-- Token-Abruf: gilt nur bis zum Ablauf und solange der Ersteller noch freigeben dürfte.
-- `account_id` ist das Konto, das die Organisation angelegt hat; nur für die Grenze gleichzeitiger Abrufe.
CREATE FUNCTION immo.open_share(p_hash text) RETURNS TABLE (tenant_id uuid, share_id uuid, account_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT s.tenant_id, s.id, o.created_by FROM immo.shares s
    JOIN immo.organizations o ON o.tenant_id = s.tenant_id
    JOIN immo.memberships m ON m.tenant_id = s.tenant_id AND m.user_id = s.created_by
        AND m.role IN ('owner', 'editor')
    WHERE s.token_hash = p_hash AND s.expires_at > now()
        AND NOT EXISTS (SELECT FROM immo.share_ends e WHERE e.tenant_id = s.tenant_id AND e.share_id = s.id)
$$;

-- Entfernt beendete und seit p_age (mindestens einem Tag) abgelaufene Freigaben, seitenweise nach ID.
-- Liefert auch übersprungene (ohne object_key), damit der Aufrufer mit p_after an ihnen vorbeikommt; leer: fertig.
CREATE FUNCTION immo.clear_shares(p_tenant uuid, p_age interval, p_after uuid, p_limit integer)
RETURNS TABLE (share_id uuid, object_key text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
    RETURN QUERY
    -- erst die Seite festlegen, dann nur dafür Sperren versuchen: sonst entstünde eine je Mandant mit Freigaben
    WITH due AS MATERIALIZED (
        SELECT s.id, s.tenant_id, s.project_id FROM immo.shares s
        WHERE (p_tenant IS NULL OR s.tenant_id = p_tenant) AND (p_after IS NULL OR s.id > p_after)
            AND (s.expires_at < now() - greatest(p_age, interval '1 day') OR EXISTS (
                SELECT FROM immo.share_ends e WHERE e.tenant_id = s.tenant_id AND e.share_id = s.id))
        ORDER BY s.id LIMIT least(p_limit, 1000)),
    free AS MATERIALIZED (
        -- was gerade ein Gebäude, Projekt oder Mandant mitlöscht, bleibt diesem überlassen
        SELECT due.id FROM due
        WHERE pg_try_advisory_xact_lock_shared(hashtextextended('delete:' || due.project_id, 0))
            AND pg_try_advisory_xact_lock_shared(hashtextextended('delete:' || due.tenant_id, 0))),
    held AS MATERIALIZED (
        SELECT s.id, s.tenant_id FROM immo.shares s WHERE s.id IN (SELECT free.id FROM free)
        FOR UPDATE SKIP LOCKED),
    found AS (SELECT held.id, i.object_key FROM held
              LEFT JOIN immo.share_items i ON i.tenant_id = held.tenant_id AND i.share_id = held.id),
    gone AS (DELETE FROM immo.shares s USING held WHERE s.id = held.id RETURNING s.id, s.tenant_id),
    noted AS (INSERT INTO immo.deletion_journal (tenant_id, kind, object_id)
              SELECT gone.tenant_id, 'share', gone.id FROM gone)
    SELECT due.id, found.object_key FROM due LEFT JOIN found ON found.id = due.id ORDER BY due.id;
    DELETE FROM immo.share_ends e WHERE (p_tenant IS NULL OR e.tenant_id = p_tenant)
        AND NOT EXISTS (SELECT FROM immo.shares s WHERE s.id = e.share_id);
END $$;

-- Seitenweise nach Schlüssel: einzelne nicht löschbare Objekte dürfen die übrigen nicht aufhalten.
DROP FUNCTION immo.due_objects(interval, integer);
CREATE FUNCTION immo.due_objects(p_age interval, p_after text, p_limit integer) RETURNS SETOF text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT d.key FROM immo.object_deletions d WHERE d.created_at < now() - p_age AND d.key > p_after
    ORDER BY d.key LIMIT p_limit
$$;

-- Fällt ein Inhalt weg (Gebäude, Variante), endet die ganze Freigabe; das Objekt wird zur Löschung angemeldet.
CREATE FUNCTION immo.end_share() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    INSERT INTO immo.object_deletions (key, tenant_id) VALUES (old.object_key, old.tenant_id)
        ON CONFLICT (key) DO NOTHING;
    INSERT INTO immo.share_ends (tenant_id, share_id)
        SELECT s.tenant_id, s.id FROM immo.shares s WHERE s.id = old.share_id
        ON CONFLICT DO NOTHING;
    RETURN NULL;
END $$;
CREATE TRIGGER end_share AFTER DELETE ON immo.share_items FOR EACH ROW EXECUTE FUNCTION immo.end_share();

GRANT CREATE ON SCHEMA immo TO immo_definer;
DO $$
DECLARE f text;
BEGIN
    FOREACH f IN ARRAY ARRAY['locate_variant(uuid,uuid)', 'locate_share(uuid,uuid)', 'open_share(text)',
                             'clear_shares(uuid,interval,uuid,integer)', 'end_share()',
                             'due_objects(interval,text,integer)'] LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION immo.%s FROM PUBLIC', f);
        EXECUTE format('GRANT EXECUTE ON FUNCTION immo.%s TO immo_app', f);
        EXECUTE format('ALTER FUNCTION immo.%s OWNER TO immo_definer', f);
    END LOOP;
END $$;
REVOKE CREATE ON SCHEMA immo FROM immo_definer;
