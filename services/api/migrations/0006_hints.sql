-- Hinweise auf früher Gelöschtes, das auf einer neuen Etage unbemerkt wieder dabei sein könnte (P2-004).
-- Ein Hinweis gilt für einen Massstabsstand der Etage: Kalibrieren löst ihn ab, Undo macht ihn wieder gültig.
CREATE TABLE immo.hints (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    building_id uuid NOT NULL,
    level_id text NOT NULL,
    scale_stamp text NOT NULL,
    deletion_id text NOT NULL,
    element_type text NOT NULL,
    deleted_level_id text NOT NULL,
    candidates text[] NOT NULL CHECK (cardinality(candidates) <= 5),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, building_id, level_id, scale_stamp, deletion_id),
    FOREIGN KEY (tenant_id, building_id) REFERENCES immo.buildings (tenant_id, id) ON DELETE CASCADE
);
ALTER TABLE immo.hints ENABLE ROW LEVEL SECURITY;
ALTER TABLE immo.hints FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON immo.hints TO immo_app
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);
GRANT SELECT, INSERT, DELETE ON immo.hints TO immo_app;
