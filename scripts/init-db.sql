-- Initialization script for PayDoc AI database

-- Enable UUID extension
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- Create database user if not exists
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'paydoc_user') THEN
        CREATE USER paydoc_user WITH PASSWORD 'paydoc_password';
    END IF;
END
$$;

-- Grant privileges
GRANT ALL PRIVILEGES ON DATABASE paydoc_ai TO paydoc_user;
GRANT ALL ON SCHEMA public TO paydoc_user;

-- Create initial tables will be handled by Alembic migrations