-- Verlauf der Varianten, Idempotenzschlüssel, Abbruch, Übernahmen und Rang der Analysen.

ALTER TABLE immo.variants ADD UNIQUE (tenant_id, id),
    ADD COLUMN bytes bigint NOT NULL DEFAULT 0;  -- Summe der Revisionen

-- Unveränderlich (ADR-0003). `variants.document` ist der aktuelle Stand mit dem aktuellen Namen.
CREATE TABLE immo.variant_revisions (
    tenant_id uuid NOT NULL,
    variant_id uuid NOT NULL,
    revision integer NOT NULL CHECK (revision >= 0),
    building_revision_id text NOT NULL,
    document text NOT NULL,  -- immo_interior.Variant als JSON
    author text NOT NULL CHECK (author IN ('user', 'assistant')),
    restored_from integer,   -- bei undo und restore
    created_by uuid NOT NULL REFERENCES immo.users,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (variant_id, revision),
    FOREIGN KEY (tenant_id, variant_id) REFERENCES immo.variants (tenant_id, id) ON DELETE CASCADE
);

-- Nur HMAC-Werte und die ID des Angelegten: weder Inhalte noch Antworten noch Token.
CREATE TABLE immo.idempotency_keys (
    tenant_id uuid NOT NULL REFERENCES immo.organizations ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES immo.users,
    key text NOT NULL,
    request text NOT NULL,
    target_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, user_id, key)
);
CREATE INDEX ON immo.idempotency_keys (created_at);

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['variant_revisions','idempotency_keys'] LOOP
        EXECUTE format('ALTER TABLE immo.%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format($p$CREATE POLICY tenant_isolation ON immo.%I TO immo_app
            USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)$p$, t);
    END LOOP;
END $$;

-- Rang in der Warteschlange: steht bei der Person und überlebt damit jede Löschung von Dateien und Analysen.
ALTER TABLE immo.users ADD COLUMN analysis_started_at timestamptz;

-- Bestand nachtragen; FORCE bindet auch den Besitzer und wird nur in dieser Transaktion gelöst.
ALTER TABLE immo.variants NO FORCE ROW LEVEL SECURITY;
ALTER TABLE immo.users NO FORCE ROW LEVEL SECURITY;
ALTER TABLE immo.analyses NO FORCE ROW LEVEL SECURITY;
-- Frühere Stände sind nicht erhalten: der Verlauf beginnt mit dem heutigen, der letzte Bearbeiter ist unbekannt.
INSERT INTO immo.variant_revisions (tenant_id, variant_id, revision, building_revision_id, document, author, created_by,
                                    created_at)
    SELECT tenant_id, id, revision, building_revision_id, document, 'user', created_by, created_at FROM immo.variants;
UPDATE immo.variants SET bytes = octet_length(document);
UPDATE immo.users u SET analysis_started_at = a.at
    FROM (SELECT created_by, max(started_at) AS at FROM immo.analyses GROUP BY created_by) a WHERE a.created_by = u.id;
ALTER TABLE immo.variants FORCE ROW LEVEL SECURITY;
ALTER TABLE immo.users FORCE ROW LEVEL SECURITY;
ALTER TABLE immo.analyses FORCE ROW LEVEL SECURITY;
ALTER TABLE immo.variant_revisions FORCE ROW LEVEL SECURITY;
ALTER TABLE immo.idempotency_keys FORCE ROW LEVEL SECURITY;

-- Etagen aus dieser Analyse, neueste zuerst; die API begrenzt die Zahl
ALTER TABLE immo.analyses ADD COLUMN applied_level_ids text[] NOT NULL DEFAULT '{}';

ALTER TABLE immo.deletion_journal DROP CONSTRAINT deletion_journal_kind_check,
    ADD CHECK (kind IN ('organization', 'project', 'building', 'asset', 'variant', 'share', 'analysis'));

GRANT UPDATE (name, bytes) ON immo.variants TO immo_app;
GRANT SELECT, INSERT ON immo.variant_revisions TO immo_app;  -- unveränderlich, Löschen nur mit der Variante
GRANT SELECT, INSERT ON immo.idempotency_keys TO immo_app;
GRANT DELETE, UPDATE (applied_level_ids) ON immo.analyses TO immo_app;

GRANT UPDATE (analysis_started_at) ON immo.users TO immo_definer;
CREATE POLICY definer_turn ON immo.users FOR UPDATE TO immo_definer USING (true) WITH CHECK (true);
GRANT SELECT, DELETE ON immo.idempotency_keys TO immo_definer;
CREATE POLICY definer_read ON immo.idempotency_keys FOR SELECT TO immo_definer USING (true);
CREATE POLICY definer_expire ON immo.idempotency_keys FOR DELETE TO immo_definer USING (true);

-- Aufräumen über alle Mandanten in Teilen; liefert die Zahl, 0 heisst fertig.
CREATE FUNCTION immo.expire_idempotency_keys(p_age interval, p_limit integer) RETURNS bigint
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    WITH gone AS (
        DELETE FROM immo.idempotency_keys WHERE ctid = ANY (ARRAY(
            SELECT k.ctid FROM immo.idempotency_keys k
            WHERE k.created_at < now() - greatest(p_age, interval '1 hour') ORDER BY k.created_at LIMIT p_limit))
        RETURNING 1)
    SELECT count(*) FROM gone
$$;

-- Wie 0004, aber der Rang kommt aus `users` statt aus den vorhandenen Analysen.
DROP FUNCTION immo.claim_analysis(interval, integer);
CREATE FUNCTION immo.claim_analysis(p_lease interval, p_attempts integer)
RETURNS TABLE (id uuid, tenant_id uuid, asset_id uuid, created_by uuid, lease uuid, attempts integer)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended('claim_analysis', 0));  -- sonst zählten zwei zugleich nichts Laufendes
    UPDATE immo.analyses SET status = 'failed', reason = 'Analyse abgebrochen', lease = NULL, finished_at = now()
        WHERE id IN (SELECT a.id FROM immo.analyses a
                     WHERE a.status = 'running' AND a.lease_until < now() AND a.attempts >= p_attempts
                     FOR UPDATE SKIP LOCKED);
    RETURN QUERY
    WITH job AS (
        UPDATE immo.analyses t SET status = 'running', attempts = t.attempts + 1, lease = gen_random_uuid(),
            lease_until = now() + p_lease, started_at = now()
            WHERE t.id = (
                SELECT a.id FROM immo.analyses a JOIN immo.users u ON u.id = a.created_by
                WHERE (a.status = 'queued' OR (a.status = 'running' AND a.lease_until < now()))
                    AND a.attempts < p_attempts
                    AND NOT EXISTS (SELECT FROM immo.analyses r WHERE r.status = 'running' AND r.lease_until >= now()
                                    AND (r.created_by = a.created_by OR r.tenant_id = a.tenant_id))
                ORDER BY u.analysis_started_at NULLS FIRST, a.created_at
                LIMIT 1 FOR UPDATE OF a SKIP LOCKED)
            RETURNING t.id, t.tenant_id, t.asset_id, t.created_by, t.lease, t.attempts),
    turn AS (UPDATE immo.users u SET analysis_started_at = now() FROM job WHERE u.id = job.created_by)
    SELECT job.id, job.tenant_id, job.asset_id, job.created_by, job.lease, job.attempts FROM job;
END $$;

GRANT CREATE ON SCHEMA immo TO immo_definer;
DO $$
DECLARE f text;
BEGIN
    FOREACH f IN ARRAY ARRAY['claim_analysis(interval,integer)', 'expire_idempotency_keys(interval,integer)'] LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION immo.%s FROM PUBLIC', f);
        EXECUTE format('GRANT EXECUTE ON FUNCTION immo.%s TO immo_app', f);
        EXECUTE format('ALTER FUNCTION immo.%s OWNER TO immo_definer', f);
    END LOOP;
END $$;
REVOKE CREATE ON SCHEMA immo FROM immo_definer;
