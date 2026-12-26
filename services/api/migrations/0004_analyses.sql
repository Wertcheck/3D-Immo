-- Analyse geprüfter Grundrisse: Auftrag, Warteschlange und Ergebnis in einer Zeile je Datei und Verfahrensversion.

ALTER TABLE immo.assets ADD UNIQUE (tenant_id, id);

CREATE TABLE immo.analyses (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    asset_id uuid NOT NULL,
    method text NOT NULL,  -- immo_floorplan.analysis.VERSION
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
    reason text,
    result text,           -- immo_floorplan.Analysis als JSON
    attempts integer NOT NULL DEFAULT 0,
    lease uuid,            -- nur wer sie hält, darf das Ergebnis schreiben
    lease_until timestamptz,
    started_at timestamptz,
    finished_at timestamptz,
    created_by uuid NOT NULL REFERENCES immo.users,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((status = 'done') = (result IS NOT NULL)),
    UNIQUE (asset_id, method),
    FOREIGN KEY (tenant_id, asset_id) REFERENCES immo.assets (tenant_id, id) ON DELETE CASCADE
);
CREATE INDEX ON immo.analyses (tenant_id, asset_id, id);
CREATE INDEX ON immo.analyses (created_by, started_at);
CREATE INDEX ON immo.analyses (created_at) WHERE status IN ('queued', 'running');
-- Tageskontingent: zählt im Audit, damit Löschen und Wiederholen es nicht zurücksetzt
CREATE INDEX ON immo.audit_log (actor_id, at) WHERE action = 'analysis.requested';
CREATE INDEX ON immo.audit_log (tenant_id, at) WHERE action = 'analysis.requested';

ALTER TABLE immo.analyses ENABLE ROW LEVEL SECURITY;
ALTER TABLE immo.analyses FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON immo.analyses TO immo_app
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);
GRANT SELECT, INSERT, UPDATE (status, reason, result, attempts, lease, lease_until, started_at, finished_at,
    created_by, created_at) ON immo.analyses TO immo_app;  -- Löschen nur mit der Datei

GRANT SELECT (id, tenant_id, asset_id, status, attempts, lease, lease_until, started_at, created_by, created_at),
    UPDATE (status, reason, attempts, lease, lease_until, started_at, finished_at) ON immo.analyses TO immo_definer;
CREATE POLICY definer_read ON immo.analyses FOR SELECT TO immo_definer USING (true);
CREATE POLICY definer_claim ON immo.analyses FOR UPDATE TO immo_definer
    USING (status IN ('queued', 'running')) WITH CHECK (status IN ('running', 'failed'));
GRANT SELECT (tenant_id, actor_id, action, at) ON immo.audit_log TO immo_definer;
CREATE POLICY definer_quota ON immo.audit_log FOR SELECT TO immo_definer USING (action = 'analysis.requested');

CREATE FUNCTION immo.locate_analysis(p_user uuid, p_analysis uuid) RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT a.tenant_id FROM immo.analyses a
    JOIN immo.memberships m ON m.tenant_id = a.tenant_id AND m.user_id = p_user
    WHERE a.id = p_analysis
$$;

-- Nur Anzahlen; die Person zählt über alle ihre Organisationen.
CREATE FUNCTION immo.analysis_load(p_tenant uuid, p_user uuid)
RETURNS TABLE (user_active bigint, tenant_active bigint, user_recent bigint, tenant_recent bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT (SELECT count(*) FROM immo.analyses a WHERE a.created_by = p_user AND a.status IN ('queued', 'running')),
           (SELECT count(*) FROM immo.analyses a WHERE a.tenant_id = p_tenant AND a.status IN ('queued', 'running')),
           (SELECT count(*) FROM immo.audit_log l WHERE l.actor_id = p_user
                AND l.action = 'analysis.requested' AND l.at > now() - interval '1 day'),
           (SELECT count(*) FROM immo.audit_log l WHERE l.tenant_id = p_tenant
                AND l.action = 'analysis.requested' AND l.at > now() - interval '1 day')
$$;

-- Nächster Auftrag über alle Mandanten; liefert nur IDs. Je Person und Organisation läuft höchstens einer,
-- und wer am längsten nicht dran war, kommt zuerst. Ein Auftrag mit abgelaufener Lease gilt als abgestürzt.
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
    UPDATE immo.analyses t SET status = 'running', attempts = t.attempts + 1, lease = gen_random_uuid(),
        lease_until = now() + p_lease, started_at = now()
        WHERE t.id = (
            SELECT a.id FROM immo.analyses a
            WHERE (a.status = 'queued' OR (a.status = 'running' AND a.lease_until < now()))
                AND a.attempts < p_attempts
                AND NOT EXISTS (SELECT FROM immo.analyses r WHERE r.status = 'running' AND r.lease_until >= now()
                                AND (r.created_by = a.created_by OR r.tenant_id = a.tenant_id))
            ORDER BY (SELECT max(b.started_at) FROM immo.analyses b WHERE b.created_by = a.created_by) NULLS FIRST,
                a.created_at
            LIMIT 1 FOR UPDATE SKIP LOCKED)
        RETURNING t.id, t.tenant_id, t.asset_id, t.created_by, t.lease, t.attempts;
END $$;

GRANT CREATE ON SCHEMA immo TO immo_definer;
DO $$
DECLARE f text;
BEGIN
    FOREACH f IN ARRAY ARRAY['locate_analysis(uuid,uuid)', 'analysis_load(uuid,uuid)',
                             'claim_analysis(interval,integer)'] LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION immo.%s FROM PUBLIC', f);
        EXECUTE format('GRANT EXECUTE ON FUNCTION immo.%s TO immo_app', f);
        EXECUTE format('ALTER FUNCTION immo.%s OWNER TO immo_definer', f);
    END LOOP;
END $$;
REVOKE CREATE ON SCHEMA immo FROM immo_definer;
