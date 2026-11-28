-- Identities for the bundled stack database (STACK-06): the same roles, logins and grants upstream ate-setup and the
-- kagent 1.0.1 CLI create (observed on a CLI-installed cluster, 28 Nov 2026). Idempotent. Logins are NOINHERIT and
-- authenticate with client certificates only (pg_hba "cert"); each product SET ROLEs into its group role.
DO $$
DECLARE
  product text;
BEGIN
  FOREACH product IN ARRAY ARRAY['substrate', 'kagent'] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = product || '_owner') THEN
      EXECUTE format('CREATE ROLE %I NOLOGIN', product || '_owner');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = product || '_readwrite') THEN
      EXECUTE format('CREATE ROLE %I NOLOGIN', product || '_readwrite');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = product || '_owner_user') THEN
      EXECUTE format('CREATE ROLE %I LOGIN NOINHERIT', product || '_owner_user');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = product || '_readwrite_user') THEN
      EXECUTE format('CREATE ROLE %I LOGIN NOINHERIT', product || '_readwrite_user');
    END IF;
    EXECUTE format('GRANT %I TO %I WITH INHERIT FALSE', product || '_owner', product || '_owner_user');
    EXECUTE format('GRANT %I TO %I WITH INHERIT FALSE', product || '_readwrite', product || '_readwrite_user');
    EXECUTE format('CREATE SCHEMA IF NOT EXISTS %I AUTHORIZATION %I', product, product || '_owner');
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO %I', product, product || '_readwrite');
    EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA %I GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO %I',
                   product || '_owner', product, product || '_readwrite');
    EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA %I GRANT ALL ON SEQUENCES TO %I',
                   product || '_owner', product, product || '_readwrite');
    EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA %I GRANT ALL ON FUNCTIONS TO %I',
                   product || '_owner', product, product || '_readwrite');
    EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA %I GRANT ALL ON TYPES TO %I',
                   product || '_owner', product, product || '_readwrite');
  END LOOP;
END
$$;
