-- Einmalig je Cluster durch einen Administrator auszuführen (nicht Teil der Migrationen).
-- Passwörter/Authentifizierung werden ausserhalb des Repositorys gesetzt.
-- immo_owner: besitzt Schema und Tabellen, führt Migrationen aus.
-- immo_app: Laufzeitrolle der API. immo_definer: nur Eigentümer der SECURITY-DEFINER-Funktionen.
CREATE ROLE immo_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE immo_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE immo_definer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
-- nur für ALTER FUNCTION ... OWNER TO; keine geerbten Rechte oder Policies
GRANT immo_definer TO immo_owner WITH INHERIT FALSE, SET TRUE;
