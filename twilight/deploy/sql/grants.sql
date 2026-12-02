-- Twilight PostgreSQL role privileges.
-- Expected owner: twilight_ops. Expected existing roles:
-- twilight_ingest, twilight_canonicalizer, twilight_compute,
-- twilight_dashboard, twilight_qlib.

GRANT USAGE ON SCHEMA raw, md, ops, research
    TO twilight_ingest, twilight_canonicalizer, twilight_compute,
       twilight_dashboard, twilight_qlib;

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA raw
    TO twilight_ingest;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA raw
    TO twilight_ingest;

GRANT SELECT ON ALL TABLES IN SCHEMA raw TO twilight_canonicalizer;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA md, ops
    TO twilight_canonicalizer;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA md, ops
    TO twilight_canonicalizer;

GRANT SELECT ON ALL TABLES IN SCHEMA md TO twilight_compute;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA research
    TO twilight_compute;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA research
    TO twilight_compute;

GRANT SELECT ON ALL TABLES IN SCHEMA md, research, ops
    TO twilight_dashboard;

GRANT SELECT ON ALL TABLES IN SCHEMA md, research
    TO twilight_qlib;

ALTER DEFAULT PRIVILEGES FOR ROLE twilight_ops IN SCHEMA raw
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO twilight_ingest;
ALTER DEFAULT PRIVILEGES FOR ROLE twilight_ops IN SCHEMA raw
    GRANT SELECT ON TABLES TO twilight_canonicalizer;
ALTER DEFAULT PRIVILEGES FOR ROLE twilight_ops IN SCHEMA md, ops
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO twilight_canonicalizer;
ALTER DEFAULT PRIVILEGES FOR ROLE twilight_ops IN SCHEMA md
    GRANT SELECT ON TABLES TO twilight_compute;
ALTER DEFAULT PRIVILEGES FOR ROLE twilight_ops IN SCHEMA research
    GRANT SELECT, INSERT, UPDATE ON TABLES TO twilight_compute;
ALTER DEFAULT PRIVILEGES FOR ROLE twilight_ops IN SCHEMA md, research, ops
    GRANT SELECT ON TABLES TO twilight_dashboard;
ALTER DEFAULT PRIVILEGES FOR ROLE twilight_ops IN SCHEMA md, research
    GRANT SELECT ON TABLES TO twilight_qlib;
