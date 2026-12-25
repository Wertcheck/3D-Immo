-- API-Kern: Identität, Organisationen, Projekte, Gebäude, Revisionen (ADR-0009).
CREATE SCHEMA immo;
GRANT USAGE ON SCHEMA immo TO immo_app, immo_definer;

CREATE TABLE immo.users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    issuer text NOT NULL,
    subject text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (issuer, subject)
);

CREATE TABLE immo.organizations (
    tenant_id uuid PRIMARY KEY,
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
    created_by uuid NOT NULL REFERENCES immo.users,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON immo.organizations (created_by);

CREATE TABLE immo.memberships (
    tenant_id uuid NOT NULL REFERENCES immo.organizations,
    user_id uuid NOT NULL REFERENCES immo.users,
    role text NOT NULL CHECK (role IN ('owner', 'editor', 'viewer')),
    PRIMARY KEY (tenant_id, user_id)
);
CREATE INDEX ON immo.memberships (user_id);

CREATE TABLE immo.projects (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES immo.organizations,
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id)
);

-- Zusammengesetzte Fremdschlüssel: RI-Prüfungen umgehen RLS, deshalb mit tenant_id.
CREATE TABLE immo.buildings (
    id uuid PRIMARY KEY,
    tenant_id uuid NOT NULL,
    project_id uuid NOT NULL,
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
    head_seq integer NOT NULL,
    head_revision text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, project_id) REFERENCES immo.projects (tenant_id, id)
);
CREATE INDEX ON immo.buildings (tenant_id, project_id, id);

CREATE TABLE immo.revisions (
    tenant_id uuid NOT NULL,
    building_id uuid NOT NULL,
    seq integer NOT NULL CHECK (seq >= 0),
    id text NOT NULL,
    parent_id text,
    document text NOT NULL,  -- immo_model.Revision als JSON
    created_by uuid NOT NULL REFERENCES immo.users,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (building_id, seq),
    UNIQUE (building_id, id),
    FOREIGN KEY (tenant_id, building_id) REFERENCES immo.buildings (tenant_id, id)
);
CREATE INDEX ON immo.revisions (tenant_id, building_id, seq);

CREATE TABLE immo.audit_log (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES immo.organizations,
    actor_id uuid NOT NULL,
    action text NOT NULL,
    target_id uuid NOT NULL,
    role text,
    at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON immo.audit_log (tenant_id, at);

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['organizations','memberships','projects','buildings','revisions','audit_log'] LOOP
        EXECUTE format('ALTER TABLE immo.%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE immo.%I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format($p$CREATE POLICY tenant_isolation ON immo.%I TO immo_app
            USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)$p$, t);
    END LOOP;
END $$;
ALTER TABLE immo.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE immo.users FORCE ROW LEVEL SECURITY;

GRANT SELECT, INSERT, UPDATE (name) ON immo.organizations TO immo_app;
GRANT SELECT, INSERT, UPDATE (role), DELETE ON immo.memberships TO immo_app;
GRANT SELECT, INSERT, UPDATE (name) ON immo.projects TO immo_app;
GRANT SELECT, INSERT, UPDATE (head_seq, head_revision) ON immo.buildings TO immo_app;
GRANT SELECT, INSERT ON immo.revisions TO immo_app;  -- unveränderlich
GRANT INSERT ON immo.audit_log TO immo_app;          -- nur anfügbar

-- Zugriffe ohne bekannten Mandanten: eng begrenzte Funktionen mit eigener Rolle.
GRANT SELECT, INSERT ON immo.users TO immo_definer;
GRANT SELECT (tenant_id, user_id, role) ON immo.memberships TO immo_definer;
GRANT SELECT (tenant_id, id) ON immo.projects, immo.buildings TO immo_definer;
GRANT SELECT (created_by) ON immo.organizations TO immo_definer;
CREATE POLICY definer_read ON immo.organizations FOR SELECT TO immo_definer USING (true);
CREATE POLICY definer_read ON immo.users FOR SELECT TO immo_definer USING (true);
CREATE POLICY definer_insert ON immo.users FOR INSERT TO immo_definer WITH CHECK (true);
CREATE POLICY definer_read ON immo.memberships FOR SELECT TO immo_definer USING (true);
CREATE POLICY definer_read ON immo.projects FOR SELECT TO immo_definer USING (true);
CREATE POLICY definer_read ON immo.buildings FOR SELECT TO immo_definer USING (true);

CREATE FUNCTION immo.resolve_user(p_issuer text, p_subject text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE found uuid;
BEGIN
    SELECT u.id INTO found FROM immo.users u WHERE u.issuer = p_issuer AND u.subject = p_subject;
    IF found IS NULL THEN
        INSERT INTO immo.users (issuer, subject) VALUES (p_issuer, p_subject)
            ON CONFLICT (issuer, subject) DO NOTHING;
        SELECT u.id INTO found FROM immo.users u WHERE u.issuer = p_issuer AND u.subject = p_subject;
    END IF;
    RETURN found;
END $$;

CREATE FUNCTION immo.my_memberships(p_user uuid) RETURNS TABLE (tenant_id uuid, role text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT m.tenant_id, m.role FROM immo.memberships m WHERE m.user_id = p_user ORDER BY m.tenant_id
$$;

CREATE FUNCTION immo.locate_project(p_user uuid, p_project uuid) RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT p.tenant_id FROM immo.projects p
    JOIN immo.memberships m ON m.tenant_id = p.tenant_id AND m.user_id = p_user
    WHERE p.id = p_project
$$;

CREATE FUNCTION immo.locate_building(p_user uuid, p_building uuid) RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT b.tenant_id FROM immo.buildings b
    JOIN immo.memberships m ON m.tenant_id = b.tenant_id AND m.user_id = p_user
    WHERE b.id = p_building
$$;

CREATE FUNCTION immo.count_organizations(p_user uuid) RETURNS bigint
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT count(*) FROM immo.organizations o WHERE o.created_by = p_user
$$;

GRANT CREATE ON SCHEMA immo TO immo_definer;
DO $$
DECLARE f text;
BEGIN
    FOREACH f IN ARRAY ARRAY['resolve_user(text,text)','my_memberships(uuid)',
                             'locate_project(uuid,uuid)','locate_building(uuid,uuid)',
                             'count_organizations(uuid)'] LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION immo.%s FROM PUBLIC', f);
        EXECUTE format('GRANT EXECUTE ON FUNCTION immo.%s TO immo_app', f);
        EXECUTE format('ALTER FUNCTION immo.%s OWNER TO immo_definer', f);
    END LOOP;
END $$;
REVOKE CREATE ON SCHEMA immo FROM immo_definer;
