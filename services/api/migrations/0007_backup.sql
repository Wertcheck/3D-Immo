-- Löschjournal für die Wiederherstellung (P-01): jede Entscheidung mit eigener Kennung und Person.
-- Die Tabelle ist nur der Postausgang. Massgeblich ist die Journaldatei ausserhalb der Datenbank (journal.py);
-- `secured_seq` nennt die Zeile dort, NULL heisst: noch nicht gesichert.

ALTER TABLE immo.deletion_journal
    ADD COLUMN entry_id uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
    ADD COLUMN event text NOT NULL DEFAULT 'deleted' CHECK (event IN ('deleted', 'restored', 'set')),
    ADD COLUMN part text,        -- Element, Quelle oder Objekt innerhalb von object_id; bei `member` die Rolle
    ADD COLUMN actor_id uuid,    -- NULL: automatisch oder vor dieser Migration
    ADD COLUMN secured_seq bigint UNIQUE CHECK (secured_seq > 0),
    DROP CONSTRAINT deletion_journal_kind_check,
    ADD CHECK (kind IN ('organization', 'project', 'building', 'asset', 'variant', 'share', 'analysis', 'member',
                        'hint', 'element', 'level', 'source', 'split', 'item', 'surface'));
CREATE INDEX ON immo.deletion_journal (tenant_id, object_id, id);
CREATE INDEX ON immo.deletion_journal (id) WHERE secured_seq IS NULL;

-- Nummer, Kennung und Zeit vergibt die App nicht selbst.
REVOKE INSERT ON immo.deletion_journal FROM immo_app;
GRANT INSERT (tenant_id, kind, object_id, part, event, actor_id) ON immo.deletion_journal TO immo_app;
GRANT SELECT ON immo.deletion_journal TO immo_app;  -- eigener Mandant (RLS); ändern und löschen weiterhin nicht
GRANT SELECT, UPDATE (secured_seq) ON immo.deletion_journal TO immo_definer;
CREATE POLICY definer_read ON immo.deletion_journal FOR SELECT TO immo_definer USING (true);
CREATE POLICY definer_secure ON immo.deletion_journal FOR UPDATE TO immo_definer USING (true) WITH CHECK (true);

-- Über alle Mandanten; nur IDs und Zeitpunkte.
CREATE FUNCTION immo.unsecured_deletions(p_limit integer)
RETURNS TABLE (entry_id uuid, tenant_id uuid, kind text, object_id uuid, part text, event text, actor_id uuid,
               at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT j.entry_id, j.tenant_id, j.kind, j.object_id, j.part, j.event, j.actor_id, j.at
    FROM immo.deletion_journal j WHERE j.secured_seq IS NULL ORDER BY j.id LIMIT p_limit
$$;
CREATE FUNCTION immo.journal_head() RETURNS TABLE (seq bigint, entry_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT j.secured_seq, j.entry_id FROM immo.deletion_journal j WHERE j.secured_seq IS NOT NULL
    ORDER BY j.secured_seq DESC LIMIT 1
$$;
-- Einmal gesichert, bleibt die Zuordnung. Nummern schliessen lückenlos an; sonst liesse sich ein Eintrag still
-- als gesichert ausgeben.
CREATE FUNCTION immo.secure_deletions(p_entries uuid[], p_seqs bigint[]) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE head bigint; done bigint;
BEGIN
    SELECT coalesce(max(secured_seq), 0) INTO head FROM immo.deletion_journal;
    IF (SELECT array_agg(s ORDER BY s) FROM unnest(p_seqs) s)
        IS DISTINCT FROM (SELECT array_agg(s) FROM generate_series(head + 1, head + cardinality(p_entries)) s) THEN
        RAISE EXCEPTION 'Nummern schliessen nicht an' USING ERRCODE = 'check_violation';
    END IF;
    UPDATE immo.deletion_journal j SET secured_seq = s.seq
    FROM unnest(p_entries, p_seqs) AS s (entry_id, seq) WHERE j.entry_id = s.entry_id AND j.secured_seq IS NULL;
    GET DIAGNOSTICS done = ROW_COUNT;
    IF done <> cardinality(p_entries) THEN
        RAISE EXCEPTION 'Unbekannter Eintrag' USING ERRCODE = 'check_violation';
    END IF;
END $$;

GRANT CREATE ON SCHEMA immo TO immo_definer;
DO $$
DECLARE f text;
BEGIN
    FOREACH f IN ARRAY ARRAY['unsecured_deletions(integer)', 'journal_head()', 'secure_deletions(uuid[],bigint[])'] LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION immo.%s FROM PUBLIC', f);
        EXECUTE format('GRANT EXECUTE ON FUNCTION immo.%s TO immo_app', f);
        EXECUTE format('ALTER FUNCTION immo.%s OWNER TO immo_definer', f);
    END LOOP;
END $$;
REVOKE CREATE ON SCHEMA immo FROM immo_definer;
